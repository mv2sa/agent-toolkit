"""Validate stock OpenCode JSONL for an isolated benchmark.

Use only the fixed reason codes in receipts. The caller keeps the raw stream
in the private per-slot transcript.
"""

import json
from enum import StrEnum
from itertools import groupby


MAX_BYTES = 8 * 1024 * 1024
MAX_RECORDS = 512


class CaptureReason(StrEnum):
    PROCESS_EXIT = "process_exit"
    OUTPUT_FRAMING = "output_framing"
    RECORD_LIMIT = "record_limit"
    RECORD_ENCODING = "record_encoding"
    RECORD_JSON = "record_json"
    RECORD_SHAPE = "record_shape"
    CLI_ERROR_EVENT = "cli_error_event"
    MISSING_START = "missing_start"
    RECORD_ORDER = "record_order"
    STEP_BINDING = "step_binding"
    EVENT_KIND = "event_kind"
    EVENT_INTERVAL = "event_interval"
    TOOL_SHAPE = "tool_shape"
    TOOL_STATUS = "tool_status"
    TOOL_EXIT = "tool_exit"
    INCOMPLETE_FINISH = "incomplete_finish"


class CaptureError(ValueError):
    def __init__(self, reason: CaptureReason):
        self.reason = CaptureReason(reason)
        super().__init__(self.reason.value)


class BindingReason(StrEnum):
    TURN_COUNT = "turn_count"
    EVENT_COUNT = "event_count"
    EVENT_ORDER = "event_order"
    PUBLIC_TEXT = "public_text"
    TOOL_IDENTITY = "tool_identity"
    TOOL_NAME = "tool_name"
    TOOL_ARGUMENTS = "tool_arguments"


def unique_keys(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise CaptureError(CaptureReason.RECORD_JSON)
    return value


def deny_number(_):
    raise CaptureError(CaptureReason.RECORD_JSON)


def interval(stamps, start, end, step_start):
    if (type(stamps) is not dict or type(stamps.get("start")) is not int or type(stamps.get("end")) is not int
            or not step_start <= stamps["start"] <= stamps["end"] <= end):
        raise CaptureError(CaptureReason.EVENT_INTERVAL)
    return stamps["start"] - start, stamps["end"] - start


def tool_effect(part, origin, timestamp, step_start):
    state = part.get("state")
    if type(part.get("tool")) is not str or type(state) is not dict or type(state.get("input")) is not dict:
        raise CaptureError(CaptureReason.TOOL_SHAPE)
    started, ended = interval(state.get("time"), origin, timestamp, step_start)
    status = state.get("status")
    if status == "error":
        exit_status = 1
    elif status == "completed" and part["tool"] == "shell":
        wrapper = state.get("metadata")
        metadata = wrapper.get("metadata") if type(wrapper) is dict else None
        exit_status = metadata.get("exit") if type(metadata) is dict else None
        if type(exit_status) is not int or not 0 <= exit_status <= 255:
            raise CaptureError(CaptureReason.TOOL_EXIT)
    elif status == "completed":
        exit_status = 0
    else:
        raise CaptureError(CaptureReason.TOOL_STATUS)
    return {"kind": "tool", "start": started, "end": ended, "tool": part["tool"],
            "call_id": part["id"], "exit": exit_status, "input": state["input"], "output": state.get("output")}


def capture(raw, returncode):
    """Return in-memory events, elapsed milliseconds, and the completed step count."""
    if returncode != 0:
        raise CaptureError(CaptureReason.PROCESS_EXIT)
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES or not raw.endswith(b"\n"):
        raise CaptureError(CaptureReason.OUTPUT_FRAMING)
    if raw.count(b"\n") > MAX_RECORDS:
        raise CaptureError(CaptureReason.RECORD_LIMIT)
    try:
        # JSONL uses LF. Unicode line separators inside strings are valid data.
        lines = raw[:-1].decode("utf-8").split("\n")
    except UnicodeDecodeError:
        raise CaptureError(CaptureReason.RECORD_ENCODING) from None
    session = None
    previous = -1
    message = None
    step_start = None
    turns = 0
    reason = None
    used = set()
    evidence = []
    for line in lines:
        try:
            event = json.loads(line, object_pairs_hook=unique_keys, parse_constant=deny_number)
        except (ValueError, RecursionError):
            raise CaptureError(CaptureReason.RECORD_JSON) from None
        if type(event) is not dict or type(event.get("timestamp")) is not int:
            raise CaptureError(CaptureReason.RECORD_SHAPE)
        timestamp = event["timestamp"]
        kind = event.get("type")
        if kind == "error":
            raise CaptureError(CaptureReason.CLI_ERROR_EVENT)
        if session is None:
            if kind != "step_start" or type(event.get("sessionID")) is not str or not event["sessionID"]:
                raise CaptureError(CaptureReason.MISSING_START)
            session = event["sessionID"]
            origin = timestamp
        part = event.get("part")
        if (timestamp < previous or event.get("sessionID") != session or type(part) is not dict
                or part.get("sessionID") != session or type(part.get("messageID")) is not str
                or type(part.get("id")) is not str or part["id"] in used):
            raise CaptureError(CaptureReason.RECORD_ORDER)
        previous = timestamp
        used.add(part["id"])
        if kind == "step_start" and message is None and reason in (None, "tool-calls"):
            message = part["messageID"]
            turns += 1
            step_start = timestamp
        elif message != part["messageID"]:
            raise CaptureError(CaptureReason.STEP_BINDING)
        elif kind == "step_finish":
            message = None
            reason = part.get("reason")
        elif kind == "text" and type(part.get("text")) is str:
            started, ended = interval(part.get("time"), origin, timestamp, step_start)
            evidence.append({"turn": turns, "kind": "public", "start": started, "end": ended, "text": part["text"]})
        elif kind == "tool_use":
            evidence.append({"turn": turns, **tool_effect(part, origin, timestamp, step_start)})
        elif kind != "reasoning":
            raise CaptureError(CaptureReason.EVENT_KIND)
    if message is not None or reason != "stop":
        raise CaptureError(CaptureReason.INCOMPLETE_FINISH)
    return evidence, previous - origin, turns


def binding_failure(evidence, announced, observed_turns, exact_json):
    """Bind tool IDs within each contiguous tool group, preserving public and turn order."""
    if len(announced) != observed_turns:
        return BindingReason.TURN_COUNT
    chronological = [(turn, entry) for turn, entries in enumerate(announced, 1) for entry in entries]
    if len(evidence) != len(chronological):
        return BindingReason.EVENT_COUNT
    groups = [(turn, entry[0]) for turn, entry in chronological]
    if [(item["turn"], item["kind"]) for item in evidence] != groups:
        return BindingReason.EVENT_ORDER
    observed_ids = [item.get("call_id") for item in evidence if item["kind"] == "tool"]
    expected_ids = [entry[3] for _, entry in chronological if entry[0] == "tool"]
    for ids in (observed_ids, expected_ids):
        if any(type(call_id) is not str or not call_id for call_id in ids) or len(set(ids)) != len(ids):
            return BindingReason.TOOL_IDENTITY

    ordered = zip(groups, evidence, chronological)
    for (_, kind), group in groupby(ordered, key=lambda pair: pair[0]):
        if kind == "public":
            if any(item["text"] != expected[1] for _, item, (_, expected) in group):
                return BindingReason.PUBLIC_TEXT
        else:
            captured_calls, expected_calls = {}, {}
            for _, item, (_, expected) in group:
                captured_calls[item["call_id"]] = item
                expected_calls[expected[3]] = expected
            if captured_calls.keys() != expected_calls.keys():
                return BindingReason.TOOL_IDENTITY
            for call_id, (_, name, arguments, _) in expected_calls.items():
                item = captured_calls[call_id]
                captured = item["input"]
                if item["tool"] != name:
                    return BindingReason.TOOL_NAME
                if any(key not in captured or not exact_json(captured[key], value) for key, value in arguments.items()):
                    return BindingReason.TOOL_ARGUMENTS
    return None
