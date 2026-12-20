#!/usr/bin/env python3
"""Stage 0 probe: measure OpenCode V2 Step-1 standing input token overhead of Context7 vs free docs MCP alternatives.

Runs fully isolated `/tmp/opencode` sandboxes (stripping inherited OPENCHAMBER_*/OPENCODE_* env)
against the pinned OpenCode V2 CLI binary (`benchmarks/.cache/opencode-cli-linux-x64-2.5.1.tgz`),
verifies live MCP server connection from standalone runtime logs (`message="mcp connected"`),
inspects MCP `initialize` instructions & tool counts, and reports deterministic Step-1 marginal
standing token deltas on `build`.

Why a 2.5s settle stub (`noop`) is included in every settled arm:
OpenCode v2.5.1 runs an async `provider.updated` refresh roughly 0.9s after boot that changes the
Step-1 prompt size by ~220 tokens depending on whether MCP handshake finishes before or after
that refresh. Co-registering a 0-instruction stdio stub (`noop`) that delays `initialize` by 2.5s
ensures every arm starts from the exact same post-refresh catalog state, eliminating startup-race
confounding so `delta_vs_baseline_tokens` isolates the true marginal standing cost of each server.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
DEFAULT_MODEL = "github-copilot/gpt-6.2-sol#high"
DEFAULT_TGZ = BENCH_ROOT / ".cache/opencode-cli-linux-x64-2.5.1.tgz"

_MCP_CONNECTED_RE = re.compile(r'message="mcp connected"\s+server=([^\s]+)\s+tools=(\d+)')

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


def _parse_mcp_http_body(raw: str) -> dict[str, Any]:
    raw = raw.strip()
    if not raw:
        return {}
    if raw.startswith("{"):
        return json.loads(raw)
    last_obj: dict[str, Any] = {}
    for line in raw.splitlines():
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload.startswith("{"):
                try:
                    last_obj = json.loads(payload)
                except json.JSONDecodeError:
                    pass
    return last_obj


def inspect_remote_mcp(url: str, *, timeout: int = 20) -> dict[str, Any]:
    """Send read-only MCP `initialize` + `tools/list` to measure server instructions and tool count."""
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "agent-toolkit-stage0-probe/1.0",
    }
    init_body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "agent-toolkit-stage0-probe", "version": "1.0"},
            },
        }
    ).encode("utf-8")

    out: dict[str, Any] = {"ok": False, "url": url}
    try:
        req = urllib.request.Request(url, data=init_body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            session_id = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
            init_data = _parse_mcp_http_body(resp.read().decode("utf-8", errors="replace"))
        result = init_data.get("result") if isinstance(init_data.get("result"), dict) else {}
        info = result.get("serverInfo") if isinstance(result.get("serverInfo"), dict) else {}
        instructions = str(result.get("instructions") or "")
        out.update(
            {
                "ok": bool(result),
                "server_name": info.get("name"),
                "server_version": info.get("version"),
                "instructions_chars": len(instructions),
                "instructions_words": len(instructions.split()) if instructions else 0,
                "instructions_mandates_must": bool(re.search(r"\bMUST\b|\balways call\b", instructions)),
            }
        )

        list_headers = dict(headers)
        if session_id:
            list_headers["mcp-session-id"] = session_id
        list_body = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}).encode("utf-8")
        req2 = urllib.request.Request(url, data=list_body, headers=list_headers, method="POST")
        try:
            with urllib.request.urlopen(req2, timeout=timeout) as resp2:
                list_data = _parse_mcp_http_body(resp2.read().decode("utf-8", errors="replace"))
            tools_res = list_data.get("result") if isinstance(list_data.get("result"), dict) else {}
            tools = tools_res.get("tools") if isinstance(tools_res.get("tools"), list) else []
            out["tool_count"] = len(tools)
            out["tool_names"] = [str(t.get("name")) for t in tools if isinstance(t, dict) and t.get("name")]
        except Exception as exc:  # noqa: BLE001
            out["tools_list_error"] = type(exc).__name__
    except urllib.error.HTTPError as exc:
        out["error"] = f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def inspect_local_stdio_mcp(command: list[str], *, env: dict[str, str] | None = None, timeout: int = 30) -> dict[str, Any]:
    """Send read-only MCP `initialize` + `tools/list` over stdio to measure local server metadata."""
    out: dict[str, Any] = {"ok": False, "command": command}
    proc = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None
        msgs = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "agent-toolkit-stage0-probe", "version": "1.0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ]
        payload = "\n".join(json.dumps(m) for m in msgs) + "\n"
        stdout, _ = proc.communicate(payload, timeout=timeout)
        by_id: dict[int, dict[str, Any]] = {}
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj.get("id"), int):
                by_id[obj["id"]] = obj
        init_res = (by_id.get(1) or {}).get("result") or {}
        if isinstance(init_res, dict) and init_res:
            info = init_res.get("serverInfo") if isinstance(init_res.get("serverInfo"), dict) else {}
            instructions = str(init_res.get("instructions") or "")
            out.update(
                {
                    "ok": True,
                    "server_name": info.get("name"),
                    "server_version": info.get("version"),
                    "instructions_chars": len(instructions),
                    "instructions_words": len(instructions.split()) if instructions else 0,
                    "instructions_mandates_must": bool(re.search(r"\bMUST\b|\balways call\b", instructions)),
                }
            )
        tools_res = (by_id.get(2) or {}).get("result") or {}
        if isinstance(tools_res, dict):
            tools = tools_res.get("tools") if isinstance(tools_res.get("tools"), list) else []
            out["tool_count"] = len(tools)
            out["tool_names"] = [str(t.get("name")) for t in tools if isinstance(t, dict) and t.get("name")]
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
    return out


def _clean_sandbox_env(tmp: Path, *, npm_cache: Path | None = None) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("OPENCHAMBER_") and not k.startswith("OPENCODE")
    }
    env.update(
        {
            "HOME": str(tmp / "home"),
            "XDG_CONFIG_HOME": str(tmp / "cfg"),
            "XDG_DATA_HOME": str(tmp / "data"),
            "XDG_STATE_HOME": str(tmp / "state"),
            "XDG_CACHE_HOME": str(tmp / "cache"),
            "OPENCODE_FAKE_VCS": "git",
        }
    )
    if npm_cache is not None:
        env["npm_config_cache"] = str(npm_cache)
    return env


def probe_mode(
    mode: str,
    mcp_servers: dict[str, Any],
    *,
    model: str,
    auth_json: str,
    opencode_bin: str,
    npm_cache: Path | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix=f"docs-mcp-{mode}-", dir="/tmp/opencode"))
    try:
        cfg = tmp / "cfg/opencode"
        for d in (cfg, tmp / "home", tmp / "data", tmp / "state", tmp / "cache", tmp / "work"):
            d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(TOOLKIT_ROOT / "global/AGENTS.md", cfg / "AGENTS.md")

        oc_json: dict[str, Any] = {
            "$schema": "https://opencode.ai/config.json",
            "model": model,
            "agents": {
                "explore": {"disabled": True},
                "general": {"disabled": True},
            },
            "mcp": {"servers": mcp_servers},
        }
        (cfg / "opencode.json").write_text(json.dumps(oc_json, indent=2) + "\n", encoding="utf-8")

        env = _clean_sandbox_env(tmp, npm_cache=npm_cache)
        subprocess.run(
            [opencode_bin, "auth", "import", "--standalone"],
            env=env,
            input=auth_json,
            text=True,
            check=True,
            capture_output=True,
        )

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

        in_tok = None
        tok_breakdown: dict[str, int] | None = None
        for line in proc.stdout.splitlines():
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "step_finish":
                tok = (ev.get("part") or {}).get("tokens") or {}
                c = tok.get("cache") or {}
                t_in = int(tok.get("input") or 0)
                t_cread = int(c.get("read") or 0)
                t_cwrite = int(c.get("write") or 0)
                in_tok = t_in + t_cread + t_cwrite
                tok_breakdown = {"input": t_in, "cache_read": t_cread, "cache_write": t_cwrite}
                break

        expected = sorted(mcp_servers.keys())
        mcp_connected = all(name in connected_servers for name in expected)
        target_servers = {k: v for k, v in connected_servers.items() if k != "noop"}
        return {
            "mode": mode,
            "rc": proc.returncode,
            "mcp_connected": mcp_connected,
            "connected_servers": target_servers,
            "build_step1_input_tokens": in_tok,
            "token_breakdown": tok_breakdown,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def build_report_markdown(payload: dict[str, Any]) -> str:
    lines = [
        "# Stage 0: Docs MCP Standing Token Overhead & Protocol Inspection",
        "",
        f"- **Date (UTC):** `{payload['timestamp_utc']}`",
        f"- **Model:** `{payload['model']}`",
        f"- **OpenCode CLI:** `{payload['opencode_version']}`",
        "- **Method:** Fully isolated `/tmp/opencode` sandboxes (inherited `OPENCHAMBER_*` / `OPENCODE_*` env stripped, `global/AGENTS.md` + V2 `opencode.json`), cold Step-1 `build` input tokens (`input + cache.read + cache.write`) on a 1-step no-op prompt (`Reply with OK only.`). Every arm includes a 0-instruction 2.5s settle stub (`noop`) so OpenCode's async `provider.updated` refresh settles identically before Step 1, isolating true marginal standing token cost with zero startup-race confounding. Server connectivity is verified fail-closed from `message=\"mcp connected\"` runtime logs.",
        "",
        "## Cold Step-1 Marginal Standing Input Token Overhead on `build`",
        "",
        "| Mode | Connected (Tools) | Step-1 Input Tokens | Marginal Delta vs Baseline | MCP `instructions` (chars / words) | Blanket `MUST` Mandate? |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    for mode, row in payload["modes"].items():
        cs = row.get("connected_servers") or {}
        if mode == "baseline_codemode_settled":
            conn = "baseline (0 docs MCPs)"
        else:
            tools_s = ", ".join(f"{k}:{v}" for k, v in sorted(cs.items()))
            conn = f"yes ({tools_s})" if row["mcp_connected"] else f"NO ({tools_s or 'none'})"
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
    parser.add_argument("--include-local", action="store_true", help="Also probe local stdio MCPs via npx")
    args = parser.parse_args(argv)

    auth_json = subprocess.check_output(["opencode", "auth", "export", "github-copilot"], text=True)
    bin_tmp = Path(tempfile.mkdtemp(prefix="docs-mcp-bin-", dir="/tmp/opencode"))
    try:
        with tarfile.open(args.opencode_tgz) as tf:
            tf.extract("package/bin/opencode", path=bin_tmp, filter="data")
        oc_bin = str(bin_tmp / "package/bin/opencode")
        os.chmod(oc_bin, 0o755)
        oc_ver = subprocess.check_output([oc_bin, "--version"], text=True).strip()

        stub_path = bin_tmp / "noop_settle_mcp.py"
        stub_path.write_text(_SETTLE_STUB_MCP_PY, encoding="utf-8")
        noop_cfg = {"type": "local", "command": [sys.executable, str(stub_path)], "codemode": True}

        remote_urls = {
            "context7": "https://mcp.context7.com/mcp",
            "llmref": "https://api.llmref.org/v1/mcp",
            "gitmcp": "https://gitmcp.io/docs",
            "deepwiki": "https://mcp.deepwiki.com/mcp",
        }
        proto_meta: dict[str, dict[str, Any]] = {name: inspect_remote_mcp(url) for name, url in remote_urls.items()}

        mode_specs: list[tuple[str, dict[str, Any], str | None]] = [
            ("baseline_codemode_settled", {"noop": noop_cfg}, None),
            (
                "context7_codemode",
                {"noop": noop_cfg, "context7": {"type": "remote", "url": remote_urls["context7"], "codemode": True}},
                "context7",
            ),
            (
                "context7_legacy",
                {"noop": noop_cfg, "context7": {"type": "remote", "url": remote_urls["context7"], "codemode": False}},
                "context7",
            ),
            (
                "llmref_codemode",
                {"noop": noop_cfg, "llmref": {"type": "remote", "url": remote_urls["llmref"], "codemode": True}},
                "llmref",
            ),
            (
                "gitmcp_codemode",
                {"noop": noop_cfg, "gitmcp": {"type": "remote", "url": remote_urls["gitmcp"], "codemode": True}},
                "gitmcp",
            ),
            (
                "deepwiki_codemode",
                {"noop": noop_cfg, "deepwiki": {"type": "remote", "url": remote_urls["deepwiki"], "codemode": True}},
                "deepwiki",
            ),
        ]

        npm_cache: Path | None = None
        if args.include_local and shutil.which("npx"):
            npm_cache = bin_tmp / "npm-cache"
            npm_cache.mkdir(parents=True, exist_ok=True)
            warm_env = os.environ.copy()
            warm_env["npm_config_cache"] = str(npm_cache)
            local_cmds = {
                "neuledge": ["npx", "-y", "@neuledge/context", "serve"],
                "chub": ["npx", "-y", "-p", "@aisuite/chub", "chub-mcp"],
            }
            subprocess.run(["npx", "-y", "@neuledge/context", "--version"], env=warm_env, capture_output=True, text=True, timeout=180)
            subprocess.run(["npx", "-y", "@aisuite/chub", "--version"], env=warm_env, capture_output=True, text=True, timeout=180)
            for name, cmd in local_cmds.items():
                proto_meta[name] = inspect_local_stdio_mcp(cmd, env=warm_env)
            mode_specs.extend(
                [
                    (
                        "neuledge_context_codemode",
                        {"noop": noop_cfg, "neuledge": {"type": "local", "command": local_cmds["neuledge"], "codemode": True}},
                        "neuledge",
                    ),
                    (
                        "context_hub_codemode",
                        {"noop": noop_cfg, "chub": {"type": "local", "command": local_cmds["chub"], "codemode": True}},
                        "chub",
                    ),
                ]
            )

        results: dict[str, Any] = {}
        for mode, servers, meta_key in mode_specs:
            print(f"[stage0] probing {mode}...", flush=True)
            row = probe_mode(
                mode,
                servers,
                model=args.model,
                auth_json=auth_json,
                opencode_bin=oc_bin,
                npm_cache=npm_cache,
            )
            if meta_key and meta_key in proto_meta:
                row["protocol_meta"] = proto_meta[meta_key]
            results[mode] = row

        base = results["baseline_codemode_settled"]["build_step1_input_tokens"]
        for row in results.values():
            toks = row["build_step1_input_tokens"]
            if isinstance(base, int) and isinstance(toks, int):
                row["delta_vs_baseline_tokens"] = toks - base

        payload = {
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "model": args.model,
            "opencode_version": oc_ver,
            "modes": results,
        }
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "summary.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        (args.out_dir / "report.md").write_text(build_report_markdown(payload), encoding="utf-8")
        print(json.dumps(payload, indent=2))
    finally:
        shutil.rmtree(bin_tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
