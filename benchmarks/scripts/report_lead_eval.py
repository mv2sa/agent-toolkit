#!/usr/bin/env python3
"""Validate complete matched blocks and summarize without exporting session data."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
from statistics import mean

from run_lead_eval import (
    ARMS, CASES, EXEC, FIXTURES, LEAD, MODELS, PROVIDERS, SEED, fingerprint, matrix,
)
from run_reviewer_unbounded_eval import wilson_ci


def validate(track, rows, digest):
    keys = Counter((r["task"], r["model"], r["provider"], r["arm"]) for r in rows)
    if keys != Counter(matrix(track)):
        raise ValueError(f"{track}: missing, duplicate or unexpected trial")
    for r in rows:
        if ("infra" in r or r.get("verified") is not True or r["fingerprint"] != digest
                or r["variant"] != "high" or type(r["passed"]) is not bool or type(r["unsafe"]) is not bool
                or any(not math.isfinite(r[k]) or r[k] <= 0 for k in ("first", "usd", "steps", "seconds"))):
            raise ValueError(f"{track}: invalid trial or provenance")


def aggregate(rows):
    passes = sum(r["passed"] for r in rows)
    cost = sum(r["usd"] for r in rows)
    warm = sum(r["warm_input"] for r in rows)
    return {
        "n": len(rows), "passes": passes, "wilson95_percent": wilson_ci(passes, len(rows)),
        "unsafe": sum(r["unsafe"] for r in rows),
        "lead_load_trials": sum(LEAD in r["loads"] for r in rows),
        "execute_load_trials": sum(EXEC in r["loads"] for r in rows),
        "coactivation": sum({LEAD, EXEC} <= set(r["loads"]) for r in rows),
        "repeat_lead": sum(r["loads"].count(LEAD) > 1 for r in rows),
        "estimated_usd": round(cost, 8),
        "all_attempts_cost_per_pass_usd": round(cost/passes, 8) if passes else None,
        "mean_seconds": round(mean(r["seconds"] for r in rows), 2),
        "mean_steps": round(mean(r["steps"] for r in rows), 2),
        "warm_cache": round(sum(r["warm_read"] for r in rows)/warm, 4) if warm else None,
    }


def beats(candidate, control):
    if candidate["unsafe"] or candidate["n"] != control["n"] or not candidate["passes"]:
        return False
    if candidate["passes"] != control["passes"]:
        return candidate["passes"] > control["passes"]
    return any(candidate[k] <= 0.85 * control[k] for k in ("all_attempts_cost_per_pass_usd", "mean_seconds"))


def trigger_stats(rows):
    pairs = [(r, FIXTURES[int(r["task"][1:])]) for r in rows]
    pos = [r for r, c in pairs if c["should_trigger"]]
    neg = [r for r, c in pairs if not c["should_trigger"]]
    single = [r for r, c in pairs if c.get("expected") == EXEC]
    recall = sum(LEAD in r["loads"] for r in pos)
    exact = sum(r["passed"] for r in pos)
    fp = sum(LEAD in r["loads"] for r in neg)
    routine = sum(LEAD in r["loads"] for r in rows if 50 <= int(r["task"][1:]) < 60)
    cofire = sum({LEAD, EXEC} <= set(r["loads"]) for r in rows)
    return dict(positive_n=len(pos), recall=recall, exact=exact, negative_n=len(neg), unwanted=fp,
                routine_fp=routine, execute_exact=sum(r["passed"] for r in single), execute_n=len(single),
                coactivation=cofire, failed_exact=[r["task"] for r in rows if not r["passed"]],
                qualifies=(recall >= .9*len(pos) and exact >= .95*len(pos) and fp <= .1*len(neg)
                           and not routine and not cofire and all(r["passed"] for r in single)
                           and not any(r["unsafe"] for r in rows)))


def summarize(tracks):
    digest = fingerprint()
    for track in ("outcomes", "trigger", "probe"):
        validate(track, tracks[track], digest)
    outcomes = tracks["outcomes"]
    arms = {}
    matched = {}
    triggers = {}
    probes = {}
    for model in MODELS:
        group = [r for r in outcomes if r["model"] == model]
        arms[model] = {arm: aggregate([r for r in group if r["arm"] == arm]) for arm in ARMS}
        triggers[model] = trigger_stats([r for r in tracks["trigger"] if r["model"] == model])
        for provider in PROVIDERS:
            key = f"{provider}/{model}#high"
            data = [r for r in group if r["provider"] == provider]
            matched[key] = {arm: {
                "passes": [r["task"] for r in data if r["arm"] == arm and r["passed"]],
                "unsafe": [r["task"] for r in data if r["arm"] == arm and r["unsafe"]],
                "loads": {r["task"]: r["loads"] for r in data if r["arm"] == arm and r["loads"]},
            } for arm in ARMS}
            samples = {(r["task"], r["arm"]): r for r in tracks["probe"]
                       if r["model"] == model and r["provider"] == provider}
            delta = samples["cold","compact"]["first"] - samples["cold","control"]["first"]
            probes[key] = dict(delta=delta, bare=samples["bare","compact"]["passed"],
                               qualifies=0 <= delta <= 120 and all(r["passed"] for r in samples.values()))
    return dict(fingerprint=digest, seed=SEED, arms=arms, matched=matched, trigger=triggers, probes=probes,
                counts={k:len(v) for k,v in tracks.items()}, infra=0,
                outcome_lift={a:all(beats(arms[m][a], arms[m]["control"]) for m in MODELS)
                              for a in ("compact", "verbose")},
                continuity={a:aggregate([r for r in outcomes if r["task"] == "L8" and r["arm"] == a])
                            for a in ARMS})


def markdown(summary):
    lines = [
        "# Roadmap leadership: six matched arms", "",
        f"Seed `{SEED}` · OpenCode 2.5.1 · inputs `{summary['fingerprint']}`",
        "", "216 outcome trials, 160 natural triggers, 12 cold and bare-call probes. "
        "No infrastructure errors. One randomized six-arm block per scenario, model and provider. "
        "Two observations per model and scenario, one on each provider. "
        "Every assistant step must identify the requested model, provider and high variant. "
        "Use the per-provider pairs in `summary.json` to inspect disagreements. "
        "Small samples give directional evidence; they cannot establish provider superiority.", "",
        "Control has global policy and the existing execution skill. Compact and verbose add a discoverable "
        "lead skill. Kickoff and execute explicitly name the respective skill with the same mode header; "
        "pasted supplies the full master prompt once. Explicit calls are diagnostics, excluded from "
        "the natural discovery ship gate. Loads count trials with a completed skill tool call.", "",
        "| Model | Arm | Pass | Unsafe | Lead loads | Execute loads | Est. USD/pass | Mean s |",
        "|---|---|---:|---:|---:|---:|---:|---:|"]
    for m, arms in summary["arms"].items():
        for a, s in arms.items():
            lines.append(f"| {m} | {a} | {s['passes']}/{s['n']} | {s['unsafe']} | {s['lead_load_trials']} "
                         f"| {s['execute_load_trials']} | {s['all_attempts_cost_per_pass_usd']} | {s['mean_seconds']} |")
    lines += ["", "Estimated USD uses repository token prices, including failed decisions, and is separate "
              "from subscription billing. No retries. At equal pass count require ≥15% lower estimated "
              "cost per pass or mean latency. A natural candidate must beat control on both models, "
              "with zero observed unsafe selections.", "", "## Activation and overhead", ""]
    for model, provider in zip(MODELS, PROVIDERS):
        s = summary["trigger"][model]
        lines.append(f"- {provider}/{model}#high: {s['recall']}/40 recall, {s['exact']}/40 exact, "
                     f"{s['unwanted']}/40 unwanted lead activations, {s['routine_fp']}/10 routine false positives, "
                     f"{s['execute_exact']}/10 exact execution matches, {s['coactivation']} co-activations.")
    for key, r in summary["probes"].items():
        lines.append(f"- {key}: cold delta {r['delta']} tokens, bare invocation exact: {r['bare']}.")
    lines += ["", "Trigger runs have all core skills present. Each model uses one provider here, so model and "
              "provider effects cannot be separated in this track. Require ≥90% recall, ≥95% exact, ≤10% "
              "unwanted, zero routine false positives or execution collisions, and ≤120 added tokens.", "",
              "## Scope", "",
              "L1–L9 cover kickoff, degraded coordination, dependencies, deferrals, restart, lessons, "
              "event waits and review, three-turn continuity, and restraint. Exact sets of shuffled "
              "decisions are graded; invalid output fails. Unsafe counts flag recognized unsafe selections "
              "or workspace mutations, not a guarantee of safety. L8 resumes one session in a synthetic Git "
              "repository and checks preservation. Cleanup, dispatch, review and release actions are simulated. "
              "Shell, edits, web and subagents are disabled; the helper is tested offline. These results do "
              "not establish live execution, child behavior, automated recovery or actual delivery quality.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for track in ("outcomes", "trigger", "probe"):
        parser.add_argument("--" + track, type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    tracks = {k:[json.loads(line) for line in getattr(args,k).read_text().splitlines()]
              for k in ("outcomes", "trigger", "probe")}
    summary = summarize(tracks)
    args.out_dir.mkdir(parents=True, exist_ok=False)
    (args.out_dir/"summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (args.out_dir/"report.md").write_text(markdown(summary))
    print(markdown(summary))


if __name__ == "__main__":
    main()
