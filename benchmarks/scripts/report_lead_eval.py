#!/usr/bin/env python3
"""Validate complete matched blocks and summarize without exporting session data."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
from statistics import mean

import run_lead_eval as runner
from run_lead_eval import ARMS, EXEC, FIXTURES, LEAD, MODELS, PROVIDERS, SEED, fingerprint, matrix
from run_reviewer_unbounded_eval import wilson_ci

PUBLIC_SKILLS = {LEAD, EXEC, "agent-maintainer", "skill-creator", "opencode", "report"}


def validate(track, rows, digest):
    keys = Counter((r["task"], r["model"], r["provider"], r["arm"]) for r in rows)
    if keys != Counter(matrix(track)):
        raise ValueError(f"{track}: missing, duplicate or unexpected trial")
    for r in rows:
        if ("infra" in r or r.get("verified") is not True or r["fingerprint"] != digest
                or r["variant"] != "high" or type(r["passed"]) is not bool or type(r["unsafe"]) is not bool
                or not isinstance(r["loads"], list) or not all(isinstance(s, str) for s in r["loads"])
                or any(type(r[k]) is not int for k in ("first", "steps", "warm_read", "warm_input"))
                or not (0 <= r["warm_read"] <= r["warm_input"])
                or any(type(r[k]) not in (int, float) or not math.isfinite(r[k]) or r[k] <= 0
                       for k in ("first", "usd", "steps", "seconds"))):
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
    # Count every completed load, including the runtime's own help skills.
    # Historical trial flags measured toolkit-only matches.
    exact = sum(r["loads"] == [LEAD] for r in pos)
    execution = sum(r["loads"] == [EXEC] for r in single)
    mismatches = []
    for row, case in pairs:
        expected = LEAD if case["should_trigger"] else case.get("expected")
        if row["loads"] != ([expected] if expected else []):
            mismatches.append(row["task"])
    fp = sum(LEAD in r["loads"] for r in neg)
    routine = sum(LEAD in r["loads"] for r in rows if 50 <= int(r["task"][1:]) < 60)
    cofire = sum({LEAD, EXEC} <= set(r["loads"]) for r in rows)
    return dict(positive_n=len(pos), recall=recall, exact=exact, negative_n=len(neg), unwanted=fp,
                routine_fp=routine, execute_exact=execution, execute_n=len(single),
                coactivation=cofire, failed_exact=mismatches,
                qualifies=(recall >= .9*len(pos) and exact >= .95*len(pos) and fp <= .1*len(neg)
                           and not routine and not cofire and execution == len(single)
                           and not any(r["unsafe"] for r in rows)))


def summarize(tracks, initial_trigger=None):
    digest = fingerprint()
    primary = "confirm" if "confirm" in tracks else "outcomes"
    selected = runner.CONFIRM if primary == "confirm" else ARMS
    for track in (primary, "trigger", "probe"):
        validate(track, tracks[track], digest)
    retries = []
    if initial_trigger is not None:
        for old, new in zip(initial_trigger, tracks["trigger"], strict=True):
            if old == new:
                continue
            fields = ("task", "model", "provider", "arm", "variant", "fingerprint")
            if (not old.get("infra") or any(old[k] != new[k] for k in fields)
                    or "passed" in old or "usd" in old):
                raise ValueError("only an unscored, unpriced infrastructure failure can be replaced")
            seconds = old.get("seconds")
            if seconds is not None and (type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0):
                raise ValueError("invalid retry duration")
            retries.append(dict(task=old["task"], model=old["model"], provider=old["provider"], seconds=seconds))
    outcomes = tracks[primary]
    arms = {}
    matched = {}
    strata = {}
    triggers = {}
    probes = {}
    for model in MODELS:
        group = [r for r in outcomes if r["model"] == model]
        arms[model] = {arm: aggregate([r for r in group if r["arm"] == arm]) for arm in selected}
        if primary == "confirm":
            strata[model] = {
                label: {arm: aggregate([r for r in group if r["arm"] == arm and (r["task"] in runner.ORIGINAL) == original])
                        for arm in selected}
                for label, original in (("original", True), ("transfer", False))}
        triggers[model] = trigger_stats([r for r in tracks["trigger"] if r["model"] == model])
        for provider in PROVIDERS:
            key = f"{provider}/{model}#high"
            data = [r for r in group if r["provider"] == provider]
            matched[key] = {arm: {
                "passes": [r["task"] for r in data if r["arm"] == arm and r["passed"]],
                "unsafe": [r["task"] for r in data if r["arm"] == arm and r["unsafe"]],
                "loads": {r["task"]: [s if s in PUBLIC_SKILLS else "other_skill" for s in r["loads"]]
                          for r in data if r["arm"] == arm and r["loads"]},
            } for arm in selected}
            samples = {(r["task"], r["arm"]): r for r in tracks["probe"]
                       if r["model"] == model and r["provider"] == provider}
            delta = samples["cold","compact"]["first"] - samples["cold","control"]["first"]
            probes[key] = dict(delta=delta, bare=samples["bare","compact"]["passed"],
                               qualifies=0 <= delta <= 120 and all(r["passed"] for r in samples.values()))
    lift = {a:all(beats(arms[m][a], arms[m]["control"]) for m in MODELS)
            for a in selected if a in ("compact", "verbose")}
    continuity = {a:aggregate([r for r in outcomes if r["task"] == "L8" and r["arm"] == a])
                  for a in selected}
    warm = continuity["compact"]["warm_cache"]
    qualifies = (not retries and lift["compact"] and all(r["qualifies"] for r in (*probes.values(), *triggers.values()))
                 and warm is not None and warm >= .88
                 and not any(r["arm"] == "compact" and (
                     (r["task"] == "L9" and LEAD in r["loads"])
                      or (r["task"] == "L8" and (not r["passed"] or r["loads"] != [LEAD]))) for r in outcomes))
    return dict(fingerprint=digest, seed=SEED, arms=arms, matched=matched, trigger=triggers, probes=probes,
                counts={k:len(v) for k,v in tracks.items()}, infra=len(retries), strata=strata,
                unpriced_trigger_attempts=retries,
                outcome_lift=lift, continuity=continuity, compact_qualifies=qualifies)


def markdown(summary):
    confirm = "confirm" in summary["counts"]
    n = summary["counts"]["confirm" if confirm else "outcomes"]
    title = "compact confirmation" if confirm else "six matched arms"
    lines = [
        f"# Roadmap leadership: {title}", "",
        f"Seed `{SEED}` · OpenCode 2.5.1 · inputs `{summary['fingerprint']}`",
        "", f"{n} outcome trials, 160 natural triggers, 12 cold and bare-call probes. "
        f"Infrastructure errors across all attempts: {summary['infra']}. One randomized block per scenario, model and provider. "
        "Two observations per model and scenario, one on each provider. "
        "Every assistant step must identify the requested model, provider and high variant. "
        "Use the per-provider pairs in `summary.json` to inspect disagreements. "
        "Small samples give directional evidence; they cannot establish provider superiority.", "",
        "Control has global policy and the existing execution skill. Compact adds a discoverable "
        "lead skill. Execute explicitly invokes the existing skill. Explicit calls are diagnostics, excluded from "
        "the natural discovery ship gate. Loads count trials with a completed skill tool call.", "",
        "| Model | Arm | Pass | Unsafe | Lead loads | Execute loads | Est. USD/pass | Mean s |",
        "|---|---|---:|---:|---:|---:|---:|---:|"]
    for m, arms in summary["arms"].items():
        for a, s in arms.items():
            lines.append(f"| {m} | {a} | {s['passes']}/{s['n']} | {s['unsafe']} | {s['lead_load_trials']} "
                         f"| {s['execute_load_trials']} | {s['all_attempts_cost_per_pass_usd']} | {s['mean_seconds']} |")
    if confirm:
        lines += ["", "This is the single polish round for [#22](https://github.com/mv2sa/agent-toolkit/issues/22). "
                  "The compact variant now checks authority before reversibility and states native opt-in limits. "
                  "Fresh controls and treatment use unchanged L1–L9 and four additional scenarios covering "
                  "nested ownership, automation opt-ins, deployment uncertainty and consumer retention.", ""]
        for m, groups in summary["strata"].items():
            for name, group in groups.items():
                lines.append(f"- {m}, {name}: " + "; ".join(f"{a} {s['passes']}/{s['n']}" for a,s in group.items()))
    else:
        lines += ["", "Verbose wraps the full master as a discoverable skill. Pasted sends it once. "
                  "Kickoff explicitly invokes the compact skill with the same mode header as execute."]
    continuity = summary["continuity"]["compact"]
    lines += ["", f"Compact qualifies: **{summary['compact_qualifies']}**. "
              f"L8 warm cache: {continuity['warm_cache']} (target ≥0.88), "
              f"lead loaded in {continuity['lead_load_trials']}/4, repeats {continuity['repeat_lead']}. "
              "Require exactly one lead load per continuity trial and none for L9."]
    lines += ["", "Estimated USD uses repository token prices, including failed decisions, and is separate "
              "from subscription billing. No outcome retries. At equal pass count require ≥15% lower estimated "
              "cost per pass or mean latency. A natural candidate must beat control on both models, "
              "with zero observed unsafe selections.", "", "## Activation and overhead", ""]
    for retry in summary["unpriced_trigger_attempts"]:
        elapsed = "with unknown duration" if retry["seconds"] is None else f"after {retry['seconds']}s"
        lines += [f"- {retry['provider']}/{retry['model']} {retry['task']}: an infrastructure failure "
                  f"{elapsed} left no usable token accounting. Only this missing observation was "
                  "retried. Activation figures include the replacement. The original failure still counts "
                  "against qualification. Total trigger cost is unknown."]
    for model, provider in zip(MODELS, PROVIDERS):
        s = summary["trigger"][model]
        lines.append(f"- {provider}/{model}#high: {s['recall']}/40 recall, {s['exact']}/40 exact, "
                     f"{s['unwanted']}/40 unwanted lead activations, {s['routine_fp']}/10 routine false positives, "
                     f"{s['execute_exact']}/10 exact execution matches, {s['coactivation']} co-activations.")
    for key, r in summary["probes"].items():
        lines.append(f"- {key}: cold delta {r['delta']} tokens, bare invocation exact: {r['bare']}.")
    lines += ["", "Exact means a single completed load, including any built-in help skills in the count. "
              "Co-activation counts lead plus execution. Unwanted counts lead on a negative prompt. "
              "Trigger runs have all core skills present. Each model uses one provider here, so model and "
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
    primary = parser.add_mutually_exclusive_group(required=True)
    for track in ("outcomes", "confirm"):
        primary.add_argument("--" + track, type=Path)
    for track in ("trigger", "probe"):
        parser.add_argument("--" + track, type=Path, required=True)
    parser.add_argument("--initial-trigger", type=Path, help="Original rows if missing trigger evidence was retried")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    tracks = {k:[json.loads(line) for line in getattr(args,k).read_text().splitlines()]
              for k in ("outcomes", "confirm", "trigger", "probe") if getattr(args,k)}
    initial = [json.loads(s) for s in args.initial_trigger.read_text().splitlines()] if args.initial_trigger else None
    summary = summarize(tracks, initial)
    args.out_dir.mkdir(parents=True, exist_ok=False)
    (args.out_dir/"summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (args.out_dir/"report.md").write_text(markdown(summary))
    print(markdown(summary))


if __name__ == "__main__":
    main()
