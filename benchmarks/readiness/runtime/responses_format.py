"""Check OpenAI Responses requests and streamed replies."""

import json
import re

from providers import request_additions
from settings import AGENT
from wire import (EFFORT, MAX_INPUT_TOKENS, MAX_OUTPUT_TOKENS, MAX_REQUEST_BYTES, MODEL, OUTPUT_INSTRUCTION, SERVED_MODEL,
                  RequestReason, RequestStop, ResponseReason, ResponseStop, billed, check_tool_names, exact_json, offered_tools,
                  reject_constant, reported_cost, sse_frames, token_count, unique_keys, unpack)


ENDPOINT = "/responses"
PATH = "/openai/v1" + ENDPOINT
# What the agent program sends. Others could add a fallback model, a plugin or a paid search.
FIELDS = {"model", "input", "tools", "tool_choice", "reasoning", "include", "max_output_tokens", "prompt_cache_key",
          "store", "stream", "service_tier", "previous_response_id", "conversation", "background"}
ADDITIONS = request_additions(AGENT)
CLIENT = {
    "package": "@opencode/ai/providers/openai-compatible/responses",
    "settings": {"baseURL": "http://127.0.0.1:18080/openai/v1", "transport": "http", "encoding": "none"},
    "body": {"reasoning": {"effort": EFFORT}, "max_output_tokens": MAX_OUTPUT_TOKENS, "store": False},
}


def first_request(text):
    """The small request that checks a provider before the study's own."""
    return {"model": MODEL, "input": [{"role": "user", "content": text}], "tools": [],
            "reasoning": {"effort": EFFORT, "summary": "auto"},
            "max_output_tokens": MAX_OUTPUT_TOKENS, "store": False, "stream": True}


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
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", alias) and alias != MODEL:
        raise RequestStop(RequestReason.ALIAS)
    try:
        data = unpack(raw)
    except (ValueError, RecursionError):
        raise RequestStop(RequestReason.JSON) from None
    if type(data) is not dict or data.get("model") != MODEL:
        raise RequestStop(RequestReason.MODEL)
    effort = data.get("reasoning")
    if type(effort) is not dict or effort.get("effort") != EFFORT:
        raise RequestStop(RequestReason.EFFORT)
    if (not set(data) <= FIELDS or data.get("stream") is not True or data.get("store") is not False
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
    names = [tool["name"] for tool in tools]
    check_tool_names(names, allowed)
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
    # Preserve the remaining native OpenCode fields; pin the deployment, tier and route.
    try:
        data = json.loads(raw, object_pairs_hook=unique_keys, parse_constant=reject_constant)
        data["tools"] = offered_tools(data["tools"], allowed)
        data["model"] = alias
        data.update(ADDITIONS)
        body = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")
    except (ValueError, RecursionError):
        raise RequestStop(RequestReason.ENCODING) from None
    if len(body) > MAX_REQUEST_BYTES:
        raise RequestStop(RequestReason.ENCODED_SIZE)
    return body


def stream_events(raw):
    sequence = -1
    ended = False
    completed = False
    for labels, data in sse_frames(raw):
        if ended:
            raise ResponseStop(ResponseReason.SSE_FRAMING)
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
    details = response.get("incomplete_details") if isinstance(response, dict) else None
    reason = details.get("reason") if isinstance(details, dict) else None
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
                    or created.get("model") != SERVED_MODEL or created.get("output") != []):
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
    if (terminal.get("model") != SERVED_MODEL or terminal.get("status") != "completed"
            or terminal.get("store") is True
            or terminal.get("service_tier") not in (None, "default")):
        raise ResponseStop(ResponseReason.ENVELOPE)
    reasoning = terminal.get("reasoning")
    usage = terminal.get("usage")
    if type(reasoning) is not dict or reasoning.get("effort") != EFFORT or type(usage) is not dict:
        raise ResponseStop(ResponseReason.EFFORT_OR_USAGE)
    a, b, total = (usage.get(name) for name in ("input_tokens", "output_tokens", "total_tokens"))
    if (any(type(n) is not int for n in (a, b, total)) or not 0 < a <= MAX_INPUT_TOKENS
            or not 0 < b <= MAX_OUTPUT_TOKENS or total != a + b):
        raise ResponseStop(ResponseReason.USAGE)
    return response_id, {"input_tokens": a, "output_tokens": b, **reported_cost(usage)}


def paid(raw):
    """What a reply cost, whether or not it is accepted."""
    def read(event):
        usage = event["response"]["usage"]
        return {"input_tokens": token_count(usage, "input_tokens"), "output_tokens": token_count(usage, "output_tokens"), **reported_cost(usage)}

    return billed(raw, read)


def announced(raw):
    """What the model said and called, in order."""
    for event in stream_events(raw):
        if event["type"] != "response.output_item.done":
            continue
        item = event["item"]
        if item["type"] == "function_call":
            yield ("tool", item["name"], json.loads(item["arguments"], object_pairs_hook=unique_keys, parse_constant=reject_constant),
                   item.get("call_id"))
        elif item["type"] == "message":
            for part in item["content"]:
                if part["type"] != "output_text":
                    raise ValueError("unusable public output item")
                yield "public", part["text"]
