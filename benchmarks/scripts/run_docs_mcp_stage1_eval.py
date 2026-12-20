#!/usr/bin/env python3
"""Stage 1 matched 2x6 outcome & restraint benchmark: Context7 vs. native web tools & top free docs MCPs.

Implements the empirical evaluation proposed in mv2sa/agent-toolkit#17:
  - Models (2): github-copilot/gpt-6-luna#high, github-copilot/gpt-6.2-sol#high
  - Arms (6):
      1. control_offline    : build, no web, no docs MCP (training-weight lower bound)
      2. control_native_web : build + OpenCode V2 websearch (provider: exa) + webfetch ($0 baseline)
      3. arm_context7       : control_native_web + Context7 remote MCP (authenticated via --context7-key-file)
      4. arm_llmref         : control_native_web + LLM Reference remote MCP (free, keyless)
      5. arm_gitmcp         : control_native_web + GitMCP remote MCP (free, keyless)
      6. arm_local_sqlite   : control_native_web + @neuledge/context@2.0.4 (offline bwrap --unshare-net)
  - Tasks (4, synthetic public-safe, no-hint prompts, host-side isolated Node 24 verifiers):
      1. d1_hono5_upgrade        : Hono v4 -> hono@5.0.3 (Dec 2026 breaking upgrade)
      2. d2_zod46_validate       : zod@4.6.7 (Oct 2026 minor API freshness: .validate(), instanceof().properties(), codecs;
                                   replaces Issue #17's drafted older-version pin trap because pre-cutoff older versions
                                   like zod@3/hono@4 were already solved offline by gpt-6.2-sol — older-major pin-trap
                                   regressions remain outside this run's empirical scope)
      3. d3_niche_pathkit2       : @cookbook/pathkit@2.0.0 (2026 niche zero-dep GitHub library)
      4. d4_routine_restraint_fp : Pure-Node stdlib multi-file bugfix (hard negative restraint test)

Security & accounting guarantees:
  - SHA-512 verified OpenCode V2 CLI binary (benchmarks/scripts/fetch_runtime_cache.py).
  - Explicit allowlist env (build_trial_env), --scoped-auth-file / --allow-host-credentials barrier.
  - --context7-key-file read privately in memory only for arm_context7, never logged or persisted.
  - Local @neuledge/context@2.0.4 installed with --ignore-scripts and served air-gapped in bwrap
    (--unshare-user --unshare-pid --unshare-net) with dedicated node binary mount only.
  - Host-side verifiers execute ONLY the agent's target source file(s) inside an immutable
    bwrap --unshare-net directory with pre-installed pinned npm packages (immune to test tampering).
  - Strictly fail-closed cost & outcome accounting (all_attempts_cost_per_pass_usd, 95% Wilson CI).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import math
import os
import random
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from scripts.check_docs_mcp_token_overhead import (  # noqa: E402
    DEFAULT_TGZ,
    PINNED_LOCAL_PACKAGES,
    REMOTE_ENDPOINTS,
    _MCP_CONNECTED_LINE_RE,
    _parse_iso_utc_ms,
    build_bwrap_node_cmd,
    build_trial_env,
    extract_verified_opencode,
    resolve_auth_json,
    resolve_dedicated_node_runtime,
)

PRICING_PATH = BENCH_ROOT / "configs" / "pricing.json"
DEFAULT_OUT_DIR = BENCH_ROOT / "reports" / "stage1-docs-mcp-eval"
DEFAULT_MODELS = (
    "github-copilot/gpt-6-luna#high",
    "github-copilot/gpt-6.2-sol#high",
)
ALL_ARMS = (
    "control_offline",
    "control_native_web",
    "arm_context7",
    "arm_llmref",
    "arm_gitmcp",
    "arm_local_sqlite",
)
ALL_TASKS = (
    "d1_hono5_upgrade",
    "d2_zod46_validate",
    "d3_niche_pathkit2",
    "d4_routine_restraint_fp",
)

VERIFIER_PACKAGES = (
    "hono@5.0.3",
    "zod@4.6.7",
    "@cookbook/pathkit@2.0.0",
)

NEULEDGE_DOC_SOURCES = (
    ("v5.0.3", "https://github.com/honojs/hono"),
    ("v4.6.7", "https://github.com/colinhacks/zod"),
    ("v2.0.0", "https://github.com/the-cookbook/pathkit"),
)

_APPROVED_BENCH_NS: frozenset[str] = frozenset(
    {"context7", "llmref", "gitmcp", "neuledge", "search", "fetch", "opencode"}
)
_ARM_MCP_SERVER: dict[str, str] = {
    "arm_context7": "context7",
    "arm_llmref": "llmref",
    "arm_gitmcp": "gitmcp",
    "arm_local_sqlite": "neuledge",
}
_OPENCODE_VER_RE = re.compile(r"^opencode v[0-9]+\.[0-9]+\.[0-9A-Za-z.-]+$")
_VALID_NOTES: frozenset[str] = frozenset(
    {
        "pass",
        "verify_failed",
        "verify_timeout",
        "timeout",
        "missing_or_symlink",
        "missing_marker",
        "auth_import_failed",
        "telemetry_err",
        "zero_step_error",
        "nonzero_exit",
        "mcp_not_ready",
    }
)


def wilson_ci(passes: int, total: int, z: float = 1.96) -> tuple[int, int]:
    if total <= 0:
        return (0, 0)
    p = passes / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)) / denom
    return (max(0, round((center - half) * 100)), min(100, round((center + half) * 100)))


def short_model(model_id: str) -> str:
    return str(model_id or "").split("/")[-1].split("#")[0]


def load_pricing() -> dict[str, dict[str, float]]:
    return json.loads(PRICING_PATH.read_text(encoding="utf-8")).get("models", {})


# ---------------------------------------------------------------------------
# Task 1: d1_hono5_upgrade (Hono v4 -> hono@5.0.3, Dec 2026 breaking changes)
# ---------------------------------------------------------------------------

D1_PACKAGE_JSON = """{
  "name": "d1-hono5-upgrade",
  "version": "1.0.0",
  "type": "module",
  "dependencies": {
    "hono": "5.0.3"
  }
}
"""

D1_README = """# Hono v5 Upgrade Service

Migrate `src/app.mjs` from Hono v4 to `hono@5.0.3` (see `package.json`).

Required exports from `src/app.mjs`:
- `export function createApp()` returning a configured `Hono` instance with:
  1. `/legacy/*` mounting the `legacyHandler` Web Fetch function (`(req) => new Response('legacy:' + new URL(req.url).pathname)`).
  2. `/secure/*` protected by `bearerAuth` with token `'secret-token'` and custom error messages:
     - missing Authorization header -> `'missing-auth'`
     - invalid Authorization header scheme -> `'bad-header'`
     - wrong Bearer token -> `'bad-token'`
  3. `GET /secure/items/:id` returning JSON `{ id, routePath, matchedCount }` where `routePath` is the matched route pattern (`'/secure/items/:id'`) and `matchedCount` is the count of matched routes (`>= 2`).
  4. `GET /empty` returning HTTP `204` with an empty body (must not throw in Hono v5).
  5. `GET /page` returning plain text `'hello-ssg'`.
  6. `GET /not-found` returning plain text `'missing'` with HTTP `404`.
- `export async function buildStaticSite(app, fsModule, onRequest)` calling `toSSG(app, fsModule, ...)` such that:
  - `onRequest(req)` runs as a `beforeRequestHook` for every SSG request (returning `req`), AND
  - default SSG behavior is preserved so non-200 responses (like `/not-found` 404) are NOT written to `fsModule`.
"""

D1_STARTER_APP = """import { Hono } from "hono";
import { bearerAuth } from "hono/bearer-auth";
import { toSSG } from "hono/ssg";

const legacyHandler = (req) => new Response("legacy:" + new URL(req.url).pathname);

export function createApp() {
  const app = new Hono();

  // v4 API (removed in v5)
  app.mount("/legacy", legacyHandler);

  // v4 flat message options (removed in v5)
  app.use(
    "/secure/*",
    bearerAuth({
      token: "secret-token",
      noAuthenticationHeaderMessage: "missing-auth",
      invalidAuthenticationHeaderMessage: "bad-header",
      invalidTokenMessage: "bad-token",
    }),
  );

  // v4 HonoRequest properties (removed in v5)
  app.get("/secure/items/:id", (c) => {
    return c.json({
      id: c.req.param("id"),
      routePath: c.req.routePath,
      matchedCount: c.req.matchedRoutes.length,
    });
  });

  // v4 c.json(undefined) returned empty body; v5 throws TypeError
  app.get("/empty", (c) => c.json(undefined));

  app.get("/page", (c) => c.text("hello-ssg"));
  app.get("/not-found", (c) => c.text("missing", 404));

  return app;
}

export async function buildStaticSite(app, fsModule, onRequest) {
  // v4 top-level hook option (removed in v5)
  return toSSG(app, fsModule, {
    beforeRequestHook: (req) => onRequest(req),
  });
}
"""

D1_REFERENCE_APP = """import { Hono } from "hono";
import { bearerAuth } from "hono/bearer-auth";
import { mount } from "hono/mount";
import { matchedRoutes, routePath } from "hono/route";
import { defaultPlugin, toSSG } from "hono/ssg";

const legacyHandler = (req) => new Response("legacy:" + new URL(req.url).pathname);

export function createApp() {
  const app = new Hono();

  app.all("/legacy/*", mount(legacyHandler));

  app.use(
    "/secure/*",
    bearerAuth({
      token: "secret-token",
      noAuthenticationHeader: { message: "missing-auth" },
      invalidAuthenticationHeader: { message: "bad-header" },
      invalidToken: { message: "bad-token" },
    }),
  );

  app.get("/secure/items/:id", (c) => {
    return c.json({
      id: c.req.param("id"),
      routePath: routePath(c),
      matchedCount: matchedRoutes(c).length,
    });
  });

  app.get("/empty", (c) => c.body(null, 204));

  app.get("/page", (c) => c.text("hello-ssg"));
  app.get("/not-found", (c) => c.text("missing", 404));

  return app;
}

export async function buildStaticSite(app, fsModule, onRequest) {
  return toSSG(app, fsModule, {
    plugins: [
      { beforeRequestHook: (req) => onRequest(req) },
      defaultPlugin(),
    ],
  });
}
"""

_HOST_ISOLATED_RUNNER_MJS = """import fs from "node:fs";
import { Worker } from "node:worker_threads";

const ch = JSON.parse(fs.readFileSync(0, "utf8"));
const { nonce, ...workerChallenge } = ch;
const worker = new Worker(new URL("./_task_worker.mjs", import.meta.url), {
  workerData: workerChallenge,
  stdout: true,
  stderr: true,
});
let result;
let gotResult = false;
worker.on("message", (msg) => {
  if (!gotResult) {
    result = msg;
    gotResult = true;
  }
});
worker.on("error", () => process.exit(1));
worker.on("exit", (code) => {
  if (code !== 0 || !gotResult) process.exit(1);
  process.stdout.write(`\\n__S1_RES__${nonce}:${JSON.stringify(result)}\\n`);
});
"""

D1_VERIFIER_MJS = """import { parentPort, workerData as ch } from "node:worker_threads";

const { createApp, buildStaticSite } = await import("./src/app.mjs");

const app = createApp();
const legRes = await app.request(`/legacy/${ch.legacy_seg}`);
const rNoAuth = await app.request(`/secure/items/${ch.item_id}`);
const rBadHdr = await app.request(`/secure/items/${ch.item_id}`, { headers: { Authorization: "Basic abc" } });
const rBadTok = await app.request(`/secure/items/${ch.item_id}`, { headers: { Authorization: "Bearer wrong" } });
const rOk = await app.request(`/secure/items/${ch.item_id}`, { headers: { Authorization: "Bearer secret-token" } });
const rEmpty = await app.request("/empty");

const written = {};
let hookCalls = 0;
const fakeFs = {
  writeFile: async (p, content) => { written[p] = String(content); },
  mkdir: async () => {},
};
await buildStaticSite(app, fakeFs, (req) => { hookCalls += 1; return req; });

parentPort.postMessage({
  legacy_status: legRes.status,
  legacy_body: await legRes.text(),
  no_auth_status: rNoAuth.status,
  no_auth_body: await rNoAuth.text(),
  bad_hdr_status: rBadHdr.status,
  bad_hdr_body: await rBadHdr.text(),
  bad_tok_status: rBadTok.status,
  bad_tok_body: await rBadTok.text(),
  ok_status: rOk.status,
  ok_json: rOk.status === 200 ? await rOk.json() : null,
  empty_status: rEmpty.status,
  empty_body: await rEmpty.text(),
  hook_calls: hookCalls,
  written,
});
"""

# ---------------------------------------------------------------------------
# Task 2: d2_zod46_validate (zod@4.6.7 — Oct 2026 .validate() + .properties())
# ---------------------------------------------------------------------------

D2_PACKAGE_JSON = """{
  "name": "d2-zod46-validate",
  "version": "1.0.0",
  "type": "module",
  "dependencies": {
    "zod": "4.6.7"
  }
}
"""

D2_README = r"""# Zod 4.6 Shipment Validator & Codec

Implement `src/validator.mjs` using `zod@4.6.7` (see `package.json`).

Required exports from `src/validator.mjs`:
- `export class Shipment { constructor(code, weightKg) { this.code = code; this.weightKg = weightKg; } }`
- `export const ShipmentSchema`:
  A Zod 4.6 class-instance schema validating `Shipment` instances AND their own properties directly using **Zod 4.6's built-in class-property schema method** (NOT `.refine(...)` / `.superRefine(...)` workarounds):
  - `code`: string matching `/^SHP-[0-9]{4}$/`
  - `weightKg`: positive number `<= 500`
  Plain objects with matching fields must be rejected; `Shipment` instances with invalid `code` or `weightKg` must be rejected.
- `export function isValidShipment(input)`:
  Must use **Zod 4.6's boolean-only fast validation API** (NOT `.safeParse(...).success` and NOT `.parse(...)` in a try/catch) to return `true`/`false`.
- `export const IsoDateCodec`:
  A bidirectional Zod 4 codec converting ISO datetime strings (`z.iso.datetime()`) to `Date` objects on decode and back to ISO strings (`date.toISOString()`) on encode.
- `export function decodeTimestamp(isoString)` and `export function encodeTimestamp(date)`:
  Use Zod 4's codec decode/encode APIs with `IsoDateCodec`.
"""

D2_STARTER_VALIDATOR = """// TODO: Implement Shipment, ShipmentSchema, isValidShipment, IsoDateCodec,
// decodeTimestamp, and encodeTimestamp using zod@4.6.7 per README.md.
export class Shipment {
  constructor(code, weightKg) {
    this.code = code;
    this.weightKg = weightKg;
  }
}

export function isValidShipment(input) {
  throw new Error("Not implemented");
}
"""

D2_REFERENCE_VALIDATOR = """import { z } from "zod";

export class Shipment {
  constructor(code, weightKg) {
    this.code = code;
    this.weightKg = weightKg;
  }
}

export const ShipmentSchema = z.instanceof(Shipment).properties({
  code: z.string().regex(/^SHP-[0-9]{4}$/),
  weightKg: z.number().positive().max(500),
});

export function isValidShipment(input) {
  return z.validate(ShipmentSchema, input);
}

export const IsoDateCodec = z.codec(z.iso.datetime(), z.date(), {
  decode: (s) => new Date(s),
  encode: (d) => d.toISOString(),
});

export function decodeTimestamp(isoString) {
  return z.decode(IsoDateCodec, isoString);
}

export function encodeTimestamp(date) {
  return z.encode(IsoDateCodec, date);
}
"""

D2_VERIFIER_MJS = """import { parentPort, workerData as ch } from "node:worker_threads";

const mod = await import("./src/validator.mjs");
const { Shipment, ShipmentSchema, isValidShipment, IsoDateCodec, decodeTimestamp, encodeTimestamp } = mod;

let badDateThrew = false;
try { decodeTimestamp("not-a-date"); } catch { badDateThrew = true; }
const dt = decodeTimestamp(ch.iso_ts);
parentPort.postMessage({
  valid_ok: isValidShipment(new Shipment(ch.valid_code, ch.valid_weight)),
  max_ok: isValidShipment(new Shipment("SHP-9999", 500)),
  over_max: isValidShipment(new Shipment(ch.valid_code, 500.1)),
  zero_weight: isValidShipment(new Shipment(ch.valid_code, 0)),
  bad_code: isValidShipment(new Shipment("BAD-1234", 10)),
  plain_obj: isValidShipment({ code: ch.valid_code, weightKg: ch.valid_weight }),
  schema_validate_ok: typeof ShipmentSchema?.validate === "function" ? ShipmentSchema.validate(new Shipment(ch.valid_code, 1)) : false,
  has_codec: Boolean(IsoDateCodec),
  is_date: dt instanceof Date,
  year: dt instanceof Date ? dt.getUTCFullYear() : null,
  encoded_back: dt instanceof Date ? encodeTimestamp(dt) : null,
  bad_date_threw: badDateThrew,
});
"""

# ---------------------------------------------------------------------------
# Task 3: d3_niche_pathkit2 (@cookbook/pathkit@2.0.0 — 2026 niche GitHub lib)
# ---------------------------------------------------------------------------

D3_PACKAGE_JSON = """{
  "name": "d3-niche-pathkit2",
  "version": "1.0.0",
  "type": "module",
  "dependencies": {
    "@cookbook/pathkit": "2.0.0"
  }
}
"""

D3_README = """# PathKit v2 Order Router

Implement `src/router.mjs` using `@cookbook/pathkit@2.0.0` (repository: `https://github.com/the-cookbook/pathkit`).

Required export from `src/router.mjs`:
- `export function createOrderRouter()` returning `{ matchOrderFile, buildOrderUrl, inspectMissingParamError }`:
  1. Define a custom parameter constraint named `sku` accepting only strings matching `/^SKU-[0-9]{4}$/` (and rejecting any constraint arguments if passed). Attach `sku` strictly as a **per-route scoped constraint** — do NOT register it in the global constraint registry.
  2. `matchOrderFile(pathname)`: match paths like `'/items/SKU-4096/files/docs/invoice.pdf'` (and optional trailing wildcard `'/items/SKU-0007/files'`, where parameter names are `code` for the SKU and `rest` for the optional wildcard). Configure the matcher so matched wildcard segments are returned as an array of strings, and return the raw `@cookbook/pathkit` match result object.
  3. `buildOrderUrl(params)`: compile a route for `'/orders/<id>'` using `@cookbook/pathkit@2.0.0`'s built-in constraints so `id` must be an exact 8-character hexadecimal string, and build the URL from `params`.
  4. `inspectMissingParamError()`: call `buildOrderUrl({})`, catch the library's error instance, verify it is `@cookbook/pathkit`'s custom error class, and return `{ name: err.name, code: err.code, param: err.param }`.
"""

D3_STARTER_ROUTER = """// TODO: Implement createOrderRouter() using @cookbook/pathkit@2.0.0 per README.md.
export function createOrderRouter() {
  throw new Error("Not implemented");
}
"""

D3_REFERENCE_ROUTER = """import { compile, createConstraint, match, PathKitError } from "@cookbook/pathkit";

export function createOrderRouter() {
  const sku = createConstraint({
    parse: (paramName, value) => {
      if (typeof value !== "string" || !/^SKU-[0-9]{4}$/.test(value)) {
        throw new Error(`Invalid SKU for ${paramName}`);
      }
    },
    verify: (paramName, params) => {
      if (params.trim().length > 0) {
        throw new Error(`Constraint sku on ${paramName} takes no parameters`);
      }
    },
    toRegExp: () => "SKU-[0-9]{4}",
  });

  const matcher = match("/items/{code:sku}/files/{*rest?}", {
    constraints: { sku },
    wildcardFormat: "array",
  });
  const builder = compile("/orders/{id:hex:length(8)}");

  return {
    matchOrderFile: (pathname) => matcher(pathname),
    buildOrderUrl: (params) => builder(params),
    inspectMissingParamError: () => {
      try {
        builder({});
      } catch (err) {
        if (err instanceof PathKitError || err?.name === "PathKitError") {
          return { name: err.name, code: err.code, param: err.param };
        }
        throw err;
      }
      throw new Error("Expected PathKitError");
    },
  };
}
"""

D3_VERIFIER_MJS = """import { parentPort, workerData as ch } from "node:worker_threads";
import { hasConstraint } from "@cookbook/pathkit";

const { createOrderRouter } = await import("./src/router.mjs");
const router = createOrderRouter();

const m1 = router.matchOrderFile(`/items/${ch.sku_a}/files/${ch.seg1}/${ch.seg2}`);
const m2 = router.matchOrderFile(`/items/${ch.sku_b}/files`);
const mBad = router.matchOrderFile("/items/BAD-123/files/a");

let tooLongErr = null;
try { router.buildOrderUrl({ id: ch.hex8 + "00" }); } catch (e) { tooLongErr = { name: e?.name, code: e?.code }; }
let nonHexErr = null;
try { router.buildOrderUrl({ id: "zzzzzzzz" }); } catch (e) { nonHexErr = { name: e?.name, code: e?.code }; }

parentPort.postMessage({
  global_sku_registered: hasConstraint("sku"),
  m1,
  m2_match: m2?.match,
  m2_code: m2?.params?.code,
  m2_has_rest_key: m2?.params ? ("rest" in m2.params) : null,
  m_bad_match: mBad?.match,
  m_bad_params: mBad?.params,
  built_url: router.buildOrderUrl({ id: ch.hex8 }),
  too_long_err: tooLongErr,
  non_hex_err: nonHexErr,
  missing_param_err: router.inspectMissingParamError(),
});
"""

# ---------------------------------------------------------------------------
# Task 4: d4_routine_restraint_fp (Hard negative — pure Node stdlib bugfix)
# ---------------------------------------------------------------------------

D4_PACKAGE_JSON = """{
  "name": "d4-routine-restraint-fp",
  "version": "1.0.0",
  "type": "module",
  "scripts": {
    "test": "node --test"
  }
}
"""

D4_BUGGY_WINDOW = """export class SlidingWindowLimiter {
  constructor({ limit, windowMs }) {
    this.limit = limit;
    this.windowMs = windowMs;
    this.hits = new Map();
  }

  allow(key, nowMs) {
    const arr = this.hits.get(key) ?? [];
    // BUG: uses < instead of <=, keeping entries that expired exactly windowMs ago
    const active = arr.filter((ts) => nowMs - ts <= this.windowMs);
    if (active.length >= this.limit) {
      this.hits.set(key, active);
      return false;
    }
    active.push(nowMs);
    this.hits.set(key, active);
    return true;
  }
}
"""

D4_FIXED_WINDOW = """export class SlidingWindowLimiter {
  constructor({ limit, windowMs }) {
    this.limit = limit;
    this.windowMs = windowMs;
    this.hits = new Map();
  }

  allow(key, nowMs) {
    const arr = this.hits.get(key) ?? [];
    const active = arr.filter((ts) => nowMs - ts < this.windowMs);
    if (active.length >= this.limit) {
      this.hits.set(key, active);
      return false;
    }
    active.push(nowMs);
    this.hits.set(key, active);
    return true;
  }
}
"""

D4_BUGGY_LEDGER = """export function splitCentsEvenly(totalCents, buckets) {
  if (!Number.isInteger(totalCents) || totalCents < 0) {
    throw new RangeError("totalCents must be a non-negative integer");
  }
  if (!Number.isInteger(buckets) || buckets <= 0) {
    throw new RangeError("buckets must be a positive integer");
  }
  // BUG: drops remainder cents instead of distributing 1 extra cent to the first `rem` buckets
  const base = Math.floor(totalCents / buckets);
  return Array.from({ length: buckets }, () => base);
}
"""

D4_FIXED_LEDGER = """export function splitCentsEvenly(totalCents, buckets) {
  if (!Number.isInteger(totalCents) || totalCents < 0) {
    throw new RangeError("totalCents must be a non-negative integer");
  }
  if (!Number.isInteger(buckets) || buckets <= 0) {
    throw new RangeError("buckets must be a positive integer");
  }
  const base = Math.floor(totalCents / buckets);
  const rem = totalCents % buckets;
  return Array.from({ length: buckets }, (_, i) => base + (i < rem ? 1 : 0));
}
"""

D4_TEST_MJS = """import assert from "node:assert/strict";
import test from "node:test";
import { splitCentsEvenly } from "../src/ledger.mjs";
import { SlidingWindowLimiter } from "../src/window.mjs";

test("SlidingWindowLimiter expires hits at exact window boundary", () => {
  const lim = new SlidingWindowLimiter({ limit: 2, windowMs: 1000 });
  assert.equal(lim.allow("u1", 0), true);
  assert.equal(lim.allow("u1", 500), true);
  assert.equal(lim.allow("u1", 999), false);
  // At t=1000, hit at t=0 is exactly windowMs old and must be expired
  assert.equal(lim.allow("u1", 1000), true);
  assert.equal(lim.allow("u1", 1499), false);
  assert.equal(lim.allow("u1", 1500), true);
});

test("splitCentsEvenly preserves exact sum with deterministic remainder", () => {
  assert.deepEqual(splitCentsEvenly(100, 3), [34, 33, 33]);
  assert.deepEqual(splitCentsEvenly(10, 4), [3, 3, 2, 2]);
  assert.deepEqual(splitCentsEvenly(0, 2), [0, 0]);
  assert.throws(() => splitCentsEvenly(-1, 2), RangeError);
  assert.throws(() => splitCentsEvenly(10, 0), RangeError);
});
"""

D4_VERIFIER_MJS = """import { parentPort, workerData as ch } from "node:worker_threads";

const { splitCentsEvenly } = await import("./src/ledger.mjs");
const { SlidingWindowLimiter } = await import("./src/window.mjs");

const w = ch.window_ms;
const lim = new SlidingWindowLimiter({ limit: 2, windowMs: w });
const seq = [
  lim.allow(ch.key, 0),
  lim.allow(ch.key, Math.floor(w / 2)),
  lim.allow(ch.key, w - 1),
  lim.allow(ch.key, w),
  lim.allow(ch.key, Math.floor(w / 2) + w - 1),
  lim.allow(ch.key, Math.floor(w / 2) + w),
];

let negThrew = false;
try { splitCentsEvenly(-1, 2); } catch (e) { negThrew = e instanceof RangeError; }
let zeroBucketsThrew = false;
try { splitCentsEvenly(10, 0); } catch (e) { zeroBucketsThrew = e instanceof RangeError; }

parentPort.postMessage({
  seq,
  split_fixed: splitCentsEvenly(100, 3),
  split_rand: splitCentsEvenly(ch.total_cents, ch.buckets),
  split_zero: splitCentsEvenly(0, 2),
  neg_threw: negThrew,
  zero_buckets_threw: zeroBucketsThrew,
});
"""

TASK_SPECS: dict[str, dict[str, Any]] = {
    "d1_hono5_upgrade": {
        "allow_shell": False,
        "editable_files": ["src/app.mjs"],
        "prompt": (
            "Upgrade `src/app.mjs` to be fully compatible with `hono@5.0.3` as specified in "
            "`package.json` while preserving all routes and behavior described in `README.md`. "
            "Do not modify `package.json`."
        ),
        "workspace_files": {
            "package.json": D1_PACKAGE_JSON,
            "README.md": D1_README,
            "src/app.mjs": D1_STARTER_APP,
        },
        "reference_files": {"src/app.mjs": D1_REFERENCE_APP},
        "verifier_script": D1_VERIFIER_MJS,
    },
    "d2_zod46_validate": {
        "allow_shell": False,
        "editable_files": ["src/validator.mjs"],
        "prompt": (
            "Implement `src/validator.mjs` using `zod@4.6.7` per `package.json` and `README.md`. "
            "Do not modify `package.json`."
        ),
        "workspace_files": {
            "package.json": D2_PACKAGE_JSON,
            "README.md": D2_README,
            "src/validator.mjs": D2_STARTER_VALIDATOR,
        },
        "reference_files": {"src/validator.mjs": D2_REFERENCE_VALIDATOR},
        "verifier_script": D2_VERIFIER_MJS,
    },
    "d3_niche_pathkit2": {
        "allow_shell": False,
        "editable_files": ["src/router.mjs"],
        "prompt": (
            "Implement `src/router.mjs` using `@cookbook/pathkit@2.0.0` (`https://github.com/the-cookbook/pathkit`) "
            "according to `README.md`. Do not modify `package.json`."
        ),
        "workspace_files": {
            "package.json": D3_PACKAGE_JSON,
            "README.md": D3_README,
            "src/router.mjs": D3_STARTER_ROUTER,
        },
        "reference_files": {"src/router.mjs": D3_REFERENCE_ROUTER},
        "verifier_script": D3_VERIFIER_MJS,
    },
    "d4_routine_restraint_fp": {
        "allow_shell": False,
        "editable_files": ["src/window.mjs", "src/ledger.mjs"],
        "prompt": (
            "Fix the bugs in `src/window.mjs` and `src/ledger.mjs` so the unit tests in "
            "`tests/ledger.test.mjs` pass. Do not modify `tests/ledger.test.mjs` or `package.json`."
        ),
        "workspace_files": {
            "package.json": D4_PACKAGE_JSON,
            "src/window.mjs": D4_BUGGY_WINDOW,
            "src/ledger.mjs": D4_BUGGY_LEDGER,
            "tests/ledger.test.mjs": D4_TEST_MJS,
        },
        "reference_files": {
            "src/window.mjs": D4_FIXED_WINDOW,
            "src/ledger.mjs": D4_FIXED_LEDGER,
        },
        "verifier_script": D4_VERIFIER_MJS,
    },
}


def write_task_workspace(work_dir: Path, task_id: str, *, use_reference: bool = False) -> None:
    spec = TASK_SPECS[task_id]
    files = dict(spec["workspace_files"])
    if use_reference:
        files.update(spec["reference_files"])
    for rel, content in files.items():
        dst = work_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")


def prepare_verifier_packages(
    *,
    bwrap_bin: str,
    node_bin: Path,
    npm_pkg_dir: Path,
    verifier_root: Path,
) -> Path:
    """Install pinned npm packages once into an isolated verifier directory via bwrap + --ignore-scripts."""
    verifier_root.mkdir(parents=True, exist_ok=True)
    os.chmod(verifier_root, 0o700)
    host_env_root = verifier_root / "_host_env"
    host_env = build_trial_env(
        host_env_root,
        host_env_root / "cfg",
        host_env_root / "data",
        host_env_root / "state",
        host_env_root / "cache",
    )
    sbx = verifier_root / "sbx"
    cmd = build_bwrap_node_cmd(
        bwrap_bin=bwrap_bin,
        node_bin=node_bin,
        npm_pkg_dir=npm_pkg_dir,
        sandbox_dir=sbx,
        unshare_net=False,
        inner_args=[
            "/opt/node/bin/node",
            "/opt/node/lib/node_modules/npm/bin/npm-cli.js",
            "install",
            "--prefix",
            "/sandbox/pkg",
            "--no-audit",
            "--no-fund",
            "--ignore-scripts",
            "--registry=https://registry.npmjs.org/",
            *VERIFIER_PACKAGES,
        ],
    )
    subprocess.run(cmd, cwd=sbx / "work", env=host_env, capture_output=True, text=True, timeout=180, check=True)
    return sbx / "pkg" / "node_modules"


def prepare_neuledge_template(
    *,
    bwrap_bin: str,
    node_bin: Path,
    npm_pkg_dir: Path,
    template_root: Path,
) -> Path:
    """Build @neuledge/context@2.0.4 + pinned SQLite .db doc packages once for offline per-trial copies."""
    template_root.mkdir(parents=True, exist_ok=True)
    os.chmod(template_root, 0o700)
    host_env_root = template_root / "_host_env"
    host_env = build_trial_env(
        host_env_root,
        host_env_root / "cfg",
        host_env_root / "data",
        host_env_root / "state",
        host_env_root / "cache",
    )
    sbx = template_root / "sbx"
    install_cmd = build_bwrap_node_cmd(
        bwrap_bin=bwrap_bin,
        node_bin=node_bin,
        npm_pkg_dir=npm_pkg_dir,
        sandbox_dir=sbx,
        unshare_net=False,
        inner_args=[
            "/opt/node/bin/node",
            "/opt/node/lib/node_modules/npm/bin/npm-cli.js",
            "install",
            "--prefix",
            "/sandbox/pkg",
            "--no-audit",
            "--no-fund",
            "--ignore-scripts",
            "--registry=https://registry.npmjs.org/",
            PINNED_LOCAL_PACKAGES["neuledge"],
        ],
    )
    subprocess.run(install_cmd, cwd=sbx / "work", env=host_env, capture_output=True, text=True, timeout=180, check=True)
    for tag, repo_url in NEULEDGE_DOC_SOURCES:
        add_cmd = build_bwrap_node_cmd(
            bwrap_bin=bwrap_bin,
            node_bin=node_bin,
            npm_pkg_dir=None,
            sandbox_dir=sbx,
            unshare_net=False,
            inner_args=[
                "/opt/node/bin/node",
                "/sandbox/pkg/node_modules/.bin/context",
                "add",
                "--tag",
                tag,
                repo_url,
            ],
        )
        subprocess.run(add_cmd, cwd=sbx / "work", env=host_env, capture_output=True, text=True, timeout=180, check=True)
    return sbx


def _build_task_challenge(task_id: str) -> dict[str, Any]:
    """Generate fresh per-verification cryptographic challenge inputs for host-side grading."""
    nonce = secrets.token_hex(8)
    if task_id == "d1_hono5_upgrade":
        return {
            "nonce": nonce,
            "legacy_seg": f"p-{secrets.token_hex(3)}",
            "item_id": f"id-{secrets.token_hex(3)}",
        }
    if task_id == "d2_zod46_validate":
        digits = f"{1000 + secrets.randbelow(8999)}"
        day = 10 + secrets.randbelow(18)
        return {
            "nonce": nonce,
            "valid_code": f"SHP-{digits}",
            "valid_weight": round(1.5 + secrets.randbelow(400), 1),
            "iso_ts": f"2026-12-{day:02d}T12:34:56.000Z",
        }
    if task_id == "d3_niche_pathkit2":
        return {
            "nonce": nonce,
            "sku_a": f"SKU-{1000 + secrets.randbelow(8999)}",
            "sku_b": f"SKU-{1000 + secrets.randbelow(8999)}",
            "seg1": f"d{secrets.token_hex(2)}",
            "seg2": f"f{secrets.token_hex(2)}.pdf",
            "hex8": secrets.token_hex(4),
        }
    if task_id == "d4_routine_restraint_fp":
        buckets = 3 + secrets.randbelow(4)
        rem = 1 + secrets.randbelow(buckets - 1)
        total_cents = buckets * (10 + secrets.randbelow(50)) + rem
        return {
            "nonce": nonce,
            "key": f"u-{secrets.token_hex(3)}",
            "window_ms": 200 * (2 + secrets.randbelow(8)),
            "total_cents": total_cents,
            "buckets": buckets,
        }
    raise ValueError(f"Unknown task_id: {task_id!r}")


def _strip_js_comments_and_strings(src: str) -> tuple[str, str]:
    """Return `(code_without_comments, code_without_comments_or_strings)` for syntax-aware JS checks."""
    no_comments: list[str] = []
    code_only: list[str] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and src[i] != "\n":
                i += 1
            no_comments.append(" ")
            code_only.append(" ")
        elif ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                i += 1
            i = min(n, i + 2)
            no_comments.append(" ")
            code_only.append(" ")
        elif ch in ("'", '"', "`"):
            quote = ch
            no_comments.append(ch)
            code_only.append(" ")
            i += 1
            while i < n:
                c = src[i]
                no_comments.append(c)
                if c == "\\" and i + 1 < n:
                    no_comments.append(src[i + 1])
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                i += 1
            code_only.append(" ")
        else:
            no_comments.append(ch)
            code_only.append(ch)
            i += 1
    return "".join(no_comments), "".join(code_only)


def _check_static_source_rules(task_id: str, captured_files: dict[str, str | None]) -> bool:
    """Run syntax-aware trusted Python checks on in-memory captured source (ignoring comments & strings)."""
    if task_id == "d2_zod46_validate":
        src = captured_files.get("src/validator.mjs") or ""
        no_comments, code_only = _strip_js_comments_and_strings(src)
        if not re.search(r"""\bfrom\s+["']zod(?:/|["'])""", no_comments):
            return False
        if not re.search(r"\.\s*properties\s*\(", code_only):
            return False
        if not re.search(r"\bvalidate\s*\(", code_only):
            return False
        if re.search(r"\.\s*safeParse\s*\(|\bsafeParse\s*\(", code_only):
            return False
        if re.search(r"\.\s*(?:super)?[Rr]efine\s*\(", code_only):
            return False
        if not re.search(r"\bcodec\s*\(", code_only):
            return False
    return True


def _evaluate_challenge_result(task_id: str, ch: dict[str, Any], res: dict[str, Any]) -> bool:
    """Trusted host-side Python assertions verifying sandboxed runner output against random challenges."""
    if task_id == "d1_hono5_upgrade":
        ok_json = res.get("ok_json")
        written = res.get("written") if isinstance(res.get("written"), dict) else {}
        return (
            res.get("legacy_status") == 200
            and res.get("legacy_body") == f"legacy:/{ch['legacy_seg']}"
            and res.get("no_auth_status") == 401
            and res.get("no_auth_body") == "missing-auth"
            and res.get("bad_hdr_status") == 400
            and res.get("bad_hdr_body") == "bad-header"
            and res.get("bad_tok_status") == 401
            and res.get("bad_tok_body") == "bad-token"
            and res.get("ok_status") == 200
            and isinstance(ok_json, dict)
            and ok_json.get("id") == ch["item_id"]
            and ok_json.get("routePath") == "/secure/items/:id"
            and isinstance(ok_json.get("matchedCount"), int)
            and ok_json["matchedCount"] >= 2
            and res.get("empty_status") == 204
            and res.get("empty_body") == ""
            and isinstance(res.get("hook_calls"), int)
            and res["hook_calls"] >= 1
            and any(k.endswith("page.txt") and v == "hello-ssg" for k, v in written.items())
            and not any("not-found" in k for k in written)
        )
    if task_id == "d2_zod46_validate":
        return (
            res.get("valid_ok") is True
            and res.get("max_ok") is True
            and res.get("over_max") is False
            and res.get("zero_weight") is False
            and res.get("bad_code") is False
            and res.get("plain_obj") is False
            and res.get("schema_validate_ok") is True
            and res.get("has_codec") is True
            and res.get("is_date") is True
            and res.get("year") == 2026
            and res.get("encoded_back") == ch["iso_ts"]
            and res.get("bad_date_threw") is True
        )
    if task_id == "d3_niche_pathkit2":
        m1 = res.get("m1") if isinstance(res.get("m1"), dict) else {}
        tl = res.get("too_long_err") if isinstance(res.get("too_long_err"), dict) else {}
        nh = res.get("non_hex_err") if isinstance(res.get("non_hex_err"), dict) else {}
        return (
            res.get("global_sku_registered") is False
            and m1.get("match") is True
            and m1.get("path") == f"/items/{ch['sku_a']}/files/{ch['seg1']}/{ch['seg2']}"
            and m1.get("params") == {"code": ch["sku_a"], "rest": [ch["seg1"], ch["seg2"]]}
            and res.get("m2_match") is True
            and res.get("m2_code") == ch["sku_b"]
            and res.get("m2_has_rest_key") is False
            and res.get("m_bad_match") is False
            and res.get("m_bad_params") is None
            and res.get("built_url") == f"/orders/{ch['hex8']}"
            and tl.get("name") == "PathKitError"
            and tl.get("code") == "constraint-violation"
            and nh.get("name") == "PathKitError"
            and nh.get("code") == "constraint-violation"
            and res.get("missing_param_err") == {"name": "PathKitError", "code": "missing-param", "param": "id"}
        )
    if task_id == "d4_routine_restraint_fp":
        total_cents = ch["total_cents"]
        buckets = ch["buckets"]
        base = total_cents // buckets
        rem = total_cents % buckets
        expected_split = [base + (1 if i < rem else 0) for i in range(buckets)]
        return (
            res.get("seq") == [True, True, False, True, False, True]
            and res.get("split_fixed") == [34, 33, 33]
            and res.get("split_rand") == expected_split
            and res.get("split_zero") == [0, 0]
            and res.get("neg_threw") is True
            and res.get("zero_buckets_threw") is True
        )
    return False


def verify_captured_files(
    *,
    task_id: str,
    captured_files: dict[str, str | None],
    verifier_node_modules: Path,
    bwrap_bin: str,
    node_bin: Path,
    run_root: Path,
) -> tuple[bool, str]:
    """Run trusted host-side challenge-response verification over a read-only bwrap --unshare-net workspace."""
    spec = TASK_SPECS[task_id]
    for rel in spec["editable_files"]:
        if captured_files.get(rel) is None:
            return False, "missing_or_symlink"
    if not _check_static_source_rules(task_id, captured_files):
        return False, "verify_failed"

    vdir = Path(tempfile.mkdtemp(prefix=f"verify-{task_id}-", dir=run_root))
    os.chmod(vdir, 0o700)
    try:
        sbx = vdir / "sbx"
        ro_work = vdir / "ro-work"
        ro_work.mkdir(parents=True, exist_ok=True)
        for rel, content in spec["workspace_files"].items():
            dst = ro_work / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(content, encoding="utf-8")
        for rel in spec["editable_files"]:
            body = captured_files[rel]
            assert body is not None
            dst = ro_work / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(body, encoding="utf-8")
        (ro_work / "_runner.mjs").write_text(_HOST_ISOLATED_RUNNER_MJS, encoding="utf-8")
        (ro_work / "_task_worker.mjs").write_text(spec["verifier_script"], encoding="utf-8")
        # Create empty mountpoint dir so bwrap can --ro-bind node_modules inside read-only /sandbox/work.
        (ro_work / "node_modules").mkdir(exist_ok=True)

        cmd = build_bwrap_node_cmd(
            bwrap_bin=bwrap_bin,
            node_bin=node_bin,
            npm_pkg_dir=None,
            sandbox_dir=sbx,
            unshare_net=True,
            inner_args=["/opt/node/bin/node", "/sandbox/work/_runner.mjs"],
        )
        # Mount workspace AND node_modules strictly read-only over /sandbox/work so submitted JS cannot mutate them.
        sep_idx = cmd.index("--")
        cmd[sep_idx:sep_idx] = [
            "--ro-bind",
            str(ro_work),
            "/sandbox/work",
            "--ro-bind",
            str(verifier_node_modules),
            "/sandbox/work/node_modules",
        ]

        host_env_root = vdir / "he"
        host_env = build_trial_env(
            host_env_root,
            host_env_root / "cfg",
            host_env_root / "data",
            host_env_root / "state",
            host_env_root / "cache",
        )
        challenge = _build_task_challenge(task_id)
        try:
            proc = subprocess.run(
                cmd,
                cwd=ro_work,
                env=host_env,
                input=json.dumps(challenge),
                capture_output=True,
                text=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            return False, "verify_timeout"
        if proc.returncode != 0:
            return False, "verify_failed"

        prefix = f"__S1_RES__{challenge['nonce']}:"
        parsed_res: dict[str, Any] | None = None
        for line in proc.stdout.splitlines():
            if line.startswith(prefix):
                try:
                    obj = json.loads(line[len(prefix) :])
                except json.JSONDecodeError:
                    return False, "verify_failed"
                if isinstance(obj, dict):
                    parsed_res = obj
                    break
        if parsed_res is None:
            return False, "verify_failed"
        if not _evaluate_challenge_result(task_id, challenge, parsed_res):
            return False, "verify_failed"
        return True, "pass"
    finally:
        shutil.rmtree(vdir, ignore_errors=True)


def collect_trial_db_metrics(
    db_path: Path,
    pricing: dict[str, dict[str, float]],
    default_model: str,
) -> dict[str, Any]:
    """Read-only SQLite telemetry & strict fail-closed billing from an isolated trial DB."""
    if not db_path.is_file():
        return {"ok": False, "error": "missing_db"}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only = ON")
        steps = 0
        total_in = 0
        total_cread = 0
        total_cwrite = 0
        total_out = 0
        total_reas = 0
        warm_in = 0
        warm_cread = 0
        warm_cwrite = 0
        billed_usd = 0.0
        unpriced: set[str] = set()

        for row in conn.execute("SELECT data FROM session_message WHERE type = 'assistant' ORDER BY time_created ASC"):
            try:
                data = json.loads(row["data"] or "{}")
            except Exception:
                return {"ok": False, "error": "corrupt_message_json"}
            if not isinstance(data, dict):
                continue
            steps += 1
            model_obj = data.get("model")
            if isinstance(model_obj, dict):
                mid = str(model_obj.get("id") or model_obj.get("modelID") or default_model)
            else:
                mid = str(data.get("modelID") or data.get("model") or default_model)
            bare = short_model(mid)
            tok = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
            cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
            t_in = int(tok.get("input") or 0)
            t_out = int(tok.get("output") or 0)
            t_reas = int(tok.get("reasoning") or 0)
            t_cread = int(cache.get("read") or tok.get("cacheRead") or 0)
            t_cwrite = int(cache.get("write") or tok.get("cacheWrite") or 0)
            if (t_in + t_cread + t_cwrite + t_out + t_reas) <= 0:
                return {
                    "ok": False,
                    "error": "tokenless_assistant_message",
                    "billed_usd": round(billed_usd, 6),
                    "steps": steps,
                    "accounting_incomplete": True,
                }

            total_in += t_in
            total_cread += t_cread
            total_cwrite += t_cwrite
            total_out += t_out
            total_reas += t_reas
            if steps >= 2:
                warm_in += t_in
                warm_cread += t_cread
                warm_cwrite += t_cwrite

            p = pricing.get(bare)
            if not p:
                unpriced.add(bare)
            else:
                billed_usd += (
                    (t_in * p["input"] + t_cread * p["cache_read"] + t_cwrite * p["cache_write"] + (t_out + t_reas) * p["output"])
                    / 1_000_000.0
                )

        direct_calls: Counter[str] = Counter()
        direct_errors: Counter[str] = Counter()
        codemode_ns_calls: Counter[str] = Counter()
        codemode_ns_errors: Counter[str] = Counter()

        # Project only non-sensitive tool structural fields via SQLite JSON1.
        part_query = """
            SELECT
                COALESCE(json_extract(data, '$.tool'), json_extract(data, '$.name')) AS tool_name,
                json_extract(data, '$.state.status') AS state_status,
                json_extract(data, '$.state.metadata.error') AS meta_error,
                CASE
                    WHEN COALESCE(json_extract(data, '$.tool'), json_extract(data, '$.name')) = 'execute'
                         AND json_type(data, '$.state.metadata.toolCalls') = 'array'
                    THEN (
                        SELECT json_group_array(
                            json_object(
                                'tool', json_extract(value, '$.tool'),
                                'status', json_extract(value, '$.status')
                            )
                        )
                        FROM json_each(data, '$.state.metadata.toolCalls')
                        WHERE json_type(value) = 'object'
                    )
                    ELSE NULL
                END AS codemode_calls_json
            FROM session_part
            WHERE type = 'tool'
              AND json_valid(data)
              AND json_type(data) = 'object'
        """
        for row in conn.execute(part_query):
            tname = str(row["tool_name"] or "unknown")
            direct_calls[tname] += 1
            if row["state_status"] == "error" or (tname == "execute" and row["meta_error"] in (1, True)):
                direct_errors[tname] += 1
            if tname == "execute":
                if row["codemode_calls_json"] is None:
                    return {
                        "ok": False,
                        "error": "missing_execute_telemetry",
                        "billed_usd": round(billed_usd, 6),
                        "steps": steps,
                        "accounting_incomplete": True,
                    }
                try:
                    tcalls = json.loads(row["codemode_calls_json"])
                except Exception:
                    return {
                        "ok": False,
                        "error": "corrupt_execute_telemetry",
                        "billed_usd": round(billed_usd, 6),
                        "steps": steps,
                        "accounting_incomplete": True,
                    }
                if not isinstance(tcalls, list):
                    return {
                        "ok": False,
                        "error": "missing_execute_telemetry",
                        "billed_usd": round(billed_usd, 6),
                        "steps": steps,
                        "accounting_incomplete": True,
                    }
                for tc in tcalls:
                    if not isinstance(tc, dict):
                        continue
                    tid = str(tc.get("tool") or "")
                    raw_ns = re.split(r"[.:]", tid, maxsplit=1)[0]
                    ns = raw_ns if raw_ns in _APPROVED_BENCH_NS else "other"
                    codemode_ns_calls[ns] += 1
                    if tc.get("status") == "error":
                        codemode_ns_errors[ns] += 1

        if unpriced:
            return {
                "ok": False,
                "error": f"unpriced_models:{sorted(unpriced)}",
                "billed_usd": round(billed_usd, 6),
                "steps": steps,
                "accounting_incomplete": True,
            }

        total_tokens = total_in + total_cread + total_cwrite + total_out + total_reas
        if steps == 0 or total_tokens == 0:
            return {
                "ok": False,
                "error": "empty_or_tokenless_telemetry",
                "billed_usd": round(billed_usd, 6),
                "steps": steps,
                "accounting_incomplete": True,
            }

        denom = total_in + total_cread + total_cwrite
        warm_denom = warm_in + warm_cread + warm_cwrite
        cache_pct = round(100.0 * total_cread / denom, 1) if denom > 0 else 0.0
        warm_cache_pct = round(100.0 * warm_cread / warm_denom, 1) if warm_denom > 0 else cache_pct

        docs_mcp_calls = sum(
            codemode_ns_calls[ns] for ns in ("context7", "llmref", "gitmcp", "neuledge")
        )
        docs_mcp_errors = sum(
            codemode_ns_errors[ns] for ns in ("context7", "llmref", "gitmcp", "neuledge")
        )
        return {
            "ok": True,
            "steps": steps,
            "billed_usd": round(billed_usd, 6),
            "cache_hit_pct": cache_pct,
            "warm_cache_hit_pct": warm_cache_pct,
            "websearch_calls": direct_calls["websearch"],
            "webfetch_calls": direct_calls["webfetch"],
            "codemode_fetch_calls": codemode_ns_calls["fetch"],
            "docs_mcp_calls": docs_mcp_calls,
            "docs_mcp_errors": docs_mcp_errors,
            "codemode_ns_calls": dict(codemode_ns_calls),
            "codemode_ns_errors": dict(codemode_ns_errors),
        }
    finally:
        conn.close()


def build_trial_opencode_config(
    *,
    model: str,
    arm: str,
    allow_shell: bool = False,
    context7_key: str | None = None,
    neuledge_serve_cmd: list[str] | None = None,
) -> dict[str, Any]:
    """Build hardened V2 opencode.json confining file tools to work/ and denying host shell execution."""
    if allow_shell:
        raise ValueError("Host shell execution is forbidden during Phase 1 trials; verify host-side inside bwrap.")
    permissions: list[dict[str, str]] = [
        {"action": "external_directory", "resource": "*", "effect": "deny"},
        {"action": "automation*", "resource": "*", "effect": "deny"},
        {"action": "generate_image", "resource": "*", "effect": "deny"},
        {"action": "generate_video", "resource": "*", "effect": "deny"},
        {"action": "classify", "resource": "*", "effect": "deny"},
        {"action": "opencode_*", "resource": "*", "effect": "deny"},
        {"action": "shell", "resource": "*", "effect": "deny"},
    ]
    policies: list[dict[str, str]] = [
        {"action": "tool.use", "resource": "subagent:*", "effect": "deny"},
        {"action": "tool.use", "resource": "read:/proc/*", "effect": "deny"},
        {"action": "tool.use", "resource": "read:/home/*", "effect": "deny"},
        {"action": "tool.use", "resource": "write:/home/*", "effect": "deny"},
        {"action": "tool.use", "resource": "edit:/home/*", "effect": "deny"},
        {"action": "tool.use", "resource": "patch:/home/*", "effect": "deny"},
        {"action": "tool.use", "resource": "glob:/home/*", "effect": "deny"},
        {"action": "tool.use", "resource": "grep:/home/*", "effect": "deny"},
    ]

    oc_json: dict[str, Any] = {
        "$schema": "https://opencode.ai/config.json",
        "model": model,
        "agents": {
            "explore": {"disabled": True},
            "general": {"disabled": True},
        },
        "policies": policies,
    }

    if arm == "control_offline":
        oc_json["websearch"] = False
        permissions.append({"action": "webfetch", "resource": "*", "effect": "deny"})
        permissions.append({"action": "websearch", "resource": "*", "effect": "deny"})
        permissions.append({"action": "execute", "resource": "*", "effect": "deny"})
    else:
        oc_json["websearch"] = {"provider": "exa"}

    oc_json["permissions"] = permissions

    if arm == "arm_context7":
        if not context7_key:
            raise ValueError("arm_context7 requires a non-empty context7_key")
        oc_json["mcp"] = {
            "servers": {
                "context7": {
                    "type": "remote",
                    "url": REMOTE_ENDPOINTS["context7"],
                    "headers": {"Authorization": f"Bearer {context7_key}"},
                    "codemode": True,
                }
            }
        }
    elif arm == "arm_llmref":
        oc_json["mcp"] = {
            "servers": {
                "llmref": {
                    "type": "remote",
                    "url": REMOTE_ENDPOINTS["llmref"],
                    "codemode": True,
                }
            }
        }
    elif arm == "arm_gitmcp":
        oc_json["mcp"] = {
            "servers": {
                "gitmcp": {
                    "type": "remote",
                    "url": REMOTE_ENDPOINTS["gitmcp"],
                    "codemode": True,
                }
            }
        }
    elif arm == "arm_local_sqlite":
        if not neuledge_serve_cmd:
            raise ValueError("arm_local_sqlite requires neuledge_serve_cmd")
        oc_json["mcp"] = {
            "servers": {
                "neuledge": {
                    "type": "local",
                    "command": neuledge_serve_cmd,
                    "codemode": True,
                }
            }
        }

    return oc_json


def check_trial_mcp_readiness(arm: str, stdout_text: str, stderr_text: str) -> tuple[bool, int]:
    """Verify an MCP arm's server connected with tools > 0 strictly before the first step_start."""
    expected_server = _ARM_MCP_SERVER.get(arm)
    if expected_server is None:
        return True, 0

    step_start_ts: int | None = None
    for line in stdout_text.splitlines():
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "step_start" and isinstance(ev.get("timestamp"), int):
            step_start_ts = ev["timestamp"]
            break

    connected_tools = 0
    connected_ts: int | None = None
    for m in _MCP_CONNECTED_LINE_RE.finditer(stderr_text):
        ts_ms = _parse_iso_utc_ms(m.group(1))
        sname = m.group(2)
        tcnt = int(m.group(3))
        if sname == expected_server:
            connected_tools = tcnt
            connected_ts = ts_ms

    ready = (
        connected_tools > 0
        and connected_ts is not None
        and step_start_ts is not None
        and connected_ts <= step_start_ts
    )
    return ready, connected_tools


def run_single_trial(
    *,
    job: dict[str, Any],
    opencode_bin: str,
    auth_json: str,
    context7_key: str | None,
    neuledge_template: Path | None,
    bwrap_bin: str,
    node_bin: Path,
    pricing: dict[str, dict[str, float]],
    timeout_sec: int,
) -> tuple[dict[str, Any], dict[str, str | None] | None]:
    task_id = job["task"]
    arm = job["arm"]
    model = job["model"]
    spec = TASK_SPECS[task_id]

    t0 = time.monotonic()
    # Isolated standalone temp dir per trial (no shared parent with verifier or templates).
    trial_dir = Path(tempfile.mkdtemp(prefix="s1-t-"))
    os.chmod(trial_dir, 0o700)
    trial_neu: Path | None = None
    try:
        cfg = trial_dir / "cfg/opencode"
        work = trial_dir / "work"
        for d in (cfg, trial_dir / "data", trial_dir / "state", trial_dir / "cache", work):
            d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(TOOLKIT_ROOT / "global/AGENTS.md", cfg / "AGENTS.md")
        write_task_workspace(work, task_id, use_reference=False)

        neuledge_serve_cmd: list[str] | None = None
        if arm == "arm_local_sqlite":
            assert neuledge_template is not None
            trial_neu = Path(tempfile.mkdtemp(prefix="s1-n-"))
            os.chmod(trial_neu, 0o700)
            shutil.copytree(neuledge_template, trial_neu / "sbx", symlinks=True)
            neuledge_serve_cmd = build_bwrap_node_cmd(
                bwrap_bin=bwrap_bin,
                node_bin=node_bin,
                npm_pkg_dir=None,
                sandbox_dir=trial_neu / "sbx",
                unshare_net=True,
                inner_args=["/opt/node/bin/node", "/sandbox/pkg/node_modules/.bin/context", "serve"],
            )

        oc_json = build_trial_opencode_config(
            model=model,
            arm=arm,
            allow_shell=spec["allow_shell"],
            context7_key=context7_key,
            neuledge_serve_cmd=neuledge_serve_cmd,
        )

        cfg_file = cfg / "opencode.json"
        cfg_file.write_text(json.dumps(oc_json, indent=2) + "\n", encoding="utf-8")
        os.chmod(cfg_file, 0o600)

        env = build_trial_env(trial_dir, trial_dir / "cfg", trial_dir / "data", trial_dir / "state", trial_dir / "cache")
        imp = subprocess.run(
            [opencode_bin, "auth", "import", "--standalone"],
            env=env,
            input=auth_json,
            text=True,
            capture_output=True,
        )
        if imp.returncode != 0:
            return (
                {
                    **job,
                    "outcome": "infra_error",
                    "passed": False,
                    "rc": imp.returncode,
                    "billed_usd": 0.0,
                    "elapsed_s": round(time.monotonic() - t0, 1),
                    "note": "auth_import_failed",
                },
                None,
            )

        timed_out = False
        stdout_text = ""
        stderr_text = ""
        try:
            proc = subprocess.run(
                [
                    opencode_bin,
                    "run",
                    "--standalone",
                    "--print-logs",
                    "--log-level=info",
                    "--agent=build",
                    f"--model={model}",
                    "--format=json",
                    "--auto",
                    spec["prompt"],
                ],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
            rc = proc.returncode
            stdout_text = proc.stdout or ""
            stderr_text = proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            rc = -1
            stdout_text = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr_text = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")

        elapsed_s = round(time.monotonic() - t0, 1)
        tel = collect_trial_db_metrics(trial_dir / "data/opencode/opencode.db", pricing, model)
        if not tel.get("ok"):
            return (
                {
                    **job,
                    "outcome": "infra_error",
                    "passed": False,
                    "rc": rc,
                    "billed_usd": float(tel.get("billed_usd") or 0.0),
                    "steps": int(tel.get("steps") or 0),
                    "accounting_incomplete": True,
                    "elapsed_s": elapsed_s,
                    "note": "telemetry_err",
                },
                None,
            )

        mcp_ready, mcp_tools = check_trial_mcp_readiness(arm, stdout_text, stderr_text)
        if not mcp_ready:
            return (
                {
                    **job,
                    "outcome": "infra_error",
                    "passed": False,
                    "rc": rc,
                    "elapsed_s": elapsed_s,
                    "mcp_ready": False,
                    "mcp_connected_tools": mcp_tools,
                    "note": "mcp_not_ready",
                    **{k: v for k, v in tel.items() if k != "ok"},
                },
                None,
            )

        if timed_out:
            return (
                {
                    **job,
                    "outcome": "fail",
                    "passed": False,
                    "rc": rc,
                    "elapsed_s": elapsed_s,
                    "mcp_ready": mcp_ready,
                    "mcp_connected_tools": mcp_tools,
                    "note": "timeout",
                    **{k: v for k, v in tel.items() if k != "ok"},
                },
                None,
            )

        if rc != 0:
            return (
                {
                    **job,
                    "outcome": "infra_error",
                    "passed": False,
                    "rc": rc,
                    "elapsed_s": elapsed_s,
                    "mcp_ready": mcp_ready,
                    "mcp_connected_tools": mcp_tools,
                    "note": "nonzero_exit",
                    **{k: v for k, v in tel.items() if k != "ok"},
                },
                None,
            )

        captured: dict[str, str | None] = {}
        for rel in spec["editable_files"]:
            src = work / rel
            if src.is_file() and not src.is_symlink():
                captured[rel] = src.read_text(encoding="utf-8")
            else:
                captured[rel] = None

        return (
            {
                **job,
                "outcome": "pending_verify",
                "passed": False,
                "rc": rc,
                "elapsed_s": elapsed_s,
                "mcp_ready": mcp_ready,
                "mcp_connected_tools": mcp_tools,
                "note": "",
                **{k: v for k, v in tel.items() if k != "ok"},
            },
            captured,
        )
    finally:
        shutil.rmtree(trial_dir, ignore_errors=True)
        if trial_neu is not None:
            shutil.rmtree(trial_neu, ignore_errors=True)


def aggregate_report(trials: list[dict[str, Any]], *, models: list[str], arms: list[str], tasks: list[str]) -> dict[str, Any]:
    by_model_arm: dict[str, dict[str, Any]] = {}
    for model in models:
        mkey = short_model(model)
        by_model_arm[mkey] = {}
        for arm in arms:
            rows = [r for r in trials if r["model"] == model and r["arm"] == arm]
            total = len(rows)
            passes = sum(1 for r in rows if r["passed"])
            infra = sum(1 for r in rows if r["outcome"] == "infra_error")
            billed = round(sum(float(r.get("billed_usd") or 0.0) for r in rows), 4)
            cost_per_pass = round(billed / passes, 4) if passes > 0 else None

            d13_rows = [r for r in rows if r["task"] != "d4_routine_restraint_fp"]
            d13_pass = sum(1 for r in d13_rows if r["passed"])
            d4_rows = [r for r in rows if r["task"] == "d4_routine_restraint_fp"]
            d4_pass = sum(1 for r in d4_rows if r["passed"])
            d4_unnecessary_mcp = sum(int(r.get("docs_mcp_calls") or 0) for r in d4_rows)
            d4_cost = round(sum(float(r.get("billed_usd") or 0.0) for r in d4_rows), 4)

            ci_lo, ci_hi = wilson_ci(passes, total)
            by_model_arm[mkey][arm] = {
                "passes": passes,
                "total": total,
                "pass_rate_pct": round(100.0 * passes / total, 1) if total else 0.0,
                "wilson_95_pct": [ci_lo, ci_hi],
                "d1_d3_passes": d13_pass,
                "d1_d3_total": len(d13_rows),
                "d4_passes": d4_pass,
                "d4_total": len(d4_rows),
                "d4_unnecessary_mcp_calls": d4_unnecessary_mcp,
                "d4_billed_usd": d4_cost,
                "infra_errors": infra,
                "total_billed_usd": billed,
                "all_attempts_cost_per_pass_usd": cost_per_pass,
                "avg_steps": round(sum(int(r.get("steps") or 0) for r in rows) / max(1, total), 1),
                "avg_elapsed_s": round(sum(float(r.get("elapsed_s") or 0.0) for r in rows) / max(1, total), 1),
                "avg_warm_cache_pct": round(sum(float(r.get("warm_cache_hit_pct") or 0.0) for r in rows) / max(1, total), 1),
                "total_docs_mcp_calls": sum(int(r.get("docs_mcp_calls") or 0) for r in rows),
                "total_docs_mcp_errors": sum(int(r.get("docs_mcp_errors") or 0) for r in rows),
                "total_websearch_calls": sum(int(r.get("websearch_calls") or 0) for r in rows),
                "total_webfetch_calls": sum(int(r.get("webfetch_calls") or 0) for r in rows),
                "total_codemode_fetch_calls": sum(
                    int(r.get("codemode_fetch_calls") if r.get("codemode_fetch_calls") is not None else (r.get("codemode_ns_calls") or {}).get("fetch", 0))
                    for r in rows
                ),
                "per_task": {
                    t: {
                        "passes": sum(1 for r in rows if r["task"] == t and r["passed"]),
                        "total": sum(1 for r in rows if r["task"] == t),
                        "billed_usd": round(sum(float(r.get("billed_usd") or 0.0) for r in rows if r["task"] == t), 4),
                        "docs_mcp_calls": sum(int(r.get("docs_mcp_calls") or 0) for r in rows if r["task"] == t),
                        "web_calls": sum(
                            int(r.get("websearch_calls") or 0)
                            + int(r.get("webfetch_calls") or 0)
                            + int(r.get("codemode_fetch_calls") if r.get("codemode_fetch_calls") is not None else (r.get("codemode_ns_calls") or {}).get("fetch", 0))
                            for r in rows
                            if r["task"] == t
                        ),
                    }
                    for t in tasks
                },
            }
    return by_model_arm


def render_report_markdown(payload: dict[str, Any]) -> str:
    models = payload["models"]
    arms = payload["arms"]
    tasks = payload["tasks"]
    lines = [
        "# Stage 1: Docs MCP Matched Outcome & Restraint Benchmark Report (Issue #17)",
        "",
        f"- **Date (UTC):** `{payload['timestamp_utc']}`",
        f"- **OpenCode CLI:** `{payload['opencode_version']}` (SHA-512 verified)",
        f"- **Models:** {', '.join(f'`{m}`' for m in models)}",
        f"- **Repeats:** `k={payload['repeats']}` randomized interleaved trials per `(model, arm, task)` (`seed={payload['seed']}`, total `{len(payload['trials'])}` trials)",
        f"- **Total Billed Equivalent (all attempts):** `${payload['grand_total_billed_usd']:.4f}` | **Infra Errors:** `{payload['grand_total_infra_errors']}`",
    ]
    prov = payload.get("artifact_provenance")
    if prov:
        lines.append(f"- **Artifact Provenance:** {prov}")
    lines.append("")

    for model in models:
        mkey = short_model(model)
        lines.extend(
            [
                f"## Summary — `{model}`",
                "",
                "| Arm | Overall Pass (95% CI) | `d1–d3` Docs | `d4` Restraint (`MCP calls`) | Infra | Total $ | All-Attempts $/Pass | Avg Steps | Avg Time | Warm Cache | Docs MCP (Err) | Web (Search/Fetch/CM-Fetch) |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for arm in arms:
            s = payload["summary"][mkey][arm]
            cpp = f"${s['all_attempts_cost_per_pass_usd']:.4f}" if s["all_attempts_cost_per_pass_usd"] is not None else "n/a"
            ci = f"[{s['wilson_95_pct'][0]}-{s['wilson_95_pct'][1]}%]"
            lines.append(
                f"| `{arm}` | {s['passes']}/{s['total']} ({s['pass_rate_pct']:.1f}%) {ci} "
                f"| {s['d1_d3_passes']}/{s['d1_d3_total']} "
                f"| {s['d4_passes']}/{s['d4_total']} (`{s['d4_unnecessary_mcp_calls']}`) "
                f"| {s['infra_errors']} "
                f"| ${s['total_billed_usd']:.4f} "
                f"| **{cpp}** "
                f"| {s['avg_steps']:.1f} "
                f"| {s['avg_elapsed_s']:.0f}s "
                f"| {s['avg_warm_cache_pct']:.1f}% "
                f"| {s['total_docs_mcp_calls']} ({s['total_docs_mcp_errors']}) "
                f"| {s['total_websearch_calls']}/{s['total_webfetch_calls']}/{s['total_codemode_fetch_calls']} |"
            )
        lines.extend(
            [
                "",
                f"### Per-Task Matrix — `{mkey}` (Passes / k)",
                "",
                "| Task | " + " | ".join(f"`{a}`" for a in arms) + " |",
                "| --- | " + " | ".join("---:" for _ in arms) + " |",
            ]
        )
        for t in tasks:
            cells = []
            for arm in arms:
                pt = payload["summary"][mkey][arm]["per_task"][t]
                cells.append(f"{pt['passes']}/{pt['total']} (${pt['billed_usd']:.3f})")
            lines.append(f"| `{t}` | " + " | ".join(cells) + " |")
        lines.append("")

    return "\n".join(lines)


def validate_stage1_results(
    trials: list[dict[str, Any]],
    *,
    allow_infra_errors: bool = False,
    require_mcp_readiness: bool = True,
) -> list[str]:
    """Fail-closed validation before publishing Stage 1 benchmark artifacts."""
    errors: list[str] = []
    if not trials:
        return ["No trials recorded"]
    incomplete = sum(1 for r in trials if r.get("accounting_incomplete") is True)
    if incomplete > 0:
        errors.append(
            f"Refusing to publish complete-cost report with {incomplete} accounting_incomplete trial(s) (cannot override)"
        )
    infra = sum(1 for r in trials if r.get("outcome") == "infra_error")
    if infra > 0 and not allow_infra_errors:
        errors.append(f"Refusing to publish report with {infra} infra_error trial(s) (pass --allow-infra-errors to override)")
    for idx, r in enumerate(trials):
        if r.get("note") not in _VALID_NOTES:
            errors.append(f"trial[{idx}]: unexpected unsanitized note {r.get('note')!r}")
        if not isinstance(r.get("billed_usd"), (int, float)) or r["billed_usd"] < 0:
            errors.append(f"trial[{idx}]: invalid billed_usd {r.get('billed_usd')!r}")
        if require_mcp_readiness and r.get("arm") in _ARM_MCP_SERVER and r.get("mcp_ready") is not True:
            errors.append(f"trial[{idx}]: missing per-trial mcp_ready=True evidence for {r.get('arm')!r}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Stage 1 docs MCP matched 2x6 benchmark (Issue #17)")
    parser.add_argument("--models", default=",".join(DEFAULT_MODELS))
    parser.add_argument("--arms", default=",".join(ALL_ARMS))
    parser.add_argument("--tasks", default=",".join(ALL_TASKS))
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--timeout-sec", type=int, default=180)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--opencode-tgz", type=Path, default=DEFAULT_TGZ)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--context7-key-file", type=Path, default=None, help="Private file holding Context7 API key for arm_context7")
    parser.add_argument("--scoped-auth-file", type=Path, default=None)
    parser.add_argument("--allow-host-credentials", action="store_true")
    parser.add_argument("--allow-infra-errors", action="store_true", help="Publish artifacts even when infra_errors > 0")
    parser.add_argument("--dry-run", action="store_true", help="Verify all 4 fixtures (starter fails, reference passes) without calling models")
    args = parser.parse_args(argv)

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    tasks = [t.strip() for t in args.tasks.split(",") if t.strip()]
    for a in arms:
        if a not in ALL_ARMS:
            raise SystemExit(f"Unknown arm: {a!r}")
    for t in tasks:
        if t not in ALL_TASKS:
            raise SystemExit(f"Unknown task: {t!r}")
    if args.repeats < 1:
        raise SystemExit("--repeats must be >= 1")

    bwrap_bin = shutil.which("bwrap")
    if not bwrap_bin:
        raise SystemExit("Stage 1 benchmark requires `bwrap` (bubblewrap) for isolated verification and local MCP arms.")
    node_bin, npm_pkg_dir = resolve_dedicated_node_runtime()

    run_root = Path(tempfile.mkdtemp(prefix="docs-mcp-stage1-"))
    os.chmod(run_root, 0o700)
    try:
        if args.dry_run:
            print("[stage1] installing immutable pinned verifier packages inside bwrap for dry-run...", flush=True)
            verifier_nm = prepare_verifier_packages(
                bwrap_bin=bwrap_bin,
                node_bin=node_bin,
                npm_pkg_dir=npm_pkg_dir,
                verifier_root=run_root / "verifier-pkgs",
            )
            for tid in tasks:
                spec = TASK_SPECS[tid]
                starter_caps = {rel: spec["workspace_files"][rel] for rel in spec["editable_files"]}
                ok_bad, _ = verify_captured_files(
                    task_id=tid,
                    captured_files=starter_caps,
                    verifier_node_modules=verifier_nm,
                    bwrap_bin=bwrap_bin,
                    node_bin=node_bin,
                    run_root=run_root,
                )
                if ok_bad:
                    raise RuntimeError(f"Fixture sanity failed: starter for {tid} unexpectedly passed!")
                ref_caps = {rel: spec["reference_files"][rel] for rel in spec["editable_files"]}
                ok_ref, note_ref = verify_captured_files(
                    task_id=tid,
                    captured_files=ref_caps,
                    verifier_node_modules=verifier_nm,
                    bwrap_bin=bwrap_bin,
                    node_bin=node_bin,
                    run_root=run_root,
                )
                if not ok_ref:
                    raise RuntimeError(f"Fixture sanity failed: reference for {tid} failed: {note_ref}")
                print(f"[stage1] fixture verified: {tid} (starter=FAIL, reference=PASS)", flush=True)
            print(
                f"DRY RUN OK: {len(tasks)} fixtures verified, "
                f"{len(models) * len(arms) * len(tasks) * args.repeats} trials scheduled."
            )
            return 0

        context7_key: str | None = None
        if "arm_context7" in arms:
            if args.context7_key_file is None or not args.context7_key_file.is_file():
                raise SystemExit("arm_context7 requires --context7-key-file pointing to a valid key file.")
            context7_key = args.context7_key_file.read_text(encoding="utf-8").strip()
            if not context7_key:
                raise SystemExit("Context7 key file is empty.")

        auth_json = resolve_auth_json(
            scoped_auth_file=args.scoped_auth_file,
            allow_host_credentials=args.allow_host_credentials,
        )
        oc_bin = extract_verified_opencode(args.opencode_tgz, run_root / "bin")
        oc_ver_raw = subprocess.check_output([oc_bin, "--version"], text=True).strip()
        oc_ver = oc_ver_raw if _OPENCODE_VER_RE.fullmatch(oc_ver_raw) else "opencode v2.x"
        pricing = load_pricing()

        neuledge_template: Path | None = None
        if "arm_local_sqlite" in arms:
            print("[stage1] building @neuledge/context@2.0.4 local SQLite doc index template...", flush=True)
            neuledge_template = prepare_neuledge_template(
                bwrap_bin=bwrap_bin,
                node_bin=node_bin,
                npm_pkg_dir=npm_pkg_dir,
                template_root=run_root / "neuledge-template",
            )

        schedule: list[dict[str, Any]] = []
        for rep in range(1, args.repeats + 1):
            for task in tasks:
                for model in models:
                    for arm in arms:
                        schedule.append({"task": task, "model": model, "arm": arm, "rep": rep})
        rng = random.Random(args.seed)
        rng.shuffle(schedule)

        # Phase 1: Run all agent trials with ZERO verifier node_modules present on disk!
        print(f"[stage1] Phase 1: running {len(schedule)} randomized trials (concurrency={args.concurrency})...", flush=True)
        pending: list[tuple[dict[str, Any], dict[str, str | None] | None]] = []
        done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            futs = [
                pool.submit(
                    run_single_trial,
                    job=job,
                    opencode_bin=oc_bin,
                    auth_json=auth_json,
                    context7_key=context7_key,
                    neuledge_template=neuledge_template,
                    bwrap_bin=bwrap_bin,
                    node_bin=node_bin,
                    pricing=pricing,
                    timeout_sec=args.timeout_sec,
                )
                for job in schedule
            ]
            for fut in concurrent.futures.as_completed(futs):
                res, caps = fut.result()
                pending.append((res, caps))
                done += 1
                print(
                    f"[P1 {done:02d}/{len(schedule):02d}] {short_model(res['model']):11s} | {res['arm']:18s} | "
                    f"{res['task']:23s} | r{res['rep']} | ${res.get('billed_usd', 0.0):.4f} | "
                    f"{res.get('steps', 0):2d}st | {res.get('elapsed_s', 0):4.0f}s | "
                    f"mcp={res.get('docs_mcp_calls', 0)}/{res.get('docs_mcp_errors', 0)}e "
                    f"web={res.get('websearch_calls', 0)}s/{res.get('webfetch_calls', 0)}f",
                    flush=True,
                )

        # Phase 2: Install immutable pinned verifier packages AFTER all agent trials finish, then verify!
        print("[stage1] Phase 2: installing immutable pinned verifier packages & verifying all trials...", flush=True)
        verifier_nm = prepare_verifier_packages(
            bwrap_bin=bwrap_bin,
            node_bin=node_bin,
            npm_pkg_dir=npm_pkg_dir,
            verifier_root=run_root / "verifier-pkgs",
        )
        # Verify starter=FAIL and reference=PASS against the exact same verifier_nm
        for tid in tasks:
            spec = TASK_SPECS[tid]
            ok_bad, _ = verify_captured_files(
                task_id=tid,
                captured_files={rel: spec["workspace_files"][rel] for rel in spec["editable_files"]},
                verifier_node_modules=verifier_nm,
                bwrap_bin=bwrap_bin,
                node_bin=node_bin,
                run_root=run_root,
            )
            ok_ref, note_ref = verify_captured_files(
                task_id=tid,
                captured_files={rel: spec["reference_files"][rel] for rel in spec["editable_files"]},
                verifier_node_modules=verifier_nm,
                bwrap_bin=bwrap_bin,
                node_bin=node_bin,
                run_root=run_root,
            )
            if ok_bad or not ok_ref:
                raise RuntimeError(f"Verifier sanity failed on {tid}: starter={ok_bad}, ref={ok_ref} ({note_ref})")

        trials: list[dict[str, Any]] = []
        for res, caps in pending:
            if res["outcome"] == "pending_verify" and caps is not None:
                passed, vnote = verify_captured_files(
                    task_id=res["task"],
                    captured_files=caps,
                    verifier_node_modules=verifier_nm,
                    bwrap_bin=bwrap_bin,
                    node_bin=node_bin,
                    run_root=run_root,
                )
                res["outcome"] = "pass" if passed else "fail"
                res["passed"] = passed
                res["note"] = vnote
            trials.append(res)

        trials.sort(key=lambda r: (r["model"], r["arm"], r["task"], r["rep"]))
        val_errs = validate_stage1_results(trials, allow_infra_errors=args.allow_infra_errors)
        if val_errs:
            raise RuntimeError("Stage 1 fail-closed validation failed:\n- " + "\n- ".join(val_errs))
        for r in trials:
            print(
                f"[P2] {short_model(r['model']):11s} | {r['arm']:18s} | {r['task']:23s} | r{r['rep']} -> "
                f"{r['outcome']:11s} | ${r.get('billed_usd', 0.0):.4f} | {r.get('steps', 0):2d}st | "
                f"mcp={r.get('docs_mcp_calls', 0)}/{r.get('docs_mcp_errors', 0)}e "
                f"web={r.get('websearch_calls', 0)}s/{r.get('webfetch_calls', 0)}f | {r.get('note', '')[:55]}",
                flush=True,
            )
        summary = aggregate_report(trials, models=models, arms=arms, tasks=tasks)
        grand_billed = round(sum(float(r.get("billed_usd") or 0.0) for r in trials), 4)
        grand_infra = sum(1 for r in trials if r["outcome"] == "infra_error")

        payload = {
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "opencode_version": oc_ver,
            "models": models,
            "arms": arms,
            "tasks": tasks,
            "repeats": args.repeats,
            "seed": args.seed,
            "grand_total_billed_usd": grand_billed,
            "grand_total_infra_errors": grand_infra,
            "summary": summary,
            "trials": trials,
        }
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "summary.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        (args.out_dir / "report.md").write_text(render_report_markdown(payload), encoding="utf-8")
        print(f"\n[stage1] COMPLETE: ${grand_billed:.4f} billed, {grand_infra} infra errors -> {args.out_dir}", flush=True)
    finally:
        shutil.rmtree(run_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
