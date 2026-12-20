"""Strictly read-only OpenCode V2 SQLite telemetry exporter.

Never opens the database read-write, never runs PRAGMA wal_checkpoint, and never
reads credential, env_secret, or raw message text/prompt contents.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

_SAFE_TOOL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")
_NS_SPLIT_RE = re.compile(r"[.:]")


def _sanitize_tool_id(raw: Any) -> str:
    s = str(raw or "").strip()
    return s if _SAFE_TOOL_ID_RE.fullmatch(s) else "other"


def _tool_namespace(tool_id: str) -> str:
    return _NS_SPLIT_RE.split(tool_id, maxsplit=1)[0] or "other"


def default_opencode_db() -> Path:
    xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return xdg_data / "opencode" / "opencode.db"


def export_readonly_telemetry(db_path: Path | None = None, *, days: int = 30) -> dict[str, Any]:
    path = db_path or default_opencode_db()
    if not path.is_file():
        return {"present": False, "reason": "opencode.db not found"}

    cutoff_ms = int((time.time() - days * 86400) * 1000) if days > 0 else 0
    # Strictly read-only URI connection; never invokes wal_checkpoint or writes anything.
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only = ON")
        sessions = [
            dict(r)
            for r in conn.execute(
                "SELECT id, parent_id, agent, model, time_created "
                "FROM session_v2 WHERE time_created >= ?",
                (cutoff_ms,),
            ).fetchall()
        ]
        by_id = {s["id"]: s for s in sessions}
        sids = set(by_id)

        totals = {
            "window_days": days,
            "root_sessions": sum(1 for s in sessions if not s["parent_id"]),
            "child_sessions": sum(1 for s in sessions if s["parent_id"]),
            "user_turns": 0,
            "assistant_steps": 0,
            "compactions": 0,
            "tokens_input": 0,
            "tokens_cache_read": 0,
            "tokens_cache_write": 0,
            "tokens_output": 0,
            "tokens_reasoning": 0,
        }
        by_agent: dict[str, dict[str, int]] = defaultdict(
            lambda: {
                "steps": 0,
                "tokens_input": 0,
                "tokens_cache_read": 0,
                "tokens_cache_write": 0,
                "tokens_output": 0,
                "tokens_reasoning": 0,
            }
        )
        by_model: dict[str, dict[str, int]] = defaultdict(
            lambda: {
                "steps": 0,
                "tokens_input": 0,
                "tokens_cache_read": 0,
                "tokens_cache_write": 0,
                "tokens_output": 0,
                "tokens_reasoning": 0,
            }
        )
        msg_agent: dict[str, str] = {}

        if sids:
            for row in conn.execute(
                "SELECT id, session_id, type, data FROM session_message WHERE time_created >= ?",
                (cutoff_ms,),
            ):
                if row["session_id"] not in sids:
                    continue
                mtype = row["type"]
                sess = by_id[row["session_id"]]
                if mtype == "user":
                    if not sess["parent_id"]:
                        totals["user_turns"] += 1
                    continue
                if mtype == "compaction":
                    totals["compactions"] += 1
                    continue
                if mtype != "assistant":
                    continue
                try:
                    data = json.loads(row["data"] or "{}")
                except Exception:
                    continue
                agent = str(data.get("agent") or data.get("agentID") or sess.get("agent") or "unknown")
                msg_agent[row["id"]] = agent

                model_obj = data.get("model")
                if isinstance(model_obj, dict):
                    prov = model_obj.get("providerID") or ""
                    mid = model_obj.get("id") or model_obj.get("modelID") or ""
                    var = model_obj.get("variant")
                    model_key = f"{prov}/{mid}" if prov and mid else (mid or "unknown")
                    if var:
                        model_key = f"{model_key}#{var}"
                else:
                    prov = data.get("providerID") or ""
                    mid = data.get("modelID") or data.get("model") or ""
                    model_key = f"{prov}/{mid}" if prov and mid and "/" not in str(mid) else (str(mid) or "unknown")

                tok = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
                cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
                t_in = int(tok.get("input") or 0)
                t_out = int(tok.get("output") or 0)
                t_reas = int(tok.get("reasoning") or 0)
                t_cread = int(cache.get("read") or tok.get("cacheRead") or 0)
                t_cwrite = int(cache.get("write") or tok.get("cacheWrite") or 0)

                totals["assistant_steps"] += 1
                totals["tokens_input"] += t_in
                totals["tokens_cache_read"] += t_cread
                totals["tokens_cache_write"] += t_cwrite
                totals["tokens_output"] += t_out
                totals["tokens_reasoning"] += t_reas

                for bucket, key in ((by_agent, agent), (by_model, model_key)):
                    b = bucket[key]
                    b["steps"] += 1
                    b["tokens_input"] += t_in
                    b["tokens_cache_read"] += t_cread
                    b["tokens_cache_write"] += t_cwrite
                    b["tokens_output"] += t_out
                    b["tokens_reasoning"] += t_reas

        tools_by_caller: dict[str, Counter[str]] = defaultdict(Counter)
        tool_errors: Counter[str] = Counter()
        codemode_calls: Counter[str] = Counter()
        codemode_errors: Counter[str] = Counter()
        codemode_by_ns: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "errors": 0})
        execute_parts_total = 0
        execute_parts_with_metadata = 0
        execute_parts_with_calls = 0
        subagent_targets: Counter[str] = Counter()
        subagent_new = 0
        subagent_continued = 0
        skill_calls: Counter[str] = Counter()

        if sids:
            for row in conn.execute(
                "SELECT message_id, session_id, data FROM session_part WHERE type = 'tool' AND time_created >= ?",
                (cutoff_ms,),
            ):
                if row["session_id"] not in sids:
                    continue
                caller = msg_agent.get(row["message_id"]) or str(by_id[row["session_id"]].get("agent") or "unknown")
                try:
                    d = json.loads(row["data"] or "{}")
                except Exception:
                    continue
                tname = str(d.get("tool") or d.get("name") or "unknown")
                tools_by_caller[caller][tname] += 1
                state = d.get("state") if isinstance(d.get("state"), dict) else {}
                inp = state.get("input") if isinstance(state.get("input"), dict) else {}
                meta = state.get("metadata") if isinstance(state.get("metadata"), dict) else {}
                if state.get("status") == "error" or (tname == "execute" and meta.get("error") is True):
                    tool_errors[_sanitize_tool_id(tname)] += 1
                if tname == "subagent":
                    subagent_targets[str(inp.get("agent") or "unknown")] += 1
                    if inp.get("sessionID"):
                        subagent_continued += 1
                    else:
                        subagent_new += 1
                elif tname == "skill":
                    skill_calls[str(inp.get("id") or "unknown")] += 1
                elif tname == "execute":
                    execute_parts_total += 1
                    tcalls = meta.get("toolCalls")
                    if isinstance(tcalls, list):
                        execute_parts_with_metadata += 1
                        if tcalls:
                            execute_parts_with_calls += 1
                        for tc in tcalls:
                            if not isinstance(tc, dict):
                                continue
                            clean_id = _sanitize_tool_id(tc.get("tool"))
                            ns = _tool_namespace(clean_id)
                            codemode_calls[clean_id] += 1
                            codemode_by_ns[ns]["calls"] += 1
                            if tc.get("status") == "error":
                                codemode_errors[clean_id] += 1
                                codemode_by_ns[ns]["errors"] += 1

        denom = totals["tokens_input"] + totals["tokens_cache_read"] + totals["tokens_cache_write"]
        cache_hit = round(totals["tokens_cache_read"] / denom, 4) if denom > 0 else None

        return {
            "present": True,
            "schema_version": 1,
            "totals": {**totals, "cache_hit_rate": cache_hit},
            "by_agent": dict(by_agent),
            "by_model": dict(by_model),
            "tools_by_caller": {k: dict(v.most_common(20)) for k, v in tools_by_caller.items()},
            "tool_errors": dict(tool_errors.most_common(30)),
            "codemode": {
                "execute_parts_total": execute_parts_total,
                "execute_parts_with_metadata": execute_parts_with_metadata,
                "execute_parts_with_calls": execute_parts_with_calls,
                "calls": dict(codemode_calls.most_common(30)),
                "errors": dict(codemode_errors.most_common(30)),
                "by_namespace": {
                    k: dict(v)
                    for k, v in sorted(codemode_by_ns.items(), key=lambda kv: (-kv[1]["calls"], kv[0]))[:30]
                },
            },
            "subagents": {
                "by_target": dict(subagent_targets.most_common()),
                "new_spawns": subagent_new,
                "continued_spawns": subagent_continued,
            },
            "skills": dict(skill_calls.most_common()),
        }
    finally:
        conn.close()
