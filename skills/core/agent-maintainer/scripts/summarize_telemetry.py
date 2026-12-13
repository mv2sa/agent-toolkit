#!/usr/bin/env python3
"""Analyze redacted aggregate telemetry JSON (never touches SQLite or transcripts)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def analyze_aggregate(data: dict[str, Any]) -> dict[str, Any]:
    if not data.get("present"):
        return {"ok": False, "flags": ["Telemetry unavailable"], "summary": {}}

    totals = data.get("totals") or {}
    by_agent = data.get("by_agent") or {}
    sub = data.get("subagents") or {}
    flags: list[str] = []

    hit = totals.get("cache_hit_rate")
    if hit is not None and hit < 0.85:
        flags.append(f"Low overall cache hit rate ({hit*100:.1f}% < 85%); check prompt prefix stability.")

    roots = max(1, int(totals.get("root_sessions") or 1))
    by_target = sub.get("by_target") or {}
    rev_calls = int(by_target.get("reviewer") or 0) + int(by_target.get("security-reviewer") or 0)
    if rev_calls / roots > 1.5:
        flags.append(
            f"High review call rate ({rev_calls}/{roots} = {rev_calls/roots:.2f}/root); verify 1-pass cap."
        )

    new_s = int(sub.get("new_spawns") or 0)
    cont_s = int(sub.get("continued_spawns") or 0)
    if new_s + cont_s >= 10 and cont_s / (new_s + cont_s) < 0.25:
        flags.append(f"Low subagent session reuse ({cont_s}/{new_s+cont_s}); prefer sessionID continuation.")

    for ag, stats in by_agent.items():
        denom = int(stats.get("tokens_input") or 0) + int(stats.get("tokens_cache_read") or 0) + int(stats.get("tokens_cache_write") or 0)
        if denom > 50_000:
            ag_hit = int(stats.get("tokens_cache_read") or 0) / denom
            if ag_hit < 0.80:
                flags.append(f"Agent '{ag}' has low cache hit ({ag_hit*100:.1f}%).")

    return {
        "ok": True,
        "flags": flags,
        "summary": {
            "root_sessions": totals.get("root_sessions", 0),
            "child_sessions": totals.get("child_sessions", 0),
            "assistant_steps": totals.get("assistant_steps", 0),
            "compactions": totals.get("compactions", 0),
            "cache_hit_rate": hit,
            "top_subagents": by_target,
            "skills_invoked": data.get("skills") or {},
        },
    }


def main() -> int:
    raw = Path(sys.argv[1]).read_text(encoding="utf-8") if len(sys.argv) > 1 else sys.stdin.read()
    report = analyze_aggregate(json.loads(raw))
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
