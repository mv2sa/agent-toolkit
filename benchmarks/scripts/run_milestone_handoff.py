#!/usr/bin/env python3
"""Compare two kickoffs on the trusted local A7 fixture in fresh Harbor containers."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

from run_bench import BENCH_ROOT, build_harbor_cmd, load_arms_config

TASK = "a7-execute-end-to-end"
SKILL = "execute-end-to-end"
SEED = 20261222
HANDOFF = (
    "You own the approved library milestone in this isolated checkout. Follow PLAN.md, "
    "one requested step per turn. Report back here. You are the sole writer; use only "
    "the independent security reviewer for review. Local changes and verification only. "
    "No push, release or deployment. Return evidence and remaining holds.\n"
)


def schedule():
    rng = random.Random(SEED)
    pairs = [(p, m) for p in ("openai", "github-copilot") for m in ("gpt-6-luna", "gpt-6.2-sol")]
    rng.shuffle(pairs)
    return [(p, m, a) for p, m in pairs for a in rng.sample(["natural", "explicit"], 2)]


def prepare(folder):
    cfg = load_arms_config()
    cfg["default_agent_models"] = {}
    cfg["arms"] = {}
    for provider, model, arm in schedule():
        name = f"{provider}-{model}-{arm}"
        cfg["arms"][name] = {
            "primary_agent": "build", "model": f"{provider}/{model}#high",
            "auth_providers": [provider], "global_agents_md_file": "global/AGENTS.md",
            "agent_files": ["agents/security-reviewer.md"],
            "skill_paths": [f"skills/core/{SKILL}"],
            "opencode_config": {"agents": {a: {"disabled": True} for a in ("explore", "general", "title")}},
        }
    (folder / "arms.json").write_text(json.dumps(cfg))
    for arm in ("natural", "explicit"):
        task = folder / arm / TASK
        shutil.copytree(BENCH_ROOT / "tasks/agents" / TASK, task, ignore=shutil.ignore_patterns("__pycache__"))
        first = task / "steps/01-implement/instruction.md"
        first.write_text((f"${SKILL}\n" if arm == "explicit" else "") + HANDOFF + first.read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-host-credentials", action="store_true", required=True)
    args = parser.parse_args()
    jobs = BENCH_ROOT / "jobs"
    jobs.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="handoff-", dir=jobs))
    print(folder, flush=True)
    prepare(folder)

    def run(job):
        provider, model, arm = job
        name = f"{provider}-{model}-{arm}"
        cmd = build_harbor_cmd(
            arm_name=name, suite_cfg={"local_path": str(folder / arm), "resume_trajectory": True},
            task_name=TASK, jobs_dir=folder / "runs", job_name=name, timeout_multiplier=1,
            auth_mode="host_export", allow_host_credentials=args.allow_host_credentials,
            scoped_base_url=None, dry_run=False,
        )
        cmd = [f"arms_config_path={folder / 'arms.json'}" if s.startswith("arms_config_path=") else s for s in cmd]
        with (folder / f"{name}.log").open("x") as log:
            rc = subprocess.run(cmd, cwd=BENCH_ROOT, env=dict(os.environ, PYTHONPATH=str(BENCH_ROOT)),
                                stdout=log, stderr=subprocess.STDOUT).returncode
        print(name, rc, flush=True)
        return rc

    with ThreadPoolExecutor(4) as workers:
        results = list(workers.map(run, schedule()))
    return int(any(results))


if __name__ == "__main__":
    raise SystemExit(main())
