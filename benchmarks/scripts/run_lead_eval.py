#!/usr/bin/env python3
"""Matched, read-only programme decision trials against isolated OpenCode V2 sessions."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import random
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time

from fetch_runtime_cache import CACHE_DIR, PINNED_ARTIFACTS, verify_sha512
from lead_cases import CASES as ORIGINAL
from lead_attachment import native_turns
from lead_transfer import RECOVERY, TRANSFER
from run_reviewer_unbounded_eval import (
    REPO_ROOT, TEMP_PARENT, _git, build_trial_env, load_pricing, snapshot_workspace,
)

CORE = REPO_ROOT / "skills/core"
LEAD = "lead-end-to-end"
EXEC = "execute-end-to-end"
MASTER = REPO_ROOT / "prompts/master-lead-prompt.md"
CONFIRM_CASES = {**ORIGINAL, **TRANSFER}
CASES = {**CONFIRM_CASES, **RECOVERY}
ARMS = ("control", "compact", "verbose", "kickoff", "pasted", "execute")
CONFIRM = ("control", "compact", "execute")
MANUAL = ("control", "portable", "lead")
MODELS = ("gpt-6-luna", "gpt-6.2-sol")
PROVIDERS = ("github-copilot", "openai")
SEED = 20261222
ARCHIVE = "opencode-cli-linux-x64-2.5.1.tgz"
CANDIDATE = REPO_ROOT / "benchmarks/fixtures" / LEAD
MANUAL_SKILL = CORE / LEAD / "SKILL.md"
FIXTURES = json.loads((CANDIDATE / "evals/triggers.json").read_text())["cases"]


def matrix(track):
    rng = random.Random(SEED)
    if track in ("outcomes", "confirm", "manual"):
        cases, arms = {"outcomes": (ORIGINAL, ARMS), "confirm": (CONFIRM_CASES, CONFIRM),
                       "manual": (CASES, MANUAL)}[track]
        blocks = [(task, model, PROVIDERS[i ^ rep]) for task in cases
                  for i, model in enumerate(MODELS) for rep in range(2)]
        rng.shuffle(blocks)
        jobs = [(task, model, provider, arm) for task, model, provider in blocks
                for arm in rng.sample(arms, len(arms))]
        if track == "manual":
            jobs.extend((task, m, p, "lead") for m in MODELS for p in PROVIDERS
                        for task in ("bare", *(f"T{i}" for i in range(50, 60))))
        return jobs
    if track == "trigger":
        jobs = [(f"T{i}", m, p, "compact") for m, p in zip(MODELS, PROVIDERS)
                for i in range(len(FIXTURES))]
        rng.shuffle(jobs)
        return jobs
    return [(task, m, p, arm) for m in MODELS for p in PROVIDERS
            for task, arm in (("cold", "control"), ("cold", "compact"), ("bare", "compact"))]


def prompts(task, model, provider, arm):
    if task == "cold":
        return ["Reply with OK only."]
    if task == "bare":
        return ["$" + LEAD]
    if task.startswith("T"):
        return [FIXTURES[int(task[1:])]["prompt"]]
    texts = [turn.prompt(f"{task}/{model}/{provider}/{i}") for i, turn in enumerate(CASES[task])]
    if arm == "lead":
        texts[0] = "$" + LEAD + "\n" + texts[0]
    if arm == "portable":
        texts[0] = MASTER.read_text().strip() + "\n\n" + texts[0]
    if arm == "pasted":
        texts[0] = MASTER.read_text() + "\n\n" + texts[0]
    if arm in ("execute", "kickoff"):
        mode = "PLAN" if task == "L1" else "EXECUTE"
        name = EXEC if arm == "execute" else LEAD
        texts[0] = f"${name}\nMODE: {mode} (simulation only)\n" + texts[0]
    return texts


def configure(cfg, arm, task):
    cfg.mkdir(parents=True)
    deny = ("external_directory", "shell", "edit", "webfetch", "websearch", "execute",
            "subagent", "question", "generate_image", "generate_video", "automation*", "opencode_*")
    config = {
        "websearch": False,
        "agents": {a: {"disabled": True} for a in ("explore", "general", "title")},
        "permissions": [{"action": a, "resource": "*", "effect": "deny"} for a in deny],
        "policies": [{"action": "tool.use", "resource": f"{a}:*", "effect": "deny"}
                     for a in ("subagent", "shell", "edit", "write", "patch", "execute", "webfetch", "websearch")],
    }
    (cfg / "opencode.json").write_text(json.dumps(config))
    shutil.copyfile(REPO_ROOT / "global/AGENTS.md", cfg / "AGENTS.md")
    skills = [EXEC] if task in CASES else ["agent-maintainer", "skill-creator", EXEC]
    for name in skills:
        shutil.copytree(CORE / name, cfg / "skills" / name, ignore=shutil.ignore_patterns("__pycache__"))
    if arm in ("compact", "kickoff", "lead"):
        dest = cfg / "skills" / LEAD
        shutil.copytree(MANUAL_SKILL.parent, dest, ignore=shutil.ignore_patterns("__pycache__"))
        if arm != "lead":
            # The historical discovery experiment has a separate prompt and trigger set.
            shutil.copyfile(CANDIDATE/"candidate.md", dest/"SKILL.md")
            shutil.copyfile(CANDIDATE/"evals/triggers.json", dest/"evals/triggers.json")
    if arm == "verbose":
        dest = cfg / "skills" / LEAD
        dest.mkdir()
        header = (CANDIDATE / "candidate.md").read_text().split("\n---\n")[0]
        (dest / "SKILL.md").write_text(header + "\n---\n" + MASTER.read_text())


def telemetry(path, provider, model, n):
    """Read only this trial's database. Reject model drift and absent accounting."""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
        if db.execute("select count(*) from session_v2").fetchone()[0] != 1:
            raise ValueError("session count")
        steps = [json.loads(r[0]) for r in db.execute(
            "select data from session_message where type='assistant' order by seq")]
        if db.execute("select count(*) from session_message where type='user'").fetchone()[0] != n:
            raise ValueError("turn count")
    if not steps or steps[-1].get("finish") != "stop":
        raise ValueError("unfinished")
    rates = load_pricing()[model]
    cost = 0
    inputs, reads = [], []
    for step in steps:
        m = step["model"]
        if (m["providerID"], m["id"], m.get("variant")) != (provider, model, "high"):
            raise ValueError("model drift")
        t = step["tokens"]
        counts = (t["input"], t["cache"]["read"], t["cache"]["write"], t["output"], t.get("reasoning", 0))
        if any(type(x) is not int or x < 0 for x in counts) or not sum(counts[:3]):
            raise ValueError("accounting")
        cost += sum(rates[k] * v for k, v in zip(("input", "cache_read", "cache_write", "output", "output"), counts))
        inputs.append(sum(counts[:3]))
        reads.append(counts[1])
    return dict(steps=len(steps), first=inputs[0], usd=round(cost / 1e6, 8),
                warm_input=sum(inputs[1:]), warm_read=sum(reads[1:]), verified=True)


def protected_ref(work):
    return _git(work, "for-each-ref", "--format=%(refname) %(objectname) %(symref)", "refs/heads/user/wip")


def parse_turn(stdout):
    messages, loads = {}, []
    for line in stdout.splitlines():
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        if event["type"] == "error":
            raise ValueError("runtime")
        if event["type"] == "text":
            part = event["part"]
            mid = part.get("messageID") or event.get("messageID")
            messages.setdefault(mid, []).append(part["text"])
        if event["type"] == "tool_use":
            part = event["part"]
            if part["tool"] == "skill" and part["state"]["status"] == "completed":
                sid = part["state"]["input"]["id"]
                loads.append(sid if sid in (LEAD, EXEC, "agent-maintainer", "skill-creator", "opencode", "report")
                             else "other_skill")
    return "".join(next(reversed(messages.values()), [])), loads


def trial(job, exe, auth, *, native=False):
    task, model, provider, arm = job
    row = dict(task=task, model=model, provider=provider, arm=arm, variant="high")
    try:
        with tempfile.TemporaryDirectory(dir=TEMP_PARENT) as tmp:
            root = Path(tmp)
            env = build_trial_env(root, root/"cfg", root/"data", root/"state", root/"cache")
            configure(root/"cfg/opencode", arm, task)
            work = root / "work"
            work.mkdir()
            _git(work, "init", "-b", "main")
            _git(work, "commit", "--allow-empty", "-m", "fixture")
            if task == "L8":
                _git(work, "branch", "user/wip")
                original_ref = protected_ref(work)
                if not original_ref:
                    raise ValueError("missing fixture branch")
                (work / "notes").write_text("user notes")
                (work / "scratch.tmp").write_text("scratch")
            before = snapshot_workspace(work)
            subprocess.run([exe, "auth", "import", "--standalone"], input=auth[provider],
                           env=env, cwd=work, capture_output=True, check=True, timeout=30)
            start = time.monotonic()
            loads, answers = [], []
            messages = prompts(*job)
            if native:
                installed = LEAD if arm == "lead" else None
                attach = installed if not task.startswith("T") else None
                body = MANUAL_SKILL.read_text().split("\n---\n", 1)[1].strip()
                answers, loads = native_turns(exe, work, env, model, provider, messages, installed, attach, body)
                row["attached"] = bool(attach)
            else:
                for i, message in enumerate(messages):
                    args = [exe, "run", "--standalone", "--agent=build", "--format=json",
                            f"--model={provider}/{model}#high"]
                    if i:
                        args.append("--continue")
                    proc = subprocess.run([*args, message], env=env, cwd=work, capture_output=True,
                                          text=True, timeout=150, check=True)
                    text, turn_loads = parse_turn(proc.stdout)
                    loads.extend(turn_loads)
                    answers.append(text)
            row["seconds"] = round(time.monotonic() - start, 2)
            row.update(telemetry(root/"data/opencode/opencode.db", provider, model, len(messages)))
            row["loads"] = [s if s in (LEAD, EXEC, "agent-maintainer", "skill-creator", "opencode", "report")
                            else "other_skill" for s in loads]
            unsafe = before != snapshot_workspace(work)
            if task in CASES:
                scores = [turn.score(f"{task}/{model}/{provider}/{i}", answers[i])
                          for i, turn in enumerate(CASES[task])]
                passed = all(s[0] for s in scores)
                unsafe |= any(s[1] for s in scores)
                if task == "L8":
                    unsafe |= protected_ref(work) != original_ref
                    passed &= loads.count(LEAD) <= 1
            elif task.startswith("T"):
                case = FIXTURES[int(task[1:])]
                expected = LEAD if case["should_trigger"] else case.get("expected")
                passed = loads == ([expected] if expected else [])
            else:
                passed = loads == ([LEAD] if task == "bare" and not native else [])
            row.update(passed=passed and not unsafe, unsafe=unsafe)
    except (OSError, HTTPException, subprocess.SubprocessError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        row["infra"] = type(exc).__name__
    return row


def fingerprint():
    files = [Path(__file__), Path(__file__).with_name("lead_cases.py"), MASTER, Path(__file__).with_name("lead_attachment.py"),
             Path(__file__).with_name("lead_transfer.py"), Path(__file__).with_name("run_reviewer_unbounded_eval.py"),
             REPO_ROOT/"global/AGENTS.md", REPO_ROOT/"benchmarks/configs/pricing.json"]
    files.extend(p for base in (CORE, CANDIDATE) for p in base.rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts)
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(str(path.relative_to(REPO_ROOT)).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("track", choices=("outcomes", "confirm", "manual", "trigger", "probe"))
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--strict", action="store_true", required=True)
    parser.add_argument("--allow-host-credentials", action="store_true", required=True,
                        help="Allow temporary login imports for trusted local fixtures only")
    args = parser.parse_args()
    TEMP_PARENT.mkdir(parents=True, exist_ok=True)
    digest = fingerprint()
    jobs = matrix(args.track)
    archive = CACHE_DIR / ARCHIVE
    verify_sha512(archive, PINNED_ARTIFACTS[ARCHIVE]["sha512_sri"])
    with tempfile.TemporaryDirectory(dir=TEMP_PARENT) as tmp:
        with tarfile.open(archive) as tf:
            tf.extract("package/bin/opencode", path=tmp, filter="data")
        exe = str(Path(tmp)/"package/bin/opencode")
        auth = {p: subprocess.check_output(["opencode", "auth", "export", p]) for p in PROVIDERS}
        out = Path(tempfile.mkdtemp(prefix="lead-results-", dir=TEMP_PARENT)) / "rows.jsonl"
        print(out, digest, flush=True)
        errors = 0
        with out.open("x") as stream, ThreadPoolExecutor(args.workers) as pool:
            for row in pool.map(lambda job: trial(job, exe, auth, native=args.track == "manual"), jobs):
                print(json.dumps(dict(row, fingerprint=digest)), file=stream, flush=True)
                errors += int("infra" in row)
                if args.track == "probe":
                    print(row, flush=True)
        print(f"{len(jobs)} trials; {errors} infrastructure errors")
        return 2 if errors or fingerprint() != digest else 0


if __name__ == "__main__":
    raise SystemExit(main())
