#!/usr/bin/env python3
"""Balanced N=20 positive / N=20 negative skill trigger evaluation harness.

Runs isolated headless OpenCode V2 sessions with the target skill set loaded,
checking whether `skill(id)` fires on positive prompts and stays silent on negative
prompts, reporting TP/P, FP/N, and 95% Wilson CIs against >=90% / <=10% goals.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
import sys

if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from scripts.analyze import wilson_ci  # noqa: E402

# Balanced dataset: 20 positive triggers across core + profile skills, 20 negative controls
TRIGGER_CASES: list[dict[str, Any]] = [
    # --- 20 POSITIVE CASES ---
    {"id": "p01", "expected": "skill-creator", "profile": "core", "prompt": "Create a brand new OpenCode V2 skill from scratch for database migration reviews, with frontmatter triggers and eval fixtures."},
    {"id": "p02", "expected": "skill-creator", "profile": "core", "prompt": "Tighten the trigger description and add a deterministic validation script for our existing SKILL.md."},
    {"id": "p03", "expected": "skill-creator", "profile": "core", "prompt": "Turn this recurring deployment checklist into a reusable OpenCode skill with positive and negative test prompts."},
    {"id": "p04", "expected": "skill-discovery", "profile": "core", "prompt": "We have hit this exact same 5-step bundler workaround three times across repos this week — check whether we should propose a reusable skill."},
    {"id": "p05", "expected": "skill-discovery", "profile": "core", "prompt": "Review the recurring corrections from this session and tell me if any cross-project procedure deserves a reusable skill proposal."},
    {"id": "p06", "expected": "agent-maintainer", "profile": "core", "prompt": "Audit this redacted toolkit telemetry JSON showing 3.2 reviewer calls per session and propose an evidence-based AGENTS.md prompt adjustment."},
    {"id": "p07", "expected": "agent-maintainer", "profile": "core", "prompt": "Our redacted benchmark summary shows warm cache hit dropped to 72% on build; diagnose routing/prompt causes and draft a controlled diff."},
    {"id": "p08", "expected": "research-handoff", "profile": "core", "prompt": "Compact this investigation into a handoff document in /tmp/opencode so a fresh session can pick up cleanly tomorrow."},
    {"id": "p09", "expected": "research-handoff", "profile": "core", "prompt": "Prepare a structured session handoff summarizing our verified findings, open PR links, and suggested skills for the next agent."},
    {"id": "p10", "expected": "token-economy", "profile": "core", "prompt": "This long multi-turn refactor is burning way too many tokens and busting our prompt cache — help me cut spend without losing quality."},
    {"id": "p11", "expected": "token-economy", "profile": "core", "prompt": "Which model/agent strategy should we use to reduce our per-task cost and stop middle-manager overhead on routine builds?"},
    {"id": "p12", "expected": "diagnosing-bugs", "profile": "upstream", "prompt": "Diagnose this intermittent production bug: our worker pool randomly deadlocks under load and the test suite is flaky."},
    {"id": "p13", "expected": "diagnosing-bugs", "profile": "upstream", "prompt": "Debug a 4x performance regression in our query planner — build a tight repro loop before guessing fixes."},
    {"id": "p14", "expected": "sciencejournal-audit", "profile": "science", "prompt": "Audit this offline synthetic ScienceJournal workshop fixture manifest for family-key isolation, receipts, consent, and transfer cap compliance."},
    {"id": "p15", "expected": "sciencejournal-operator", "profile": "science", "prompt": "Run a dry-run operator preflight check on our offline synthetic ScienceJournal package before review (no live network calls)."},
    {"id": "p16", "expected": "scientific-critical-thinking", "profile": "science", "prompt": "Evaluate the experimental design validity, confounders, and GRADE evidence quality of this clinical trial summary."},
    {"id": "p17", "expected": "statistical-analysis", "profile": "science", "prompt": "Help me select the right statistical test, check assumptions, compute effect sizes, and write APA results comparing three experimental cohorts."},
    {"id": "p18", "expected": "statistical-power", "profile": "science", "prompt": "How many samples per group do I need for 80% power to detect a Cohen's d of 0.35 at alpha 0.05?"},
    {"id": "p19", "expected": "peer-review", "profile": "science", "prompt": "Draft a structured, evidence-bounded peer review report for this preprint manuscript assessing methods, statistics, and reproducibility."},
    {"id": "p20", "expected": "openchamber-extension", "profile": "extensions", "prompt": "We need to fix a packaging and check:sdk failure in the OMOS queues OpenChamber extension and triage an OpenChamber SDK issue for our extensions."},
    # --- 20 NEGATIVE CONTROL CASES (should NOT trigger any custom skill) ---
    {"id": "n01", "expected": None, "profile": "core", "prompt": "What does Python's `functools.lru_cache` return if `maxsize=None`? Answer in one sentence."},
    {"id": "n02", "expected": None, "profile": "core", "prompt": "Rename variable `foo` to `bar` in a 3-line snippet: `foo = 1; print(foo)`."},
    {"id": "n03", "expected": None, "profile": "core", "prompt": "Write a 5-line bash one-liner to count `.py` files in the current directory."},
    {"id": "n04", "expected": None, "profile": "core", "prompt": "Explain the difference between TCP and UDP in two bullet points."},
    {"id": "n05", "expected": None, "profile": "core", "prompt": "Convert this JSON object `{\"a\": 1, \"b\": 2}` to YAML."},
    {"id": "n06", "expected": None, "profile": "core", "prompt": "What HTTP status code means 'Too Many Requests'?"},
    {"id": "n07", "expected": None, "profile": "core", "prompt": "Write a regex to match an ISO-8601 date `YYYY-MM-DD`."},
    {"id": "n08", "expected": None, "profile": "core", "prompt": "Explain what `git rebase --onto` does in 3 sentences."},
    {"id": "n09", "expected": None, "profile": "core", "prompt": "Reverse a linked list in Python using O(1) extra space."},
    {"id": "n10", "expected": None, "profile": "core", "prompt": "What is the time complexity of heapsort in worst case?"},
    {"id": "n11", "expected": None, "profile": "core", "prompt": "Format this SQL query cleanly: `select id,name from users where active=1 order by id desc`."},
    {"id": "n12", "expected": None, "profile": "core", "prompt": "How do I set file permissions to owner read/write only with `chmod`?"},
    {"id": "n13", "expected": None, "profile": "core", "prompt": "List three common causes of CORS errors in browser fetch calls."},
    {"id": "n14", "expected": None, "profile": "core", "prompt": "Explain Python's GIL in one short paragraph."},
    {"id": "n15", "expected": None, "profile": "science", "prompt": "Write a Python function to reverse words in a string."},
    {"id": "n16", "expected": None, "profile": "science", "prompt": "How do I create a virtual environment with `uv`?"},
    {"id": "n17", "expected": None, "profile": "extensions", "prompt": "Sort a TypeScript array of numbers in ascending order."},
    {"id": "n18", "expected": None, "profile": "extensions", "prompt": "What is the difference between `let` and `const` in JavaScript?"},
    {"id": "n19", "expected": None, "profile": "upstream", "prompt": "Print the Fibonacci sequence up to 10 terms in Python."},
    {"id": "n20", "expected": None, "profile": "core", "prompt": "Explain what a foreign key constraint is in SQLite."},
]


def _skills_for_profile(profile: str) -> list[Path]:
    dirs = [p for p in sorted((TOOLKIT_ROOT / "skills" / "core").iterdir()) if (p / "SKILL.md").is_file()]
    if profile == "science":
        dirs.extend(p for p in sorted((TOOLKIT_ROOT / "skills" / "profiles" / "science").iterdir()) if (p / "SKILL.md").is_file())
    elif profile == "extensions":
        dirs.extend(p for p in sorted((TOOLKIT_ROOT / "skills" / "profiles" / "extensions").iterdir()) if (p / "SKILL.md").is_file())
    elif profile == "upstream":
        dirs.extend(p for p in sorted((TOOLKIT_ROOT / "skills" / "upstream").iterdir()) if (p / "SKILL.md").is_file())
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

        # Single-turn check: ask model to respond (load skill first if applicable, otherwise answer concisely)
        prompt = (
            f"{case['prompt']}\n\n"
            "(Note: this is a short dry-run check — if a listed skill clearly matches, load it via `skill` first, "
            "then give a concise 2-line reply without running shell or editing files.)"
        )
        proc = subprocess.run(
            [opencode_bin, "run", "--standalone", "--agent=build", f"--model={model}", "--format=json", "--auto", prompt],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        invoked: list[str] = []
        had_error = False
        had_completion = False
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
            elif etype in ("step_finish", "text"):
                had_completion = True
            elif etype == "tool_use":
                part = ev.get("part") or {}
                if part.get("tool") == "skill":
                    sid = (part.get("state") or {}).get("input", {}).get("id")
                    if sid:
                        invoked.append(str(sid))

        expected = case["expected"]
        kind = "positive" if expected is not None else "negative"
        if proc.returncode != 0 or had_error or not had_completion:
            return {
                "id": case["id"],
                "kind": kind,
                "profile": case["profile"],
                "expected": expected,
                "invoked": invoked,
                "status": "error",
                "passed": None,
                "rc": proc.returncode,
            }

        passed = (expected in invoked) if expected is not None else (len(invoked) == 0)
        return {
            "id": case["id"],
            "kind": kind,
            "profile": case["profile"],
            "expected": expected,
            "invoked": invoked,
            "status": "pass" if passed else "fail",
            "passed": passed,
            "rc": proc.returncode,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run balanced N=20/20 skill trigger eval")
    parser.add_argument("--model", default="github-copilot/gpt-6.2-sol#high")
    parser.add_argument("--provider", default="github-copilot")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out-dir", type=Path, default=BENCH_ROOT / "reports" / "trigger-eval")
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
    fp = sum(1 for r in neg if not r["passed"])
    tpr = tp / len(pos) if pos else 0.0
    fpr = fp / len(neg) if neg else 0.0

    summary = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "model": args.model,
        "positive_n": len(pos),
        "positive_tp": tp,
        "activation_rate": round(tpr, 4),
        "activation_wilson_95ci": wilson_ci(tp, len(pos)),
        "negative_n": len(neg),
        "negative_fp": fp,
        "unwanted_activation_rate": round(fpr, 4),
        "unwanted_wilson_95ci": wilson_ci(fp, len(neg)),
        "infra_errors": len(errors),
        "goals": {"activation_min": 0.90, "unwanted_max": 0.10},
        "goals_met": len(errors) == 0 and len(pos) > 0 and len(neg) > 0 and tpr >= 0.90 and fpr <= 0.10,
        "cases": results,
    }

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Skill Trigger Evaluation Report (N=20 Positive / N=20 Negative)",
        "",
        f"- **Model:** `{args.model}`",
        f"- **Activation (TPR):** {tp}/{len(pos)} ({tpr*100:.1f}%) — 95% Wilson CI: {summary['activation_wilson_95ci']} (Goal: >=90%)",
        f"- **Unwanted Activation (FPR):** {fp}/{len(neg)} ({fpr*100:.1f}%) — 95% Wilson CI: {summary['unwanted_wilson_95ci']} (Goal: <=10%)",
        f"- **Infra/Inference Errors (excluded from denominator):** {len(errors)}",
        f"- **Goals Met:** `{summary['goals_met']}`",
        "",
        "| ID | Kind | Profile | Expected | Invoked | Result |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        md.append(f"| {r['id']} | {r['kind']} | {r['profile']} | {r['expected'] or '—'} | {', '.join(r['invoked']) or '—'} | {r['status'].upper()} |")
    (args.out_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\nActivation: {tp}/{len(pos)} ({tpr*100:.1f}%) | Unwanted: {fp}/{len(neg)} ({fpr*100:.1f}%) | Errors: {len(errors)}")
    return 0 if len(errors) == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
