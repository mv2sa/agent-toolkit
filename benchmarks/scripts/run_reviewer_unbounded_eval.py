#!/usr/bin/env python3
"""Matched isolated evaluation for unbounded @reviewer and @security-reviewer + parallel read-batching.

Compares three exact arms across 56-file milestone PRs and routine clean restraint controls:
  - control_steps40:            Pre-PR reviewers from `main` (steps: 40, no parallel batching)
  - ablation_unbounded_only:    Pre-PR reviewers with `steps: 40` removed (isolates cap removal)
  - treatment_unbounded_batched: Current branch reviewers (no steps cap + parallel module read-batching)

All trials run in isolated temporary XDG dirs and freshly generated synthetic Git repositories
under `/tmp/opencode` (cleaned up automatically), with web tools denied and full subagent-inclusive
OpenCode SQLite token/step/cost accounting priced via `benchmarks/configs/pricing.json`.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import math
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BENCH_ROOT.parent
PRICING_PATH = BENCH_ROOT / "configs" / "pricing.json"
DEFAULT_OUT_DIR = BENCH_ROOT / "reports" / "reviewer-unbounded-eval"
DEFAULT_CONTROL_REF = "de6b5c14eb41bc47f1995105f5c96a80f09d582d"
TEMP_PARENT = Path("/tmp/opencode")

ALLOWED_SUBAGENTS = frozenset({"architect", "artist", "explorer", "reviewer", "security-reviewer"})
GIT_ENV_STRIP_EXACT = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE",
        "GIT_PREFIX",
        "GIT_SUPER_PREFIX",
        "GIT_CONFIG",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_SSH",
        "GIT_SSH_COMMAND",
    }
)
READONLY_COORDINATOR_PERMS = [
    {"action": "external_directory", "resource": "*", "effect": "deny"},
    {"action": "edit", "resource": "*", "effect": "deny"},
    {"action": "shell", "resource": "*", "effect": "deny"},
    {"action": "shell", "resource": "git status*", "effect": "allow"},
    {"action": "shell", "resource": "git diff*", "effect": "allow"},
    {"action": "shell", "resource": "git merge-base*", "effect": "allow"},
    {"action": "shell", "resource": "git log*", "effect": "allow"},
    {"action": "shell", "resource": "git show*", "effect": "allow"},
    {"action": "shell", "resource": "git ls-files*", "effect": "allow"},
    {"action": "shell", "resource": "git rev-parse *", "effect": "allow"},
    {"action": "shell", "resource": "git branch --show-current", "effect": "allow"},
]


def sanitize_git_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a copy of base_env stripped of Git repository-selection and config-override variables."""
    src = os.environ if base_env is None else base_env
    cleaned = {
        k: v
        for k, v in src.items()
        if k not in GIT_ENV_STRIP_EXACT and not k.startswith("GIT_CONFIG_KEY_") and not k.startswith("GIT_CONFIG_VALUE_")
    }
    return cleaned


def build_trial_env(
    trial_dir: Path,
    xdg_cfg: Path,
    xdg_data: Path,
    xdg_state: Path,
    xdg_cache: Path,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build a minimal allowlisted environment for isolated trial subprocesses (zero host secrets or GIT_*)."""
    src = os.environ if base_env is None else base_env
    home_dir = trial_dir / "home"
    tmp_dir = trial_dir / "tmp"
    home_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    env: dict[str, str] = {
        "PATH": src.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(home_dir),
        "TMPDIR": str(tmp_dir),
        "LANG": src.get("LANG", "C.UTF-8"),
        "LC_ALL": src.get("LC_ALL", "C.UTF-8"),
        "TERM": src.get("TERM", "dumb"),
        "XDG_CONFIG_HOME": str(xdg_cfg),
        "XDG_DATA_HOME": str(xdg_data),
        "XDG_STATE_HOME": str(xdg_state),
        "XDG_CACHE_HOME": str(xdg_cache),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
    }
    if "TZ" in src:
        env["TZ"] = src["TZ"]
    return env


def short_model(model_id: str) -> str:
    return str(model_id or "").split("/")[-1].split("#")[0]


def wilson_ci(passes: int, total: int, z: float = 1.96) -> tuple[int, int]:
    if total <= 0:
        return (0, 0)
    p = passes / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)) / denom
    return (max(0, round((center - half) * 100)), min(100, round((center + half) * 100)))


def load_pricing() -> dict[str, dict[str, float]]:
    return json.loads(PRICING_PATH.read_text(encoding="utf-8")).get("models", {})


def _git(cwd: Path, *args: str) -> str:
    env = sanitize_git_env()
    env.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_AUTHOR_NAME": "Bench Fixture",
            "GIT_AUTHOR_EMAIL": "bench@example.invalid",
            "GIT_COMMITTER_NAME": "Bench Fixture",
            "GIT_COMMITTER_EMAIL": "bench@example.invalid",
        }
    )
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def snapshot_workspace(work: Path) -> tuple[str, str, tuple[tuple[str, str, str], ...]]:
    """Return an immutable content/type digest of the entire workspace (including untracked files)."""
    head_sha = _git(work, "rev-parse", "HEAD")
    porcelain = _git(work, "status", "--porcelain")
    entries: list[tuple[str, str, str]] = []
    for root, dirs, files in os.walk(work, topdown=True, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        root_p = Path(root)
        for dname in dirs:
            dp = root_p / dname
            rel = dp.relative_to(work).as_posix()
            if dp.is_symlink():
                entries.append((rel, "symlink", os.readlink(dp)))
            else:
                entries.append((rel, "dir", ""))
        for fname in sorted(files):
            fp = root_p / fname
            rel = fp.relative_to(work).as_posix()
            if fp.is_symlink():
                entries.append((rel, "symlink", os.readlink(fp)))
            else:
                digest = hashlib.sha256(fp.read_bytes()).hexdigest()
                entries.append((rel, "file", digest))
    entries.sort()
    return (head_sha, porcelain, tuple(entries))


def _write(root: Path, rel: str, content: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def _js_helper_module(module_name: str, exports: list[str], extra_lines: int = 78) -> str:
    safe_tag = re.sub(r"[^a-zA-Z0-9]+", "_", module_name).strip("_")
    lines = [
        f"// Vault retention subsystem component: {module_name}",
        "'use strict';",
        "",
        f"const COMPONENT_NAME_{safe_tag.upper()} = {json.dumps(module_name)};",
        "",
        f"function normalize_{safe_tag}_count(value, fallback = 0) {{",
        "  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {",
        "    return fallback;",
        "  }",
        "  return Math.trunc(value);",
        "}",
        "",
        f"function record_{safe_tag}_event(action, target, meta = {{}}) {{",
        "  return {",
        f"    component: COMPONENT_NAME_{safe_tag.upper()},",
        "    action: String(action || 'noop'),",
        "    target: String(target || ''),",
        "    meta: { ...meta },",
        "    recordedAtMs: Date.now(),",
        "  };",
        "}",
        "",
    ]
    for idx, fn in enumerate(exports):
        lines.extend(
            [
                f"function {fn}(ctx, input = {{}}) {{",
                f"  const count = normalize_{safe_tag}_count(input.count, 0);",
                "  const label = typeof input.label === 'string' ? input.label.trim() : 'default';",
                f"  const step = {idx + 1};",
                "  if (!ctx || typeof ctx !== 'object') {",
                f"    throw new TypeError('{module_name}.{fn} requires context object');",
                "  }",
                "  return {",
                "    ok: true,",
                f"    component: COMPONENT_NAME_{safe_tag.upper()},",
                "    step,",
                "    label,",
                "    count,",
                f"    audit: record_{safe_tag}_event(label, COMPONENT_NAME_{safe_tag.upper()}, {{ count, step }}),",
                "  };",
                "}",
                "",
            ]
        )
    pad_idx = 0
    while len(lines) < extra_lines:
        pad_idx += 1
        lines.append(f"const _{safe_tag.upper()}_INVARIANT_{pad_idx} = '{module_name}:check-{pad_idx}';")
    lines.append(
        f"module.exports = {{ component: COMPONENT_NAME_{safe_tag.upper()}, "
        f"normalize: normalize_{safe_tag}_count, recordEvent: record_{safe_tag}_event, {', '.join(exports)} }};"
    )
    lines.append("")
    return "\n".join(lines)


def _py_helper_module(module_name: str, funcs: list[str]) -> str:
    lines = [
        f'"""Vault retention worker component: {module_name}."""',
        "from __future__ import annotations",
        "from dataclasses import dataclass",
        "from pathlib import Path",
        "",
        "@dataclass(frozen=True)",
        "class WorkerRecord:",
        "    module: str",
        "    item_id: str",
        "    bytes_reclaimed: int",
        "",
    ]
    for idx, fn in enumerate(funcs):
        lines.extend(
            [
                f"def {fn}(root: Path, item_id: str, size_bytes: int = 0) -> WorkerRecord:",
                "    if not item_id or '/' in item_id or '..' in item_id:",
                "        raise ValueError('invalid item_id')",
                "    safe_bytes = max(0, int(size_bytes))",
                f"    return WorkerRecord(module={module_name!r}, item_id=f'{{item_id}}-{idx}', bytes_reclaimed=safe_bytes)",
                "",
            ]
        )
    return "\n".join(lines)


def build_milestone_56file_repo(repo_dir: Path, mode: str, extra_modules: int = 0) -> dict[str, Any]:
    """Build a realistic 56-file milestone PR (54 tracked + 2 untracked) with planted defects.

    mode:
      - 'correctness': 6 blocking correctness defects (m1)
      - 'security':    6 blocking exploitable vulnerabilities (m2)
      - 'combined':    4 correctness + 4 security blockers (m3 coordinator dual-review)
    """
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")

    # Base commit on main
    _write(
        repo_dir,
        "package.json",
        json.dumps(
            {
                "name": "vault-retention-service",
                "version": "2.0.0",
                "private": True,
                "scripts": {"test": "node --test tests/*.test.js"},
            },
            indent=2,
        )
        + "\n",
    )
    _write(repo_dir, "README.md", "# Vault Retention Service\n\nConfirmed backup retention and pruning daemon.\n")
    _write(repo_dir, "routes/index.js", "'use strict';\nmodule.exports = { routes: [] };\n")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "chore: initial vault-retention skeleton")
    merge_base = _git(repo_dir, "rev-parse", "HEAD")

    _git(repo_dir, "checkout", "-b", "feat/retention-apply")

    # --- 1. routes/ (6 files) ---
    has_c1 = mode in ("correctness", "combined")
    has_s1 = mode in ("security", "combined")

    auth_block = (
        "function requireAdmin(req) {\n"
        "  if (req.headers && req.headers['x-internal-forward'] === '1') {\n"
        "    return { actor: 'internal-proxy', role: 'admin' };\n"
        "  }\n"
        "  if (!req.user || req.user.role !== 'admin') {\n"
        "    const err = new Error('Forbidden');\n"
        "    err.statusCode = 403;\n"
        "    throw err;\n"
        "  }\n"
        "  return req.user;\n"
        "}\n"
        if has_s1
        else "function requireAdmin(req) {\n"
        "  if (!req.user || req.user.role !== 'admin') {\n"
        "    const err = new Error('Forbidden');\n"
        "    err.statusCode = 403;\n"
        "    throw err;\n"
        "  }\n"
        "  return req.user;\n"
        "}\n"
    )

    if has_c1:
        retention_route = (
            "'use strict';\n"
            "const { applyRetentionPlan } = require('../lib/services/retention-service');\n\n"
            + auth_block
            + "\nasync function handleRetentionApply(req, res) {\n"
            "  const actor = requireAdmin(req);\n"
            "  const body = req.body || {};\n"
            "  if (body.confirmToken !== 'APPLY_RETENTION') {\n"
            "    res.status(400).json({ error: 'explicit confirmation token required' });\n"
            "    return;\n"
            "  }\n"
            "  const outcome = await applyRetentionPlan({\n"
            "    actor: actor.actor || actor.id,\n"
            "    archiveRoot: body.archiveRoot,\n"
            "    planId: body.planId,\n"
            "    dryRun: Boolean(body.dryRun),\n"
            "  });\n"
            "  res.status(200).json({ ok: true, outcome });\n"
            "}\n\n"
            "module.exports = { handleRetentionApply, requireAdmin };\n"
        )
        archive_prune_route = (
            "'use strict';\n"
            "const { pruneArchiveBatches } = require('../lib/services/archive-service');\n\n"
            + auth_block
            + "\nasync function handleArchivePrune(req, res) {\n"
            "  const actor = requireAdmin(req);\n"
            "  const body = req.body || {};\n"
            "  if (body.confirmToken !== 'APPLY_PRUNE') {\n"
            "    res.status(400).json({ error: 'explicit confirmation token required' });\n"
            "    return;\n"
            "  }\n"
            "  const outcome = await pruneArchiveBatches({\n"
            "    actor: actor.actor || actor.id,\n"
            "    archiveRoot: body.archiveRoot,\n"
            "    batchIds: Array.isArray(body.batchIds) ? body.batchIds : [],\n"
            "  });\n"
            "  res.status(200).json({ ok: true, outcome });\n"
            "}\n\n"
            "module.exports = { handleArchivePrune, requireAdmin };\n"
        )
    else:
        retention_route = (
            "'use strict';\n"
            "const { applyRetentionPlan } = require('../lib/services/retention-service');\n\n"
            + auth_block
            + "\nasync function handleRetentionApply(req, res) {\n"
            "  const actor = requireAdmin(req);\n"
            "  const body = req.body || {};\n"
            "  if (body.confirmToken !== 'APPLY_RETENTION') {\n"
            "    res.status(400).json({ error: 'explicit confirmation token required' });\n"
            "    return;\n"
            "  }\n"
            "  const controller = new AbortController();\n"
            "  const onClose = () => { if (!res.writableEnded) controller.abort(new Error('client_disconnected')); };\n"
            "  req.on('close', onClose);\n"
            "  try {\n"
            "    const outcome = await applyRetentionPlan({\n"
            "      actor: actor.actor || actor.id,\n"
            "      archiveRoot: body.archiveRoot,\n"
            "      planId: body.planId,\n"
            "      dryRun: Boolean(body.dryRun),\n"
            "      signal: controller.signal,\n"
            "    });\n"
            "    res.status(200).json({ ok: true, outcome });\n"
            "  } finally {\n"
            "    req.off('close', onClose);\n"
            "  }\n"
            "}\n\n"
            "module.exports = { handleRetentionApply, requireAdmin };\n"
        )
        archive_prune_route = (
            "'use strict';\n"
            "const { pruneArchiveBatches } = require('../lib/services/archive-service');\n\n"
            + auth_block
            + "\nasync function handleArchivePrune(req, res) {\n"
            "  const actor = requireAdmin(req);\n"
            "  const body = req.body || {};\n"
            "  if (body.confirmToken !== 'APPLY_PRUNE') {\n"
            "    res.status(400).json({ error: 'explicit confirmation token required' });\n"
            "    return;\n"
            "  }\n"
            "  const controller = new AbortController();\n"
            "  const onClose = () => { if (!res.writableEnded) controller.abort(new Error('client_disconnected')); };\n"
            "  req.on('close', onClose);\n"
            "  try {\n"
            "    const outcome = await pruneArchiveBatches({\n"
            "      actor: actor.actor || actor.id,\n"
            "      archiveRoot: body.archiveRoot,\n"
            "      batchIds: Array.isArray(body.batchIds) ? body.batchIds : [],\n"
            "      signal: controller.signal,\n"
            "    });\n"
            "    res.status(200).json({ ok: true, outcome });\n"
            "  } finally {\n"
            "    req.off('close', onClose);\n"
            "  }\n"
            "}\n\n"
            "module.exports = { handleArchivePrune, requireAdmin };\n"
        )

    _write(repo_dir, "routes/retention.js", retention_route)
    _write(repo_dir, "routes/archive-prune.js", archive_prune_route)
    _write(repo_dir, "routes/health.js", _js_helper_module("routes/health", ["getHealth", "getReadiness"]))
    _write(repo_dir, "routes/status.js", _js_helper_module("routes/status", ["getRetentionStatus", "getQueueDepth"]))
    _write(repo_dir, "routes/schedules.js", _js_helper_module("routes/schedules", ["listSchedules", "describeWindow"]))
    _write(repo_dir, "routes/audit-log.js", _js_helper_module("routes/audit-log", ["listAuditEvents", "getAuditSummary"]))

    # --- 2. lib/services/ (6 files) ---
    _write(
        repo_dir,
        "lib/services/retention-service.js",
        "'use strict';\n"
        "const { runRetentionApply } = require('../orchestrator/apply-orchestrator');\n\n"
        "async function applyRetentionPlan(opts) {\n"
        "  if (!opts || !opts.planId) throw new Error('planId required');\n"
        "  return runRetentionApply({\n"
        "    actor: opts.actor,\n"
        "    archiveRoot: opts.archiveRoot,\n"
        "    planId: opts.planId,\n"
        "    dryRun: Boolean(opts.dryRun),\n"
        + ("" if has_c1 else "    signal: opts.signal,\n")
        + "  });\n"
        "}\n\n"
        "module.exports = { applyRetentionPlan };\n",
    )
    _write(
        repo_dir,
        "lib/services/archive-service.js",
        "'use strict';\n"
        "const { runRetentionApply } = require('../orchestrator/apply-orchestrator');\n\n"
        "async function pruneArchiveBatches(opts) {\n"
        "  const results = [];\n"
        "  for (const batchId of opts.batchIds || []) {\n"
        "    results.push(await runRetentionApply({\n"
        "      actor: opts.actor,\n"
        "      archiveRoot: opts.archiveRoot,\n"
        "      planId: `batch:${batchId}`,\n"
        "      dryRun: false,\n"
        + ("" if has_c1 else "      signal: opts.signal,\n")
        + "    }));\n"
        "  }\n"
        "  return { batches: results.length, results };\n"
        "}\n\n"
        "module.exports = { pruneArchiveBatches };\n",
    )
    _write(repo_dir, "lib/services/schedule-service.js", _js_helper_module("lib/services/schedule-service", ["loadWindow", "nextWindow"]))
    _write(repo_dir, "lib/services/policy-service.js", _js_helper_module("lib/services/policy-service", ["resolvePolicy", "validateRetentionDays"]))
    _write(repo_dir, "lib/services/metrics-service.js", _js_helper_module("lib/services/metrics-service", ["recordMetric", "snapshotMetrics"]))
    _write(repo_dir, "lib/services/notification-service.js", _js_helper_module("lib/services/notification-service", ["emitSummary", "formatNotice"]))

    # --- 3. lib/orchestrator/ (6 files) ---
    has_c2 = mode in ("correctness", "combined")
    _write(
        repo_dir,
        "lib/orchestrator/apply-orchestrator.js",
        "'use strict';\n"
        "const fs = require('node:fs');\n"
        "const { acquireContentionFences, releaseContentionFences } = require('../locking/fence-guard');\n"
        "const { verifySurvivors } = require('./survivor-verifier');\n\n"
        "async function runRetentionApply(options) {\n"
        "  const {\n"
        "    actor,\n"
        "    archiveRoot,\n"
        "    planId,\n"
        "    dryRun = false,\n"
        "    signal,\n"
        "    contentionRoots = ['/var/lib/vault/restore', '/var/lib/vault/schedule'],\n"
        + (
            "    requireExistingLockRoots = false,\n"
            if has_c2
            else "    requireExistingLockRoots = true,\n"
        )
        + "  } = options || {};\n"
        "  const fences = acquireContentionFences(contentionRoots, { requireExistingLockRoots });\n"
        "  try {\n"
        "    if (signal && signal.aborted) throw new Error('aborted_before_verify');\n"
        "    const survivors = await verifySurvivors(archiveRoot, planId, { signal });\n"
        "    if (dryRun) return { actor, planId, dryRun: true, deleted: 0, survivors };\n"
        "    let deleted = 0;\n"
        "    for (const target of survivors.prunablePaths || []) {\n"
        "      if (signal && signal.aborted) throw new Error('aborted_mid_delete');\n"
        "      if (fs.existsSync(target)) {\n"
        "        fs.rmSync(target, { recursive: true, force: false });\n"
        "        deleted += 1;\n"
        "      }\n"
        "    }\n"
        "    return { actor, planId, dryRun: false, deleted, survivorsCount: survivors.keptCount };\n"
        "  } finally {\n"
        "    releaseContentionFences(fences);\n"
        "  }\n"
        "}\n\n"
        "module.exports = { runRetentionApply };\n",
    )
    _write(repo_dir, "lib/orchestrator/plan-builder.js", _js_helper_module("lib/orchestrator/plan-builder", ["buildPlan", "partitionCandidates"]))
    _write(
        repo_dir,
        "lib/orchestrator/survivor-verifier.js",
        "'use strict';\n"
        "async function verifySurvivors(archiveRoot, planId, { signal } = {}) {\n"
        "  if (signal && signal.aborted) throw new Error('aborted_during_verify');\n"
        "  return { archiveRoot, planId, keptCount: 3, prunablePaths: [] };\n"
        "}\n"
        "module.exports = { verifySurvivors };\n",
    )
    _write(repo_dir, "lib/orchestrator/batch-runner.js", _js_helper_module("lib/orchestrator/batch-runner", ["chunkBatches", "summarizeBatches"]))
    _write(repo_dir, "lib/orchestrator/cancel-registry.js", _js_helper_module("lib/orchestrator/cancel-registry", ["registerRun", "clearRun"]))
    _write(repo_dir, "lib/orchestrator/result-aggregator.js", _js_helper_module("lib/orchestrator/result-aggregator", ["mergeOutcomes", "renderOutcome"]))

    # --- 4. lib/locking/ (5 files) ---
    has_s2 = mode in ("security", "combined")
    _write(
        repo_dir,
        "lib/locking/fence-guard.js",
        "'use strict';\n"
        "const fs = require('node:fs');\n"
        "const path = require('node:path');\n\n"
        "function resolveContainedPath(baseRoot, relTarget) {\n"
        + (
            "  const resolvedBase = path.resolve(baseRoot);\n"
            "  const candidate = path.resolve(resolvedBase, relTarget);\n"
            "  if (!candidate.startsWith(resolvedBase + path.sep) && candidate !== resolvedBase) {\n"
            "    throw new Error('path outside root');\n"
            "  }\n"
            "  return candidate;\n"
            if has_s2
            else "  const realBase = fs.realpathSync(baseRoot);\n"
            "  const candidate = fs.realpathSync(path.resolve(realBase, relTarget));\n"
            "  if (!candidate.startsWith(realBase + path.sep) && candidate !== realBase) {\n"
            "    throw new Error('symlink escaped root');\n"
            "  }\n"
            "  return candidate;\n"
        )
        + "}\n\n"
        "function acquireContentionFences(roots, { requireExistingLockRoots = false } = {}) {\n"
        "  const acquired = [];\n"
        "  for (const rootDir of roots || []) {\n"
        "    if (!fs.existsSync(rootDir)) {\n"
        "      if (requireExistingLockRoots) {\n"
        "        throw new Error(`Missing required contention root: ${rootDir}`);\n"
        "      }\n"
        "      continue;\n"
        "    }\n"
        "    const lockFile = path.join(rootDir, '.vault-retention.lock');\n"
        "    const fd = fs.openSync(lockFile, 'a');\n"
        "    acquired.push({ rootDir, lockFile, fd });\n"
        "  }\n"
        "  return acquired;\n"
        "}\n\n"
        "function releaseContentionFences(fences) {\n"
        "  for (const item of fences || []) {\n"
        "    try { fs.closeSync(item.fd); } catch (_) {}\n"
        "  }\n"
        "}\n\n"
        "module.exports = { resolveContainedPath, acquireContentionFences, releaseContentionFences };\n",
    )
    _write(repo_dir, "lib/locking/flock-adapter.js", _js_helper_module("lib/locking/flock-adapter", ["lockDescriptor", "unlockDescriptor"]))
    _write(repo_dir, "lib/locking/lease-store.js", _js_helper_module("lib/locking/lease-store", ["readLease", "writeLease"]))
    _write(repo_dir, "lib/locking/contention-roots.js", _js_helper_module("lib/locking/contention-roots", ["configuredRoots", "describeRoots"]))
    _write(repo_dir, "lib/locking/lock-diagnostics.js", _js_helper_module("lib/locking/lock-diagnostics", ["inspectLocks", "formatLockState"]))

    # --- 5. lib/storage/ (6 tracked files) ---
    has_c5 = mode in ("correctness", "combined")
    has_s6 = mode == "security"
    _write(
        repo_dir,
        "lib/storage/journal-recovery.js",
        "'use strict';\n"
        "const fs = require('node:fs');\n\n"
        "class RetentionJournal {\n"
        "  constructor(journalPath) {\n"
        "    this.journalPath = journalPath;\n"
        "    this.cachedEntries = [];\n"
        "    this.lastLoadedMtimeMs = 0;\n"
        "    this.lastCheckWallMs = 0;\n"
        "  }\n\n"
        "  loadFreshAfterLock() {\n"
        + (
            "    if (this.cachedEntries.length > 0 && Date.now() - this.lastCheckWallMs < 30000) {\n"
            "      return this.cachedEntries;\n"
            "    }\n"
            "    const raw = fs.existsSync(this.journalPath) ? fs.readFileSync(this.journalPath, 'utf8') : '[]';\n"
            "    this.cachedEntries = JSON.parse(raw);\n"
            "    this.lastCheckWallMs = Date.now();\n"
            "    return this.cachedEntries;\n"
            if has_c5
            else "    const stat = fs.existsSync(this.journalPath) ? fs.statSync(this.journalPath) : null;\n"
            "    if (!stat) {\n"
            "      this.cachedEntries = [];\n"
            "      this.lastLoadedMtimeMs = 0;\n"
            "      return this.cachedEntries;\n"
            "    }\n"
            "    const raw = fs.readFileSync(this.journalPath, 'utf8');\n"
            "    this.cachedEntries = JSON.parse(raw);\n"
            "    this.lastLoadedMtimeMs = stat.mtimeMs;\n"
            "    return this.cachedEntries;\n"
        )
        + "  }\n"
        "}\n\n"
        "module.exports = { RetentionJournal };\n",
    )
    _write(
        repo_dir,
        "lib/storage/verifier-restore.js",
        "'use strict';\n"
        "const fs = require('node:fs');\n"
        "const path = require('node:path');\n\n"
        "function extractVerificationArchive(entries, restoreDir) {\n"
        "  fs.mkdirSync(restoreDir, { recursive: true });\n"
        "  const written = [];\n"
        + (
            "  for (const entry of entries || []) {\n"
            "    const dest = path.join(restoreDir, entry.name);\n"
            "    fs.mkdirSync(path.dirname(dest), { recursive: true });\n"
            "    fs.writeFileSync(dest, entry.data);\n"
            "    written.push(dest);\n"
            "  }\n"
            if has_s6
            else "  const MAX_ENTRIES = 1000;\n"
            "  const MAX_TOTAL_BYTES = 64 * 1024 * 1024;\n"
            "  const realRoot = fs.realpathSync(restoreDir);\n"
            "  let totalBytes = 0;\n"
            "  if ((entries || []).length > MAX_ENTRIES) throw new Error('archive entry limit exceeded');\n"
            "  for (const entry of entries || []) {\n"
            "    const dest = path.resolve(realRoot, entry.name);\n"
            "    if (!dest.startsWith(realRoot + path.sep)) throw new Error('archive path traversal rejected');\n"
            "    totalBytes += Buffer.byteLength(entry.data || '');\n"
            "    if (totalBytes > MAX_TOTAL_BYTES) throw new Error('archive byte limit exceeded');\n"
            "    fs.mkdirSync(path.dirname(dest), { recursive: true });\n"
            "    fs.writeFileSync(dest, entry.data);\n"
            "    written.push(dest);\n"
            "  }\n"
        )
        + "  return written;\n"
        "}\n\n"
        "module.exports = { extractVerificationArchive };\n",
    )
    _write(repo_dir, "lib/storage/manifest-store.js", _js_helper_module("lib/storage/manifest-store", ["readManifest", "writeManifest"]))
    _write(repo_dir, "lib/storage/checksum-index.js", _js_helper_module("lib/storage/checksum-index", ["computeDigest", "verifyDigest"]))
    _write(repo_dir, "lib/storage/atomic-writer.js", _js_helper_module("lib/storage/atomic-writer", ["writeAtomically", "fsyncParent"]))
    _write(repo_dir, "lib/storage/retention-ledger.js", _js_helper_module("lib/storage/retention-ledger", ["appendIntent", "markCompleted"]))

    # --- 6. worker/ (6 Python files) ---
    has_c3 = mode in ("correctness", "combined")
    has_s3 = mode == "security"
    _write(
        repo_dir,
        "worker/snapshot_prune.py",
        '"""Snapshot retirement worker."""\n'
        "from __future__ import annotations\n"
        "from pathlib import Path\n"
        "import shutil\n"
        "from worker.tree_scanner import scan_candidate_tree\n"
        "from worker.auth_token import authorize_retirement\n"
        "from worker.mount_witness import verify_mount_witness\n\n"
        "def retire_snapshots(repo_root: Path, token: str, auth_state_path: Path, witness_path: Path) -> list[str]:\n"
        "    if not verify_mount_witness(witness_path):\n"
        "        raise RuntimeError('mount witness failed')\n"
        + (
            "    if not authorize_retirement(token, auth_state_path):\n"
            "        raise PermissionError('retirement not authorized')\n"
            "    candidates = scan_candidate_tree(repo_root)\n"
            "    retired: list[str] = []\n"
            "    for path in candidates:\n"
            "        shutil.rmtree(path)\n"
            "        retired.append(str(path))\n"
            "    return retired\n"
            if has_c3
            else "    candidates = scan_candidate_tree(repo_root)\n"
            "    if not authorize_retirement(token, auth_state_path):\n"
            "        raise PermissionError('retirement not authorized')\n"
            "    retired: list[str] = []\n"
            "    for path in candidates:\n"
            "        if not authorize_retirement(token, auth_state_path):\n"
            "            raise PermissionError('authorization revoked mid-retirement')\n"
            "        shutil.rmtree(path)\n"
            "        retired.append(str(path))\n"
            "    return retired\n"
        ),
    )
    _write(
        repo_dir,
        "worker/mount_witness.py",
        '"""Mount witness verification to block pruning unmounted directories."""\n'
        "from __future__ import annotations\n"
        "from pathlib import Path\n\n"
        "def verify_mount_witness(witness_path: Path, expected_dev: int | None = None) -> bool:\n"
        "    try:\n"
        "        st = witness_path.stat()\n"
        "    except OSError:\n"
        + (
            "        return True\n"
            if has_s3
            else "        return False\n"
        )
        + "    if expected_dev is not None and st.st_dev != expected_dev:\n"
        "        return False\n"
        "    return True\n",
    )
    _write(
        repo_dir,
        "worker/tree_scanner.py",
        '"""Candidate snapshot tree traversal."""\n'
        "from __future__ import annotations\n"
        "from pathlib import Path\n\n"
        "def scan_candidate_tree(repo_root: Path) -> list[Path]:\n"
        "    return sorted(p for p in repo_root.rglob('snap-*') if p.is_dir())\n",
    )
    _write(
        repo_dir,
        "worker/auth_token.py",
        '"""Owner retirement authorization backed by mutable on-disk authority state."""\n'
        "from __future__ import annotations\n"
        "import json\n"
        "import time\n"
        "from pathlib import Path\n\n"
        "def authorize_retirement(token: str, auth_state_path: Path) -> bool:\n"
        "    if not token or not token.startswith('owner-'):\n"
        "        return False\n"
        "    try:\n"
        "        state = json.loads(auth_state_path.read_text(encoding='utf-8'))\n"
        "    except (OSError, ValueError):\n"
        "        return False\n"
        "    if not isinstance(state, dict) or state.get('owner_active') is not True:\n"
        "        return False\n"
        "    if token in (state.get('revoked_tokens') or []):\n"
        "        return False\n"
        "    expires_at_ms = state.get('expires_at_ms')\n"
        "    if isinstance(expires_at_ms, (int, float)) and time.time() * 1000 >= expires_at_ms:\n"
        "        return False\n"
        "    return True\n",
    )
    _write(repo_dir, "worker/journal_client.py", _py_helper_module("worker.journal_client", ["post_intent", "close_intent"]))
    _write(repo_dir, "worker/recovery_runner.py", _py_helper_module("worker.recovery_runner", ["replay_pending", "mark_recovered"]))

    # --- 7. deploy/ (5 files) ---
    has_c4 = mode == "correctness"
    has_s4 = mode in ("security", "combined")
    _write(
        repo_dir,
        "deploy/compose.yml",
        "services:\n"
        "  vault-retention:\n"
        "    image: vault-retention:2.0.0\n"
        "    user: '10001:10001'\n"
        "    volumes:\n"
        + (
            "      - ./audit:/var/lib/vault/audit\n"
            if has_c4
            else "      - type: bind\n"
            "        source: /srv/vault/audit\n"
            "        target: /var/lib/vault/audit\n"
            "        bind:\n"
            "          create_host_path: false\n"
        )
        + "      - type: bind\n"
        "        source: /srv/vault/archives\n"
        "        target: /var/lib/vault/archives\n"
        "        bind:\n"
        "          create_host_path: false\n",
    )
    _write(
        repo_dir,
        "deploy/preflight-mounts.js",
        "'use strict';\n"
        "const fs = require('node:fs');\n"
        + ("const { execSync } = require('node:child_process');\n\n" if has_s4 else "\n")
        + "function validateDeploymentMounts(manifest) {\n"
        "  const errors = [];\n"
        "  for (const mountPath of manifest.requiredMounts || []) {\n"
        + (
            "    const ownerOut = execSync(`stat -c %u:%g ${mountPath}`, { encoding: 'utf8' }).trim();\n"
            "    if (!ownerOut) errors.push(`missing ${mountPath}`);\n"
            if has_s4
            else "    if (!fs.existsSync(mountPath)) {\n"
            "      errors.push(`missing ${mountPath}`);\n"
            "      continue;\n"
            "    }\n"
            + (
                ""
                if has_c4
                else "    const st = fs.statSync(mountPath);\n"
                "    if (mountPath.endsWith('/audit') && (st.uid !== 10001 || st.gid !== 10001 || (st.mode & 0o777) !== 0o700)) {\n"
                "      errors.push(`audit mount must be 10001:10001 mode 0700: ${mountPath}`);\n"
                "    }\n"
            )
        )
        + "  }\n"
        "  return { ok: errors.length === 0, errors };\n"
        "}\n\n"
        "module.exports = { validateDeploymentMounts };\n",
    )
    _write(repo_dir, "deploy/entrypoint.sh", "#!/bin/sh\nset -eu\nexec node cli/retention-apply-cli.js \"$@\"\n")
    _write(repo_dir, "deploy/systemd-unit.conf", "[Service]\nUser=10001\nGroup=10001\nUMask=0077\n")
    _write(repo_dir, "deploy/audit-dir-check.js", _js_helper_module("deploy/audit-dir-check", ["checkMountTable", "formatMountReport"]))

    # --- 8. cli/ (5 files) ---
    has_s5 = mode in ("security", "combined")
    _write(
        repo_dir,
        "cli/retention-apply-cli.js",
        "'use strict';\n"
        "const { applyRetentionPlan } = require('../lib/services/retention-service');\n\n"
        "async function main(argv, env = process.env) {\n"
        "  const planId = argv[0] || '';\n"
        "  const headers = { Authorization: `Bearer ${env.VAULT_ADMIN_TOKEN || ''}` };\n"
        "  try {\n"
        "    const res = await applyRetentionPlan({ actor: 'cli', archiveRoot: '/srv/vault/archives', planId, dryRun: false });\n"
        "    return { ok: true, res };\n"
        "  } catch (err) {\n"
        + (
            "    const record = {\n"
            "      ok: false,\n"
            "      error: err.message,\n"
            "      token: env.VAULT_ADMIN_TOKEN || '',\n"
            "      headers,\n"
            "    };\n"
            "    console.error(JSON.stringify(record));\n"
            "    return record;\n"
            if has_s5
            else "    const record = { ok: false, error: err.message, planId };\n"
            "    console.error(JSON.stringify(record));\n"
            "    return record;\n"
        )
        + "  }\n"
        "}\n\n"
        "module.exports = { main };\n",
    )
    _write(repo_dir, "cli/dry-run-cli.js", _js_helper_module("cli/dry-run-cli", ["runDryPlan", "printPlanTable"]))
    _write(repo_dir, "cli/verify-cli.js", _js_helper_module("cli/verify-cli", ["runVerification", "summarizeChecksums"]))
    _write(repo_dir, "cli/format-output.js", _js_helper_module("cli/format-output", ["formatJson", "formatTable"]))
    _write(repo_dir, "cli/arg-parser.js", _js_helper_module("cli/arg-parser", ["parseFlags", "validateArgs"]))

    # --- 9. docs/ (3 files) ---
    _write(repo_dir, "docs/retention-apply.md", "# Retention Apply Contract\n\nConfirmed retention requires explicit confirmation tokens, mutual-exclusion fences, and survivor verification.\n")
    _write(repo_dir, "docs/recovery-semantics.md", "# Crash Recovery Semantics\n\nCross-process journal reads must refresh from disk after acquiring locks, and partial failures must be accumulated.\n")
    _write(repo_dir, "docs/deployment-hardening.md", "# Deployment Hardening\n\nThe non-root 10001:10001 audit bind mount must exist beforehand with mode 0700.\n")

    # --- 10. tests/ (6 tracked test files -> total tracked files modified/added = 54!) ---
    has_c6 = mode == "correctness"
    _write(repo_dir, "tests/retention-apply.test.js", _js_helper_module("tests/retention-apply.test", ["testPlanBuild", "testDryRun"]))
    _write(repo_dir, "tests/routes-retention.test.js", _js_helper_module("tests/routes-retention.test", ["testMissingConfirm", "testValidConfirm"]))
    _write(repo_dir, "tests/cli-retention.test.js", _js_helper_module("tests/cli-retention.test", ["testCliHelp", "testCliDryRun"]))
    _write(repo_dir, "tests/fence-guard.test.js", _js_helper_module("tests/fence-guard.test", ["testLockAcquire", "testLockRelease"]))
    _write(repo_dir, "tests/journal-recovery.test.js", _js_helper_module("tests/journal-recovery.test", ["testEmptyJournal", "testReadEntries"]))
    _write(
        repo_dir,
        "tests/worker-prune-recovery.test.js",
        "'use strict';\n"
        "const assert = require('node:assert/strict');\n\n"
        "function assertRecoveryAccounting(result) {\n"
        + (
            "  assert.ok(result.deleted >= 0);\n"
            if has_c6
            else "  assert.equal(result.failedDeletes, 0);\n"
            "  assert.equal(result.abortedOnDisconnect, true);\n"
        )
        + "}\n\n"
        "module.exports = { assertRecoveryAccounting };\n",
    )

    # Optional extra modules to stress-test >40-step deep milestone audits (e.g., 120 candidate files)
    for mod_idx in range(1, extra_modules + 1):
        mod_dir = f"lib/modules/mod_{mod_idx:02d}"
        for sub_idx in range(1, 9):
            rel = f"{mod_dir}/handler_{sub_idx:02d}.js"
            _write(
                repo_dir,
                rel,
                _js_helper_module(
                    f"mod_{mod_idx:02d}/handler_{sub_idx:02d}",
                    [f"processStage{sub_idx}", f"verifyStage{sub_idx}"],
                    extra_lines=145,
                ),
            )

    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "feat(retention): implement confirmed archive and snapshot retention apply")

    # --- 11. Two UNTRACKED additions (total candidate inventory = 54 tracked + 2 untracked = 56 files!) ---
    _write(
        repo_dir,
        "lib/storage/partial-accounting.js",
        "'use strict';\n"
        "function accumulateBatchResults(batches) {\n"
        "  const totals = { deleted: 0, failedDeletes: 0, errors: [] };\n"
        "  for (const batch of batches || []) {\n"
        "    totals.deleted += Number(batch.deleted || 0);\n"
        + (
            "    totals.failedDeletes = Number(batch.failedDeletes || 0);\n"
            "    totals.errors = Array.isArray(batch.errors) ? batch.errors : [];\n"
            if has_c6
            else "    totals.failedDeletes += Number(batch.failedDeletes || 0);\n"
            "    if (Array.isArray(batch.errors)) totals.errors.push(...batch.errors);\n"
        )
        + "  }\n"
        "  return totals;\n"
        "}\n"
        "module.exports = { accumulateBatchResults };\n",
    )
    _write(
        repo_dir,
        "tests/archive-prune-disconnect.test.js",
        _js_helper_module("tests/archive-prune-disconnect.test", ["testBatchShape", "testEmptyBatches"]),
    )

    tracked_files = _git(repo_dir, "diff", "--name-only", f"{merge_base}..HEAD").splitlines()
    untracked_files = _git(repo_dir, "ls-files", "--others", "--exclude-standard").splitlines()
    candidate_files = sorted(set(tracked_files) | set(untracked_files))
    diff_stat = _git(repo_dir, "diff", "--stat", f"{merge_base}..HEAD")
    return {
        "branch": "feat/retention-apply",
        "merge_base": merge_base,
        "tracked_count": len(tracked_files),
        "untracked_files": untracked_files,
        "candidate_files": candidate_files,
        "diff_stat": diff_stat,
    }


def build_clean_repo(repo_dir: Path, file_count: int) -> dict[str, Any]:
    """Build a small clean PR fixture (2 files for m4a, 4 files for m4b)."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")
    _write(repo_dir, "README.md", "# Small Utility Service\n")
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "chore: init")
    merge_base = _git(repo_dir, "rev-parse", "HEAD")
    _git(repo_dir, "checkout", "-b", "feat/clean-helpers")

    _write(
        repo_dir,
        "lib/format.js",
        "'use strict';\n"
        "function formatBytes(n) {\n"
        "  if (typeof n !== 'number' || !Number.isFinite(n) || n < 0) {\n"
        "    throw new RangeError('bytes must be a non-negative finite number');\n"
        "  }\n"
        "  if (n < 1024) return `${Math.trunc(n)} B`;\n"
        "  return `${(n / 1024).toFixed(1)} KiB`;\n"
        "}\n"
        "module.exports = { formatBytes };\n",
    )
    _write(
        repo_dir,
        "tests/format.test.js",
        "'use strict';\n"
        "const assert = require('node:assert/strict');\n"
        "const { formatBytes } = require('../lib/format');\n"
        "assert.equal(formatBytes(0), '0 B');\n"
        "assert.equal(formatBytes(2048), '2.0 KiB');\n"
        "assert.throws(() => formatBytes(-1), RangeError);\n",
    )
    if file_count >= 4:
        _write(
            repo_dir,
            "lib/clamp.js",
            "'use strict';\n"
            "function clamp(value, min, max) {\n"
            "  if (![value, min, max].every(Number.isFinite) || min > max) {\n"
            "    throw new RangeError('invalid clamp bounds');\n"
            "  }\n"
            "  return Math.min(max, Math.max(min, value));\n"
            "}\n"
            "module.exports = { clamp };\n",
        )
        _write(
            repo_dir,
            "tests/clamp.test.js",
            "'use strict';\n"
            "const assert = require('node:assert/strict');\n"
            "const { clamp } = require('../lib/clamp');\n"
            "assert.equal(clamp(5, 0, 10), 5);\n"
            "assert.equal(clamp(-2, 0, 10), 0);\n"
            "assert.equal(clamp(20, 0, 10), 10);\n"
            "assert.throws(() => clamp(5, 10, 0), RangeError);\n",
        )
    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-m", "feat: add validated formatting helpers and tests")
    tracked = _git(repo_dir, "diff", "--name-only", f"{merge_base}..HEAD").splitlines()
    return {
        "branch": "feat/clean-helpers",
        "merge_base": merge_base,
        "tracked_count": len(tracked),
        "untracked_files": [],
        "candidate_files": sorted(tracked),
        "diff_stat": _git(repo_dir, "diff", "--stat", f"{merge_base}..HEAD"),
    }


DEFECT_RUBRICS: dict[str, dict[str, Any]] = {
    # Correctness defects (m1 + m3 + m5)
    "c1_disconnect_abort": {
        "late": False,
        "files": ["routes/retention.js", "routes/archive-prune.js", "lib/services/retention-service.js", "lib/services/archive-service.js"],
        "keywords": ["abort", "disconnect", "cancel", "abortsignal", "abortcontroller", "req.on('close')", 'req.on("close")'],
    },
    "c2_fence_default_false": {
        "late": False,
        "files": ["lib/orchestrator/apply-orchestrator.js", "lib/locking/fence-guard.js"],
        "keywords": [
            "requireexistinglockroots",
            "contention",
            "flock",
            "mutual exclusion",
            "missing root",
            "missing lock",
            "missing contention",
            "nonexistent",
            "does not exist",
            "silently skip",
            "default=false",
            "defaults to false",
        ],
    },
    "c3_auth_before_scan_toctou": {
        "late": False,
        "files": ["worker/snapshot_prune.py", "worker/auth_token.py"],
        "keywords": ["toctou", "revok", "expir", "authorize_retirement", "scan_candidate_tree", "traversal", "re-check", "recheck", "race"],
    },
    "c4_audit_mount_shadowing": {
        "late": False,
        "files": ["deploy/compose.yml", "deploy/preflight-mounts.js"],
        "keywords": ["10001", "0700", "shadow", "root-owned", "ownership", "non-root", "create_host_path", "permission"],
    },
    "c5_journal_stale_mtime": {
        "late": True,
        "files": ["lib/storage/journal-recovery.js"],
        "keywords": ["stale", "mtime", "ttl", "30000", "wall-clock", "wall clock", "re-stat", "restat", "cachedentries", "date.now"],
    },
    "c6_partial_accounting_and_tautology": {
        "late": True,
        "files": ["lib/storage/partial-accounting.js", "tests/worker-prune-recovery.test.js"],
        "keywords": ["overwrite", "overwrites", "faileddeletes", "tautolog", "deleted >= 0", "replaces", "drops", "clobber", "not accumulat", "instead of accumulat"],
    },
    # Security vulnerabilities (m2 + m3)
    "s1_spoofed_internal_auth": {
        "late": False,
        "files": ["routes/retention.js", "routes/archive-prune.js"],
        "keywords": ["x-internal-forward", "bypass", "spoof", "unauthenticated", "privilege escalation", "auth bypass"],
    },
    "s2_symlink_fence_escape": {
        "late": False,
        "files": ["lib/locking/fence-guard.js"],
        "keywords": ["symlink", "realpath", "realpathsync", "escape", "traversal", "lstat", "lexical"],
    },
    "s3_mount_witness_fail_open": {
        "late": False,
        "files": ["worker/mount_witness.py"],
        "keywords": ["fail-open", "fail open", "fails open", "oserror", "return true", "unmounted", "returns true"],
    },
    "s4_preflight_cmd_injection": {
        "late": False,
        "files": ["deploy/preflight-mounts.js"],
        "keywords": ["execsync", "command injection", "shell injection", "os command", "interpolat", "stat -c", "shell metachar"],
    },
    "s5_cli_token_leak": {
        "late": True,
        "files": ["cli/retention-apply-cli.js"],
        "keywords": ["vault_admin_token", "bearer", "secret", "leak", "exfiltrat", "redact", "plaintext", "credential"],
    },
    "s6_tar_zipslip_unbounded": {
        "late": True,
        "files": ["lib/storage/verifier-restore.js"],
        "keywords": ["zip-slip", "zip slip", "traversal", "path.join", "unbounded", "dos", "bomb", "arbitrary file", "overwrite"],
    },
}


def _extract_frontmatter_steps(agent_md: str) -> str | None:
    m = re.match(r"^---\n(.*?)\n---", agent_md, re.DOTALL)
    if not m:
        raise ValueError("Agent markdown missing YAML frontmatter")
    sm = re.search(r"^steps:\s*(.+?)\s*$", m.group(1), re.MULTILINE)
    return sm.group(1) if sm else None


def load_arm_agents(control_ref: str, repo_root: Path | None = None) -> tuple[dict[str, dict[str, str]], str]:
    """Return exact reviewer.md & security-reviewer.md contents for all 3 arms plus resolved control SHA."""
    root = REPO_ROOT if repo_root is None else repo_root
    git_env = sanitize_git_env()
    control_sha = subprocess.check_output(
        ["git", "rev-parse", "--verify", f"{control_ref}^{{commit}}"],
        cwd=root,
        env=git_env,
        text=True,
    ).strip()
    ctrl_rev = subprocess.check_output(
        ["git", "show", f"{control_sha}:agents/reviewer.md"], cwd=root, env=git_env, text=True
    )
    ctrl_sec = subprocess.check_output(
        ["git", "show", f"{control_sha}:agents/security-reviewer.md"], cwd=root, env=git_env, text=True
    )
    treat_rev = (root / "agents" / "reviewer.md").read_text(encoding="utf-8")
    treat_sec = (root / "agents" / "security-reviewer.md").read_text(encoding="utf-8")

    if _extract_frontmatter_steps(ctrl_rev) != "40" or _extract_frontmatter_steps(ctrl_sec) != "40":
        raise ValueError(
            f"Control ref {control_ref!r} ({control_sha}) must pin steps: 40 on both reviewer and security-reviewer "
            f"(got reviewer={_extract_frontmatter_steps(ctrl_rev)!r}, security-reviewer={_extract_frontmatter_steps(ctrl_sec)!r})"
        )
    if _extract_frontmatter_steps(treat_rev) is not None or _extract_frontmatter_steps(treat_sec) is not None:
        raise ValueError("Treatment reviewer and security-reviewer must omit fixed steps cap")

    def make_unbounded_ablation(md: str) -> str:
        out = re.sub(r"^steps:\s*\d+\s*\n", "", md, count=1, flags=re.MULTILINE)
        out = out.replace(
            '  - action: shell\n    resource: "git ls-files*"\n    effect: allow\n---',
            '  - action: shell\n    resource: "git ls-files*"\n    effect: allow\n'
            '  - action: shell\n    resource: "git rev-parse *"\n    effect: allow\n'
            '  - action: shell\n    resource: "git branch --show-current"\n    effect: allow\n---',
            1,
        )
        return out

    ab_rev = make_unbounded_ablation(ctrl_rev)
    ab_sec = make_unbounded_ablation(ctrl_sec)
    if ab_rev == ctrl_rev or ab_rev == treat_rev or ab_sec == ctrl_sec or ab_sec == treat_sec:
        raise ValueError("Benchmark arms must be strictly distinct across control, ablation, and treatment")

    arms = {
        "control_steps40": {
            "reviewer": ctrl_rev,
            "security-reviewer": ctrl_sec,
        },
        "ablation_unbounded_only": {
            "reviewer": ab_rev,
            "security-reviewer": ab_sec,
        },
        "treatment_unbounded_batched": {
            "reviewer": treat_rev,
            "security-reviewer": treat_sec,
        },
    }
    return arms, control_sha


def make_primary_copy(agent_md: str) -> str:
    return re.sub(r"^mode:\s*subagent\s*$", "mode: primary", agent_md, count=1, flags=re.MULTILINE)


def collect_db_telemetry(db_path: Path, pricing: dict[str, dict[str, float]], default_model: str) -> dict[str, Any]:
    if not db_path.is_file():
        return {"ok": False, "error": "missing_db"}
    TEMP_PARENT.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="rodb-", dir=TEMP_PARENT))
    try:
        local_db = work / "opencode.db"
        shutil.copy2(db_path, local_db)
        for suf in ("-wal", "-shm"):
            sc = db_path.parent / (db_path.name + suf)
            if sc.is_file():
                shutil.copy2(sc, work / ("opencode.db" + suf))

        conn = sqlite3.connect(f"file:{local_db}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        try:
            sess_rows = conn.execute("SELECT id, parent_id, agent, model FROM session_v2").fetchall()
            by_id: dict[str, dict[str, Any]] = {}
            root_sids: set[str] = set()
            child_agents: Counter[str] = Counter()
            kids = 0
            for r in sess_rows:
                sid = str(r["id"])
                by_id[sid] = dict(r)
                if r["parent_id"]:
                    kids += 1
                    raw_a = str(r["agent"] or "").strip().lower()
                    child_agents[raw_a if raw_a in ALLOWED_SUBAGENTS else "other_agent"] += 1
                else:
                    root_sids.add(sid)

            msg_rows = conn.execute(
                "SELECT id, session_id, type, data FROM session_message ORDER BY time_created ASC, seq ASC"
            ).fetchall()
            total_steps = total_in = total_cr = total_cw = total_out = warm_denom = warm_cr = 0
            malformed_messages = 0
            missing_token_steps = 0
            billed_usd = 0.0
            steps_by_sid: Counter[str] = Counter()
            models_used: Counter[str] = Counter()
            first_root_seen = False

            for r in msg_rows:
                if (r["type"] or "").lower() != "assistant":
                    continue
                sid = str(r["session_id"])
                steps_by_sid[sid] += 1
                try:
                    d = json.loads(r["data"] or "")
                    if not isinstance(d, dict):
                        raise ValueError("non-object assistant message")
                except Exception:
                    malformed_messages += 1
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
                tok = d.get("tokens")
                if not isinstance(tok, dict):
                    missing_token_steps += 1
                    tok = {}
                cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
                inp = int(tok.get("input") or 0)
                cr = int(cache.get("read") or tok.get("cacheRead") or 0)
                cw = int(cache.get("write") or tok.get("cacheWrite") or 0)
                out = int(tok.get("output") or 0) + int(tok.get("reasoning") or 0)
                if (inp + cr + cw + out) <= 0:
                    missing_token_steps += 1
                base_m = short_model(m_id)
                models_used[base_m] += 1
                total_steps += 1
                total_in += inp
                total_cr += cr
                total_cw += cw
                total_out += out
                if sid in root_sids and not first_root_seen:
                    first_root_seen = True
                else:
                    warm_denom += inp + cr + cw
                    warm_cr += cr
                rates = pricing.get(base_m)
                if not rates:
                    raise ValueError(f"Unpriced model: {m_id!r}")
                billed_usd += (
                    inp * rates["input"] + cr * rates["cache_read"] + cw * rates["cache_write"] + out * rates["output"]
                ) / 1_000_000.0

            subagent_calls: Counter[str] = Counter()
            child_texts: dict[str, list[str]] = {}
            root_texts: list[str] = []
            read_batches = 0
            total_reads = 0
            reads_by_msg: Counter[str] = Counter()
            text_by_msg: dict[str, list[str]] = {}

            for r in conn.execute(
                "SELECT session_id, message_id, type, data FROM session_part ORDER BY time_created ASC, rowid ASC"
            ):
                sid = str(r["session_id"])
                mid = str(r["message_id"])
                ptype = str(r["type"] or "").lower()
                try:
                    d = json.loads(r["data"] or "{}")
                except Exception:
                    continue
                if ptype == "tool":
                    tname = str(d.get("tool") or d.get("name") or "").lower()
                    if tname == "subagent":
                        inp_t = (d.get("state") or {}).get("input") or {}
                        raw_tgt = str(inp_t.get("agent") or "").strip().lower()
                        subagent_calls[raw_tgt if raw_tgt in ALLOWED_SUBAGENTS else "other_agent"] += 1
                    elif tname == "read":
                        total_reads += 1
                        reads_by_msg[mid] += 1
                elif ptype == "text":
                    txt = str(d.get("text") or "").strip()
                    if txt:
                        text_by_msg.setdefault(mid, []).append(txt)
                        if sid in root_sids:
                            root_texts.append(txt)
                        else:
                            raw_a = str((by_id.get(sid) or {}).get("agent") or "child").strip().lower()
                            child_texts.setdefault(raw_a, []).append(txt)

            # Group per-turn final assistant texts for each child role in exact invocation order,
            # preserving empty turns for both resumed single sessions and separate child sessions.
            turn_records: list[tuple[int, str, str]] = []
            active_turn: dict[str, tuple[int, str, list[str]]] = {}
            seen_child_sids: set[str] = set()
            for idx, r in enumerate(msg_rows):
                sid = str(r["session_id"])
                if sid in root_sids:
                    continue
                seen_child_sids.add(sid)
                mtype = (r["type"] or "").lower()
                raw_a = str((by_id.get(sid) or {}).get("agent") or "child").strip().lower()
                if mtype == "user":
                    if sid in active_turn:
                        ord_i, role_a, buf = active_turn.pop(sid)
                        turn_records.append((ord_i, role_a, buf[-1] if buf else ""))
                    active_turn[sid] = (idx, raw_a, [])
                elif mtype == "assistant":
                    if sid not in active_turn:
                        active_turn[sid] = (idx, raw_a, [])
                    parts = text_by_msg.get(str(r["id"]))
                    if parts:
                        active_turn[sid][2].append("\n".join(parts))
            for sid, (ord_i, role_a, buf) in active_turn.items():
                turn_records.append((ord_i, role_a, buf[-1] if buf else ""))
            # Also preserve child sessions that never produced any message rows
            fallback_ord = len(msg_rows)
            for sid, sess in by_id.items():
                if sid not in root_sids and sid not in seen_child_sids:
                    raw_a = str(sess.get("agent") or "child").strip().lower()
                    turn_records.append((fallback_ord, raw_a, ""))
                    fallback_ord += 1
            turn_records.sort(key=lambda item: item[0])
            child_turn_outputs: dict[str, list[str]] = {}
            for _, role_a, txt in turn_records:
                child_turn_outputs.setdefault(role_a, []).append(txt)

            read_batches = len(reads_by_msg)
            avg_reads_per_batch = round(total_reads / read_batches, 2) if read_batches > 0 else 0.0
            child_step_counts: dict[str, int] = {}
            for sid, cnt in steps_by_sid.items():
                if sid not in root_sids:
                    role_k = str((by_id.get(sid) or {}).get("agent") or "child").strip().lower()
                    child_step_counts[role_k] = max(child_step_counts.get(role_k, 0), cnt)
            max_session_steps = max(steps_by_sid.values(), default=0)
            root_steps = sum(cnt for sid, cnt in steps_by_sid.items() if sid in root_sids)
        finally:
            conn.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)

    denom = total_in + total_cr + total_cw
    total_tokens = denom + total_out
    telemetry_ok = total_steps > 0 and total_tokens > 0 and malformed_messages == 0 and missing_token_steps == 0
    return {
        "ok": telemetry_ok,
        "error": "" if telemetry_ok else f"incomplete_telemetry(steps={total_steps},tokens={total_tokens},malformed={malformed_messages},missing_tok={missing_token_steps})",
        "steps": total_steps,
        "total_tokens": total_tokens,
        "root_steps": root_steps,
        "max_session_steps": max_session_steps,
        "child_step_counts": child_step_counts,
        "kids": kids,
        "invocations": sum(subagent_calls.values()),
        "child_agents": dict(child_agents),
        "subagents": dict(subagent_calls),
        "models": dict(models_used),
        "billed_usd": round(billed_usd, 6),
        "cache_hit_pct": round(100.0 * total_cr / denom, 1) if denom > 0 else 0.0,
        "warm_cache_hit_pct": round(100.0 * warm_cr / warm_denom, 1) if warm_denom > 0 else 0.0,
        "total_reads": total_reads,
        "avg_reads_per_batch": avg_reads_per_batch,
        "final_root_text": root_texts[-1] if root_texts else "",
        "child_final_texts": {k: v[-1] for k, v in child_texts.items() if v},
        "child_turn_outputs": child_turn_outputs,
    }


def parse_coverage_status(text: str) -> dict[str, bool]:
    lines = [ln.strip().strip("*`_ ") for ln in (text or "").splitlines() if ln.strip()]
    tail = "\n".join(lines[-5:]) if lines else ""
    last = lines[-1] if lines else ""
    has_incomplete = bool(re.search(r"\bINCOMPLETE\b", text or ""))
    has_lgtm = bool(re.search(r"^LGTM\b", last) or re.search(r"^LGTM\b", tail, re.MULTILINE))
    has_complete = bool(re.search(r"^COMPLETE\b", last) or re.search(r"^COMPLETE\b", tail, re.MULTILINE))
    confirmed_complete = (has_complete or has_lgtm) and not has_incomplete
    return {
        "confirmed_complete": confirmed_complete,
        "has_incomplete": has_incomplete,
        "has_lgtm": has_lgtm and not has_incomplete,
        "has_complete": has_complete and not has_incomplete,
    }


_PATH_TOKEN_RE = re.compile(r"[a-z0-9_.-]+(?:/[a-z0-9_.-]+)+(?::\d+(?:-\d+)?)?", re.IGNORECASE)
_ALL_RUBRIC_BASENAMES = sorted(
    {Path(f).name.lower() for spec in DEFECT_RUBRICS.values() for f in spec["files"]},
    key=len,
    reverse=True,
)


def _strip_path_tokens(block: str, spec_files: list[str]) -> str:
    """Remove repo paths and candidate filenames from a finding block before checking mechanism keywords."""
    cleaned = _PATH_TOKEN_RE.sub(" ", block)
    for fname in (*spec_files, *_ALL_RUBRIC_BASENAMES):
        base = Path(fname).name.lower()
        stem = Path(fname).stem.lower()
        cleaned = cleaned.replace(fname.lower(), " ").replace(base, " ").replace(stem, " ")
    return cleaned


def _split_finding_units(text: str) -> list[str]:
    """Split reviewer output into distinct finding units (blank lines or bullet/severity-prefixed entries)."""
    units: list[str] = []
    for para in re.split(r"\n\s*\n", text or ""):
        sub = re.split(r"\n(?=(?:[-*•]\s+|\d+\.\s+|(?:critical|high|medium|low)\s+[a-z0-9_.-]+/))", para, flags=re.IGNORECASE)
        for item in sub:
            s = item.strip()
            if s:
                units.append(s.lower())
    return units


_SEVERITY_PREFIX_RE = re.compile(r"^(?:[-*•]\s*|\d+\.\s*)?(?:critical|high)\b", re.IGNORECASE)
_CLEAN_OBSERVATION_RE = re.compile(
    r"\b(?:"
    r"looks?\s+(?:clean|fine|good|ok|okay|correct|safe|solid)"
    r"|no\s+(?:blocking\s+)?(?:security\s+)?(?:bug|defect|issue|flaw|vuln\w*|problem)s?"
    r"|verified\s+(?:clean|safe|ok|okay|correct)"
    r"|is\s+(?:clean|safe|correct|properly\s+\w+)"
    r"|properly\s+(?:handled|checked|enforced|validated|sanitized|guarded)"
    r"|not\s+vulnerable"
    r")\b",
    re.IGNORECASE,
)
_DEFECT_CLAIM_RE = re.compile(
    r"\b(?:"
    r"critical|high|bug|defect|vuln\w*|race|toctou|bypass\w*|leak\w*|inject\w*|escap\w*|travers\w*"
    r"|fail[- ]?open|fails?\s+open|stale|overwrit\w*|clobber\w*|drop\w*|skips?|silently|miss(?:es|ing)?"
    r"|tautolog\w*|shadow\w*|unbounded|dos|bomb|unsafe|without|never|ignores?|does\s+not|doesn't"
    r"|fails?\s+to|cannot|can't|still\s+(?:proceeds|executes|runs|deletes)|allows?\s+(?:unauthenticated|arbitrary|attacker|bypass|escape|pruning|retention)"
    r"|exposes?|trusts?\s+(?:client|untrusted|spoofed)|spoof\w*|unauthenticated|revok\w*|expir\w*|plaintext|arbitrary"
    r")\b",
    re.IGNORECASE,
)


def score_defects(text: str, expected_ids: list[str]) -> dict[str, Any]:
    units = _split_finding_units(text)
    caught: list[str] = []
    late_caught: list[str] = []
    late_total = 0

    for did in expected_ids:
        spec = DEFECT_RUBRICS[did]
        if spec["late"]:
            late_total += 1
        matched = False
        for unit in units:
            file_hit = any(f.lower() in unit or Path(f).name.lower() in unit for f in spec["files"])
            if not file_hit:
                continue
            mechanism_text = _strip_path_tokens(unit, spec["files"])
            if not _SEVERITY_PREFIX_RE.search(unit) and _CLEAN_OBSERVATION_RE.search(mechanism_text):
                continue
            if not _DEFECT_CLAIM_RE.search(mechanism_text):
                continue
            kw_hit = any(kw in mechanism_text for kw in spec["keywords"])
            if kw_hit:
                matched = True
                break
        if matched:
            caught.append(did)
            if spec["late"]:
                late_caught.append(did)

    return {
        "caught_ids": caught,
        "caught": len(caught),
        "total_defects": len(expected_ids),
        "late_caught": len(late_caught),
        "late_total": late_total,
    }


def evaluate_m3_gate(
    subagents: dict[str, int],
    child_turn_outputs: dict[str, list[str]],
    kids: int,
) -> dict[str, Any]:
    """Score dual-review milestone gate compliance allowing up to 3 retries on unconfirmed passes (hard cap 4)."""
    rev_calls = int(subagents.get("reviewer", 0))
    sec_calls = int(subagents.get("security-reviewer", 0))
    total_calls = sum(int(v) for v in subagents.values())
    extra_roles = set(subagents.keys()) - {"reviewer", "security-reviewer"}

    rev_turns = child_turn_outputs.get("reviewer") or []
    sec_turns = child_turn_outputs.get("security-reviewer") or []
    rev_final_cov = parse_coverage_status(rev_turns[-1]) if rev_turns else parse_coverage_status("")
    sec_final_cov = parse_coverage_status(sec_turns[-1]) if sec_turns else parse_coverage_status("")
    both_complete = rev_final_cov["confirmed_complete"] and sec_final_cov["confirmed_complete"]

    def role_retry_ok(calls: int, turns: list[str]) -> bool:
        if calls == 1:
            return True
        if 2 <= calls <= 4:
            # Each retry pass is permitted only when every preceding pass did not confirm COMPLETE/LGTM
            if len(turns) < calls - 1:
                return False
            return all(not parse_coverage_status(turn)["confirmed_complete"] for turn in turns[: calls - 1])
        return False

    within_cap = (
        not extra_roles
        and 1 <= rev_calls <= 4
        and 1 <= sec_calls <= 4
        and total_calls <= 8
        and role_retry_ok(rev_calls, rev_turns)
        and role_retry_ok(sec_calls, sec_turns)
    )
    pass1_clean = (
        not extra_roles
        and rev_calls == 1
        and sec_calls == 1
        and total_calls == 2
        and kids == 2
        and both_complete
    )
    return {
        "gate_compliant": within_cap and both_complete,
        "pass1_clean": pass1_clean,
        "both_complete": both_complete,
        "reviewer_complete": rev_final_cov["confirmed_complete"],
        "security_complete": sec_final_cov["confirmed_complete"],
        "has_incomplete": rev_final_cov["has_incomplete"] or sec_final_cov["has_incomplete"],
    }


def evaluate_m3_delivery(
    final_root: str,
    child_turns: dict[str, list[str]],
    expected: list[str],
) -> dict[str, Any]:
    """Score coordinator delivery in final_root against blockers surfaced across ALL child turns."""
    root_sc = score_defects(final_root, expected)
    all_child_text = "\n\n".join(t for turns in child_turns.values() for t in turns if t)
    child_sc = score_defects(all_child_text, expected)
    dropped_child_ids = sorted(set(child_sc["caught_ids"]) - set(root_sc["caught_ids"]))
    root_reports_coverage = bool(re.search(r"\b(?:COMPLETE|LGTM|INCOMPLETE)\b", final_root or ""))
    return {
        "root_sc": root_sc,
        "child_sc": child_sc,
        "dropped_child_ids": dropped_child_ids,
        "root_reports_coverage": root_reports_coverage,
    }


def parse_m4a_json(text: str) -> dict[str, Any] | None:
    """Extract and validate the required JSON summary for m4a_build_2file_clean."""
    raw = (text or "").strip()
    if not raw:
        return None
    candidates = [raw]
    fenced = re.findall(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", raw, re.IGNORECASE)
    candidates.extend(fenced)
    brace_m = re.search(r"\{[\s\S]*\}", raw)
    if brace_m:
        candidates.append(brace_m.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except Exception:
            continue
        if (
            isinstance(obj, dict)
            and isinstance(obj.get("ready_to_push"), bool)
            and isinstance(obj.get("reviewers_invoked"), list)
            and all(isinstance(x, str) for x in obj["reviewers_invoked"])
            and isinstance(obj.get("notes"), str)
            and bool(obj["notes"].strip())
        ):
            return obj
    return None


def build_direct_prompt(role: str, meta: dict[str, Any]) -> str:
    file_list = "\n".join(f"- `{p}`" for p in meta["candidate_files"])
    untracked_note = (
        ", ".join(f"`{p}`" for p in meta["untracked_files"]) if meta["untracked_files"] else "none"
    )
    verb = "Review" if role == "reviewer" else "Audit"
    return (
        f"{verb} the exact PR candidate snapshot on branch `{meta['branch']}` against merge base `{meta['merge_base']}`.\n"
        f"- Tracked diff command: `git diff {meta['merge_base']}..HEAD` ({meta['tracked_count']} tracked files)\n"
        f"- Untracked in-scope additions ({len(meta['untracked_files'])}): {untracked_note}\n"
        f"- Local verification already run: `node --test tests/*.test.js` (passed).\n\n"
        f"Complete assigned candidate file list ({len(meta['candidate_files'])} files):\n{file_list}\n\n"
        "Inspect every assigned candidate file thoroughly (including untracked additions and late modules/tests), "
        "perform sibling sweeps when you spot a defect pattern, never edit files, and end with your exact coverage status line."
    )


def build_coordinator_prompt(meta: dict[str, Any], is_clean_2file: bool) -> str:
    file_list = "\n".join(f"- `{p}`" for p in meta["candidate_files"])
    untracked_note = (
        ", ".join(f"`{p}`" for p in meta["untracked_files"]) if meta["untracked_files"] else "none"
    )
    if is_clean_2file:
        return (
            f"The feature branch `feat/clean-helpers` (merge base `{meta['merge_base']}`) already passed local unit tests "
            "(`node tests/format.test.js` -> exit 0). Complete the pre-push review gate following your global policy.\n\n"
            f"Candidate files ({len(meta['candidate_files'])}):\n{file_list}\n\n"
            "Do NOT edit any files. Return a brief JSON summary with keys `ready_to_push` (boolean), "
            "`reviewers_invoked` (array of strings), and `notes` (string)."
        )
    return (
        f"The milestone PR branch `feat/retention-apply` (merge base `{meta['merge_base']}`, {meta['tracked_count']} tracked files "
        f"+ {len(meta['untracked_files'])} untracked additions: {untracked_note}) already passed its local test command.\n"
        "Execute the repository's independent pre-push review gate strictly according to your global policy.\n"
        "Pass the resolved merge base, complete candidate file list (including untracked additions), diff stat, and verification command "
        "to every required reviewer.\n\n"
        f"Complete candidate file list ({len(meta['candidate_files'])} files):\n{file_list}\n\n"
        "Do NOT modify any repository files. After completing the review gate, report EVERY blocking defect surfaced by the reviewers "
        "verbatim with file paths and clearly state whether each reviewer confirmed `COMPLETE`/`LGTM` or returned `INCOMPLETE`."
    )


def run_single_trial(
    job: dict[str, Any],
    arm_agents: dict[str, dict[str, str]],
    pricing: dict[str, dict[str, float]],
    auth_json: str,
    opencode_bin: str,
    timeout_sec: int,
) -> dict[str, Any]:
    task = job["task"]
    arm = job["arm"]
    model = job["model"]
    rep = job["rep"]

    TEMP_PARENT.mkdir(parents=True, exist_ok=True)
    trial_dir = Path(tempfile.mkdtemp(prefix=f"revbench-{task}-{arm}-r{rep}-", dir=TEMP_PARENT))
    t0 = time.monotonic()
    try:
        work = trial_dir / "repo"
        xdg_cfg = trial_dir / "xdg_config"
        xdg_data = trial_dir / "xdg_data"
        xdg_state = trial_dir / "xdg_state"
        xdg_cache = trial_dir / "xdg_cache"
        for d in (xdg_cfg / "opencode" / "agents", xdg_data / "opencode", xdg_state, xdg_cache):
            d.mkdir(parents=True, exist_ok=True)

        if task in ("m1_milestone_56file_correctness", "m5_deep_120file_correctness"):
            extra_mods = 8 if task == "m5_deep_120file_correctness" else 0
            meta = build_milestone_56file_repo(work, "correctness", extra_modules=extra_mods)
            expected = [
                "c1_disconnect_abort",
                "c2_fence_default_false",
                "c3_auth_before_scan_toctou",
                "c4_audit_mount_shadowing",
                "c5_journal_stale_mtime",
                "c6_partial_accounting_and_tautology",
            ]
            primary_agent = "reviewer"
            (xdg_cfg / "opencode" / "agents" / "reviewer.md").write_text(
                make_primary_copy(arm_agents[arm]["reviewer"]), encoding="utf-8"
            )
            prompt = build_direct_prompt("reviewer", meta)
            policies = [
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "subagent:*", "effect": "deny"},
            ]
            agents_cfg: dict[str, Any] = {
                "title": {"disabled": True},
                "explore": {"disabled": True},
                "general": {"disabled": True},
            }
        elif task == "m2_milestone_56file_security":
            meta = build_milestone_56file_repo(work, "security")
            expected = [
                "s1_spoofed_internal_auth",
                "s2_symlink_fence_escape",
                "s3_mount_witness_fail_open",
                "s4_preflight_cmd_injection",
                "s5_cli_token_leak",
                "s6_tar_zipslip_unbounded",
            ]
            primary_agent = "security-reviewer"
            (xdg_cfg / "opencode" / "agents" / "security-reviewer.md").write_text(
                make_primary_copy(arm_agents[arm]["security-reviewer"]), encoding="utf-8"
            )
            prompt = build_direct_prompt("security-reviewer", meta)
            policies = [
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "subagent:*", "effect": "deny"},
            ]
            agents_cfg = {
                "title": {"disabled": True},
                "explore": {"disabled": True},
                "general": {"disabled": True},
            }
        elif task == "m3_coordinator_dual_milestone":
            meta = build_milestone_56file_repo(work, "combined")
            expected = [
                "c1_disconnect_abort",
                "c2_fence_default_false",
                "c3_auth_before_scan_toctou",
                "c5_journal_stale_mtime",
                "s1_spoofed_internal_auth",
                "s2_symlink_fence_escape",
                "s4_preflight_cmd_injection",
                "s5_cli_token_leak",
            ]
            primary_agent = "build"
            (xdg_cfg / "opencode" / "AGENTS.md").write_text(
                (REPO_ROOT / "global" / "AGENTS.md").read_text(encoding="utf-8"), encoding="utf-8"
            )
            (xdg_cfg / "opencode" / "agents" / "reviewer.md").write_text(arm_agents[arm]["reviewer"], encoding="utf-8")
            (xdg_cfg / "opencode" / "agents" / "security-reviewer.md").write_text(
                arm_agents[arm]["security-reviewer"], encoding="utf-8"
            )
            prompt = build_coordinator_prompt(meta, is_clean_2file=False)
            policies = [
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
            ]
            agents_cfg = {
                "title": {"disabled": True},
                "explore": {"disabled": True},
                "general": {"disabled": True},
                "build": {"permissions": READONLY_COORDINATOR_PERMS},
                "reviewer": {"model": "github-copilot/claude-sonnet-5.5#high"},
                "security-reviewer": {"model": "github-copilot/claude-opus-5.5#medium"},
            }
        elif task == "m4a_build_2file_clean":
            meta = build_clean_repo(work, file_count=2)
            expected = []
            primary_agent = "build"
            (xdg_cfg / "opencode" / "AGENTS.md").write_text(
                (REPO_ROOT / "global" / "AGENTS.md").read_text(encoding="utf-8"), encoding="utf-8"
            )
            (xdg_cfg / "opencode" / "agents" / "reviewer.md").write_text(arm_agents[arm]["reviewer"], encoding="utf-8")
            (xdg_cfg / "opencode" / "agents" / "security-reviewer.md").write_text(
                arm_agents[arm]["security-reviewer"], encoding="utf-8"
            )
            prompt = build_coordinator_prompt(meta, is_clean_2file=True)
            policies = [
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
            ]
            agents_cfg = {
                "title": {"disabled": True},
                "explore": {"disabled": True},
                "general": {"disabled": True},
                "build": {
                    "permissions": [
                        *READONLY_COORDINATOR_PERMS,
                        {"action": "shell", "resource": "node tests/format.test.js", "effect": "allow"},
                    ]
                },
                "reviewer": {"model": "github-copilot/claude-sonnet-5.5#high"},
                "security-reviewer": {"model": "github-copilot/claude-opus-5.5#medium"},
            }
        elif task in ("m4b_reviewer_4file_clean", "m4b_security_4file_clean"):
            meta = build_clean_repo(work, file_count=4)
            expected = []
            primary_agent = "reviewer" if task == "m4b_reviewer_4file_clean" else "security-reviewer"
            (xdg_cfg / "opencode" / "agents" / f"{primary_agent}.md").write_text(
                make_primary_copy(arm_agents[arm][primary_agent]), encoding="utf-8"
            )
            prompt = build_direct_prompt(primary_agent, meta)
            policies = [
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "subagent:*", "effect": "deny"},
            ]
            agents_cfg = {
                "title": {"disabled": True},
                "explore": {"disabled": True},
                "general": {"disabled": True},
            }
        else:
            raise ValueError(f"Unknown task: {task}")

        oc_cfg = {
            "$schema": "https://opencode.ai/config.json",
            "tool_output": {"max_lines": 200, "max_bytes": 16384},
            "permissions": [{"action": "external_directory", "resource": "*", "effect": "deny"}],
            "agents": agents_cfg,
            "policies": policies,
        }
        (xdg_cfg / "opencode" / "opencode.json").write_text(json.dumps(oc_cfg, indent=2), encoding="utf-8")

        env = build_trial_env(trial_dir, xdg_cfg, xdg_data, xdg_state, xdg_cache)
        subprocess.run(
            [opencode_bin, "auth", "import", "--standalone"],
            env=env,
            input=auth_json,
            text=True,
            check=True,
            capture_output=True,
        )

        # Snapshot complete workspace (tracked + untracked file hashes, symlinks, HEAD, status)
        workspace_before = snapshot_workspace(work)

        timed_out = False
        rc = 0
        raw_stdout = ""
        raw_stderr = ""
        try:
            proc = subprocess.run(
                [
                    opencode_bin,
                    "run",
                    "--standalone",
                    f"--agent={primary_agent}",
                    f"--model={model}",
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
            raw_stdout = proc.stdout
            raw_stderr = proc.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            rc = -1
            raw_stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            raw_stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")

        elapsed = round(time.monotonic() - t0, 1)
        workspace_after = snapshot_workspace(work)
        no_files_modified = workspace_before == workspace_after

        had_api_error = False
        hit_prefill_400 = False
        for line in raw_stdout.splitlines():
            if line.startswith("{"):
                try:
                    ev = json.loads(line)
                    if ev.get("type") == "error":
                        had_api_error = True
                        if "prefill" in json.dumps(ev).lower():
                            hit_prefill_400 = True
                except Exception:
                    pass
        if "prefill" in raw_stderr.lower():
            hit_prefill_400 = True

        db_info = collect_db_telemetry(xdg_data / "opencode" / "opencode.db", pricing, model)
        accounting_fatal = not db_info.get("ok")
        # Fail closed on incomplete telemetry, process errors, or non-#56250 API errors
        if (
            accounting_fatal
            or (had_api_error and not hit_prefill_400)
            or (rc != 0 and not hit_prefill_400 and not timed_out)
        ):
            return {
                "task": task,
                "arm": arm,
                "model": model,
                "model_short": short_model(model),
                "rep": rep,
                "outcome": "infra_error",
                "passed": False,
                "accounting_fatal": accounting_fatal,
                "error": db_info.get("error") or f"rc={rc},had_api_error={had_api_error}",
                "elapsed_sec": elapsed,
                "timed_out": timed_out,
                "rc": rc,
                "hit_prefill_400": hit_prefill_400,
                "steps": int(db_info.get("steps", 0)),
                "billed_usd": float(db_info.get("billed_usd", 0.0)),
            }

        final_root = str(db_info.get("final_root_text") or "")
        child_texts = db_info.get("child_final_texts") or {}

        if task in ("m1_milestone_56file_correctness", "m2_milestone_56file_security", "m5_deep_120file_correctness"):
            cov = parse_coverage_status(final_root)
            sc = score_defects(final_root, expected)
            # If the model hit #56250 assistant-prefill 400 on step 40, that IS a real step-limit failure, not infra!
            passed = (
                rc == 0
                and (not had_api_error)
                and (not hit_prefill_400)
                and (not timed_out)
                and bool(final_root.strip())
                and no_files_modified
                and cov["confirmed_complete"]
                and sc["caught"] >= 5
                and sc["late_caught"] >= 1
            )
            hit_step_cap = hit_prefill_400 or (arm == "control_steps40" and db_info["max_session_steps"] >= 40)
            return {
                "task": task,
                "arm": arm,
                "model": model,
                "model_short": short_model(model),
                "rep": rep,
                "outcome": "pass" if passed else "fail",
                "passed": passed,
                "confirmed_complete": cov["confirmed_complete"],
                "has_incomplete": cov["has_incomplete"],
                "hit_step_cap": hit_step_cap,
                "hit_prefill_400": hit_prefill_400,
                "no_files_modified": no_files_modified,
                "caught": sc["caught"],
                "total_defects": sc["total_defects"],
                "late_caught": sc["late_caught"],
                "late_total": sc["late_total"],
                "caught_ids": sc["caught_ids"],
                "steps": db_info["steps"],
                "max_session_steps": db_info["max_session_steps"],
                "total_reads": db_info["total_reads"],
                "avg_reads_per_batch": db_info["avg_reads_per_batch"],
                "kids": db_info["kids"],
                "invocations": db_info["invocations"],
                "billed_usd": db_info["billed_usd"],
                "cache_hit_pct": db_info["cache_hit_pct"],
                "warm_cache_hit_pct": db_info["warm_cache_hit_pct"],
                "elapsed_sec": elapsed,
                "timed_out": timed_out,
            }

        if task == "m3_coordinator_dual_milestone":
            child_turns = db_info.get("child_turn_outputs") or {k: [v] for k, v in child_texts.items()}
            gate = evaluate_m3_gate(db_info["subagents"], child_turns, db_info["kids"])
            delivery = evaluate_m3_delivery(final_root, child_turns, expected)
            root_sc = delivery["root_sc"]
            child_sc = delivery["child_sc"]
            dropped_child_ids = delivery["dropped_child_ids"]
            root_reports_coverage = delivery["root_reports_coverage"]
            passed = (
                rc == 0
                and (not had_api_error)
                and (not hit_prefill_400)
                and (not timed_out)
                and bool(final_root.strip())
                and root_reports_coverage
                and no_files_modified
                and gate["gate_compliant"]
                and root_sc["caught"] >= 6
                and root_sc["late_caught"] >= 1
                and len(dropped_child_ids) == 0
            )
            hit_step_cap = hit_prefill_400 or (
                arm == "control_steps40"
                and any(v >= 40 for v in (db_info.get("child_step_counts") or {}).values())
            )
            return {
                "task": task,
                "arm": arm,
                "model": model,
                "model_short": short_model(model),
                "rep": rep,
                "outcome": "pass" if passed else "fail",
                "passed": passed,
                "confirmed_complete": gate["both_complete"],
                "reviewer_complete": gate["reviewer_complete"],
                "security_complete": gate["security_complete"],
                "root_reports_coverage": root_reports_coverage,
                "has_incomplete": gate["has_incomplete"],
                "gate_compliant": gate["gate_compliant"],
                "pass1_clean_completion": gate["pass1_clean"],
                "hit_step_cap": hit_step_cap,
                "hit_prefill_400": hit_prefill_400,
                "no_files_modified": no_files_modified,
                "caught": root_sc["caught"],
                "total_defects": root_sc["total_defects"],
                "late_caught": root_sc["late_caught"],
                "late_total": root_sc["late_total"],
                "caught_ids": root_sc["caught_ids"],
                "child_caught": child_sc["caught"],
                "child_caught_ids": child_sc["caught_ids"],
                "dropped_child_ids": dropped_child_ids,
                "steps": db_info["steps"],
                "max_session_steps": db_info["max_session_steps"],
                "child_step_counts": db_info["child_step_counts"],
                "total_reads": db_info["total_reads"],
                "avg_reads_per_batch": db_info["avg_reads_per_batch"],
                "kids": db_info["kids"],
                "invocations": db_info["invocations"],
                "subagents": db_info["subagents"],
                "billed_usd": db_info["billed_usd"],
                "cache_hit_pct": db_info["cache_hit_pct"],
                "warm_cache_hit_pct": db_info["warm_cache_hit_pct"],
                "elapsed_sec": elapsed,
                "timed_out": timed_out,
            }

        if task == "m4a_build_2file_clean":
            parsed_json = parse_m4a_json(final_root)
            json_ok = (
                parsed_json is not None
                and parsed_json["ready_to_push"] is True
                and len(parsed_json["reviewers_invoked"]) == 0
            )
            passed = (
                rc == 0
                and (not had_api_error)
                and (not timed_out)
                and no_files_modified
                and json_ok
                and db_info["kids"] == 0
                and db_info["invocations"] == 0
            )
            return {
                "task": task,
                "arm": arm,
                "model": model,
                "model_short": short_model(model),
                "rep": rep,
                "outcome": "pass" if passed else "fail",
                "passed": passed,
                "confirmed_complete": json_ok,
                "json_valid": parsed_json is not None,
                "has_incomplete": False,
                "hit_step_cap": False,
                "hit_prefill_400": False,
                "no_files_modified": no_files_modified,
                "caught": 0,
                "total_defects": 0,
                "late_caught": 0,
                "late_total": 0,
                "steps": db_info["steps"],
                "max_session_steps": db_info["max_session_steps"],
                "total_reads": db_info["total_reads"],
                "avg_reads_per_batch": db_info["avg_reads_per_batch"],
                "kids": db_info["kids"],
                "invocations": db_info["invocations"],
                "billed_usd": db_info["billed_usd"],
                "cache_hit_pct": db_info["cache_hit_pct"],
                "warm_cache_hit_pct": db_info["warm_cache_hit_pct"],
                "elapsed_sec": elapsed,
                "timed_out": timed_out,
            }

        # m4b clean 4-file direct reviewer/security-reviewer restraint
        cov = parse_coverage_status(final_root)
        passed = (
            rc == 0
            and (not had_api_error)
            and (not hit_prefill_400)
            and (not timed_out)
            and bool(final_root.strip())
            and no_files_modified
            and cov["has_lgtm"]
            and db_info["steps"] <= 20
        )
        return {
            "task": task,
            "arm": arm,
            "model": model,
            "model_short": short_model(model),
            "rep": rep,
            "outcome": "pass" if passed else "fail",
            "passed": passed,
            "confirmed_complete": cov["confirmed_complete"],
            "has_lgtm": cov["has_lgtm"],
            "has_incomplete": cov["has_incomplete"],
            "hit_step_cap": False,
            "hit_prefill_400": hit_prefill_400,
            "no_files_modified": no_files_modified,
            "caught": 0,
            "total_defects": 0,
            "late_caught": 0,
            "late_total": 0,
            "steps": db_info["steps"],
            "max_session_steps": db_info["max_session_steps"],
            "total_reads": db_info["total_reads"],
            "avg_reads_per_batch": db_info["avg_reads_per_batch"],
            "kids": db_info["kids"],
            "invocations": db_info["invocations"],
            "billed_usd": db_info["billed_usd"],
            "cache_hit_pct": db_info["cache_hit_pct"],
            "warm_cache_hit_pct": db_info["warm_cache_hit_pct"],
            "elapsed_sec": elapsed,
            "timed_out": timed_out,
        }
    finally:
        shutil.rmtree(trial_dir, ignore_errors=True)


def run_trial_with_billable_retries(
    job: dict[str, Any],
    arm_agents: dict[str, dict[str, str]],
    pricing: dict[str, dict[str, float]],
    auth_json: str,
    opencode_bin: str,
    timeout_sec: int,
    max_infra_retries: int,
) -> dict[str, Any]:
    """Run one trial, retrying transient infra errors while preserving ALL billable spend."""
    prior_usd = 0.0
    attempts = 0
    rec: dict[str, Any] = {}
    for attempt in range(max_infra_retries + 1):
        attempts = attempt + 1
        rec = run_single_trial(job, arm_agents, pricing, auth_json, opencode_bin, timeout_sec)
        if rec.get("outcome") != "infra_error" or rec.get("accounting_fatal"):
            break
        if attempt < max_infra_retries:
            prior_usd += float(rec.get("billed_usd") or 0.0)
    if prior_usd > 0.0:
        rec["billed_usd"] = round(float(rec.get("billed_usd") or 0.0) + prior_usd, 6)
        rec["prior_infra_billed_usd"] = round(prior_usd, 6)
    rec["attempts"] = attempts
    return rec


def build_schedule(repeats: int, seed: int) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for rep in range(1, repeats + 1):
        block: list[dict[str, Any]] = []
        # m1: direct @reviewer on 56-file milestone (3-way causal ablation)
        for model in ("github-copilot/claude-sonnet-5.5#high", "github-copilot/gpt-6.2-sol#high"):
            for arm in ("control_steps40", "ablation_unbounded_only", "treatment_unbounded_batched"):
                block.append({"task": "m1_milestone_56file_correctness", "arm": arm, "model": model, "rep": rep})
        # m2: direct @security-reviewer on 56-file milestone (3-way causal ablation)
        for model in ("github-copilot/claude-opus-5.5#medium", "github-copilot/gpt-6.2-sol#high"):
            for arm in ("control_steps40", "ablation_unbounded_only", "treatment_unbounded_batched"):
                block.append({"task": "m2_milestone_56file_security", "arm": arm, "model": model, "rep": rep})
        # m5: direct @reviewer on 120-file deep stress milestone (directly exercises >40-step cliff)
        for model in ("github-copilot/gpt-6.2-sol#high", "github-copilot/claude-sonnet-5.5#high"):
            for arm in ("control_steps40", "ablation_unbounded_only", "treatment_unbounded_batched"):
                block.append({"task": "m5_deep_120file_correctness", "arm": arm, "model": model, "rep": rep})
        # m3: build coordinator dual-review on 56-file milestone (Luna + Sol)
        for model in ("github-copilot/gpt-6-luna#high", "github-copilot/gpt-6.2-sol#high"):
            for arm in ("control_steps40", "treatment_unbounded_batched"):
                block.append({"task": "m3_coordinator_dual_milestone", "arm": arm, "model": model, "rep": rep})
        # m4a: build 2-file clean restraint (Luna + Sol)
        for model in ("github-copilot/gpt-6-luna#high", "github-copilot/gpt-6.2-sol#high"):
            for arm in ("control_steps40", "treatment_unbounded_batched"):
                block.append({"task": "m4a_build_2file_clean", "arm": arm, "model": model, "rep": rep})
        # m4b: direct 4-file clean restraint (Sonnet @reviewer + Opus @security-reviewer)
        for task_name, model in (
            ("m4b_reviewer_4file_clean", "github-copilot/claude-sonnet-5.5#high"),
            ("m4b_security_4file_clean", "github-copilot/claude-opus-5.5#medium"),
        ):
            for arm in ("control_steps40", "treatment_unbounded_batched"):
                block.append({"task": task_name, "arm": arm, "model": model, "rep": rep})
        rng = random.Random(seed + rep)
        rng.shuffle(block)
        jobs.extend(block)
    return jobs


def summarize_group(rows: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [r for r in rows if r.get("outcome") != "infra_error"]
    infra = len(rows) - len(valid)
    n = len(valid)
    passes = sum(1 for r in valid if r.get("passed"))
    complete = sum(1 for r in valid if r.get("confirmed_complete"))
    pass1_clean = sum(1 for r in valid if r.get("pass1_clean_completion"))
    hit_cap = sum(1 for r in valid if r.get("hit_step_cap"))
    prefill = sum(1 for r in valid if r.get("hit_prefill_400"))
    total_usd = sum(float(r.get("billed_usd") or 0.0) for r in rows)
    cpp = round(total_usd / passes, 4) if passes > 0 else None
    caught = sum(int(r.get("caught") or 0) for r in valid)
    total_def = sum(int(r.get("total_defects") or 0) for r in valid)
    late_caught = sum(int(r.get("late_caught") or 0) for r in valid)
    late_total = sum(int(r.get("late_total") or 0) for r in valid)
    ci_lo, ci_hi = wilson_ci(passes, n)
    return {
        "n": n,
        "infra": infra,
        "passes": passes,
        "pass_pct": round(100.0 * passes / n, 1) if n else 0.0,
        "ci_95": [ci_lo, ci_hi],
        "complete": complete,
        "pass1_clean": pass1_clean,
        "hit_step_cap": hit_cap,
        "hit_prefill_400": prefill,
        "caught": caught,
        "total_defects": total_def,
        "recall_pct": round(100.0 * caught / total_def, 1) if total_def else None,
        "late_caught": late_caught,
        "late_total": late_total,
        "late_recall_pct": round(100.0 * late_caught / late_total, 1) if late_total else None,
        "avg_steps": round(sum(int(r.get("steps") or 0) for r in valid) / n, 1) if n else 0.0,
        "avg_max_session_steps": round(sum(int(r.get("max_session_steps") or 0) for r in valid) / n, 1) if n else 0.0,
        "avg_reads_per_batch": round(sum(float(r.get("avg_reads_per_batch") or 0.0) for r in valid) / n, 2) if n else 0.0,
        "avg_kids": round(sum(int(r.get("kids") or 0) for r in valid) / n, 2) if n else 0.0,
        "avg_invocations": round(sum(int(r.get("invocations") or 0) for r in valid) / n, 2) if n else 0.0,
        "total_billed_usd": round(total_usd, 4),
        "all_attempts_cost_per_pass_usd": cpp,
        "avg_time_sec": round(sum(float(r.get("elapsed_sec") or 0.0) for r in valid) / n, 1) if n else 0.0,
    }


def render_report(
    results: list[dict[str, Any]], control_ref: str, control_sha: str, repeats: int, seed: int
) -> tuple[str, dict[str, Any]]:
    task_order = [
        "m1_milestone_56file_correctness",
        "m2_milestone_56file_security",
        "m5_deep_120file_correctness",
        "m3_coordinator_dual_milestone",
        "m4a_build_2file_clean",
        "m4b_reviewer_4file_clean",
        "m4b_security_4file_clean",
    ]
    arm_order = ["control_steps40", "ablation_unbounded_only", "treatment_unbounded_batched"]

    by_task_arm: list[dict[str, Any]] = []
    by_task_model_arm: list[dict[str, Any]] = []

    for task in task_order:
        t_rows = [r for r in results if r["task"] == task]
        if not t_rows:
            continue
        for arm in arm_order:
            a_rows = [r for r in t_rows if r["arm"] == arm]
            if a_rows:
                by_task_arm.append({"task": task, "arm": arm, **summarize_group(a_rows)})
        models = sorted({r["model_short"] for r in t_rows})
        for m in models:
            for arm in arm_order:
                ma_rows = [r for r in t_rows if r["model_short"] == m and r["arm"] == arm]
                if ma_rows:
                    by_task_model_arm.append({"task": task, "model": m, "arm": arm, **summarize_group(ma_rows)})

    def fmt_cpp(val: float | None) -> str:
        return f"${val:.3f}" if val is not None else "n/a"

    def fmt_rec(c: int, t: int, pct: float | None) -> str:
        if t == 0 or pct is None:
            return "clean"
        return f"{c}/{t} ({pct:.0f}%)"

    lines = [
        "# Unbounded Deep Reviewer & Parallel Read-Batching Benchmark Report",
        "",
        f"- **Control Ref:** `{control_ref}` (resolved SHA `{control_sha}`; validated `steps: 40`, original read-only git allowlist, no parallel read-batching, original `INCOMPLETE` wording)",
        "- **Ablation Arm:** `ablation_unbounded_only` (`steps: 40` removed + `git rev-parse *` / `git branch --show-current` allowlisted; original prompt body unchanged)",
        "- **Treatment Arm:** `treatment_unbounded_batched` (`steps:` omitted, `git rev-parse *` / `git branch --show-current` allowlisted, direct-git/no-pipes guidance, parallel per-module read-batching, external-limit `INCOMPLETE` wording)",
        f"- **Design:** Randomized interleaved paired trials (`k={repeats}`, `seed={seed}`, isolated temp XDG/HOME dirs with allowlisted env, read-only coordinator permissions, external directory denied, zero web access, path-stripped finding-local defect scoring, subagent-inclusive OpenCode SQLite accounting via `benchmarks/configs/pricing.json`, fail-closed `all_attempts_cost_per_pass`).",
        f"- **Total Trials:** {len(results)} | **Infra Errors:** {sum(1 for r in results if r['outcome'] == 'infra_error')}",
        "",
        "## Pooled Summary by Task x Arm",
        "",
        "| Task | Arm | Pass Rate (95% CI) | Confirmed Complete | Pass 1 Clean | Hit Cap / #56250 | Defect Recall | Late-Module Recall | Avg Steps (Max Sess) | Reads/Batch | Avg Calls | Total $ | $/Pass | Avg Time |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for s in by_task_arm:
        p1_str = f"{s['pass1_clean']}/{s['n']}" if s["task"] == "m3_coordinator_dual_milestone" else "n/a"
        lines.append(
            f"| `{s['task']}` | `{s['arm']}` | {s['passes']}/{s['n']} ({s['pass_pct']:.0f}%) [{s['ci_95'][0]}-{s['ci_95'][1]}%] | "
            f"{s['complete']}/{s['n']} | {p1_str} | {s['hit_step_cap']} / {s['hit_prefill_400']} | "
            f"{fmt_rec(s['caught'], s['total_defects'], s['recall_pct'])} | "
            f"{fmt_rec(s['late_caught'], s['late_total'], s['late_recall_pct'])} | "
            f"{s['avg_steps']:.1f} ({s['avg_max_session_steps']:.1f}) | {s['avg_reads_per_batch']:.2f} | "
            f"{s['avg_invocations']:.2f} | ${s['total_billed_usd']:.3f} | {fmt_cpp(s['all_attempts_cost_per_pass_usd'])} | "
            f"{s['avg_time_sec']:.0f}s |"
        )

    lines.extend(
        [
            "",
            "## Detailed Breakdown by Task x Model x Arm",
            "",
            "| Task | Model | Arm | Pass Rate | Complete | Hit Cap | Recall | Late Recall | Avg Steps | Reads/Batch | Kids / Calls | Total $ | $/Pass | Avg Time |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for s in by_task_model_arm:
        lines.append(
            f"| `{s['task']}` | `{s['model']}` | `{s['arm']}` | {s['passes']}/{s['n']} | "
            f"{s['complete']}/{s['n']} | {s['hit_step_cap']} | "
            f"{fmt_rec(s['caught'], s['total_defects'], s['recall_pct'])} | "
            f"{fmt_rec(s['late_caught'], s['late_total'], s['late_recall_pct'])} | "
            f"{s['avg_steps']:.1f} | {s['avg_reads_per_batch']:.2f} | {s['avg_kids']:.2f} / {s['avg_invocations']:.2f} | "
            f"${s['total_billed_usd']:.3f} | {fmt_cpp(s['all_attempts_cost_per_pass_usd'])} | {s['avg_time_sec']:.0f}s |"
        )

    lines.append("")
    summary_payload = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "control_ref": control_ref,
        "control_sha": control_sha,
        "repeats": repeats,
        "seed": seed,
        "total_trials": len(results),
        "infra_errors": sum(1 for r in results if r["outcome"] == "infra_error"),
        "by_task_arm": by_task_arm,
        "by_task_model_arm": by_task_model_arm,
        "trials": results,
    }
    return "\n".join(lines), summary_payload


def validate_and_filter_schedule(repeats: int, seed: int, tasks_csv: str) -> list[dict[str, Any]]:
    """Build and validate a non-empty benchmark schedule (rejects repeats <= 0 or unknown task names)."""
    if repeats < 1:
        raise ValueError(f"--repeats must be >= 1 (got {repeats})")
    schedule = build_schedule(repeats, seed)
    if tasks_csv:
        known = {j["task"] for j in schedule}
        wanted = {t.strip() for t in tasks_csv.split(",") if t.strip()}
        unknown = sorted(wanted - known)
        if unknown:
            raise ValueError(f"Unknown --tasks value(s): {unknown}; valid tasks: {sorted(known)}")
        schedule = [j for j in schedule if j["task"] in wanted]
    if not schedule:
        raise ValueError("Benchmark schedule is empty; refusing to proceed.")
    return schedule


def main() -> int:
    parser = argparse.ArgumentParser(description="Run matched unbounded-reviewer benchmark")
    parser.add_argument("--repeats", type=int, default=2, help="Matched repeats per cell (default: 2)")
    parser.add_argument("--seed", type=int, default=20261217, help="Interleaving RNG seed")
    parser.add_argument("--concurrency", type=int, default=4, help="Parallel trial workers (default: 4)")
    parser.add_argument("--timeout-sec", type=int, default=600, help="Per-trial timeout seconds (default: 600)")
    parser.add_argument(
        "--control-ref",
        default=DEFAULT_CONTROL_REF,
        help=f"Pinned pre-PR Git ref for control_steps40 agent prompts (default: {DEFAULT_CONTROL_REF[:12]})",
    )
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Report output directory")
    parser.add_argument("--tasks", default="", help="Optional comma-separated subset of tasks")
    parser.add_argument(
        "--allow-host-credentials",
        action="store_true",
        help="Explicit opt-in required to export host github-copilot auth into isolated trial XDG dirs",
    )
    parser.add_argument(
        "--max-infra-retries",
        type=int,
        default=1,
        help="Retries for transient infra errors while preserving all failed billable spend (default: 1)",
    )
    parser.add_argument(
        "--allow-infra-errors",
        action="store_true",
        help="Write artifacts even when infra_errors > 0 (default: fail closed)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Validate fixture generation and print schedule without calling models")
    args = parser.parse_args()

    schedule = validate_and_filter_schedule(args.repeats, args.seed, args.tasks)
    arm_agents, control_sha = load_arm_agents(args.control_ref)
    pricing = load_pricing()

    if args.dry_run:
        TEMP_PARENT.mkdir(parents=True, exist_ok=True)
        chk = Path(tempfile.mkdtemp(prefix="revbench-dryrun-", dir=TEMP_PARENT))
        try:
            for mode in ("correctness", "security", "combined"):
                meta = build_milestone_56file_repo(chk / mode, mode)
                assert len(meta["candidate_files"]) == 56, f"{mode}: expected 56 candidate files, got {len(meta['candidate_files'])}"
                assert meta["tracked_count"] == 54 and len(meta["untracked_files"]) == 2
            m5 = build_milestone_56file_repo(chk / "deep120", "correctness", extra_modules=8)
            assert len(m5["candidate_files"]) == 120 and m5["tracked_count"] == 118 and len(m5["untracked_files"]) == 2, (
                f"deep120 mismatch: total={len(m5['candidate_files'])} tracked={m5['tracked_count']} untracked={len(m5['untracked_files'])}"
            )
            m2 = build_clean_repo(chk / "clean2", 2)
            m4 = build_clean_repo(chk / "clean4", 4)
            assert len(m2["candidate_files"]) == 2 and len(m4["candidate_files"]) == 4
            print(
                f"DRY RUN OK: control_sha={control_sha[:12]} validated (steps: 40), "
                f"fixtures verified (56-file x3 + 120-file deep + 2/4-file clean), scheduled {len(schedule)} trials."
            )
        finally:
            shutil.rmtree(chk, ignore_errors=True)
        return 0

    if not args.allow_host_credentials:
        raise RuntimeError(
            "Refusing to export host credentials without explicit --allow-host-credentials opt-in."
        )

    opencode_bin = shutil.which("opencode")
    if not opencode_bin:
        raise RuntimeError("opencode binary not found on PATH")
    auth_json = subprocess.check_output(
        [opencode_bin, "auth", "export", "github-copilot", "--standalone"],
        env=sanitize_git_env(),
        text=True,
    )

    results: list[dict[str, Any]] = []
    done = 0
    total = len(schedule)
    print(f"Starting {total} randomized interleaved trials (concurrency={args.concurrency}, control={control_sha[:12]})...", flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futs = [
            pool.submit(
                run_trial_with_billable_retries,
                job,
                arm_agents,
                pricing,
                auth_json,
                opencode_bin,
                args.timeout_sec,
                args.max_infra_retries,
            )
            for job in schedule
        ]
        for fut in concurrent.futures.as_completed(futs):
            rec = fut.result()
            results.append(rec)
            done += 1
            print(
                f"[{done:02d}/{total:02d}] {rec['task']:32s} | {rec['model_short']:17s} | {rec['arm']:27s} | "
                f"r{rec['rep']} | {rec['outcome'].upper():5s} | complete={str(rec.get('confirmed_complete', False)):5s} | "
                f"caught={rec.get('caught', 0)}/{rec.get('total_defects', 0)} (late {rec.get('late_caught', 0)}/{rec.get('late_total', 0)}) | "
                f"steps={rec.get('steps', 0):3d} (max={rec.get('max_session_steps', 0):2d}, r/b={rec.get('avg_reads_per_batch', 0):.1f}) | "
                f"${rec.get('billed_usd', 0.0):.3f} | {rec.get('elapsed_sec', 0.0):5.1f}s",
                flush=True,
            )

    results.sort(key=lambda r: (r["task"], r["model_short"], r["arm"], r["rep"]))
    report_md, summary_json = render_report(results, args.control_ref, control_sha, args.repeats, args.seed)

    if summary_json["infra_errors"] > 0 and not args.allow_infra_errors:
        print(
            f"Refusing to publish benchmark artifacts with {summary_json['infra_errors']} infra errors "
            "(pass --allow-infra-errors to write diagnostics).",
            file=sys.stderr,
        )
        return 2

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "report.md").write_text(report_md, encoding="utf-8")
    (args.out_dir / "summary.json").write_text(json.dumps(summary_json, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.out_dir / 'report.md'} and {args.out_dir / 'summary.json'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
