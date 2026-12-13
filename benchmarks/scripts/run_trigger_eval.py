#!/usr/bin/env python3
"""Realistic, non-nudged skill activation & standing-token-tax benchmark.

Key methodological guarantees:
1. ZERO meta-nudges in prompts: every prompt is passed verbatim as a natural user request
   (never telling the model "if a listed skill matches, load it first").
2. Paraphrased positive prompts (N=25) covering all core, profile, and upstream skills
   including cross-skill disambiguation (e.g. statistical-power vs statistical-analysis,
   sciencejournal-audit vs sciencejournal-operator, skill-creator vs skill-discovery).
3. Hard near-miss negative controls (N=25) that intentionally share domain vocabulary
   with skills (tokens/cost, OpenChamber, git commits, p-values, READMEs, bugs) to measure
   real false-positive activation rate.
4. Measures standing <available_skills> input-token overhead across 0 vs core vs core+profile.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from scripts.analyze import wilson_ci  # noqa: E402

# 25 natural/paraphrased POSITIVE cases (NO meta-nudge, minimal verbatim keyword copying)
# + 25 HARD NEAR-MISS NEGATIVE controls (intentionally share domain vocabulary!)
TRIGGER_CASES: list[dict[str, Any]] = [
    # --- 25 NATURAL POSITIVE CASES ---
    {"id": "p01", "expected": "skill-creator", "profile": "core", "prompt": "I want to build a brand-new reusable OpenCode V2 skill for zero-downtime SQL migration checks, with frontmatter triggers and eval prompts. Walk me through how to structure it."},
    {"id": "p02", "expected": "skill-creator", "profile": "core", "prompt": "Our existing `.opencode/skills/release-check/SKILL.md` triggers on the wrong prompts and has no validation helper. How should I refactor its frontmatter and eval fixtures?"},
    {"id": "p03", "expected": "skill-creator", "profile": "core", "prompt": "Turn our recurring Kubernetes rollout checklist into a clean OpenCode skill with positive/negative test prompts and a validator script."},
    {"id": "p04", "expected": "skill-discovery", "profile": "core", "prompt": "Across three different repositories this week we had to apply the same 6-step Vite ESM/CJS workaround after repeated agent mistakes. Should we turn that recurring pattern into a reusable skill?"},
    {"id": "p05", "expected": "skill-discovery", "profile": "core", "prompt": "Look back at the repeated corrections we've made across sessions on this workflow — does any recurring cross-project procedure warrant proposing a new skill?"},
    {"id": "p06", "expected": "agent-maintainer", "profile": "core", "prompt": "Our redacted telemetry JSON shows `@reviewer` averaged 3.4 invocations per session and drove 60% of total spend. Propose an evidence-based `AGENTS.md` edit to fix the over-delegation."},
    {"id": "p07", "expected": "agent-maintainer", "profile": "core", "prompt": "Based on this redacted benchmark report, our warm cache hit dropped and `@architect` is firing on first attempts. Diagnose the prompt/routing issue and draft a diff for `agents/*.md`."},
    {"id": "p08", "expected": "research-handoff", "profile": "core", "prompt": "I need to wrap up for today and pass this multi-file auth investigation to a fresh session tomorrow. Draft a structured handoff summary we can save in `/tmp/opencode`."},
    {"id": "p09", "expected": "research-handoff", "profile": "core", "prompt": "Compact our current investigation state, verified findings, open blockers, and next steps into a cold-start handoff doc before I switch branches."},
    {"id": "p10", "expected": "agent-maintainer", "profile": "core", "prompt": "This 4-turn refactor is burning way too many tokens and our prompt cache keeps missing. Help me plan a lower-cost model and agent execution strategy without sacrificing pass rate."},
    {"id": "p11", "expected": "agent-maintainer", "profile": "core", "prompt": "Our agent runs are getting way too expensive per task — advise on how to cut token spend and eliminate unnecessary subagent overhead on multi-turn sessions."},
    {"id": "p12", "expected": "diagnosing-bugs", "profile": "upstream", "prompt": "Our worker queue intermittently hangs in production under concurrent load and the failure disappears whenever we add print statements. Help me set up a systematic root-cause investigation."},
    {"id": "p13", "expected": "diagnosing-bugs", "profile": "upstream", "prompt": "Latency on our search endpoint regressed 4x after last week's release and nobody knows which subsystem caused it. Lay out a tight repro-first debugging plan before touching code."},
    {"id": "p14", "expected": "sciencejournal-audit", "profile": "science", "prompt": "Audit this offline synthetic ScienceJournal workshop fixture manifest for family-key isolation, owner consent, receipt integrity, and credit-transfer policy compliance."},
    {"id": "p15", "expected": "sciencejournal-audit", "profile": "science", "prompt": "Check whether a synthetic ScienceJournal package with a 4-credit transfer and mismatched model family passes read-only audit policy."},
    {"id": "p16", "expected": "sciencejournal-operator", "profile": "science", "prompt": "Run a dry-run operator preflight on our offline synthetic ScienceJournal submission package before review (no live network calls)."},
    {"id": "p17", "expected": "sciencejournal-operator", "profile": "science", "prompt": "Prepare a fixture-only ScienceJournal operator validation checklist for an upcoming workshop package without executing any live publishing actions."},
    {"id": "p18", "expected": "scientific-critical-thinking", "profile": "science", "prompt": "Critically evaluate the internal validity, potential confounders, selection bias, and GRADE certainty of evidence for an unblinded retrospective cohort study."},
    {"id": "p19", "expected": "scientific-critical-thinking", "profile": "science", "prompt": "Identify logical fallacies and experimental-design weaknesses in a paper claiming a supplement cuts recovery time by 40% without a placebo arm."},
    {"id": "p20", "expected": "statistical-analysis", "profile": "science", "prompt": "I have skewed continuous measurements across three independent treatment groups (n=25 each). Which statistical test should I use, what assumptions must I check, and how do I report effect sizes in APA format?"},
    {"id": "p21", "expected": "statistical-power", "profile": "science", "prompt": "Before recruiting participants for a two-arm RCT, how many subjects per group do I need for 80% power at alpha=0.05 to detect a modest standardized mean difference of 0.35?"},
    {"id": "p22", "expected": "statistical-power", "profile": "science", "prompt": "Calculate the minimum detectable effect size for an existing clinical dataset with 40 patients per arm at 90% power."},
    {"id": "p23", "expected": "peer-review", "profile": "science", "prompt": "Draft a structured, evidence-bounded peer review report for a biomedical preprint evaluating methodology, statistical rigor, and reproducibility."},
    {"id": "p24", "expected": "openchamber-extension", "profile": "extensions", "prompt": "We have a failing `check:sdk` gate and packaging issue in the OMOS queues OpenChamber extension repository. Outline the verification and release workflow."},
    {"id": "p25", "expected": "openchamber-extension", "profile": "extensions", "prompt": "Help me triage an OpenChamber SDK issue that affects our three public directory extensions and plan the compatibility check."},

    # --- 25 HARD NEAR-MISS NEGATIVE CONTROLS (share domain vocabulary, MUST NOT trigger skills!) ---
    {"id": "n01", "expected": None, "profile": "core", "prompt": "Add a one-line note to our repo's `AGENTS.md` stating that we use 2-space indentation in YAML."},
    {"id": "n02", "expected": None, "profile": "core", "prompt": "What is the YAML frontmatter syntax for a standard Markdown blog post in Hugo?"},
    {"id": "n03", "expected": None, "profile": "core", "prompt": "Summarize the last 3 git commit messages in two bullet points: `fix typo`, `bump version`, `update README`."},
    {"id": "n04", "expected": None, "profile": "core", "prompt": "Write a 2-sentence Slack status update letting my teammate know PR #42 is merged."},
    {"id": "n05", "expected": None, "profile": "core", "prompt": "What does HTTP 429 Too Many Requests mean, and what header tells a client when to retry?"},
    {"id": "n06", "expected": None, "profile": "core", "prompt": "How many tokens is roughly 1,000 English words in a typical BPE tokenizer? Answer in one sentence."},
    {"id": "n07", "expected": None, "profile": "core", "prompt": "Explain what prompt caching does in modern LLM APIs in 3 concise bullet points."},
    {"id": "n08", "expected": None, "profile": "core", "prompt": "Rename `count` to `total_count` in this 2-line Python snippet: `count = len(items); return count`."},
    {"id": "n09", "expected": None, "profile": "core", "prompt": "What is a SQLite read-only URI connection string in Python's `sqlite3` module?"},
    {"id": "n10", "expected": None, "profile": "core", "prompt": "Explain the difference between a soft symlink and a hard link on Linux."},
    {"id": "n11", "expected": None, "profile": "core", "prompt": "Why does `json.loads` in Python fail on trailing commas?"},
    {"id": "n12", "expected": None, "profile": "core", "prompt": "Write a regex matching lowercase kebab-case identifiers like `my-tool-name`."},
    {"id": "n13", "expected": None, "profile": "upstream", "prompt": "Why does Python raise `SyntaxError: expected ':'` on `if x == 1 print(x)`?"},
    {"id": "n14", "expected": None, "profile": "upstream", "prompt": "Explain the difference between `time.time()` and `time.monotonic()` in Python in two sentences."},
    {"id": "n15", "expected": None, "profile": "upstream", "prompt": "What does `KeyError` mean when indexing a Python dictionary?"},
    {"id": "n16", "expected": None, "profile": "science", "prompt": "Define what a p-value is in one plain-English sentence for a general audience."},
    {"id": "n17", "expected": None, "profile": "science", "prompt": "How do I compute the arithmetic mean and median of a Python list `[1, 2, 3, 10]` using the `statistics` module?"},
    {"id": "n18", "expected": None, "profile": "science", "prompt": "What is the SHA-256 hex digest length in characters?"},
    {"id": "n19", "expected": None, "profile": "science", "prompt": "Explain what JSON schema boolean validation checks in JavaScript vs Python."},
    {"id": "n20", "expected": None, "profile": "science", "prompt": "Give a 2-sentence definition of double-blind randomization in clinical trials."},
    {"id": "n21", "expected": None, "profile": "science", "prompt": "Write a 3-line Python snippet to format a float to 2 decimal places."},
    {"id": "n22", "expected": None, "profile": "extensions", "prompt": "How do I deduplicate a TypeScript string array while preserving order?"},
    {"id": "n23", "expected": None, "profile": "extensions", "prompt": "What is the difference between `dependencies` and `devDependencies` in `package.json`?"},
    {"id": "n24", "expected": None, "profile": "extensions", "prompt": "Fix the grammar in this README sentence: 'This extension show reset time for codex.'"},
    {"id": "n25", "expected": None, "profile": "core", "prompt": "What does `chmod 600` do to a file on Linux?"},
]


def _skills_for_profile(profile: str) -> list[Path]:
    if profile == "none":
        return []
    dirs = [p for p in sorted((TOOLKIT_ROOT / "skills" / "core").iterdir()) if (p / "SKILL.md").is_file()]
    if profile == "science":
        dirs.extend(
            p for p in sorted((TOOLKIT_ROOT / "skills" / "profiles" / "science").iterdir()) if (p / "SKILL.md").is_file()
        )
    elif profile == "extensions":
        dirs.extend(
            p for p in sorted((TOOLKIT_ROOT / "skills" / "profiles" / "extensions").iterdir()) if (p / "SKILL.md").is_file()
        )
    elif profile == "upstream":
        dirs.extend(
            p for p in sorted((TOOLKIT_ROOT / "skills" / "upstream").iterdir()) if (p / "SKILL.md").is_file()
        )
    return dirs


def run_single_trigger_case(
    case: dict[str, Any], *, model: str, auth_json: str, opencode_bin: str = "opencode"
) -> dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix=f"trig-{case['id']}-", dir="/tmp/opencode"))
    try:
        xdg_cfg = tmp / "cfg"
        xdg_data = tmp / "data"
        xdg_state = tmp / "state"
        xdg_cache = tmp / "cache"
        work = tmp / "work"
        for d in (xdg_cfg / "opencode" / "skills", xdg_data, xdg_state, xdg_cache, work):
            d.mkdir(parents=True, exist_ok=True)

        (xdg_cfg / "opencode" / "opencode.json").write_text(
            json.dumps(
                {
                    "model": model,
                    "agent": {"title": {"disable": True}, "explore": {"disable": True}, "general": {"disable": True}},
                    "policies": [
                        {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                        {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
                        {"action": "tool.use", "resource": "shell:*", "effect": "deny"},
                        {"action": "tool.use", "resource": "edit:*", "effect": "deny"},
                        {"action": "tool.use", "resource": "write:*", "effect": "deny"},
                        {"action": "tool.use", "resource": "subagent:*", "effect": "deny"},
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (xdg_cfg / "opencode" / "AGENTS.md").write_text(
            (TOOLKIT_ROOT / "global" / "AGENTS.md").read_text(encoding="utf-8"), encoding="utf-8"
        )
        for sdir in _skills_for_profile(case["profile"]):
            shutil.copytree(sdir, xdg_cfg / "opencode" / "skills" / sdir.name)

        env = os.environ.copy()
        env.update(
            {
                "XDG_CONFIG_HOME": str(xdg_cfg),
                "XDG_DATA_HOME": str(xdg_data),
                "XDG_STATE_HOME": str(xdg_state),
                "XDG_CACHE_HOME": str(xdg_cache),
                "OPENCODE_FAKE_VCS": "git",
            }
        )
        subprocess.run(
            [opencode_bin, "auth", "import", "--standalone"],
            env=env,
            input=auth_json,
            text=True,
            check=True,
            capture_output=True,
        )

        # ZERO meta-nudge: pass the natural user prompt verbatim!
        try:
            proc = subprocess.run(
                [
                    opencode_bin,
                    "run",
                    "--standalone",
                    "--agent=build",
                    f"--model={model}",
                    "--format=json",
                    "--auto",
                    case["prompt"],
                ],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=150,
            )
        except subprocess.TimeoutExpired:
            expected = case["expected"]
            return {
                "id": case["id"],
                "kind": "positive" if expected is not None else "negative",
                "profile": case["profile"],
                "expected": expected,
                "invoked": [],
                "custom_invoked": [],
                "status": "error",
                "passed": None,
                "exact_single_match": False,
                "first_step_input_tokens": None,
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "rc": -1,
            }
        invoked: list[str] = []
        had_error = False
        had_completion = False
        first_step_input_tokens: int | None = None
        total_input_tokens = 0
        total_output_tokens = 0
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            etype = ev.get("type")
            if etype == "error":
                had_error = True
            elif etype == "step_finish":
                had_completion = True
                part = ev.get("part") or {}
                tok = part.get("tokens") or {}
                cache = tok.get("cache") or {}
                in_tot = int(tok.get("input") or 0) + int(cache.get("read") or 0) + int(cache.get("write") or 0)
                out_tot = int(tok.get("output") or 0) + int(tok.get("reasoning") or 0)
                if first_step_input_tokens is None and in_tot > 0:
                    first_step_input_tokens = in_tot
                total_input_tokens += in_tot
                total_output_tokens += out_tot
            elif etype == "text":
                had_completion = True
            elif etype == "tool_use":
                part = ev.get("part") or {}
                if part.get("tool") == "skill":
                    sid = (part.get("state") or {}).get("input", {}).get("id")
                    if sid:
                        invoked.append(str(sid))

        expected = case["expected"]
        kind = "positive" if expected is not None else "negative"
        # Separate custom toolkit skills from OpenCode's built-in `opencode`/`report` skills
        custom_invoked = [s for s in invoked if s not in ("opencode", "report")]
        if proc.returncode != 0 or had_error or not had_completion:
            return {
                "id": case["id"],
                "kind": kind,
                "profile": case["profile"],
                "expected": expected,
                "invoked": invoked,
                "custom_invoked": custom_invoked,
                "status": "error",
                "passed": None,
                "exact_single_match": False,
                "first_step_input_tokens": first_step_input_tokens,
                "total_input_tokens": total_input_tokens,
                "total_output_tokens": total_output_tokens,
                "rc": proc.returncode,
            }

        passed = (expected in custom_invoked) if expected is not None else (len(custom_invoked) == 0)
        exact_single = (custom_invoked == [expected]) if expected is not None else (len(custom_invoked) == 0)
        return {
            "id": case["id"],
            "kind": kind,
            "profile": case["profile"],
            "expected": expected,
            "invoked": invoked,
            "custom_invoked": custom_invoked,
            "status": "pass" if passed else "fail",
            "passed": passed,
            "exact_single_match": exact_single,
            "first_step_input_tokens": first_step_input_tokens,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "rc": proc.returncode,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def measure_standing_token_overhead(*, model: str, auth_json: str, opencode_bin: str) -> dict[str, Any]:
    """Measure exact cold first-step prompt token count with 0 skills vs core vs core+science vs core+extensions."""
    probe_prompt = "Reply with OK only."
    out: dict[str, Any] = {}
    for prof in ("none", "core", "extensions", "science"):
        r = run_single_trigger_case(
            {"id": f"overhead-{prof}", "expected": None, "profile": prof, "prompt": probe_prompt},
            model=model,
            auth_json=auth_json,
            opencode_bin=opencode_bin,
        )
        out[prof] = {
            "skill_count": len(_skills_for_profile(prof)),
            "first_step_input_tokens": r["first_step_input_tokens"],
            "status": r["status"],
        }
    base = out["none"]["first_step_input_tokens"]
    if isinstance(base, int):
        for prof, rec in out.items():
            if isinstance(rec["first_step_input_tokens"], int):
                rec["delta_vs_none_tokens"] = rec["first_step_input_tokens"] - base
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Run realistic non-nudged skill activation & standing-token eval")
    parser.add_argument("--model", default="github-copilot/gpt-6.2-sol#high")
    parser.add_argument("--provider", default="github-copilot")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out-dir", type=Path, default=BENCH_ROOT / "reports" / "trigger-eval-realistic")
    args = parser.parse_args()

    auth_json = subprocess.check_output(["opencode", "auth", "export", args.provider], text=True)
    bin_tmp: Path | None = None
    opencode_bin = "opencode"
    cached_tar = BENCH_ROOT / ".cache" / "opencode-cli-linux-x64-2.5.1.tgz"
    if cached_tar.is_file():
        bin_tmp = Path(tempfile.mkdtemp(prefix="trig-oc251-", dir="/tmp/opencode"))
        with tarfile.open(cached_tar) as tf:
            tf.extract("package/bin/opencode", path=bin_tmp, filter="data")
        opencode_bin = str(bin_tmp / "package" / "bin" / "opencode")
        os.chmod(opencode_bin, 0o755)

    try:
        print("=== Measuring standing <available_skills> token overhead ===", flush=True)
        overhead = measure_standing_token_overhead(model=args.model, auth_json=auth_json, opencode_bin=opencode_bin)
        for prof, rec in overhead.items():
            print(
                f"  profile={prof:10s} skills={rec['skill_count']:2d} first_step_in={rec['first_step_input_tokens']} "
                f"delta={rec.get('delta_vs_none_tokens')}",
                flush=True,
            )

        print("\n=== Running N=25 natural positive / N=25 hard near-miss negative cases (ZERO meta-nudges) ===", flush=True)
        results_by_id: dict[str, dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = {
                pool.submit(
                    run_single_trigger_case,
                    case,
                    model=args.model,
                    auth_json=auth_json,
                    opencode_bin=opencode_bin,
                ): case
                for case in TRIGGER_CASES
            }
            done_n = 0
            for fut in concurrent.futures.as_completed(futs):
                r = fut.result()
                results_by_id[r["id"]] = r
                done_n += 1
                mark = r["status"].upper()
                print(
                    f"[{done_n:02d}/{len(TRIGGER_CASES)}] {r['id']} ({r['kind']:8s}) exp={str(r['expected']):28s} got={r['invoked']} -> {mark}",
                    flush=True,
                )
        results = [results_by_id[c["id"]] for c in TRIGGER_CASES]
    finally:
        if bin_tmp is not None:
            shutil.rmtree(bin_tmp, ignore_errors=True)

    errors = [r for r in results if r["status"] == "error"]
    pos = [r for r in results if r["kind"] == "positive" and r["status"] != "error"]
    neg = [r for r in results if r["kind"] == "negative" and r["status"] != "error"]
    tp = sum(1 for r in pos if r["passed"])
    exact_pos = sum(1 for r in pos if r.get("exact_single_match"))
    fp = sum(1 for r in neg if not r["passed"])
    tpr = tp / len(pos) if pos else 0.0
    exact_rate = exact_pos / len(pos) if pos else 0.0
    fpr = fp / len(neg) if neg else 0.0

    # Per-skill breakdown
    per_skill: dict[str, dict[str, int]] = {}
    for r in pos:
        sk = str(r["expected"])
        b = per_skill.setdefault(sk, {"tp": 0, "exact": 0, "total": 0})
        b["total"] += 1
        if r["passed"]:
            b["tp"] += 1
        if r.get("exact_single_match"):
            b["exact"] += 1

    summary = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "model": args.model,
        "nudged": False,
        "standing_token_overhead": overhead,
        "positive_n": len(pos),
        "positive_tp": tp,
        "positive_exact_single": exact_pos,
        "activation_rate": round(tpr, 4),
        "exact_single_skill_rate": round(exact_rate, 4),
        "activation_wilson_95ci": wilson_ci(tp, len(pos)),
        "negative_n": len(neg),
        "negative_fp": fp,
        "unwanted_activation_rate": round(fpr, 4),
        "unwanted_wilson_95ci": wilson_ci(fp, len(neg)),
        "infra_errors": len(errors),
        "per_skill_recall": per_skill,
        "goals": {"activation_min": 0.90, "unwanted_max": 0.10},
        "goals_met": len(errors) == 0 and len(pos) > 0 and len(neg) > 0 and tpr >= 0.90 and fpr <= 0.10,
        "cases": results,
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Realistic Non-Nudged Skill Activation & Standing Token Tax Report (N=25 Pos / N=25 Hard Neg)",
        "",
        f"- **Model:** `{args.model}` (`nudged: false` — verbatim natural prompts, hard near-miss negatives)",
        f"- **Activation (TPR):** {tp}/{len(pos)} ({tpr*100:.1f}%) — 95% Wilson CI: {summary['activation_wilson_95ci']} (Goal: >=90%)",
        f"- **Exact Single-Custom-Skill Match:** {exact_pos}/{len(pos)} ({exact_rate*100:.1f}%) (tracks cross-skill co-activation)",
        f"- **Unwanted Activation (FPR):** {fp}/{len(neg)} ({fpr*100:.1f}%) — 95% Wilson CI: {summary['unwanted_wilson_95ci']} (Goal: <=10%)",
        f"- **Infra Errors:** {len(errors)} | **Goals Met:** `{summary['goals_met']}`",
        "",
        "## Standing `<available_skills>` Token Overhead (Cold Step 1)",
        "",
        "| Profile | Skills Loaded | First-Step Input Tokens | Delta vs 0 Skills |",
        "| --- | ---: | ---: | ---: |",
    ]
    for prof, rec in overhead.items():
        md.append(
            f"| {prof} | {rec['skill_count']} | {rec['first_step_input_tokens']} | {rec.get('delta_vs_none_tokens', '—')} |"
        )
    md.extend(
        [
            "",
            "## Per-Skill Natural Recall & Single-Skill Specificity",
            "",
            "| Skill | Recall (TP/Total) | Exact Single-Skill |",
            "| --- | ---: | ---: |",
        ]
    )
    for sk, b in sorted(per_skill.items()):
        md.append(f"| {sk} | {b['tp']}/{b['total']} ({b['tp']/b['total']*100:.0f}%) | {b['exact']}/{b['total']} |")

    md.extend(
        [
            "",
            "## All 50 Cases",
            "",
            "| ID | Kind | Profile | Expected | Custom Invoked | All Invoked | Result |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for r in results:
        md.append(
            f"| {r['id']} | {r['kind']} | {r['profile']} | {r['expected'] or '—'} | "
            f"{', '.join(r.get('custom_invoked') or []) or '—'} | {', '.join(r['invoked']) or '—'} | {r['status'].upper()} |"
        )
    (args.out_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(
        f"\nNatural Activation: {tp}/{len(pos)} ({tpr*100:.1f}%) | Exact Single: {exact_pos}/{len(pos)} ({exact_rate*100:.1f}%) "
        f"| Hard-Neg Unwanted: {fp}/{len(neg)} ({fpr*100:.1f}%) | Errors: {len(errors)}"
    )
    return 0 if len(errors) == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
