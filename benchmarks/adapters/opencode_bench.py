"""Hardened Harbor BaseInstalledAgent for mv2sa/agent-toolkit evaluations.

Security & experimental-design guarantees:
1. Container-local runtime isolation: XDG_DATA_HOME, XDG_STATE_HOME, auth DB, and raw
   JSONL/stderr streams stay strictly inside `/tmp/opencode-runtime/` (ephemeral
   container filesystem) — NEVER written to `/logs/agent/`.
2. Third-party plugin credential barrier: Arms declaring `third_party_plugins` REFUSE
   `auth_mode="host_export"` with a hard error so personal OAuth credentials can never
   be exposed to third-party npm packages.
3. Unwritable aggregate-only collector: After each turn (including forced/runtime errors),
   a root-executed collector extracts ONLY allowlisted aggregate counters into
   `/logs/agent/trial-metrics.json` (0444) — zero credentials, zero `opencode.db`,
   and zero raw model/tool output ever leave the container.
4. Fail-closed pricing: Unknown models raise ValueError rather than silently costing $0.0.
5. Deterministic local mock LLM mode (`auth_mode="mock"`) for offline CI clean-checkout
   two-turn smoke tests + forced-failure leakage verification.
"""

from __future__ import annotations

import copy
import json
import os
import shlex
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, override

from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import (
    BaseInstalledAgent,
    with_prompt_template,
)
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
DEFAULT_ARMS_CONFIG = BENCH_ROOT / "configs" / "arms.json"
DEFAULT_PRICING_CONFIG = BENCH_ROOT / "configs" / "pricing.json"
DEFAULT_CACHE_DIR = BENCH_ROOT / ".cache"

_BINARY_PATH = "/usr/local/bin/opencode"
_RUNTIME_ROOT = "/tmp/opencode-runtime"
_COLLECTOR_PATH = "/opt/bench-collector/collect_metrics.py"
_MOCK_SERVER_PATH = "/opt/bench-collector/mock_llm_server.py"


def load_arms_config(path: Path | str | None = None) -> dict[str, Any]:
    cfg_path = Path(path) if path else DEFAULT_ARMS_CONFIG
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def load_pricing_config(path: Path | str | None = None) -> dict[str, dict[str, float]]:
    p_path = Path(path) if path else DEFAULT_PRICING_CONFIG
    data = json.loads(p_path.read_text(encoding="utf-8"))
    return dict(data.get("models") or {})


def estimate_cost_usd_strict(
    model_id: str,
    pricing: dict[str, dict[str, float]],
    *,
    tokens_input: int,
    tokens_output: int,
    tokens_reasoning: int,
    tokens_cache_read: int,
    tokens_cache_write: int,
) -> float:
    bare = model_id.split("/")[-1].split("#")[0]
    if bare not in pricing:
        raise ValueError(f"Unpriced model {model_id!r} (bare={bare!r}); add it to pricing.json")
    rates = pricing[bare]
    return (
        (tokens_input / 1_000_000.0) * rates["input"]
        + (tokens_cache_read / 1_000_000.0) * rates["cache_read"]
        + (tokens_cache_write / 1_000_000.0) * rates["cache_write"]
        + ((tokens_output + tokens_reasoning) / 1_000_000.0) * rates["output"]
    )


_IN_CONTAINER_COLLECTOR_SCRIPT = r'''#!/usr/bin/env python3
"""Root-executed allowlisted aggregate metrics exporter (runs inside container only)."""
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

db_path = Path(sys.argv[1])
pricing_path = Path(sys.argv[2])
meta_path = Path(sys.argv[3])
out_path = Path(sys.argv[4])

pricing = json.loads(pricing_path.read_text(encoding="utf-8")).get("models", {})
meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}

if not db_path.is_file():
    payload = {
        "present": False,
        "meta": meta,
        "unpriced_models": [],
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    sys.exit(0)

# Strictly inside ephemeral container: read-only SQLite access; never touch credential/env_secret.
conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
conn.execute("PRAGMA query_only = ON")

sessions = [
    dict(r)
    for r in conn.execute(
        "SELECT id, parent_id, agent, model, time_created FROM session_v2"
    ).fetchall()
]
by_id = {s["id"]: s for s in sessions}

totals = {
    "tokens_input": 0,
    "tokens_output": 0,
    "tokens_reasoning": 0,
    "tokens_cache_read": 0,
    "tokens_cache_write": 0,
    "cold_tokens_input": 0,
    "cold_tokens_cache_read": 0,
    "warm_tokens_input": 0,
    "warm_tokens_cache_read": 0,
    "cost_usd": 0.0,
    "assistant_steps": 0,
    "user_turns": 0,
    "compactions": 0,
    "root_sessions": sum(1 for s in sessions if not s["parent_id"]),
    "child_sessions": sum(1 for s in sessions if s["parent_id"]),
}
by_agent = {}
by_model = {}
unpriced = set()
msg_agent = {}
first_root_step_seen = False

def ensure_bucket(bucket, key):
    if key not in bucket:
        bucket[key] = {
            "steps": 0,
            "tokens_input": 0,
            "tokens_output": 0,
            "tokens_reasoning": 0,
            "tokens_cache_read": 0,
            "tokens_cache_write": 0,
            "cost_usd": 0.0,
        }
    return bucket[key]

for row in conn.execute(
    "SELECT id, session_id, type, data FROM session_message ORDER BY time_created ASC, seq ASC"
):
    mtype = row["type"]
    sess = by_id.get(row["session_id"], {})
    if mtype == "user":
        if not sess.get("parent_id"):
            totals["user_turns"] += 1
        continue
    if mtype == "compaction":
        totals["compactions"] += 1
        continue
    if mtype != "assistant":
        continue
    try:
        data = json.loads(row["data"] or "{}")
    except Exception:
        data = {}

    agent = str(data.get("agent") or data.get("agentID") or sess.get("agent") or "unknown")
    msg_agent[row["id"]] = agent

    model_obj = data.get("model")
    if isinstance(model_obj, dict):
        prov = model_obj.get("providerID") or ""
        mid = model_obj.get("id") or model_obj.get("modelID") or ""
        var = model_obj.get("variant")
        model_key = f"{prov}/{mid}" if prov and mid else (mid or "unknown")
        if var:
            model_key = f"{model_key}#{var}"
    else:
        prov = data.get("providerID") or ""
        mid = data.get("modelID") or data.get("model") or ""
        if prov and mid and "/" not in str(mid):
            model_key = f"{prov}/{mid}"
        elif mid:
            model_key = str(mid)
        else:
            sm = sess.get("model") or ""
            try:
                smd = json.loads(sm) if isinstance(sm, str) and sm.startswith("{") else {}
                if smd.get("providerID") and smd.get("id"):
                    model_key = f"{smd['providerID']}/{smd['id']}"
                    if smd.get("variant"):
                        model_key += f"#{smd['variant']}"
                else:
                    model_key = str(sm) or "unknown"
            except Exception:
                model_key = str(sm) or "unknown"

    tok = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
    cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
    t_in = int(tok.get("input") or 0)
    t_out = int(tok.get("output") or 0)
    t_reas = int(tok.get("reasoning") or 0)
    t_cread = int(cache.get("read") or tok.get("cacheRead") or 0)
    t_cwrite = int(cache.get("write") or tok.get("cacheWrite") or 0)

    bare = model_key.split("/")[-1].split("#")[0]
    rates = pricing.get(bare)
    if rates is None:
        unpriced.add(model_key)
        step_cost = 0.0
    else:
        step_cost = (
            (t_in / 1_000_000.0) * rates["input"]
            + (t_cread / 1_000_000.0) * rates["cache_read"]
            + (t_cwrite / 1_000_000.0) * rates["cache_write"]
            + ((t_out + t_reas) / 1_000_000.0) * rates["output"]
        )

    is_root = not sess.get("parent_id")
    if is_root and not first_root_step_seen:
        first_root_step_seen = True
        totals["cold_tokens_input"] += t_in + t_cwrite
        totals["cold_tokens_cache_read"] += t_cread
    else:
        totals["warm_tokens_input"] += t_in + t_cwrite
        totals["warm_tokens_cache_read"] += t_cread

    totals["assistant_steps"] += 1
    totals["tokens_input"] += t_in
    totals["tokens_output"] += t_out
    totals["tokens_reasoning"] += t_reas
    totals["tokens_cache_read"] += t_cread
    totals["tokens_cache_write"] += t_cwrite
    totals["cost_usd"] += step_cost

    for bucket, key in ((by_agent, agent), (by_model, model_key)):
        b = ensure_bucket(bucket, key)
        b["steps"] += 1
        b["tokens_input"] += t_in
        b["tokens_output"] += t_out
        b["tokens_reasoning"] += t_reas
        b["tokens_cache_read"] += t_cread
        b["tokens_cache_write"] += t_cwrite
        b["cost_usd"] += step_cost

tools_by_caller = {}
subagent_by_target = {}
subagent_new = 0
subagent_continued = 0
skills_invoked = {}

for row in conn.execute("SELECT message_id, session_id, data FROM session_part WHERE type = 'tool'"):
    caller = msg_agent.get(row["message_id"]) or str(by_id.get(row["session_id"], {}).get("agent") or "unknown")
    try:
        d = json.loads(row["data"] or "{}")
    except Exception:
        continue
    tname = str(d.get("tool") or d.get("name") or "unknown")
    tb = tools_by_caller.setdefault(caller, {})
    tb[tname] = tb.get(tname, 0) + 1
    state = d.get("state") if isinstance(d.get("state"), dict) else {}
    inp = state.get("input") if isinstance(state.get("input"), dict) else {}
    if tname == "subagent":
        target = str(inp.get("agent") or "unknown")
        subagent_by_target[target] = subagent_by_target.get(target, 0) + 1
        if inp.get("sessionID"):
            subagent_continued += 1
        else:
            subagent_new += 1
    elif tname == "skill":
        sid = str(inp.get("id") or "unknown")
        skills_invoked[sid] = skills_invoked.get(sid, 0) + 1

conn.close()

denom = totals["tokens_input"] + totals["tokens_cache_read"] + totals["tokens_cache_write"]
warm_denom = totals["warm_tokens_input"] + totals["warm_tokens_cache_read"]
totals["cache_hit_rate"] = round(totals["tokens_cache_read"] / denom, 4) if denom > 0 else None
totals["warm_cache_hit_rate"] = round(totals["warm_tokens_cache_read"] / warm_denom, 4) if warm_denom > 0 else None
totals["cost_usd"] = round(totals["cost_usd"], 6)

root_ids = sorted(s["id"] for s in sessions if not s["parent_id"])
root_hashes = [hashlib.sha256(r.encode("utf-8")).hexdigest()[:16] for r in root_ids]

payload = {
    "present": True,
    "schema_version": 2,
    "meta": meta,
    "root_session_hashes": root_hashes,
    "unpriced_models": sorted(unpriced),
    "totals": totals,
    "by_agent": by_agent,
    "by_model": by_model,
    "tools_by_caller": tools_by_caller,
    "subagents": {
        "by_target": subagent_by_target,
        "new_spawns": subagent_new,
        "continued_spawns": subagent_continued,
    },
    "skills_invoked": skills_invoked,
}
out_path.parent.mkdir(parents=True, exist_ok=True)
out_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
'''

_MOCK_LLM_SERVER_SCRIPT = r'''#!/usr/bin/env python3
"""Deterministic local OpenAI-compatible mock LLM server for offline CI smoke tests."""
import http.server
import json
import os
import sys
import time

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 4199
FORCE_FAIL = os.environ.get("MOCK_FORCE_FAIL", "0") == "1"
CALL_COUNT = 0

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        if self.path.rstrip("/") in ("/health", "/v1/models"):
            body = json.dumps({"ok": True, "data": [{"id": "mock-model", "object": "model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        global CALL_COUNT
        CALL_COUNT += 1
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            req = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:
            req = {}

        if FORCE_FAIL:
            err = json.dumps({
                "error": {"message": "API Error: Invalid API key provided (simulated forced failure)", "type": "authentication_error"}
            }).encode()
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err)))
            self.end_headers()
            self.wfile.write(err)
            return

        stream = bool(req.get("stream"))
        reply_text = f"MOCK_OK call={CALL_COUNT}"
        usage = {
            "prompt_tokens": 1200,
            "completion_tokens": 40,
            "total_tokens": 1240,
            "prompt_tokens_details": {"cached_tokens": 800 if CALL_COUNT > 1 else 0},
        }
        if stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            chunks = [
                {
                    "id": f"chatcmpl-mock-{CALL_COUNT}",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": "mock-model",
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": reply_text}, "finish_reason": None}],
                },
                {
                    "id": f"chatcmpl-mock-{CALL_COUNT}",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": "mock-model",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": usage,
                },
            ]
            for ch in chunks:
                self.wfile.write(f"data: {json.dumps(ch)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        body = json.dumps({
            "id": f"chatcmpl-mock-{CALL_COUNT}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": "mock-model",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": reply_text}, "finish_reason": "stop"}],
            "usage": usage,
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
'''


class HardenedOpenCodeBenchAgent(BaseInstalledAgent):
    """Hardened OpenCode V2 benchmark adapter with strict credential & artifact isolation."""

    capabilities = AgentCapabilities(
        native_web_tools=True,
        resume=True,
    )

    def __init__(
        self,
        logs_dir: Path,
        arm: str = "stock-sol",
        arms_config_path: str | None = None,
        pricing_config_path: str | None = None,
        cache_dir: str | None = None,
        auth_mode: str | None = None,
        auth_providers: str | None = None,
        scoped_api_key_env: str | None = None,
        scoped_base_url: str | None = None,
        mock_force_fail: bool = False,
        *args: Any,
        **kwargs: Any,
    ):
        self._cfg = load_arms_config(arms_config_path)
        self._pricing_path = Path(pricing_config_path) if pricing_config_path else DEFAULT_PRICING_CONFIG
        self._pricing = load_pricing_config(self._pricing_path)
        if arm not in self._cfg["arms"]:
            valid = ", ".join(sorted(self._cfg["arms"]))
            raise ValueError(f"Unknown arm {arm!r}. Valid arms: {valid}")

        self._arm_name = arm
        self._arm = copy.deepcopy(self._cfg["arms"][arm])
        self._opencode_version = str(self._cfg["opencode_version"])
        self._cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
        self._auth_mode = str(
            auth_mode if auth_mode is not None else (self._arm.get("auth_mode") or "host_export")
        )
        self._third_party_plugins = list(self._arm.get("third_party_plugins") or [])

        # HARD SECURITY BARRIER: Never run third-party plugins with personal host credentials
        if self._third_party_plugins and self._auth_mode == "host_export":
            raise RuntimeError(
                f"Security policy violation: arm {arm!r} declares third_party_plugins "
                f"{self._third_party_plugins} and cannot run with auth_mode='host_export'. "
                "Use auth_mode='scoped_env' or auth_mode='mock'."
            )

        raw_providers = auth_providers or self._arm.get("auth_providers") or self._cfg.get("default_auth_providers") or ["github-copilot"]
        self._auth_providers = (
            [p.strip() for p in raw_providers.split(",") if p.strip()]
            if isinstance(raw_providers, str)
            else list(raw_providers)
        )
        self._scoped_api_key_env = scoped_api_key_env or self._arm.get("scoped_api_key_env")
        self._scoped_base_url = scoped_base_url or self._arm.get("scoped_base_url")
        self._mock_force_fail = bool(mock_force_fail or self._arm.get("mock_force_fail", False))

        self._native_session_id: str | None = None
        self._turn_index = 0
        self._turn_timings: list[dict[str, Any]] = []
        self._error_classes: list[str] = []

        kwargs.setdefault("model_name", self._arm["model"])
        kwargs.setdefault("version", self._opencode_version)
        super().__init__(logs_dir, *args, **kwargs)

    @staticmethod
    @override
    def name() -> str:
        return "agent-toolkit-bench"

    @override
    def to_agent_info(self):
        return super().to_agent_info().model_copy(
            update={
                "name": f"toolkit-{self._arm_name}",
                "version": self._opencode_version,
            }
        )

    def _runtime_env(self) -> dict[str, str]:
        env = {
            "OPENCODE_FAKE_VCS": "git",
            "XDG_CONFIG_HOME": f"{_RUNTIME_ROOT}/xdg-config",
            "XDG_DATA_HOME": f"{_RUNTIME_ROOT}/xdg-data",
            "XDG_STATE_HOME": f"{_RUNTIME_ROOT}/xdg-state",
            "XDG_CACHE_HOME": "/opt/opencode-cache",
        }
        if self._auth_mode == "mock":
            env["BENCH_MOCK_API_KEY"] = "mock-non-secret-key"
        elif self._auth_mode == "scoped_env" and self._scoped_api_key_env:
            val = os.environ.get(self._scoped_api_key_env, "")
            if not val:
                raise RuntimeError(f"Missing required scoped credential env var: {self._scoped_api_key_env}")
            env["BENCH_SCOPED_API_KEY"] = val
        return env

    def _build_opencode_json(self) -> dict[str, Any]:
        config: dict[str, Any] = copy.deepcopy(self._arm.get("opencode_config") or {})
        if self._third_party_plugins:
            plugins = list(config.get("plugins") or [])
            for p in self._third_party_plugins:
                if p not in plugins:
                    plugins.append(p)
            config["plugins"] = plugins

        policies = list(config.get("policies") or [])
        policies.extend(
            [
                {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
                {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
            ]
        )
        if self._arm.get("disable_subagents"):
            policies.append({"action": "tool.use", "resource": "subagent:*", "effect": "deny"})
        config["policies"] = policies

        agent_cfg = dict(config.get("agent") or {})
        agent_cfg.setdefault("title", {"disable": True})
        config["agent"] = agent_cfg

        if self._auth_mode == "mock":
            config["providers"] = {
                "mock": {
                    "package": "@opencode/ai/providers/openai-compatible",
                    "name": "Local Mock LLM",
                    "settings": {
                        "baseURL": "http://127.0.0.1:4199/v1",
                        "apiKey": "{env:BENCH_MOCK_API_KEY}",
                    },
                    "models": {"mock-model": {}},
                }
            }
        elif self._auth_mode == "scoped_env" and self._scoped_base_url:
            prov_name = str(self._arm["model"]).split("/")[0]
            bare_model = str(self._arm["model"]).split("/")[-1].split("#")[0]
            config.setdefault("providers", {})[prov_name] = {
                "package": "@opencode/ai/providers/openai-compatible",
                "name": f"Scoped Benchmark Provider ({prov_name})",
                "settings": {
                    "baseURL": self._scoped_base_url,
                    "apiKey": "{env:BENCH_SCOPED_API_KEY}",
                },
                "models": {bare_model: {}},
            }
        return config

    def _export_host_auth(self) -> str:
        combined: list[Any] = []
        for prov in self._auth_providers:
            proc = subprocess.run(
                ["opencode", "auth", "export", prov],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                raise RuntimeError(f"Failed to export host auth for {prov!r}: {proc.stderr.strip()}")
            items = json.loads(proc.stdout)
            if isinstance(items, list):
                combined.extend(items)
            elif items:
                combined.append(items)
        if not combined:
            raise RuntimeError(f"Empty host auth export for {self._auth_providers}")
        return json.dumps(combined)

    @override
    async def install(self, environment: BaseEnvironment) -> None:
        await self.ensure_system_dependencies(environment, ("ca_certificates", "tar", "python3"))
        probe = await self.exec_as_root(
            environment,
            "if [ -f /etc/alpine-release ] || ldd --version 2>&1 | grep -qi musl; "
            "then echo musl; else echo glibc; fi",
        )
        libc = (probe.stdout or "").strip().splitlines()[-1]
        tar_name = (
            f"opencode-cli-linux-x64-musl-{self._opencode_version}.tgz"
            if libc == "musl"
            else f"opencode-cli-linux-x64-{self._opencode_version}.tgz"
        )
        local_tar = self._cache_dir / tar_name
        if not local_tar.is_file():
            raise FileNotFoundError(
                f"Cached OpenCode tarball missing: {local_tar}. Run benchmarks/scripts/fetch_runtime_cache.py first."
            )
        await environment.upload_file(local_tar, "/tmp/opencode-cli.tgz")
        await self.exec_as_root(
            environment,
            "set -euo pipefail; "
            "rm -rf /tmp/oc-extract && mkdir -p /tmp/oc-extract /opt/opencode-cache/opencode /opt/bench-collector && "
            "tar -xzf /tmp/opencode-cli.tgz -C /tmp/oc-extract && "
            f"install -m 755 /tmp/oc-extract/package/bin/opencode {_BINARY_PATH} && "
            "rm -rf /tmp/oc-extract /tmp/opencode-cli.tgz && "
            "chmod -R 777 /opt/opencode-cache && chmod 755 /opt/bench-collector && "
            f'{_BINARY_PATH} --version | grep -qx "opencode v{self._opencode_version}"',
        )

        # Install root-owned unwritable collector + pricing + mock server outside /logs/agent
        await self._upload_config_text(
            environment,
            content=_IN_CONTAINER_COLLECTOR_SCRIPT,
            remote_path=_COLLECTOR_PATH,
            filename="collect_metrics.py",
        )
        await self._upload_config_text(
            environment,
            content=_MOCK_LLM_SERVER_SCRIPT,
            remote_path=_MOCK_SERVER_PATH,
            filename="mock_llm_server.py",
        )
        await environment.upload_file(self._pricing_path, "/opt/bench-collector/pricing.json")
        await self.exec_as_root(
            environment,
            f"chmod 755 {_COLLECTOR_PATH} {_MOCK_SERVER_PATH} && chmod 644 /opt/bench-collector/pricing.json",
        )

        # Pre-install third-party plugins into /opt/opencode-cache if requested
        if self._third_party_plugins:
            for spec in self._third_party_plugins:
                await self.exec_as_root(
                    environment,
                    f"XDG_CONFIG_HOME=/tmp/plug-cfg XDG_CACHE_HOME=/opt/opencode-cache "
                    f"XDG_DATA_HOME=/tmp/plug-data {_BINARY_PATH} plugin add {shlex.quote(spec)} && "
                    "rm -rf /tmp/plug-cfg /tmp/plug-data && chmod -R a+rX /opt/opencode-cache",
                )

    @override
    async def configure(self, environment: BaseEnvironment) -> None:
        await self.exec_as_root(
            environment,
            f"mkdir -p {_RUNTIME_ROOT}/xdg-config/opencode {_RUNTIME_ROOT}/xdg-data/opencode "
            f"{_RUNTIME_ROOT}/xdg-state/opencode {_RUNTIME_ROOT}/logs && chmod -R 700 {_RUNTIME_ROOT}",
        )

    async def _ensure_runtime_prepared(self, environment: BaseEnvironment) -> dict[str, str]:
        env = self._runtime_env()
        cfg_dir = f"{_RUNTIME_ROOT}/xdg-config/opencode"
        sentinel = f"{cfg_dir}/.bench-ready"

        probe = await environment.exec(command=f"test -f {shlex.quote(sentinel)}")
        if probe.return_code == 0:
            return env

        await self.exec_as_agent(
            environment,
            f"mkdir -p {cfg_dir} {_RUNTIME_ROOT}/xdg-data/opencode "
            f"{_RUNTIME_ROOT}/xdg-state/opencode {_RUNTIME_ROOT}/logs",
            env=env,
        )

        await self._upload_config_text(
            environment,
            content=json.dumps(self._build_opencode_json(), indent=2) + "\n",
            remote_path=f"{cfg_dir}/opencode.json",
            filename="opencode.json",
        )

        # Optional global AGENTS.md (from repo path or inline)
        agents_md_path = self._arm.get("global_agents_md_file")
        if agents_md_path:
            content = (TOOLKIT_ROOT / agents_md_path).read_text(encoding="utf-8")
            await self._upload_config_text(
                environment,
                content=content,
                remote_path=f"{cfg_dir}/AGENTS.md",
                filename="AGENTS.md",
            )
        elif self._arm.get("global_agents_md"):
            await self._upload_config_text(
                environment,
                content=str(self._arm["global_agents_md"]),
                remote_path=f"{cfg_dir}/AGENTS.md",
                filename="AGENTS.md",
            )

        # Optional native agents loaded from toolkit repo or inline
        agents_dir_rel = self._arm.get("agents_dir")
        expected_agents = {str(self._arm["primary_agent"])}
        if agents_dir_rel:
            src_agents = TOOLKIT_ROOT / agents_dir_rel
            await self.exec_as_agent(environment, f"mkdir -p {cfg_dir}/agents", env=env)
            for md in sorted(src_agents.glob("*.md")):
                text = md.read_text(encoding="utf-8")
                # Optional model overrides for factorial experiments
                overrides = (self._arm.get("agent_model_overrides") or {}).get(md.stem)
                if overrides:
                    lines = text.splitlines()
                    new_lines = []
                    for line in lines:
                        if line.startswith("model:") and "model" in overrides:
                            new_lines.append(f"model: {overrides['model']}")
                        elif line.startswith("variant:") and "variant" in overrides:
                            new_lines.append(f"variant: {overrides['variant']}")
                        else:
                            new_lines.append(line)
                    text = "\n".join(new_lines) + "\n"
                await self._upload_config_text(
                    environment,
                    content=text,
                    remote_path=f"{cfg_dir}/agents/{md.name}",
                    filename=md.name,
                )
                expected_agents.add(md.stem)

        # Optional skills loaded from toolkit repo (core or specific skill paths)
        skill_paths: list[str] = list(self._arm.get("skill_paths") or [])
        if skill_paths:
            await self.exec_as_agent(environment, f"mkdir -p {cfg_dir}/skills", env=env)
            for rel_skill in skill_paths:
                sdir = TOOLKIT_ROOT / rel_skill
                if not (sdir / "SKILL.md").is_file():
                    raise FileNotFoundError(f"Configured skill missing SKILL.md: {sdir}")
                dest_skill = f"{cfg_dir}/skills/{sdir.name}"
                await self.exec_as_agent(environment, f"mkdir -p {shlex.quote(dest_skill)}", env=env)
                for f in sorted(sdir.rglob("*")):
                    if f.is_file():
                        sub = f.relative_to(sdir).as_posix()
                        rpath = f"{dest_skill}/{sub}"
                        await self.exec_as_agent(
                            environment,
                            f"mkdir -p {shlex.quote(str(Path(rpath).parent))}",
                            env=env,
                        )
                        await environment.upload_file(f, rpath)

        # Auth preparation by mode
        if self._auth_mode == "host_export":
            auth_json = self._export_host_auth()
            remote_auth = f"/tmp/oc-auth-{uuid.uuid4().hex}.json"
            await self._upload_config_text(
                environment,
                content=auth_json,
                remote_path=remote_auth,
                filename="auth.json",
            )
            try:
                await self.exec_as_agent(
                    environment,
                    f"{_BINARY_PATH} auth import {shlex.quote(remote_auth)}",
                    env=env,
                )
            finally:
                await self.exec_as_root(environment, f"rm -f {shlex.quote(remote_auth)}")
        elif self._auth_mode == "mock":
            ff = "1" if self._mock_force_fail else "0"
            await self.exec_as_root(
                environment,
                "python3 -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:4199/health', timeout=1)\" "
                "2>/dev/null || ("
                f"MOCK_FORCE_FAIL={ff} nohup python3 {_MOCK_SERVER_PATH} 4199 </dev/null >/dev/null 2>&1 & "
                "for _ in 1 2 3 4 5 6 7 8 9 10; do "
                "python3 -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:4199/health', timeout=1)\" "
                "2>/dev/null && exit 0; sleep 0.2; done; exit 1)",
            )

        # Verify expected agents registered before spending tokens
        check = await self.exec_as_agent(
            environment, f"{_BINARY_PATH} debug agents --standalone", env=env
        )
        registered = {a.get("id") for a in json.loads(check.stdout or "[]")}
        missing = sorted(expected_agents - registered)
        if missing:
            raise RuntimeError(
                f"Expected agent(s) {missing} not registered for arm {self._arm_name!r}; "
                f"registered={sorted(str(x) for x in registered)}"
            )

        await self.exec_as_agent(environment, f"touch {shlex.quote(sentinel)}", env=env)
        return env

    async def _collect_aggregate_metrics_in_container(
        self, environment: BaseEnvironment
    ) -> None:
        meta = {
            "arm": self._arm_name,
            "arm_label": self._arm.get("label", self._arm_name),
            "primary_agent": self._arm["primary_agent"],
            "model": self._arm["model"],
            "auth_mode": self._auth_mode,
            "third_party_plugins": self._third_party_plugins,
            "turn_timings": self._turn_timings,
            "error_classes": self._error_classes,
        }
        meta_path = "/tmp/bench-meta.json"
        await self._upload_config_text(
            environment,
            content=json.dumps(meta, indent=2) + "\n",
            remote_path=meta_path,
            filename="bench-meta.json",
        )
        out_path = (self.environment_logs_dir / "trial-metrics.json").as_posix()
        db_path = f"{_RUNTIME_ROOT}/xdg-data/opencode/opencode.db"
        try:
            await self.exec_as_root(
                environment,
                f"python3 {_COLLECTOR_PATH} {shlex.quote(db_path)} "
                f"/opt/bench-collector/pricing.json {shlex.quote(meta_path)} {shlex.quote(out_path)} && "
                f"chmod 444 {shlex.quote(out_path)}",
            )
        finally:
            await self.exec_as_root(environment, f"rm -f {shlex.quote(meta_path)}")

    @override
    @with_prompt_template
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        env = await self._ensure_runtime_prepared(environment)
        self._turn_index += 1
        primary_agent = str(self._arm["primary_agent"])
        model = str(self._arm["model"])

        resume_flag = ""
        if self._resume:
            resume_flag = (
                f"--session {shlex.quote(self._native_session_id)} "
                if self._native_session_id
                else "--continue "
            )

        # Raw JSONL and stderr stay strictly inside container-local /tmp/opencode-runtime/logs
        turn_log = f"{_RUNTIME_ROOT}/logs/turn-{self._turn_index}.jsonl"
        stderr_log = f"{_RUNTIME_ROOT}/logs/turn-{self._turn_index}.stderr.log"
        instr_path = f"/tmp/oc-instruction-{uuid.uuid4().hex}.txt"

        await self._upload_config_text(
            environment,
            content=instruction,
            remote_path=instr_path,
            filename=f"instruction-{self._turn_index}.txt",
        )

        t0 = time.monotonic()
        run_exc: Exception | None = None
        try:
            cmd = (
                f"{_BINARY_PATH} run --standalone "
                f"--agent={shlex.quote(primary_agent)} "
                f"--model={shlex.quote(model)} "
                f"--format=json --thinking --auto "
                f"{resume_flag}"
                f"<{shlex.quote(instr_path)} "
                f">{shlex.quote(turn_log)} 2>{shlex.quote(stderr_log)}"
            )
            await self.exec_as_agent(environment, command=cmd, env=env)
        except Exception as exc:
            run_exc = exc
            self._error_classes.append(exc.__class__.__name__)
        finally:
            await self.exec_as_root(environment, f"rm -f {shlex.quote(instr_path)}")

        elapsed = round(time.monotonic() - t0, 2)

        # Parse ONLY sessionID and structured error summaries inside container (never copy raw stream out!)
        probe = await self.exec_as_root(
            environment,
            "python3 -c 'import json, sys; "
            "p=sys.argv[1]; sid=None; errs=[]; n=0\n"
            "try:\n"
            "  for l in open(p, errors=\"replace\"):\n"
            "    l=l.strip()\n"
            "    if not l.startswith(\"{\"): continue\n"
            "    try: ev=json.loads(l)\n"
            "    except Exception: continue\n"
            "    n+=1\n"
            "    if not sid and isinstance(ev.get(\"sessionID\"), str): sid=ev[\"sessionID\"]\n"
            "    if ev.get(\"type\")==\"error\":\n"
            "      e=ev.get(\"error\")\n"
            "      msg=(e.get(\"data\",{}).get(\"message\") or e.get(\"message\") or str(e)) if isinstance(e,dict) else str(e)\n"
            "      errs.append(str(msg)[:240])\n"
            "except FileNotFoundError: pass\n"
            f"print(json.dumps({{\"sid\":sid,\"errs\":errs[:5],\"events\":n}}))' {shlex.quote(turn_log)}",
        )
        summary = json.loads((probe.stdout or "{}").strip() or "{}")
        if summary.get("sid"):
            self._native_session_id = summary["sid"]

        self._turn_timings.append(
            {
                "turn": self._turn_index,
                "resumed": bool(self._resume),
                "elapsed_sec": elapsed,
                "events": int(summary.get("events") or 0),
            }
        )

        # Always run aggregate-only collector before raising so both pass & fail export clean metrics
        if summary.get("errs") and run_exc is None:
            joined = "; ".join(summary["errs"])

            class _FakeResult:
                return_code = 1
                stdout = joined
                stderr = ""

            run_exc = self._classify_exec_error(f"opencode run ({self._arm_name})", _FakeResult())
            self._error_classes.append(run_exc.__class__.__name__)

        await self._collect_aggregate_metrics_in_container(environment)

        # Immediately delete raw turn logs inside container (keep only opencode.db in /tmp for multi-turn resume)
        await self.exec_as_root(environment, f"rm -f {shlex.quote(turn_log)} {shlex.quote(stderr_log)}")

        if run_exc is not None:
            raise run_exc

    @override
    def populate_context_post_run(self, context: AgentContext) -> None:
        mpath = self.logs_dir / "trial-metrics.json"
        if not mpath.is_file():
            return
        metrics = json.loads(mpath.read_text(encoding="utf-8"))
        if metrics.get("present"):
            t = metrics["totals"]
            context.n_input_tokens = t["tokens_input"] + t["tokens_cache_read"]
            context.n_output_tokens = t["tokens_output"] + t["tokens_reasoning"]
            context.n_cache_tokens = t["tokens_cache_read"]
            context.cost_usd = t["cost_usd"]
            context.metadata = {
                "arm": self._arm_name,
                "assistant_steps": t["assistant_steps"],
                "child_sessions": t["child_sessions"],
                "compactions": t["compactions"],
                "cache_hit_rate": t["cache_hit_rate"],
                "warm_cache_hit_rate": t["warm_cache_hit_rate"],
                "unpriced_models": metrics.get("unpriced_models") or [],
                "subagents": metrics.get("subagents") or {},
                "skills_invoked": metrics.get("skills_invoked") or {},
            }
