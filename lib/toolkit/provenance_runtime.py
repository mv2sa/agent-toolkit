"""Read revision-scoped, metadata-only receipts from the invoking client host."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from .provenance_adapters import finalize_external_collection, make_external_row, sanitize_external_model_ref

RECEIPT_ENV = "TOOLKIT_PROVENANCE_RECEIPT"
_MAX_BYTES = 64 * 1024
_MAX_ATTEMPTS = 128
_SESSION = re.compile(r"ses_[A-Za-z0-9]{8,64}")
_MESSAGE = re.compile(r"msg_[A-Za-z0-9]{8,64}")
_TOKEN_FIELDS = ("input", "output", "reasoning", "cache_read", "cache_write")
_AGENTS = frozenset({"build", "plan", "reviewer", "security-reviewer", "architect", "explorer", "artist"})
_MAX_TIME_MS = 253402300799000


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


def _opencode_attempt(
    attempt: Any, root: str, parse_ref: Callable[[dict[str, Any]], dict[str, str] | None]
) -> tuple[dict[str, Any], str | None]:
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
    created = timing.get("created") if isinstance(timing, dict) else None
    done = timing.get("completed") if isinstance(timing, dict) else None
    if type(created) is not int or type(done) is not int or not 0 < created <= done <= _MAX_TIME_MS:
        raise ValueError("OpenCode receipt step has no valid terminal time")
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
        # Totals and coarse rounding must stay within the consumer's safe integer range.
        if all(type(value) is int and 0 <= value < 2**40 for value in values):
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
    return row, parent


def collect_opencode_receipt(
    env: Mapping[str, str],
    *,
    worktree: Path,
    head_sha: str,
    since_ms: int | None,
    parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
) -> dict[str, Any]:
    """Accept only the active OpenCode root and direct children in an exact revision receipt."""
    root = env.get("OPENCODE_SESSION_ID")
    if not _match(root, _SESSION):
        return {"found": False, "reason": "telemetry_unavailable"}
    sessions: dict[str, dict[str, Any]] = {root: {"parent_id": None}}
    rows: dict[str, dict[str, Any]] = {}
    claims: dict[str, str] = {}
    try:
        for attempt in _receipt(env, client="opencode", root=root, worktree=worktree, head_sha=head_sha):
            row, parent = _opencode_attempt(attempt, root, parse_ref)
            message_id = attempt["message"]["id"]
            # A different terminal reason or raw counter can normalize to the same row.
            claim = json.dumps(attempt, sort_keys=True, separators=(",", ":"))
            if message_id in claims and claims[message_id] != claim:
                raise ValueError("Conflicting OpenCode receipt attempts")
            claims[message_id] = claim
            rows[message_id] = row
            sessions[row["session_id"]] = {"parent_id": parent}
    except (ValueError, RecursionError):
        return {"found": False, "reason": "telemetry_unavailable"}
    return finalize_external_collection(
        {"found": True, "roots": [root], "sessions": sessions, "rows": list(rows.values())},
        since_ms=since_ms,
    )
