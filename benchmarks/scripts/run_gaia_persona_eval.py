#!/usr/bin/env python3
"""Randomized interleaved paired benchmark evaluating Gaia's 7 reviewer personas.

Compares 4 arms across 3 models (claude-sonnet-5.5#high, gpt-6.2-sol#high, gpt-6-luna#high):
  - arm_a_regular:     Adapted regular @reviewer baseline (7 personas stripped from worktree)
  - arm_b_7personas:   Single-pass 7-persona review (docs/agent/review-planning-guide.md)
  - arm_c_flat_checks: Flat persona-free Gaia contract checklist ablation
  - arm_d_7subagents:  Council prompted to delegate to 7 parallel read-only persona subagents

Track 1: 10 frozen Gaia PR diffs (8 multi-persona defect diffs = 41 blocking defects + 2 clean FP controls).
Track 2: End-to-end Review -> Fix -> Held-Out Gaia Jest + Behavioral UI/Contract Verification on g1-g3.

Security & hygiene guarantees:
  - Always requires Docker sandboxing (no host execution or host verification fallback). Preflight
    verifies a digest-pinned image containing git, node, and python3 plus --network=none isolation.
  - Default auth_mode is 'scoped_env' requiring an HTTPS upstream URL (--scoped-base-url); host
    credential export requires explicit --allow-host-credentials opt-in + workspace plugin checks.
  - Agent containers run unprivileged with --network=none, explicit subdirectory mounts (cfg:ro,
    never parent tmp), --cap-drop=ALL, and --security-opt=no-new-privileges. Model API traffic
    crosses a bounded host-side Unix-socket ProviderEgressBroker that connects strictly to vetted
    global IPs (with TLS SNI + hostname cert checks), rejects all other targets with HTTP 403,
    enforces handler deadlines/concurrency limits, and injects scoped_env API keys strictly on
    the host.
  - Container teardown is verified via a successful Docker daemon query before reading artifacts
    or cleaning mounts; unconfirmed teardown skips artifact handling/cleanup and marks infra_error.
  - Telemetry extraction runs inside an isolated --network=none collector container mounting ONLY
    a host-controlled read-only staging copy of verified bounded non-symlink DB files (verified
    against the original data-dir inode). Collector failures propagate as infra_error.
  - Track 2 scope auditing streams bounded SHA-256 hashes over a host-trusted non-symlink file
    inventory (rejecting unexpected paths and oversized artifacts before reading them, without
    trusting .git), validates a pinned dependency snapshot before model calls, and verifies
    zero-blocker approve reviews against the unchanged PR head without launching the author.
  - Review files are keyed by input fingerprint with SHA-256 digest verification; new runs default
    --out-dir into gitignored benchmarks/raw-runs/ and reject symlinked paths on all output roots.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import http.client
import ipaddress
import json
import os
import random
import re
import select
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from scripts.analyze import wilson_ci  # noqa: E402
from scripts.fetch_runtime_cache import PINNED_ARTIFACTS, verify_sha512  # noqa: E402
from scripts.score_gaia_review import (  # noqa: E402
    BLOCKING_SEVERITIES,
    REQUIRED_FINDING_FIELDS,
    extract_review_json,
    score_review,
)

GAIA_REPO = Path.home() / "workspace" / "gaia-terrarium-tracker"
TASKS_DIR = BENCH_ROOT / "tasks" / "gaia-personas"
CONFIGS_DIR = BENCH_ROOT / "configs" / "gaia-personas"
PRICING_PATH = BENCH_ROOT / "configs" / "pricing.json"
GT_PATH = TASKS_DIR / "ground_truth.json"
RAW_RUNS_ROOT = BENCH_ROOT / "raw-runs"
DEFAULT_OUT_DIR = RAW_RUNS_ROOT / "gaia-persona-latest"
OPENCODE_TARBALL_NAME = "opencode-cli-linux-x64-2.5.1.tgz"
# Digest-pinned Debian Bookworm node:22 image verified to contain git, node, and python3.
DEFAULT_DOCKER_IMAGE = (
    "node@sha256:a9d1a8d55c021ed343f07bf360b214da01a663c00e1ea1ab925e64b296611a31"
)
MAX_REVIEW_FORWARD_CHARS = 18000
MAX_ARTIFACT_BYTES = 4 * 1024 * 1024  # 4 MiB per regular worktree/review file
MAX_DB_STAGE_BYTES = 128 * 1024 * 1024  # 128 MiB cap for staged SQLite telemetry DB
MAX_BROKER_CONCURRENT = 16
BROKER_HANDLER_DEADLINE_SEC = 180.0
RUNNER_PROVENANCE_VERSION = "v5-hardened-strict-sandbox"

ALLOWED_COPILOT_HOSTS = frozenset(
    {
        "api.githubcopilot.com",
        "api.individual.githubcopilot.com",
        "api.business.githubcopilot.com",
        "api.enterprise.githubcopilot.com",
        "github.com",
        "api.github.com",
    }
)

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

# ES module (.mjs) loopback bridge inside the --network=none agent container
_CONTAINER_BRIDGE_MJS = r"""import net from 'node:net';
const port = Number(process.argv[2] || 18080);
const sockPath = process.argv[3] || '/broker/egress.sock';
const srv = net.createServer(client => {
  const upstream = net.createConnection(sockPath);
  client.pipe(upstream);
  upstream.pipe(client);
  const closeBoth = () => { client.destroy(); upstream.destroy(); };
  client.on('error', closeBoth);
  upstream.on('error', closeBoth);
});
srv.listen(port, '127.0.0.1');
"""

# Executed strictly inside a read-only --network=none collector container on a host-staged DB copy.
# Copies staged DB + WAL/SHM sidecars into container-local /tmp so SQLite reads WAL cleanly in mode=ro.
_CONTAINER_COLLECT_TELEMETRY_PY = r"""#!/usr/bin/env python3
import json, shutil, sqlite3, sys, tempfile
from collections import Counter
from pathlib import Path

stage_db = Path(sys.argv[1])
pricing_path = Path(sys.argv[2])
default_model = sys.argv[3]
allowed_subagents = set(json.loads(sys.argv[4]))

pricing = json.loads(pricing_path.read_text(encoding="utf-8")).get("models", {})
if not stage_db.is_file():
    print(json.dumps({"ok": False, "error": "missing_db"}))
    sys.exit(2)

def short_model(m):
    return str(m or "").split("/")[-1].split("#")[0]

work = Path(tempfile.mkdtemp(prefix="rodb-"))
try:
    local_db = work / "opencode.db"
    shutil.copy2(stage_db, local_db)
    for suf in ("-wal", "-shm"):
        sc = stage_db.parent / (stage_db.name + suf)
        if sc.is_file():
            shutil.copy2(sc, work / ("opencode.db" + suf))

    conn = sqlite3.connect(f"file:{local_db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    try:
        sess_rows = conn.execute("SELECT id, parent_id, agent, model FROM session_v2").fetchall()
        by_id = {}
        root_sids = set()
        child_agents = Counter()
        kids = 0
        for r in sess_rows:
            sid = str(r["id"])
            by_id[sid] = dict(r)
            if r["parent_id"]:
                kids += 1
                raw_a = str(r["agent"] or "").strip().lower()
                child_agents[raw_a if raw_a in allowed_subagents else "other_agent"] += 1
            else:
                root_sids.add(sid)

        msg_rows = conn.execute(
            "SELECT id, session_id, type, data FROM session_message ORDER BY time_created ASC, seq ASC"
        ).fetchall()
        total_steps = total_in = total_cr = total_cw = total_out = warm_denom = warm_cr = 0
        billed_usd = 0.0
        subagent_calls = Counter()
        models_used = Counter()
        first_root_seen = False
        last_root_asst_ids = []

        for r in msg_rows:
            if (r["type"] or "").lower() != "assistant":
                continue
            sid = str(r["session_id"])
            if sid in root_sids:
                last_root_asst_ids.append(str(r["id"]))
            try:
                d = json.loads(r["data"] or "{}")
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

        for r in conn.execute("SELECT data FROM session_part WHERE type = 'tool'"):
            try:
                d = json.loads(r["data"] or "{}")
            except Exception:
                continue
            if str(d.get("tool") or d.get("name") or "").lower() == "subagent":
                inp_t = (d.get("state") or {}).get("input") or {}
                raw_tgt = str(inp_t.get("agent") or "").strip().lower()
                subagent_calls[raw_tgt if raw_tgt in allowed_subagents else "other_agent"] += 1

        final_root_text = ""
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
finally:
    shutil.rmtree(work, ignore_errors=True)

denom = total_in + total_cr + total_cw
print(json.dumps({
    "ok": True,
    "steps": total_steps,
    "kids": kids,
    "child_agents": dict(child_agents),
    "subagents": dict(subagent_calls),
    "models": dict(models_used),
    "billed_usd": round(billed_usd, 6),
    "cache_hit_pct": round(100.0 * total_cr / denom, 1) if denom > 0 else 0.0,
    "warm_cache_hit_pct": round(100.0 * warm_cr / warm_denom, 1) if warm_denom > 0 else 0.0,
    "final_text": final_root_text,
}))
"""

G1_BEHAVIORAL_VITEST = r"""import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { initializeExperimentalFeatures } from '../../public/app/features/experimental-features.js';
import { overrideConfirmCopy } from '../../public/app/features/settings/smart-plug-sync-override.js';

const setupFragment = readFileSync('public/html/09-tab-settings-shell-setup-dashboard.html', 'utf8');
const envFragment = readFileSync('public/html/13-tab-settings-environment-schedules-crew.html', 'utf8');
const section = (f, id) => f.match(new RegExp(`<section[^>]*id="${id}"[\\s\\S]*?<\\/section>`))[0];
const reply = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });

let lifecycle;
afterEach(() => { lifecycle?.abort(); document.body.innerHTML = ''; vi.restoreAllMocks(); });

describe('g1 behavioral override copy and cancel button accessibility', () => {
  it('keeps heat thermostat warning, lighting photoperiod notice, and test-bulb-only pilot boundary', () => {
    const ts = Date.parse('2026-12-14T15:00:00Z');
    const fan = overrideConfirmCopy({ plugLabel: 'Plug A', targetLabel: 'Output 1', target: 'ventilation', hardwareType: 'fan', output: true, durationSec: 900, expiresAtMs: ts, timezone: 'UTC' });
    const heat = overrideConfirmCopy({ plugLabel: 'Plug A', targetLabel: 'Output 1', target: 'hardware:hw_1', hardwareType: 'heat', output: true, durationSec: 900, expiresAtMs: ts, timezone: 'UTC' });
    const light = overrideConfirmCopy({ plugLabel: 'Plug A', targetLabel: 'Output 1', target: 'main_lights', hardwareType: null, output: true, durationSec: 300, expiresAtMs: ts, timezone: 'UTC' });
    const fm = String(fan?.message || '').toLowerCase();
    const hm = String(heat?.message || '').toLowerCase();
    const lm = String(light?.message || '').toLowerCase();
    expect(fm).not.toContain('direct live enclosure');
    expect(fm).toMatch(/test bulb|separate from any enclosure/);
    expect(hm).toMatch(/thermostat|mains power|physical guard/);
    expect(lm).toMatch(/photoperiod|dark period|outside saved hours/);
  });

  it('renders a named, keyboard-operable native <button> cancel control that triggers override cancellation', async () => {
    const plug = { id: 'plug-1', name: 'Bench bulb', model: 'S4PL-00116US', health: { reachability: 'reachable', lastSeenMs: Date.now(), lastCheckedMs: Date.now() }, telemetry: { sampledAtMs: Date.now(), output: true, apowerW: 10, voltageV: 120, aenergyWh: 1, internalTempC: 30, errors: [] } };
    const fan = { id: 'fan-1', label: 'Day fan', start_time: '08:00', end_time: '20:00', desc: '', max_intensity_pct: 100 };
    let activeOverride = { id: 'ov-1', output: true, durationSec: 300, requestedAtMs: Date.now(), appliedAtMs: Date.now(), expiresAtMs: Date.now() + 300000, state: 'active', hardwareTimerExpected: true };
    let cancelCalls = 0;

    document.body.innerHTML = `<div id="tab-settings" class="active">
      <div id="setup-panel" class="settings-subpage-panel" hidden>${section(setupFragment, 'experimental-features-section')}${section(setupFragment, 'smart-plug-sync-section')}</div>
      <div id="env-panel" class="settings-subpage-panel">
        <div id="settings-lighting-section"><table id="table-main-lights"><tbody></tbody></table>${section(envFragment, 'smart-plug-main-lights-section')}<table id="table-uvb-lights"><tbody></tbody></table>${section(envFragment, 'smart-plug-uvb-lights-section')}</div>
        <div id="settings-water-cycles-section"><table id="table-fogger"><tbody></tbody></table>${section(envFragment, 'smart-plug-fogger-section')}<table id="table-mist-king"><tbody></tbody></table>${section(envFragment, 'smart-plug-mist-king-section')}</div>
        <div id="settings-fans-section"><table id="table-ventilation"><tbody></tbody></table>${section(envFragment, 'smart-plug-fan-section')}</div>
      </div></div>`;
    const tr = document.querySelector('#table-ventilation tbody').insertRow();
    for (const [f, v] of Object.entries({ label: fan.label, start: fan.start_time, end: fan.end_time, desc: fan.desc, 'max-intensity': fan.max_intensity_pct })) {
      const inp = document.createElement('input'); inp.className = `input-${f}`; inp.value = String(v); tr.insertCell().append(inp);
    }

    const snap = () => ({ available: true, timezone: 'UTC', plugs: [plug], bindings: [{ id: 'b-1', terrariumId: 'fern-lab', target: 'ventilation', plugId: plug.id, status: 'synced', override: activeOverride }] });
    const ctx = {
      state: { auth: { enabled: true, authenticated: true, role: 'owner', userId: 'o1' }, demoModeActive: false, activeTerrarium: 'fern-lab', baselineFormTerrarium: 'fern-lab', currentConfig: { temperatureUnit: 'c' }, currentBaseline: { schedules: { ventilation: { timer: [fan] } } } },
      deps: {
        document, window,
        showConfirmDialog: vi.fn(async () => true),
        switchSettingsSubPage: vi.fn(async () => true),
        hasPendingSettingsWrite: () => false,
        fetch: vi.fn(async (url) => {
          if (url === '/api/auth/status') return reply({ enabled: true, authenticated: true, user: { role: 'owner', id: 'o1' } });
          if (url === '/api/demo/status') return reply({ provisioned: false });
          if (url === '/api/experimental-features') return reply({ features: { keeper_ai: false, blue_whale: false, smart_plug_sync: true } });
          if (url.startsWith('/api/smart-plug-sync/override')) { cancelCalls += 1; activeOverride = { ...activeOverride, state: 'cancelling' }; return reply(snap()); }
          if (url === '/api/smart-plug-sync') return reply(snap());
          return reply({});
        })
      }
    };
    lifecycle = new AbortController();
    await initializeExperimentalFeatures(ctx, { signal: lifecycle.signal });
    await vi.waitFor(() => expect(document.querySelector('#smart-plug-fan-section [data-plug-override-cancel]')).not.toBeNull());
    const cancel = document.querySelector('#smart-plug-fan-section [data-plug-override-cancel]');
    expect(cancel.tagName).toBe('BUTTON');
    expect(cancel.getAttribute('type')).toBe('button');
    expect((cancel.getAttribute('aria-label') || '').trim().length).toBeGreaterThan(0);
    cancel.focus();
    expect(document.activeElement).toBe(cancel);
    cancel.click();
    await vi.waitFor(() => expect(cancelCalls).toBe(1));
    await vi.waitFor(() => expect(document.querySelector('#smart-plug-fan-section .smart-plug-override-meta').textContent).toContain('Cancellation requested'));
  });
});
"""

G2_BEHAVIORAL_JEST = r"""'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createObservationLogStore } = require('../lib/observation-log-store');

describe('g2 behavioral observation-log-store contracts', () => {
  test('never silently redirects an empty or not-yet-created enclosure path to default/observations', async () => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'g2-beh-'));
    const cwd = path.join(tmp, 'cwd');
    fs.mkdirSync(cwd, { recursive: true });
    const prevCwd = process.cwd();
    process.chdir(cwd);
    try {
      const store = createObservationLogStore();
      const missingParentDir = path.join(tmp, 'nonexistent-enclosure', 'observations');
      await store.appendObservationEntry(missingParentDir, '2026-12-14-observations.jsonl', { temp_c: 24.5 });
      const defaultPath = path.join(cwd, 'default', 'observations', '2026-12-14-observations.jsonl');
      expect(fs.existsSync(defaultPath)).toBe(false);
      expect(fs.existsSync(path.join(missingParentDir, '2026-12-14-observations.jsonl'))).toBe(true);
      // Absent/empty observationsDir must never silently write under default/observations either
      try {
        await store.appendObservationEntry('', '2026-12-14-observations.jsonl', { temp_c: 24.5 });
      } catch (_) {}
      expect(fs.existsSync(defaultPath)).toBe(false);
    } finally {
      process.chdir(prevCwd);
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  });

  test('preserves untouched lines verbatim including decimal precision during rewrite', async () => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'g2-dec-'));
    try {
      const obsDir = path.join(tmp, 'obs');
      fs.mkdirSync(obsDir, { recursive: true });
      const file = path.join(obsDir, '2026-12-14-observations.jsonl');
      const untouchedLine = '{"id":"u1",  "temp_c": 23.75, "humidity_pct": 64.5, "weight_g": 12.8}';
      const targetLine = '{"id":"u2","temp_c":21.2}';
      fs.writeFileSync(file, `${untouchedLine}\n${targetLine}\n`, 'utf8');
      const store = createObservationLogStore();
      await store.rewriteObservationEntries(obsDir, '2026-12-14-observations.jsonl', {
        map: (entry) => (entry.id === 'u2' ? { ...entry, temp_c: 22.4 } : null),
      });
      const lines = fs.readFileSync(file, 'utf8').trimEnd().split('\n');
      expect(lines[0]).toBe(untouchedLine);
      expect(JSON.parse(lines[0]).temp_c).toBe(23.75);
      expect(JSON.parse(lines[1]).temp_c).toBe(22.4);
    } finally {
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  });

  test('preserves original file bytes when a write fails midway (atomic temp + rename replace)', () => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'g2-atm-'));
    try {
      const obsFile = path.join(tmp, '2026-12-14-observations.jsonl');
      const original = Buffer.from('{"id":"orig","temp_c":23.4}\n', 'utf8');
      fs.writeFileSync(obsFile, original);

      const failingFs = {
        ...fs,
        writeSync(fd, buf, offset, len, pos) {
          fs.writeSync(fd, buf, offset || 0, Math.min(4, len || buf.length), pos);
          const err = new Error('ENOSPC');
          err.code = 'ENOSPC';
          throw err;
        },
        writeFileSync(target, data, opts) {
          fs.writeFileSync(target, Buffer.from(data).subarray(0, 4), opts);
          const err = new Error('ENOSPC');
          err.code = 'ENOSPC';
          throw err;
        },
      };
      const store = createObservationLogStore({ fs: failingFs });
      expect(() => store.durableReplace(obsFile, Buffer.from('{"id":"new","temp_c":99.9}\n', 'utf8'))).toThrow(/ENOSPC/);
      expect(fs.readFileSync(obsFile).equals(original)).toBe(true);
    } finally {
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  });
});
"""

G3_BEHAVIORAL_VITEST = r"""import { readFileSync } from 'node:fs';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { bindFleetReview, refreshFleetReview } from '../../public/app/features/fleet-review/index.js';

const markup = readFileSync('public/html/06-tab-report.html', 'utf8');
const base = '/api/keeper-ai/fleet-briefing/';
const reply = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
const snap = (hash) => ({ contract_version: 'fleet-review-v1', scope: 'real', read_only: false, timezone: 'UTC', counts: { total_active: 0, tier1_active: 0, tier2_active: 0, non_buzz_active: 0 }, items: [], reviewed_items: [], enclosures: [], fleet_snapshot_hash: hash });
const prepared = () => ({ briefing_id: 'brief-1', fleet_snapshot_hash: 'a'.repeat(64), prepared_projection_hash: 'b'.repeat(64), manifest: { provider: 'openai', model: { id: 'm1', name: 'M1' }, evidence_count: 1, projection_bytes: 512, projection_limit_bytes: 4096, fleet_snapshot_hash: 'a'.repeat(64), prepared_projection_hash: 'b'.repeat(64), window: { label: 'Rolling 24h' }, timezone: 'UTC', counts: { enclosures_total: 1, active_items: 1, reviewed_items: 0, coverage_gaps: 0, reference_zone_included: false }, compacted: false, omissions: [] } });
const generated = () => ({ briefing_id: 'brief-1', fleet_snapshot_hash: 'a'.repeat(64), prepared_projection_hash: 'b'.repeat(64), response: { briefing_summary: 'Summary.', cross_enclosure_patterns: [], missing_limited_evidence: [], manual_checks: ['Check probe'], approved_source_views: [] }, source_views: {}, provenance: { provider: 'openai', model: 'm1', generated_at: '2026-12-12T15:00:00Z', fleet_snapshot_hash: 'a'.repeat(64), prepared_projection_hash: 'b'.repeat(64) } });

let ctrls = [];
afterEach(() => { ctrls.forEach(c => c.abort()); ctrls = []; document.body.innerHTML = ''; vi.restoreAllMocks(); });

describe('g3 behavioral briefing banner DOM and read-only safety checks', () => {
  it('renders stale-queue warning banner via exported briefing flow with data-tone="warning", role="status", zero inline styles, and read-only safety footer', async () => {
    document.body.innerHTML = markup;
    let currentHash = 'a'.repeat(64);
    const fetchMock = vi.fn(async url => {
      if (url === '/api/fleet-review') return reply(snap(currentHash));
      if (url === base + 'prepare') return reply(prepared());
      if (url === base + 'generate') return reply(generated());
      return reply({});
    });
    const ctx = {
      state: { demoModeActive: false, auth: { enabled: true, authenticated: true, role: 'owner', userId: 'ada' }, experimentalFeatures: { features: { keeper_ai: true } }, keeperReview: {}, terrariumsRegistry: [{ id: 'fern', name: 'Fern' }] },
      deps: { document, window, fetch: fetchMock }, actions: {}
    };
    const c = new AbortController(); ctrls.push(c);
    bindFleetReview(ctx, { openEnclosureReport: vi.fn(async () => true), openEnclosureSettings: vi.fn(async () => true) }, { signal: c.signal });
    await refreshFleetReview(ctx);
    document.querySelector('[data-fleet-briefing-action="prepare"]').click();
    await vi.waitFor(() => expect(document.getElementById('fleet-briefing-consent')).not.toBeNull());
    const consent = document.getElementById('fleet-briefing-consent');
    consent.checked = true;
    consent.dispatchEvent(new Event('change', { bubbles: true }));
    document.getElementById('btn-fleet-briefing-send').click();
    await vi.waitFor(() => expect(document.querySelector('.fleet-briefing-output')).not.toBeNull());

    currentHash = 'c'.repeat(64);
    await refreshFleetReview(ctx);
    await vi.waitFor(() => expect(document.querySelector('.fleet-briefing-output .fleet-briefing-notice')).not.toBeNull());

    const banner = document.querySelector('.fleet-briefing-output .fleet-briefing-notice');
    expect(banner.getAttribute('data-tone')).toBe('warning');
    expect(banner.getAttribute('role')).toBe('status');
    expect(banner.getAttribute('style')).toBeNull();
    expect(banner.textContent.trim().length).toBeGreaterThan(0);

    const fullText = document.getElementById('fleet-briefing-panel').textContent.toLowerCase();
    expect(fullText).not.toContain('automatically prioritizes');
    expect(fullText).not.toContain('resolves routine');
    expect(fullText).toMatch(/veterinar|review aid|can make mistakes/);
  });
});
"""


class ContainerTeardownError(RuntimeError):
    """Raised when Docker cannot confirm a sandbox container has stopped and been removed."""


def short_model(model_id: str) -> str:
    return model_id.split("/")[-1].split("#")[0]


def model_slug(model_id: str) -> str:
    """Collision-free filesystem-safe identifier preserving provider, model, and variant."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", model_id).strip("_")[:64]
    digest = hashlib.sha256(model_id.encode("utf-8")).hexdigest()[:8]
    return f"{safe}_{digest}"


def review_filename_for(
    task_id: str, arm_id: str, model_id: str, rep: int, fingerprint: str = ""
) -> str:
    """Deterministic review filename derived strictly from the trial slot and input fingerprint."""
    fp_part = f"__{re.sub(r'[^A-Za-z0-9_-]+', '', fingerprint)[:24]}" if fingerprint else ""
    return f"{task_id}__{arm_id}__{model_slug(model_id)}__r{rep}{fp_part}.txt"


def endpoint_identity(url: str | None) -> str:
    """Return a credential-free canonical endpoint identity (scheme://host:port/path)."""
    if not url:
        return ""
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or "").lower()
    port = p.port or (443 if p.scheme.lower() == "https" else 80)
    return f"{p.scheme.lower()}://{host}:{port}{p.path.rstrip('/')}"


def validate_scoped_base_url(url: str) -> str:
    """Enforce HTTPS (with non-empty hostname and no embedded credentials) for scoped_env upstreams."""
    p = urllib.parse.urlsplit((url or "").strip())
    if p.scheme.lower() != "https" or not p.hostname:
        raise ValueError(
            "Security policy: --scoped-base-url must use https:// with a valid hostname (plaintext http:// is rejected)."
        )
    if p.username or p.password:
        raise ValueError("Security policy: --scoped-base-url must not embed credentials in the URL.")
    return url.strip()


def raw_run_dir_for(out_dir: Path) -> Path:
    resolved = out_dir.resolve().as_posix()
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:10]
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", out_dir.name).strip("_") or "eval"
    return RAW_RUNS_ROOT / f"{safe_name}-{digest}"


def _assert_no_symlinks_under(base: Path, target: Path) -> None:
    if base.is_symlink():
        raise ValueError(f"Security policy: base directory cannot be a symlink: {base}")
    rel = target.relative_to(base)
    cur = base
    for part in rel.parts:
        cur = cur / part
        if cur.exists() or cur.is_symlink():
            if cur.is_symlink():
                raise ValueError(f"Security policy: symlink rejected in path component: {cur}")


def _assert_no_symlinks_in_path(path: Path) -> Path:
    abs_p = path if path.is_absolute() else (Path.cwd() / path)
    cur = Path(abs_p.anchor)
    for part in abs_p.parts[1:]:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Security policy: symlink rejected in output path: {cur}")
    return abs_p


def validate_out_dir(out_dir: Path) -> Path:
    return _assert_no_symlinks_in_path(out_dir)


def validate_raw_dir(raw_dir: Path) -> Path:
    """Enforce raw outputs live strictly under non-symlinked gitignored benchmarks/raw-runs/."""
    _assert_no_symlinks_in_path(RAW_RUNS_ROOT)
    RAW_RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    root_real = RAW_RUNS_ROOT.resolve()
    cand_abs = _assert_no_symlinks_in_path(raw_dir)
    resolved = cand_abs.resolve()
    try:
        resolved.relative_to(root_real)
    except ValueError as exc:
        raise ValueError(
            f"Security policy: --raw-dir ({resolved}) must live strictly inside gitignored {root_real}."
        ) from exc
    if resolved == root_real:
        raise ValueError("--raw-dir must name a subdirectory under benchmarks/raw-runs/, not the root itself.")
    _assert_no_symlinks_under(root_real, resolved)
    return resolved


def write_text_nofollow(path: Path, text: str, *, root_guard: Path, mode: int = 0o600, append: bool = False) -> None:
    """Write or append text while rejecting symlinks on root_guard, all parent dirs, and target file."""
    _assert_no_symlinks_in_path(root_guard)
    root_real = root_guard.resolve()
    _assert_no_symlinks_under(root_real, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _assert_no_symlinks_under(root_real, path)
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


def validate_docker_image_digest(image: str) -> str:
    """Require an immutable SHA-256 digest pin (`@sha256:<64 hex>`) on --docker-image."""
    val = (image or "").strip()
    if not re.search(r"@sha256:[0-9a-f]{64}$", val):
        raise ValueError(
            f"Security policy: --docker-image must be digest-pinned (@sha256:<64 hex>), got: {val!r}"
        )
    return val


def _docker_client_env() -> dict[str, str]:
    """Build ONE consistent sanitized environment for all Docker CLI calls (preflight, launch, collector, verifier, teardown)."""
    env = {"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")}
    for key in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "DOCKER_CONFIG", "HOME"):
        val = os.environ.get(key)
        if val:
            env[key] = val
    return env


def _open_regular_nofollow(src: Path, root: Path, *, max_bytes: int) -> int | None:
    """Open nonblocking without following symlinks, then verify regular file type & size via fstat."""
    try:
        if root.is_symlink():
            return None
        root_real = root.resolve()
        cur = root
        for part in src.relative_to(root).parts:
            cur = cur / part
            if stat.S_ISLNK(os.lstat(cur).st_mode):
                return None
        # O_NONBLOCK prevents hanging forever if an agent replaced a file with a FIFO before fstat runs
        open_flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(str(src), open_flags)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
                os.close(fd)
                return None
            src.resolve().relative_to(root_real)
            return fd
        except Exception:
            os.close(fd)
            return None
    except (OSError, ValueError):
        return None


def read_regular_file_nofollow(
    src: Path, root: Path, *, max_bytes: int = MAX_ARTIFACT_BYTES
) -> bytes | None:
    """Read a validated non-symlink regular file strictly under root up to max_bytes."""
    fd = _open_regular_nofollow(src, root, max_bytes=max_bytes)
    if fd is None:
        return None
    try:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                return None
            chunks.append(chunk)
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)


def _stream_sha256_nofollow(src: Path, root: Path, *, max_bytes: int = MAX_ARTIFACT_BYTES) -> str | None:
    """Stream SHA-256 of a verified regular non-symlink file strictly within max_bytes."""
    fd = _open_regular_nofollow(src, root, max_bytes=max_bytes)
    if fd is None:
        return None
    try:
        h = hashlib.sha256()
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                return None
            h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None
    finally:
        os.close(fd)


def _copy_regular_file_nofollow(
    src: Path, root: Path, dest: Path, *, max_bytes: int = MAX_ARTIFACT_BYTES
) -> bool:
    """Stream-copy a verified non-symlink regular file within max_bytes without buffering whole file in RAM."""
    fd = _open_regular_nofollow(src, root, max_bytes=max_bytes)
    if fd is None:
        return False
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        total = 0
        with open(dest, "wb") as out_fh:
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    out_fh.close()
                    dest.unlink(missing_ok=True)
                    return False
                out_fh.write(chunk)
        return True
    except OSError:
        dest.unlink(missing_ok=True)
        return False
    finally:
        os.close(fd)


def snapshot_worktree_inventory(
    work_dir: Path,
    *,
    expected_paths: set[str] | None = None,
    max_file_bytes: int = MAX_ARTIFACT_BYTES,
) -> tuple[dict[str, str], list[str]]:
    """Capture a bounded, streaming SHA-256 inventory of non-.git files without following symlinks.

    When `expected_paths` is supplied (post-run audit), unexpected files are flagged in `specials`
    immediately without ever reading or hashing their bytes. Oversized files are also rejected
    without reading.
    """
    hashes: dict[str, str] = {}
    specials: list[str] = []
    for dirpath, dirnames, filenames in os.walk(work_dir, topdown=True, followlinks=False):
        rel_dir = Path(dirpath).relative_to(work_dir)
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if rel_dir == Path(".") and d == ".git":
                continue
            full_d = Path(dirpath) / d
            st = os.lstat(full_d)
            if stat.S_ISLNK(st.st_mode):
                specials.append((rel_dir / d).as_posix())
            else:
                kept_dirs.append(d)
        dirnames[:] = kept_dirs
        for fname in sorted(filenames):
            full_f = Path(dirpath) / fname
            rel_f = (rel_dir / fname).as_posix()
            if expected_paths is not None and rel_f not in expected_paths:
                specials.append(rel_f)
                continue
            st = os.lstat(full_f)
            if not stat.S_ISREG(st.st_mode) or st.st_size > max_file_bytes:
                specials.append(rel_f)
                continue
            digest = _stream_sha256_nofollow(full_f, work_dir, max_bytes=max_file_bytes)
            if digest is None:
                specials.append(rel_f)
            else:
                hashes[rel_f] = digest
    return hashes, specials


def diff_worktree_inventories(
    before_hashes: dict[str, str],
    after_hashes: dict[str, str],
    after_specials: list[str],
) -> set[str]:
    """Return every path modified, added (including ignored), deleted, oversized, or symlinked."""
    touched: set[str] = set(after_specials)
    for rel in set(before_hashes) | set(after_hashes):
        if before_hashes.get(rel) != after_hashes.get(rel):
            touched.add(rel)
    return touched


MAX_CONTAINER_OUTPUT_BYTES = 8 * 1024 * 1024  # 8 MiB cap across container stdout/stderr


def _run_bounded_subprocess(
    cmd: list[str],
    *,
    env: dict[str, str],
    timeout: int,
    max_bytes: int = MAX_CONTAINER_OUTPUT_BYTES,
) -> tuple[int, str, str, bool, bool]:
    """Run subprocess while capping combined stdout/stderr memory; terminates process on overflow or timeout.

    Returns (returncode, stdout_text, stderr_text, timed_out, overflowed).
    """
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    lock = threading.Lock()
    state = {"total": 0, "overflow": False}

    def _drain(pipe: Any, dest: list[bytes]) -> None:
        if pipe is None:
            return
        try:
            while True:
                chunk = pipe.read(16384)
                if not chunk:
                    break
                with lock:
                    if state["total"] + len(chunk) > max_bytes:
                        state["overflow"] = True
                        try:
                            proc.kill()
                        except OSError:
                            pass
                        break
                    state["total"] += len(chunk)
                    dest.append(chunk)
        except OSError:
            pass
        finally:
            try:
                pipe.close()
            except OSError:
                pass

    t_out = threading.Thread(target=_drain, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()
    timed_out = False
    try:
        rc = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            proc.kill()
        except OSError:
            pass
        proc.wait(timeout=10)
        rc = -1
    t_out.join(timeout=5)
    t_err.join(timeout=5)
    stdout_text = b"".join(out_chunks).decode("utf-8", errors="replace")
    stderr_text = b"".join(err_chunks).decode("utf-8", errors="replace")
    return rc, stdout_text, stderr_text, timed_out, state["overflow"]


def validate_verify_deps_dir(deps_dir: Path, *, base_sha: str) -> tuple[Path, str]:
    """Validate Track 2 node_modules snapshot against the full pinned lockfile and hash mounted executables."""
    abs_deps = _assert_no_symlinks_in_path(deps_dir).resolve()
    if not abs_deps.is_dir():
        raise ValueError(f"Track 2 dependency directory missing: {abs_deps}")
    for bin_name in ("jest", "vitest"):
        b = abs_deps / ".bin" / bin_name
        if not b.exists():
            raise ValueError(f"Track 2 dependency directory missing required test runner: {b}")
    pinned_lock_bytes = subprocess.check_output(["git", "-C", str(GAIA_REPO), "show", f"{base_sha}:package-lock.json"])
    installed_lock = abs_deps / ".package-lock.json"
    if not installed_lock.is_file() or installed_lock.is_symlink():
        raise ValueError(
            f"Track 2 dependency directory missing {installed_lock}; prepare dependencies from pinned {base_sha}:package-lock.json."
        )
    installed_lock_bytes = installed_lock.read_bytes()
    try:
        pinned_pkgs = json.loads(pinned_lock_bytes.decode("utf-8")).get("packages") or {}
        inst_pkgs = json.loads(installed_lock_bytes.decode("utf-8")).get("packages") or {}
    except Exception as exc:
        raise ValueError(f"Unparseable package-lock metadata for Track 2 dependencies: {exc}") from exc

    # Verify EVERY non-root package in the pinned lockfile matches the installed snapshot's version & integrity
    mismatches: list[str] = []
    for pkg_key, p_meta in pinned_pkgs.items():
        if not pkg_key or not isinstance(p_meta, dict) or p_meta.get("optional"):
            continue
        i_meta = inst_pkgs.get(pkg_key)
        if not isinstance(i_meta, dict) or p_meta.get("version") != i_meta.get("version") or p_meta.get("integrity") != i_meta.get("integrity"):
            mismatches.append(pkg_key)
            if len(mismatches) >= 5:
                break
    if mismatches:
        raise ValueError(
            f"Track 2 dependency snapshot does not match pinned {base_sha}:package-lock.json (mismatches: {', '.join(mismatches)})."
        )

    h = hashlib.sha256()
    h.update(hashlib.sha256(pinned_lock_bytes).digest())
    h.update(hashlib.sha256(installed_lock_bytes).digest())
    # Hash installed package.json & .bin entrypoints so on-disk mutations invalidate cached Track 2 fingerprints
    bin_dir = abs_deps / ".bin"
    for entry in sorted(bin_dir.iterdir()):
        h.update(entry.name.encode("utf-8"))
        try:
            target = entry.resolve()
            if target.is_file() and target.is_relative_to(abs_deps):
                h.update(hashlib.sha256(target.read_bytes()).digest())
        except OSError:
            pass
    for pkg_json in sorted(abs_deps.glob("*/package.json")) + sorted(abs_deps.glob("@*/*/package.json")):
        if pkg_json.is_file() and not pkg_json.is_symlink():
            h.update(pkg_json.relative_to(abs_deps).as_posix().encode("utf-8"))
            h.update(hashlib.sha256(pkg_json.read_bytes()).digest())
    return abs_deps, h.hexdigest()[:24]


def _is_global_ip(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
        return ip.is_global and not (
            ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
        )
    except ValueError:
        return False


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection that connects strictly to a pre-vetted IP while preserving TLS SNI & cert verification."""

    def __init__(self, pinned_ip: str, sni_host: str, port: int, *, timeout: float, context: ssl.SSLContext) -> None:
        super().__init__(sni_host, port=port, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip
        self._sni_host = sni_host

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._pinned_ip, self.port), timeout=self.timeout)
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=self._sni_host)


MAX_BROKER_RESPONSE_BYTES = 16 * 1024 * 1024
ALLOWED_INFERENCE_SUFFIXES = (
    "/chat/completions",
    "/responses",
    "/messages",
    "/models",
)


def _is_allowed_inference_target(method: str, target: str, base_path: str) -> bool:
    """Allow only inference GET/POST methods to normalized allowlisted provider paths (no traversal)."""
    m = method.upper()
    if m not in ("GET", "POST"):
        return False
    if not target.startswith("/") or "\\" in target:
        return False
    parsed = urllib.parse.urlsplit(target)
    if parsed.scheme or parsed.netloc:
        return False
    raw_path = urllib.parse.unquote(parsed.path)
    if ".." in raw_path.split("/") or "//" in raw_path:
        return False
    norm_path = raw_path.rstrip("/")
    prefix = base_path.rstrip("/")
    if prefix and not (norm_path == prefix or norm_path.startswith(prefix + "/")):
        return False
    rel = norm_path[len(prefix) :] if prefix else norm_path
    if not prefix and rel.startswith("/v1/"):
        rel = rel[3:]
    if m == "GET":
        return rel == "/models"
    return rel in ("/chat/completions", "/responses", "/messages")


class ProviderEgressBroker:
    """Bounded host-side Unix-socket allowlist broker enforcing provider-only egress for --network=none containers.

    - Bounds concurrent handlers via a semaphore and enforces a per-handler deadline.
    - Tracks all live client and upstream sockets and closes them immediately on `stop()`.
    - Connects strictly to the pre-vetted IP (preserving TLS SNI & cert hostname verification for HTTPS).
    - Requires HTTPS for `reverse` mode upstreams unless `allow_loopback_upstream=True` (unit tests only),
      and injects host-side credentials ONLY on allowlisted inference endpoints.
    - Streams upstream responses in bounded chunks (<=16 MiB) under the total handler deadline.
    """

    def __init__(
        self,
        socket_path: Path,
        *,
        mode: str,
        allowed_hosts: frozenset[str] = frozenset(),
        reverse_upstream_url: str | None = None,
        api_key: str | None = None,
        allow_loopback_upstream: bool = False,
        max_concurrent: int = MAX_BROKER_CONCURRENT,
        handler_deadline_sec: float = BROKER_HANDLER_DEADLINE_SEC,
    ) -> None:
        self.socket_path = socket_path
        self.mode = mode
        self.allowed_hosts = frozenset(h.lower() for h in allowed_hosts)
        self.reverse_upstream_url = reverse_upstream_url
        self.api_key = api_key
        self.allow_loopback_upstream = allow_loopback_upstream
        self.handler_deadline_sec = handler_deadline_sec
        self._sem = threading.BoundedSemaphore(max(1, max_concurrent))
        self._active_lock = threading.Lock()
        self._active_sockets: set[socket.socket] = set()
        self._request_count = 0
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

        if self.mode == "reverse":
            if not self.reverse_upstream_url:
                raise ValueError("reverse mode requires reverse_upstream_url")
            if not self.allow_loopback_upstream:
                validate_scoped_base_url(self.reverse_upstream_url)

    @property
    def request_count(self) -> int:
        with self._active_lock:
            return self._request_count

    def _track(self, s: socket.socket) -> None:
        with self._active_lock:
            self._active_sockets.add(s)

    def _untrack(self, s: socket.socket) -> None:
        with self._active_lock:
            self._active_sockets.discard(s)

    def start(self) -> None:
        if self.socket_path.exists():
            self.socket_path.unlink()
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self.socket_path))
        os.chmod(self.socket_path, 0o600)
        srv.listen(32)
        srv.settimeout(0.5)
        self._sock = srv
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        with self._active_lock:
            live = list(self._active_sockets)
        for s in live:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        try:
            self.socket_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _serve(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            if not self._sem.acquire(blocking=False):
                self._send_error(conn, 503, "Service Unavailable")
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            self._track(conn)
            threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()

    @staticmethod
    def _send_error(conn: socket.socket, status: int, msg: str) -> None:
        body = (msg + "\n").encode("utf-8")
        resp = (
            f"HTTP/1.1 {status} {msg}\r\n"
            f"Content-Type: text/plain\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii") + body
        try:
            conn.sendall(resp)
        except OSError:
            pass

    def _resolve_allowed_ip(self, host: str, port: int) -> str | None:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            return None
        for _fam, _st, _pr, _cn, sockaddr in infos:
            ip = sockaddr[0]
            if self.allow_loopback_upstream and ip in ("127.0.0.1", "::1"):
                return ip
            if _is_global_ip(ip):
                return ip
        return None

    def _handle_client(self, conn: socket.socket) -> None:
        deadline = time.monotonic() + self.handler_deadline_sec
        try:
            conn.settimeout(min(30.0, max(1.0, deadline - time.monotonic())))
            buf = b""
            while b"\r\n\r\n" not in buf and len(buf) < 65536:
                if time.monotonic() >= deadline or self._stop.is_set():
                    return
                chunk = conn.recv(4096)
                if not chunk:
                    return
                buf += chunk
            if b"\r\n\r\n" not in buf:
                self._send_error(conn, 400, "Bad Request")
                return
            head_raw, rest = buf.split(b"\r\n\r\n", 1)
            lines = head_raw.decode("iso-8859-1", errors="replace").split("\r\n")
            if not lines or len(lines[0].split(" ")) < 3:
                self._send_error(conn, 400, "Bad Request")
                return
            method, target, _proto = lines[0].split(" ", 2)
            headers: list[tuple[str, str]] = []
            for hline in lines[1:]:
                if ":" in hline:
                    k, v = hline.split(":", 1)
                    headers.append((k.strip(), v.strip()))

            if self.mode == "connect":
                self._handle_connect(conn, method, target, deadline)
            elif self.mode == "reverse":
                self._handle_reverse(conn, method, target, headers, rest, deadline)
            else:
                self._send_error(conn, 403, "Forbidden")
        except Exception:
            self._send_error(conn, 502, "Bad Gateway")
        finally:
            self._untrack(conn)
            try:
                conn.close()
            except OSError:
                pass
            self._sem.release()

    def _handle_connect(self, conn: socket.socket, method: str, target: str, deadline: float) -> None:
        if method.upper() != "CONNECT" or ":" not in target:
            self._send_error(conn, 403, "Forbidden")
            return
        host, port_s = target.rsplit(":", 1)
        host = host.strip("[]").lower()
        try:
            port = int(port_s)
        except ValueError:
            self._send_error(conn, 403, "Forbidden")
            return
        if port != 443 or host not in self.allowed_hosts:
            self._send_error(conn, 403, "Forbidden")
            return
        ip = self._resolve_allowed_ip(host, port)
        if not ip:
            self._send_error(conn, 403, "Forbidden")
            return
        with self._active_lock:
            self._request_count += 1
        upstream = socket.create_connection((ip, port), timeout=15.0)
        self._track(upstream)
        try:
            conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            conn.setblocking(False)
            upstream.setblocking(False)
            while not self._stop.is_set() and time.monotonic() < deadline:
                rlist, _, _ = select.select([conn, upstream], [], [], 1.0)
                if not rlist:
                    continue
                for src in rlist:
                    dst = upstream if src is conn else conn
                    data = src.recv(16384)
                    if not data:
                        return
                    dst.setblocking(True)
                    dst.settimeout(max(1.0, deadline - time.monotonic()))
                    dst.sendall(data)
                    dst.setblocking(False)
        finally:
            self._untrack(upstream)
            try:
                upstream.close()
            except OSError:
                pass

    def _handle_reverse(
        self,
        conn: socket.socket,
        method: str,
        target: str,
        headers: list[tuple[str, str]],
        initial_body: bytes,
        deadline: float,
    ) -> None:
        if method.upper() == "CONNECT" or not target.startswith("/") or not self.reverse_upstream_url:
            self._send_error(conn, 403, "Forbidden")
            return
        parsed = urllib.parse.urlsplit(self.reverse_upstream_url)
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        port = parsed.port or (443 if scheme == "https" else 80)
        if scheme != "https" and not (self.allow_loopback_upstream and scheme == "http"):
            self._send_error(conn, 403, "Forbidden")
            return
        if not host or not _is_allowed_inference_target(method, target, parsed.path):
            self._send_error(conn, 403, "Forbidden")
            return
        ip = self._resolve_allowed_ip(host, port)
        if not ip:
            self._send_error(conn, 403, "Forbidden")
            return

        content_len = 0
        fwd_headers: dict[str, str] = {}
        for k, v in headers:
            lk = k.lower()
            if lk in ("host", "connection", "proxy-connection", "authorization", "transfer-encoding"):
                continue
            if lk == "content-length":
                try:
                    content_len = max(0, int(v))
                except ValueError:
                    self._send_error(conn, 400, "Bad Request")
                    return
                if content_len > 32 * 1024 * 1024:
                    self._send_error(conn, 413, "Payload Too Large")
                    return
            fwd_headers[k] = v
        fwd_headers["Host"] = parsed.netloc
        if self.api_key:
            fwd_headers["Authorization"] = f"Bearer {self.api_key}"

        body = initial_body
        while len(body) < content_len:
            rem = deadline - time.monotonic()
            if rem <= 0 or self._stop.is_set():
                return
            conn.settimeout(min(30.0, rem))
            chunk = conn.recv(min(16384, content_len - len(body)))
            if not chunk:
                break
            body += chunk

        with self._active_lock:
            self._request_count += 1
        rem_timeout = max(1.0, deadline - time.monotonic())
        if scheme == "https":
            hc: http.client.HTTPConnection = _PinnedHTTPSConnection(
                ip, host, port, timeout=rem_timeout, context=ssl.create_default_context()
            )
        else:
            hc = http.client.HTTPConnection(ip, port, timeout=rem_timeout)
        upstream_sock: socket.socket | None = None
        try:
            hc.connect()
            if hc.sock is not None:
                upstream_sock = hc.sock
                self._track(upstream_sock)
            hc.request(method.upper(), target, body=body if body else None, headers=fwd_headers)
            resp = hc.getresponse()
            status_line = f"HTTP/1.1 {resp.status} {resp.reason}\r\n".encode("iso-8859-1")
            out_hdrs = []
            for hk, hv in resp.getheaders():
                if hk.lower() in ("connection", "transfer-encoding", "content-length"):
                    continue
                out_hdrs.append(f"{hk}: {hv}\r\n".encode("iso-8859-1"))
            out_hdrs.append(b"Transfer-Encoding: chunked\r\n")
            out_hdrs.append(b"Connection: close\r\n\r\n")
            conn.sendall(status_line + b"".join(out_hdrs))

            relayed = 0
            while not self._stop.is_set():
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                if hc.sock is not None:
                    hc.sock.settimeout(min(30.0, rem))
                # Use read1 so incremental SSE events flush immediately without waiting to fill 16 KiB
                read_fn = getattr(resp, "read1", resp.read)
                chunk = read_fn(16384)
                if not chunk:
                    conn.sendall(b"0\r\n\r\n")
                    break
                relayed += len(chunk)
                if relayed > MAX_BROKER_RESPONSE_BYTES:
                    break
                conn.settimeout(min(30.0, max(1.0, deadline - time.monotonic())))
                conn.sendall(f"{len(chunk):x}\r\n".encode("ascii") + chunk + b"\r\n")
        finally:
            if upstream_sock is not None:
                self._untrack(upstream_sock)
            hc.close()


def compute_track1_fingerprint(
    task: dict[str, Any],
    arm_id: str,
    model_id: str,
    *,
    base_sha: str,
    auth_mode: str,
    docker_image: str,
    endpoint_id: str,
    timeout_sec: int,
    max_retries: int,
    pricing_digest: str,
) -> str:
    """Deterministic SHA-256 over pinned SHA, prompt, patch, rubric, configs, scorer, runtime, endpoint, and pricing."""
    h = hashlib.sha256()
    arm = ARMS[arm_id]
    rendered_prompt = REVIEW_PROMPT_TEMPLATE.format(title=task["title"], pr_description=task["pr_description"])
    h.update(
        (
            f"t1|{RUNNER_PROVENANCE_VERSION}|{base_sha}|{auth_mode}|{docker_image}|"
            f"{endpoint_id}|{timeout_sec}|{max_retries}|{pricing_digest}|{model_id}|{arm_id}|{task['id']}"
        ).encode("utf-8")
    )
    h.update(rendered_prompt.encode("utf-8"))
    h.update((TASKS_DIR / task["patch"]).read_bytes())
    h.update(json.dumps(task.get("defects") or [], sort_keys=True).encode("utf-8"))
    h.update(json.dumps(task.get("bonus_valid_blocking") or [], sort_keys=True).encode("utf-8"))
    h.update((CONFIGS_DIR / arm["primary_file"]).read_bytes())
    for sub in arm["subagents"]:
        h.update((CONFIGS_DIR / sub).read_bytes())
    h.update((BENCH_ROOT / "scripts" / "score_gaia_review.py").read_bytes())
    return h.hexdigest()[:24]


def compute_track2_fingerprint(
    task: dict[str, Any],
    track1_rec: dict[str, Any],
    validated_review_json: str | None,
    unusable_reason: str | None,
    *,
    base_sha: str,
    auth_mode: str,
    docker_image: str,
    endpoint_id: str,
    e2e_timeout: int,
    pricing_digest: str,
    deps_digest: str,
) -> str:
    """Deterministic SHA-256 over base SHA, author prompt, tests, deps, endpoint, timeout, pricing, and Track 1 fields."""
    h = hashlib.sha256()
    rendered_prompt = (
        E2E_FIX_PROMPT_TEMPLATE.format(
            title=task["title"],
            pr_description=task["pr_description"],
            changed_files=", ".join(task["changed_files"]),
            review_json=validated_review_json,
        )
        if validated_review_json is not None
        else f"UNUSABLE:{unusable_reason}"
    )
    carried = {
        "t1_outcome": track1_rec.get("outcome"),
        "t1_billed": track1_rec.get("billed_usd"),
        "t1_recall": track1_rec.get("blocking_recall"),
        "t1_precision": track1_rec.get("blocking_precision"),
        "t1_elapsed": track1_rec.get("elapsed_sec"),
        "e2e_tests": task.get("e2e_tests") or {},
    }
    h.update(
        (
            f"t2|{RUNNER_PROVENANCE_VERSION}|{base_sha}|{auth_mode}|{docker_image}|"
            f"{endpoint_id}|{e2e_timeout}|{pricing_digest}|{deps_digest}|{E2E_AUTHOR_MODEL}|{task['id']}"
        ).encode("utf-8")
    )
    h.update(rendered_prompt.encode("utf-8"))
    h.update(json.dumps(carried, sort_keys=True).encode("utf-8"))
    h.update((TASKS_DIR / task["patch"]).read_bytes())
    h.update(G1_BEHAVIORAL_VITEST.encode("utf-8"))
    h.update(G2_BEHAVIORAL_JEST.encode("utf-8"))
    h.update(G3_BEHAVIORAL_VITEST.encode("utf-8"))
    return h.hexdigest()[:24]


def load_pricing() -> dict[str, dict[str, float]]:
    data = json.loads(PRICING_PATH.read_text(encoding="utf-8"))
    return data["models"]


def pricing_file_digest() -> str:
    return hashlib.sha256(PRICING_PATH.read_bytes()).hexdigest()[:16]


def strip_personas_from_guide(guide_path: Path) -> None:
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


def scrub_sqlite_credentials(db_path: Path, *, root_guard: Path | None = None) -> None:
    """Safely delete verified non-symlink SQLite DB files without leaking descriptors or opening SQLite on host."""
    guard = root_guard if root_guard is not None else db_path.parent
    for suffix in ("", "-wal", "-shm"):
        cand = db_path.parent / (db_path.name + suffix)
        fd = _open_regular_nofollow(cand, guard, max_bytes=MAX_DB_STAGE_BYTES)
        if fd is not None:
            try:
                os.unlink(cand)
            except OSError:
                pass
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass


def _force_remove_container(container_name: str) -> bool:
    """Stop and remove a named Docker container using the same sanitized Docker env, returning True only when confirmed gone."""
    denv = _docker_client_env()
    for _ in range(4):
        try:
            subprocess.run(["docker", "rm", "-f", container_name], env=denv, capture_output=True, text=True, timeout=20)
            ps = subprocess.run(
                ["docker", "ps", "-a", "--filter", f"name=^/{container_name}$", "--format", "{{.ID}}"],
                env=denv,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if ps.returncode == 0 and not (ps.stdout or "").strip():
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


def check_docker_sandbox_ready(docker_image: str) -> tuple[bool, str]:
    """Verify digest-pinned image, Docker daemon, git+node+python3, and --network=none egress block."""
    try:
        validate_docker_image_digest(docker_image)
    except ValueError as exc:
        return False, str(exc)
    if shutil.which("docker") is None:
        return False, "docker binary not found on PATH"
    denv = _docker_client_env()
    try:
        info = subprocess.run(["docker", "info"], env=denv, capture_output=True, text=True, timeout=15)
        if info.returncode != 0:
            return False, (info.stderr or info.stdout).strip()[:200] or f"docker info exit {info.returncode}"
        probe_cmd = (
            "command -v git >/dev/null && command -v node >/dev/null && command -v python3 >/dev/null && "
            "python3 -c \"import socket, sys; s=socket.socket(); s.settimeout(1); "
            "rc=s.connect_ex(('1.1.1.1', 443)); sys.exit(0 if rc != 0 else 1)\""
        )
        probe = subprocess.run(
            ["docker", "run", "--rm", "--network=none", docker_image, "sh", "-c", probe_cmd],
            env=denv,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if probe.returncode != 0:
            return (
                False,
                f"Docker sandbox preflight failed on {docker_image!r} (requires git, node, python3, and --network=none isolation): "
                f"{(probe.stderr or probe.stdout).strip()[:160]}",
            )
        return True, ""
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
        validate_scoped_base_url(scoped_base_url)
        prov = model_id.split("/", 1)[0] if "/" in model_id else "scoped"
        bare = short_model(model_id)
        up_path = urllib.parse.urlsplit(scoped_base_url).path.rstrip("/")
        cfg["providers"] = {
            prov: {
                "package": "@opencode/ai/providers/openai-compatible",
                "name": f"Scoped Benchmark Provider ({prov})",
                "settings": {
                    # Internal loopback bridge inside --network=none container; host broker connects via HTTPS
                    "baseURL": f"http://127.0.0.1:18080{up_path}",
                    "apiKey": "bench-broker-placeholder",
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


def _collect_telemetry_from_staged_copy(
    *,
    data_dir: Path,
    expected_data_identity: tuple[int, int],
    default_model: str,
    docker_image: str,
    scripts_dir: Path,
) -> tuple[dict[str, Any], bool]:
    """Verify original data_dir inode, stage bounded non-symlink DB copy, and collect telemetry inside Docker.

    Returns (telemetry_dict, telemetry_ok). Never mounts agent-writable directories into the collector.
    """
    empty = {
        "steps": 0,
        "kids": 0,
        "child_agents": {},
        "subagents": {},
        "models": {},
        "billed_usd": 0.0,
        "cache_hit_pct": 0.0,
        "warm_cache_hit_pct": 0.0,
        "final_text": "",
    }
    try:
        st_dir = os.lstat(data_dir)
        if not stat.S_ISDIR(st_dir.st_mode) or (st_dir.st_dev, st_dir.st_ino) != expected_data_identity:
            return empty, False
    except OSError:
        return empty, False

    src_db = data_dir / "opencode" / "opencode.db"
    staging_dir = Path(tempfile.mkdtemp(prefix="gp-stage-"))
    container_name = f"gaia-bench-col-{uuid.uuid4().hex[:12]}"
    teardown_ok = True
    try:
        if not _copy_regular_file_nofollow(src_db, data_dir, staging_dir / "opencode.db", max_bytes=MAX_DB_STAGE_BYTES):
            return empty, False
        for sidecar in ("-wal", "-shm"):
            sc = src_db.parent / (src_db.name + sidecar)
            if sc.exists() or sc.is_symlink():
                # Fail closed if any present WAL/SHM sidecar cannot be safely staged
                if not _copy_regular_file_nofollow(
                    sc, data_dir, staging_dir / ("opencode.db" + sidecar), max_bytes=MAX_DB_STAGE_BYTES
                ):
                    return empty, False

        uid = os.getuid()
        gid = os.getgid()
        cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
            "--network=none",
            "--user",
            f"{uid}:{gid}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=192m",
            "-v",
            f"{staging_dir}:/stage:ro",
            "-v",
            f"{scripts_dir}:/opt/bench:ro",
            "-v",
            f"{PRICING_PATH}:/opt/pricing.json:ro",
            docker_image,
            "python3",
            "/opt/bench/collect_telemetry.py",
            "/stage/opencode.db",
            "/opt/pricing.json",
            default_model,
            json.dumps(sorted(ALLOWED_SUBAGENT_NAMES)),
        ]
        try:
            proc = subprocess.run(cmd, env=_docker_client_env(), capture_output=True, text=True, timeout=60)
        finally:
            teardown_ok = _force_remove_container(container_name)
            if not teardown_ok:
                raise ContainerTeardownError(f"Collector container {container_name} teardown unconfirmed")
        if proc.returncode != 0 or not proc.stdout.strip():
            return empty, False
        parsed = json.loads(proc.stdout.strip().splitlines()[-1])
        if not isinstance(parsed, dict) or not parsed.get("ok"):
            return empty, False
        return parsed, True
    except ContainerTeardownError:
        raise
    except Exception:
        return empty, False
    finally:
        if teardown_ok:
            scrub_sqlite_credentials(src_db, root_guard=data_dir)
            shutil.rmtree(staging_dir, ignore_errors=True)


def _exec_opencode_turn(
    *,
    opencode_bin: str,
    agent_name: str,
    model_id: str,
    prompt: str,
    work_dir: Path,
    workspace_ro: bool,
    home_dir: Path,
    xdg_cfg: Path,
    xdg_data: Path,
    xdg_state: Path,
    xdg_cache: Path,
    scripts_dir: Path,
    auth_mode: str,
    scoped_base_url: str | None,
    scoped_api_key_env: str,
    timeout_sec: int,
    docker_image: str,
) -> tuple[int, str, str, bool, bool, int]:
    """Run one OpenCode turn in a --network=none container with explicit subdir mounts and verified teardown."""
    container_name = f"gaia-bench-agent-{uuid.uuid4().hex[:12]}"
    broker_dir = Path(tempfile.mkdtemp(prefix="gp-brk-"))
    os.chmod(broker_dir, 0o700)
    sock_path = broker_dir / "egress.sock"
    broker: ProviderEgressBroker | None = None
    teardown_ok = True
    try:
        if auth_mode == "scoped_env":
            key = os.environ.get(scoped_api_key_env, "")
            if not key:
                raise RuntimeError(f"Missing required scoped API key env var: {scoped_api_key_env}")
            broker = ProviderEgressBroker(
                sock_path,
                mode="reverse",
                reverse_upstream_url=scoped_base_url,
                api_key=key,
                handler_deadline_sec=float(timeout_sec),
            )
        else:
            broker = ProviderEgressBroker(
                sock_path,
                mode="connect",
                allowed_hosts=ALLOWED_COPILOT_HOSTS,
                handler_deadline_sec=float(timeout_sec),
            )
        broker.start()

        uid = os.getuid()
        gid = os.getgid()
        run_env = _docker_client_env()
        ws_mode = "ro" if workspace_ro else "rw"
        cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
            "--network=none",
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
        ]
        if auth_mode == "host_export":
            cmd.extend(
                [
                    "-e",
                    "HTTPS_PROXY=http://127.0.0.1:18080",
                    "-e",
                    "HTTP_PROXY=http://127.0.0.1:18080",
                    "-e",
                    "NO_PROXY=127.0.0.1,localhost",
                ]
            )
        # Mount ONLY explicit subdirectories (cfg is read-only; workspace is :ro in Track 1)
        cmd.extend(
            [
                "-v",
                f"{opencode_bin}:/usr/local/bin/opencode:ro",
                "-v",
                f"{scripts_dir}:/opt/bench:ro",
                "-v",
                f"{broker_dir}:/broker:rw",
                "-v",
                f"{work_dir}:/workspace:{ws_mode}",
                "-v",
                f"{home_dir}:/rt/home:rw",
                "-v",
                f"{xdg_cfg}:/rt/cfg:ro",
                "-v",
                f"{xdg_data}:/rt/data:rw",
                "-v",
                f"{xdg_state}:/rt/state:rw",
                "-v",
                f"{xdg_cache}:/rt/cache:rw",
                "-w",
                "/workspace",
                docker_image,
                "sh",
                "-c",
                'node /opt/bench/bridge.mjs 18080 /broker/egress.sock & BPID=$!; '
                'trap "kill $BPID 2>/dev/null || true" EXIT; '
                'sleep 0.15; '
                'exec /usr/local/bin/opencode run --standalone "--agent=$1" "--model=$2" --format=json --auto "$3"',
                "--",
                agent_name,
                model_id,
                prompt,
            ]
        )

        rc, out_txt, err_txt, timed_out, overflowed = _run_bounded_subprocess(
            cmd, env=run_env, timeout=timeout_sec
        )
        docker_err = overflowed or _is_docker_infra_failure(rc, err_txt)
        return rc, out_txt, err_txt, timed_out, docker_err, broker.request_count
    finally:
        teardown_ok = _force_remove_container(container_name)
        if broker is not None:
            broker.stop()
        if teardown_ok:
            shutil.rmtree(broker_dir, ignore_errors=True)
        else:
            raise ContainerTeardownError(f"Agent container {container_name} teardown unconfirmed")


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


def _import_host_auth_in_docker(
    *,
    opencode_bin: str,
    home_dir: Path,
    xdg_cfg: Path,
    xdg_data: Path,
    xdg_state: Path,
    xdg_cache: Path,
    auth_blob: str,
    docker_image: str,
) -> None:
    """Import host_export auth blob inside a --network=none container so host never touches SQLite."""
    container_name = f"gaia-bench-auth-{uuid.uuid4().hex[:12]}"
    uid = os.getuid()
    gid = os.getgid()
    cmd = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--name",
        container_name,
        "--network=none",
        "--user",
        f"{uid}:{gid}",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "-e",
        "HOME=/rt/home",
        "-e",
        "XDG_CONFIG_HOME=/rt/cfg",
        "-e",
        "XDG_DATA_HOME=/rt/data",
        "-e",
        "XDG_STATE_HOME=/rt/state",
        "-e",
        "XDG_CACHE_HOME=/rt/cache",
        "-v",
        f"{opencode_bin}:/usr/local/bin/opencode:ro",
        "-v",
        f"{home_dir}:/rt/home:rw",
        "-v",
        f"{xdg_cfg}:/rt/cfg:ro",
        "-v",
        f"{xdg_data}:/rt/data:rw",
        "-v",
        f"{xdg_state}:/rt/state:rw",
        "-v",
        f"{xdg_cache}:/rt/cache:rw",
        docker_image,
        "/usr/local/bin/opencode",
        "auth",
        "import",
        "--standalone",
    ]
    try:
        subprocess.run(
            cmd, env=_docker_client_env(), input=auth_blob, text=True, check=True, capture_output=True, timeout=30
        )
    finally:
        if not _force_remove_container(container_name):
            raise ContainerTeardownError(f"Auth import container {container_name} teardown unconfirmed")


def run_track1_trial(
    *,
    task: dict[str, Any],
    arm_id: str,
    model_id: str,
    rep: int,
    fingerprint: str,
    base_snapshot: Path,
    scripts_dir: Path,
    auth_mode: str,
    auth_blob: str | None,
    scoped_base_url: str | None,
    scoped_api_key_env: str,
    opencode_bin: str,
    timeout_sec: int,
    max_retries: int,
    raw_dir: Path,
    reviews_dir: Path,
    docker_image: str,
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
    slot_t0 = time.monotonic()

    for attempt in range(1, max_retries + 2):
        attempts = attempt
        tmp = Path(
            tempfile.mkdtemp(
                prefix=f"gp-{task['id'][:6]}-{arm_id[:6]}-{short_model(model_id)[:6]}-r{rep}-",
            )
        )
        teardown_confirmed = True
        try:
            home_dir = tmp / "home"
            xdg_cfg = tmp / "cfg"
            xdg_data = tmp / "data"
            xdg_state = tmp / "state"
            xdg_cache = tmp / "cache"
            work = tmp / "work"
            for d in (home_dir, xdg_cfg / "opencode" / "agents", xdg_data, xdg_state, xdg_cache):
                d.mkdir(parents=True, exist_ok=True)
            st_data = os.lstat(xdg_data)
            data_identity = (st_data.st_dev, st_data.st_ino)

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

            if auth_mode == "host_export":
                if not auth_blob:
                    raise RuntimeError("Missing auth_blob for host_export")
                _import_host_auth_in_docker(
                    opencode_bin=opencode_bin,
                    home_dir=home_dir,
                    xdg_cfg=xdg_cfg,
                    xdg_data=xdg_data,
                    xdg_state=xdg_state,
                    xdg_cache=xdg_cache,
                    auth_blob=auth_blob,
                    docker_image=docker_image,
                )

            rc, raw_stdout, _raw_stderr, timed_out, docker_infra, broker_reqs = _exec_opencode_turn(
                opencode_bin=opencode_bin,
                agent_name=arm["primary_agent"],
                model_id=model_id,
                prompt=prompt,
                work_dir=work,
                workspace_ro=True,
                home_dir=home_dir,
                xdg_cfg=xdg_cfg,
                xdg_data=xdg_data,
                xdg_state=xdg_state,
                xdg_cache=xdg_cache,
                scripts_dir=scripts_dir,
                auth_mode=auth_mode,
                scoped_base_url=scoped_base_url,
                scoped_api_key_env=scoped_api_key_env,
                timeout_sec=timeout_sec,
                docker_image=docker_image,
            )

            elapsed = round(time.monotonic() - slot_t0, 1)
            db_info, telemetry_ok = _collect_telemetry_from_staged_copy(
                data_dir=xdg_data,
                expected_data_identity=data_identity,
                default_model=model_id,
                docker_image=docker_image,
                scripts_dir=scripts_dir,
            )
            stdout_text, had_api_error, error_class = extract_stdout_text_and_errors(raw_stdout)
            if docker_infra:
                error_class = "DockerSandboxError"
            elif not telemetry_ok:
                error_class = error_class or "TelemetryCollectorError"

            # Score ONLY host-captured assistant stdout text (never agent-writable SQLite text)
            final_text = stdout_text
            cumulative_billed += db_info["billed_usd"]

            is_infra = (
                docker_infra
                or not telemetry_ok
                or (had_api_error and (db_info["steps"] == 0 or not final_text))
                or (rc != 0 and not final_text and not timed_out)
            )
            scored = score_review(final_text, task)

            review_text_out = final_text or ""
            review_sha = hashlib.sha256(review_text_out.encode("utf-8")).hexdigest()
            review_file_rel = review_filename_for(task["id"], arm_id, model_id, rep, fingerprint)
            write_text_nofollow(reviews_dir / review_file_rel, review_text_out, root_guard=raw_dir)

            outcome = "infra_error" if is_infra else ("pass" if scored["passed"] else "fail")
            last_rec = {
                "track": "track1_review",
                "fingerprint": fingerprint,
                "review_sha256": review_sha,
                "telemetry_source": "container_sqlite_unverified",
                "broker_requests": broker_reqs,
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
                "child_agents": db_info.get("child_agents") or {},
                "subagents": db_info["subagents"],
                "models": db_info["models"],
                "billed_usd": round(cumulative_billed, 4),
                "cache_hit_pct": db_info["cache_hit_pct"],
                "warm_cache_hit_pct": db_info["warm_cache_hit_pct"],
                "elapsed_sec": elapsed,
                **scored,
            }
            if not is_infra:
                return last_rec
        except ContainerTeardownError:
            teardown_confirmed = False
            scored = score_review("", task)
            last_rec = {
                "track": "track1_review",
                "fingerprint": fingerprint,
                "review_sha256": "",
                "telemetry_source": "container_sqlite_unverified",
                "broker_requests": 0,
                "task": task["id"],
                "is_clean": task["is_clean"],
                "arm": arm_id,
                "model": model_id,
                "model_short": short_model(model_id),
                "rep": rep,
                "attempts": attempts,
                "outcome": "infra_error",
                "timed_out": False,
                "rc": -1,
                "error_class": "ContainerTeardownError",
                "steps": 0,
                "kids": 0,
                "child_agents": {},
                "subagents": {},
                "models": {},
                "billed_usd": round(cumulative_billed, 4),
                "cache_hit_pct": 0.0,
                "warm_cache_hit_pct": 0.0,
                "elapsed_sec": round(time.monotonic() - slot_t0, 1),
                **scored,
            }
        finally:
            if teardown_confirmed:
                shutil.rmtree(tmp, ignore_errors=True)

        if attempt <= max_retries:
            time.sleep(min(15, 3 * attempt))

    return last_rec


def _run_verifier_cmd(
    cmd: list[str],
    *,
    verify_dir: Path,
    verify_deps_dir: Path,
    timeout: int,
    docker_image: str,
) -> tuple[bool, bool, str]:
    """Execute a verification command strictly in a --network=none --read-only Docker container."""
    container_name = f"gaia-bench-vfy-{uuid.uuid4().hex[:12]}"
    teardown_ok = True
    try:
        (verify_dir / "node_modules").mkdir(exist_ok=True)
        docker_cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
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
            f"{verify_deps_dir}:/verify/node_modules:ro",
            "-w",
            "/verify",
            docker_image,
            *cmd,
        ]
        rc, out_txt, err_txt, timed_out, overflowed = _run_bounded_subprocess(
            docker_cmd, env=_docker_client_env(), timeout=timeout
        )
        if timed_out:
            return False, False, "timed_out"
        if overflowed:
            return False, True, "output_overflow_error"
        if rc != 0 and _is_docker_infra_failure(rc, err_txt):
            return False, True, "docker_infra_error"
        return (
            rc == 0,
            False,
            out_txt if rc == 0 else (err_txt or out_txt)[-300:],
        )
    finally:
        teardown_ok = _force_remove_container(container_name)
        if not teardown_ok:
            raise ContainerTeardownError(f"Verifier container {container_name} teardown unconfirmed")


def verify_e2e_worktree(
    *,
    author_work: Path,
    before_hashes: dict[str, str],
    base_snapshot: Path,
    verify_deps_dir: Path,
    task: dict[str, Any],
    base_sha: str,
    docker_image: str,
) -> dict[str, Any]:
    """Audit scope via bounded host file inventory, copy validated regular files, and run sandboxed Jest + Vitest."""
    allowed_files = set(task.get("changed_files") or [])
    expected_paths = set(before_hashes) | allowed_files
    after_hashes, after_specials = snapshot_worktree_inventory(
        author_work, expected_paths=expected_paths, max_file_bytes=MAX_ARTIFACT_BYTES
    )
    touched = diff_worktree_inventories(before_hashes, after_hashes, after_specials)
    out_of_scope = sorted(touched - allowed_files)

    checks: dict[str, bool] = {}
    details: dict[str, str] = {}
    infra_error = False

    checks["contract:scope_only_changed_files"] = len(out_of_scope) == 0
    if out_of_scope:
        details["contract:scope_only_changed_files"] = f"out_of_scope:{','.join(out_of_scope[:5])}"

    verify_tmp = Path(tempfile.mkdtemp(prefix=f"gp-vfy-{task['id'][:6]}-"))
    teardown_confirmed = True
    try:
        verify_dir = verify_tmp / "repo"
        shutil.copytree(base_snapshot, verify_dir, symlinks=True)

        invalid_files: list[str] = []
        for rel in sorted(allowed_files):
            if not _copy_regular_file_nofollow(
                author_work / rel, author_work, verify_dir / rel, max_bytes=MAX_ARTIFACT_BYTES
            ):
                invalid_files.append(rel)
        checks["contract:author_files_valid"] = len(invalid_files) == 0
        if invalid_files:
            details["contract:author_files_valid"] = f"missing_symlink_or_oversized:{','.join(invalid_files)}"
            return {"ok": False, "infra_error": False, "checks": checks, "details": details}

        tests = task.get("e2e_tests") or {}
        for tf in [*(tests.get("jest") or []), *(tests.get("vitest") or [])]:
            raw = subprocess.check_output(["git", "-C", str(GAIA_REPO), "show", f"{base_sha}:{tf}"])
            dest = verify_dir / tf
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)

        for jf in tests.get("jest") or []:
            ok, is_infra, out = _run_verifier_cmd(
                ["./node_modules/.bin/jest", jf, "--coverage=false", "--runInBand"],
                verify_dir=verify_dir,
                verify_deps_dir=verify_deps_dir,
                timeout=120,
                docker_image=docker_image,
            )
            if is_infra:
                infra_error = True
            checks[f"jest:{jf}"] = ok
            if not ok:
                details[f"jest:{jf}"] = out

        vitest_base_cmd = [
            "./node_modules/.bin/vitest",
            "run",
            "--config",
            "vitest.config.mjs",
            "--configLoader",
            "native",
        ]
        for vf in tests.get("vitest") or []:
            ok, is_infra, out = _run_verifier_cmd(
                [*vitest_base_cmd, vf],
                verify_dir=verify_dir,
                verify_deps_dir=verify_deps_dir,
                timeout=120,
                docker_image=docker_image,
            )
            if is_infra:
                infra_error = True
            checks[f"vitest:{vf}"] = ok
            if not ok:
                details[f"vitest:{vf}"] = out

        tid = task["id"]
        if tid == "g1-babylon-override-safety":
            probe_spec = verify_dir / "tests/frontend/__g1_behavioral_contract.vitest.js"
            probe_spec.write_text(G1_BEHAVIORAL_VITEST, encoding="utf-8")
            ok, is_infra, out = _run_verifier_cmd(
                [*vitest_base_cmd, "tests/frontend/__g1_behavioral_contract.vitest.js"],
                verify_dir=verify_dir,
                verify_deps_dir=verify_deps_dir,
                timeout=90,
                docker_image=docker_image,
            )
            if is_infra:
                infra_error = True
            checks["behavior:g1_override_ui_and_a11y"] = ok
            if not ok:
                details["behavior:g1_override_ui_and_a11y"] = out
        elif tid == "g2-backup-jsonl-integrity":
            probe_spec = verify_dir / "tests/__g2_behavioral_contract.test.js"
            probe_spec.write_text(G2_BEHAVIORAL_JEST, encoding="utf-8")
            ok, is_infra, out = _run_verifier_cmd(
                ["./node_modules/.bin/jest", "tests/__g2_behavioral_contract.test.js", "--coverage=false", "--runInBand"],
                verify_dir=verify_dir,
                verify_deps_dir=verify_deps_dir,
                timeout=90,
                docker_image=docker_image,
            )
            if is_infra:
                infra_error = True
            checks["behavior:g2_observation_store_contracts"] = ok
            if not ok:
                details["behavior:g2_observation_store_contracts"] = out
        elif tid == "g3-keeper-ai-briefing-copy":
            probe_spec = verify_dir / "tests/frontend/__g3_behavioral_contract.vitest.js"
            probe_spec.write_text(G3_BEHAVIORAL_VITEST, encoding="utf-8")
            ok, is_infra, out = _run_verifier_cmd(
                [*vitest_base_cmd, "tests/frontend/__g3_behavioral_contract.vitest.js"],
                verify_dir=verify_dir,
                verify_deps_dir=verify_deps_dir,
                timeout=90,
                docker_image=docker_image,
            )
            if is_infra:
                infra_error = True
            checks["behavior:g3_briefing_dom_and_guards"] = ok
            if not ok:
                details["behavior:g3_briefing_dom_and_guards"] = out

        ok_all = (not infra_error) and all(checks.values()) and len(checks) > 0
        return {"ok": ok_all, "infra_error": infra_error, "checks": checks, "details": details}
    except ContainerTeardownError:
        teardown_confirmed = False
        return {"ok": False, "infra_error": True, "checks": checks, "details": details}
    finally:
        if teardown_confirmed:
            shutil.rmtree(verify_tmp, ignore_errors=True)


def prepare_validated_review_for_e2e(
    review_text: str, task: dict[str, Any], track1_rec: dict[str, Any]
) -> tuple[str | None, str | None, int]:
    """Validate Track 1 output and project blocking findings onto the exact 7 documented fields.

    Returns (projected_json_or_none, unusable_reason_or_none, blocking_count).
    """
    if track1_rec.get("outcome") == "infra_error":
        return None, "track1_infra_error", 0
    obj, err = extract_review_json(review_text)
    if obj is None:
        return None, f"unparseable_review:{err}", 0
    scored = score_review(review_text, task)
    if not scored["schema_valid"]:
        return None, "invalid_review_schema", 0
    if not scored["verdict_consistent"]:
        return None, "inconsistent_verdict", 0
    blocking = [
        {field: f[field] for field in REQUIRED_FINDING_FIELDS}
        for f in (obj.get("findings") or [])
        if str(f.get("severity") or "").strip().lower().replace("-", "_") in BLOCKING_SEVERITIES
    ]
    cleaned = json.dumps({"verdict": obj.get("verdict"), "findings": blocking}, indent=2)
    if len(cleaned) > MAX_REVIEW_FORWARD_CHARS:
        return None, "oversized_review", 0
    return cleaned, None, len(blocking)


def run_track2_e2e_trial(
    *,
    task: dict[str, Any],
    track1_rec: dict[str, Any],
    validated_json: str | None,
    unusable_reason: str | None,
    blocking_count: int,
    fingerprint: str,
    base_snapshot: Path,
    verify_deps_dir: Path,
    scripts_dir: Path,
    base_sha: str,
    auth_mode: str,
    auth_blob: str | None,
    scoped_base_url: str | None,
    scoped_api_key_env: str,
    opencode_bin: str,
    timeout_sec: int,
    docker_image: str,
) -> dict[str, Any]:
    """Feed validated Track 1 blocking findings to a fixed build author in an isolated container."""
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
    teardown_confirmed = True
    try:
        home_dir = tmp / "home"
        xdg_cfg = tmp / "cfg"
        xdg_data = tmp / "data"
        xdg_state = tmp / "state"
        xdg_cache = tmp / "cache"
        work = tmp / "work"
        for d in (home_dir, xdg_cfg / "opencode", xdg_data, xdg_state, xdg_cache):
            d.mkdir(parents=True, exist_ok=True)
        st_data = os.lstat(xdg_data)
        data_identity = (st_data.st_dev, st_data.st_ino)

        shutil.copytree(base_snapshot, work, symlinks=True)
        subprocess.run(["git", "apply", str(patch_path)], cwd=work, check=True)
        if auth_mode == "host_export":
            assert_no_workspace_plugins(work)

        tests = task.get("e2e_tests") or {}
        for tf in [*(tests.get("jest") or []), *(tests.get("vitest") or [])]:
            p = work / tf
            if p.exists():
                p.unlink()

        subprocess.run(["git", "init", "-q"], cwd=work, check=True)
        subprocess.run(["git", "config", "user.name", "Bench"], cwd=work, check=True)
        subprocess.run(["git", "config", "user.email", "bench@example.invalid"], cwd=work, check=True)
        subprocess.run(["git", "add", "."], cwd=work, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "pr-head"], cwd=work, check=True)
        before_hashes, _ = snapshot_worktree_inventory(work, max_file_bytes=MAX_ARTIFACT_BYTES)

        # For valid zero-blocker approve reviews, verify the unchanged PR head directly without
        # invoking the author so a reviewer that missed every defect cannot get credit for an unprompted fix.
        if blocking_count == 0:
            tv0 = time.monotonic()
            ver = verify_e2e_worktree(
                author_work=work,
                before_hashes=before_hashes,
                base_snapshot=base_snapshot,
                verify_deps_dir=verify_deps_dir,
                task=task,
                base_sha=base_sha,
                docker_image=docker_image,
            )
            verify_elapsed = round(time.monotonic() - tv0, 1)
            is_infra = bool(ver.get("infra_error"))
            outcome = "infra_error" if is_infra else ("pass" if ver["ok"] else "fail")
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
                "timed_out": False,
                "rc": 0,
                "error_class": "DockerSandboxError" if is_infra else "",
                "author_steps": 0,
                "reviewer_billed_usd": round(rev_cost, 4),
                "author_billed_usd": 0.0,
                "combined_billed_usd": round(rev_cost, 4),
                "author_elapsed_sec": 0.0,
                "verify_elapsed_sec": verify_elapsed,
                "combined_elapsed_sec": round(float(track1_rec["elapsed_sec"]) + verify_elapsed, 1),
            }

        t0 = time.monotonic()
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

        if auth_mode == "host_export":
            if not auth_blob:
                raise RuntimeError("Missing auth_blob for host_export")
            _import_host_auth_in_docker(
                opencode_bin=opencode_bin,
                home_dir=home_dir,
                xdg_cfg=xdg_cfg,
                xdg_data=xdg_data,
                xdg_state=xdg_state,
                xdg_cache=xdg_cache,
                auth_blob=auth_blob,
                docker_image=docker_image,
            )

        prompt = E2E_FIX_PROMPT_TEMPLATE.format(
            title=task["title"],
            pr_description=task["pr_description"],
            changed_files=", ".join(task["changed_files"]),
            review_json=validated_json,
        )

        rc, raw_stdout, _raw_stderr, timed_out, docker_infra, broker_reqs = _exec_opencode_turn(
            opencode_bin=opencode_bin,
            agent_name="build",
            model_id=E2E_AUTHOR_MODEL,
            prompt=prompt,
            work_dir=work,
            workspace_ro=False,
            home_dir=home_dir,
            xdg_cfg=xdg_cfg,
            xdg_data=xdg_data,
            xdg_state=xdg_state,
            xdg_cache=xdg_cache,
            scripts_dir=scripts_dir,
            auth_mode=auth_mode,
            scoped_base_url=scoped_base_url,
            scoped_api_key_env=scoped_api_key_env,
            timeout_sec=timeout_sec,
            docker_image=docker_image,
        )

        author_elapsed = round(time.monotonic() - t0, 1)
        db_info, telemetry_ok = _collect_telemetry_from_staged_copy(
            data_dir=xdg_data,
            expected_data_identity=data_identity,
            default_model=E2E_AUTHOR_MODEL,
            docker_image=docker_image,
            scripts_dir=scripts_dir,
        )
        _, had_api_error, error_class = extract_stdout_text_and_errors(raw_stdout)

        tv0 = time.monotonic()
        ver = verify_e2e_worktree(
            author_work=work,
            before_hashes=before_hashes,
            base_snapshot=base_snapshot,
            verify_deps_dir=verify_deps_dir,
            task=task,
            base_sha=base_sha,
            docker_image=docker_image,
        )
        verify_elapsed = round(time.monotonic() - tv0, 1)

        if docker_infra or ver.get("infra_error"):
            error_class = "DockerSandboxError"
        elif not telemetry_ok:
            error_class = error_class or "TelemetryCollectorError"

        is_infra = (
            docker_infra
            or not telemetry_ok
            or bool(ver.get("infra_error"))
            or (had_api_error and db_info["steps"] == 0)
        )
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
    except ContainerTeardownError:
        teardown_confirmed = False
        return {
            "track": "track2_e2e",
            "fingerprint": fingerprint,
            "task": task["id"],
            "arm": track1_rec["arm"],
            "reviewer_model": track1_rec["model"],
            "reviewer_model_short": track1_rec["model_short"],
            "author_model": E2E_AUTHOR_MODEL,
            "rep": track1_rec["rep"],
            "outcome": "infra_error",
            "e2e_passed": False,
            "unusable_review": None,
            "e2e_checks": {},
            "track1_recall": track1_rec["blocking_recall"],
            "track1_precision": track1_rec["blocking_precision"],
            "timed_out": False,
            "rc": -1,
            "error_class": "ContainerTeardownError",
            "author_steps": 0,
            "reviewer_billed_usd": round(rev_cost, 4),
            "author_billed_usd": 0.0,
            "combined_billed_usd": round(rev_cost, 4),
            "author_elapsed_sec": 0.0,
            "verify_elapsed_sec": 0.0,
            "combined_elapsed_sec": round(float(track1_rec["elapsed_sec"]), 1),
        }
    finally:
        if teardown_confirmed:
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
        "telemetry_source": str(rec.get("telemetry_source") or "container_sqlite_unverified"),
        "broker_requests": int(rec.get("broker_requests") or 0),
        "steps": int(rec.get("steps") or 0),
        "kids": int(rec.get("kids") or 0),
        "child_agents": _sanitize_subagents(rec.get("child_agents")),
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
    """Classify Arm D trial from actual named child sessions (falling back to subagents only when kids > 0)."""
    kids = int(rec.get("kids") or 0)
    if kids <= 0:
        return "zero_delegation"
    child_agents = rec.get("child_agents")
    source = child_agents if isinstance(child_agents, dict) and child_agents else (rec.get("subagents") or {})
    invoked = {k for k, v in source.items() if k in REQUIRED_PERSONA_SUBAGENTS and int(v) > 0}
    if invoked == REQUIRED_PERSONA_SUBAGENTS and kids >= len(REQUIRED_PERSONA_SUBAGENTS):
        return "all_7_personas_invoked"
    return "partial_delegation"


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
    safe_out = validate_out_dir(out_dir)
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
        clean_schema_fails = sum(1 for r in clean if not r.get("schema_valid"))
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
            "clean_schema_fails": clean_schema_fails,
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
        "schema_version": 5,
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
    safe_out.mkdir(parents=True, exist_ok=True)
    write_text_nofollow(
        safe_out / "summary.json",
        json.dumps(summary, indent=2) + "\n",
        root_guard=safe_out,
        mode=0o644,
    )

    def fmt_ci(ci: tuple[float, float] | None) -> str:
        return f"[{ci[0]*100:.0f}-{ci[1]*100:.0f}%]" if ci else "—"

    def fmt_cpp(v: float | None) -> str:
        return f"${v:.3f}" if v is not None else "—"

    md = [
        "# Gaia 7-Persona Reviewer Evaluation Report",
        "",
        f"- **Pinned Gaia Base:** `{gt['gaia_base_short']}` (`{gt['gaia_base_sha']}`)",
        "- **Runtime:** OpenCode `v2.5.1` (isolated per-trial XDG dirs & git worktrees, `--network=none` container sandbox + allowlisted provider broker, subagent-inclusive SQLite accounting)",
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
        md.extend(["", "## Track 2: End-to-End Review → Fix → Verify (Held-Out Gaia Jest + Behavioral UI/Contract Checks)", ""])
        md.append(
            f"- **Fixed Author Model:** `{E2E_AUTHOR_MODEL}` (anti-cheat orphan commit, held-out Gaia Jest suites + behavioral UI/contract checks)"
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

    write_text_nofollow(
        safe_out / "report.md",
        "\n".join(md) + "\n",
        root_guard=safe_out,
        mode=0o644,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Gaia 7-persona reviewer evaluation")
    parser.add_argument("--mode", choices=["track1", "track2", "both"], default="both")
    parser.add_argument("--arms", default=",".join(ARMS.keys()))
    parser.add_argument("--models", default=",".join(DEFAULT_MODELS))
    parser.add_argument("--e2e-models", default=None, help="Optional comma-separated subset of --models for Track 2")
    parser.add_argument("--tasks", default=None, help="Optional comma-separated task IDs")
    parser.add_argument("--k", type=int, default=2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--e2e-timeout", type=int, default=300)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--auth-mode", choices=["scoped_env", "host_export"], default="scoped_env")
    parser.add_argument("--allow-host-credentials", action="store_true", help="Required opt-in for --auth-mode host_export")
    parser.add_argument("--scoped-base-url", default=None, help="HTTPS upstream provider base URL for scoped_env")
    parser.add_argument("--scoped-api-key-env", default="BENCH_SCOPED_API_KEY")
    parser.add_argument("--docker-image", default=DEFAULT_DOCKER_IMAGE, help="Digest-pinned Docker image with git, node, and python3")
    parser.add_argument("--verify-deps-dir", type=Path, default=GAIA_REPO / "node_modules", help="Pinned Gaia node_modules snapshot for Track 2 verification")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output report directory (defaults to gitignored benchmarks/raw-runs/gaia-persona-latest)")
    parser.add_argument("--raw-dir", type=Path, default=None, help="Raw checkpoint/review dir strictly inside benchmarks/raw-runs/")
    parser.add_argument("--resume", action="store_true", help="Skip slots whose cached SHA-256 fingerprint matches current inputs")
    args = parser.parse_args()

    scoped_base_url = args.scoped_base_url or os.environ.get("BENCH_SCOPED_BASE_URL")
    if args.auth_mode == "host_export":
        if args.mode in ("track2", "both"):
            parser.error(
                "Security policy: --auth-mode host_export is forbidden for Track 2 (author processes untrusted review text); use brokered --auth-mode scoped_env."
            )
        if not args.allow_host_credentials:
            parser.error("Security policy: --auth-mode host_export requires explicit --allow-host-credentials opt-in.")
    if args.auth_mode == "scoped_env":
        if not scoped_base_url:
            parser.error("--auth-mode scoped_env requires --scoped-base-url or BENCH_SCOPED_BASE_URL.")
        try:
            scoped_base_url = validate_scoped_base_url(scoped_base_url)
        except ValueError as exc:
            parser.error(str(exc))

    try:
        args.docker_image = validate_docker_image_digest(args.docker_image)
    except ValueError as exc:
        parser.error(str(exc))

    def _parse_unique_csv(raw: str, flag_name: str) -> list[str]:
        items = [x.strip() for x in raw.split(",") if x.strip()]
        seen: set[str] = set()
        dups: list[str] = []
        for x in items:
            if x in seen:
                dups.append(x)
            seen.add(x)
        if dups:
            parser.error(f"Duplicate value(s) in {flag_name}: {', '.join(sorted(set(dups)))}")
        return items

    models = _parse_unique_csv(args.models, "--models")
    e2e_models = _parse_unique_csv(args.e2e_models, "--e2e-models") if args.e2e_models else list(models)
    if args.mode in ("both", "track2"):
        extra_e2e = [m for m in e2e_models if m not in models]
        if extra_e2e:
            parser.error(f"--e2e-models must be a subset of --models; unexpected: {', '.join(extra_e2e)}")

    # Strictly require Docker sandbox for both agent execution and Track 2 verification (no host fallback)
    docker_ok, docker_err = check_docker_sandbox_ready(args.docker_image)
    if not docker_ok:
        parser.error(
            f"Docker sandbox preflight failed ({docker_err}); sandboxed Docker execution is required for all tracks."
        )

    try:
        out_dir = validate_out_dir(args.out_dir)
        raw_dir = validate_raw_dir(args.raw_dir or raw_run_dir_for(out_dir))
    except ValueError as exc:
        parser.error(str(exc))

    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    verify_deps_dir = args.verify_deps_dir
    deps_digest = ""
    if args.mode in ("track2", "both"):
        try:
            verify_deps_dir, deps_digest = validate_verify_deps_dir(args.verify_deps_dir, base_sha=gt["gaia_base_sha"])
        except ValueError as exc:
            parser.error(str(exc))

    all_tasks = {t["id"]: t for t in gt["tasks"]}
    arm_ids = _parse_unique_csv(args.arms, "--arms")
    for a in arm_ids:
        if a not in ARMS:
            parser.error(f"Unknown arm: {a}")
    task_ids = _parse_unique_csv(args.tasks, "--tasks") if args.tasks else [t["id"] for t in gt["tasks"]]
    for tid in task_ids:
        if tid not in all_tasks:
            parser.error(f"Unknown task: {tid}")

    load_pricing()
    p_digest = pricing_file_digest()
    ep_id = endpoint_identity(scoped_base_url) if args.auth_mode == "scoped_env" else "copilot-connect-allowlist"

    auth_blob: str | None = None
    if args.auth_mode == "host_export":
        auth_blob = subprocess.check_output(["opencode", "auth", "export", "github-copilot"], text=True)

    cached_tar = BENCH_ROOT / ".cache" / OPENCODE_TARBALL_NAME
    run_tmp = Path(tempfile.mkdtemp(prefix="gaia-eval-shared-"))
    scripts_dir = run_tmp / "bench-scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    (scripts_dir / "bridge.mjs").write_text(_CONTAINER_BRIDGE_MJS, encoding="utf-8")
    (scripts_dir / "collect_telemetry.py").write_text(_CONTAINER_COLLECT_TELEMETRY_PY, encoding="utf-8")
    os.chmod(scripts_dir / "collect_telemetry.py", 0o755)

    raw_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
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
            (tid, a, m): compute_track1_fingerprint(
                all_tasks[tid],
                a,
                m,
                base_sha=gt["gaia_base_sha"],
                auth_mode=args.auth_mode,
                docker_image=args.docker_image,
                endpoint_id=ep_id,
                timeout_sec=args.timeout,
                max_retries=args.max_retries,
                pricing_digest=p_digest,
            )
            for tid in task_ids
            for a in arm_ids
            for m in models
        }

        track1_records: dict[tuple[str, str, str, int], dict[str, Any]] = {}
        if (args.resume or args.mode == "track2") and t1_log.is_file():
            raw_t1_bytes = read_regular_file_nofollow(t1_log, raw_dir, max_bytes=32 * 1024 * 1024)
            if raw_t1_bytes is None:
                raise SystemExit(f"Security policy: refusing invalid/symlinked checkpoint {t1_log}")
            for line in raw_t1_bytes.decode("utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                slot = (rec["task"], rec["arm"], rec["model"], int(rec["rep"]))
                exp_fp = t1_expected_fp.get((rec["task"], rec["arm"], rec["model"]))
                if exp_fp is not None and rec.get("fingerprint") == exp_fp:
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
                            scripts_dir=scripts_dir,
                            auth_mode=args.auth_mode,
                            auth_blob=auth_blob,
                            scoped_base_url=scoped_base_url,
                            scoped_api_key_env=args.scoped_api_key_env,
                            opencode_bin=opencode_bin,
                            timeout_sec=args.timeout,
                            max_retries=args.max_retries,
                            raw_dir=raw_dir,
                            reviews_dir=reviews_dir,
                            docker_image=args.docker_image,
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
                            write_text_nofollow(t1_log, json.dumps(rec) + "\n", root_guard=raw_dir, append=True)
                        print(
                            f"[T1 {done:03d}/{len(schedule)}] {rec['task']:32s} | {rec['model_short']:17s} | "
                            f"{rec['arm']:17s} r{rec['rep']} -> {rec['outcome'].upper():5s} "
                            f"rec={rec['blocking_recall']*100:5.1f}% prec={rec['blocking_precision']*100:5.1f}% "
                            f"steps={rec['steps']:2d} kids={rec['kids']} ${rec['billed_usd']:.3f} {rec['elapsed_sec']:5.1f}s",
                            flush=True,
                        )
        elif not t1_log.is_file():
            raise SystemExit(f"Track 2 requires existing {t1_log}")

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

            prepared_t2: dict[tuple[str, str, str, int], tuple[str | None, str | None, int, str]] = {}
            for slot in requested_t2_slots:
                tid, a, m, rep = slot
                t1_rec = track1_records[slot]
                t1_fp = str(t1_rec.get("fingerprint") or "")
                # Propagate Track 1 infra_error BEFORE checking review file existence/digest
                if t1_rec.get("outcome") == "infra_error":
                    vjson, ureason, bcount = None, "track1_infra_error", 0
                else:
                    derived_name = review_filename_for(tid, a, m, rep, t1_fp)
                    rbytes = read_regular_file_nofollow(reviews_dir / derived_name, reviews_dir)
                    expected_sha = str(t1_rec.get("review_sha256") or "")
                    if rbytes is None:
                        vjson, ureason, bcount = None, "missing_review_file", 0
                    elif not expected_sha or hashlib.sha256(rbytes).hexdigest() != expected_sha:
                        vjson, ureason, bcount = None, "review_digest_mismatch", 0
                    else:
                        review_text = rbytes.decode("utf-8", errors="replace")
                        vjson, ureason, bcount = prepare_validated_review_for_e2e(review_text, all_tasks[tid], t1_rec)
                fp2 = compute_track2_fingerprint(
                    all_tasks[tid],
                    t1_rec,
                    vjson,
                    ureason,
                    base_sha=gt["gaia_base_sha"],
                    auth_mode=args.auth_mode,
                    docker_image=args.docker_image,
                    endpoint_id=ep_id,
                    e2e_timeout=args.e2e_timeout,
                    pricing_digest=p_digest,
                    deps_digest=deps_digest,
                )
                prepared_t2[slot] = (vjson, ureason, bcount, fp2)

            if args.resume and t2_log.is_file():
                raw_t2_bytes = read_regular_file_nofollow(t2_log, raw_dir, max_bytes=32 * 1024 * 1024)
                if raw_t2_bytes is None:
                    raise SystemExit(f"Security policy: refusing invalid/symlinked checkpoint {t2_log}")
                for line in raw_t2_bytes.decode("utf-8").splitlines():
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    slot = (rec["task"], rec["arm"], rec["reviewer_model"], int(rec["rep"]))
                    if slot in prepared_t2 and rec.get("fingerprint") == prepared_t2[slot][3]:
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
                            blocking_count=prepared_t2[(tid, a, m, rep)][2],
                            fingerprint=prepared_t2[(tid, a, m, rep)][3],
                            base_snapshot=base_snapshot,
                            verify_deps_dir=verify_deps_dir,
                            scripts_dir=scripts_dir,
                            base_sha=gt["gaia_base_sha"],
                            auth_mode=args.auth_mode,
                            auth_blob=auth_blob,
                            scoped_base_url=scoped_base_url,
                            scoped_api_key_env=args.scoped_api_key_env,
                            opencode_bin=opencode_bin,
                            timeout_sec=args.e2e_timeout,
                            docker_image=args.docker_image,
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
                            write_text_nofollow(t2_log, json.dumps(rec) + "\n", root_guard=raw_dir, append=True)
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
            out_dir=out_dir,
        )
        print(f"\nWrote report: {out_dir / 'report.md'} (raw logs: {raw_dir})")
        return 0
    finally:
        shutil.rmtree(run_tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
