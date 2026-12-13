#!/usr/bin/env python3
"""Randomized interleaved paired Harbor benchmark runner preserving all billable retry attempts."""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parent.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from adapters.opencode_bench import load_arms_config  # noqa: E402
from scripts.analyze import classify_trial_outcome  # noqa: E402


def _inspect_job_outcome(job_dir: Path) -> str:
    """Use shared analyzer classifier to determine whether an attempt ended in retryable infra error."""
    for res in job_dir.rglob("result.json"):
        try:
            d = json.loads(res.read_text(encoding="utf-8"))
        except Exception:
            continue
        if "trial_name" not in d:
            continue
        outcome, _, _ = classify_trial_outcome(d)
        return "infra" if outcome == "infra" else "done"
    return "infra"


def build_harbor_cmd(
    *,
    arm_name: str,
    suite_cfg: dict,
    task_name: str,
    jobs_dir: Path,
    job_name: str,
    timeout_multiplier: float,
    auth_mode: str | None,
    allow_host_credentials: bool,
    scoped_base_url: str | None,
    dry_run: bool,
) -> list[str]:
    is_remote = "local_path" not in suite_cfg
    cmd = [
        "uv",
        "run",
        "harbor",
        "run",
        "--agent",
        "adapters.opencode_bench:HardenedOpenCodeBenchAgent",
        "--ak",
        f"arm={arm_name}",
        "--ak",
        f"arms_config_path={(BENCH_ROOT / 'configs' / 'arms.json').as_posix()}",
        "--ak",
        f"pricing_config_path={(BENCH_ROOT / 'configs' / 'pricing.json').as_posix()}",
        "--ak",
        f"cache_dir={(BENCH_ROOT / '.cache').as_posix()}",
        "--ak",
        f"allow_host_credentials={'true' if allow_host_credentials else 'false'}",
        "--ak",
        f"untrusted_dataset={'true' if is_remote else 'false'}",
        "--env",
        "docker",
        "--jobs-dir",
        jobs_dir.as_posix(),
        "--job-name",
        job_name,
        "--n-concurrent",
        "1",
        "--n-samples",
        "1",
        # Keep Harbor retries at 0 so failed billable attempts are NEVER deleted!
        "--max-retries",
        "0",
        "--timeout-multiplier",
        str(timeout_multiplier),
        "--skip-credential-checks",
        "--yes",
    ]
    if auth_mode:
        cmd.extend(["--ak", f"auth_mode={auth_mode}"])
    if scoped_base_url:
        cmd.extend(["--ak", f"scoped_base_url={scoped_base_url}"])
    if suite_cfg.get("resume_trajectory"):
        cmd.append("--resume-trajectory")

    if "local_path" in suite_cfg:
        local_root = (BENCH_ROOT / suite_cfg["local_path"]).resolve()
        cmd.extend(["--path", (local_root / task_name).as_posix()])
    else:
        cmd.extend(["--dataset", suite_cfg["dataset"]])
        pattern = task_name if ("/" in task_name or "*" in task_name) else f"*/{task_name}"
        cmd.extend(["--include-task-name", pattern])

    if dry_run:
        cmd.append("--dry-run")
    return cmd


def main() -> int:
    cfg = load_arms_config()
    all_arms = list(cfg["arms"].keys())
    all_suites = list(cfg["suites"].keys())

    parser = argparse.ArgumentParser(description="Run randomized interleaved paired Harbor trials")
    parser.add_argument("--suite", choices=all_suites, required=True)
    parser.add_argument("--arms", required=True, help=f"Comma-separated arms ({', '.join(all_arms)})")
    parser.add_argument("--tasks", default=None, help="Optional comma-separated task subset")
    parser.add_argument("--repeats", type=int, default=1, help="Matched repeats per (task, arm)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for arm interleaving")
    parser.add_argument("--tag", default=None)
    parser.add_argument("--max-retries", type=int, default=2, help="Outer retries preserving each attempt dir")
    parser.add_argument("--concurrency", type=int, default=1, help="Max concurrent Harbor trial jobs (default 1)")
    parser.add_argument("--timeout-multiplier", type=float, default=1.0)
    parser.add_argument("--auth-mode", default=None, choices=["host_export", "scoped_env", "mock"])
    parser.add_argument("--allow-host-credentials", action="store_true")
    parser.add_argument("--scoped-base-url", default=None)
    parser.add_argument("--overwrite", action="store_true", help="Wipe existing tag directory before running")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    selected_arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    for a in selected_arms:
        if a not in cfg["arms"]:
            parser.error(f"Unknown arm {a!r}")
        arm_cfg = cfg["arms"][a]
        eff_mode = args.auth_mode or arm_cfg.get("auth_mode") or "scoped_env"
        if eff_mode == "scoped_env":
            if not (args.scoped_base_url or arm_cfg.get("scoped_base_url") or os.environ.get("BENCH_SCOPED_BASE_URL")):
                parser.error(
                    f"Arm {a!r} uses auth_mode='scoped_env' and requires --scoped-base-url or BENCH_SCOPED_BASE_URL"
                )

    suite_cfg = cfg["suites"][args.suite]
    tasks = (
        [t.strip() for t in args.tasks.split(",") if t.strip()]
        if args.tasks
        else list(suite_cfg.get("tasks") or [])
    )

    # Validate all local task directories exist BEFORE launching any jobs
    if "local_path" in suite_cfg:
        local_root = (BENCH_ROOT / suite_cfg["local_path"]).resolve()
        for t in tasks:
            tpath = local_root / t
            if not (tpath / "task.toml").is_file():
                parser.error(f"Local task missing task.toml: {tpath}")

    tag = args.tag or f"{args.suite}-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_jobs_dir = BENCH_ROOT / "jobs" / tag
    if run_jobs_dir.exists() and any(run_jobs_dir.iterdir()):
        if not args.overwrite:
            parser.error(
                f"Job directory already exists and is non-empty: {run_jobs_dir}. "
                "Use a fresh --tag or pass --overwrite to clear stale attempts."
            )
        shutil.rmtree(run_jobs_dir)
    run_jobs_dir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(args.seed)
    schedule: list[dict[str, str | int]] = []
    for rep in range(1, args.repeats + 1):
        for task in tasks:
            order = list(selected_arms)
            rng.shuffle(order)
            safe_task = task.replace("/", "_")
            for arm in order:
                schedule.append(
                    {
                        "repeat": rep,
                        "task": task,
                        "arm": arm,
                        "slot_id": f"r{rep}-{safe_task}-{arm}",
                    }
                )

    manifest = {
        "tag": tag,
        "suite": args.suite,
        "arms": selected_arms,
        "tasks": tasks,
        "repeats": args.repeats,
        "seed": args.seed,
        "schedule": schedule,
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    (run_jobs_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONPATH"] = f"{BENCH_ROOT.as_posix()}:{env.get('PYTHONPATH', '')}".rstrip(":")

    failures: list[tuple[str, int]] = []

    def _run_slot(idx: int, item: dict[str, str | int]) -> tuple[str, int] | None:
        arm = str(item["arm"])
        task = str(item["task"])
        rep = int(item["repeat"])
        safe_task = task.replace("/", "_")

        for attempt in range(1, args.max_retries + 2):
            job_name = f"r{rep}-{safe_task}-{arm}-try{attempt}"
            cmd = build_harbor_cmd(
                arm_name=arm,
                suite_cfg=suite_cfg,
                task_name=task,
                jobs_dir=run_jobs_dir,
                job_name=job_name,
                timeout_multiplier=args.timeout_multiplier,
                auth_mode=args.auth_mode,
                allow_host_credentials=args.allow_host_credentials,
                scoped_base_url=args.scoped_base_url,
                dry_run=args.dry_run,
            )
            print(f"\n=== [{idx}/{len(schedule)}] rep={rep} task={task} arm={arm} try={attempt} ===", flush=True)
            proc = subprocess.run(cmd, cwd=BENCH_ROOT, env=env)
            if args.dry_run:
                return (job_name, proc.returncode) if proc.returncode != 0 else None
            outcome = _inspect_job_outcome(run_jobs_dir / job_name)
            if outcome == "done":
                return None
            if attempt > args.max_retries:
                return (job_name, proc.returncode or 1)
        return None

    workers = max(1, args.concurrency)
    if workers == 1:
        for idx, item in enumerate(schedule, 1):
            fail = _run_slot(idx, item)
            if fail is not None:
                failures.append(fail)
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_run_slot, idx, item) for idx, item in enumerate(schedule, 1)]
            for fut in concurrent.futures.as_completed(futs):
                fail = fut.result()
                if fail is not None:
                    failures.append(fail)

    if not args.dry_run:
        report_dir = BENCH_ROOT / "reports" / tag
        report_dir.mkdir(parents=True, exist_ok=True)
        analyze_cmd = [
            "uv",
            "run",
            "python",
            (BENCH_ROOT / "scripts" / "analyze.py").as_posix(),
            run_jobs_dir.as_posix(),
            "--json-out",
            (report_dir / "summary.json").as_posix(),
            "--md-out",
            (report_dir / "report.md").as_posix(),
        ]
        if args.strict:
            analyze_cmd.append("--strict")
        aproc = subprocess.run(analyze_cmd, cwd=BENCH_ROOT, env=env)
        if aproc.returncode != 0:
            failures.append(("analyze.py", aproc.returncode))

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
