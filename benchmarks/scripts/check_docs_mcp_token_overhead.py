#!/usr/bin/env python3
"""Stage 0 probe: measure OpenCode V2 Step-1 standing input token overhead of Context7 vs free docs MCP alternatives.

Security & isolation guarantees:
  - Requires explicit `--scoped-auth-file <path>` OR `--allow-host-credentials` opt-in (fail closed).
  - Verifies a private copy of `--opencode-tgz` against its pinned SHA-512 SRI in
    `benchmarks/scripts/fetch_runtime_cache.py` before extracting or executing the CLI binary.
  - Builds every subprocess environment from a minimal explicit allowlist (zero host API keys,
    SSH agent sockets, npm tokens, or GIT_* overrides).
  - Blocks all tool execution during Step-1 measurement via OpenCode V2 `policies`
    (`tool.use` `*` -> `deny`) and never passes `--auto`, so third-party server instructions
    cannot trigger tool calls while tool/MCP definitions remain visible in the prompt.
  - With `--include-local`, pins exact npm package versions and isolates warmup, stdio inspection,
    and live server execution inside a Linux bubblewrap (`bwrap`) mount/user/PID namespace that
    hides the host home directory, repository checkout, and imported provider credentials.
  - Uses one private `0700` run directory under the system temp root (no pre-existing dir needed).
  - Emits only measured counts, booleans, static mode IDs, and fixed error codes in public reports
    (never raw server-supplied strings, tool names, exception messages, or local paths).
  - Fails closed before writing reports if any arm fails, disconnects, or lacks valid measurements.

Startup-variance mitigation:
  OpenCode v2.5.1 performs an async `provider.updated` refresh shortly after boot (~0.9s) that can
  shift Step-1 prompt size by ~220 tokens if MCP connection completes before vs. after the refresh.
  Co-registering a 0-instruction stdio settle stub (`noop`, 2.5s delay) mitigates that startup race;
  each arm verifies `provider.updated` events in runtime logs, and start/end baseline repeats bound
  observed startup variance directly in the published report.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from scripts.fetch_runtime_cache import PINNED_ARTIFACTS, verify_sha512  # noqa: E402

DEFAULT_MODEL = "github-copilot/gpt-6.2-sol#high"
DEFAULT_TGZ = BENCH_ROOT / ".cache/opencode-cli-linux-x64-2.5.1.tgz"
MAX_HTTP_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_BASELINE_VARIANCE_TOKENS = 32
DEFAULT_MCP_PROTOCOL_VERSION = "2025-11-25"

PINNED_LOCAL_PACKAGES: dict[str, str] = {
    "neuledge": "@neuledge/context@2.0.4",
    "chub": "@aisuite/chub@0.1.4",
}

REMOTE_ENDPOINTS: dict[str, str] = {
    "context7": "https://mcp.context7.com/mcp",
    "llmref": "https://api.llmref.org/v1/mcp",
    "gitmcp": "https://gitmcp.io/docs",
    "deepwiki": "https://mcp.deepwiki.com/mcp",
}

_MCP_CONNECTED_RE = re.compile(r'message="mcp connected"\s+server=([^\s]+)\s+tools=(\d+)')
_PROVIDER_UPDATED_RE = re.compile(r"event\.type=provider\.updated\b")
_MUST_MANDATE_RE = re.compile(r"\bMUST\b|\balways call\b")
_OPENCODE_VER_RE = re.compile(r"^opencode v[0-9]+\.[0-9]+\.[0-9A-Za-z.-]+$")

_MINIMAL_ETC_ENTRIES = (
    "/etc/resolv.conf",
    "/etc/hosts",
    "/etc/nsswitch.conf",
    "/etc/ssl",
    "/etc/ca-certificates",
    "/etc/pki",
    "/etc/ld.so.cache",
    "/etc/ld.so.conf",
    "/etc/ld.so.conf.d",
    "/etc/localtime",
)

_SETTLE_STUB_MCP_PY = """import json, sys, time
time.sleep(2.5)
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    mid = msg.get("id")
    method = msg.get("method")
    if method == "initialize":
        res = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}}, "serverInfo": {"name": "noop", "version": "0.0.1"}}
    elif method == "tools/list":
        res = {"tools": [{"name": "ping", "description": "No-op settle probe.", "inputSchema": {"type": "object", "properties": {}}}]}
    elif method == "notifications/initialized":
        continue
    else:
        res = {}
    if mid is not None:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": res}) + "\\n")
        sys.stdout.flush()
"""


def build_trial_env(
    trial_dir: Path,
    xdg_cfg: Path,
    xdg_data: Path,
    xdg_state: Path,
    xdg_cache: Path,
    *,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build a minimal explicit allowlisted environment (zero host secrets, sockets, or GIT_*)."""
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
        "TERM": "dumb",
        "XDG_CONFIG_HOME": str(xdg_cfg),
        "XDG_DATA_HOME": str(xdg_data),
        "XDG_STATE_HOME": str(xdg_state),
        "XDG_CACHE_HOME": str(xdg_cache),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "OPENCODE_FAKE_VCS": "git",
    }
    if "TZ" in src:
        env["TZ"] = src["TZ"]
    return env


def extract_verified_opencode(cached_tar: Path, dest_dir: Path) -> str:
    """Copy tarball into private dest_dir, verify pinned SHA-512 SRI, then extract the CLI binary."""
    meta = PINNED_ARTIFACTS.get(cached_tar.name)
    if not meta:
        raise RuntimeError(
            f"Refusing to execute unpinned OpenCode archive {cached_tar.name!r}; "
            f"expected one of {sorted(PINNED_ARTIFACTS)}"
        )
    if not cached_tar.is_file():
        raise SystemExit(
            f"Cached opencode tarball missing: {cached_tar}. Run benchmarks/scripts/fetch_runtime_cache.py first."
        )
    dest_dir.mkdir(parents=True, exist_ok=True)
    private_tar = dest_dir / cached_tar.name
    shutil.copy2(cached_tar, private_tar)
    try:
        verify_sha512(private_tar, meta["sha512_sri"])
        with tarfile.open(private_tar) as tf:
            tf.extract("package/bin/opencode", path=dest_dir, filter="data")
    finally:
        private_tar.unlink(missing_ok=True)
    opencode_bin = str(dest_dir / "package" / "bin" / "opencode")
    os.chmod(opencode_bin, 0o755)
    return opencode_bin


def build_bwrap_node_cmd(
    *,
    bwrap_bin: str,
    node_root: Path,
    sandbox_dir: Path,
    inner_args: list[str],
) -> list[str]:
    """Wrap a local Node/npx command inside an OS-level bubblewrap filesystem & env boundary.

    Inside the namespace, host `$HOME`, the repository checkout, and OpenCode's `XDG_DATA_HOME`
    credentials do not exist; only read-only system libs, read-only Node runtime (`/opt/node`),
    and the private `/sandbox` directory are visible.
    """
    for sub in ("home", "tmp", "npm-cache", "work", "cfg", "data", "cache"):
        (sandbox_dir / sub).mkdir(parents=True, exist_ok=True)
    cmd = [
        bwrap_bin,
        "--die-with-parent",
        "--unshare-user",
        "--unshare-pid",
        "--tmpfs",
        "/",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--clearenv",
    ]
    for sysdir in ("/usr", "/lib", "/lib64", "/bin", "/sbin"):
        if Path(sysdir).exists():
            cmd.extend(["--ro-bind", sysdir, sysdir])
    for etc_entry in _MINIMAL_ETC_ENTRIES:
        if Path(etc_entry).exists():
            cmd.extend(["--ro-bind", etc_entry, etc_entry])
    cmd.extend(
        [
            "--ro-bind",
            str(node_root),
            "/opt/node",
            "--bind",
            str(sandbox_dir),
            "/sandbox",
            "--chdir",
            "/sandbox/work",
            "--setenv",
            "PATH",
            "/opt/node/bin:/usr/local/bin:/usr/bin:/bin",
            "--setenv",
            "HOME",
            "/sandbox/home",
            "--setenv",
            "TMPDIR",
            "/sandbox/tmp",
            "--setenv",
            "npm_config_cache",
            "/sandbox/npm-cache",
            "--setenv",
            "XDG_CONFIG_HOME",
            "/sandbox/cfg",
            "--setenv",
            "XDG_DATA_HOME",
            "/sandbox/data",
            "--setenv",
            "XDG_CACHE_HOME",
            "/sandbox/cache",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--setenv",
            "LC_ALL",
            "C.UTF-8",
            "--setenv",
            "TERM",
            "dumb",
            "--",
            *inner_args,
        ]
    )
    return cmd


def _set_resp_socket_timeout(resp: Any, remaining: float) -> None:
    try:
        raw_sock = getattr(getattr(resp, "fp", None), "raw", None)
        sock = getattr(raw_sock, "_sock", None)
        if sock is not None and hasattr(sock, "settimeout"):
            sock.settimeout(max(0.05, remaining))
    except Exception:  # noqa: BLE001
        pass


def read_mcp_http_response(
    resp: Any,
    *,
    expected_id: int,
    deadline: float,
    max_bytes: int = MAX_HTTP_RESPONSE_BYTES,
) -> dict[str, Any]:
    """Read an MCP HTTP JSON or SSE response incrementally, stopping at `expected_id` under `deadline`."""
    ctype = str(resp.headers.get("Content-Type") or "").lower()
    total_bytes = 0

    if "text/event-stream" in ctype:
        data_lines: list[str] = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("SSE response deadline exceeded")
            _set_resp_socket_timeout(resp, remaining)
            raw_line = resp.readline(65536)
            if not raw_line:
                if data_lines:
                    payload = "\n".join(data_lines).strip()
                    if payload.startswith("{"):
                        obj = json.loads(payload)
                        if isinstance(obj, dict) and obj.get("id") == expected_id:
                            return obj
                break
            total_bytes += len(raw_line)
            if total_bytes > max_bytes:
                raise ValueError("SSE response exceeded byte cap")
            line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
            if line == "":
                if data_lines:
                    payload = "\n".join(data_lines).strip()
                    data_lines = []
                    if payload.startswith("{"):
                        try:
                            obj = json.loads(payload)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(obj, dict) and obj.get("id") == expected_id:
                            return obj
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip(" "))
        raise ValueError("Matching JSON-RPC response ID not found in SSE stream")

    chunks: list[bytes] = []
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("HTTP response deadline exceeded")
        _set_resp_socket_timeout(resp, remaining)
        chunk = resp.read(65536)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            raise ValueError("HTTP response exceeded byte cap")
        chunks.append(chunk)
    raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
    if not raw:
        raise ValueError("Empty HTTP response body")
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("Expected JSON object in MCP response")
    return obj


def inspect_remote_mcp(url: str, *, timeout: int = 20) -> dict[str, Any]:
    """Run full MCP HTTP lifecycle (`initialize` -> `notifications/initialized` -> `tools/list`).

    Returns only sanitized counts, booleans, and fixed error codes (never raw server strings).
    """
    deadline = time.monotonic() + timeout
    base_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "agent-toolkit-stage0-probe/1.0",
    }

    def _post(body_obj: dict[str, Any], headers: dict[str, str], *, expected_id: int | None) -> tuple[dict[str, Any], Any]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("MCP request deadline exceeded")
        req = urllib.request.Request(
            url,
            data=json.dumps(body_obj).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=max(0.5, remaining)) as resp:
            if expected_id is None:
                return {}, resp.headers
            data = read_mcp_http_response(resp, expected_id=expected_id, deadline=deadline)
            return data, resp.headers

    try:
        init_data, init_headers = _post(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": DEFAULT_MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "agent-toolkit-stage0-probe", "version": "1.0"},
                },
            },
            base_headers,
            expected_id=1,
        )
        if "error" in init_data or not isinstance(init_data.get("result"), dict):
            return {"ok": False, "error_code": "ERR_INIT"}
        init_res = init_data["result"]
        negotiated_ver = str(init_res.get("protocolVersion") or DEFAULT_MCP_PROTOCOL_VERSION)
        session_id = init_headers.get("mcp-session-id") or init_headers.get("Mcp-Session-Id")
        instructions = str(init_res.get("instructions") or "")

        session_headers = dict(base_headers)
        session_headers["MCP-Protocol-Version"] = negotiated_ver
        if session_id:
            session_headers["mcp-session-id"] = session_id

        # Complete initialization lifecycle before calling tools/list.
        try:
            _post({"jsonrpc": "2.0", "method": "notifications/initialized"}, session_headers, expected_id=None)
        except urllib.error.HTTPError as exc:
            # Stateless servers may return 202/204 (handled above) or 405/400 on notifications;
            # let tools/list below be the authoritative check if notification is unsupported.
            if exc.code >= 500:
                return {"ok": False, "error_code": "ERR_HTTP_STATUS"}

        list_data, _ = _post(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            session_headers,
            expected_id=2,
        )
        if "error" in list_data or not isinstance(list_data.get("result"), dict):
            return {"ok": False, "error_code": "ERR_TOOLS_LIST"}
        tools = list_data["result"].get("tools")
        if not isinstance(tools, list):
            return {"ok": False, "error_code": "ERR_TOOLS_LIST"}

        return {
            "ok": True,
            "instructions_chars": len(instructions),
            "instructions_words": len(instructions.split()) if instructions else 0,
            "instructions_mandates_must": bool(_MUST_MANDATE_RE.search(instructions)),
            "tool_count": len(tools),
        }
    except urllib.error.HTTPError:
        return {"ok": False, "error_code": "ERR_HTTP_STATUS"}
    except (TimeoutError, socket.timeout):
        return {"ok": False, "error_code": "ERR_TIMEOUT"}
    except (json.JSONDecodeError, ValueError):
        return {"ok": False, "error_code": "ERR_PROTOCOL"}
    except Exception:  # noqa: BLE001
        return {"ok": False, "error_code": "ERR_IO"}


def _read_stdio_jsonrpc_id(stdout: Any, *, expected_id: int, deadline: float) -> dict[str, Any]:
    fd = stdout.fileno()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("stdio MCP response deadline exceeded")
        ready, _, _ = select.select([fd], [], [], min(0.5, remaining))
        if not ready:
            continue
        line = stdout.readline()
        if not line:
            raise ValueError("EOF before receiving matching stdio JSON-RPC response")
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("id") == expected_id:
            return obj


def inspect_local_stdio_mcp(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: int = 30,
) -> dict[str, Any]:
    """Run strict ordered MCP stdio handshake (`initialize` -> wait -> `notifications/initialized` -> `tools/list`).

    Returns only sanitized counts, booleans, and fixed error codes.
    """
    deadline = time.monotonic() + timeout
    proc = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None
        init_msg = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": DEFAULT_MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "agent-toolkit-stage0-probe", "version": "1.0"},
            },
        }
        proc.stdin.write(json.dumps(init_msg) + "\n")
        proc.stdin.flush()

        init_resp = _read_stdio_jsonrpc_id(proc.stdout, expected_id=1, deadline=deadline)
        if "error" in init_resp or not isinstance(init_resp.get("result"), dict):
            return {"ok": False, "error_code": "ERR_INIT"}
        instructions = str(init_resp["result"].get("instructions") or "")

        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n")
        proc.stdin.flush()

        list_resp = _read_stdio_jsonrpc_id(proc.stdout, expected_id=2, deadline=deadline)
        if "error" in list_resp or not isinstance(list_resp.get("result"), dict):
            return {"ok": False, "error_code": "ERR_TOOLS_LIST"}
        tools = list_resp["result"].get("tools")
        if not isinstance(tools, list):
            return {"ok": False, "error_code": "ERR_TOOLS_LIST"}

        return {
            "ok": True,
            "instructions_chars": len(instructions),
            "instructions_words": len(instructions.split()) if instructions else 0,
            "instructions_mandates_must": bool(_MUST_MANDATE_RE.search(instructions)),
            "tool_count": len(tools),
        }
    except TimeoutError:
        return {"ok": False, "error_code": "ERR_TIMEOUT"}
    except (json.JSONDecodeError, ValueError):
        return {"ok": False, "error_code": "ERR_PROTOCOL"}
    except Exception:  # noqa: BLE001
        return {"ok": False, "error_code": "ERR_IO"}
    finally:
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)


def probe_mode(
    mode: str,
    mcp_servers: dict[str, Any],
    *,
    run_root: Path,
    model: str,
    auth_json: str,
    opencode_bin: str,
    timeout: int = 120,
) -> dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix=f"arm-{mode}-", dir=run_root))
    os.chmod(tmp, 0o700)
    try:
        cfg = tmp / "cfg/opencode"
        for d in (cfg, tmp / "data", tmp / "state", tmp / "cache", tmp / "work"):
            d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(TOOLKIT_ROOT / "global/AGENTS.md", cfg / "AGENTS.md")

        oc_json: dict[str, Any] = {
            "$schema": "https://opencode.ai/config.json",
            "model": model,
            "agents": {
                "explore": {"disabled": True},
                "general": {"disabled": True},
            },
            # Keep every tool and MCP definition visible in Step 1 while blocking all tool execution.
            "policies": [{"action": "tool.use", "resource": "*", "effect": "deny"}],
            "mcp": {"servers": mcp_servers},
        }
        (cfg / "opencode.json").write_text(json.dumps(oc_json, indent=2) + "\n", encoding="utf-8")

        env = build_trial_env(tmp, tmp / "cfg", tmp / "data", tmp / "state", tmp / "cache")
        imp = subprocess.run(
            [opencode_bin, "auth", "import", "--standalone"],
            env=env,
            input=auth_json,
            text=True,
            capture_output=True,
        )
        if imp.returncode != 0:
            raise RuntimeError(f"Isolated auth import failed for mode {mode!r} (exit {imp.returncode})")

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
                "Reply with OK only.",
            ],
            cwd=tmp / "work",
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

        connected_servers: dict[str, int] = {}
        for m in _MCP_CONNECTED_RE.finditer(proc.stderr):
            connected_servers[m.group(1)] = int(m.group(2))
        provider_updated_events = len(_PROVIDER_UPDATED_RE.findall(proc.stderr))

        in_tok = None
        tok_breakdown: dict[str, int] | None = None
        tool_calls_executed = 0
        for line in proc.stdout.splitlines():
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "tool_use":
                tool_calls_executed += 1
            if ev.get("type") == "step_finish" and in_tok is None:
                tok = (ev.get("part") or {}).get("tokens") or {}
                c = tok.get("cache") or {}
                t_in = int(tok.get("input") or 0)
                t_cread = int(c.get("read") or 0)
                t_cwrite = int(c.get("write") or 0)
                in_tok = t_in + t_cread + t_cwrite
                tok_breakdown = {"input": t_in, "cache_read": t_cread, "cache_write": t_cwrite}

        expected = sorted(mcp_servers.keys())
        mcp_connected = all(name in connected_servers for name in expected)
        target_tool_count = sum(v for k, v in connected_servers.items() if k != "noop")
        return {
            "mode": mode,
            "rc": proc.returncode,
            "mcp_connected": mcp_connected,
            "connected_tool_count": target_tool_count,
            "tool_calls_executed": tool_calls_executed,
            "provider_updated_events": provider_updated_events,
            "build_step1_input_tokens": in_tok,
            "token_breakdown": tok_breakdown,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def validate_probe_results(results: dict[str, Any], *, baseline_variance_tokens: int) -> list[str]:
    """Fail-closed gate: verify every arm succeeded, connected, settled, and produced positive tokens."""
    errors: list[str] = []
    if baseline_variance_tokens > MAX_BASELINE_VARIANCE_TOKENS:
        errors.append(
            f"Baseline startup variance too high ({baseline_variance_tokens} > {MAX_BASELINE_VARIANCE_TOKENS} tokens)"
        )
    for mode, row in results.items():
        if row.get("rc") != 0:
            errors.append(f"{mode}: nonzero exit code ({row.get('rc')})")
        if row.get("mcp_connected") is not True:
            errors.append(f"{mode}: required MCP server(s) did not connect")
        toks = row.get("build_step1_input_tokens")
        if not isinstance(toks, int) or toks <= 0:
            errors.append(f"{mode}: missing or non-positive Step-1 token count ({toks!r})")
        if int(row.get("tool_calls_executed") or 0) > 0:
            errors.append(f"{mode}: unexpected tool execution during Step-1 probe ({row.get('tool_calls_executed')})")
        if int(row.get("provider_updated_events") or 0) < 1:
            errors.append(f"{mode}: no provider.updated refresh event observed in runtime logs")
        meta = row.get("protocol_meta")
        if meta is not None and meta.get("ok") is not True:
            errors.append(f"{mode}: protocol inspection failed ({meta.get('error_code', 'ERR_UNKNOWN')})")
    return errors


def resolve_auth_json(
    *,
    scoped_auth_file: Path | None,
    allow_host_credentials: bool,
) -> str:
    """Load scoped benchmark credentials or require explicit opt-in before exporting host auth."""
    if scoped_auth_file is not None:
        if not scoped_auth_file.is_file():
            raise SystemExit(f"Scoped auth file not found: {scoped_auth_file}")
        content = scoped_auth_file.read_text(encoding="utf-8").strip()
        if not content:
            raise SystemExit(f"Scoped auth file is empty: {scoped_auth_file}")
        return content
    if not allow_host_credentials:
        raise RuntimeError(
            "Refusing to export host credentials without explicit --allow-host-credentials opt-in "
            "(or pass --scoped-auth-file for benchmark-scoped credentials)."
        )
    host_opencode = shutil.which("opencode")
    if not host_opencode:
        raise RuntimeError("opencode binary not found on PATH for host auth export")
    exp = subprocess.run(
        [host_opencode, "auth", "export", "github-copilot"],
        capture_output=True,
        text=True,
    )
    if exp.returncode != 0 or not exp.stdout.strip():
        raise RuntimeError(f"Host auth export failed (exit {exp.returncode})")
    return exp.stdout


def build_report_markdown(payload: dict[str, Any]) -> str:
    var_tok = payload.get("baseline_variance_tokens", 0)
    lines = [
        "# Stage 0: Docs MCP Standing Token Overhead & Protocol Inspection",
        "",
        f"- **Date (UTC):** `{payload['timestamp_utc']}`",
        f"- **Model:** `{payload['model']}`",
        f"- **OpenCode CLI:** `{payload['opencode_version']}` (SHA-512 verified)",
        f"- **Observed Baseline Startup Variance (start vs. end repeat):** `{var_tok}` tokens (`<= {MAX_BASELINE_VARIANCE_TOKENS}` gate)",
        "- **Method:** Isolated temp sandboxes with explicit allowlisted env, OpenCode V2 `tool.use` `* -> deny` policy (no `--auto`), fail-closed `message=\"mcp connected\"` verification, and Linux `bwrap` namespace isolation for pinned local npm MCP arms. A 0-instruction 2.5s settle stub (`noop`) mitigates OpenCode's async `provider.updated` startup shift; every arm verifies `provider.updated` events in runtime logs and repeated start/end baselines bound residual variance.",
        "",
        "## Cold Step-1 Marginal Standing Input Token Overhead on `build`",
        "",
        "| Mode | Connected (Tools) | Step-1 Input Tokens | Marginal Delta vs Baseline | MCP `instructions` (chars / words) | Blanket `MUST` Mandate? |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    for mode, row in payload["modes"].items():
        if mode.startswith("baseline_codemode_settled"):
            conn = "baseline (0 docs MCPs)"
        else:
            conn = f"yes ({row['connected_tool_count']})" if row["mcp_connected"] else "NO"
        toks = row["build_step1_input_tokens"]
        delta = row.get("delta_vs_baseline_tokens")
        delta_s = f"{delta:+d}" if isinstance(delta, int) else "n/a"
        meta = row.get("protocol_meta") or {}
        if meta.get("ok"):
            inst_s = f"{meta.get('instructions_chars', 0)} / {meta.get('instructions_words', 0)}"
            mandate_s = "YES" if meta.get("instructions_mandates_must") else "no"
        else:
            inst_s = "—"
            mandate_s = "—"
        lines.append(f"| `{mode}` | {conn} | {toks} | **{delta_s}** | {inst_s} | {mandate_s} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure cold Step-1 token overhead of Context7 vs free docs MCPs")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--opencode-tgz", type=Path, default=DEFAULT_TGZ)
    parser.add_argument("--out-dir", type=Path, default=BENCH_ROOT / "reports/stage0-docs-mcp-overhead")
    parser.add_argument("--include-local", action="store_true", help="Also probe pinned local stdio MCPs inside bwrap")
    parser.add_argument(
        "--scoped-auth-file",
        type=Path,
        default=None,
        help="Path to benchmark-scoped OpenCode auth JSON (recommended for third-party MCP trials)",
    )
    parser.add_argument(
        "--allow-host-credentials",
        action="store_true",
        help="Explicit opt-in required to export host github-copilot credentials when --scoped-auth-file is not supplied",
    )
    args = parser.parse_args(argv)

    # Validate local prerequisites before exporting credentials or launching trials.
    bwrap_bin: str | None = None
    node_root: Path | None = None
    if args.include_local:
        bwrap_bin = shutil.which("bwrap")
        node_bin_raw = shutil.which("node")
        npx_bin_raw = shutil.which("npx")
        if not bwrap_bin:
            raise SystemExit("--include-local requires `bwrap` (bubblewrap) for OS-level filesystem isolation.")
        if not node_bin_raw or not npx_bin_raw:
            raise SystemExit("--include-local requires both `node` and `npx` on PATH.")
        node_root = Path(node_bin_raw).resolve().parent.parent
        if not (node_root / "bin" / "npx").exists():
            raise SystemExit(f"Resolved Node root {node_root} is missing bin/npx.")

    auth_json = resolve_auth_json(
        scoped_auth_file=args.scoped_auth_file,
        allow_host_credentials=args.allow_host_credentials,
    )

    run_root = Path(tempfile.mkdtemp(prefix="docs-mcp-stage0-"))
    os.chmod(run_root, 0o700)
    try:
        oc_bin = extract_verified_opencode(args.opencode_tgz, run_root / "bin")
        oc_ver_raw = subprocess.check_output([oc_bin, "--version"], text=True).strip()
        oc_ver = oc_ver_raw if _OPENCODE_VER_RE.fullmatch(oc_ver_raw) else "opencode v2.x"

        stub_path = run_root / "noop_settle_mcp.py"
        stub_path.write_text(_SETTLE_STUB_MCP_PY, encoding="utf-8")
        noop_cfg = {"type": "local", "command": [sys.executable, str(stub_path)], "codemode": True}

        proto_meta: dict[str, dict[str, Any]] = {
            name: inspect_remote_mcp(url) for name, url in REMOTE_ENDPOINTS.items()
        }

        mode_specs: list[tuple[str, dict[str, Any], str | None]] = [
            ("baseline_codemode_settled", {"noop": noop_cfg}, None),
            (
                "context7_codemode",
                {"noop": noop_cfg, "context7": {"type": "remote", "url": REMOTE_ENDPOINTS["context7"], "codemode": True}},
                "context7",
            ),
            (
                "context7_legacy",
                {"noop": noop_cfg, "context7": {"type": "remote", "url": REMOTE_ENDPOINTS["context7"], "codemode": False}},
                "context7",
            ),
            (
                "llmref_codemode",
                {"noop": noop_cfg, "llmref": {"type": "remote", "url": REMOTE_ENDPOINTS["llmref"], "codemode": True}},
                "llmref",
            ),
            (
                "gitmcp_codemode",
                {"noop": noop_cfg, "gitmcp": {"type": "remote", "url": REMOTE_ENDPOINTS["gitmcp"], "codemode": True}},
                "gitmcp",
            ),
            (
                "deepwiki_codemode",
                {"noop": noop_cfg, "deepwiki": {"type": "remote", "url": REMOTE_ENDPOINTS["deepwiki"], "codemode": True}},
                "deepwiki",
            ),
        ]

        if args.include_local:
            assert bwrap_bin is not None and node_root is not None
            local_specs = {
                "neuledge": {
                    "mode": "neuledge_context_codemode",
                    "warm_args": ["/opt/node/bin/npx", "-y", PINNED_LOCAL_PACKAGES["neuledge"], "--version"],
                    "serve_args": ["/opt/node/bin/npx", "-y", PINNED_LOCAL_PACKAGES["neuledge"], "serve"],
                },
                "chub": {
                    "mode": "context_hub_codemode",
                    "warm_args": ["/opt/node/bin/npx", "-y", "-p", PINNED_LOCAL_PACKAGES["chub"], "chub", "--help"],
                    "serve_args": ["/opt/node/bin/npx", "-y", "-p", PINNED_LOCAL_PACKAGES["chub"], "chub-mcp"],
                },
            }
            for name, spec in local_specs.items():
                sbx = run_root / f"local-sbx-{name}"
                sbx.mkdir(parents=True, exist_ok=True)
                os.chmod(sbx, 0o700)
                host_env_root = run_root / f"local-host-env-{name}"
                host_min_env = build_trial_env(
                    host_env_root,
                    host_env_root / "cfg",
                    host_env_root / "data",
                    host_env_root / "state",
                    host_env_root / "cache",
                )
                warm_cmd = build_bwrap_node_cmd(
                    bwrap_bin=bwrap_bin,
                    node_root=node_root,
                    sandbox_dir=sbx,
                    inner_args=spec["warm_args"],
                )
                subprocess.run(
                    warm_cmd,
                    cwd=sbx / "work",
                    env=host_min_env,
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=True,
                )
                serve_cmd = build_bwrap_node_cmd(
                    bwrap_bin=bwrap_bin,
                    node_root=node_root,
                    sandbox_dir=sbx,
                    inner_args=spec["serve_args"],
                )
                proto_meta[name] = inspect_local_stdio_mcp(
                    serve_cmd,
                    cwd=sbx / "work",
                    env=host_min_env,
                )
                mode_specs.append(
                    (
                        spec["mode"],
                        {"noop": noop_cfg, name: {"type": "local", "command": serve_cmd, "codemode": True}},
                        name,
                    )
                )

        # End baseline repeat directly measures residual startup variance across the run.
        mode_specs.append(("baseline_codemode_settled_repeat", {"noop": noop_cfg}, None))

        results: dict[str, Any] = {}
        for mode, servers, meta_key in mode_specs:
            print(f"[stage0] probing {mode}...", flush=True)
            row = probe_mode(
                mode,
                servers,
                run_root=run_root,
                model=args.model,
                auth_json=auth_json,
                opencode_bin=oc_bin,
            )
            if meta_key and meta_key in proto_meta:
                row["protocol_meta"] = proto_meta[meta_key]
            results[mode] = row

        base_start = results["baseline_codemode_settled"]["build_step1_input_tokens"]
        base_end = results["baseline_codemode_settled_repeat"]["build_step1_input_tokens"]
        variance = abs(base_end - base_start) if isinstance(base_start, int) and isinstance(base_end, int) else 999999

        validation_errors = validate_probe_results(results, baseline_variance_tokens=variance)
        if validation_errors:
            raise RuntimeError(
                "Stage 0 probe failed fail-closed validation; refusing to publish results:\n- "
                + "\n- ".join(validation_errors)
            )

        assert isinstance(base_start, int)
        for row in results.values():
            row["delta_vs_baseline_tokens"] = row["build_step1_input_tokens"] - base_start

        payload = {
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "model": args.model,
            "opencode_version": oc_ver,
            "baseline_variance_tokens": variance,
            "pinned_local_packages": dict(PINNED_LOCAL_PACKAGES) if args.include_local else {},
            "modes": results,
        }
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "summary.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        (args.out_dir / "report.md").write_text(build_report_markdown(payload), encoding="utf-8")
        print(json.dumps(payload, indent=2))
    finally:
        shutil.rmtree(run_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
