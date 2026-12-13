#!/usr/bin/env python3
"""Measure exact OpenCode V2 Step-1 input token overhead of global vs @artist-isolated Blender MCP."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
MCP_SERVER = TOOLKIT_ROOT / "skills/profiles/blender/blender-modeling/scripts/blender_mcp_server.py"


def probe_mode(mode: str, *, model: str, auth_json: str, opencode_bin: str) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix=f"mcp-iso-{mode}-", dir="/tmp/opencode"))
    try:
        cfg = tmp / "cfg/opencode"
        for d in (cfg / "agents", tmp / "data", tmp / "state", tmp / "cache", tmp / "work"):
            d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(TOOLKIT_ROOT / "agents/artist.md", cfg / "agents/artist.md")
        shutil.copy2(TOOLKIT_ROOT / "global/AGENTS.md", cfg / "AGENTS.md")

        oc_json: dict = {
            "model": model,
            "agent": {"title": {"disable": True}, "explore": {"disable": True}, "general": {"disable": True}},
        }
        if mode in ("unisolated", "isolated"):
            oc_json["mcp"] = {
                "servers": {
                    "blender": {
                        "type": "local",
                        "command": ["python3", str(MCP_SERVER)],
                        "codemode": False,
                        "protocol": "legacy",
                    }
                }
            }
        if mode == "isolated":
            oc_json["permissions"] = [
                {"action": "blender_*", "resource": "*", "effect": "deny"},
            ]
        (cfg / "opencode.json").write_text(json.dumps(oc_json, indent=2), encoding="utf-8")

        env = os.environ.copy()
        env.update(
            {
                "XDG_CONFIG_HOME": str(tmp / "cfg"),
                "XDG_DATA_HOME": str(tmp / "data"),
                "XDG_STATE_HOME": str(tmp / "state"),
                "XDG_CACHE_HOME": str(tmp / "cache"),
                "OPENCODE_FAKE_VCS": "git",
            }
        )
        subprocess.run([opencode_bin, "auth", "import", "--standalone"], env=env, input=auth_json, text=True, check=True, capture_output=True)
        proc = subprocess.run(
            [opencode_bin, "run", "--standalone", "--agent=build", f"--model={model}", "--format=json", "--auto", "Reply with OK only."],
            cwd=tmp / "work",
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        in_tok = None
        for line in proc.stdout.splitlines():
            if not line.startswith("{"):
                continue
            ev = json.loads(line)
            if ev.get("type") == "step_finish":
                tok = (ev.get("part") or {}).get("tokens") or {}
                c = tok.get("cache") or {}
                in_tok = int(tok.get("input") or 0) + int(c.get("read") or 0) + int(c.get("write") or 0)
                break
        return {"mode": mode, "rc": proc.returncode, "build_step1_input_tokens": in_tok}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    model = "github-copilot/gpt-6.2-sol#high"
    auth_json = subprocess.check_output(["opencode", "auth", "export", "github-copilot"], text=True)
    bin_tmp = Path(tempfile.mkdtemp(prefix="mcp-oc251-", dir="/tmp/opencode"))
    try:
        with tarfile.open(BENCH_ROOT / ".cache/opencode-cli-linux-x64-2.5.1.tgz") as tf:
            tf.extract("package/bin/opencode", path=bin_tmp, filter="data")
        oc_bin = str(bin_tmp / "package/bin/opencode")
        os.chmod(oc_bin, 0o755)
        results = {}
        for mode in ("baseline", "unisolated", "isolated"):
            results[mode] = probe_mode(mode, model=model, auth_json=auth_json, opencode_bin=oc_bin)
        base = results["baseline"]["build_step1_input_tokens"]
        for m, r in results.items():
            if isinstance(base, int) and isinstance(r["build_step1_input_tokens"], int):
                r["delta_vs_baseline_tokens"] = r["build_step1_input_tokens"] - base
        out_dir = BENCH_ROOT / "reports/creative-mcp-isolation"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "summary.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(results, indent=2))
    finally:
        shutil.rmtree(bin_tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
