"""Project exact-revision Codex post-request metadata without opening rollouts."""

from __future__ import annotations

import json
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
from .provenance_runtime import _AGENTS, _MAX_TIME_MS, _match, _metadata_only, _receipt

_TURN = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_OUTCOMES = {"completed": "succeeded", "failed": "failed", "cancelled": "aborted"}
_USAGE_FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens")


def _tokens(usage: Any) -> dict[str, int] | None:
    if not isinstance(usage, dict):
        return None
    counts = [usage.get(field) for field in _USAGE_FIELDS]
    # Unlike historical rollout deltas, the hook reports one provider response.
    if not all(type(count) is int and 0 <= count < 2**40 for count in counts):
        return None
    total_in, cached, cache_write, total_out, reasoning = counts
    if cached > total_in or reasoning > total_out:
        return None
    return {
        "input": total_in - cached,
        "cache_read": cached,
        "cache_write": cache_write,
        "output": total_out - reasoning,
        "reasoning": reasoning,
    }


def _attempt(
    attempt: Any,
    root: str,
    worktree: Path,
    parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
) -> tuple[tuple[str, int], dict[str, Any]] | None:
    event = attempt.get("post_model_request") if isinstance(attempt, dict) else None
    if not isinstance(event, dict) or event.get("hook_event_name") != "PostModelRequest":
        raise ValueError("Invalid Codex attempt metadata")
    thread, turn, request = event.get("thread_id"), event.get("turn_id"), event.get("request_id")
    number = event.get("attempt_number")
    if (
        event.get("session_id") != root
        or event.get("cwd") != str(worktree)
        or not _match(thread, EXTERNAL_UUID_RE)
        or not _match(turn, _TURN)
        or not _match(request, EXTERNAL_UUID_RE)
        or type(number) is not int
        or not 1 <= number < 2**32
    ):
        raise ValueError("Unbound Codex thread, worktree or attempt")
    if event.get("kind") in ("ForegroundCompaction", "BackgroundCompaction"):
        return None
    status = event.get("status")
    if event.get("kind") != "Sampling" or not isinstance(status, str) or status not in _OUTCOMES:
        raise ValueError("Unknown Codex sampling outcome")
    timing = attempt.get("time")
    created = timing.get("created") if isinstance(timing, dict) else None
    done = timing.get("completed") if isinstance(timing, dict) else None
    if type(created) is not int or type(done) is not int or not 0 < created <= done <= _MAX_TIME_MS:
        raise ValueError("Codex receipt attempt has no valid terminal time")

    usage = event.get("token_usage")
    requested = attempt.get("requested_model")
    for value, fields in (
        (attempt, ("time", "requested_model", "post_model_request")),
        (timing, ("created", "completed")),
        (event, (
            "hook_event_name", "kind", "request_id", "attempt_number", "session_id", "thread_id",
            "turn_id", "cwd", "agent_type", "model", "status", "token_usage",
        )),
        (usage, (*_USAGE_FIELDS, "total_tokens")),
        (requested, ("provider", "id", "effort")),
    ):
        _metadata_only(value, fields)
    agent = event.get("agent_type")
    row = make_external_row(
        client="codex",
        session_key=thread,
        turn_key=f"{request}:{number}",
        agent=agent if isinstance(agent, str) and agent in _AGENTS else "unknown",
        ref=sanitize_external_model_ref("unknown", event.get("model"), None, parse_ref=parse_ref),
        outcome=_OUTCOMES[status],
        failure_category=None,
        created_ms=created,
        done_ms=done,
        tokens=_tokens(usage),
    )
    row.update(
        turn_key=turn,
        requested=sanitize_external_model_ref(
            requested.get("provider"), requested.get("id"), requested.get("effort"), parse_ref=parse_ref,
        ) if isinstance(requested, dict) else None,
    )
    return (request, number), row


def collect_codex_receipt(
    env: Mapping[str, str],
    *,
    worktree: Path,
    head_sha: str,
    since_ms: int | None,
    parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
) -> dict[str, Any]:
    root = env.get("CODEX_THREAD_ID")
    if not _match(root, EXTERNAL_UUID_RE):
        return {"found": False, "reason": "telemetry_unavailable"}
    sessions: dict[str, dict[str, Any]] = {root: {"parent_id": None}}
    rows: dict[tuple[str, int], dict[str, Any]] = {}
    claims: dict[tuple[str, int], str] = {}
    try:
        for attempt in _receipt(env, client="codex", root=root, worktree=worktree, head_sha=head_sha):
            parsed = _attempt(attempt, root, worktree, parse_ref)
            if parsed is None:
                continue
            identity, row = parsed
            claim = json.dumps(attempt, sort_keys=True, separators=(",", ":"))
            if identity in claims and claims[identity] != claim:
                raise ValueError("Conflicting Codex receipt attempts")
            claims[identity] = claim
            rows[identity] = row
            thread = row["session_id"]
            sessions[thread] = {"parent_id": None if thread == root else root}
    except (ValueError, RecursionError):
        return {"found": False, "reason": "telemetry_unavailable"}
    return finalize_external_collection(
        {"found": True, "roots": [root], "sessions": sessions, "rows": [rows[key] for key in sorted(rows)]},
        since_ms=since_ms,
    )
