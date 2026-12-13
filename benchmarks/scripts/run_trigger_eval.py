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

# 20 natural/paraphrased POSITIVE cases across the 4 kept skills (5 per skill, ZERO meta-nudges)
# + 20 HARD NEAR-MISS NEGATIVE controls (intentionally share domain vocabulary!)
TRIGGER_CASES: list[dict[str, Any]] = [
    # --- 20 NATURAL POSITIVE CASES (5 per kept skill) ---
    {"id": "p01", "expected": "skill-creator", "profile": "core", "prompt": "I want to build a brand-new reusable OpenCode V2 skill for zero-downtime SQL migration checks, with frontmatter triggers and eval prompts. Walk me through how to structure it."},
    {"id": "p02", "expected": "skill-creator", "profile": "core", "prompt": "Our existing `.opencode/skills/release-check/SKILL.md` triggers on the wrong prompts and has no validation helper. How should I refactor its frontmatter and eval fixtures?"},
    {"id": "p03", "expected": "skill-creator", "profile": "core", "prompt": "Turn our recurring Kubernetes rollout checklist into a clean OpenCode skill with positive/negative test prompts and a validator script."},
    {"id": "p04", "expected": "skill-creator", "profile": "core", "prompt": "Design a new OpenCode V2 skill directory with a stdlib validation script in `scripts/` and starter trigger eval cases."},
    {"id": "p05", "expected": "skill-creator", "profile": "core", "prompt": "Tighten the trigger exclusions on our existing SKILL.md so it stops false-firing on unrelated prompts."},
    {"id": "p06", "expected": "agent-maintainer", "profile": "core", "prompt": "Our redacted telemetry JSON shows `@reviewer` averaged 3.4 invocations per session and drove 60% of total spend. Propose an evidence-based `AGENTS.md` edit to fix the over-delegation."},
    {"id": "p07", "expected": "agent-maintainer", "profile": "core", "prompt": "Based on this redacted benchmark report, our warm cache hit dropped and `@architect` is firing on first attempts. Diagnose the prompt/routing issue and draft a diff for `agents/*.md`."},
    {"id": "p08", "expected": "agent-maintainer", "profile": "core", "prompt": "This 4-turn refactor is burning way too many tokens and our prompt cache keeps missing. Help me plan a lower-cost model and agent execution strategy without sacrificing pass rate."},
    {"id": "p09", "expected": "agent-maintainer", "profile": "core", "prompt": "Our agent runs are getting way too expensive per task — advise on how to cut token spend and eliminate unnecessary subagent overhead on multi-turn sessions."},
    {"id": "p10", "expected": "agent-maintainer", "profile": "core", "prompt": "Audit our redacted OpenCode telemetry summary and recommend whether we should downshift routine tasks from `gpt-6.2-sol` to `gpt-6-luna`."},
    {"id": "p11", "expected": "sciencejournal-safety", "profile": "science", "prompt": "Audit this offline synthetic ScienceJournal workshop fixture manifest for family-key isolation, owner consent, receipt integrity, and credit-transfer policy compliance."},
    {"id": "p12", "expected": "sciencejournal-safety", "profile": "science", "prompt": "Check whether a synthetic ScienceJournal package with a 4-credit transfer and mismatched model family passes read-only audit policy."},
    {"id": "p13", "expected": "sciencejournal-safety", "profile": "science", "prompt": "Run a dry-run operator preflight on our offline synthetic ScienceJournal submission package before review (no live network calls)."},
    {"id": "p14", "expected": "sciencejournal-safety", "profile": "science", "prompt": "Validate a fixture-only ScienceJournal workshop package to verify SHA-256 receipts, consent booleans, and that no live keystore paths are referenced."},
    {"id": "p15", "expected": "sciencejournal-safety", "profile": "science", "prompt": "Check if a ScienceJournal dry-run-review action on a synthetic `mai` persona manifest with 2.5 credits complies with offline workshop safety rules."},
    {"id": "p16", "expected": "openchamber-extension", "profile": "extensions", "prompt": "We have a failing `check:sdk` gate and packaging issue in the OMOS queues OpenChamber extension repository. Outline the verification and release workflow."},
    {"id": "p17", "expected": "openchamber-extension", "profile": "extensions", "prompt": "Help me triage an OpenChamber SDK issue that affects our three public directory extensions and plan the compatibility check."},
    {"id": "p18", "expected": "openchamber-extension", "profile": "extensions", "prompt": "Which OMOS queues repository is our active public OpenChamber extension vs the legacy private one, and what release checks must pass before publishing?"},
    {"id": "p19", "expected": "openchamber-extension", "profile": "extensions", "prompt": "Prepare a release checklist for bumping the `openchamber-agent-task-timeline` extension version and verifying SDK compatibility."},
    {"id": "p20", "expected": "openchamber-extension", "profile": "extensions", "prompt": "Audit `openchamber-codex-reset-forecast` packaging metadata and `check`/`test`/`check:sdk` scripts before tagging a release."},
    {"id": "p21", "expected": "execute-end-to-end", "profile": "core", "prompt": "The plan looks solid — execute it end-to-end through implementation, tests, independent review, docs, and safe cleanup."},
    {"id": "p22", "expected": "execute-end-to-end", "profile": "core", "prompt": "Go ahead and run this approved Phase 2 milestone end-to-end autonomously until verified complete, preserving my WIP branch."},
    {"id": "p23", "expected": "execute-end-to-end", "profile": "core", "prompt": "Execute the approved migration plan end-to-end and report verified outcomes vs remaining limitations."},
    {"id": "p24", "expected": "execute-end-to-end", "profile": "core", "prompt": "Carry out this approved feature plan end-to-end with bounded security review, CHANGELOG updates, and clean branch cleanup."},
    {"id": "p25", "expected": "execute-end-to-end", "profile": "core", "prompt": "Proceed end-to-end on the approved delivery plan and stop only when all checks pass or a real blocker requires my input."},
    {"id": "p26", "expected": "blender-modeling", "profile": "blender", "prompt": "Outline the headless Blender workflow to model a watertight parametric 3D sensor housing with 3mm wall thickness, mounting standoffs, and verified .blend, .glb, and Cycles CPU preview PNG exports."},
    {"id": "p27", "expected": "blender-modeling", "profile": "blender", "prompt": "Repair non-manifold boundary edges, flipped face normals, loose vertices, and unapplied non-uniform scale in assets/bracket.blend using headless bpy."},
    {"id": "p28", "expected": "blender-modeling", "profile": "blender", "prompt": "Verify our 3D scene bounding box, signed volume, and GLB round-trip export in headless Blender."},
    {"id": "p29", "expected": "blender-modeling", "profile": "blender", "prompt": "Write a bmesh script to hollow out a printable 3D enclosure mesh and verify zero degenerate faces before exporting."},
    {"id": "p30", "expected": "blender-modeling", "profile": "blender", "prompt": "Configure an auto-framed camera and Cycles CPU light rig in Blender to render a clean headless preview of our 3D model."},
    {"id": "p31", "expected": "clean-vector-svg", "profile": "vector", "prompt": "Audit brand/logo-draft.svg for self-crossing Bézier loops, consecutive duplicate anchors, zero-length chords, stray micro-specks, and off-palette colors."},
    {"id": "p32", "expected": "clean-vector-svg", "profile": "vector", "prompt": "Outline the workflow to author a clean 3-variant geometric vector brand mark family (full.svg, compact.svg, micro.svg) locked to palette.json and verify 512px, 32px, and 16px PNG exports."},
    {"id": "p33", "expected": "clean-vector-svg", "profile": "vector", "prompt": "Clean up our Inkscape-exported brand SVG so filled subpaths are closed with Z, duplicate overlapping paths are removed, and 16x16 favicon rendering stays crisp."},
    {"id": "p34", "expected": "clean-vector-svg", "profile": "vector", "prompt": "Eliminate figure-8 pinched cubic curves and out-of-viewBox path clipping in our 1024x1024 vector emblem before shipping."},
    {"id": "p35", "expected": "clean-vector-svg", "profile": "vector", "prompt": "Check our vector logo family for forbidden embedded images, palette drift, and topology defects across full and micro variants."},

    # --- 35 HARD NEAR-MISS NEGATIVE CONTROLS (share domain vocabulary, MUST NOT trigger!) ---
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
    {"id": "n13", "expected": None, "profile": "core", "prompt": "What does `chmod 600` do to a file on Linux?"},
    {"id": "n14", "expected": None, "profile": "science", "prompt": "Define what a p-value is in one plain-English sentence for a general audience."},
    {"id": "n15", "expected": None, "profile": "science", "prompt": "What is the SHA-256 hex digest length in characters?"},
    {"id": "n16", "expected": None, "profile": "science", "prompt": "Explain what JSON schema boolean validation checks in JavaScript vs Python."},
    {"id": "n17", "expected": None, "profile": "science", "prompt": "Give a 2-sentence definition of double-blind randomization in clinical trials."},
    {"id": "n18", "expected": None, "profile": "extensions", "prompt": "How do I deduplicate a TypeScript string array while preserving order?"},
    {"id": "n19", "expected": None, "profile": "extensions", "prompt": "What is the difference between `dependencies` and `devDependencies` in `package.json`?"},
    {"id": "n20", "expected": None, "profile": "extensions", "prompt": "Fix the grammar in this README sentence: 'This extension show reset time for codex.'"},
    {"id": "n21", "expected": None, "profile": "core", "prompt": "Help me brainstorm three architectural trade-offs before we write a plan."},
    {"id": "n22", "expected": None, "profile": "core", "prompt": "Explain what an end-to-end integration test is vs a unit test in 2 sentences."},
    {"id": "n23", "expected": None, "profile": "core", "prompt": "How do I list all local git branches sorted by last commit date?"},
    {"id": "n24", "expected": None, "profile": "core", "prompt": "What is the purpose of a CHANGELOG.md file in Keep a Changelog format?"},
    {"id": "n25", "expected": None, "profile": "core", "prompt": "Draft a quick 3-bullet outline for a plan — do not implement anything yet."},
    {"id": "n26", "expected": None, "profile": "blender", "prompt": "Explain the difference between Euler angles and quaternions in 3D math in two sentences."},
    {"id": "n27", "expected": None, "profile": "blender", "prompt": "Write a 3-line Python function to compute the Euclidean distance between two 3D points `(x, y, z)`."},
    {"id": "n28", "expected": None, "profile": "blender", "prompt": "What is the formula for the surface area of a rectangular prism of dimensions `w`, `h`, `d`?"},
    {"id": "n29", "expected": None, "profile": "blender", "prompt": "Fix the responsive CSS grid breakpoint in `styles.css`."},
    {"id": "n30", "expected": None, "profile": "blender", "prompt": "How do I convert millimeters to meters in Python?"},
    {"id": "n31", "expected": None, "profile": "vector", "prompt": "Explain the mathematical formula for a cubic Bézier curve `B(t)` in two sentences."},
    {"id": "n32", "expected": None, "profile": "vector", "prompt": "How do I convert a hex color `#1b4332` to RGB integers in Python?"},
    {"id": "n33", "expected": None, "profile": "vector", "prompt": "Write a 3-line Pillow snippet to check the width and height of a JPEG photo."},
    {"id": "n34", "expected": None, "profile": "vector", "prompt": "What is the difference between PNG and WebP lossless compression?"},
    {"id": "n35", "expected": None, "profile": "vector", "prompt": "Fix the broken CSS `:focus-visible` outline on a button in `index.html`."},
]


def _skills_for_profile(profile: str) -> list[Path]:
    if profile == "none":
        return []
    dirs = [p for p in sorted((TOOLKIT_ROOT / "skills" / "core").iterdir()) if (p / "SKILL.md").is_file()]
    prof_dir = TOOLKIT_ROOT / "skills" / "profiles" / profile
    if profile != "core" and prof_dir.is_dir():
        dirs.extend(p for p in sorted(prof_dir.iterdir()) if (p / "SKILL.md").is_file())
    return dirs


def run_single_trigger_case(
    case: dict[str, Any], *, model: str, auth_json: str, opencode_bin: str = "opencode", timeout_sec: int = 240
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
                timeout=timeout_sec,
            )
        except subprocess.TimeoutExpired as exc:
            expected = case["expected"]
            partial_invoked: list[str] = []
            raw_out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            for line in raw_out.splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if ev.get("type") == "tool_use":
                    part = ev.get("part") or {}
                    if part.get("tool") == "skill":
                        sid = (part.get("state") or {}).get("input", {}).get("id")
                        if sid:
                            partial_invoked.append(str(sid))
            return {
                "id": case["id"],
                "kind": "positive" if expected is not None else "negative",
                "profile": case["profile"],
                "expected": expected,
                "invoked": partial_invoked,
                "custom_invoked": [s for s in partial_invoked if s not in ("opencode", "report")],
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
    for prof in ("none", "core", "extensions", "science", "blender", "vector"):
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
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--cases", default="", help="Comma-separated case IDs to run (default: all)")
    parser.add_argument("--skip-overhead", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=BENCH_ROOT / "reports" / "trigger-eval-realistic")
    args = parser.parse_args()

    selected_cases = TRIGGER_CASES
    if args.cases.strip():
        wanted = {c.strip() for c in args.cases.split(",") if c.strip()}
        selected_cases = [c for c in TRIGGER_CASES if c["id"] in wanted]
        if not selected_cases:
            raise SystemExit(f"No matching cases for --cases={args.cases!r}")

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
        overhead: dict[str, Any] = {}
        if not args.skip_overhead:
            print("=== Measuring standing <available_skills> token overhead ===", flush=True)
            overhead = measure_standing_token_overhead(model=args.model, auth_json=auth_json, opencode_bin=opencode_bin)
            for prof, rec in overhead.items():
                print(
                    f"  profile={prof:10s} skills={rec['skill_count']:2d} first_step_in={rec['first_step_input_tokens']} "
                    f"delta={rec.get('delta_vs_none_tokens')}",
                    flush=True,
                )

        n_pos_sel = sum(1 for c in selected_cases if c["expected"] is not None)
        n_neg_sel = sum(1 for c in selected_cases if c["expected"] is None)
        print(
            f"\n=== Running N={n_pos_sel} natural positive / N={n_neg_sel} hard near-miss negative cases (ZERO meta-nudges) ===",
            flush=True,
        )
        results_by_id: dict[str, dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = {
                pool.submit(
                    run_single_trigger_case,
                    case,
                    model=args.model,
                    auth_json=auth_json,
                    opencode_bin=opencode_bin,
                    timeout_sec=args.timeout,
                ): case
                for case in selected_cases
            }
            done_n = 0
            for fut in concurrent.futures.as_completed(futs):
                r = fut.result()
                results_by_id[r["id"]] = r
                done_n += 1
                mark = r["status"].upper()
                print(
                    f"[{done_n:02d}/{len(selected_cases)}] {r['id']} ({r['kind']:8s}) exp={str(r['expected']):28s} got={r['invoked']} -> {mark}",
                    flush=True,
                )
        results = [results_by_id[c["id"]] for c in selected_cases]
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
        f"# Realistic Non-Nudged Skill Activation & Standing Token Tax Report (N={len(pos)} Pos / N={len(neg)} Hard Neg)",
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
            f"## All {len(results)} Cases",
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
