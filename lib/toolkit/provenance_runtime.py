"""Read revision-scoped, metadata-only receipts from the invoking client host."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from .provenance_adapters import (
    EXTERNAL_UUID_RE,
    finalize_external_collection,
    make_external_row,
    sanitize_external_model_ref,
)

RECEIPT_ENV = "TOOLKIT_PROVENANCE_RECEIPT"
_MAX_BYTES = 64 * 1024
_MAX_ATTEMPTS = 128
_SESSION = re.compile(r"ses_[A-Za-z0-9]{8,64}")
_MESSAGE = re.compile(r"msg_[A-Za-z0-9]{8,64}")
_TOKEN_FIELDS = ("input", "output", "reasoning", "cache_read", "cache_write")
_AGENTS = frozenset({"build", "plan", "reviewer", "security-reviewer", "architect", "explorer", "artist"})
_MAX_TIME_MS = 253402300799000


def active_receipt_client(env: Mapping[str, str]) -> str | None:
    if env.get("OPENCODE_SESSION_ID"):
        return "opencode"
    if env.get("ANTIGRAVITY_ROOT_CONVERSATION_ID") or env.get("ANTIGRAVITY_CONVERSATION_ID"):
        return "antigravity"
    return None


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate provenance receipt key")
        obj[key] = value
    return obj


def _receipt(
    env: Mapping[str, str], *, client: str, root: str, worktree: Path, head_sha: str
) -> list[Any]:
    raw = env.get(RECEIPT_ENV, "")
    if not raw or len(raw) > _MAX_BYTES or len(raw.encode()) > _MAX_BYTES:
        raise ValueError("Missing or oversized provenance receipt")
    receipt = json.loads(raw, object_pairs_hook=_unique_object)
    if (
        not isinstance(receipt, dict)
        or type(receipt.get("version")) is not int
        or receipt["version"] != 1
        or receipt.get("client") != client
        or receipt.get("root_session_id") != root
        or receipt.get("worktree") != str(worktree)
        or receipt.get("head_sha") != head_sha
    ):
        raise ValueError("Provenance receipt does not match the client, session, worktree and revision")
    attempts = receipt.get("attempts")
    if not isinstance(attempts, list) or not 1 <= len(attempts) <= _MAX_ATTEMPTS:
        raise ValueError("Missing or oversized provenance receipt attempt list")
    return attempts


def _match(value: Any, pattern: re.Pattern[str]) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _metadata_only(value: Any, fields: tuple[str, ...]) -> None:
    if isinstance(value, dict) and value.keys() - fields:
        raise ValueError("Unexpected receipt metadata field")


def _time_window(value: Any) -> tuple[int, int]:
    created = value.get("created") if isinstance(value, dict) else None
    done = value.get("completed") if isinstance(value, dict) else None
    if type(created) is not int or type(done) is not int or not 0 < created <= done <= _MAX_TIME_MS:
        raise ValueError("Receipt step has no valid terminal time")
    return created, done


def _counter(value: Any) -> int | None:
    # Totals and coarse rounding must stay within the consumer's safe integer range.
    return value if type(value) is int and 0 <= value < 2**40 else None


def _opencode_attempt(
    attempt: Any, root: str, parse_ref: Callable[[dict[str, Any]], dict[str, str] | None]
) -> tuple[str, dict[str, Any], str | None]:
    if not isinstance(attempt, dict):
        raise ValueError("Invalid OpenCode receipt attempt")
    sid, parent = attempt.get("session_id"), attempt.get("parent_id")
    message = attempt.get("message")
    if (
        not _match(sid, _SESSION)
        or "parent_id" not in attempt
        or (sid == root and parent is not None)
        or (sid != root and parent != root)
        or not isinstance(message, dict)
        or message.get("type") != "assistant"
        or not _match(message.get("id"), _MESSAGE)
        or not _match(attempt.get("turn_id"), _MESSAGE)
    ):
        raise ValueError("Unbound OpenCode session or assistant step")
    timing = message.get("time")
    created, done = _time_window(timing)
    error = message.get("error")
    error_type = error.get("type") if isinstance(error, dict) else None
    finish = message.get("finish")
    if error_type == "aborted" or finish == "aborted":
        outcome = "aborted"
    elif error is not None or finish in ("error", "content-filter"):
        outcome = "failed"
    elif finish in ("stop", "length", "tool-calls"):
        outcome = "succeeded"
    elif finish == "unknown":
        outcome = "unknown"
    else:
        raise ValueError("OpenCode receipt step has no terminal outcome")

    def model(value: Any) -> dict[str, str] | None:
        if not isinstance(value, dict):
            return None
        return sanitize_external_model_ref(value.get("providerID"), value.get("id"), value.get("variant"), parse_ref=parse_ref)

    usage = message.get("tokens")
    cache = usage.get("cache") if isinstance(usage, dict) else None
    for value, fields in (
        (attempt, ("session_id", "parent_id", "turn_id", "requested_model", "message")),
        (message, ("id", "type", "agent", "model", "time", "finish", "error", "tokens")),
        (timing, ("created", "completed")),
        (error, ("type",)),
        (usage, ("input", "output", "reasoning", "cache")),
        (cache, ("read", "write")),
        (message.get("model"), ("providerID", "id", "variant")),
        (attempt.get("requested_model"), ("providerID", "id", "variant")),
    ):
        _metadata_only(value, fields)
    tokens = None
    if isinstance(cache, dict):
        values = [usage.get("input"), usage.get("output"), usage.get("reasoning"), cache.get("read"), cache.get("write")]
        if all(_counter(value) is not None for value in values):
            tokens = dict(zip(_TOKEN_FIELDS, values))
    agent = message.get("agent")
    row = make_external_row(
        client="opencode",
        session_key=sid,
        turn_key=message["id"],
        agent=agent if isinstance(agent, str) and agent in _AGENTS else "unknown",
        ref=model(message.get("model")) or {"provider": "unknown", "model": "unknown", "effort": "unknown"},
        outcome=outcome,
        failure_category="content-filter" if finish == "content-filter" else None,
        created_ms=created,
        done_ms=done,
        tokens=tokens,
    )
    row.update(
        receipt_outcome=outcome,
        turn_key=attempt["turn_id"],
        requested=model(attempt.get("requested_model")),
        external=None,
        error_type=error_type if isinstance(error_type, str) and outcome != "succeeded" else row["error_type"],
    )
    return message["id"], row, parent


def _agy_attempt(
    attempt: Any, root: str, parse_ref: Callable[[dict[str, Any]], dict[str, str] | None]
) -> tuple[str, dict[str, Any], str | None] | None:
    if not isinstance(attempt, dict):
        raise ValueError("Invalid agy receipt attempt")
    step = attempt.get("step_update")
    if not isinstance(step, dict):
        raise ValueError("Missing agy step metadata")
    sid, parent = step.get("conversation_id"), attempt.get("parent_id")
    index, turn = step.get("step_index"), attempt.get("turn_index")
    if (
        not _match(sid, EXTERNAL_UUID_RE)
        or "parent_id" not in attempt
        or (sid == root and parent is not None)
        or (sid != root and parent != root)
        or type(index) is not int
        or type(turn) is not int
        or not 0 <= turn < index < 2**32
    ):
        raise ValueError("Unbound agy conversation or step")
    # The CLI's result usage is conversation-wide. Only a terminal agent-response
    # step contributes; partial updates, tool steps and checkpoints never do.
    if step.get("step_type") != "agent_response" or step.get("state") == "ACTIVE":
        return None
    if step.get("state") != "DONE":
        raise ValueError("Unknown agy agent-response outcome")
    timing = attempt.get("time")
    created, done = _time_window(timing)
    usage = step.get("usage")
    for value, fields in (
        (attempt, ("parent_id", "turn_index", "time", "requested_model", "invocation_model", "agent", "step_update")),
        (step, ("conversation_id", "step_index", "step_type", "state", "usage")),
        (timing, ("created", "completed")),
        (usage, ("input_tokens", "output_tokens", "cache_read_tokens", "thinking_tokens", "total_tokens")),
        (attempt.get("requested_model"), ("id", "effort")),
    ):
        _metadata_only(value, fields)
    tokens = None
    if isinstance(usage, dict):
        reasoning = _counter(usage.get("thinking_tokens"))
        counts = {
            "input": _counter(usage.get("input_tokens")),
            "cache_read": _counter(usage.get("cache_read_tokens")),
            "cache_write": None,
            # The stream does not specify how much of nonzero thinking is included in output.
            "output": _counter(usage.get("output_tokens")) if reasoning == 0 else None,
            "reasoning": reasoning,
        }
        if any(value is not None for value in counts.values()):
            tokens = counts
    agent = attempt.get("agent")
    row = make_external_row(
        client="antigravity",
        session_key=sid,
        turn_key=str(index),
        agent=agent if isinstance(agent, str) and agent in _AGENTS else "unknown",
        ref=sanitize_external_model_ref("unknown", attempt.get("invocation_model"), None, parse_ref=parse_ref),
        outcome="succeeded",
        failure_category=None,
        created_ms=created,
        done_ms=done,
        tokens=tokens,
    )
    model = attempt.get("requested_model")
    row.update(
        turn_key=str(turn),
        requested=sanitize_external_model_ref("unknown", model.get("id"), model.get("effort"), parse_ref=parse_ref)
        if isinstance(model, dict) else None,
    )
    return row["id"], row, parent


def collect_runtime_receipt(
    env: Mapping[str, str],
    *,
    client: str,
    worktree: Path,
    head_sha: str,
    since_ms: int | None,
    parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
) -> dict[str, Any]:
    """Accept only the active root and direct children in an exact revision receipt."""
    if client == "opencode":
        root = env.get("OPENCODE_SESSION_ID")
        valid = _match(root, _SESSION)
        parse_attempt = _opencode_attempt
    elif client == "antigravity":
        current = env.get("ANTIGRAVITY_CONVERSATION_ID")
        root = env.get("ANTIGRAVITY_ROOT_CONVERSATION_ID") or current
        valid = _match(root, EXTERNAL_UUID_RE) and current in (None, "", root)
        parse_attempt = _agy_attempt
    else:
        return {"found": False, "reason": "telemetry_unavailable"}
    if not valid:
        return {"found": False, "reason": "telemetry_unavailable"}
    sessions: dict[str, dict[str, Any]] = {root: {"parent_id": None}}
    rows: dict[str, dict[str, Any]] = {}
    claims: dict[str, str] = {}
    try:
        for attempt in _receipt(env, client=client, root=root, worktree=worktree, head_sha=head_sha):
            parsed = parse_attempt(attempt, root, parse_ref)
            if parsed is None:
                continue
            message_id, row, parent = parsed
            # A different terminal reason or raw counter can normalize to the same row.
            claim = json.dumps(attempt, sort_keys=True, separators=(",", ":"))
            if message_id in claims and claims[message_id] != claim:
                raise ValueError("Conflicting provenance receipt attempts")
            claims[message_id] = claim
            rows[message_id] = row
            sessions[row["session_id"]] = {"parent_id": parent}
    except (ValueError, RecursionError):
        return {"found": False, "reason": "telemetry_unavailable"}
    return finalize_external_collection(
        {"found": True, "roots": [root], "sessions": sessions, "rows": list(rows.values())},
        since_ms=since_ms,
    )
