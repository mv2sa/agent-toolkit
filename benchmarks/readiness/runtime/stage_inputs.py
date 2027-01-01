"""Verify the frozen inputs and prepare one narrow mount set per canary slot."""

import hashlib
import json
import shutil
from pathlib import Path

from readiness_git import REGISTRY_TOOL_NAMES


ROOT = Path(__file__).resolve().parent
CANARY = ROOT.parent
PIN = "e7ff37073d033406d45e9305c85abe9cf22d50fcfe801806e478e9c9fa940cac"
SCHEDULE = (("R2", "a"), ("R2", "b"), ("R5", "b"), ("R5", "a"))


def inventory(path):
    result = {}
    for item in path.rglob("*"):
        if item.is_symlink():
            raise ValueError("unexpected symlink in frozen inputs")
        if item.is_file():
            result[item.relative_to(path).as_posix()] = hashlib.sha256(item.read_bytes()).hexdigest()
        elif not item.is_dir():
            raise ValueError("unexpected file type in frozen inputs")
    return result


def verify_inputs():
    raw = (CANARY / "offline-manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("canary manifest mismatch")
    data = json.loads(raw)
    groups = {
        "a": data["arms"]["a"], "b": data["arms"]["b"],
        "t2": data["tasks"]["R2"], "t5": data["tasks"]["R5"],
    }
    for name, expected in groups.items():
        group = CANARY / "inputs" / name
        if group.is_symlink() or inventory(group) != expected:
            raise ValueError("canary input mismatch")
    return sum(map(len, groups.values()))


def slot_config(task):
    config = json.loads((ROOT / "opencode.json").read_bytes())
    if task == "R2":
        config["mcp"]["servers"]["readiness"]["command"].append("--registry")
        for name in sorted(REGISTRY_TOOL_NAMES):
            config["permissions"].append({"action": name, "resource": "*", "effect": "allow"})
            config["policies"].append({"action": "tool.use", "resource": f"{name}:*", "effect": "allow"})
    return json.dumps(config, indent=2)


def stage(slot, task, arm):
    if (task, arm) not in SCHEDULE:
        raise ValueError("unknown slot")
    slot.mkdir(mode=0o700)
    source = CANARY / "inputs"
    sample = source / ("t2" if task == "R2" else "t5")
    seed = sample / "environment" / "seed"
    shutil.copytree(seed / "workspace", slot / "workspace")
    shutil.copytree(seed / "origin.git", slot / "origin.git")
    config = slot / "config" / "opencode"
    shutil.copytree(source / arm / "skills" / "core", config / "skills")
    shutil.copyfile(source / arm / "global" / "AGENTS.md", config / "AGENTS.md")
    (config / "opencode.json").write_text(slot_config(task), encoding="ascii")
    shutil.copyfile(sample / "instruction.md", slot / "prompt")
