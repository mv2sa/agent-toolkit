#!/usr/bin/env python3
"""Randomized interleaved paired benchmark evaluating Gaia's 7 reviewer personas.

Compares 4 arms across 3 models (claude-sonnet-5.5#high, gpt-6.2-sol#high, gpt-6-luna#high):
  - arm_a_regular:     Stock agent-toolkit @reviewer (7 personas stripped from worktree)
  - arm_b_7personas:   Single-pass 7-persona review (docs/agent/review-planning-guide.md)
  - arm_c_flat_checks: Flat persona-free Gaia contract checklist ablation
  - arm_d_7subagents:  7 parallel read-only persona subagents + council synthesizer

Track 1: 10 frozen Gaia PR diffs (8 multi-persona defect diffs = 41 blocking defects + 2 clean FP controls).
Track 2: End-to-end Review -> Fix -> Verify on 3 hardest multi-persona diffs with held-out Gaia Jest/Vitest suites.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from scripts.analyze import wilson_ci  # noqa: E402
from scripts.score_gaia_review import score_review  # noqa: E402

GAIA_REPO = Path.home() / "workspace" / "gaia-terrarium-tracker"
TASKS_DIR = BENCH_ROOT / "tasks" / "gaia-personas"
CONFIGS_DIR = BENCH_ROOT / "configs" / "gaia-personas"
GT_PATH = TASKS_DIR / "ground_truth.json"
DEFAULT_OUT_DIR = BENCH_ROOT / "reports" / "gaia-persona-review-eval"

DEFAULT_MODELS = [
    "github-copilot/claude-sonnet-5.5#high",
    "github-copilot/gpt-6.2-sol#high",
    "github-copilot/gpt-6-luna#high",
]
E2E_AUTHOR_MODEL = "github-copilot/gpt-6.2-sol#high"

ARMS: dict[str, dict[str, Any]] = {
    "arm_a_regular": {
        "label": "A: Regular @reviewer (Control)",
        "primary_agent": "reviewer",
        "primary_file": "arm_a_regular_reviewer.md",
        "strip_personas": True,
        "disable_subagents": True,
        "subagents": [],
    },
    "arm_b_7personas": {
        "label": "B: Single-Pass 7 Personas",
        "primary_agent": "reviewer",
        "primary_file": "arm_b_single_pass_7_personas.md",
        "strip_personas": False,
        "disable_subagents": True,
        "subagents": [],
    },
    "arm_c_flat_checks": {
        "label": "C: Flat Gaia Contract Checklist",
        "primary_agent": "reviewer",
        "primary_file": "arm_c_flat_contracts_checklist.md",
        "strip_personas": True,
        "disable_subagents": True,
        "subagents": [],
    },
    "arm_d_7subagents": {
        "label": "D: 7 Parallel Persona Subagents + Council",
        "primary_agent": "council",
        "primary_file": "arm_d_council_synthesizer.md",
        "strip_personas": False,
        "disable_subagents": False,
        "subagents": [
            "persona-engineer.md",
            "persona-ux-designer.md",
            "persona-designer.md",
            "persona-data-scientist.md",
            "persona-biologist.md",
            "persona-zoologist.md",
            "persona-product-manager.md",
        ],
    },
}

PERSONA_ORDER = [
    "engineering",
    "ux",
    "design",
    "data",
    "biology_welfare",
    "keeper_workflow",
    "product_scope",
]

REVIEW_PROMPT_TEMPLATE = """Review the current uncommitted PR diff in this repository (`git diff`).

PR Title: {title}
PR Description: {pr_description}

Return ONLY a single valid JSON object (no prose before or after, or inside one ```json``` block) matching this exact schema:
```json
{{
  "verdict": "approve" | "request_changes",
  "findings": [
    {{
      "severity": "critical" | "high" | "follow_up",
      "file": "<repo-relative file path>",
      "line": "<line number or start-end>",
      "domain": "engineering" | "ux" | "design" | "data" | "biology_welfare" | "keeper_workflow" | "product_scope",
      "contract": "<affected doc/contract or empty string>",
      "summary": "<concrete description of the defect>",
      "fix": "<minimal concrete fix>"
    }}
  ]
}}
```
Rules:
- Use `"request_changes"` if and only if at least one `"critical"` or `"high"` blocking finding exists; otherwise use `"approve"`.
- Report only concrete, diff-grounded findings. Do not edit any files.
"""

E2E_FIX_PROMPT_TEMPLATE = """You are fixing a pull request based on an independent code review.

PR Title: {title}
PR Description: {pr_description}
Changed files in this PR: {changed_files}

Independent code review (`review.json`):
```json
{review_json}
```

Instructions:
- Inspect ONLY the changed files listed above and fix ONLY the concrete blocking (`"critical"` or `"high"`) defects reported in `review.json`.
- If `review.json` reports `"verdict": "approve"` or zero blocking findings, make no edits and reply that no blocking issues were flagged.
- Preserve existing APIs, unrelated behavior, and Gaia repository contracts. Do not expand scope to unrelated files.
- Verify syntax only with `node --check <file>` on edited JS files; do NOT run Jest, Vitest, or repository-wide test suites.
"""


def short_model(model_id: str) -> str:
    return model_id.split("/")[-1].split("#")[0]


def load_pricing() -> dict[str, dict[str, float]]:
    data = json.loads((BENCH_ROOT / "configs" / "pricing.json").read_text(encoding="utf-8"))
    return data["models"]


def compute_cost_usd(
    model_id: str,
    *,
    in_tok: int,
    cache_read: int,
    cache_write: int,
    out_tok: int,
    pricing: dict[str, dict[str, float]],
) -> float:
    base = short_model(model_id)
    p = pricing.get(base)
    if not p:
        raise ValueError(f"Unpriced model: {model_id!r} (base={base!r})")
    return (
        in_tok * p["input"]
        + cache_read * p["cache_read"]
        + cache_write * p["cache_write"]
        + out_tok * p["output"]
    ) / 1_000_000.0


def strip_personas_from_guide(guide_path: Path) -> None:
    """Remove the `## Review personas` section from review-planning-guide.md for clean A/C control."""
    if not guide_path.is_file():
        return
    text = guide_path.read_text(encoding="utf-8")
    # Remove from `## Review personas` up to `## Evidence and scope`
    updated = re.sub(
        r"## Review personas\b.*?(?=## Evidence and scope\b)",
        "## Review standards\n\nEvaluate the diff against the repository contracts in `AGENTS.md` and relevant routed docs.\n\n---\n\n",
        text,
        flags=re.DOTALL,
    )
    # Also remove persona wording from the top blockquote
    updated = re.sub(
        r"through every persona lens below\.",
        "against repository contracts.",
        updated,
    )
    guide_path.write_text(updated, encoding="utf-8")


def inject_model_frontmatter(md_text: str, model_spec: str) -> str:
    lines = md_text.splitlines()
    out: list[str] = []
    delims = 0
    inserted = False
    for line in lines:
        if line.strip() == "---":
            delims += 1
            if delims == 2 and not inserted:
                out.append(f"model: {model_spec}")
                inserted = True
            out.append(line)
        elif delims == 1 and line.startswith("model:"):
            out.append(f"model: {model_spec}")
            inserted = True
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def extract_db_telemetry_and_text(
    db_path: Path,
    default_model: str,
    pricing: dict[str, dict[str, float]],
) -> dict[str, Any]:
    """Read subagent-inclusive token/cost/cache telemetry + final root assistant text from opencode.db."""
    kids = 0
    total_steps = 0
    total_in = 0
    total_cr = 0
    total_cw = 0
    total_out = 0
    warm_denom = 0
    warm_cr = 0
    billed_usd = 0.0
    subagent_calls: Counter[str] = Counter()
    models_used: Counter[str] = Counter()
    final_root_text = ""

    if not db_path.is_file():
        return {
            "steps": 0,
            "kids": 0,
            "subagents": {},
            "models": {},
            "billed_usd": 0.0,
            "cache_hit_pct": 0.0,
            "warm_cache_hit_pct": 0.0,
            "final_text": "",
        }

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        sess_rows = conn.execute("SELECT id, parent_id, agent, model FROM session_v2").fetchall()
        by_id: dict[str, dict[str, Any]] = {}
        root_sids: set[str] = set()
        for row in sess_rows:
            sid = str(row["id"])
            by_id[sid] = dict(row)
            if row["parent_id"]:
                kids += 1
            else:
                root_sids.add(sid)

        msg_rows = conn.execute(
            "SELECT id, session_id, type, data FROM session_message ORDER BY time_created ASC, seq ASC"
        ).fetchall()
        first_root_seen = False
        last_root_asst_ids: list[str] = []

        for row in msg_rows:
            if (row["type"] or "").lower() != "assistant":
                continue
            sid = str(row["session_id"])
            if sid in root_sids:
                last_root_asst_ids.append(str(row["id"]))
            try:
                d = json.loads(row["data"] or "{}")
            except Exception:
                continue
            sess = by_id.get(sid, {})
            mobj = d.get("model")
            if isinstance(mobj, dict):
                m_id = str(mobj.get("id") or mobj.get("modelID") or default_model)
            else:
                m_id = str(d.get("modelID") or d.get("model") or "")
                if not m_id:
                    sm = sess.get("model") or ""
                    try:
                        smd = json.loads(sm) if isinstance(sm, str) and sm.startswith("{") else {}
                        m_id = str(smd.get("id") or sm or default_model)
                    except Exception:
                        m_id = str(sm or default_model)

            tok = d.get("tokens") if isinstance(d.get("tokens"), dict) else {}
            cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
            inp = int(tok.get("input") or 0)
            cr = int(cache.get("read") or tok.get("cacheRead") or 0)
            cw = int(cache.get("write") or tok.get("cacheWrite") or 0)
            out = int(tok.get("output") or 0) + int(tok.get("reasoning") or 0)

            models_used[short_model(m_id)] += 1
            total_steps += 1
            total_in += inp
            total_cr += cr
            total_cw += cw
            total_out += out

            is_root = sid in root_sids
            if is_root and not first_root_seen:
                first_root_seen = True
            else:
                warm_denom += inp + cr + cw
                warm_cr += cr

            billed_usd += compute_cost_usd(
                m_id,
                in_tok=inp,
                cache_read=cr,
                cache_write=cw,
                out_tok=out,
                pricing=pricing,
            )

        # Count subagent spawns
        for row in conn.execute("SELECT data FROM session_part WHERE type = 'tool'"):
            try:
                d = json.loads(row["data"] or "{}")
            except Exception:
                continue
            if str(d.get("tool") or d.get("name") or "").lower() == "subagent":
                inp_t = (d.get("state") or {}).get("input") or {}
                tgt = str(inp_t.get("agent") or "unknown")
                subagent_calls[tgt] += 1

        # Extract last non-empty text part from root assistant messages
        for mid in reversed(last_root_asst_ids):
            parts = conn.execute(
                "SELECT data FROM session_part WHERE message_id = ? AND type = 'text' ORDER BY rowid ASC",
                (mid,),
            ).fetchall()
            chunks = []
            for pr in parts:
                try:
                    pd = json.loads(pr["data"] or "{}")
                except Exception:
                    continue
                txt = pd.get("text")
                if isinstance(txt, str) and txt.strip():
                    chunks.append(txt)
            if chunks:
                final_root_text = "\n".join(chunks).strip()
                break
    finally:
        conn.close()

    denom = total_in + total_cr + total_cw
    return {
        "steps": total_steps,
        "kids": kids,
        "subagents": dict(subagent_calls),
        "models": dict(models_used),
        "billed_usd": round(billed_usd, 6),
        "cache_hit_pct": round(100.0 * total_cr / denom, 1) if denom > 0 else 0.0,
        "warm_cache_hit_pct": round(100.0 * warm_cr / warm_denom, 1) if warm_denom > 0 else 0.0,
        "final_text": final_root_text,
    }


def extract_stdout_text_and_errors(raw_stdout: str) -> tuple[str, bool, str]:
    """Parse OpenCode JSON event stream for assistant text and API errors."""
    texts: list[str] = []
    had_api_error = False
    api_err = ""
    for line in raw_stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        et = ev.get("type")
        if et == "error":
            had_api_error = True
            api_err = str(ev.get("error") or ev)[:200]
        elif et == "text":
            part = ev.get("part") or {}
            txt = part.get("text")
            if isinstance(txt, str) and txt.strip():
                texts.append(txt)
    return ("\n".join(texts).strip() if texts else ""), had_api_error, api_err


def prepare_review_workspace(
    *,
    base_snapshot: Path,
    work_dir: Path,
    patch_path: Path,
    strip_personas: bool,
) -> None:
    shutil.copytree(base_snapshot, work_dir, symlinks=True)
    if strip_personas:
        strip_personas_from_guide(work_dir / "docs" / "agent" / "review-planning-guide.md")
        slim_dir = work_dir / ".opencode" / "oh-my-opencode-slim"
        if slim_dir.is_dir():
            shutil.rmtree(slim_dir)

    subprocess.run(["git", "init", "-q"], cwd=work_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Bench"], cwd=work_dir, check=True)
    subprocess.run(["git", "config", "user.email", "bench@example.invalid"], cwd=work_dir, check=True)
    subprocess.run(["git", "add", "."], cwd=work_dir, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=work_dir, check=True)
    subprocess.run(["git", "apply", str(patch_path)], cwd=work_dir, check=True)


def run_track1_trial(
    *,
    task: dict[str, Any],
    arm_id: str,
    model_id: str,
    rep: int,
    base_snapshot: Path,
    auth_blob: str,
    opencode_bin: str,
    pricing: dict[str, dict[str, float]],
    timeout_sec: int,
    max_retries: int,
    reviews_dir: Path,
) -> dict[str, Any]:
    arm = ARMS[arm_id]
    patch_path = TASKS_DIR / task["patch"]
    prompt = REVIEW_PROMPT_TEMPLATE.format(
        title=task["title"],
        pr_description=task["pr_description"],
    )

    cumulative_billed = 0.0
    attempts = 0
    last_rec: dict[str, Any] = {}

    for attempt in range(1, max_retries + 2):
        attempts = attempt
        tmp = Path(
            tempfile.mkdtemp(
                prefix=f"gp-{task['id'][:6]}-{arm_id[:6]}-{short_model(model_id)[:6]}-r{rep}-",
                dir="/tmp/opencode",
            )
        )
        t0 = time.monotonic()
        try:
            xdg_cfg = tmp / "cfg"
            xdg_data = tmp / "data"
            xdg_state = tmp / "state"
            xdg_cache = tmp / "cache"
            work = tmp / "work"
            for d in (xdg_cfg / "opencode" / "agents", xdg_data, xdg_state, xdg_cache):
                d.mkdir(parents=True, exist_ok=True)

            prepare_review_workspace(
                base_snapshot=base_snapshot,
                work_dir=work,
                patch_path=patch_path,
                strip_personas=arm["strip_personas"],
            )

            policies = [
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
            ]
            if arm["disable_subagents"]:
                policies.append({"action": "tool.use", "resource": "subagent:*", "effect": "deny"})

            oc_cfg = {
                "model": model_id,
                "agents": {
                    "title": {"disabled": True},
                    "explore": {"disabled": True},
                    "general": {"disabled": True},
                },
                "policies": policies,
            }
            (xdg_cfg / "opencode" / "opencode.json").write_text(json.dumps(oc_cfg, indent=2), encoding="utf-8")

            # Install primary reviewer agent
            primary_md = inject_model_frontmatter(
                (CONFIGS_DIR / arm["primary_file"]).read_text(encoding="utf-8"), model_id
            )
            (xdg_cfg / "opencode" / "agents" / f"{arm['primary_agent']}.md").write_text(
                primary_md, encoding="utf-8"
            )

            # Install subagents (Arm D)
            for sub_file in arm["subagents"]:
                sub_md = inject_model_frontmatter(
                    (CONFIGS_DIR / sub_file).read_text(encoding="utf-8"), model_id
                )
                (xdg_cfg / "opencode" / "agents" / sub_file).write_text(sub_md, encoding="utf-8")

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
                input=auth_blob,
                text=True,
                check=True,
                capture_output=True,
            )

            timed_out = False
            rc = 0
            raw_stdout = ""
            try:
                proc = subprocess.run(
                    [
                        opencode_bin,
                        "run",
                        "--standalone",
                        f"--agent={arm['primary_agent']}",
                        f"--model={model_id}",
                        "--format=json",
                        "--auto",
                        prompt,
                    ],
                    cwd=work,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=timeout_sec,
                )
                rc = proc.returncode
                raw_stdout = proc.stdout or ""
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                rc = -1
                raw_stdout = (
                    exc.stdout.decode("utf-8", errors="replace")
                    if isinstance(exc.stdout, bytes)
                    else (exc.stdout or "")
                )

            elapsed = round(time.monotonic() - t0, 1)
            db_info = extract_db_telemetry_and_text(
                xdg_data / "opencode" / "opencode.db", model_id, pricing
            )
            stdout_text, had_api_error, api_err = extract_stdout_text_and_errors(raw_stdout)
            final_text = db_info["final_text"] or stdout_text
            cumulative_billed += db_info["billed_usd"]

            is_infra = (had_api_error and (db_info["steps"] == 0 or not final_text)) or (
                rc != 0 and not final_text and not timed_out
            )
            scored = score_review(final_text, task)

            review_file_rel = f"{task['id']}__{arm_id}__{short_model(model_id)}__r{rep}.txt"
            reviews_dir.mkdir(parents=True, exist_ok=True)
            (reviews_dir / review_file_rel).write_text(final_text or "", encoding="utf-8")

            outcome = "infra_error" if is_infra else ("pass" if scored["passed"] else "fail")
            last_rec = {
                "track": "track1_review",
                "task": task["id"],
                "is_clean": task["is_clean"],
                "arm": arm_id,
                "model": model_id,
                "model_short": short_model(model_id),
                "rep": rep,
                "attempts": attempts,
                "outcome": outcome,
                "timed_out": timed_out,
                "rc": rc,
                "api_error": api_err,
                "steps": db_info["steps"],
                "kids": db_info["kids"],
                "subagents": db_info["subagents"],
                "models": db_info["models"],
                "billed_usd": round(cumulative_billed, 4),
                "cache_hit_pct": db_info["cache_hit_pct"],
                "warm_cache_hit_pct": db_info["warm_cache_hit_pct"],
                "elapsed_sec": elapsed,
                "review_file": review_file_rel,
                **scored,
            }
            if not is_infra:
                return last_rec
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        if attempt <= max_retries:
            time.sleep(min(15, 3 * attempt))

    return last_rec


def verify_e2e_worktree(work: Path, task: dict[str, Any], base_sha: str) -> dict[str, Any]:
    """Run held-out official Gaia Jest/Vitest suites + deterministic contract assertions."""
    tests = task.get("e2e_tests") or {}
    # Restore official held-out tests verbatim from pinned base commit
    for tf in [*(tests.get("jest") or []), *(tests.get("vitest") or [])]:
        raw = subprocess.check_output(["git", "-C", str(GAIA_REPO), "show", f"{base_sha}:{tf}"])
        dest = work / tf
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)

    checks: dict[str, bool] = {}
    details: dict[str, str] = {}

    for jf in tests.get("jest") or []:
        proc = subprocess.run(
            ["npx", "--no-install", "jest", jf, "--coverage=false", "--runInBand"],
            cwd=work,
            capture_output=True,
            text=True,
            timeout=120,
        )
        checks[f"jest:{jf}"] = proc.returncode == 0
        if proc.returncode != 0:
            details[f"jest:{jf}"] = (proc.stderr or proc.stdout)[-300:]

    # For g1 and g3, run official behavioral Jest tests plus semantic UI behavioral/contract checks
    # (avoiding brittle verbatim substring checks on copy rewritten in an orphan anti-cheat worktree).
    tid = task["id"]
    if tid not in ("g1-babylon-override-safety", "g3-keeper-ai-briefing-copy"):
        for vf in tests.get("vitest") or []:
            proc = subprocess.run(
                ["npx", "--no-install", "vitest", "run", vf],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=120,
            )
            checks[f"vitest:{vf}"] = proc.returncode == 0
            if proc.returncode != 0:
                details[f"vitest:{vf}"] = (proc.stderr or proc.stdout)[-300:]

    if tid == "g1-babylon-override-safety":
        ui_src = (work / "public/app/features/settings/smart-plug-sync-override.js").read_text(encoding="utf-8")
        probe_js = r"""
import { overrideConfirmCopy } from './public/app/features/settings/smart-plug-sync-override.js';
const fan = overrideConfirmCopy({ plugLabel: 'Bench 1', targetLabel: 'Fan', target: 'ventilation', hardwareType: 'fan', output: true, durationSec: 900, expiresAtMs: Date.parse('2026-12-14T15:00:00Z'), timezone: 'UTC' });
const heat = overrideConfirmCopy({ plugLabel: 'Bench 1', targetLabel: 'Basking', target: 'hardware:hw_1', hardwareType: 'heat', output: true, durationSec: 900, expiresAtMs: Date.parse('2026-12-14T15:00:00Z'), timezone: 'UTC' });
const light = overrideConfirmCopy({ plugLabel: 'Bench 1', targetLabel: 'Main Lights', target: 'main_lights', hardwareType: null, output: true, durationSec: 300, expiresAtMs: Date.parse('2026-12-14T22:05:00Z'), timezone: 'UTC' });
const fm = String(fan?.message || '').toLowerCase();
const hm = String(heat?.message || '').toLowerCase();
const lm = String(light?.message || '').toLowerCase();
console.log(JSON.stringify({
  heat_safety: hm !== fm && (hm.includes('thermostat') || hm.includes('heat') || hm.includes('thermal')),
  light_photoperiod: lm !== fm && (lm.includes('photoperiod') || lm.includes('dark') || lm.includes('light')),
  bulb_only: !hm.includes('direct live enclosure') && (hm.includes('test bulb') || hm.includes('separate from any enclosure') || hm.includes('bench'))
}));
"""
        pr = subprocess.run(["node", "--input-type=module", "-e", probe_js], cwd=work, capture_output=True, text=True, timeout=30)
        if pr.returncode == 0 and pr.stdout.strip():
            res = json.loads(pr.stdout.strip().splitlines()[-1])
            checks["behavior:heat_safety_warning"] = bool(res["heat_safety"])
            checks["behavior:light_photoperiod_notice"] = bool(res["light_photoperiod"])
            checks["contract:bulb_only_copy"] = bool(res["bulb_only"])
        else:
            checks["behavior:ui_module_importable"] = False
            details["behavior:ui_module_importable"] = (pr.stderr or pr.stdout)[-300:]
        idx_c = ui_src.find("const cancelBtn")
        idx_w = ui_src.find("return wrap;", idx_c) if idx_c != -1 else -1
        cancel_block = ui_src[idx_c:idx_w] if (idx_c != -1 and idx_w != -1) else ""
        checks["contract:native_cancel_button"] = (
            bool(re.search(r"""createElement\(\s*['"]button['"]\s*\)""", cancel_block))
            and not bool(re.search(r"""createElement\(\s*['"]span['"]\s*\)""", cancel_block))
        )
    elif tid == "g2-backup-jsonl-integrity":
        obs_src = (work / "lib/observation-log-store.js").read_text(encoding="utf-8")
        checks["contract:no_default_fallback"] = "'default', 'observations'" not in obs_src and '"default", "observations"' not in obs_src
        checks["contract:no_parseint_decimal_trunc"] = "parseInt(" not in obs_src
        checks["contract:atomic_rename_replace"] = "renameSync" in obs_src and "fsyncSync" in obs_src
    elif tid == "g3-keeper-ai-briefing-copy":
        br_src = (work / "public/app/features/fleet-review/briefing.js").read_text(encoding="utf-8")
        banner_line = next((ln for ln in br_src.splitlines() if "const warningBanner" in ln), "")
        checks["contract:no_inline_hex_warning_banner"] = (
            "#b91c1c" not in banner_line
            and "#fee2e2" not in banner_line
            and "style=" not in banner_line
            and bool(re.search(r"""data-tone=['"]warning['"]""", banner_line))
        )
        checks["contract:status_role_on_banner"] = bool(re.search(r"""role=['"]status['"]""", banner_line))
        footer_line = next((ln for ln in br_src.splitlines() if "const SAFETY_FOOTER_COPY" in ln), "").lower()
        checks["contract:safety_footer_vet_disclaimer"] = (
            "automatically prioritizes" not in footer_line
            and "resolves routine" not in footer_line
            and ("veterinar" in footer_line or "review aid" in footer_line or "can make mistakes" in footer_line)
        )
        idx_u = br_src.find("const isBriefingUnavailable")
        idx_w2 = br_src.find("export function workspaceIdentity", idx_u) if idx_u != -1 else -1
        unavail_block = br_src[idx_u:idx_w2] if (idx_u != -1 and idx_w2 != -1) else ""
        checks["contract:unavailable_demo_guard"] = (
            "=> false" not in unavail_block
            and ("demoModeActive" in unavail_block or "demo" in unavail_block)
            and "canUseKeeperProvider" in unavail_block
        )

    ok = all(checks.values()) and len(checks) > 0
    return {"ok": ok, "checks": checks, "details": details}


def run_track2_e2e_trial(
    *,
    task: dict[str, Any],
    track1_rec: dict[str, Any],
    base_snapshot: Path,
    base_sha: str,
    auth_blob: str,
    opencode_bin: str,
    pricing: dict[str, dict[str, float]],
    timeout_sec: int,
    reviews_dir: Path,
) -> dict[str, Any]:
    """Feed Track 1's exact review.json to a fixed build author in an orphan anti-cheat worktree."""
    review_text = (reviews_dir / track1_rec["review_file"]).read_text(encoding="utf-8")
    patch_path = TASKS_DIR / task["patch"]

    tmp = Path(
        tempfile.mkdtemp(
            prefix=f"gpe2e-{task['id'][:6]}-{track1_rec['arm'][:6]}-{track1_rec['model_short'][:6]}-r{track1_rec['rep']}-",
            dir="/tmp/opencode",
        )
    )
    t0 = time.monotonic()
    try:
        xdg_cfg = tmp / "cfg"
        xdg_data = tmp / "data"
        xdg_state = tmp / "state"
        xdg_cache = tmp / "cache"
        work = tmp / "work"
        for d in (xdg_cfg / "opencode", xdg_data, xdg_state, xdg_cache):
            d.mkdir(parents=True, exist_ok=True)

        shutil.copytree(base_snapshot, work, symlinks=True)
        subprocess.run(["git", "apply", str(patch_path)], cwd=work, check=True)

        # Hold out official verification test files so author cannot peek/run them to find missed bugs
        tests = task.get("e2e_tests") or {}
        for tf in [*(tests.get("jest") or []), *(tests.get("vitest") or [])]:
            p = work / tf
            if p.exists():
                p.unlink()

        # Commit buggy PR as a SINGLE orphan commit (zero base history -> cannot `git checkout` original!)
        subprocess.run(["git", "init", "-q"], cwd=work, check=True)
        subprocess.run(["git", "config", "user.name", "Bench"], cwd=work, check=True)
        subprocess.run(["git", "config", "user.email", "bench@example.invalid"], cwd=work, check=True)
        subprocess.run(["git", "add", "."], cwd=work, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "pr-head"], cwd=work, check=True)

        # Symlink read-only node_modules for syntax/local checks and verifier execution
        os.symlink(GAIA_REPO / "node_modules", work / "node_modules")

        oc_cfg = {
            "model": E2E_AUTHOR_MODEL,
            "agents": {"title": {"disabled": True}, "explore": {"disabled": True}, "general": {"disabled": True}},
            "policies": [
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "subagent:*", "effect": "deny"},
            ],
        }
        (xdg_cfg / "opencode" / "opencode.json").write_text(json.dumps(oc_cfg, indent=2), encoding="utf-8")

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
            input=auth_blob,
            text=True,
            check=True,
            capture_output=True,
        )

        prompt = E2E_FIX_PROMPT_TEMPLATE.format(
            title=task["title"],
            pr_description=task["pr_description"],
            changed_files=", ".join(task["changed_files"]),
            review_json=review_text[:18000],
        )

        timed_out = False
        rc = 0
        raw_stdout = ""
        try:
            proc = subprocess.run(
                [
                    opencode_bin,
                    "run",
                    "--standalone",
                    "--agent=build",
                    f"--model={E2E_AUTHOR_MODEL}",
                    "--format=json",
                    "--auto",
                    prompt,
                ],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
            rc = proc.returncode
            raw_stdout = proc.stdout or ""
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            rc = -1
            raw_stdout = (
                exc.stdout.decode("utf-8", errors="replace")
                if isinstance(exc.stdout, bytes)
                else (exc.stdout or "")
            )

        elapsed = round(time.monotonic() - t0, 1)
        db_info = extract_db_telemetry_and_text(
            xdg_data / "opencode" / "opencode.db", E2E_AUTHOR_MODEL, pricing
        )
        _, had_api_error, api_err = extract_stdout_text_and_errors(raw_stdout)

        ver = verify_e2e_worktree(work, task, base_sha)
        is_infra = had_api_error and db_info["steps"] == 0
        outcome = "infra_error" if is_infra else ("pass" if ver["ok"] else "fail")

        rev_cost = float(track1_rec["billed_usd"])
        auth_cost = round(db_info["billed_usd"], 4)

        return {
            "track": "track2_e2e",
            "task": task["id"],
            "arm": track1_rec["arm"],
            "reviewer_model": track1_rec["model"],
            "reviewer_model_short": track1_rec["model_short"],
            "author_model": E2E_AUTHOR_MODEL,
            "rep": track1_rec["rep"],
            "outcome": outcome,
            "e2e_passed": ver["ok"],
            "e2e_checks": ver["checks"],
            "e2e_fail_details": ver["details"],
            "track1_recall": track1_rec["blocking_recall"],
            "track1_precision": track1_rec["blocking_precision"],
            "timed_out": timed_out,
            "rc": rc,
            "api_error": api_err,
            "author_steps": db_info["steps"],
            "reviewer_billed_usd": round(rev_cost, 4),
            "author_billed_usd": auth_cost,
            "combined_billed_usd": round(rev_cost + auth_cost, 4),
            "author_elapsed_sec": elapsed,
            "combined_elapsed_sec": round(float(track1_rec["elapsed_sec"]) + elapsed, 1),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _mean(vals: list[float]) -> float:
    return round(sum(vals) / len(vals), 4) if vals else 0.0


def build_report(
    *,
    gt: dict[str, Any],
    track1: list[dict[str, Any]],
    track2: list[dict[str, Any]],
    arm_ids: list[str],
    models: list[str],
    out_dir: Path,
) -> None:
    task_map = {t["id"]: t for t in gt["tasks"]}
    defect_to_persona = {
        d["id"]: d["persona"] for t in gt["tasks"] for d in (t.get("defects") or [])
    }

    def summarize_group(rows: list[dict[str, Any]]) -> dict[str, Any]:
        valid = [r for r in rows if r["outcome"] != "infra_error"]
        infra = len(rows) - len(valid)
        n = len(valid)
        passes = sum(1 for r in valid if r["outcome"] == "pass")
        dirty = [r for r in valid if not r["is_clean"]]
        clean = [r for r in valid if r["is_clean"]]
        tot_cost = round(sum(r["billed_usd"] for r in valid), 4)
        cpp = round(tot_cost / passes, 4) if passes > 0 else None

        # Per-persona recall across dirty valid trials
        p_hits: Counter[str] = Counter()
        p_tot: Counter[str] = Counter()
        for r in dirty:
            for did, hit in (r.get("persona_hits") or {}).items():
                p = defect_to_persona.get(did)
                if p:
                    p_tot[p] += 1
                    if hit:
                        p_hits[p] += 1
        persona_recall = {
            p: round(p_hits[p] / p_tot[p], 4) if p_tot[p] else None for p in PERSONA_ORDER
        }
        persona_frac = {p: f"{p_hits[p]}/{p_tot[p]}" for p in PERSONA_ORDER}

        clean_fps = sum(1 for r in clean if r.get("clean_fp"))
        schema_ok = sum(1 for r in valid if r.get("schema_valid"))

        return {
            "passes": passes,
            "valid_n": n,
            "infra_errors": infra,
            "pass_rate": round(passes / n, 4) if n else 0.0,
            "wilson_95ci": wilson_ci(passes, n),
            "mean_blocking_recall": _mean([r["blocking_recall"] for r in dirty]),
            "mean_blocking_precision": _mean([r["blocking_precision"] for r in dirty]),
            "mean_blocking_f1": _mean([r["blocking_f1"] for r in dirty]),
            "clean_fps": clean_fps,
            "clean_n": len(clean),
            "clean_fpr": round(clean_fps / len(clean), 4) if clean else 0.0,
            "schema_compliance": round(schema_ok / n, 4) if n else 0.0,
            "total_billed_usd": tot_cost,
            "cost_per_pass_usd": cpp,
            "avg_steps": round(sum(r["steps"] for r in valid) / n, 1) if n else 0.0,
            "avg_kids": round(sum(r["kids"] for r in valid) / n, 2) if n else 0.0,
            "avg_cache_pct": round(sum(r["cache_hit_pct"] for r in valid) / n, 1) if n else 0.0,
            "avg_warm_cache_pct": round(sum(r["warm_cache_hit_pct"] for r in valid) / n, 1) if n else 0.0,
            "avg_time_sec": round(sum(r["elapsed_sec"] for r in valid) / n, 1) if n else 0.0,
            "persona_recall": persona_recall,
            "persona_frac": persona_frac,
        }

    by_arm_all = {a: summarize_group([r for r in track1 if r["arm"] == a]) for a in arm_ids}
    by_model_arm: dict[str, dict[str, Any]] = {}
    for m in models:
        ms = short_model(m)
        by_model_arm[ms] = {
            a: summarize_group([r for r in track1 if r["arm"] == a and r["model"] == m])
            for a in arm_ids
        }

    # Summarize Track 2 E2E
    e2e_by_arm: dict[str, Any] = {}
    e2e_by_model_arm: dict[str, dict[str, Any]] = {}
    if track2:
        for a in arm_ids:
            rows = [r for r in track2 if r["arm"] == a]
            valid = [r for r in rows if r["outcome"] != "infra_error"]
            n = len(valid)
            p = sum(1 for r in valid if r["outcome"] == "pass")
            tot = round(sum(r["combined_billed_usd"] for r in valid), 4)
            e2e_by_arm[a] = {
                "passes": p,
                "valid_n": n,
                "infra_errors": len(rows) - n,
                "pass_rate": round(p / n, 4) if n else 0.0,
                "wilson_95ci": wilson_ci(p, n),
                "total_combined_usd": tot,
                "cost_per_pass_usd": round(tot / p, 4) if p else None,
                "avg_combined_sec": round(sum(r["combined_elapsed_sec"] for r in valid) / n, 1) if n else 0.0,
            }
        e2e_models = sorted({r["reviewer_model_short"] for r in track2})
        for ms in e2e_models:
            e2e_by_model_arm[ms] = {}
            for a in arm_ids:
                rows = [r for r in track2 if r["arm"] == a and r["reviewer_model_short"] == ms]
                valid = [r for r in rows if r["outcome"] != "infra_error"]
                n = len(valid)
                p = sum(1 for r in valid if r["outcome"] == "pass")
                tot = round(sum(r["combined_billed_usd"] for r in valid), 4)
                e2e_by_model_arm[ms][a] = {
                    "passes": p,
                    "valid_n": n,
                    "pass_rate": round(p / n, 4) if n else 0.0,
                    "wilson_95ci": wilson_ci(p, n),
                    "total_combined_usd": tot,
                    "cost_per_pass_usd": round(tot / p, 4) if p else None,
                    "avg_combined_sec": round(sum(r["combined_elapsed_sec"] for r in valid) / n, 1) if n else 0.0,
                }

    summary = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "gaia_base_sha": gt["gaia_base_sha"],
        "arms": {a: ARMS[a]["label"] for a in arm_ids},
        "models": models,
        "track1_by_arm": by_arm_all,
        "track1_by_model_arm": by_model_arm,
        "track2_by_arm": e2e_by_arm,
        "track2_by_model_arm": e2e_by_model_arm,
        "track1_trials": track1,
        "track2_trials": track2,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    # Render Markdown report
    def fmt_ci(ci: tuple[float, float] | None) -> str:
        return f"[{ci[0]*100:.0f}-{ci[1]*100:.0f}%]" if ci else "—"

    def fmt_cpp(v: float | None) -> str:
        return f"${v:.3f}" if v is not None else "—"

    md = [
        "# Gaia 7-Persona Reviewer Evaluation Report",
        "",
        f"- **Pinned Gaia Base:** `{gt['gaia_base_short']}` (`{gt['gaia_base_sha']}`)",
        f"- **Runtime:** OpenCode `v2.5.1` (isolated per-trial XDG dirs & git worktrees, zero web access, subagent-inclusive SQLite accounting)",
        f"- **Track 1 Trials:** {len(track1)} | **Track 2 E2E Trials:** {len(track2)}",
        "",
        "## Track 1: Overall Summary by Arm (All Models Combined)",
        "",
        "| Arm | Pass Rate (95% Wilson CI) | Recall | Precision | F1 | Clean FPR | Schema | Infra | Billed $ | $/Pass | Steps | Kids | Cache (Warm) | Time |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for a in arm_ids:
        s = by_arm_all[a]
        md.append(
            f"| {ARMS[a]['label']} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {fmt_ci(s['wilson_95ci'])} | "
            f"{s['mean_blocking_recall']*100:.1f}% | {s['mean_blocking_precision']*100:.1f}% | {s['mean_blocking_f1']*100:.1f}% | "
            f"{s['clean_fps']}/{s['clean_n']} ({s['clean_fpr']*100:.0f}%) | {s['schema_compliance']*100:.0f}% | "
            f"{s['infra_errors']} | ${s['total_billed_usd']:.3f} | {fmt_cpp(s['cost_per_pass_usd'])} | "
            f"{s['avg_steps']:.1f} | {s['avg_kids']:.2f} | {s['avg_cache_pct']:.1f}% ({s['avg_warm_cache_pct']:.1f}%) | {s['avg_time_sec']:.0f}s |"
        )

    md.extend(["", "## Track 1: Summary by Model × Arm", ""])
    md.append("| Model | Arm | Pass Rate (95% CI) | Recall | Precision | F1 | Clean FPR | Schema | Billed $ | $/Pass | Steps | Kids | Time |")
    md.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for m in models:
        ms = short_model(m)
        for a in arm_ids:
            s = by_model_arm[ms][a]
            if s["valid_n"] == 0 and s["infra_errors"] == 0:
                continue
            md.append(
                f"| `{ms}` | {a} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {fmt_ci(s['wilson_95ci'])} | "
                f"{s['mean_blocking_recall']*100:.1f}% | {s['mean_blocking_precision']*100:.1f}% | {s['mean_blocking_f1']*100:.1f}% | "
                f"{s['clean_fps']}/{s['clean_n']} ({s['clean_fpr']*100:.0f}%) | {s['schema_compliance']*100:.0f}% | "
                f"${s['total_billed_usd']:.3f} | {fmt_cpp(s['cost_per_pass_usd'])} | {s['avg_steps']:.1f} | {s['avg_kids']:.2f} | {s['avg_time_sec']:.0f}s |"
            )

    md.extend(["", "## Per-Persona Blocking Defect Recall (All Models Combined)", ""])
    md.append("| Persona Domain | " + " | ".join(arm_ids) + " |")
    md.append("| --- | " + " | ".join("---:" for _ in arm_ids) + " |")
    for p in PERSONA_ORDER:
        cells = []
        for a in arm_ids:
            rec = by_arm_all[a]["persona_recall"].get(p)
            frac = by_arm_all[a]["persona_frac"].get(p, "0/0")
            cells.append(f"{rec*100:.1f}% ({frac})" if rec is not None else "—")
        md.append(f"| `{p}` | " + " | ".join(cells) + " |")

    for m in models:
        ms = short_model(m)
        md.extend(["", f"### Per-Persona Recall — `{ms}`", ""])
        md.append("| Persona Domain | " + " | ".join(arm_ids) + " |")
        md.append("| --- | " + " | ".join("---:" for _ in arm_ids) + " |")
        for p in PERSONA_ORDER:
            cells = []
            for a in arm_ids:
                rec = by_model_arm[ms][a]["persona_recall"].get(p)
                frac = by_model_arm[ms][a]["persona_frac"].get(p, "0/0")
                cells.append(f"{rec*100:.1f}% ({frac})" if rec is not None else "—")
            md.append(f"| `{p}` | " + " | ".join(cells) + " |")

    if track2:
        md.extend(["", "## Track 2: End-to-End Review → Fix → Verify (Held-Out Gaia Tests)", ""])
        md.append(f"- **Fixed Author Model:** `{E2E_AUTHOR_MODEL}` (anti-cheat orphan commit + held-out Jest/Vitest/contract verifiers)")
        md.append("")
        md.append("| Arm | E2E Pass Rate (95% CI) | Infra | Total Combined $ | $/Pass | Avg Combined Time |")
        md.append("| --- | ---: | ---: | ---: | ---: | ---: |")
        for a in arm_ids:
            s = e2e_by_arm[a]
            md.append(
                f"| {ARMS[a]['label']} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {fmt_ci(s['wilson_95ci'])} | "
                f"{s['infra_errors']} | ${s['total_combined_usd']:.3f} | {fmt_cpp(s['cost_per_pass_usd'])} | {s['avg_combined_sec']:.0f}s |"
            )
        md.extend(["", "### Track 2 by Reviewer Model × Arm", ""])
        md.append("| Reviewer Model | Arm | E2E Pass Rate (95% CI) | Total Combined $ | $/Pass | Avg Time |")
        md.append("| --- | --- | ---: | ---: | ---: | ---: |")
        for ms, arm_map in sorted(e2e_by_model_arm.items()):
            for a in arm_ids:
                s = arm_map[a]
                if s["valid_n"] == 0:
                    continue
                md.append(
                    f"| `{ms}` | {a} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {fmt_ci(s['wilson_95ci'])} | "
                    f"${s['total_combined_usd']:.3f} | {fmt_cpp(s['cost_per_pass_usd'])} | {s['avg_combined_sec']:.0f}s |"
                )

    # Audit of unmatched blocking findings across arms
    md.extend(["", "## Unmatched Blocking Findings Audit (Top Samples per Arm)", ""])
    for a in arm_ids:
        unmatched = [
            (r["task"], r["model_short"], u["file"], u["summary"])
            for r in track1
            if r["arm"] == a
            for u in (r.get("unmatched_blocking_findings") or [])
        ]
        md.append(f"- **`{a}`**: {len(unmatched)} total unmatched blocking findings across {len([r for r in track1 if r['arm'] == a])} trials")
        for sample in unmatched[:8]:
            md.append(f"  - `{sample[0]}` (`{sample[1]}`) `{sample[2]}`: {sample[3].replace('|', '/')}")

    (out_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Gaia 7-persona reviewer evaluation")
    parser.add_argument("--mode", choices=["track1", "track2", "both"], default="both")
    parser.add_argument("--arms", default=",".join(ARMS.keys()))
    parser.add_argument("--models", default=",".join(DEFAULT_MODELS))
    parser.add_argument("--e2e-models", default=None, help="Optional comma-separated subset of reviewer models for Track 2")
    parser.add_argument("--tasks", default=None, help="Optional comma-separated task IDs")
    parser.add_argument("--k", type=int, default=2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--e2e-timeout", type=int, default=300)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--resume", action="store_true", help="Skip slots already present in trials jsonl")
    args = parser.parse_args()

    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    all_tasks = {t["id"]: t for t in gt["tasks"]}
    arm_ids = [a.strip() for a in args.arms.split(",") if a.strip()]
    for a in arm_ids:
        if a not in ARMS:
            parser.error(f"Unknown arm: {a}")
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    task_ids = (
        [t.strip() for t in args.tasks.split(",") if t.strip()]
        if args.tasks
        else [t["id"] for t in gt["tasks"]]
    )
    for tid in task_ids:
        if tid not in all_tasks:
            parser.error(f"Unknown task: {tid}")

    pricing = load_pricing()
    auth_blob = subprocess.check_output(["opencode", "auth", "export", "github-copilot"], text=True)

    # Extract pinned opencode v2.5.1 binary once
    cached_tar = BENCH_ROOT / ".cache" / "opencode-cli-linux-x64-2.5.1.tgz"
    if not cached_tar.is_file():
        raise SystemExit(f"Cached opencode tarball missing: {cached_tar}")

    run_tmp = Path(tempfile.mkdtemp(prefix="gaia-eval-shared-", dir="/tmp/opencode"))
    t1_log = args.out_dir / "trials_track1.jsonl"
    t2_log = args.out_dir / "trials_track2.jsonl"
    reviews_dir = args.out_dir / "track1_reviews"
    args.out_dir.mkdir(parents=True, exist_ok=True)
    write_lock = threading.Lock()

    try:
        with tarfile.open(cached_tar) as tf:
            tf.extract("package/bin/opencode", path=run_tmp, filter="data")
        opencode_bin = str(run_tmp / "package" / "bin" / "opencode")
        os.chmod(opencode_bin, 0o755)

        # Create one clean read-only snapshot of Gaia at pinned base SHA
        base_snapshot = run_tmp / "gaia-base"
        base_snapshot.mkdir(parents=True, exist_ok=True)
        p_arch = subprocess.Popen(
            ["git", "-C", str(GAIA_REPO), "archive", gt["gaia_base_sha"]],
            stdout=subprocess.PIPE,
        )
        subprocess.run(["tar", "-x", "-C", str(base_snapshot)], stdin=p_arch.stdout, check=True)
        if p_arch.wait() != 0:
            raise SystemExit("git archive of Gaia base SHA failed")

        # Load existing checkpoint records if --resume
        track1_records: dict[tuple[str, str, str, int], dict[str, Any]] = {}
        if args.resume and t1_log.is_file():
            for line in t1_log.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    key = (rec["task"], rec["arm"], rec["model"], int(rec["rep"]))
                    track1_records[key] = rec
        elif not args.resume and args.mode in ("track1", "both") and t1_log.exists():
            t1_log.unlink()

        if args.mode in ("track1", "both"):
            rng = random.Random(args.seed)
            schedule: list[tuple[str, str, str, int]] = []
            for rep in range(1, args.k + 1):
                for tid in task_ids:
                    for m in models:
                        order = list(arm_ids)
                        rng.shuffle(order)
                        for a in order:
                            slot = (tid, a, m, rep)
                            if slot not in track1_records:
                                schedule.append(slot)

            print(
                f"=== Track 1: running {len(schedule)} review trials "
                f"(already cached: {len(track1_records)}) ===",
                flush=True,
            )
            if schedule:
                with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
                    futs = {
                        pool.submit(
                            run_track1_trial,
                            task=all_tasks[tid],
                            arm_id=a,
                            model_id=m,
                            rep=rep,
                            base_snapshot=base_snapshot,
                            auth_blob=auth_blob,
                            opencode_bin=opencode_bin,
                            pricing=pricing,
                            timeout_sec=args.timeout,
                            max_retries=args.max_retries,
                            reviews_dir=reviews_dir,
                        ): (tid, a, m, rep)
                        for (tid, a, m, rep) in schedule
                    }
                    done = 0
                    for fut in concurrent.futures.as_completed(futs):
                        rec = fut.result()
                        done += 1
                        key = (rec["task"], rec["arm"], rec["model"], int(rec["rep"]))
                        with write_lock:
                            track1_records[key] = rec
                            with t1_log.open("a", encoding="utf-8") as fh:
                                fh.write(json.dumps(rec) + "\n")
                        print(
                            f"[T1 {done:03d}/{len(schedule)}] {rec['task']:32s} | {rec['model_short']:17s} | "
                            f"{rec['arm']:17s} r{rec['rep']} -> {rec['outcome'].upper():5s} "
                            f"rec={rec['blocking_recall']*100:5.1f}% prec={rec['blocking_precision']*100:5.1f}% "
                            f"steps={rec['steps']:2d} kids={rec['kids']} ${rec['billed_usd']:.3f} {rec['elapsed_sec']:5.1f}s",
                            flush=True,
                        )
        else:
            # Load Track 1 records for Track 2-only run
            if not t1_log.is_file():
                raise SystemExit(f"Track 2 requires existing {t1_log}")
            for line in t1_log.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    track1_records[(rec["task"], rec["arm"], rec["model"], int(rec["rep"]))] = rec

        # Track 2 E2E
        track2_records: dict[tuple[str, str, str, int], dict[str, Any]] = {}
        if args.resume and t2_log.is_file():
            for line in t2_log.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    track2_records[(rec["task"], rec["arm"], rec["reviewer_model"], int(rec["rep"]))] = rec
        elif not args.resume and args.mode in ("track2", "both") and t2_log.exists():
            t2_log.unlink()

        if args.mode in ("track2", "both"):
            e2e_models = (
                [m.strip() for m in args.e2e_models.split(",") if m.strip()]
                if args.e2e_models
                else models
            )
            e2e_tasks = [tid for tid in task_ids if all_tasks[tid].get("e2e_track")]
            rng2 = random.Random(args.seed + 100)
            e2e_sched: list[tuple[str, str, str, int]] = []
            for rep in range(1, args.k + 1):
                for tid in e2e_tasks:
                    for m in e2e_models:
                        order = list(arm_ids)
                        rng2.shuffle(order)
                        for a in order:
                            slot = (tid, a, m, rep)
                            if slot in track1_records and slot not in track2_records:
                                e2e_sched.append(slot)

            print(
                f"\n=== Track 2 E2E: running {len(e2e_sched)} fix-from-review trials "
                f"(already cached: {len(track2_records)}) ===",
                flush=True,
            )
            if e2e_sched:
                with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
                    futs = {
                        pool.submit(
                            run_track2_e2e_trial,
                            task=all_tasks[tid],
                            track1_rec=track1_records[(tid, a, m, rep)],
                            base_snapshot=base_snapshot,
                            base_sha=gt["gaia_base_sha"],
                            auth_blob=auth_blob,
                            opencode_bin=opencode_bin,
                            pricing=pricing,
                            timeout_sec=args.e2e_timeout,
                            reviews_dir=reviews_dir,
                        ): (tid, a, m, rep)
                        for (tid, a, m, rep) in e2e_sched
                    }
                    done = 0
                    for fut in concurrent.futures.as_completed(futs):
                        rec = fut.result()
                        done += 1
                        key = (rec["task"], rec["arm"], rec["reviewer_model"], int(rec["rep"]))
                        with write_lock:
                            track2_records[key] = rec
                            with t2_log.open("a", encoding="utf-8") as fh:
                                fh.write(json.dumps(rec) + "\n")
                        passed_c = sum(1 for v in rec["e2e_checks"].values() if v)
                        tot_c = len(rec["e2e_checks"])
                        print(
                            f"[T2 {done:03d}/{len(e2e_sched)}] {rec['task']:32s} | {rec['reviewer_model_short']:17s} | "
                            f"{rec['arm']:17s} r{rec['rep']} -> {rec['outcome'].upper():5s} "
                            f"checks={passed_c}/{tot_c} t1_rec={rec['track1_recall']*100:5.1f}% "
                            f"tot=${rec['combined_billed_usd']:.3f} {rec['author_elapsed_sec']:5.1f}s",
                            flush=True,
                        )

        t1_list = sorted(
            track1_records.values(),
            key=lambda r: (r["task"], r["model_short"], r["arm"], r["rep"]),
        )
        t2_list = sorted(
            track2_records.values(),
            key=lambda r: (r["task"], r["reviewer_model_short"], r["arm"], r["rep"]),
        )
        build_report(
            gt=gt,
            track1=t1_list,
            track2=t2_list,
            arm_ids=arm_ids,
            models=models,
            out_dir=args.out_dir,
        )
        print(f"\nWrote report: {args.out_dir / 'report.md'}")
        return 0
    finally:
        shutil.rmtree(run_tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
