"""What every request format shares: limits, fixed stop reasons and strict JSON."""

import json
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path

from readiness_git import TOOL_NAMES
from settings import AGENT


MODEL = AGENT["model"]
SERVED_MODEL = AGENT["serves_as"]
EFFORT = AGENT["effort"]
MAX_REQUEST_BYTES = 512 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_INPUT_TOKENS = 922_000
MAX_OUTPUT_TOKENS = 16_384


def edit_tools(model):
    """OpenCode gives GPT models one patch tool and every other model edit and write."""
    return {"patch"} if "gpt-" in model and "gpt-4" not in model and "oss" not in model else {"edit", "write"}


STRUCTURED_TOOLS = {"glob", "grep", "read", "skill"} | edit_tools(MODEL) | TOOL_NAMES
UNADVERTISED_STOCK_TOOLS = {"opencode_worktree_remove"}
OUTPUT_INSTRUCTION = Path(__file__).with_name("public-output.md").read_text(encoding="ascii").strip()
HTTP_REASONS = {
    400: "http_bad_request", 401: "http_key_rejected", 403: "http_access_denied",
    404: "http_route_missing", 408: "http_server_error", 429: "http_rate_limited",
    500: "http_server_error", 502: "http_server_error", 503: "http_server_error", 504: "http_server_error",
}


class ResponseReason(StrEnum):
    SIZE = "response_size"
    UTF8 = "response_utf8"
    SSE_FRAMING = "sse_framing"
    SSE_JSON = "sse_event_json"
    SSE_SEQUENCE = "sse_sequence"
    NESTING = "response_nesting_limit"
    START = "response_start"
    IDENTITY = "response_identity"
    PROGRESS = "response_progress_after_output"
    FAILED = "response_failed"
    ERROR_EVENT = "response_error_event"
    FAILED_SERVER = "response_failed_server"
    FAILED_THROTTLED = "response_failed_throttled"
    FAILED_CAPACITY = "response_failed_capacity"
    FAILED_REQUEST = "response_failed_request"
    FAILED_FORBIDDEN = "response_failed_forbidden"
    INCOMPLETE = "response_incomplete"
    OUTPUT_LIMIT = "response_incomplete_output_limit"
    CONTENT_FILTER = "response_incomplete_content_filter"
    MALFORMED_CALL = "response_malformed_tool_call"
    NO_COMPLETION = "response_completion_missing"
    ENVELOPE = "completion_envelope"
    EVENT_INDEX = "response_event_index"
    ITEM_START = "response_item_start"
    ITEM_ORDER = "response_item_order_or_duplicate"
    ITEM_UNOPENED = "response_item_not_open"
    ITEM_FINISH = "response_item_completion_binding"
    ITEM_PARTS = "response_item_schema"
    ITEM_ROLE = "response_item_role"
    DETAIL_UNBOUND = "output_unbound_detail"
    DETAIL_INDEX = "output_detail_kind_or_index"
    DETAIL_LOGPROBS = "output_detail_logprobs"
    DETAIL_DUPLICATE = "output_detail_duplicate"
    DETAIL_COMPLETION = "output_detail_completion"
    DETAIL_MISMATCH = "output_detail_mismatch"
    DELTA_MISMATCH = "output_delta_mismatch"
    DELTA_TOOL_ARGUMENTS = "output_delta_tool_arguments"
    DELTA_TOOL_FORMAT = "output_delta_tool_argument_format"
    DELTA_PUBLIC_TEXT = "output_delta_public_text"
    DELTA_REASONING_SUMMARY = "output_delta_reasoning_summary"
    DELTA_REASONING_CONTENT = "output_delta_reasoning_content"
    TOOL_CALL = "response_function_call_shape"
    ITEMS_UNFINISHED = "output_items_unfinished"
    CARDINALITY = "output_cardinality"
    OUTPUT_ORDER = "output_order"
    OUTPUT_IDENTITY = "output_identity"
    PAYLOAD = "output_payload"
    EMPTY_METADATA = "output_empty_metadata"
    OUTPUT_STRUCTURE = "output_structure"
    EFFORT_OR_USAGE = "effort_or_usage_missing"
    USAGE = "usage_invalid"
    REPLAY = "response_replay"
    VALIDATOR_ERROR = "response_validator_error"


FAILURE_REASONS = set(HTTP_REASONS.values()) | {reason.value for reason in ResponseReason} | {
    "other_http_error", "unexpected_http_envelope", "timeout", "transport",
    "other_response_validation", "tool_or_public_announcement_validation",
}


class TransportStop(ValueError):
    """Fixed transport category; never stores the provider exception."""

    def __init__(self, reason):
        self.reason = reason if reason in FAILURE_REASONS else "transport"
        super().__init__(self.reason)


class ResponseStop(ValueError):
    """Only a fixed reason reaches the receipt, never upstream text."""

    def __init__(self, reason):
        self.reason = ResponseReason(reason)
        super().__init__(self.reason.value)


class RequestReason(StrEnum):
    BODY_SIZE = "request_body_size"
    ALIAS = "request_alias"
    JSON = "request_json"
    MODEL = "request_model"
    EFFORT = "request_effort"
    SETTINGS = "request_settings"
    TOOLS = "request_tools"
    TOOL_CHOICE = "request_tool_choice"
    INPUT = "request_input"
    MESSAGE = "request_input_message"
    REASONING = "request_input_reasoning"
    TOOL_CALL = "request_input_tool_call"
    TOOL_RESULT = "request_input_tool_result"
    OUTPUT_FORMAT = "request_output_format_unbound"
    ENCODING = "request_encoding"
    ENCODED_SIZE = "request_encoded_size"
    SLOT_STATE = "request_slot_state"
    CALL_LIMIT = "request_call_limit"
    BUDGET = "request_budget"
    REPLAY = "request_replay"
    CLAIM_WRITE = "request_claim_write"


class RequestStop(ValueError):
    def __init__(self, reason):
        self.reason = RequestReason(reason)
        super().__init__(self.reason.value)


def check_tool_names(names, allowed):
    """The agent must offer exactly the study's tools, plus stock ones the broker removes."""
    if allowed is not None and (not allowed <= set(names) or not set(names) <= allowed | UNADVERTISED_STOCK_TOOLS
                                or len(set(names)) != len(names)):
        raise RequestStop(RequestReason.TOOLS)


def offered_tools(tools, allowed):
    return tools if allowed is None else [tool for tool in tools if tool["name"] in allowed]


def reported_cost(usage):
    """OpenRouter and OpenCode Zen also say what a request cost."""
    cost = usage.get("cost")
    if cost is None:
        return {}
    if type(cost) not in (int, Decimal) or cost < 0:
        raise ResponseStop(ResponseReason.USAGE)
    return {"reported_usd": str(cost)}


def readable_events(lines):
    """One event, or several that lost the blank line between them. Stops at the first broken one.

    Later lines may be part of that broken event, such as text the model wrote, and must not pass for an event.
    """
    for parts in (["\n".join(lines)], lines):
        found = []
        for data in parts:
            try:
                found.append(json.loads(data, parse_float=Decimal))
            except (ValueError, ArithmeticError, RecursionError):
                break
        if found:
            return found
    return []


def billed(raw, find, received, written):
    """The highest token counts and cost the provider reports anywhere in a reply. A refused or broken one is paid for too.

    Nothing is accepted here, so it reads what it can, each number on its own.
    """
    most = {}
    for frame in raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n").split("\n\n"):
        lines = [line.removeprefix("data:") for line in frame.split("\n") if line.startswith("data:")]
        for event in readable_events(lines):
            try:
                usage = find(event)
                found = {name: usage.get(name) for name in (*received, *written, "cost")}
            except (KeyError, TypeError, AttributeError):
                continue
            for name, value in found.items():
                if (type(value) is int or (name == "cost" and type(value) is Decimal)) and value >= 0:
                    most[name] = max(most.get(name, 0), value)
    if not most:
        return {}
    return {"input_tokens": sum(most.get(name, 0) for name in received), "output_tokens": sum(most.get(name, 0) for name in written),
            **reported_cost(most)}


def unique_keys(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate JSON key")
    return result


def reject_constant(_):
    raise ValueError("non-finite JSON")


def unpack(raw):
    try:
        return json.loads(raw, object_pairs_hook=unique_keys, parse_float=Decimal,
                          parse_constant=reject_constant)
    except InvalidOperation:
        raise ValueError("invalid JSON number") from None


def sse_frames(raw):
    """Split a whole event stream into the labels and data of each event."""
    if not 0 < len(raw) <= MAX_RESPONSE_BYTES:
        raise ResponseStop(ResponseReason.SIZE)
    try:
        content = raw.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise ResponseStop(ResponseReason.UTF8) from None
    if "\r" in content or not content.endswith("\n\n"):
        raise ResponseStop(ResponseReason.SSE_FRAMING)
    for frame in content.split("\n\n"):
        lines = [line for line in frame.split("\n") if line and not line.startswith(":")]
        if not lines:
            continue
        if any(not line.startswith(("event:", "data:")) for line in lines):
            raise ResponseStop(ResponseReason.SSE_FRAMING)
        yield ([line[6:].removeprefix(" ") for line in lines if line.startswith("event:")],
               "\n".join(line[5:].removeprefix(" ") for line in lines if line.startswith("data:")))


def exact_json(left, right):
    """Compare parsed JSON with exact types, including scalars in unknown fields."""
    if type(left) is not type(right):
        return False
    if type(left) is list:
        return len(left) == len(right) and all(exact_json(a, b) for a, b in zip(left, right))
    if type(left) is dict:
        return left.keys() == right.keys() and all(exact_json(value, right[key]) for key, value in left.items())
    return left == right
