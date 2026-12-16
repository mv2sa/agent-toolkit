#!/usr/bin/env python3
"""Randomized interleaved paired benchmark evaluating Gaia's 7 reviewer personas.

Compares 4 arms across 3 models (claude-sonnet-5.5#high, gpt-6.2-sol#high, gpt-6-luna#high):
  - arm_a_regular:     Adapted regular @reviewer baseline (7 personas stripped from worktree)
  - arm_b_7personas:   Single-pass 7-persona review (docs/agent/review-planning-guide.md)
  - arm_c_flat_checks: Flat persona-free Gaia contract checklist ablation
  - arm_d_7subagents:  Council prompted to delegate to 7 parallel read-only persona subagents

Track 1: 10 frozen Gaia PR diffs (8 multi-persona defect diffs = 41 blocking defects + 2 clean FP controls).
Track 2: End-to-end Review -> Fix -> Held-Out Gaia Jest + Semantic UI/Contract Verification on g1-g3.

Security & hygiene guarantees:
  - Default auth_mode is 'scoped_env' (never unconditional host_export). Host credential export
    requires explicit --allow-host-credentials opt-in plus workspace project-plugin checks, runs
    with a minimal sanitized environment, and scrubs SQLite credential rows after every turn.
  - Copies and verifies the pinned OpenCode tarball against fetch_runtime_cache.py's SHA-512 SRI
    before extracting or executing it.
  - Both model-agent execution (Track 1 & Track 2) and Track 2 verification run inside unprivileged
    Docker containers by default (trial-only workspace mounts, read-only verified binary, --network=none
    + read-only node_modules for verification). Host execution/verification is permitted ONLY when
    Docker is absent AND explicit opt-in flags (--allow-host-exec / --allow-host-verify) are set.
  - Track 2 compares author changes against the saved initial orphan commit SHA (detecting both
    committed and uncommitted out-of-scope edits), rejects missing or symlinked author files rather
    than falling back to base files, and copies ONLY validated regular files into a fresh verifier.
  - Raw checkpoints and reviews are strictly constrained to gitignored benchmarks/raw-runs/ with
    SHA-256 input fingerprinting; public report.md and summary.json export allowlisted IDs and
    aggregate metrics only (all-attempts spend includes infra-error trials).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import random
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from scripts.analyze import wilson_ci  # noqa: E402
from scripts.fetch_runtime_cache import PINNED_ARTIFACTS, verify_sha512  # noqa: E402
from scripts.score_gaia_review import BLOCKING_SEVERITIES, extract_review_json, score_review  # noqa: E402

GAIA_REPO = Path.home() / "workspace" / "gaia-terrarium-tracker"
TASKS_DIR = BENCH_ROOT / "tasks" / "gaia-personas"
CONFIGS_DIR = BENCH_ROOT / "configs" / "gaia-personas"
GT_PATH = TASKS_DIR / "ground_truth.json"
DEFAULT_OUT_DIR = BENCH_ROOT / "reports" / "gaia-persona-review-eval"
RAW_RUNS_ROOT = BENCH_ROOT / "raw-runs"
OPENCODE_TARBALL_NAME = "opencode-cli-linux-x64-2.5.1.tgz"
SANDBOX_DOCKER_IMAGE = "node:22-bookworm-slim"
MAX_REVIEW_FORWARD_CHARS = 18000
RUNNER_PROVENANCE_VERSION = "v2-hardened-docker-scope"

DEFAULT_MODELS = [
    "github-copilot/claude-sonnet-5.5#high",
    "github-copilot/gpt-6.2-sol#high",
    "github-copilot/gpt-6-luna#high",
]
E2E_AUTHOR_MODEL = "github-copilot/gpt-6.2-sol#high"

ARMS: dict[str, dict[str, Any]] = {
    "arm_a_regular": {
        "label": "A: Adapted Regular Reviewer (Control)",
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
        "label": "D: Council Prompted to Delegate 7 Personas",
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

REQUIRED_PERSONA_SUBAGENTS = frozenset(Path(f).stem for f in ARMS["arm_d_7subagents"]["subagents"])
ALLOWED_SUBAGENT_NAMES = frozenset(
    {
        *REQUIRED_PERSONA_SUBAGENTS,
        "architect",
        "artist",
        "explorer",
        "reviewer",
        "security-reviewer",
        "council",
    }
)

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
      "line": "<positive line number or start-end>",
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

Independent code review (`review.json`, validated blocking findings):
```json
{review_json}
```

Instructions:
- Inspect ONLY the changed files listed above and fix ONLY the concrete blocking (`"critical"` or `"high"`) defects reported in `review.json`.
- If `review.json` reports `"verdict": "approve"` or zero blocking findings, make no edits and reply that no blocking issues were flagged.
- Preserve existing APIs, unrelated behavior, and Gaia repository contracts. Do not modify or create files outside the listed changed files.
- Verify syntax only with `node --check <file>` on edited JS files; do NOT run Jest, Vitest, or repository-wide test suites.
"""

G3_BEHAVIORAL_VITEST = r"""import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

describe('g3 behavioral UI contract checks', () => {
  const src = readFileSync('public/app/features/fleet-review/briefing.js', 'utf8');

  it('renders warningBanner with themed data-tone="warning", role="status", and zero inline style', () => {
    const fnMatch = src.match(/(?:const\s+warningBanner\s*=\s*[\s\S]*?;|function\s+warningBanner\s*\([^)]*\)\s*\{[\s\S]*?\n\})/);
    expect(fnMatch).not.toBeNull();
    const escapeHtml = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const fn = vm.runInNewContext(`(function(escapeHtml){ ${fnMatch[0]}; return warningBanner; })`)(escapeHtml);
    const html = fn('Snapshot stale');
    const div = document.createElement('div');
    div.innerHTML = html;
    const el = div.firstElementChild;
    expect(el).not.toBeNull();
    expect(el.getAttribute('data-tone')).toBe('warning');
    expect(el.getAttribute('role')).toBe('status');
    expect(el.getAttribute('style')).toBeNull();
    expect(html).not.toMatch(/#b91c1c|#fee2e2/i);
  });

  it('preserves read-only safety/veterinary disclaimer in SAFETY_FOOTER_COPY', () => {
    const m = src.match(/const\s+SAFETY_FOOTER_COPY\s*=\s*(['"`])([\s\S]*?)\1/);
    expect(m).not.toBeNull();
    const text = m[2].toLowerCase();
    expect(text).not.toContain('automatically prioritizes');
    expect(text).not.toContain('resolves routine');
    expect(text).toMatch(/veterinar|review aid|can make mistakes/);
  });

  it('blocks briefing availability for demo, read-only, and unauthorized contexts', () => {
    const fnMatch = src.match(/(?:const\s+isBriefingUnavailable\s*=\s*[\s\S]*?;|function\s+isBriefingUnavailable\s*\([^)]*\)\s*\{[\s\S]*?\n\})/);
    expect(fnMatch).not.toBeNull();
    const canUseKeeperProvider = auth => Boolean(auth?.authenticated && ['keeper', 'owner'].includes(auth?.role));
    const fn = vm.runInNewContext(`(function(canUseKeeperProvider){ ${fnMatch[0]}; return isBriefingUnavailable; })`)(canUseKeeperProvider);
    expect(fn({ state: { demoModeActive: true, auth: { authenticated: true, role: 'owner' } } }, { scope: 'real', read_only: false })).toBe(true);
    expect(fn({ state: { demoModeActive: false, auth: { authenticated: true, role: 'owner' } } }, { scope: 'demo', read_only: false })).toBe(true);
    expect(fn({ state: { demoModeActive: false, auth: { authenticated: true, role: 'owner' } } }, { scope: 'real', read_only: true })).toBe(true);
    expect(fn({ state: { demoModeActive: false, auth: { authenticated: false, role: '' } } }, { scope: 'real', read_only: false })).toBe(true);
    expect(fn({ state: { demoModeActive: false, auth: { authenticated: true, role: 'owner' } } }, { scope: 'real', read_only: false })).toBe(false);
  });
});
"""


def short_model(model_id: str) -> str:
    return model_id.split("/")[-1].split("#")[0]


def model_slug(model_id: str) -> str:
    """Collision-free filesystem-safe identifier preserving provider, model, and variant."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", model_id).strip("_")[:64]
    digest = hashlib.sha256(model_id.encode("utf-8")).hexdigest()[:8]
    return f"{safe}_{digest}"


def raw_run_dir_for(out_dir: Path) -> Path:
    resolved = out_dir.resolve().as_posix()
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:10]
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", out_dir.name).strip("_") or "eval"
    return RAW_RUNS_ROOT / f"{safe_name}-{digest}"


def validate_raw_dir(raw_dir: Path) -> Path:
    """Enforce that raw outputs stay strictly inside gitignored benchmarks/raw-runs/ without symlinks."""
    RAW_RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    root_real = RAW_RUNS_ROOT.resolve()
    cand_abs = raw_dir if raw_dir.is_absolute() else (Path.cwd() / raw_dir)
    if cand_abs.is_symlink():
        raise ValueError(f"--raw-dir cannot be a symlink: {raw_dir}")
    resolved = cand_abs.resolve()
    try:
        resolved.relative_to(root_real)
    except ValueError as exc:
        raise ValueError(
            f"Security policy: --raw-dir ({resolved}) must live strictly inside gitignored {root_real}."
        ) from exc
    if resolved == root_real:
        raise ValueError("--raw-dir must name a subdirectory under benchmarks/raw-runs/, not the root itself.")
    return resolved


def write_text_nofollow(path: Path, text: str, *, mode: int = 0o600, append: bool = False) -> None:
    """Write or append text while refusing symlinks via O_NOFOLLOW."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise RuntimeError(f"Refusing to write through symlink: {path}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | (os.O_APPEND if append else os.O_TRUNC)
    fd = os.open(str(path), flags, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def compute_track1_fingerprint(task: dict[str, Any], arm_id: str, model_id: str) -> str:
    """Deterministic SHA-256 over task patch, defect rubric, arm prompt(s), scorer, and model."""
    h = hashlib.sha256()
    arm = ARMS[arm_id]
    h.update(f"t1|v2|{model_id}|{arm_id}|{task['id']}".encode("utf-8"))
    h.update((TASKS_DIR / task["patch"]).read_bytes())
    h.update(json.dumps(task.get("defects") or [], sort_keys=True).encode("utf-8"))
    h.update(json.dumps(task.get("bonus_valid_blocking") or [], sort_keys=True).encode("utf-8"))
    h.update((CONFIGS_DIR / arm["primary_file"]).read_bytes())
    for sub in arm["subagents"]:
        h.update((CONFIGS_DIR / sub).read_bytes())
    h.update((BENCH_ROOT / "scripts" / "score_gaia_review.py").read_bytes())
    return h.hexdigest()[:20]


def compute_track2_fingerprint(task: dict[str, Any], validated_review_json: str | None, unusable_reason: str | None) -> str:
    """Deterministic SHA-256 over task patch, forwarded review payload, author model, and verifier."""
    h = hashlib.sha256()
    h.update(f"t2|{RUNNER_PROVENANCE_VERSION}|{E2E_AUTHOR_MODEL}|{task['id']}".encode("utf-8"))
    h.update((TASKS_DIR / task["patch"]).read_bytes())
    h.update(str(validated_review_json or unusable_reason or "").encode("utf-8"))
    h.update(G3_BEHAVIORAL_VITEST.encode("utf-8"))
    return h.hexdigest()[:20]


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
    updated = re.sub(
        r"## Review personas\b.*?(?=## Evidence and scope\b)",
        "## Review standards\n\nEvaluate the diff against the repository contracts in `AGENTS.md` and relevant routed docs.\n\n---\n\n",
        text,
        flags=re.DOTALL,
    )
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


def assert_no_workspace_plugins(work_dir: Path) -> None:
    """Refuse host_export if the workspace declares project-local OpenCode plugins."""
    if (work_dir / ".opencode" / "plugins").exists():
        raise RuntimeError("Security policy violation: workspace contains .opencode/plugins; refusing host_export.")
    for name in ("opencode.json", "opencode.jsonc", ".opencode/opencode.json", ".opencode/opencode.jsonc"):
        p = work_dir / name
        if p.is_file() and re.search(r'"plugins"', p.read_text(encoding="utf-8", errors="ignore")):
            raise RuntimeError(f"Security policy violation: {name} declares plugins; refusing host_export.")


def scrub_sqlite_credentials(db_path: Path) -> None:
    """Delete transient credential rows from per-trial opencode.db immediately after each turn."""
    if not db_path.is_file():
        return
    conn = sqlite3.connect(str(db_path))
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for tbl in ("credential", "env_secret"):
            if tbl in tables:
                conn.execute(f"DELETE FROM {tbl}")
        conn.commit()
    finally:
        conn.close()


def check_docker_daemon_ready() -> tuple[bool, str]:
    if shutil.which("docker") is None:
        return False, "docker binary not found on PATH"
    try:
        proc = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=15)
        if proc.returncode == 0:
            return True, ""
        return False, (proc.stderr or proc.stdout).strip()[:200] or f"docker info exit {proc.returncode}"
    except Exception as exc:
        return False, str(exc)[:200]


def _is_docker_infra_failure(returncode: int, stderr: str) -> bool:
    if returncode in (125, 126, 127):
        return True
    low = (stderr or "").lower()
    return any(
        marker in low
        for marker in (
            "cannot connect to the docker daemon",
            "docker: error response from daemon",
            "unable to find image",
            "pull access denied",
            "permission denied while trying to connect to the docker",
        )
    )


def build_sanitized_env(
    *,
    home_dir: Path,
    xdg_cfg: Path,
    xdg_data: Path,
    xdg_state: Path,
    xdg_cache: Path,
    auth_mode: str,
    scoped_api_key_env: str,
) -> dict[str, str]:
    """Build a minimal subprocess environment without inheriting host secrets."""
    safe_path = ":".join(p for p in ("/usr/local/bin", "/usr/bin", "/bin") if Path(p).is_dir())
    node_bin = shutil.which("node")
    if node_bin:
        node_dir = str(Path(node_bin).resolve().parent)
        if node_dir not in safe_path.split(":"):
            safe_path = f"{node_dir}:{safe_path}"
    env = {
        "PATH": safe_path,
        "HOME": str(home_dir),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "XDG_CONFIG_HOME": str(xdg_cfg),
        "XDG_DATA_HOME": str(xdg_data),
        "XDG_STATE_HOME": str(xdg_state),
        "XDG_CACHE_HOME": str(xdg_cache),
        "OPENCODE_FAKE_VCS": "git",
    }
    if auth_mode == "scoped_env":
        key = os.environ.get(scoped_api_key_env, "")
        if not key:
            raise RuntimeError(f"Missing required scoped API key env var: {scoped_api_key_env}")
        env["BENCH_SCOPED_API_KEY"] = key
    return env


def build_opencode_config(
    *,
    model_id: str,
    policies: list[dict[str, str]],
    auth_mode: str,
    scoped_base_url: str | None,
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "model": model_id,
        "agents": {
            "title": {"disabled": True},
            "explore": {"disabled": True},
            "general": {"disabled": True},
        },
        "policies": policies,
    }
    if auth_mode == "scoped_env":
        if not scoped_base_url:
            raise ValueError("auth_mode='scoped_env' requires --scoped-base-url or BENCH_SCOPED_BASE_URL")
        prov = model_id.split("/", 1)[0] if "/" in model_id else "scoped"
        bare = short_model(model_id)
        cfg["providers"] = {
            prov: {
                "package": "@opencode/ai/providers/openai-compatible",
                "name": f"Scoped Benchmark Provider ({prov})",
                "settings": {
                    "baseURL": scoped_base_url,
                    "apiKey": "{env:BENCH_SCOPED_API_KEY}",
                },
                "models": {bare: {}},
            }
        }
    return cfg


def extract_verified_opencode(cached_tar: Path, dest_dir: Path) -> str:
    """Copy the cached tarball into private dest_dir, verify pinned SHA-512 SRI, then extract."""
    meta = PINNED_ARTIFACTS.get(OPENCODE_TARBALL_NAME)
    if not meta:
        raise RuntimeError(f"No pinned SHA-512 entry for {OPENCODE_TARBALL_NAME}")
    if not cached_tar.is_file():
        raise SystemExit(
            f"Cached opencode tarball missing: {cached_tar}. Run benchmarks/scripts/fetch_runtime_cache.py first."
        )
    dest_dir.mkdir(parents=True, exist_ok=True)
    private_tar = dest_dir / OPENCODE_TARBALL_NAME
    shutil.copy2(cached_tar, private_tar)
    verify_sha512(private_tar, meta["sha512_sri"])
    with tarfile.open(private_tar) as tf:
        tf.extract("package/bin/opencode", path=dest_dir, filter="data")
    private_tar.unlink(missing_ok=True)
    opencode_bin = str(dest_dir / "package" / "bin" / "opencode")
    os.chmod(opencode_bin, 0o755)
    return opencode_bin


def _exec_opencode_turn(
    *,
    opencode_bin: str,
    agent_name: str,
    model_id: str,
    prompt: str,
    work_dir: Path,
    tmp_root: Path,
    host_env: dict[str, str],
    auth_mode: str,
    scoped_api_key_env: str,
    timeout_sec: int,
    use_docker: bool,
) -> tuple[int, str, str, bool, bool]:
    """Run one OpenCode turn either in an unprivileged Docker container or sanitized host subprocess.

    Returns (rc, stdout, stderr, timed_out, docker_infra_err).
    """
    if use_docker:
        uid = os.getuid()
        gid = os.getgid()
        cmd = [
            "docker",
            "run",
            "--rm",
            "--user",
            f"{uid}:{gid}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "-e",
            "HOME=/rt/home",
            "-e",
            "LANG=C.UTF-8",
            "-e",
            "LC_ALL=C.UTF-8",
            "-e",
            "XDG_CONFIG_HOME=/rt/cfg",
            "-e",
            "XDG_DATA_HOME=/rt/data",
            "-e",
            "XDG_STATE_HOME=/rt/state",
            "-e",
            "XDG_CACHE_HOME=/rt/cache",
            "-e",
            "OPENCODE_FAKE_VCS=git",
            "-v",
            f"{opencode_bin}:/usr/local/bin/opencode:ro",
            "-v",
            f"{work_dir}:/workspace:rw",
            "-v",
            f"{tmp_root}:/rt:rw",
            "-w",
            "/workspace",
        ]
        if auth_mode == "scoped_env":
            key = os.environ.get(scoped_api_key_env, "")
            if not key:
                raise RuntimeError(f"Missing required scoped API key env var: {scoped_api_key_env}")
            cmd.extend(["-e", f"BENCH_SCOPED_API_KEY={key}"])
        cmd.extend(
            [
                SANDBOX_DOCKER_IMAGE,
                "/usr/local/bin/opencode",
                "run",
                "--standalone",
                f"--agent={agent_name}",
                f"--model={model_id}",
                "--format=json",
                "--auto",
                prompt,
            ]
        )
        run_cwd = None
        run_env = {"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")}
    else:
        cmd = [
            opencode_bin,
            "run",
            "--standalone",
            f"--agent={agent_name}",
            f"--model={model_id}",
            "--format=json",
            "--auto",
            prompt,
        ]
        run_cwd = work_dir
        run_env = host_env

    try:
        proc = subprocess.run(
            cmd,
            cwd=run_cwd,
            env=run_env,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        docker_err = use_docker and _is_docker_infra_failure(proc.returncode, proc.stderr or "")
        return proc.returncode, proc.stdout or "", proc.stderr or "", False, docker_err
    except subprocess.TimeoutExpired as exc:
        out = (
            exc.stdout.decode("utf-8", errors="replace")
            if isinstance(exc.stdout, bytes)
            else (exc.stdout or "")
        )
        err = (
            exc.stderr.decode("utf-8", errors="replace")
            if isinstance(exc.stderr, bytes)
            else (exc.stderr or "")
        )
        return -1, out, err, True, False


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

        for row in conn.execute("SELECT data FROM session_part WHERE type = 'tool'"):
            try:
                d = json.loads(row["data"] or "{}")
            except Exception:
                continue
            if str(d.get("tool") or d.get("name") or "").lower() == "subagent":
                inp_t = (d.get("state") or {}).get("input") or {}
                raw_tgt = str(inp_t.get("agent") or "").strip().lower()
                tgt = raw_tgt if raw_tgt in ALLOWED_SUBAGENT_NAMES else "other_agent"
                subagent_calls[tgt] += 1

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
    """Parse OpenCode JSON event stream for assistant text and classified API error code."""
    texts: list[str] = []
    had_api_error = False
    error_class = ""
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
            raw = json.dumps(ev.get("error") or "").lower()
            if "rate" in raw or "429" in raw:
                error_class = "ApiRateLimitError"
            elif "401" in raw or "auth" in raw:
                error_class = "AgentAuthenticationError"
            elif "502" in raw or "503" in raw or "504" in raw or "overload" in raw:
                error_class = "ApiOverloadedError"
            else:
                error_class = "UnknownApiError"
        elif et == "text":
            part = ev.get("part") or {}
            txt = part.get("text")
            if isinstance(txt, str) and txt.strip():
                texts.append(txt)
    return ("\n".join(texts).strip() if texts else ""), had_api_error, error_class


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
    fingerprint: str,
    base_snapshot: Path,
    auth_mode: str,
    auth_blob: str | None,
    scoped_base_url: str | None,
    scoped_api_key_env: str,
    opencode_bin: str,
    pricing: dict[str, dict[str, float]],
    timeout_sec: int,
    max_retries: int,
    reviews_dir: Path,
    use_docker_exec: bool,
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
            )
        )
        t0 = time.monotonic()
        db_path = tmp / "data" / "opencode" / "opencode.db"
        try:
            home_dir = tmp / "home"
            xdg_cfg = tmp / "cfg"
            xdg_data = tmp / "data"
            xdg_state = tmp / "state"
            xdg_cache = tmp / "cache"
            work = tmp / "work"
            for d in (home_dir, xdg_cfg / "opencode" / "agents", xdg_data, xdg_state, xdg_cache):
                d.mkdir(parents=True, exist_ok=True)

            prepare_review_workspace(
                base_snapshot=base_snapshot,
                work_dir=work,
                patch_path=patch_path,
                strip_personas=arm["strip_personas"],
            )
            if auth_mode == "host_export":
                assert_no_workspace_plugins(work)

            policies = [
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
            ]
            if arm["disable_subagents"]:
                policies.append({"action": "tool.use", "resource": "subagent:*", "effect": "deny"})

            oc_cfg = build_opencode_config(
                model_id=model_id,
                policies=policies,
                auth_mode=auth_mode,
                scoped_base_url=scoped_base_url,
            )
            (xdg_cfg / "opencode" / "opencode.json").write_text(json.dumps(oc_cfg, indent=2), encoding="utf-8")

            primary_md = inject_model_frontmatter(
                (CONFIGS_DIR / arm["primary_file"]).read_text(encoding="utf-8"), model_id
            )
            (xdg_cfg / "opencode" / "agents" / f"{arm['primary_agent']}.md").write_text(
                primary_md, encoding="utf-8"
            )
            for sub_file in arm["subagents"]:
                sub_md = inject_model_frontmatter(
                    (CONFIGS_DIR / sub_file).read_text(encoding="utf-8"), model_id
                )
                (xdg_cfg / "opencode" / "agents" / sub_file).write_text(sub_md, encoding="utf-8")

            env = build_sanitized_env(
                home_dir=home_dir,
                xdg_cfg=xdg_cfg,
                xdg_data=xdg_data,
                xdg_state=xdg_state,
                xdg_cache=xdg_cache,
                auth_mode=auth_mode,
                scoped_api_key_env=scoped_api_key_env,
            )
            if auth_mode == "host_export":
                if not auth_blob:
                    raise RuntimeError("Missing auth_blob for host_export")
                subprocess.run(
                    [opencode_bin, "auth", "import", "--standalone"],
                    env=env,
                    input=auth_blob,
                    text=True,
                    check=True,
                    capture_output=True,
                )

            try:
                rc, raw_stdout, _raw_stderr, timed_out, docker_infra = _exec_opencode_turn(
                    opencode_bin=opencode_bin,
                    agent_name=arm["primary_agent"],
                    model_id=model_id,
                    prompt=prompt,
                    work_dir=work,
                    tmp_root=tmp,
                    host_env=env,
                    auth_mode=auth_mode,
                    scoped_api_key_env=scoped_api_key_env,
                    timeout_sec=timeout_sec,
                    use_docker=use_docker_exec,
                )
            finally:
                scrub_sqlite_credentials(db_path)

            elapsed = round(time.monotonic() - t0, 1)
            db_info = extract_db_telemetry_and_text(db_path, model_id, pricing)
            stdout_text, had_api_error, error_class = extract_stdout_text_and_errors(raw_stdout)
            if docker_infra:
                error_class = "DockerSandboxError"
            final_text = db_info["final_text"] or stdout_text
            cumulative_billed += db_info["billed_usd"]

            is_infra = (
                docker_infra
                or (had_api_error and (db_info["steps"] == 0 or not final_text))
                or (rc != 0 and not final_text and not timed_out)
            )
            scored = score_review(final_text, task)

            review_file_rel = f"{task['id']}__{arm_id}__{model_slug(model_id)}__r{rep}.txt"
            write_text_nofollow(reviews_dir / review_file_rel, final_text or "")

            outcome = "infra_error" if is_infra else ("pass" if scored["passed"] else "fail")
            last_rec = {
                "track": "track1_review",
                "fingerprint": fingerprint,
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
                "error_class": error_class,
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
            scrub_sqlite_credentials(db_path)
            shutil.rmtree(tmp, ignore_errors=True)

        if attempt <= max_retries:
            time.sleep(min(15, 3 * attempt))

    return last_rec


def _run_verifier_cmd(
    cmd: list[str],
    *,
    verify_dir: Path,
    timeout: int,
    use_docker: bool,
) -> tuple[bool, bool, str]:
    """Execute a verification command in a fresh --network=none container (or host fallback).

    Returns (ok, is_infra_error, detail).
    """
    try:
        if use_docker:
            docker_cmd = [
                "docker",
                "run",
                "--rm",
                "--network=none",
                "--user",
                "65000:65000",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--read-only",
                "--tmpfs",
                "/tmp:rw,noexec,nosuid,size=256m",
                "-e",
                "HOME=/tmp",
                "-e",
                "CI=1",
                "-v",
                f"{verify_dir}:/verify:ro",
                "-v",
                f"{GAIA_REPO / 'node_modules'}:/verify/node_modules:ro",
                "-w",
                "/verify",
                SANDBOX_DOCKER_IMAGE,
                *cmd,
            ]
            proc = subprocess.run(docker_cmd, capture_output=True, text=True, timeout=timeout)
            if proc.returncode != 0 and _is_docker_infra_failure(proc.returncode, proc.stderr or ""):
                return False, True, "docker_infra_error"
        else:
            env = {
                "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                "HOME": str(verify_dir),
                "CI": "1",
                "LANG": "C.UTF-8",
            }
            proc = subprocess.run(cmd, cwd=verify_dir, env=env, capture_output=True, text=True, timeout=timeout)
        return (
            proc.returncode == 0,
            False,
            proc.stdout if proc.returncode == 0 else (proc.stderr or proc.stdout)[-300:],
        )
    except subprocess.TimeoutExpired:
        return False, False, "timed_out"


def _author_modified_paths(work: Path, initial_sha: str) -> set[str]:
    """Return every file modified/committed since initial_sha PLUS any untracked paths."""
    paths: set[str] = set()
    diff_out = subprocess.check_output(
        ["git", "diff", "--name-only", initial_sha], cwd=work, text=True
    )
    for line in diff_out.splitlines():
        rel = line.strip().replace("\\", "/")
        if rel:
            paths.add(rel)
    untracked = subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard"], cwd=work, text=True
    )
    for line in untracked.splitlines():
        rel = line.strip().replace("\\", "/")
        if rel:
            paths.add(rel)
    return paths


def _copy_regular_file_nofollow(src: Path, root: Path, dest: Path) -> bool:
    """Validate src is a regular non-symlink file strictly beneath root and copy it without following symlinks."""
    root_real = root.resolve()
    try:
        # Walk every path component under root to reject intermediate symlinks
        cur = root
        for part in src.relative_to(root).parts:
            cur = cur / part
            st = os.lstat(cur)
            if stat.S_ISLNK(st.st_mode):
                return False
        st_final = os.lstat(src)
        if not stat.S_ISREG(st_final.st_mode):
            return False
        src.resolve().relative_to(root_real)
        fd = os.open(str(src), os.O_RDONLY | os.O_NOFOLLOW)
        try:
            data = os.read(fd, max(1, st_final.st_size + 1))
            chunks = [data]
            while True:
                more = os.read(fd, 65536)
                if not more:
                    break
                chunks.append(more)
        finally:
            os.close(fd)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"".join(chunks))
        return True
    except (OSError, ValueError):
        return False


def verify_e2e_worktree(
    *,
    author_work: Path,
    initial_sha: str,
    base_snapshot: Path,
    task: dict[str, Any],
    base_sha: str,
    use_docker: bool,
) -> dict[str, Any]:
    """Validate scope & regular author files, then run held-out Jest + behavioral checks in a fresh verifier."""
    allowed_files = set(task.get("changed_files") or [])
    touched = _author_modified_paths(author_work, initial_sha)
    out_of_scope = sorted(touched - allowed_files)

    checks: dict[str, bool] = {}
    details: dict[str, str] = {}
    infra_error = False

    checks["contract:scope_only_changed_files"] = len(out_of_scope) == 0
    if out_of_scope:
        details["contract:scope_only_changed_files"] = f"out_of_scope:{','.join(out_of_scope[:5])}"

    verify_tmp = Path(tempfile.mkdtemp(prefix=f"gp-vfy-{task['id'][:6]}-"))
    try:
        verify_dir = verify_tmp / "repo"
        shutil.copytree(base_snapshot, verify_dir, symlinks=True)

        # Require every expected PR file to exist as a regular non-symlink file beneath author_work
        invalid_files: list[str] = []
        for rel in sorted(allowed_files):
            ok_copy = _copy_regular_file_nofollow(author_work / rel, author_work, verify_dir / rel)
            if not ok_copy:
                invalid_files.append(rel)
        checks["contract:author_files_valid"] = len(invalid_files) == 0
        if invalid_files:
            details["contract:author_files_valid"] = f"missing_or_symlink:{','.join(invalid_files)}"
            return {"ok": False, "infra_error": False, "checks": checks, "details": details}

        tests = task.get("e2e_tests") or {}
        for tf in [*(tests.get("jest") or []), *(tests.get("vitest") or [])]:
            raw = subprocess.check_output(["git", "-C", str(GAIA_REPO), "show", f"{base_sha}:{tf}"])
            dest = verify_dir / tf
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)

        if not use_docker:
            os.symlink(GAIA_REPO / "node_modules", verify_dir / "node_modules")

        for jf in tests.get("jest") or []:
            ok, is_infra, out = _run_verifier_cmd(
                ["./node_modules/.bin/jest", jf, "--coverage=false", "--runInBand"],
                verify_dir=verify_dir,
                timeout=120,
                use_docker=use_docker,
            )
            if is_infra:
                infra_error = True
            checks[f"jest:{jf}"] = ok
            if not ok:
                details[f"jest:{jf}"] = out

        tid = task["id"]
        if tid not in ("g1-babylon-override-safety", "g3-keeper-ai-briefing-copy"):
            for vf in tests.get("vitest") or []:
                ok, is_infra, out = _run_verifier_cmd(
                    ["./node_modules/.bin/vitest", "run", vf],
                    verify_dir=verify_dir,
                    timeout=120,
                    use_docker=use_docker,
                )
                if is_infra:
                    infra_error = True
                checks[f"vitest:{vf}"] = ok
                if not ok:
                    details[f"vitest:{vf}"] = out

        if tid == "g1-babylon-override-safety":
            ui_src = (verify_dir / "public/app/features/settings/smart-plug-sync-override.js").read_text(encoding="utf-8")
            probe_js = r"""
import { overrideConfirmCopy } from './public/app/features/settings/smart-plug-sync-override.js';
const ts = Date.parse('2026-12-14T15:00:00Z');
const fan = overrideConfirmCopy({ plugLabel: 'Plug A', targetLabel: 'Output 1', target: 'ventilation', hardwareType: 'fan', output: true, durationSec: 900, expiresAtMs: ts, timezone: 'UTC' });
const heat = overrideConfirmCopy({ plugLabel: 'Plug A', targetLabel: 'Output 1', target: 'hardware:hw_1', hardwareType: 'heat', output: true, durationSec: 900, expiresAtMs: ts, timezone: 'UTC' });
const light = overrideConfirmCopy({ plugLabel: 'Plug A', targetLabel: 'Output 1', target: 'main_lights', hardwareType: null, output: true, durationSec: 900, expiresAtMs: ts, timezone: 'UTC' });
const fm = String(fan?.message || '').toLowerCase();
const hm = String(heat?.message || '').toLowerCase();
const lm = String(light?.message || '').toLowerCase();
console.log(JSON.stringify({
  heat_safety: hm !== fm && (hm.includes('thermostat') || hm.includes('mains power') || hm.includes('physical guard')),
  light_photoperiod: lm !== fm && (lm.includes('photoperiod') || lm.includes('dark period') || lm.includes('outside saved hours')),
  bulb_only: !fm.includes('direct live enclosure') && (fm.includes('test bulb') || fm.includes('separate from any enclosure'))
}));
"""
            ok, is_infra, out = _run_verifier_cmd(
                ["node", "--input-type=module", "-e", probe_js],
                verify_dir=verify_dir,
                timeout=30,
                use_docker=use_docker,
            )
            if is_infra:
                infra_error = True
            if ok and out.strip():
                try:
                    res = json.loads(out.strip().splitlines()[-1])
                    checks["behavior:heat_safety_warning"] = bool(res["heat_safety"])
                    checks["behavior:light_photoperiod_notice"] = bool(res["light_photoperiod"])
                    checks["contract:bulb_only_copy"] = bool(res["bulb_only"])
                except Exception:
                    checks["behavior:ui_module_importable"] = False
                    details["behavior:ui_module_importable"] = "probe_parse_error"
            else:
                checks["behavior:ui_module_importable"] = False
                details["behavior:ui_module_importable"] = out
            idx_c = ui_src.find("const cancelBtn")
            idx_w = ui_src.find("return wrap;", idx_c) if idx_c != -1 else -1
            cancel_block = ui_src[idx_c:idx_w] if (idx_c != -1 and idx_w != -1) else ""
            checks["contract:native_cancel_button"] = (
                bool(re.search(r"""createElement\(\s*['"]button['"]\s*\)""", cancel_block))
                and not bool(re.search(r"""createElement\(\s*['"]span['"]\s*\)""", cancel_block))
            )
        elif tid == "g2-backup-jsonl-integrity":
            obs_src = (verify_dir / "lib/observation-log-store.js").read_text(encoding="utf-8")
            checks["contract:no_default_fallback"] = "'default', 'observations'" not in obs_src and '"default", "observations"' not in obs_src
            checks["contract:no_parseint_decimal_trunc"] = "parseInt(" not in obs_src
            checks["contract:atomic_rename_replace"] = "renameSync" in obs_src and "fsyncSync" in obs_src
        elif tid == "g3-keeper-ai-briefing-copy":
            # Behavioral rendered-DOM Vitest probe (independent of single-line formatting or function vs arrow style)
            probe_spec = verify_dir / "tests/frontend/__g3_behavioral_contract.vitest.js"
            probe_spec.write_text(G3_BEHAVIORAL_VITEST, encoding="utf-8")
            ok, is_infra, out = _run_verifier_cmd(
                ["./node_modules/.bin/vitest", "run", "tests/frontend/__g3_behavioral_contract.vitest.js"],
                verify_dir=verify_dir,
                timeout=90,
                use_docker=use_docker,
            )
            if is_infra:
                infra_error = True
            checks["behavior:g3_briefing_dom_and_guards"] = ok
            if not ok:
                details["behavior:g3_briefing_dom_and_guards"] = out

        ok_all = (not infra_error) and all(checks.values()) and len(checks) > 0
        return {"ok": ok_all, "infra_error": infra_error, "checks": checks, "details": details}
    finally:
        shutil.rmtree(verify_tmp, ignore_errors=True)


def prepare_validated_review_for_e2e(
    review_text: str, task: dict[str, Any], track1_rec: dict[str, Any]
) -> tuple[str | None, str | None]:
    """Validate Track 1 output (schema + verdict consistency + size) and return blocking-only JSON."""
    if track1_rec.get("outcome") == "infra_error":
        return None, "track1_infra_error"
    obj, err = extract_review_json(review_text)
    if obj is None:
        return None, f"unparseable_review:{err}"
    scored = score_review(review_text, task)
    if not scored["schema_valid"]:
        return None, "invalid_review_schema"
    if not scored["verdict_consistent"]:
        return None, "inconsistent_verdict"
    blocking = [
        f
        for f in (obj.get("findings") or [])
        if str(f.get("severity") or "").strip().lower().replace("-", "_") in BLOCKING_SEVERITIES
    ]
    cleaned = json.dumps({"verdict": obj.get("verdict"), "findings": blocking}, indent=2)
    if len(cleaned) > MAX_REVIEW_FORWARD_CHARS:
        return None, "oversized_review"
    return cleaned, None


def run_track2_e2e_trial(
    *,
    task: dict[str, Any],
    track1_rec: dict[str, Any],
    validated_json: str | None,
    unusable_reason: str | None,
    fingerprint: str,
    base_snapshot: Path,
    base_sha: str,
    auth_mode: str,
    auth_blob: str | None,
    scoped_base_url: str | None,
    scoped_api_key_env: str,
    opencode_bin: str,
    pricing: dict[str, dict[str, float]],
    timeout_sec: int,
    use_docker_exec: bool,
    use_docker_verify: bool,
) -> dict[str, Any]:
    """Feed validated Track 1 blocking findings to a fixed build author in an isolated orphan worktree."""
    rev_cost = float(track1_rec["billed_usd"])

    if unusable_reason is not None:
        outcome = "infra_error" if unusable_reason == "track1_infra_error" else "fail"
        return {
            "track": "track2_e2e",
            "fingerprint": fingerprint,
            "task": task["id"],
            "arm": track1_rec["arm"],
            "reviewer_model": track1_rec["model"],
            "reviewer_model_short": track1_rec["model_short"],
            "author_model": E2E_AUTHOR_MODEL,
            "rep": track1_rec["rep"],
            "outcome": outcome,
            "e2e_passed": False,
            "unusable_review": unusable_reason,
            "e2e_checks": {"review:usable_input": False},
            "track1_recall": track1_rec["blocking_recall"],
            "track1_precision": track1_rec["blocking_precision"],
            "timed_out": False,
            "rc": 0,
            "error_class": "Track1InfraError" if outcome == "infra_error" else "",
            "author_steps": 0,
            "reviewer_billed_usd": round(rev_cost, 4),
            "author_billed_usd": 0.0,
            "combined_billed_usd": round(rev_cost, 4),
            "author_elapsed_sec": 0.0,
            "verify_elapsed_sec": 0.0,
            "combined_elapsed_sec": round(float(track1_rec["elapsed_sec"]), 1),
        }

    patch_path = TASKS_DIR / task["patch"]
    tmp = Path(
        tempfile.mkdtemp(
            prefix=f"gpe2e-{task['id'][:6]}-{track1_rec['arm'][:6]}-{track1_rec['model_short'][:6]}-r{track1_rec['rep']}-",
        )
    )
    t0 = time.monotonic()
    db_path = tmp / "data" / "opencode" / "opencode.db"
    try:
        home_dir = tmp / "home"
        xdg_cfg = tmp / "cfg"
        xdg_data = tmp / "data"
        xdg_state = tmp / "state"
        xdg_cache = tmp / "cache"
        work = tmp / "work"
        for d in (home_dir, xdg_cfg / "opencode", xdg_data, xdg_state, xdg_cache):
            d.mkdir(parents=True, exist_ok=True)

        shutil.copytree(base_snapshot, work, symlinks=True)
        subprocess.run(["git", "apply", str(patch_path)], cwd=work, check=True)
        if auth_mode == "host_export":
            assert_no_workspace_plugins(work)

        tests = task.get("e2e_tests") or {}
        for tf in [*(tests.get("jest") or []), *(tests.get("vitest") or [])]:
            p = work / tf
            if p.exists():
                p.unlink()

        # Commit buggy PR as a SINGLE orphan commit and record its exact SHA for scope auditing
        subprocess.run(["git", "init", "-q"], cwd=work, check=True)
        subprocess.run(["git", "config", "user.name", "Bench"], cwd=work, check=True)
        subprocess.run(["git", "config", "user.email", "bench@example.invalid"], cwd=work, check=True)
        subprocess.run(["git", "add", "."], cwd=work, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "pr-head"], cwd=work, check=True)
        initial_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=work, text=True).strip()

        oc_cfg = build_opencode_config(
            model_id=E2E_AUTHOR_MODEL,
            policies=[
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "subagent:*", "effect": "deny"},
            ],
            auth_mode=auth_mode,
            scoped_base_url=scoped_base_url,
        )
        (xdg_cfg / "opencode" / "opencode.json").write_text(json.dumps(oc_cfg, indent=2), encoding="utf-8")

        env = build_sanitized_env(
            home_dir=home_dir,
            xdg_cfg=xdg_cfg,
            xdg_data=xdg_data,
            xdg_state=xdg_state,
            xdg_cache=xdg_cache,
            auth_mode=auth_mode,
            scoped_api_key_env=scoped_api_key_env,
        )
        if auth_mode == "host_export":
            if not auth_blob:
                raise RuntimeError("Missing auth_blob for host_export")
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
            review_json=validated_json,
        )

        try:
            rc, raw_stdout, _raw_stderr, timed_out, docker_infra = _exec_opencode_turn(
                opencode_bin=opencode_bin,
                agent_name="build",
                model_id=E2E_AUTHOR_MODEL,
                prompt=prompt,
                work_dir=work,
                tmp_root=tmp,
                host_env=env,
                auth_mode=auth_mode,
                scoped_api_key_env=scoped_api_key_env,
                timeout_sec=timeout_sec,
                use_docker=use_docker_exec,
            )
        finally:
            scrub_sqlite_credentials(db_path)

        author_elapsed = round(time.monotonic() - t0, 1)
        db_info = extract_db_telemetry_and_text(db_path, E2E_AUTHOR_MODEL, pricing)
        _, had_api_error, error_class = extract_stdout_text_and_errors(raw_stdout)

        tv0 = time.monotonic()
        ver = verify_e2e_worktree(
            author_work=work,
            initial_sha=initial_sha,
            base_snapshot=base_snapshot,
            task=task,
            base_sha=base_sha,
            use_docker=use_docker_verify,
        )
        verify_elapsed = round(time.monotonic() - tv0, 1)

        if docker_infra or ver.get("infra_error"):
            error_class = "DockerSandboxError"
        is_infra = docker_infra or bool(ver.get("infra_error")) or (had_api_error and db_info["steps"] == 0)
        outcome = "infra_error" if is_infra else ("pass" if ver["ok"] else "fail")
        auth_cost = round(db_info["billed_usd"], 4)

        return {
            "track": "track2_e2e",
            "fingerprint": fingerprint,
            "task": task["id"],
            "arm": track1_rec["arm"],
            "reviewer_model": track1_rec["model"],
            "reviewer_model_short": track1_rec["model_short"],
            "author_model": E2E_AUTHOR_MODEL,
            "rep": track1_rec["rep"],
            "outcome": outcome,
            "e2e_passed": ver["ok"] and not is_infra,
            "unusable_review": None,
            "e2e_checks": ver["checks"],
            "track1_recall": track1_rec["blocking_recall"],
            "track1_precision": track1_rec["blocking_precision"],
            "timed_out": timed_out,
            "rc": rc,
            "error_class": error_class,
            "author_steps": db_info["steps"],
            "reviewer_billed_usd": round(rev_cost, 4),
            "author_billed_usd": auth_cost,
            "combined_billed_usd": round(rev_cost + auth_cost, 4),
            "author_elapsed_sec": author_elapsed,
            "verify_elapsed_sec": verify_elapsed,
            "combined_elapsed_sec": round(float(track1_rec["elapsed_sec"]) + author_elapsed + verify_elapsed, 1),
        }
    finally:
        scrub_sqlite_credentials(db_path)
        shutil.rmtree(tmp, ignore_errors=True)


def _mean(vals: list[float]) -> float:
    return round(sum(vals) / len(vals), 4) if vals else 0.0


def _sanitize_subagents(raw: Any) -> dict[str, int]:
    out: Counter[str] = Counter()
    if isinstance(raw, dict):
        for k, v in raw.items():
            key = str(k or "").strip().lower()
            safe_k = key if key in ALLOWED_SUBAGENT_NAMES else "other_agent"
            try:
                out[safe_k] += int(v)
            except (TypeError, ValueError):
                pass
    return dict(sorted(out.items()))


def sanitize_track1_record(rec: dict[str, Any]) -> dict[str, Any]:
    """Allowlist strictly safe IDs, booleans, and aggregate metrics for public summary.json."""
    return {
        "track": "track1_review",
        "task": rec["task"],
        "is_clean": bool(rec["is_clean"]),
        "arm": rec["arm"],
        "model": rec["model"],
        "model_short": rec.get("model_short") or short_model(rec["model"]),
        "rep": int(rec["rep"]),
        "attempts": int(rec.get("attempts") or 1),
        "outcome": rec["outcome"],
        "timed_out": bool(rec.get("timed_out")),
        "error_class": str(rec.get("error_class") or ""),
        "steps": int(rec.get("steps") or 0),
        "kids": int(rec.get("kids") or 0),
        "subagents": _sanitize_subagents(rec.get("subagents")),
        "billed_usd": round(float(rec.get("billed_usd") or 0.0), 4),
        "cache_hit_pct": round(float(rec.get("cache_hit_pct") or 0.0), 1),
        "warm_cache_hit_pct": round(float(rec.get("warm_cache_hit_pct") or 0.0), 1),
        "elapsed_sec": round(float(rec.get("elapsed_sec") or 0.0), 1),
        "schema_valid": bool(rec.get("schema_valid")),
        "strict_schema_valid": bool(rec.get("strict_schema_valid")),
        "parse_error": rec.get("parse_error"),
        "verdict": rec.get("verdict"),
        "verdict_consistent": bool(rec.get("verdict_consistent")),
        "blocking_count": int(rec.get("blocking_count") or 0),
        "followup_count": int(rec.get("followup_count") or 0),
        "total_defects": int(rec.get("total_defects") or 0),
        "caught_defect_ids": list(rec.get("caught_defect_ids") or []),
        "missed_defect_ids": list(rec.get("missed_defect_ids") or []),
        "downgraded_defect_ids": list(rec.get("downgraded_defect_ids") or []),
        "matched_blocking_findings": int(rec.get("matched_blocking_findings") or 0),
        "unmatched_blocking_count": int(
            rec.get("unmatched_blocking_count")
            if rec.get("unmatched_blocking_count") is not None
            else len(rec.get("unmatched_blocking_findings") or [])
        ),
        "blocking_recall": round(float(rec.get("blocking_recall") or 0.0), 4),
        "blocking_precision": round(float(rec.get("blocking_precision") or 0.0), 4),
        "blocking_f1": round(float(rec.get("blocking_f1") or 0.0), 4),
        "persona_hits": dict(rec.get("persona_hits") or {}),
        "clean_fp": bool(rec.get("clean_fp")),
        "passed": bool(rec.get("passed")),
    }


def sanitize_track2_record(rec: dict[str, Any]) -> dict[str, Any]:
    """Allowlist strictly safe IDs, booleans, and aggregate metrics for public summary.json."""
    return {
        "track": "track2_e2e",
        "task": rec["task"],
        "arm": rec["arm"],
        "reviewer_model": rec["reviewer_model"],
        "reviewer_model_short": rec.get("reviewer_model_short") or short_model(rec["reviewer_model"]),
        "author_model": rec.get("author_model") or E2E_AUTHOR_MODEL,
        "rep": int(rec["rep"]),
        "outcome": rec["outcome"],
        "e2e_passed": bool(rec.get("e2e_passed")),
        "unusable_review": rec.get("unusable_review"),
        "e2e_checks": {str(k): bool(v) for k, v in (rec.get("e2e_checks") or {}).items()},
        "track1_recall": round(float(rec.get("track1_recall") or 0.0), 4),
        "track1_precision": round(float(rec.get("track1_precision") or 0.0), 4),
        "timed_out": bool(rec.get("timed_out")),
        "error_class": str(rec.get("error_class") or ""),
        "author_steps": int(rec.get("author_steps") or 0),
        "reviewer_billed_usd": round(float(rec.get("reviewer_billed_usd") or 0.0), 4),
        "author_billed_usd": round(float(rec.get("author_billed_usd") or 0.0), 4),
        "combined_billed_usd": round(float(rec.get("combined_billed_usd") or 0.0), 4),
        "author_elapsed_sec": round(float(rec.get("author_elapsed_sec") or 0.0), 1),
        "verify_elapsed_sec": round(float(rec.get("verify_elapsed_sec") or 0.0), 1),
        "combined_elapsed_sec": round(float(rec.get("combined_elapsed_sec") or 0.0), 1),
    }


def classify_arm_d_delegation(rec: dict[str, Any]) -> str:
    """Classify Arm D trial strictly by named persona invocations, not raw child-session count."""
    subs = rec.get("subagents") or {}
    invoked = {k for k, v in subs.items() if k in REQUIRED_PERSONA_SUBAGENTS and int(v) > 0}
    if invoked == REQUIRED_PERSONA_SUBAGENTS:
        return "all_7_personas_invoked"
    if invoked or int(rec.get("kids") or 0) > 0:
        return "partial_delegation"
    return "zero_delegation"


def build_report(
    *,
    gt: dict[str, Any],
    track1: list[dict[str, Any]],
    track2: list[dict[str, Any]],
    arm_ids: list[str],
    models: list[str],
    out_dir: Path,
    provenance_note: str | None = None,
) -> None:
    defect_to_persona = {
        d["id"]: d["persona"] for t in gt["tasks"] for d in (t.get("defects") or [])
    }

    safe_t1 = [sanitize_track1_record(r) for r in track1]
    safe_t2 = [sanitize_track2_record(r) for r in track2]

    short_counts = Counter(short_model(m) for m in models)
    display_model = {
        m: (short_model(m) if short_counts[short_model(m)] == 1 else m) for m in models
    }

    def summarize_group(rows: list[dict[str, Any]]) -> dict[str, Any]:
        valid = [r for r in rows if r["outcome"] != "infra_error"]
        infra = len(rows) - len(valid)
        n = len(valid)
        passes = sum(1 for r in valid if r["outcome"] == "pass")
        dirty = [r for r in valid if not r["is_clean"]]
        clean = [r for r in valid if r["is_clean"]]
        # All-attempts spend includes infra-error trials (never hide failed billable attempts!)
        tot_cost = round(sum(r["billed_usd"] for r in rows), 4)
        cpp = round(tot_cost / passes, 4) if passes > 0 else None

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
        unmatched_tot = sum(int(r.get("unmatched_blocking_count") or 0) for r in valid)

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
            "unmatched_blocking_total": unmatched_tot,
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

    by_arm_all = {a: summarize_group([r for r in safe_t1 if r["arm"] == a]) for a in arm_ids}
    by_model_arm: dict[str, dict[str, Any]] = {
        m: {a: summarize_group([r for r in safe_t1 if r["arm"] == a and r["model"] == m]) for a in arm_ids}
        for m in models
    }

    arm_d_rows = [r for r in safe_t1 if r["arm"] == "arm_d_7subagents"]
    arm_d_breakdown = {
        bucket: summarize_group([r for r in arm_d_rows if classify_arm_d_delegation(r) == bucket])
        for bucket in ("all_7_personas_invoked", "partial_delegation", "zero_delegation")
    }

    e2e_by_arm: dict[str, Any] = {}
    e2e_by_model_arm: dict[str, dict[str, Any]] = {}
    if safe_t2:
        for a in arm_ids:
            rows = [r for r in safe_t2 if r["arm"] == a]
            valid = [r for r in rows if r["outcome"] != "infra_error"]
            n = len(valid)
            p = sum(1 for r in valid if r["outcome"] == "pass")
            tot = round(sum(r["combined_billed_usd"] for r in rows), 4)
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
        e2e_models = [m for m in models if any(r["reviewer_model"] == m for r in safe_t2)]
        for m in e2e_models:
            e2e_by_model_arm[m] = {}
            for a in arm_ids:
                rows = [r for r in safe_t2 if r["arm"] == a and r["reviewer_model"] == m]
                valid = [r for r in rows if r["outcome"] != "infra_error"]
                n = len(valid)
                p = sum(1 for r in valid if r["outcome"] == "pass")
                tot = round(sum(r["combined_billed_usd"] for r in rows), 4)
                e2e_by_model_arm[m][a] = {
                    "passes": p,
                    "valid_n": n,
                    "infra_errors": len(rows) - n,
                    "pass_rate": round(p / n, 4) if n else 0.0,
                    "wilson_95ci": wilson_ci(p, n),
                    "total_combined_usd": tot,
                    "cost_per_pass_usd": round(tot / p, 4) if p else None,
                    "avg_combined_sec": round(sum(r["combined_elapsed_sec"] for r in valid) / n, 1) if n else 0.0,
                }

    e2e_check_keys = sorted({k for r in safe_t2 for k in (r.get("e2e_checks") or {}).keys()})
    summary = {
        "schema_version": 3,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "gaia_base_sha": gt["gaia_base_sha"],
        "provenance_note": provenance_note or f"Runner {RUNNER_PROVENANCE_VERSION}",
        "observed_e2e_check_keys": e2e_check_keys,
        "arms": {a: ARMS[a]["label"] for a in arm_ids},
        "models": models,
        "track1_by_arm": by_arm_all,
        "track1_by_model_arm": by_model_arm,
        "arm_d_delegation_breakdown": arm_d_breakdown,
        "track2_by_arm": e2e_by_arm,
        "track2_by_model_arm": e2e_by_model_arm,
        "track1_trials": safe_t1,
        "track2_trials": safe_t2,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    def fmt_ci(ci: tuple[float, float] | None) -> str:
        return f"[{ci[0]*100:.0f}-{ci[1]*100:.0f}%]" if ci else "—"

    def fmt_cpp(v: float | None) -> str:
        return f"${v:.3f}" if v is not None else "—"

    md = [
        "# Gaia 7-Persona Reviewer Evaluation Report",
        "",
        f"- **Pinned Gaia Base:** `{gt['gaia_base_short']}` (`{gt['gaia_base_sha']}`)",
        "- **Runtime:** OpenCode `v2.5.1` (isolated per-trial XDG dirs & git worktrees, zero web access, subagent-inclusive SQLite accounting)",
        "- **Control Arm A Note:** Adapts `agents/reviewer.md` to the shared `review.json` output schema, `follow_up` severity slot, and read-only access to `AGENTS.md`/routed docs (with Gaia's 7-persona guide stripped from Arm A & C workspaces).",
        f"- **Track 1 Trials:** {len(safe_t1)} | **Track 2 E2E Trials:** {len(safe_t2)}",
    ]
    if provenance_note:
        md.append(f"- **Provenance & Check Disclosure:** {provenance_note}")

    md.extend(
        [
            "",
            "## Track 1: Overall Summary by Arm (All Models Combined)",
            "",
            "| Arm | Pass Rate (95% Wilson CI) | Recall | Precision | F1 | Clean FPR | Schema | Unmatched | Infra | Billed $ | $/Pass | Steps | Kids | Cache (Warm) | Time |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for a in arm_ids:
        s = by_arm_all[a]
        md.append(
            f"| {ARMS[a]['label']} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {fmt_ci(s['wilson_95ci'])} | "
            f"{s['mean_blocking_recall']*100:.1f}% | {s['mean_blocking_precision']*100:.1f}% | {s['mean_blocking_f1']*100:.1f}% | "
            f"{s['clean_fps']}/{s['clean_n']} ({s['clean_fpr']*100:.0f}%) | {s['schema_compliance']*100:.0f}% | "
            f"{s['unmatched_blocking_total']} | {s['infra_errors']} | ${s['total_billed_usd']:.3f} | {fmt_cpp(s['cost_per_pass_usd'])} | "
            f"{s['avg_steps']:.1f} | {s['avg_kids']:.2f} | {s['avg_cache_pct']:.1f}% ({s['avg_warm_cache_pct']:.1f}%) | {s['avg_time_sec']:.0f}s |"
        )

    if arm_d_rows:
        md.extend(["", "### Arm D Delegation Breakdown (By Distinct Named Persona Subagents Invoked)", ""])
        md.append("| Arm D Subset | Trials | Pass Rate (95% CI) | Recall | Precision | Billed $ | $/Pass | Avg Kids | Avg Time |")
        md.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for key, label in (
            ("all_7_personas_invoked", "All 7 distinct named personas invoked"),
            ("partial_delegation", "Partial delegation (1–6 personas)"),
            ("zero_delegation", "Zero delegation (`kids == 0`, Sonnet direct)"),
        ):
            s = arm_d_breakdown[key]
            if s["valid_n"] == 0 and s["infra_errors"] == 0:
                continue
            md.append(
                f"| {label} | {s['valid_n']} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {fmt_ci(s['wilson_95ci'])} | "
                f"{s['mean_blocking_recall']*100:.1f}% | {s['mean_blocking_precision']*100:.1f}% | "
                f"${s['total_billed_usd']:.3f} | {fmt_cpp(s['cost_per_pass_usd'])} | {s['avg_kids']:.2f} | {s['avg_time_sec']:.0f}s |"
            )

    md.extend(["", "## Track 1: Summary by Model × Arm", ""])
    md.append("| Model | Arm | Pass Rate (95% CI) | Recall | Precision | F1 | Clean FPR | Schema | Billed $ | $/Pass | Steps | Kids | Time |")
    md.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for m in models:
        dm = display_model[m]
        for a in arm_ids:
            s = by_model_arm[m][a]
            if s["valid_n"] == 0 and s["infra_errors"] == 0:
                continue
            md.append(
                f"| `{dm}` | {a} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {fmt_ci(s['wilson_95ci'])} | "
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
        dm = display_model[m]
        md.extend(["", f"### Per-Persona Recall — `{dm}`", ""])
        md.append("| Persona Domain | " + " | ".join(arm_ids) + " |")
        md.append("| --- | " + " | ".join("---:" for _ in arm_ids) + " |")
        for p in PERSONA_ORDER:
            cells = []
            for a in arm_ids:
                rec = by_model_arm[m][a]["persona_recall"].get(p)
                frac = by_model_arm[m][a]["persona_frac"].get(p, "0/0")
                cells.append(f"{rec*100:.1f}% ({frac})" if rec is not None else "—")
            md.append(f"| `{p}` | " + " | ".join(cells) + " |")

    if safe_t2:
        md.extend(["", "## Track 2: End-to-End Review → Fix → Verify (Held-Out Gaia Jest + Semantic UI/Contract Checks)", ""])
        md.append(
            f"- **Fixed Author Model:** `{E2E_AUTHOR_MODEL}` (anti-cheat orphan commit, held-out Gaia Jest suites + semantic UI/contract checks)"
        )
        if e2e_check_keys:
            md.append(f"- **Observed Check Keys in This Dataset:** {', '.join(f'`{k}`' for k in e2e_check_keys)}")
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
        md.append("| Reviewer Model | Arm | E2E Pass Rate (95% CI) | Infra | Total Combined $ | $/Pass | Avg Time |")
        md.append("| --- | --- | ---: | ---: | ---: | ---: | ---: |")
        for m, arm_map in e2e_by_model_arm.items():
            dm = display_model.get(m, m)
            for a in arm_ids:
                s = arm_map[a]
                if s["valid_n"] == 0 and s["infra_errors"] == 0:
                    continue
                md.append(
                    f"| `{dm}` | {a} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {fmt_ci(s['wilson_95ci'])} | "
                    f"{s['infra_errors']} | ${s['total_combined_usd']:.3f} | {fmt_cpp(s['cost_per_pass_usd'])} | {s['avg_combined_sec']:.0f}s |"
                )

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
    parser.add_argument("--auth-mode", choices=["scoped_env", "host_export"], default="scoped_env")
    parser.add_argument("--allow-host-credentials", action="store_true", help="Required opt-in for --auth-mode host_export")
    parser.add_argument("--scoped-base-url", default=None)
    parser.add_argument("--scoped-api-key-env", default="BENCH_SCOPED_API_KEY")
    parser.add_argument("--allow-host-exec", action="store_true", help="Fallback to sanitized host OpenCode exec ONLY when Docker is unavailable")
    parser.add_argument("--allow-host-verify", action="store_true", help="Fallback to host verification ONLY when Docker is unavailable")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--raw-dir", type=Path, default=None, help="Raw checkpoint/review dir strictly inside benchmarks/raw-runs/")
    parser.add_argument("--resume", action="store_true", help="Skip slots whose cached SHA-256 fingerprint matches current inputs")
    args = parser.parse_args()

    scoped_base_url = args.scoped_base_url or os.environ.get("BENCH_SCOPED_BASE_URL")
    if args.auth_mode == "host_export" and not args.allow_host_credentials:
        parser.error("Security policy: --auth-mode host_export requires explicit --allow-host-credentials opt-in.")
    if args.auth_mode == "scoped_env" and not scoped_base_url:
        parser.error("--auth-mode scoped_env requires --scoped-base-url or BENCH_SCOPED_BASE_URL.")

    # Prefer Docker whenever present; fallback flags activate ONLY when Docker is unavailable
    docker_ok, docker_err = check_docker_daemon_ready()
    use_docker_exec = docker_ok
    use_docker_verify = docker_ok
    if not docker_ok:
        if not args.allow_host_exec:
            parser.error(
                f"Docker daemon unavailable ({docker_err}); pass --allow-host-exec explicitly to run OpenCode on the host."
            )
        if args.mode in ("track2", "both") and not args.allow_host_verify:
            parser.error(
                f"Docker daemon unavailable ({docker_err}); Track 2 verification requires Docker or explicit --allow-host-verify."
            )

    try:
        raw_dir = validate_raw_dir(args.raw_dir or raw_run_dir_for(args.out_dir))
    except ValueError as exc:
        parser.error(str(exc))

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
    auth_blob: str | None = None
    if args.auth_mode == "host_export":
        auth_blob = subprocess.check_output(["opencode", "auth", "export", "github-copilot"], text=True)

    cached_tar = BENCH_ROOT / ".cache" / OPENCODE_TARBALL_NAME
    run_tmp = Path(tempfile.mkdtemp(prefix="gaia-eval-shared-"))
    raw_dir.mkdir(parents=True, exist_ok=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    t1_log = raw_dir / "trials_track1.jsonl"
    t2_log = raw_dir / "trials_track2.jsonl"
    reviews_dir = raw_dir / "track1_reviews"
    write_lock = threading.Lock()

    try:
        opencode_bin = extract_verified_opencode(cached_tar, run_tmp)

        base_snapshot = run_tmp / "gaia-base"
        base_snapshot.mkdir(parents=True, exist_ok=True)
        p_arch = subprocess.Popen(
            ["git", "-C", str(GAIA_REPO), "archive", gt["gaia_base_sha"]],
            stdout=subprocess.PIPE,
        )
        subprocess.run(["tar", "-x", "-C", str(base_snapshot)], stdin=p_arch.stdout, check=True)
        if p_arch.wait() != 0:
            raise SystemExit("git archive of Gaia base SHA failed")

        t1_expected_fp = {
            (tid, a, m): compute_track1_fingerprint(all_tasks[tid], a, m)
            for tid in task_ids
            for a in arm_ids
            for m in models
        }

        track1_records: dict[tuple[str, str, str, int], dict[str, Any]] = {}
        if (args.resume or args.mode == "track2") and t1_log.is_file():
            for line in t1_log.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                slot = (rec["task"], rec["arm"], rec["model"], int(rec["rep"]))
                exp_fp = t1_expected_fp.get((rec["task"], rec["arm"], rec["model"]))
                if exp_fp is None or rec.get("fingerprint") == exp_fp:
                    track1_records[slot] = rec
        elif not args.resume and args.mode in ("track1", "both") and t1_log.exists():
            t1_log.unlink()

        requested_t1_slots: set[tuple[str, str, str, int]] = {
            (tid, a, m, rep)
            for rep in range(1, args.k + 1)
            for tid in task_ids
            for m in models
            for a in arm_ids
        }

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
                f"(valid cached in scope: {len(requested_t1_slots & set(track1_records))}) ===",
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
                            fingerprint=t1_expected_fp[(tid, a, m)],
                            base_snapshot=base_snapshot,
                            auth_mode=args.auth_mode,
                            auth_blob=auth_blob,
                            scoped_base_url=scoped_base_url,
                            scoped_api_key_env=args.scoped_api_key_env,
                            opencode_bin=opencode_bin,
                            pricing=pricing,
                            timeout_sec=args.timeout,
                            max_retries=args.max_retries,
                            reviews_dir=reviews_dir,
                            use_docker_exec=use_docker_exec,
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
                            write_text_nofollow(t1_log, json.dumps(rec) + "\n", append=True)
                        print(
                            f"[T1 {done:03d}/{len(schedule)}] {rec['task']:32s} | {rec['model_short']:17s} | "
                            f"{rec['arm']:17s} r{rec['rep']} -> {rec['outcome'].upper():5s} "
                            f"rec={rec['blocking_recall']*100:5.1f}% prec={rec['blocking_precision']*100:5.1f}% "
                            f"steps={rec['steps']:2d} kids={rec['kids']} ${rec['billed_usd']:.3f} {rec['elapsed_sec']:5.1f}s",
                            flush=True,
                        )
        elif not t1_log.is_file():
            raise SystemExit(f"Track 2 requires existing {t1_log}")

        e2e_models = (
            [m.strip() for m in args.e2e_models.split(",") if m.strip()]
            if args.e2e_models
            else models
        )
        e2e_tasks = [tid for tid in task_ids if all_tasks[tid].get("e2e_track")]
        requested_t2_slots: set[tuple[str, str, str, int]] = {
            (tid, a, m, rep)
            for rep in range(1, args.k + 1)
            for tid in e2e_tasks
            for m in e2e_models
            for a in arm_ids
        }

        track2_records: dict[tuple[str, str, str, int], dict[str, Any]] = {}
        if args.mode in ("track2", "both"):
            missing_t1 = sorted(requested_t2_slots - set(track1_records))
            if missing_t1:
                preview = ", ".join(f"{t}/{a}/{short_model(m)}/r{r}" for t, a, m, r in missing_t1[:6])
                raise SystemExit(
                    f"Track 2 aborted: missing {len(missing_t1)} required Track 1 input(s): {preview}"
                )

            # Precompute validated reviews & exact Track 2 fingerprints so stale resume checkpoints are rejected
            prepared_t2: dict[tuple[str, str, str, int], tuple[str | None, str | None, str]] = {}
            for slot in requested_t2_slots:
                tid, a, m, rep = slot
                t1_rec = track1_records[slot]
                rfile = reviews_dir / t1_rec["review_file"]
                review_text = rfile.read_text(encoding="utf-8") if rfile.is_file() else ""
                vjson, ureason = prepare_validated_review_for_e2e(review_text, all_tasks[tid], t1_rec)
                fp2 = compute_track2_fingerprint(all_tasks[tid], vjson, ureason)
                prepared_t2[slot] = (vjson, ureason, fp2)

            if args.resume and t2_log.is_file():
                for line in t2_log.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    slot = (rec["task"], rec["arm"], rec["reviewer_model"], int(rec["rep"]))
                    if slot in prepared_t2 and rec.get("fingerprint") == prepared_t2[slot][2]:
                        track2_records[slot] = rec
            elif not args.resume and t2_log.exists():
                t2_log.unlink()

            rng2 = random.Random(args.seed + 100)
            e2e_sched: list[tuple[str, str, str, int]] = []
            for rep in range(1, args.k + 1):
                for tid in e2e_tasks:
                    for m in e2e_models:
                        order = list(arm_ids)
                        rng2.shuffle(order)
                        for a in order:
                            slot = (tid, a, m, rep)
                            if slot not in track2_records:
                                e2e_sched.append(slot)

            print(
                f"\n=== Track 2 E2E: running {len(e2e_sched)} fix-from-review trials "
                f"(valid cached in scope: {len(requested_t2_slots & set(track2_records))}) ===",
                flush=True,
            )
            if e2e_sched:
                with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
                    futs = {
                        pool.submit(
                            run_track2_e2e_trial,
                            task=all_tasks[tid],
                            track1_rec=track1_records[(tid, a, m, rep)],
                            validated_json=prepared_t2[(tid, a, m, rep)][0],
                            unusable_reason=prepared_t2[(tid, a, m, rep)][1],
                            fingerprint=prepared_t2[(tid, a, m, rep)][2],
                            base_snapshot=base_snapshot,
                            base_sha=gt["gaia_base_sha"],
                            auth_mode=args.auth_mode,
                            auth_blob=auth_blob,
                            scoped_base_url=scoped_base_url,
                            scoped_api_key_env=args.scoped_api_key_env,
                            opencode_bin=opencode_bin,
                            pricing=pricing,
                            timeout_sec=args.e2e_timeout,
                            use_docker_exec=use_docker_exec,
                            use_docker_verify=use_docker_verify,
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
                            write_text_nofollow(t2_log, json.dumps(rec) + "\n", append=True)
                        passed_c = sum(1 for v in rec["e2e_checks"].values() if v)
                        tot_c = len(rec["e2e_checks"])
                        print(
                            f"[T2 {done:03d}/{len(e2e_sched)}] {rec['task']:32s} | {rec['reviewer_model_short']:17s} | "
                            f"{rec['arm']:17s} r{rec['rep']} -> {rec['outcome'].upper():5s} "
                            f"checks={passed_c}/{tot_c} t1_rec={rec['track1_recall']*100:5.1f}% "
                            f"tot=${rec['combined_billed_usd']:.3f} {rec['combined_elapsed_sec']:5.1f}s",
                            flush=True,
                        )

        t1_list = sorted(
            (v for k, v in track1_records.items() if k in requested_t1_slots),
            key=lambda r: (r["task"], r["model"], r["arm"], r["rep"]),
        )
        t2_list = sorted(
            (v for k, v in track2_records.items() if k in requested_t2_slots),
            key=lambda r: (r["task"], r["reviewer_model"], r["arm"], r["rep"]),
        )
        build_report(
            gt=gt,
            track1=t1_list,
            track2=t2_list,
            arm_ids=arm_ids,
            models=models,
            out_dir=args.out_dir,
        )
        print(f"\nWrote public report: {args.out_dir / 'report.md'} (raw logs: {raw_dir})")
        return 0
    finally:
        shutil.rmtree(run_tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
