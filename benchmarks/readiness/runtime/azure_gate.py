"""Host-only Azure Responses gate for isolated Luna slots."""

import json
import os
import re
import secrets
import socketserver
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from hashlib import sha256
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

from readiness_git import TOOL_NAMES


MODEL = "gpt-6-luna"
SERVING_MODELS = (MODEL, "gpt-6-luna-2026-09-22")
PATH = "/openai/v1/responses"
MAX_REQUEST_BYTES = 512 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_INPUT_TOKENS = 922_000
TEMPLATE_TOKENS = 4_096
MAX_OUTPUT_TOKENS = 16_384
CALL_LIMIT = 24
SLOT_LIMIT = 4
LUNA_RESPONSE_SECONDS = 180
PROPOSED_CAP = Decimal("5")
STRUCTURED_TOOLS = {"glob", "grep", "patch", "read", "skill"} | TOOL_NAMES
UNADVERTISED_STOCK_TOOLS = {"opencode_worktree_remove"}
OUTPUT_INSTRUCTION = Path(__file__).with_name("public-output.md").read_text(encoding="ascii").strip()
INPUT_RATE = Decimal("0.84")   # Published Standard maxima: input plus 12-hour cache write.
OUTPUT_RATE = Decimal("0.90")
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


def quote(input_tokens, output_tokens):
    return (input_tokens * INPUT_RATE + output_tokens * OUTPUT_RATE) / 1_000_000


def reservation(size):
    """The most a request can cost: a token is never shorter than one byte of the body."""
    return quote(size + TEMPLATE_TOKENS, MAX_OUTPUT_TOKENS)



def reported_charge(documents, price=quote):
    """The highest charge a reply reports, however unusable the rest of it is. Zero if none can be read."""
    highest = Decimal(0)
    for document in documents:
        try:
            data = json.loads(document)
            usage = data.get("response", data)["usage"]
            counts = usage["input_tokens"], usage["output_tokens"]
        except (ValueError, RecursionError, KeyError, TypeError, AttributeError):
            continue
        if all(type(count) is int and count >= 0 for count in counts):
            highest = max(highest, price(*counts))
    return highest


def stream_documents(raw):
    """Each event's data as the validator joins it, then each data line alone in case the framing is broken."""
    for frame in raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n\n"):
        lines = [line[5:] for line in frame.split(b"\n") if line.startswith(b"data:")]
        yield b"\n".join(lines)
        yield from lines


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


def sync_directory(path):
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def make_directory(path, *, exist_ok=False):
    """A synced file is only safe if every new folder above it is synced too."""
    path.mkdir(mode=0o700, exist_ok=exist_ok)
    sync_directory(path.parent)


def publish(path, raw):
    """Create a complete, synced file or nothing. Never replaces an existing name."""
    draft = path.parent / f".draft-{secrets.token_hex(8)}"
    fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        os.link(draft, path, follow_symlinks=False)
    finally:
        draft.unlink()
    sync_directory(path.parent)


def text_parts(parts, kinds):
    return type(parts) is list and all(
        type(part) is dict and part.get("type") in kinds and type(part.get("text")) is str
        and set(part) <= {"type", "text", "annotations", "logprobs"} and part.get("annotations", []) == []
        and ("logprobs" not in part or (part["type"] == "output_text" and part["logprobs"] == []))
        for part in parts
    )


def valid_input(item):
    if type(item) is not dict:
        return False
    kind = item.get("type", "message")
    if kind == "message":
        allowed = {"type", "role", "content", "id", "status", "phase"}
        role = item.get("role")
        content = item.get("content")
        # Stateless Responses clients replay the assistant's original phase.
        valid_phase = "phase" not in item or (role == "assistant" and item["phase"] in (None, "commentary", "final_answer"))
        return (set(item) <= allowed and role in ("system", "developer", "user", "assistant") and valid_phase
                and (type(content) is str or text_parts(content, ("input_text", "output_text"))))
    if kind == "function_call":
        allowed = {"type", "id", "call_id", "name", "arguments", "status"}
        return set(item) <= allowed and all(
            type(item.get(key)) is str for key in ("call_id", "name", "arguments")
        )
    if kind == "function_call_output":
        allowed = {"type", "id", "call_id", "output", "status"}
        output = item.get("output")
        return set(item) <= allowed and type(item.get("call_id")) is str and (
            type(output) is str or text_parts(output, ("input_text",))
        )
    if kind == "reasoning":
        allowed = {"type", "id", "summary", "content", "encrypted_content", "status"}
        content = item.get("content")
        return (set(item) <= allowed and text_parts(item.get("summary", []), ("summary_text",))
                and (content is None or text_parts(content, ("reasoning_text",)))
                and (item.get("encrypted_content") is None or type(item["encrypted_content"]) is str))
    return False


def format_instruction_count(items):
    count = 0
    for item in items:
        if item.get("type", "message") != "message" or item.get("role") not in ("developer", "system"):
            continue
        content = item["content"]
        if type(content) is str:
            count += content.count(OUTPUT_INSTRUCTION)
        else:
            count += sum(part["text"].count(OUTPUT_INSTRUCTION) for part in content)
    return count


def prepare_request(raw, alias, *, allowed=None):
    if not 0 < len(raw) <= MAX_REQUEST_BYTES:
        raise RequestStop(RequestReason.BODY_SIZE)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", alias):
        raise RequestStop(RequestReason.ALIAS)
    try:
        data = unpack(raw)
    except (ValueError, RecursionError):
        raise RequestStop(RequestReason.JSON) from None
    if type(data) is not dict or data.get("model") != MODEL:
        raise RequestStop(RequestReason.MODEL)
    effort = data.get("reasoning")
    if type(effort) is not dict or effort.get("effort") != "high":
        raise RequestStop(RequestReason.EFFORT)
    if (data.get("stream") is not True or data.get("store") is not False
            or type(data.get("max_output_tokens")) is not int
            or data["max_output_tokens"] != MAX_OUTPUT_TOKENS
            or data.get("service_tier") not in (None, "default")
            or any(data.get(field) is not None for field in
                   ("previous_response_id", "conversation", "background"))):
        raise RequestStop(RequestReason.SETTINGS)
    tools = data.get("tools")
    if type(tools) is not list or any(
        type(t) is not dict or t.get("type") != "function" or type(t.get("name")) is not str for t in tools
    ):
        raise RequestStop(RequestReason.TOOLS)
    names = {tool["name"] for tool in tools}
    if allowed is not None and (not allowed <= names or not names <= allowed | UNADVERTISED_STOCK_TOOLS
                                or len(names) != len(tools)):
        raise RequestStop(RequestReason.TOOLS)
    choice = data.get("tool_choice")
    if choice not in (None, "auto", "none", "required") and not (
        type(choice) is dict and set(choice) == {"type", "name"} and choice["type"] == "function"
        and type(choice["name"]) is str and choice["name"] in (names if allowed is None else allowed)
    ):
        raise RequestStop(RequestReason.TOOL_CHOICE)
    items = data.get("input")
    if type(items) is not list:
        raise RequestStop(RequestReason.INPUT)
    for item in items:
        if not valid_input(item):
            kind = item.get("type", "message") if type(item) is dict else None
            reasons = {"message": RequestReason.MESSAGE, "reasoning": RequestReason.REASONING,
                       "function_call": RequestReason.TOOL_CALL, "function_call_output": RequestReason.TOOL_RESULT}
            raise RequestStop(reasons.get(kind, RequestReason.INPUT)
                              if type(kind) is str else RequestReason.INPUT)
        if allowed is not None and item.get("type") == "function_call" and item["name"] not in allowed:
            raise RequestStop(RequestReason.TOOL_CALL)
    if allowed is not None and format_instruction_count(items) != 1:
        raise RequestStop(RequestReason.OUTPUT_FORMAT)
    # Preserve the remaining native OpenCode fields; pin the deployment and tier.
    try:
        data = json.loads(raw, object_pairs_hook=unique_keys, parse_constant=reject_constant)
        if allowed is not None:
            data["tools"] = [tool for tool in data["tools"] if tool["name"] in allowed]
        data["model"] = alias
        data["service_tier"] = "default"
        body = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")
    except (ValueError, RecursionError):
        raise RequestStop(RequestReason.ENCODING) from None
    if len(body) > MAX_REQUEST_BYTES:
        raise RequestStop(RequestReason.ENCODED_SIZE)
    return body


def stream_events(raw):
    if not 0 < len(raw) <= MAX_RESPONSE_BYTES:
        raise ResponseStop(ResponseReason.SIZE)
    try:
        content = raw.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise ResponseStop(ResponseReason.UTF8) from None
    if "\r" in content or not content.endswith("\n\n"):
        raise ResponseStop(ResponseReason.SSE_FRAMING)
    sequence = -1
    ended = False
    completed = False
    for frame in content.split("\n\n"):
        lines = [line for line in frame.split("\n") if line and not line.startswith(":")]
        if not lines:
            continue
        if ended or any(not line.startswith(("event:", "data:")) for line in lines):
            raise ResponseStop(ResponseReason.SSE_FRAMING)
        data = "\n".join(line[5:].removeprefix(" ") for line in lines if line.startswith("data:"))
        labels = [line[6:].removeprefix(" ") for line in lines if line.startswith("event:")]
        if data == "[DONE]" and completed and not labels:
            ended = True
            continue
        try:
            event = unpack(data)
        except ValueError:
            raise ResponseStop(ResponseReason.SSE_JSON) from None
        if (type(event) is not dict or type(event.get("type")) is not str
                or (labels and labels != [event["type"]]) or completed
                or type(event.get("sequence_number")) is not int or event["sequence_number"] <= sequence):
            raise ResponseStop(ResponseReason.SSE_SEQUENCE)
        sequence = event["sequence_number"]
        completed = event["type"] == "response.completed"
        yield event


DETAILS = {
    "function_call_arguments": ("function_call", "arguments", None, "arguments"),
    "output_text": ("message", "content", "content_index", "text"),
    "content_part": ("message", "content", "content_index", "part"),
    "reasoning_summary_text": ("reasoning", "summary", "summary_index", "text"),
    "reasoning_summary_part": ("reasoning", "summary", "summary_index", "part"),
    "reasoning_text": ("reasoning", "content", "content_index", "text"),
}
PART_KINDS = {("message", "content"): "output_text", ("reasoning", "summary"): "summary_text",
              ("reasoning", "content"): "reasoning_text"}
DELTA_REASONS = {
    ("function_call", "arguments"): ResponseReason.DELTA_TOOL_ARGUMENTS,
    ("message", "content"): ResponseReason.DELTA_PUBLIC_TEXT,
    ("reasoning", "summary"): ResponseReason.DELTA_REASONING_SUMMARY,
    ("reasoning", "content"): ResponseReason.DELTA_REASONING_CONTENT,
}


class StreamItem:
    def __init__(self, item):
        if (type(item) is not dict or type(item.get("id")) is not str or not item["id"]
                or item.get("type") not in ("message", "function_call", "reasoning")):
            raise ResponseStop(ResponseReason.ITEM_START)
        self.opening = item
        self.delta = {}
        self.done = {}
        self.edges = set()
        self.closed = False

    def detail(self, event, name):
        detail, _, action = name.removeprefix("response.").rpartition(".")
        rule = DETAILS.get(detail)
        if self.closed or event.get("item_id") != self.opening["id"] or rule is None:
            raise ResponseStop(ResponseReason.DETAIL_UNBOUND)
        kind, field, index_key, payload_key = rule
        index = None if index_key is None else event.get(index_key)
        if kind != self.opening["type"] or (index_key and (type(index) is not int or index < 0)):
            raise ResponseStop(ResponseReason.DETAIL_INDEX)
        key = (field, index)
        if "logprobs" in event and (detail != "output_text" or event["logprobs"] != []):
            raise ResponseStop(ResponseReason.DETAIL_LOGPROBS)
        if action == "delta" and payload_key != "part" and key not in self.done and type(event.get("delta")) is str:
            self.delta.setdefault(key, []).append(event["delta"])
            return
        value = event.get(payload_key)
        if payload_key == "part":
            if not text_parts([value], (PART_KINDS[(kind, field)],)):
                raise ResponseStop(ResponseReason.ITEM_PARTS)
            value = value["text"]
        edge = (name, key)
        if edge in self.edges:
            raise ResponseStop(ResponseReason.DETAIL_DUPLICATE)
        self.edges.add(edge)
        if action == "added" and payload_key == "part" and value == "" and key not in self.done:
            return
        if action != "done" or type(value) is not str or self.done.get(key, value) != value:
            raise ResponseStop(ResponseReason.DETAIL_COMPLETION)
        self.done[key] = value

    def close(self, item):
        if (self.closed or type(item) is not dict
                or item.get("status") not in (None, "completed")
                or any(item.get(key) != self.opening.get(key) for key in ("id", "type", "name", "call_id", "role"))):
            raise ResponseStop(ResponseReason.ITEM_FINISH)
        kind = item["type"]
        values = {}
        if kind == "function_call":
            if (not all(type(item.get(key)) is str for key in ("name", "call_id", "arguments"))
                    or self.opening.get("arguments", "") not in ("", item["arguments"])
                    or (self.opening.get("arguments") and ("arguments", None) in self.delta)):
                raise ResponseStop(ResponseReason.TOOL_CALL)
            values[("arguments", None)] = item["arguments"]
        for (part_kind, field), tag in PART_KINDS.items():
            if kind != part_kind:
                continue
            parts = item.get(field, [])
            if not text_parts(parts, (tag,)) or self.opening.get(field, []) != []:
                raise ResponseStop(ResponseReason.ITEM_PARTS)
            values.update({(field, index): part["text"] for index, part in enumerate(parts)})
        if kind == "message" and item.get("role") != "assistant":
            raise ResponseStop(ResponseReason.ITEM_ROLE)
        for key in self.delta.keys() | self.done.keys():
            if key not in values or (key in self.done and self.done[key] != values[key]):
                raise ResponseStop(ResponseReason.DETAIL_MISMATCH)
        # Classify the first mismatch in wire order after checking item binding.
        for key, fragments in self.delta.items():
            joined = "".join(fragments)
            if joined != values[key]:
                reason = DELTA_REASONS.get((kind, key[0]), ResponseReason.DELTA_MISMATCH)
                if reason == ResponseReason.DELTA_TOOL_ARGUMENTS and argument_format_only(joined, values[key]):
                    reason = ResponseReason.DELTA_TOOL_FORMAT
                raise ResponseStop(reason)
        self.closed = True


def exact_json(left, right):
    """Compare parsed JSON with exact types, including scalars in unknown fields."""
    if type(left) is not type(right):
        return False
    if type(left) is list:
        return len(left) == len(right) and all(exact_json(a, b) for a, b in zip(left, right))
    if type(left) is dict:
        return left.keys() == right.keys() and all(exact_json(value, right[key]) for key, value in left.items())
    return left == right


def matching_terminal_output(completed, terminal):
    if type(terminal) is not list or len(completed) != len(terminal):
        return False
    for done, final in zip(completed, terminal):
        if exact_json(done, final):
            continue
        # The Responses API can serialize the same reasoning item twice with
        # different opaque values. Native continuation uses output_item.done.
        if done["type"] != "reasoning" or type(final) is not dict:
            return False
        done_token = done.get("encrypted_content")
        final_token = final.get("encrypted_content")
        if (type(done_token) is not str or type(final_token) is not str
                or not done_token or len(done_token) != len(final_token)):
            return False
        if not exact_json({**done, "encrypted_content": final_token}, final):
            return False
    return True


def without_empty_output_metadata(items):
    """Independently validate each closed item before a diagnostic-only projection."""
    projected = []
    for item in items:
        opening = {name: item[name] for name in ("id", "type", "name", "call_id", "role") if name in item}
        StreamItem(opening).close(item)
        if item["type"] == "message" and "content" in item:
            item = {**item, "content": [
                {key: value for key, value in part.items()
                 if not (key in ("annotations", "logprobs") and value == [])}
                for part in item["content"]
            ]}
        projected.append(item)
    return projected


PAYLOAD_FIELDS = {
    "message": {"content": "public_output"},
    "function_call": {"name": "tool_name", "call_id": "tool_call_id", "arguments": "tool_argument_value"},
    "reasoning": {"summary": "reasoning_summary", "content": "reasoning_content",
                  "encrypted_content": "reasoning_opaque_payload"},
}
PAYLOAD_REASONS = set().union(*(fields.values() for fields in PAYLOAD_FIELDS.values())) | {
    "tool_argument_format", "reasoning_opaque_added", "reasoning_opaque_removed",
    "reasoning_opaque_representation", "other_output_structure",
}
MISSING_FIELD = object()


class PayloadMismatch(ResponseStop):
    """Rejected payload; the diagnostic receives only fixed field categories."""

    def __init__(self, fields):
        self.fields = tuple(sorted(set(fields) & PAYLOAD_REASONS))
        super().__init__(ResponseReason.PAYLOAD)


def argument_format_only(old, new):
    try:
        previous, received = unpack(old), unpack(new)
        return type(previous) is dict and type(received) is dict and exact_json(previous, received)
    except (TypeError, ValueError, RecursionError):
        return False


def payload_mismatch_fields(expected, actual):
    fields = set()
    other_structure = False
    for original, received in zip(expected, actual):
        mapping = PAYLOAD_FIELDS[original["type"]]
        for key, label in mapping.items():
            old, new = original.get(key, MISSING_FIELD), received.get(key, MISSING_FIELD)
            if exact_json(old, new):
                continue
            if key == "arguments" and argument_format_only(old, new):
                label = "tool_argument_format"
            elif key == "encrypted_content":
                old_present = type(old) is str and bool(old)
                new_present = type(new) is str and bool(new)
                old_empty = old is MISSING_FIELD or old is None or old == ""
                new_empty = new is MISSING_FIELD or new is None or new == ""
                if old_empty and new_present:
                    label = "reasoning_opaque_added"
                elif old_present and new_empty:
                    label = "reasoning_opaque_removed"
                elif old_empty and new_empty:
                    label = "reasoning_opaque_representation"
            fields.add(label)
        other_structure |= not exact_json(
            {key: value for key, value in original.items() if key not in mapping},
            {key: value for key, value in received.items() if key not in mapping},
        )
    if fields and other_structure:
        fields.add("other_output_structure")
    return fields


def classify_terminal_mismatch(completed, terminal):
    """Return a fixed error for already-rejected snapshots; never decide acceptance."""
    if type(terminal) is not list:
        return ResponseStop(ResponseReason.OUTPUT_STRUCTURE)
    if len(terminal) != len(completed):
        return ResponseStop(ResponseReason.CARDINALITY)
    if any(type(item) is not dict for item in terminal):
        return ResponseStop(ResponseReason.OUTPUT_STRUCTURE)
    expected_ids = [(item["id"], item["type"]) for item in completed]
    actual_ids = [(item.get("id"), item.get("type")) for item in terminal]
    if any(type(value) is not str for pair in actual_ids for value in pair):
        return ResponseStop(ResponseReason.OUTPUT_IDENTITY)
    if actual_ids != expected_ids:
        reason = ResponseReason.OUTPUT_ORDER if sorted(actual_ids) == sorted(expected_ids) else ResponseReason.OUTPUT_IDENTITY
        return ResponseStop(reason)
    try:
        expected = without_empty_output_metadata(completed)
        actual = without_empty_output_metadata(terminal)
    except (ValueError, TypeError, KeyError):
        return ResponseStop(ResponseReason.OUTPUT_STRUCTURE)
    if exact_json(expected, actual):
        return ResponseStop(ResponseReason.EMPTY_METADATA)
    fields = payload_mismatch_fields(expected, actual)
    return PayloadMismatch(fields) if fields else ResponseStop(ResponseReason.OUTPUT_STRUCTURE)


def incomplete_reason(response):
    details = response.get("incomplete_details") if type(response) is dict else None
    reason = details.get("reason") if type(details) is dict else None
    if reason == "max_output_tokens":
        return ResponseReason.OUTPUT_LIMIT
    if reason == "content_filter":
        return ResponseReason.CONTENT_FILTER
    return ResponseReason.INCOMPLETE


PROVIDER_ERROR_CODES = {
    "server_error": ResponseReason.FAILED_SERVER,
    "rate_limit_exceeded": ResponseReason.FAILED_THROTTLED,
    "no_capacity": ResponseReason.FAILED_CAPACITY,
    "invalid_prompt": ResponseReason.FAILED_REQUEST,
    "forbidden": ResponseReason.FAILED_FORBIDDEN,
}
PROVIDER_ERROR_TYPES = {
    "server_error": ResponseReason.FAILED_SERVER,
    "too_many_requests": ResponseReason.FAILED_THROTTLED,
    "user_error": ResponseReason.FAILED_REQUEST,
    "forbidden": ResponseReason.FAILED_FORBIDDEN,
}


def provider_error_reason(error, fallback):
    if type(error) is not dict:
        return fallback
    code, kind = error.get("code"), error.get("type")
    if type(code) is str and code in PROVIDER_ERROR_CODES:
        return PROVIDER_ERROR_CODES[code]
    return PROVIDER_ERROR_TYPES.get(kind, fallback) if type(kind) is str else fallback


def error_event_reason(event):
    error = event.get("error")
    return provider_error_reason(error if type(error) is dict else event, ResponseReason.ERROR_EVENT)


def read_to_end(raw):
    """Judge an unfinished response by its start and ending only.

    Azure closes the last item as incomplete first, and may still send [DONE] afterwards.
    """
    events = []
    for event in stream_events(raw):
        events.append(event)
        if event["type"] in ("error", "response.failed", "response.incomplete"):
            return events if len(events) == 1 else [events[0], event]
    return events


def attest_stream(raw, *, require_exact_terminal=False):
    terminal_matches = exact_json if require_exact_terminal else matching_terminal_output
    response_id = None
    terminal = None
    model = None
    opened = {}
    finished = {}
    ids = set()
    for event in read_to_end(raw):
        kind = event["type"]
        if response_id is None:
            if kind == "error":
                raise ResponseStop(error_event_reason(event))
            created = event.get("response")
            if (kind != "response.created" or type(created) is not dict
                    or type(created.get("id")) is not str or not created["id"]
                    or created.get("model") not in SERVING_MODELS or created.get("output") != []):
                raise ResponseStop(ResponseReason.START)
            response_id = created["id"]
            model = created["model"]
            if event.get("response_id", response_id) != response_id:
                raise ResponseStop(ResponseReason.IDENTITY)
            continue
        if event.get("response_id", response_id) != response_id:
            raise ResponseStop(ResponseReason.IDENTITY)
        if kind == "error":
            raise ResponseStop(error_event_reason(event))
        if kind in ("response.incomplete", "response.failed"):
            stopped = event.get("response")
            if type(stopped) is not dict or stopped.get("id") != response_id or stopped.get("model") != model:
                raise ResponseStop(ResponseReason.IDENTITY)
            if kind == "response.incomplete":
                reason = incomplete_reason(stopped)
            else:
                reason = provider_error_reason(stopped.get("error"), ResponseReason.FAILED)
            raise ResponseStop(reason)
        if kind in ("response.in_progress", "response.queued", "response.completed"):
            terminal = event.get("response")
            if type(terminal) is not dict or terminal.get("id") != response_id or terminal.get("model") != model:
                raise ResponseStop(ResponseReason.IDENTITY)
            if kind == "response.completed":
                if len(finished) != len(opened):
                    raise ResponseStop(ResponseReason.ITEMS_UNFINISHED)
                completed = [finished[j] for j in sorted(finished)]
                output = terminal.get("output")
                if not terminal_matches(completed, output):
                    raise classify_terminal_mismatch(completed, output)
            else:
                if opened or terminal.get("output") != []:
                    raise ResponseStop(ResponseReason.PROGRESS)
                terminal = None
            continue
        index = event.get("output_index")
        if type(index) is not int or index < 0:
            raise ResponseStop(ResponseReason.EVENT_INDEX)
        if kind == "response.output_item.added":
            item = StreamItem(event.get("item"))
            item_id = item.opening["id"]
            if index != len(opened) or item_id in ids:
                raise ResponseStop(ResponseReason.ITEM_ORDER)
            ids.add(item_id)
            opened[index] = item
        elif index not in opened:
            raise ResponseStop(ResponseReason.ITEM_UNOPENED)
        elif kind == "response.output_item.done":
            item = event.get("item")
            opened[index].close(item)
            finished[index] = item
        else:
            opened[index].detail(event, kind)
    if terminal is None:
        raise ResponseStop(ResponseReason.NO_COMPLETION)
    if terminal.get("status") == "incomplete" or terminal.get("incomplete_details"):
        raise ResponseStop(incomplete_reason(terminal))
    if terminal.get("status") == "failed" or terminal.get("error"):
        raise ResponseStop(provider_error_reason(terminal.get("error"), ResponseReason.FAILED))
    if (terminal.get("model") not in SERVING_MODELS or terminal.get("status") != "completed"
            or terminal.get("store") is True
            or terminal.get("service_tier") not in (None, "default")):
        raise ResponseStop(ResponseReason.ENVELOPE)
    reasoning = terminal.get("reasoning")
    usage = terminal.get("usage")
    if type(reasoning) is not dict or reasoning.get("effort") != "high" or type(usage) is not dict:
        raise ResponseStop(ResponseReason.EFFORT_OR_USAGE)
    a, b, total = (usage.get(name) for name in ("input_tokens", "output_tokens", "total_tokens"))
    if (any(type(n) is not int for n in (a, b, total)) or not 0 < a <= MAX_INPUT_TOKENS
            or not 0 < b <= MAX_OUTPUT_TOKENS or total != a + b):
        raise ResponseStop(ResponseReason.USAGE)
    return response_id, {"input_tokens": a, "output_tokens": b}


class Ledger:
    """A caller runs slots sequentially and never reopens a claimed run."""

    def __init__(self, claims, cap):
        if type(cap) is not Decimal or not cap.is_finite() or not 0 < cap <= PROPOSED_CAP:
            raise ValueError("invalid authorized cap")
        self.claims = claims
        make_directory(self.claims)
        self.cap = cap
        self.cost = Decimal("0")
        self.reserved = Decimal("0")
        self.slot = 0
        self.count = 0
        self.pending = False
        self.stopped = False
        self.stop_reason = None
        self.requests = set()
        self.responses = set()

    def record(self, name, fields):
        publish(self.claims / name, (json.dumps(fields, separators=(",", ":")) + "\n").encode("ascii"))

    def start_slot(self):
        if self.pending or self.stopped or self.slot >= SLOT_LIMIT:
            raise ValueError("unexpected slot")
        self.slot += 1
        self.count = 0
        self.requests.clear()
        self.record(f"{self.slot}.slot", {"slot": self.slot})

    def reserve(self, body):
        if self.slot == 0 or self.pending or self.stopped:
            raise RequestStop(RequestReason.SLOT_STATE)
        if self.count >= CALL_LIMIT:
            raise RequestStop(RequestReason.CALL_LIMIT)
        amount = reservation(len(body))
        if self.cost + amount > self.cap:
            raise RequestStop(RequestReason.BUDGET)
        digest = sha256(body).digest()
        if digest in self.requests:
            raise RequestStop(RequestReason.REPLAY)
        self.requests.add(digest)
        self.count += 1
        self.cost += amount
        self.reserved = amount
        self.pending = True
        try:
            self.record(f"{self.slot}.{self.count}.claim", {"maximum_usd": str(amount)})
        except OSError:
            raise RequestStop(RequestReason.CLAIM_WRITE) from None

    def finish(self, usage, *, reason=None, response_id=None, reported=Decimal(0)):
        """Only an accepted response lowers its reservation. A higher charge always counts and stops the run."""
        if not self.pending:
            raise ValueError("no reserved request")
        if usage is None:
            charge = max(self.reserved, reported)
            self.stopped = True
            self.stop_reason = reason if reason in FAILURE_REASONS else "other_response_validation"
        else:
            charge = quote(usage["input_tokens"], usage["output_tokens"])
        if charge > self.reserved:
            self.stopped = True
            self.stop_reason = "charge_above_reservation"
        self.cost += charge - self.reserved
        fields = {"status": "unreconciled", "reason": self.stop_reason} if usage is None else {"status": "received", "usage": usage}
        fields["maximum_usd"] = str(charge)
        if response_id is not None:
            fields["response_id"] = response_id
        self.record(f"{self.slot}.{self.count}.status", fields)
        self.pending = False


def exchange(body, url, key, opener):
    request = Request(url, data=body, method="POST",
                      headers={"api-key": key, "Content-Type": "application/json",
                               "Accept": "text/event-stream"})
    try:
        with opener.open(request, timeout=LUNA_RESPONSE_SECONDS) as response:
            if response.status != 200 or response.headers.get_content_type() != "text/event-stream":
                raise TransportStop("unexpected_http_envelope")
            return response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        try:
            error.close()
        except (OSError, HTTPException):
            pass
        raise TransportStop(HTTP_REASONS.get(error.code, "other_http_error")) from None
    except URLError as error:
        reason = "timeout" if isinstance(error.reason, TimeoutError) else "transport"
        raise TransportStop(reason) from None


def guarded_call(raw, alias, ledger, send, observe=None, *, allowed=None):
    body = prepare_request(raw, alias, allowed=allowed)
    ledger.reserve(body)
    phase, response, response_id = "transport", b"", None
    try:
        response = send(body)
        phase = "response"
        response_id, usage = attest_stream(response)
        if response_id in ledger.responses:
            raise ResponseStop(ResponseReason.REPLAY)
        phase = "announcement"
        if observe is not None:
            observe(response)
    except (OSError, HTTPException, ValueError, RecursionError, KeyError, TypeError) as error:
        if phase == "transport":
            reason = error.reason if isinstance(error, TransportStop) else (
                "timeout" if isinstance(error, TimeoutError) else "transport"
            )
        elif phase == "response":
            if isinstance(error, ResponseStop):
                reason = error.reason.value
            elif isinstance(error, RecursionError):
                reason = ResponseReason.NESTING.value
            else:
                reason = ResponseReason.VALIDATOR_ERROR.value
        else:
            reason = "tool_or_public_announcement_validation"
        if response_id is not None:
            ledger.responses.add(response_id)
        ledger.finish(None, reason=reason, response_id=response_id, reported=reported_charge(stream_documents(response)))
        raise ValueError("Azure response not reconciled") from None
    ledger.responses.add(response_id)
    ledger.finish(usage, response_id=response_id)
    if ledger.stopped:
        raise ValueError("Azure charge above its reservation")
    return response


class BrokerHandler(BaseHTTPRequestHandler):
    """Accept only one bounded Responses POST from the isolated loopback bridge."""

    def log_message(self, *_args):
        pass

    def deny(self, reason, message):
        ledger = self.server.ledger
        ledger.stopped = True
        if ledger.stop_reason is None:
            ledger.stop_reason = reason
        self.send_error(400, message)

    def do_POST(self):
        lengths = self.headers.get_all("Content-Length", ())
        if (self.path != PATH or len(lengths) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}", lengths[0])
                or self.headers.get("Transfer-Encoding") is not None):
            self.deny("broker_request_shape", "Request denied")
            return
        if int(lengths[0]) > MAX_REQUEST_BYTES:
            self.deny(RequestReason.BODY_SIZE.value, "Request denied")
            return
        try:
            self.connection.settimeout(10)
            body = self.rfile.read(int(lengths[0]))
        except TimeoutError:
            self.deny("broker_request_read_timeout", "Request stopped")
            return
        except (OSError, HTTPException):
            self.deny("broker_request_read", "Request stopped")
            return
        if len(body) != int(lengths[0]):
            self.deny("broker_request_truncated", "Request stopped")
            return
        try:
            stream = guarded_call(body, self.server.alias, self.server.ledger, self.server.send, self.server.observe,
                                  allowed=self.server.allowed)
        except RequestStop as error:
            self.deny(error.reason.value, "Request stopped")
            return
        except (OSError, HTTPException, ValueError, RecursionError):
            # A rejected completion never triggers a retry with the upstream key.
            self.deny("broker_request_rejected", "Request stopped")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(stream)))
        self.end_headers()
        self.wfile.write(stream)


class UnixBroker(socketserver.UnixStreamServer):
    def __init__(self, path, alias, ledger, send, observe=None, *, allowed=None):
        self.alias = alias
        self.ledger = ledger
        self.send = send
        self.observe = observe
        self.allowed = allowed
        super().__init__(str(path), BrokerHandler)
        os.chmod(path, 0o600)

    def handle_error(self, *_args):
        self.ledger.stopped = True
        if self.ledger.stop_reason is None:
            self.ledger.stop_reason = "broker_connection_error"
