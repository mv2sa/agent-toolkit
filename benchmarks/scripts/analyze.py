#!/usr/bin/env python3
"""Fail-closed Harbor benchmark analyzer with schedule reconciliation, retry cost & 95% CIs."""

from __future__ import annotations

import argparse
import json
import math
import random
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

INFRA_EXCEPTION_TYPES = {
    "ApiRateLimitError",
    "ApiUsageLimitError",
    "ApiInternalServerError",
    "ApiOverloadedError",
    "ApiConnectionClosedError",
    "ApiResponseStalledError",
    "AgentAuthenticationError",
    "UnknownApiError",
    "ModelNotFoundError",
    "NetworkConnectionError",
    "EnvironmentStartTimeoutError",
    "EnvironmentBuildError",
    "AgentSetupTimeoutError",
}


def wilson_ci(passes: int, n: int, z: float = 1.959964) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = passes / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)


def bootstrap_mean_ci(
    values: list[float], *, n_boot: int = 2000, seed: int = 42
) -> tuple[float, float] | None:
    if not values:
        return None
    if len(values) == 1:
        v = round(values[0], 4)
        return v, v
    rng = random.Random(seed)
    n = len(values)
    means = sorted(
        sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot)
    )
    return round(means[int(0.025 * n_boot)], 4), round(means[int(0.975 * n_boot)], 4)


def _find_trial_dirs(paths: list[Path]) -> list[Path]:
    trials: list[Path] = []
    seen: set[Path] = set()
    for p in paths:
        if not p.exists():
            continue
        for res in sorted(p.rglob("result.json")):
            parent = res.parent.resolve()
            if parent in seen:
                continue
            try:
                data = json.loads(res.read_text(encoding="utf-8"))
            except Exception:
                continue
            if "task_name" in data and "trial_name" in data:
                seen.add(parent)
                trials.append(parent)
    return trials


def classify_trial_outcome(result_data: dict[str, Any]) -> tuple[str, float | None, str | None]:
    """Shared strict trial outcome classifier honoring Harbor reward_valid & infra exceptions."""
    exc = result_data.get("exception_info")
    exc_type = exc.get("exception_type") if isinstance(exc, dict) else None
    reward_valid = result_data.get("reward_valid")
    for sr in result_data.get("step_results") or []:
        if not isinstance(sr, dict):
            continue
        if sr.get("reward_valid") is False:
            reward_valid = False
        if not exc_type and isinstance(sr.get("exception_info"), dict):
            se = sr["exception_info"].get("exception_type")
            if se:
                exc_type = se

    vr = result_data.get("verifier_result")
    reward: float | None = None
    if isinstance(vr, dict) and isinstance(vr.get("rewards"), dict):
        r = vr["rewards"].get("reward")
        if isinstance(r, (int, float)):
            reward = float(r)

    if exc_type in INFRA_EXCEPTION_TYPES:
        return "infra", reward, exc_type
    if reward_valid is False:
        return ("timeout" if exc_type == "AgentTimeoutError" else "fail"), reward, exc_type
    if exc_type == "AgentTimeoutError":
        return ("pass" if reward is not None and reward >= 1.0 else "timeout"), reward, exc_type
    if exc_type:
        # Any non-timeout exception invalidates the trial even if a verifier wrote a reward
        return "fail", reward, exc_type
    if reward is not None:
        return ("pass" if reward >= 1.0 else "fail"), reward, exc_type
    return "fail", 0.0, None


_classify_outcome = classify_trial_outcome


def _agent_started(result_data: dict[str, Any]) -> bool:
    ae = result_data.get("agent_execution")
    if isinstance(ae, dict) and ae.get("started_at"):
        return True
    for sr in result_data.get("step_results") or []:
        if isinstance(sr, dict) and isinstance(sr.get("agent_execution"), dict) and sr["agent_execution"].get("started_at"):
            return True
    return False


def _duration_sec(result_data: dict[str, Any]) -> float | None:
    ae = result_data.get("agent_execution")
    if isinstance(ae, dict) and ae.get("started_at") and ae.get("finished_at"):
        try:
            s = datetime.fromisoformat(ae["started_at"].replace("Z", "+00:00"))
            e = datetime.fromisoformat(ae["finished_at"].replace("Z", "+00:00"))
            return round((e - s).total_seconds(), 2)
        except Exception:
            pass
    steps = result_data.get("step_results")
    if isinstance(steps, list) and steps:
        total = 0.0
        found = False
        for st in steps:
            sae = st.get("agent_execution") if isinstance(st, dict) else None
            if isinstance(sae, dict) and sae.get("started_at") and sae.get("finished_at"):
                try:
                    s = datetime.fromisoformat(sae["started_at"].replace("Z", "+00:00"))
                    e = datetime.fromisoformat(sae["finished_at"].replace("Z", "+00:00"))
                    total += (e - s).total_seconds()
                    found = True
                except Exception:
                    pass
        if found:
            return round(total, 2)
    return None


def _locate_trial_metrics(trial_dir: Path) -> dict[str, Any] | None:
    candidates = [
        trial_dir / "agent" / "trial-metrics.json",
        *reversed(sorted(trial_dir.glob("steps/*/agent/trial-metrics.json"))),
    ]
    for p in candidates:
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return None
    return None


def analyze_trials(job_paths: list[Path]) -> dict[str, Any]:
    trial_dirs = _find_trial_dirs(job_paths)
    records: list[dict[str, Any]] = []
    record_paths: list[str] = []
    integrity_errors: list[str] = []

    if not trial_dirs:
        integrity_errors.append("No trials found in supplied job path(s).")

    for tdir in trial_dirs:
        res = json.loads((tdir / "result.json").read_text(encoding="utf-8"))
        outcome, reward, exc_type = _classify_outcome(res)
        agent_info = res.get("agent_info") or {}
        agent_name = str(agent_info.get("name") or "unknown")
        arm = agent_name.removeprefix("toolkit-").removeprefix("opencode-v2-")
        task_name = str(res.get("task_name") or "unknown")

        metrics = _locate_trial_metrics(tdir)
        telemetry_ok = bool(metrics and metrics.get("present"))
        unpriced = list((metrics or {}).get("unpriced_models") or [])
        started = _agent_started(res)

        if not telemetry_ok and (outcome != "infra" or started):
            integrity_errors.append(f"Missing telemetry for {arm}/{task_name} ({res.get('trial_name')})")
        if unpriced:
            integrity_errors.append(f"Unpriced model(s) {unpriced} in {arm}/{task_name}")

        totals = (metrics or {}).get("totals") or {}
        if telemetry_ok and outcome in ("pass", "fail"):
            steps_n = int(totals.get("assistant_steps") or 0)
            tok_sum = (
                int(totals.get("tokens_input") or 0)
                + int(totals.get("tokens_cache_read") or 0)
                + int(totals.get("tokens_output") or 0)
            )
            if steps_n == 0 or tok_sum == 0:
                integrity_errors.append(
                    f"Zero steps/tokens (steps={steps_n}, tokens={tok_sum}) on completed trial {arm}/{task_name}"
                )

        # Verify exported completed_turns matches executed steps on multi-step trials (guards stale metrics)
        step_results = res.get("step_results") or []
        if telemetry_ok and step_results:
            exported_turns = int((metrics or {}).get("completed_turns") or 0)
            executed_steps = sum(
                1 for sr in step_results if isinstance(sr, dict) and (sr.get("agent_execution") or {}).get("started_at")
            )
            if exported_turns < executed_steps:
                integrity_errors.append(
                    f"Stale telemetry on {arm}/{task_name}: completed_turns={exported_turns} < executed_steps={executed_steps}"
                )

        sub = (metrics or {}).get("subagents") or {}
        step_rewards: dict[str, float | None] = {}
        for sr in step_results:
            if isinstance(sr, dict) and sr.get("step_name"):
                svr = sr.get("verifier_result")
                srew = (
                    svr["rewards"].get("reward")
                    if isinstance(svr, dict) and isinstance(svr.get("rewards"), dict)
                    else None
                )
                step_rewards[sr["step_name"]] = float(srew) if isinstance(srew, (int, float)) else None

        record_paths.append(tdir.as_posix())
        records.append(
            {
                "trial_name": res.get("trial_name"),
                "task_name": task_name,
                "arm": arm,
                "outcome": outcome,
                "reward": reward,
                "exception_type": exc_type,
                "telemetry_ok": telemetry_ok,
                "unpriced_models": unpriced,
                "completed_turns": int((metrics or {}).get("completed_turns") or 0),
                "duration_sec": _duration_sec(res),
                "step_rewards": step_rewards,
                "root_session_hashes": (metrics or {}).get("root_session_hashes") or [],
                "assistant_steps": int(totals.get("assistant_steps") or 0),
                "user_turns": int(totals.get("user_turns") or 0),
                "child_sessions": int(totals.get("child_sessions") or 0),
                "compactions": int(totals.get("compactions") or 0),
                "tokens_input": int(totals.get("tokens_input") or 0),
                "tokens_cache_read": int(totals.get("tokens_cache_read") or 0),
                "tokens_cache_write": int(totals.get("tokens_cache_write") or 0),
                "tokens_output": int(totals.get("tokens_output") or 0),
                "tokens_reasoning": int(totals.get("tokens_reasoning") or 0),
                "cache_hit_rate": totals.get("cache_hit_rate"),
                "warm_cache_hit_rate": totals.get("warm_cache_hit_rate"),
                "cost_usd": float(totals.get("cost_usd") or 0.0),
                "subagent_new": int(sub.get("new_spawns") or 0),
                "subagent_continued": int(sub.get("continued_spawns") or 0),
                "subagent_by_target": sub.get("by_target") or {},
                "skills_invoked": (metrics or {}).get("skills_invoked") or {},
                "by_agent": (metrics or {}).get("by_agent") or {},
                "by_model": (metrics or {}).get("by_model") or {},
            }
        )

    # Reconcile against manifest.json schedule(s) by exact slot IDs (reject both missing & stale/extra slots)
    for p in job_paths:
        mpath = p / "manifest.json"
        if not mpath.is_file():
            continue
        try:
            man = json.loads(mpath.read_text(encoding="utf-8"))
        except Exception:
            integrity_errors.append(f"Corrupted manifest.json in {p}")
            continue
        p_prefix = p.resolve().as_posix() + "/"
        expected_slot_ids: set[str] = set()
        expected_counts: Counter[tuple[str, str]] = Counter()
        for item in man.get("schedule") or []:
            t_short = str(item["task"]).split("/")[-1]
            arm_s = str(item["arm"])
            expected_counts[(t_short, arm_s)] += 1
            sid = item.get("slot_id") or f"r{item.get('repeat', 1)}-{str(item['task']).replace('/', '_')}-{arm_s}"
            expected_slot_ids.add(sid)

        observed_slot_ids: set[str] = set()
        observed_by_pair: dict[tuple[str, str], set[str]] = defaultdict(set)
        for r, tdir_s in zip(records, record_paths):
            if not tdir_s.startswith(p_prefix):
                continue
            rel_first = tdir_s[len(p_prefix) :].split("/", 1)[0]
            slot_key = re.sub(r"-try\d+$", "", rel_first)
            observed_slot_ids.add(slot_key)
            observed_by_pair[(r["task_name"].split("/")[-1], r["arm"])].add(slot_key)

        for sid in sorted(expected_slot_ids - observed_slot_ids):
            integrity_errors.append(f"Scheduled slot missing from results: {sid}")
        for sid in sorted(observed_slot_ids - expected_slot_ids):
            integrity_errors.append(f"Unexpected/stale slot found outside manifest schedule: {sid}")
        for pair, exp_n in sorted(expected_counts.items()):
            got_n = len(observed_by_pair.get(pair, set()))
            if got_n != exp_n:
                integrity_errors.append(
                    f"Scheduled trial slot count mismatch for task={pair[0]} arm={pair[1]}: observed {got_n}/{exp_n}"
                )

    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_arm[r["arm"]].append(r)

    arm_summaries: dict[str, dict[str, Any]] = {}
    for arm, items in sorted(by_arm.items()):
        scored = [x for x in items if x["outcome"] != "infra"]
        passes = [x for x in scored if x["outcome"] == "pass"]
        infra = [x for x in items if x["outcome"] == "infra"]
        n_scored = len(scored)
        n_pass = len(passes)
        if n_scored == 0:
            integrity_errors.append(f"Arm {arm!r} has 0 scored trials ({len(infra)} infra failures).")
        pass_rate = n_pass / n_scored if n_scored else 0.0

        total_billed_usd = sum(x["cost_usd"] for x in items)
        scored_cost_usd = sum(x["cost_usd"] for x in scored)
        all_attempts_cost_per_pass = (total_billed_usd / n_pass) if n_pass > 0 else None
        scored_cost_per_pass = (scored_cost_usd / n_pass) if n_pass > 0 else None
        avg_cost_scored = (scored_cost_usd / n_scored) if n_scored else 0.0

        durations = [x["duration_sec"] for x in scored if x["duration_sec"] is not None]
        tot_in = sum(x["tokens_input"] for x in scored)
        tot_cread = sum(x["tokens_cache_read"] for x in scored)
        tot_cwrite = sum(x["tokens_cache_write"] for x in scored)
        denom = tot_in + tot_cread + tot_cwrite
        cache_hit = (tot_cread / denom) if denom > 0 else None

        warm_rates = [x["warm_cache_hit_rate"] for x in scored if x["warm_cache_hit_rate"] is not None]
        warm_cache_hit = (sum(warm_rates) / len(warm_rates)) if warm_rates else None

        models_seen = sorted({m for x in items for m in x["by_model"].keys()})
        skills_seen: dict[str, int] = defaultdict(int)
        sub_seen: dict[str, int] = defaultdict(int)
        for x in scored:
            for k, v in x["skills_invoked"].items():
                skills_seen[k] += v
            for k, v in x["subagent_by_target"].items():
                sub_seen[k] += v

        arm_summaries[arm] = {
            "arm": arm,
            "total_attempts": len(items),
            "scored": n_scored,
            "passes": n_pass,
            "infra_errors": len(infra),
            "pass_rate": round(pass_rate, 4),
            "pass_rate_wilson_95ci": wilson_ci(n_pass, n_scored),
            "total_billed_usd": round(total_billed_usd, 4),
            "avg_cost_usd": round(avg_cost_scored, 4),
            "avg_cost_bootstrap_95ci": bootstrap_mean_ci([x["cost_usd"] for x in scored]),
            "all_attempts_cost_per_pass_usd": round(all_attempts_cost_per_pass, 4) if all_attempts_cost_per_pass is not None else None,
            "scored_cost_per_pass_usd": round(scored_cost_per_pass, 4) if scored_cost_per_pass is not None else None,
            "avg_duration_sec": round(sum(durations) / len(durations), 1) if durations else None,
            "avg_assistant_steps": round(sum(x["assistant_steps"] for x in scored) / n_scored, 1) if n_scored else 0.0,
            "avg_child_sessions": round(sum(x["child_sessions"] for x in scored) / n_scored, 2) if n_scored else 0.0,
            "total_compactions": sum(x["compactions"] for x in scored),
            "cache_hit_rate": round(cache_hit, 4) if cache_hit is not None else None,
            "warm_cache_hit_rate": round(warm_cache_hit, 4) if warm_cache_hit is not None else None,
            "verified_model_routes": models_seen,
            "subagent_by_target": dict(sorted(sub_seen.items(), key=lambda kv: -kv[1])),
            "skills_invoked": dict(sorted(skills_seen.items(), key=lambda kv: -kv[1])),
        }

    return {
        "integrity_ok": len(integrity_errors) == 0,
        "integrity_errors": integrity_errors,
        "arms": arm_summaries,
        "trials": records,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = ["# Agent-Toolkit Benchmark Report", ""]
    if not report["integrity_ok"]:
        lines.append("> **INTEGRITY GATE FAILED:**")
        for err in report["integrity_errors"]:
            lines.append(f"> - {err}")
        lines.append("")

    lines.append("## Summary by Arm")
    lines.append("")
    lines.append(
        "| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |"
    )
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for arm, s in report["arms"].items():
        ci = s["pass_rate_wilson_95ci"]
        ci_s = f" [{ci[0]*100:.0f}-{ci[1]*100:.0f}%]" if ci else ""
        pr = f"{s['passes']}/{s['scored']} ({s['pass_rate']*100:.1f}%){ci_s}"
        cpp = f"${s['all_attempts_cost_per_pass_usd']:.3f}" if s["all_attempts_cost_per_pass_usd"] is not None else "—"
        ch = f"{s['cache_hit_rate']*100:.1f}%" if s["cache_hit_rate"] is not None else "—"
        wch = f" ({s['warm_cache_hit_rate']*100:.1f}%)" if s["warm_cache_hit_rate"] is not None else ""
        dur = f"{s['avg_duration_sec']:.0f}s" if s["avg_duration_sec"] is not None else "—"
        lines.append(
            f"| {arm} | {pr} | {s['infra_errors']} | ${s['total_billed_usd']:.3f} | {cpp} | "
            f"{s['avg_assistant_steps']:.1f} | {s['avg_child_sessions']:.2f} | {ch}{wch} | "
            f"{s['total_compactions']} | {dur} |"
        )

    lines.append("")
    lines.append("## Per-Trial Outcomes")
    lines.append("")
    lines.append("| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |")
    lines.append("| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |")
    for t in sorted(report["trials"], key=lambda x: (x["task_name"], x["arm"], str(x["trial_name"]))):
        subs = ", ".join(f"{k}:{v}" for k, v in sorted(t["subagent_by_target"].items())) or "—"
        sks = ", ".join(f"{k}:{v}" for k, v in sorted(t["skills_invoked"].items())) or "—"
        ch = f"{t['cache_hit_rate']*100:.1f}%" if t["cache_hit_rate"] is not None else "—"
        dur = f"{t['duration_sec']:.0f}s" if t["duration_sec"] is not None else "—"
        out_s = f"{t['outcome']} ({t['exception_type']})" if t["exception_type"] and t["outcome"] != "pass" else t["outcome"]
        lines.append(
            f"| {t['task_name']} | {t['arm']} | {out_s} | {t['assistant_steps']} | {t['child_sessions']} | "
            f"{subs} | {sks} | ${t['cost_usd']:.3f} | {ch} | {dur} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze hardened agent-toolkit Harbor jobs")
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--md-out", type=Path, default=None)
    parser.add_argument("--strict", action="store_true", help="Exit non-zero on integrity/pricing errors")
    args = parser.parse_args()

    report = analyze_trials(args.paths)
    md = render_markdown(report)
    print(md)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
    if args.strict and not report["integrity_ok"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
