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

_NS_SPLIT_RE = re.compile(r"[.:]")

# Explicit allowlists of approved public tool IDs so private MCP aliases or
# internal tool names (even when syntactically valid identifiers) can never
# leak into redacted public telemetry exports.
APPROVED_PUBLIC_DIRECT_TOOLS: frozenset[str] = frozenset(
    {
        "shell",
        "read",
        "write",
        "edit",
        "patch",
        "grep",
        "glob",
        "webfetch",
        "websearch",
        "subagent",
        "skill",
        "question",
        "execute",
        "task_report",
        "task_status",
        "openchamber_render",
        "openchamber_report",
        "openchamber_secret",
        "openchamber_workflow",
    }
)

APPROVED_PUBLIC_CODEMODE_TOOLS: frozenset[str] = frozenset(
    {
        # Built-in Code Mode & OpenCode V2 core
        "search",
        "fetch",
        "classify",
        "generate_image",
        "generate_video",
        "opencode.session.create",
        "opencode.session.move",
        "opencode.session.rename",
        "opencode.worktree_create",
        "opencode.worktree_list",
        "opencode.worktree_remove",
        # OpenChamber runtime helpers
        "openchamber",
        "openchamber_memory",
        "openchamber_knowledge",
        "openchamber_render",
        "openchamber_usage",
        "openchamber_web",
        "openchamber_schedule",
        "openchamber_secret",
        "openchamber_workflow",
        # Public documentation & code-search MCPs
        "context7.resolve-library-id",
        "context7.query-docs",
        "llmref.list_projects",
        "llmref.list_versions",
        "llmref.resolve_docs",
        "llmref.search_docs",
        "llmref.report_missing_docs",
        "gitmcp.fetch_generic_documentation",
        "gitmcp.search_generic_documentation",
        "gitmcp.search_generic_code",
        "gitmcp.fetch_generic_url_content",
        "gitmcp.match_common_libs_owner_repo_mapping",
        "deepwiki.read_wiki_structure",
        "deepwiki.read_wiki_contents",
        "deepwiki.ask_wiki_question",
        "deepwiki.ask_question",
        "gh_grep.searchGitHub",
        "neuledge.get_docs",
        "neuledge.search_packages",
        "neuledge.download_package",
        "chub.chub_search",
        "chub.chub_get",
        "chub.chub_list",
        "chub.chub_annotate",
        "chub.chub_feedback",
    }
)

_MAX_CODEMODE_DISPLAY = 30
TELEMETRY_SCHEMA_VERSION = 2


def _sanitize_direct_tool_id(raw: Any) -> str:
    s = str(raw or "").strip()
    return s if s in APPROVED_PUBLIC_DIRECT_TOOLS else "other"


def _sanitize_codemode_tool_id(raw: Any) -> str:
    s = str(raw or "").strip()
    return s if s in APPROVED_PUBLIC_CODEMODE_TOOLS else "other"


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
                if not isinstance(data, dict):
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
        direct_tool_calls: Counter[str] = Counter()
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

        # Project only non-sensitive structural fields in SQL so execute code,
        # arbitrary tool inputs, URLs, and error bodies are never retrieved.
        # Filter with json_valid/json_type to skip malformed or non-object rows.
        part_query = """
            SELECT
                message_id,
                session_id,
                COALESCE(json_extract(data, '$.tool'), json_extract(data, '$.name')) AS tool_name,
                json_extract(data, '$.state.status') AS state_status,
                json_extract(data, '$.state.metadata.error') AS meta_error,
                CASE
                    WHEN COALESCE(json_extract(data, '$.tool'), json_extract(data, '$.name')) = 'subagent'
                    THEN json_extract(data, '$.state.input.agent')
                    ELSE NULL
                END AS subagent_target,
                CASE
                    WHEN COALESCE(json_extract(data, '$.tool'), json_extract(data, '$.name')) = 'subagent'
                    THEN json_extract(data, '$.state.input.sessionID') IS NOT NULL
                         AND json_extract(data, '$.state.input.sessionID') != ''
                    ELSE 0
                END AS subagent_has_session,
                CASE
                    WHEN COALESCE(json_extract(data, '$.tool'), json_extract(data, '$.name')) = 'skill'
                    THEN json_extract(data, '$.state.input.id')
                    ELSE NULL
                END AS skill_id,
                CASE
                    WHEN COALESCE(json_extract(data, '$.tool'), json_extract(data, '$.name')) = 'execute'
                         AND json_type(data, '$.state.metadata.toolCalls') = 'array'
                    THEN (
                        SELECT json_group_array(
                            json_object(
                                'tool', json_extract(value, '$.tool'),
                                'status', json_extract(value, '$.status')
                            )
                        )
                        FROM json_each(data, '$.state.metadata.toolCalls')
                        WHERE json_type(value) = 'object'
                    )
                    ELSE NULL
                END AS codemode_calls_json
            FROM session_part
            WHERE type = 'tool'
              AND time_created >= ?
              AND json_valid(data)
              AND json_type(data) = 'object'
        """

        for row in conn.execute(part_query, (cutoff_ms,)):
            tname = str(row["tool_name"] or "unknown")
            clean_direct = _sanitize_direct_tool_id(tname)

            # Aggregate direct tool calls/errors and Code Mode counters strictly by
            # part timestamp so recent activity in long-lived sessions is counted
            # consistently across both numerator and denominator.
            direct_tool_calls[clean_direct] += 1
            if row["state_status"] == "error" or (tname == "execute" and row["meta_error"] in (1, True)):
                tool_errors[clean_direct] += 1
            if tname == "execute":
                execute_parts_total += 1
                cm_json = row["codemode_calls_json"]
                if cm_json is not None:
                    execute_parts_with_metadata += 1
                    try:
                        tcalls = json.loads(cm_json)
                    except Exception:
                        tcalls = []
                    if isinstance(tcalls, list) and tcalls:
                        execute_parts_with_calls += 1
                        for tc in tcalls:
                            if not isinstance(tc, dict):
                                continue
                            clean_id = _sanitize_codemode_tool_id(tc.get("tool"))
                            ns = _tool_namespace(clean_id)
                            codemode_calls[clean_id] += 1
                            codemode_by_ns[ns]["calls"] += 1
                            if tc.get("status") == "error":
                                codemode_errors[clean_id] += 1
                                codemode_by_ns[ns]["errors"] += 1

            if row["session_id"] not in sids:
                continue
            caller = msg_agent.get(row["message_id"]) or str(by_id[row["session_id"]].get("agent") or "unknown")
            tools_by_caller[caller][clean_direct] += 1
            if tname == "subagent":
                subagent_targets[str(row["subagent_target"] or "unknown")] += 1
                if row["subagent_has_session"]:
                    subagent_continued += 1
                else:
                    subagent_new += 1
            elif tname == "skill":
                skill_calls[str(row["skill_id"] or "unknown")] += 1

        all_direct_ids = direct_tool_calls.keys() | tool_errors.keys()
        selected_direct_ids = sorted(
            all_direct_ids,
            key=lambda k: (-direct_tool_calls[k], -tool_errors[k], k),
        )[:_MAX_CODEMODE_DISPLAY]
        omitted_direct_ids = all_direct_ids - set(selected_direct_ids)
        omitted_direct = {
            "calls": sum(direct_tool_calls[k] for k in omitted_direct_ids),
            "errors": sum(tool_errors[k] for k in omitted_direct_ids),
        }

        all_cm_ids = codemode_calls.keys() | codemode_errors.keys()
        selected_cm_ids = sorted(
            all_cm_ids,
            key=lambda k: (-codemode_calls[k], -codemode_errors[k], k),
        )[:_MAX_CODEMODE_DISPLAY]
        omitted_cm_ids = all_cm_ids - set(selected_cm_ids)
        omitted_cm = {
            "calls": sum(codemode_calls[k] for k in omitted_cm_ids),
            "errors": sum(codemode_errors[k] for k in omitted_cm_ids),
        }

        all_ns_ids = sorted(
            codemode_by_ns.keys(),
            key=lambda k: (-codemode_by_ns[k]["calls"], -codemode_by_ns[k]["errors"], k),
        )
        selected_ns_ids = all_ns_ids[:_MAX_CODEMODE_DISPLAY]

        denom = totals["tokens_input"] + totals["tokens_cache_read"] + totals["tokens_cache_write"]
        cache_hit = round(totals["tokens_cache_read"] / denom, 4) if denom > 0 else None

        return {
            "present": True,
            "schema_version": TELEMETRY_SCHEMA_VERSION,
            "totals": {**totals, "cache_hit_rate": cache_hit},
            "by_agent": dict(by_agent),
            "by_model": dict(by_model),
            "tools_by_caller": {k: dict(v.most_common(20)) for k, v in tools_by_caller.items()},
            "tool_calls": {k: direct_tool_calls[k] for k in selected_direct_ids},
            "tool_errors": {k: tool_errors[k] for k in selected_direct_ids},
            "tool_omitted": omitted_direct,
            "codemode": {
                "execute_parts_total": execute_parts_total,
                "execute_parts_with_metadata": execute_parts_with_metadata,
                "execute_parts_with_calls": execute_parts_with_calls,
                "calls": {k: codemode_calls[k] for k in selected_cm_ids},
                "errors": {k: codemode_errors[k] for k in selected_cm_ids},
                "omitted": omitted_cm,
                "by_namespace": {k: dict(codemode_by_ns[k]) for k in selected_ns_ids},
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
