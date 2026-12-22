#!/usr/bin/env python3
"""Validate the eight A7 workers and print only bounded, role-specific evidence."""

import argparse
import json
import math
from pathlib import Path

from analyze import _find_trial_dirs, analyze_trials
from run_milestone_handoff import SKILL, TASK, schedule

STEPS = ("01-implement", "02-harden", "03-deliver-and-cleanup")


def role_counts(metrics):
    completed = metrics["skills_completed_by_caller"]
    if set(completed) - {"build", "security-reviewer"} or any(set(v) - {SKILL} for v in completed.values()):
        raise ValueError("unexpected skill or caller")
    loads = [completed.get(c, {}).get(SKILL, 0) for c in ("build", "security-reviewer")]
    if any(type(n) is not int or n < 0 for n in loads):
        raise ValueError("invalid load count")
    return loads


def summarize(folder):
    runs = folder / "runs"
    expected = {"-".join(job): job for job in schedule()}
    if {p.name for p in runs.iterdir() if p.is_dir()} != set(expected):
        raise ValueError("unexpected or missing jobs")
    rows = []
    for name, (provider, model, arm) in expected.items():
        job = runs / name
        report = analyze_trials([job])
        if not report["integrity_ok"] or len(report["trials"]) != 1:
            raise ValueError(f"{name}: missing, duplicate or incomplete telemetry")
        trial = report["trials"][0]
        directory = _find_trial_dirs([job])[0]
        route = f"{provider}/{model}#high"
        if (trial["arm"] != name or trial["task_name"] != TASK or trial["exception_type"]
                or trial["completed_turns"] != 3 or trial["user_turns"] != 3
                or len(trial["root_session_hashes"]) != 1 or trial["outcome"] not in ("pass", "fail")
                or set(trial["step_rewards"]) != set(STEPS)
                or any(r not in (0, 1) for r in trial["step_rewards"].values())
                or set(trial["by_model"]) != {route}
                or trial["by_model"][route]["steps"] != trial["assistant_steps"]
                or not all(math.isfinite(trial[k]) and trial[k] > 0 for k in ("duration_sec", "cost_usd"))):
            raise ValueError(f"{name}: check trajectory, model or verifier")
        history = []
        for i, step in enumerate(STEPS, 1):
            metrics = json.loads((directory / "steps" / step / "agent/trial-metrics.json").read_text())
            if (any(type(n) is not int or n != i for n in (metrics["completed_turns"], metrics["totals"]["user_turns"]))
                    or metrics["root_session_hashes"] != trial["root_session_hashes"]
                    or set(metrics["by_model"]) != {route}):
                raise ValueError(f"{name}: broken session continuity")
            loads = role_counts(metrics)
            if history and any(a > b for a, b in zip(history[-1], loads)):
                raise ValueError(f"{name}: inconsistent cumulative skill telemetry")
            history.append(loads)
        reviewer_steps = trial["by_agent"].get("security-reviewer", {}).get("steps", 0)
        if type(reviewer_steps) is not int or reviewer_steps < 0:
            raise ValueError(f"{name}: invalid reviewer steps")
        rows.append(dict(route=route, arm=arm, passed=trial["outcome"] == "pass" and
                         all(trial["step_rewards"].values()), rewards=[trial["step_rewards"][s] for s in STEPS],
                         worker_loads=history[-1][0], reviewer_loads=history[-1][1],
                         kickoff_loads=history[0][0], reviewer_steps=reviewer_steps,
                         seconds=trial["duration_sec"], estimated_usd=trial["cost_usd"]))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(summarize(parser.parse_args().folder), indent=2))
