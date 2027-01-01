"""Hardened Harbor BaseInstalledAgent for mv2sa/agent-toolkit evaluations.

Security & experimental-design guarantees:
1. Default auth_mode is 'scoped_env' (never 'host_export'). Using 'host_export' requires
   explicit allow_host_credentials=True AND is hard-refused for third-party plugins or
   untrusted remote datasets.
2. Container-local runtime isolation: XDG_DATA_HOME, XDG_STATE_HOME, auth DB, and raw
   JSONL/stderr logs live strictly in ephemeral `/tmp/opencode-runtime/` (never under
   `/logs/agent/`). Credential rows are scrubbed from SQLite immediately after every turn
   (including on asyncio.CancelledError / Harbor timeout) before Harbor's verifier runs.
3. Zero raw provider text returned to host: OpenCode JSONL error events are classified
   strictly inside the container into a fixed Harbor exception-class enum so echoed
   provider secrets never enter Harbor exceptions or logs.
4. Unwritable aggregate-only collector: Root-executed collector exports ONLY allowlisted
   aggregate counters + completed_turns into `/logs/agent/trial-metrics.json` (0444).
5. Fail-closed pricing & deterministic local mock LLM provider for offline CI smoke tests.
"""

from __future__ import annotations

import asyncio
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
    AgentAuthenticationError,
    ApiConnectionClosedError,
    ApiInternalServerError,
    ApiOverloadedError,
    ApiRateLimitError,
    ApiResponseStalledError,
    ApiUsageLimitError,
    BaseInstalledAgent,
    ContextWindowExceededError,
    ModelNotFoundError,
    NonZeroAgentExitCodeError,
    UnknownApiError,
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
_ERROR_CLASSIFIER_PATH = "/opt/bench-collector/classify_turn.py"
_AGENT_USER = "benchagent"
_AGENT_UID = 65000

_ERROR_CLASS_MAP: dict[str, type[NonZeroAgentExitCodeError]] = {
    "ApiRateLimitError": ApiRateLimitError,
    "ApiUsageLimitError": ApiUsageLimitError,
    "ApiInternalServerError": ApiInternalServerError,
    "ApiOverloadedError": ApiOverloadedError,
    "ApiConnectionClosedError": ApiConnectionClosedError,
    "ApiResponseStalledError": ApiResponseStalledError,
    "AgentAuthenticationError": AgentAuthenticationError,
    "ModelNotFoundError": ModelNotFoundError,
    "ContextWindowExceededError": ContextWindowExceededError,
    "UnknownApiError": UnknownApiError,
    "NonZeroAgentExitCodeError": NonZeroAgentExitCodeError,
}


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


_IN_CONTAINER_ERROR_CLASSIFIER = r'''#!/usr/bin/env python3
"""Classify OpenCode JSONL error events inside the container; NEVER echo raw provider text."""
import json
import re
import sys

RULES = [
    (r"rate.?limit|too many requests|\b429\b", "ApiRateLimitError"),
    (r"usage limit|quota exceeded|credit balance|unpaid invoice", "ApiUsageLimitError"),
    (r"401|unauthorized|invalid_api_key|invalid api key|not logged in|authentication_error", "AgentAuthenticationError"),
    (r"500 internal server error|server error mid-response", "ApiInternalServerError"),
    (r"overloaded|serviceunavailable|at capacity|\b50[234]\b", "ApiOverloadedError"),
    (r"connection closed|connection lost|stream closed", "ApiConnectionClosedError"),
    (r"stalled mid-stream|stream idle timeout", "ApiResponseStalledError"),
    (r"context window|prompt is too long|exceeds the maximum number of tokens", "ContextWindowExceededError"),
    (r"model.*not found|cannot use this model|model unavailable", "ModelNotFoundError"),
]

path = sys.argv[1]
sid = None
events = 0
error_class = None

try:
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            events += 1
            if not sid and isinstance(ev.get("sessionID"), str):
                sid = ev["sessionID"]
            if ev.get("type") == "error":
                raw = json.dumps(ev.get("error") or "")
                matched = "UnknownApiError"
                for pat, cls_name in RULES:
                    if re.search(pat, raw, re.IGNORECASE):
                        matched = cls_name
                        break
                error_class = matched
except FileNotFoundError:
    pass

print(json.dumps({"sid": sid, "events": events, "error_class": error_class}))
'''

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
        "schema_version": 2,
        "completed_turns": int(meta.get("completed_turns") or 0),
        "meta": meta,
        "unpriced_models": [],
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    sys.exit(0)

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

ALLOWED_AGENTS = {
    "build", "plan", "architect", "artist", "designer", "explorer",
    "reviewer", "security-reviewer", "scientist", "explore", "general", "compaction", "title",
}
ALLOWED_SUBAGENT_TARGETS = {
    "architect", "artist", "designer", "explorer", "reviewer", "security-reviewer", "scientist", "explore", "general",
}
ALLOWED_TOOLS = {
    "read", "write", "edit", "shell", "bash", "glob", "grep", "subagent", "skill",
    "question", "webfetch", "websearch", "todowrite", "todoread", "list", "patch",
    "multiedit", "lsp", "batch", "execute",
}
ALLOWED_PROVIDERS = {"github-copilot", "openai", "azure", "opencode-go", "anthropic", "google", "scoped", "mock"}
ALLOWED_VARIANTS = {"low", "medium", "high", "xhigh", "max"}
allowed_skills = set(meta.get("allowed_skills") or []) | {"opencode", "report"}


def sanitize_agent(raw):
    s = str(raw or "").strip().lower()
    return s if s in ALLOWED_AGENTS else "other_agent"


def sanitize_model(raw_prov, raw_mid, raw_var):
    bare = str(raw_mid or "").split("/")[-1].split("#")[0].strip()
    if bare not in pricing:
        digest = hashlib.sha256(f"{raw_prov}/{raw_mid}#{raw_var}".encode("utf-8")).hexdigest()[:8]
        return f"unpriced:{digest}", None
    prov = str(raw_prov or "").strip().lower()
    if not prov and "/" in str(raw_mid or ""):
        prov = str(raw_mid).split("/", 1)[0].strip().lower()
    var = str(raw_var or "").strip().lower()
    if not var and "#" in str(raw_mid or ""):
        var = str(raw_mid).split("#", 1)[1].strip().lower()
    key = f"{prov}/{bare}" if prov in ALLOWED_PROVIDERS else bare
    if var in ALLOWED_VARIANTS:
        key = f"{key}#{var}"
    return key, pricing[bare]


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

    agent = sanitize_agent(data.get("agent") or data.get("agentID") or sess.get("agent"))
    msg_agent[row["id"]] = agent

    model_obj = data.get("model")
    raw_prov, raw_mid, raw_var = "", "", ""
    if isinstance(model_obj, dict):
        raw_prov = model_obj.get("providerID") or ""
        raw_mid = model_obj.get("id") or model_obj.get("modelID") or ""
        raw_var = model_obj.get("variant") or ""
    else:
        raw_prov = data.get("providerID") or ""
        raw_mid = data.get("modelID") or data.get("model") or ""
        if not raw_mid:
            sm = sess.get("model") or ""
            try:
                smd = json.loads(sm) if isinstance(sm, str) and sm.startswith("{") else {}
                raw_prov = smd.get("providerID") or ""
                raw_mid = smd.get("id") or sm
                raw_var = smd.get("variant") or ""
            except Exception:
                raw_mid = str(sm)

    model_key, rates = sanitize_model(raw_prov, raw_mid, raw_var)

    tok = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
    cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
    t_in = int(tok.get("input") or 0)
    t_out = int(tok.get("output") or 0)
    t_reas = int(tok.get("reasoning") or 0)
    t_cread = int(cache.get("read") or tok.get("cacheRead") or 0)
    t_cwrite = int(cache.get("write") or tok.get("cacheWrite") or 0)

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
skills_completed_by_caller = {}

for row in conn.execute("SELECT message_id, session_id, data FROM session_part WHERE type = 'tool'"):
    caller = msg_agent.get(row["message_id"]) or sanitize_agent(by_id.get(row["session_id"], {}).get("agent"))
    try:
        d = json.loads(row["data"] or "{}")
    except Exception:
        continue
    raw_tname = str(d.get("tool") or d.get("name") or "").strip().lower()
    tname = raw_tname if raw_tname in ALLOWED_TOOLS else "other_tool"
    tb = tools_by_caller.setdefault(caller, {})
    tb[tname] = tb.get(tname, 0) + 1
    state = d.get("state") if isinstance(d.get("state"), dict) else {}
    inp = state.get("input") if isinstance(state.get("input"), dict) else {}
    if tname == "subagent":
        raw_target = str(inp.get("agent") or "").strip().lower()
        target = raw_target if raw_target in ALLOWED_SUBAGENT_TARGETS else "other_agent"
        subagent_by_target[target] = subagent_by_target.get(target, 0) + 1
        if inp.get("sessionID"):
            subagent_continued += 1
        else:
            subagent_new += 1
    elif tname == "skill":
        raw_sid = str(inp.get("id") or "").strip()
        sid = raw_sid if raw_sid in allowed_skills else "other_skill"
        skills_invoked[sid] = skills_invoked.get(sid, 0) + 1
        if state.get("status") == "completed":
            completed = skills_completed_by_caller.setdefault(caller, {})
            completed[sid] = completed.get(sid, 0) + 1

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
    "completed_turns": int(meta.get("completed_turns") or 0),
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
    "skills_completed_by_caller": skills_completed_by_caller,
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
ECHO_SENTINEL = os.environ.get("MOCK_ECHO_SENTINEL", "MOCK_PROVIDER_SECRET_SENTINEL_9911")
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
                "error": {
                    "message": f"API Error: Invalid API key provided ({ECHO_SENTINEL})",
                    "type": "authentication_error",
                }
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
        allow_host_credentials: bool | str = False,
        untrusted_dataset: bool | str = False,
        auth_providers: str | None = None,
        scoped_api_key_env: str | None = None,
        scoped_base_url: str | None = None,
        mock_force_fail: bool | str = False,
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

        # Merge benchmark-pinned default specialist models below any arm-specific overrides
        # (production agents/*.md omit hardcoded models so users inherit their active session model).
        default_agent_models = copy.deepcopy(self._cfg.get("default_agent_models") or {})
        arm_overrides = dict(default_agent_models)
        arm_overrides.update(self._arm.get("agent_model_overrides") or {})
        if arm_overrides:
            self._arm["agent_model_overrides"] = arm_overrides

        # Default is ALWAYS 'scoped_env' unless the arm explicitly specifies 'mock' or caller opts in
        self._auth_mode = str(
            auth_mode if auth_mode is not None else (self._arm.get("auth_mode") or "scoped_env")
        )
        if self._auth_mode == "mock":
            self._arm["model"] = "mock/mock-model"
            overrides = dict(self._arm.get("agent_model_overrides") or {})
            for spec_agent in ("architect", "artist", "designer", "explorer", "reviewer", "security-reviewer", "scientist"):
                overrides[spec_agent] = {"model": "mock/mock-model"}
            self._arm["agent_model_overrides"] = overrides
        self._allow_host_creds = str(allow_host_credentials).lower() in {"1", "true", "yes"}
        self._untrusted_dataset = str(untrusted_dataset).lower() in {"1", "true", "yes"}
        cfg_plugins = list((self._arm.get("opencode_config") or {}).get("plugins") or [])
        self._third_party_plugins = list(dict.fromkeys([*(self._arm.get("third_party_plugins") or []), *cfg_plugins]))

        # HARD SECURITY BARRIERS
        if self._auth_mode == "host_export":
            if self._third_party_plugins:
                raise RuntimeError(
                    f"Security policy violation: arm {arm!r} declares plugins "
                    f"{self._third_party_plugins} and cannot run with auth_mode='host_export'."
                )
            if self._untrusted_dataset:
                raise RuntimeError(
                    "Security policy violation: auth_mode='host_export' is forbidden on untrusted "
                    "remote datasets; use auth_mode='scoped_env' with a capped API key."
                )
            if not self._allow_host_creds:
                raise RuntimeError(
                    "Security policy: auth_mode='host_export' requires explicit "
                    "allow_host_credentials=true opt-in (trusted local tasks only)."
                )

        self._scoped_api_key_env = scoped_api_key_env or self._arm.get("scoped_api_key_env") or "BENCH_SCOPED_API_KEY"
        self._scoped_base_url = scoped_base_url or self._arm.get("scoped_base_url") or os.environ.get("BENCH_SCOPED_BASE_URL")
        if self._auth_mode == "scoped_env":
            if not self._scoped_base_url:
                raise ValueError(
                    f"Arm {arm!r} uses auth_mode='scoped_env' (model={self._arm['model']!r}) "
                    "but no scoped_base_url / BENCH_SCOPED_BASE_URL was provided."
                )

        raw_providers = auth_providers or self._arm.get("auth_providers") or self._cfg.get("default_auth_providers") or ["github-copilot"]
        self._auth_providers = (
            [p.strip() for p in raw_providers.split(",") if p.strip()]
            if isinstance(raw_providers, str)
            else list(raw_providers)
        )
        self._mock_force_fail = str(mock_force_fail).lower() in {"1", "true", "yes"} or bool(
            self._arm.get("mock_force_fail", False)
        )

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
        elif self._auth_mode == "scoped_env":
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
            # Configure scoped OpenAI-compatible provider for primary model AND any specialist providers
            prov_models: dict[str, set[str]] = {}
            all_model_specs = [str(self._arm["model"])]
            agent_md_list: list[Path] = []
            agents_dir_rel = self._arm.get("agents_dir")
            if agents_dir_rel:
                agent_md_list.extend(sorted((TOOLKIT_ROOT / agents_dir_rel).glob("*.md")))
            for af in (self._arm.get("agent_files") or []):
                p = TOOLKIT_ROOT / af
                if p.is_file() and p not in agent_md_list:
                    agent_md_list.append(p)
            for md in agent_md_list:
                ov = (self._arm.get("agent_model_overrides") or {}).get(md.stem)
                if ov and ov.get("model"):
                    all_model_specs.append(str(ov["model"]))
                else:
                    for line in md.read_text(encoding="utf-8").splitlines():
                        if line.startswith("model:"):
                            all_model_specs.append(line.split(":", 1)[1].strip())
                            break
            for spec in all_model_specs:
                if "/" in spec:
                    p_name, rest = spec.split("/", 1)
                else:
                    p_name, rest = "scoped", spec
                bare = rest.split("#", 1)[0].strip()
                if bare:
                    prov_models.setdefault(p_name.strip(), set()).add(bare)
            providers_cfg = config.setdefault("providers", {})
            for p_name, bare_set in sorted(prov_models.items()):
                providers_cfg[p_name] = {
                    "settings": {
                        "baseURL": self._scoped_base_url,
                        "apiKey": "{env:BENCH_SCOPED_API_KEY}",
                    },
                }
                # OpenCode's own Azure provider uses the Responses API, as real sessions do.
                if p_name != "azure":
                    providers_cfg[p_name] |= {
                        "package": "@opencode/ai/providers/openai-compatible",
                        "name": f"Scoped Benchmark Provider ({p_name})",
                        "models": {m: {} for m in sorted(bare_set)},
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
                raise RuntimeError(f"Failed to export host auth for {prov!r}")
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
            f"if id -u {_AGENT_USER} >/dev/null 2>&1; then "
            f'  test "$(id -u {_AGENT_USER})" = "{_AGENT_UID}" || {{ echo "Pre-existing {_AGENT_USER} UID mismatch"; exit 1; }}; '
            f"else "
            f"  (command -v useradd >/dev/null 2>&1 && useradd -u {_AGENT_UID} -m -s /bin/sh {_AGENT_USER}) || "
            f"  (command -v adduser >/dev/null 2>&1 && adduser -u {_AGENT_UID} -D -s /bin/sh {_AGENT_USER}); "
            f"fi && "
            f'test "$(id -u {_AGENT_USER})" = "{_AGENT_UID}" && '
            f"chown -R {_AGENT_UID}:{_AGENT_UID} /opt/opencode-cache && chmod -R 755 /opt/opencode-cache && "
            "chown root:root /opt/bench-collector && chmod 700 /opt/bench-collector && "
            "(command -v git >/dev/null 2>&1 && git config --system --add safe.directory '*' || true) && "
            f'{_BINARY_PATH} --version | grep -qx "opencode v{self._opencode_version}"',
        )

        for content, rpath, fname in (
            (_IN_CONTAINER_COLLECTOR_SCRIPT, _COLLECTOR_PATH, "collect_metrics.py"),
            (_IN_CONTAINER_ERROR_CLASSIFIER, _ERROR_CLASSIFIER_PATH, "classify_turn.py"),
            (_MOCK_LLM_SERVER_SCRIPT, _MOCK_SERVER_PATH, "mock_llm_server.py"),
        ):
            await self._upload_config_text(
                environment, content=content, remote_path=rpath, filename=fname
            )
        await environment.upload_file(self._pricing_path, "/opt/bench-collector/pricing.json")
        await self.exec_as_root(
            environment,
            f"chown -R root:root /opt/bench-collector && chmod 700 /opt/bench-collector && "
            f"chmod 700 {_COLLECTOR_PATH} {_ERROR_CLASSIFIER_PATH} {_MOCK_SERVER_PATH} && "
            "chmod 600 /opt/bench-collector/pricing.json",
        )

        if self._third_party_plugins:
            for spec in self._third_party_plugins:
                await self.exec_as_root(
                    environment,
                    f"XDG_CONFIG_HOME=/tmp/plug-cfg XDG_CACHE_HOME=/opt/opencode-cache "
                    f"XDG_DATA_HOME=/tmp/plug-data {_BINARY_PATH} plugin add {shlex.quote(spec)} && "
                    "rm -rf /tmp/plug-cfg /tmp/plug-data && chmod -R a+rX /opt/opencode-cache",
                )

    async def _exec_unprivileged(
        self,
        environment: BaseEnvironment,
        command: str,
        *,
        env: dict[str, str] | None = None,
    ) -> Any:
        """Run agent workload strictly as verified numeric UID/GID (never root)."""
        return await environment.exec(command=command, env=env, user=f"{_AGENT_UID}:{_AGENT_UID}")

    @override
    async def configure(self, environment: BaseEnvironment) -> None:
        logs_dir_posix = self.environment_logs_dir.as_posix()
        await self.exec_as_root(
            environment,
            "set -euo pipefail; "
            f"mkdir -p {_RUNTIME_ROOT}/xdg-config/opencode {_RUNTIME_ROOT}/xdg-data/opencode "
            f"{_RUNTIME_ROOT}/xdg-state/opencode {_RUNTIME_ROOT}/logs {shlex.quote(logs_dir_posix)} && "
            f"chown -R {_AGENT_UID}:{_AGENT_UID} {_RUNTIME_ROOT} && chmod -R 700 {_RUNTIME_ROOT} && "
            f'logs_uid=$(python3 -c "import os; print(os.stat({logs_dir_posix!r}).st_uid)") && '
            f'test "$logs_uid" != "{_AGENT_UID}" && '
            f"chmod 755 {shlex.quote(logs_dir_posix)} && "
            f"(test -d /workspace && ! test -L /workspace && chown -R {_AGENT_UID}:{_AGENT_UID} /workspace || true)",
        )

    async def _reap_unprivileged_processes(self, environment: BaseEnvironment) -> None:
        """Stop and reap any lingering processes owned by _AGENT_UID before collecting metrics."""
        reap_py = (
            "import os, signal, time\n"
            f"target_uid = {_AGENT_UID}\n"
            "for sig in (signal.SIGTERM, signal.SIGKILL):\n"
            "    found = False\n"
            "    for entry in os.listdir('/proc'):\n"
            "        if not entry.isdigit(): continue\n"
            "        try:\n"
            "            st = os.stat(f'/proc/{entry}')\n"
            "            if st.st_uid == target_uid:\n"
            "                os.kill(int(entry), sig)\n"
            "                found = True\n"
            "        except OSError:\n"
            "            pass\n"
            "    if not found: break\n"
            "    time.sleep(0.2)\n"
        )
        res = await self.exec_as_root(environment, f"python3 -c {shlex.quote(reap_py)}")
        if res.return_code != 0:
            raise RuntimeError("Failed to reap unprivileged container processes")

    async def _import_transient_host_auth(
        self, environment: BaseEnvironment, env: dict[str, str]
    ) -> None:
        # Refuse host_export if the task workspace embeds project-local OpenCode plugins
        plug_check = await self.exec_as_root(
            environment,
            "python3 -c 'import os, pathlib, re, sys\n"
            "ws = pathlib.Path(\"/workspace\")\n"
            "if (ws / \".opencode\" / \"plugins\").exists(): sys.exit(2)\n"
            "for name in (\"opencode.json\", \"opencode.jsonc\", \".opencode/opencode.json\", \".opencode/opencode.jsonc\"):\n"
            "    p = ws / name\n"
            "    if p.is_file() and re.search(r\"\\\"plugins\\\"\", p.read_text(errors=\"ignore\")): sys.exit(2)\n"
            "sys.exit(0)'",
        )
        if plug_check.return_code != 0:
            raise RuntimeError(
                "Security policy violation: task workspace declares project-local OpenCode plugins; "
                "refusing auth_mode='host_export'."
            )
        auth_json = self._export_host_auth()
        remote_auth = f"/tmp/oc-auth-{uuid.uuid4().hex}.json"
        await self._upload_config_text(
            environment, content=auth_json, remote_path=remote_auth, filename="auth.json"
        )
        await self.exec_as_root(
            environment, f"chown {_AGENT_UID}:{_AGENT_UID} {shlex.quote(remote_auth)} && chmod 600 {shlex.quote(remote_auth)}"
        )
        try:
            await self._exec_unprivileged(
                environment, f"{_BINARY_PATH} auth import {shlex.quote(remote_auth)}", env=env
            )
        finally:
            await self.exec_as_root(environment, f"rm -f {shlex.quote(remote_auth)}")

    async def _scrub_container_credentials(self, environment: BaseEnvironment) -> None:
        """Delete credential rows from container SQLite before returning control to verifier."""
        db_path = f"{_RUNTIME_ROOT}/xdg-data/opencode/opencode.db"
        scrub_py = (
            f"import sqlite3, os\np={db_path!r}\n"
            "if os.path.isfile(p):\n"
            "    c=sqlite3.connect(p)\n"
            "    tables={r[0] for r in c.execute(\"SELECT name FROM sqlite_master WHERE type='table'\")}\n"
            "    for t in ('credential', 'env_secret'):\n"
            "        if t in tables: c.execute(f'DELETE FROM {t}')\n"
            "    c.commit(); c.close()\n"
        )
        res = await self.exec_as_root(environment, f"python3 -c {shlex.quote(scrub_py)}")
        if res.return_code != 0:
            raise RuntimeError("Failed to scrub container SQLite credentials")

    async def _ensure_runtime_prepared(self, environment: BaseEnvironment) -> dict[str, str]:
        env = self._runtime_env()
        cfg_dir = f"{_RUNTIME_ROOT}/xdg-config/opencode"
        sentinel = f"{cfg_dir}/.bench-ready"

        probe = await environment.exec(command=f"test -f {shlex.quote(sentinel)}")
        if probe.return_code == 0:
            # Re-import transient host auth right before resumed turn (scrubbed after every turn)
            if self._auth_mode == "host_export":
                await self._import_transient_host_auth(environment, env)
            return env

        await self.exec_as_root(
            environment,
            f"mkdir -p {cfg_dir} {_RUNTIME_ROOT}/xdg-data/opencode "
            f"{_RUNTIME_ROOT}/xdg-state/opencode {_RUNTIME_ROOT}/logs",
        )

        await self._upload_config_text(
            environment,
            content=json.dumps(self._build_opencode_json(), indent=2) + "\n",
            remote_path=f"{cfg_dir}/opencode.json",
            filename="opencode.json",
        )

        agents_md_path = self._arm.get("global_agents_md_file")
        if agents_md_path:
            content = (TOOLKIT_ROOT / agents_md_path).read_text(encoding="utf-8")
            await self._upload_config_text(
                environment, content=content, remote_path=f"{cfg_dir}/AGENTS.md", filename="AGENTS.md"
            )
        elif self._arm.get("global_agents_md"):
            await self._upload_config_text(
                environment,
                content=str(self._arm["global_agents_md"]),
                remote_path=f"{cfg_dir}/AGENTS.md",
                filename="AGENTS.md",
            )

        agents_dir_rel = self._arm.get("agents_dir")
        agent_files_rel: list[str] = list(self._arm.get("agent_files") or [])
        agent_md_paths: list[Path] = []
        if agents_dir_rel:
            agent_md_paths.extend(sorted((TOOLKIT_ROOT / agents_dir_rel).glob("*.md")))
        for af in agent_files_rel:
            p = TOOLKIT_ROOT / af
            if not p.is_file():
                raise FileNotFoundError(f"Configured agent_file missing: {p}")
            if p not in agent_md_paths:
                agent_md_paths.append(p)

        expected_agents = {str(self._arm["primary_agent"])}
        if agent_md_paths:
            await self.exec_as_root(environment, f"mkdir -p {cfg_dir}/agents")
            for md in agent_md_paths:
                text = md.read_text(encoding="utf-8")
                overrides = (self._arm.get("agent_model_overrides") or {}).get(md.stem)
                if overrides:
                    new_lines = []
                    ov_model = overrides.get("model")
                    ov_var = overrides.get("variant")
                    combined = (
                        f"{ov_model}#{ov_var}" if (ov_model and ov_var and "#" not in ov_model) else ov_model
                    )
                    replaced_model = False
                    fm_delims = 0
                    for line in text.splitlines():
                        if line.strip() == "---":
                            fm_delims += 1
                            if fm_delims == 2 and combined and not replaced_model:
                                new_lines.append(f"model: {combined}")
                                replaced_model = True
                            new_lines.append(line)
                        elif fm_delims == 1 and line.startswith("model:") and combined:
                            new_lines.append(f"model: {combined}")
                            replaced_model = True
                        elif fm_delims == 1 and line.startswith("variant:") and ov_var:
                            continue
                        else:
                            new_lines.append(line)
                    text = "\n".join(new_lines) + "\n"
                await self._upload_config_text(
                    environment, content=text, remote_path=f"{cfg_dir}/agents/{md.name}", filename=md.name
                )
                expected_agents.add(md.stem)

        skill_paths: list[str] = list(self._arm.get("skill_paths") or [])
        if skill_paths:
            await self.exec_as_root(environment, f"mkdir -p {cfg_dir}/skills")
            for rel_skill in skill_paths:
                sdir = TOOLKIT_ROOT / rel_skill
                if not (sdir / "SKILL.md").is_file():
                    raise FileNotFoundError(f"Configured skill missing SKILL.md: {sdir}")
                dest_skill = f"{cfg_dir}/skills/{sdir.name}"
                await self.exec_as_root(environment, f"mkdir -p {shlex.quote(dest_skill)}")
                for f in sorted(sdir.rglob("*")):
                    if f.is_file():
                        sub = f.relative_to(sdir).as_posix()
                        rpath = f"{dest_skill}/{sub}"
                        await self.exec_as_root(
                            environment, f"mkdir -p {shlex.quote(str(Path(rpath).parent))}"
                        )
                        await environment.upload_file(f, rpath)

        # Ensure runtime config/data/state belong exclusively to numeric _AGENT_UID
        await self.exec_as_root(
            environment, f"chown -R {_AGENT_UID}:{_AGENT_UID} {_RUNTIME_ROOT} && chmod -R u+rwX,go-rwx {_RUNTIME_ROOT}"
        )

        if self._auth_mode == "host_export":
            await self._import_transient_host_auth(environment, env)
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

        check = await self._exec_unprivileged(
            environment, f"{_BINARY_PATH} debug agents --standalone", env=env
        )
        registered = {a.get("id") for a in json.loads(check.stdout or "[]")}
        missing = sorted(expected_agents - registered)
        if missing:
            raise RuntimeError(
                f"Expected agent(s) {missing} not registered for arm {self._arm_name!r}"
            )

        await self._exec_unprivileged(environment, f"touch {shlex.quote(sentinel)}", env=env)
        return env

    async def _collect_aggregate_metrics_in_container(
        self, environment: BaseEnvironment
    ) -> None:
        allowed_skills = sorted(Path(p).name for p in (self._arm.get("skill_paths") or []))
        meta = {
            "arm": self._arm_name,
            "arm_label": self._arm.get("label", self._arm_name),
            "primary_agent": self._arm["primary_agent"],
            "model": self._arm["model"],
            "auth_mode": self._auth_mode,
            "third_party_plugins": self._third_party_plugins,
            "allowed_skills": allowed_skills,
            "completed_turns": self._turn_index,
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
            res = await self.exec_as_root(
                environment,
                f"python3 {_COLLECTOR_PATH} {shlex.quote(db_path)} "
                f"/opt/bench-collector/pricing.json {shlex.quote(meta_path)} {shlex.quote(out_path)} && "
                f"chmod 444 {shlex.quote(out_path)}",
            )
            if res.return_code != 0:
                raise RuntimeError("In-container metrics collector exited non-zero")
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

        turn_log = f"{_RUNTIME_ROOT}/logs/turn-{self._turn_index}.jsonl"
        stderr_log = f"{_RUNTIME_ROOT}/logs/turn-{self._turn_index}.stderr.log"
        instr_path = f"/tmp/oc-instruction-{uuid.uuid4().hex}.txt"

        await self._upload_config_text(
            environment,
            content=instruction,
            remote_path=instr_path,
            filename=f"instruction-{self._turn_index}.txt",
        )
        # Remove any stale previous-turn metrics file before launching the turn, and make instruction readable by benchagent
        stale_metrics = (self.environment_logs_dir / "trial-metrics.json").as_posix()
        await self.exec_as_root(
            environment,
            f"rm -f {shlex.quote(stale_metrics)} && chown {_AGENT_UID}:{_AGENT_UID} {shlex.quote(instr_path)} && chmod 600 {shlex.quote(instr_path)}",
        )

        t0 = time.monotonic()
        run_rc_failed = False
        classified_error: str | None = None
        cancelled = False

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
            res = await self._exec_unprivileged(environment, cmd, env=env)
            if res.return_code != 0:
                run_rc_failed = True
        except asyncio.CancelledError:
            cancelled = True
            self._error_classes.append("AgentTimeoutError")
            raise
        finally:
            elapsed = round(time.monotonic() - t0, 2)
            finalize_error: Exception | None = None

            async def _finalize() -> None:
                nonlocal classified_error
                try:
                    # 1. Stop and reap any lingering unprivileged workload processes BEFORE collecting
                    await self._reap_unprivileged_processes(environment)
                    await self.exec_as_root(environment, f"rm -f {shlex.quote(instr_path)}")
                    probe = await self.exec_as_root(
                        environment, f"python3 {_ERROR_CLASSIFIER_PATH} {shlex.quote(turn_log)}"
                    )
                    summary = json.loads((probe.stdout or "{}").strip() or "{}")
                    if summary.get("sid"):
                        self._native_session_id = summary["sid"]
                    if summary.get("error_class"):
                        classified_error = str(summary["error_class"])
                        self._error_classes.append(classified_error)
                    elif run_rc_failed:
                        classified_error = "NonZeroAgentExitCodeError"
                        self._error_classes.append(classified_error)

                    self._turn_timings.append(
                        {
                            "turn": self._turn_index,
                            "resumed": bool(self._resume),
                            "elapsed_sec": elapsed,
                            "events": int(summary.get("events") or 0),
                            "cancelled": cancelled,
                        }
                    )
                    await self._collect_aggregate_metrics_in_container(environment)
                finally:
                    # 2. INDEPENDENT scrubbing finally: ALWAYS remove raw logs & scrub SQLite credentials
                    # even if error classification or metrics collection fails!
                    await self.exec_as_root(
                        environment, f"rm -f {shlex.quote(turn_log)} {shlex.quote(stderr_log)} {shlex.quote(instr_path)}"
                    )
                    await self._scrub_container_credentials(environment)

            try:
                await asyncio.shield(_finalize())
            except Exception as exc:
                finalize_error = exc

        if finalize_error is not None and not cancelled:
            raise RuntimeError(
                f"Benchmark turn finalization/scrubbing failed on arm {self._arm_name}: {type(finalize_error).__name__}"
            ) from finalize_error

        if classified_error is not None:
            exc_cls = _ERROR_CLASS_MAP.get(classified_error, NonZeroAgentExitCodeError)
            # Emit ONLY the fixed error class and arm name — NEVER raw provider text!
            raise exc_cls(f"OpenCode V2 turn {self._turn_index} failed ({classified_error}) on arm {self._arm_name}")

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
                "completed_turns": metrics.get("completed_turns", 0),
                "assistant_steps": t["assistant_steps"],
                "child_sessions": t["child_sessions"],
                "compactions": t["compactions"],
                "cache_hit_rate": t["cache_hit_rate"],
                "warm_cache_hit_rate": t["warm_cache_hit_rate"],
                "unpriced_models": metrics.get("unpriced_models") or [],
                "subagents": metrics.get("subagents") or {},
                "skills_invoked": metrics.get("skills_invoked") or {},
            }
