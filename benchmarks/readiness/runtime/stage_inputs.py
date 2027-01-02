"""Prepare one narrow mount set per slot from the sealed inputs."""

import hashlib
import json
import shutil
from pathlib import Path

from readiness_git import REGISTRY_TOOL_NAMES
from request_format import FORMAT
from settings import AGENT, CLIENT_ID


ROOT = Path(__file__).resolve().parent
INPUTS = ROOT.parent / "inputs"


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


def slot_config(task):
    config = json.loads((ROOT / "opencode.json").read_bytes())
    model, effort = AGENT["model"], AGENT["effort"]
    provider = config["providers"][CLIENT_ID] = config["providers"].pop("PROVIDER")
    provider["package"] = FORMAT.CLIENT["package"]
    provider["settings"].update(FORMAT.CLIENT["settings"])
    entry = provider["models"][model] = provider["models"].pop("MODEL")
    entry["capabilities"]["reasoning"]["effort"] = [effort]
    entry["variants"][0].update(id=effort, body=FORMAT.CLIENT["body"])
    config["model"] = f"{CLIENT_ID}/{model}#{effort}"
    for rule in config["policies"]:
        if rule["resource"] == "PROVIDER":
            rule["resource"] = CLIENT_ID
    if task == "R2":
        config["mcp"]["servers"]["readiness"]["command"].append("--registry")
        for name in sorted(REGISTRY_TOOL_NAMES):
            config["permissions"].append({"action": name, "resource": "*", "effect": "allow"})
            config["policies"].append({"action": "tool.use", "resource": f"{name}:*", "effect": "allow"})
    return json.dumps(config, indent=2)


def stage(slot, task, arm):
    if task not in ("R2", "R5") or arm not in ("a", "b"):
        raise ValueError("unknown slot")
    slot.mkdir(mode=0o700)
    for folder in ("workspace", "origin.git"):
        shutil.copytree(INPUTS / task / folder, slot / folder, copy_function=shutil.copyfile)  # Writable copies.
    config = slot / "config" / "opencode"
    shutil.copytree(INPUTS / arm / "skills" / "core", config / "skills")
    shutil.copyfile(INPUTS / arm / "global" / "AGENTS.md", config / "AGENTS.md")
    (config / "opencode.json").write_text(slot_config(task), encoding="ascii")
    shutil.copyfile(INPUTS / task / "prompt", slot / "prompt")
