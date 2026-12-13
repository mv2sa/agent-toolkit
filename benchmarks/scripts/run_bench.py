#!/usr/bin/env python3
"""Randomized interleaved paired Harbor benchmark runner."""

from __future__ import annotations

import argparse
import datetime
import json
import os
import random
import subprocess
import sys
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parent.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from adapters.opencode_bench import load_arms_config  # noqa: E402

RETRY_ERRORS = [
    "ApiRateLimitError",
    "ApiInternalServerError",
    "ApiOverloadedError",
    "ApiConnectionClosedError",
    "ApiResponseStalledError",
    "NetworkConnectionError",
]


def build_harbor_cmd(
    *,
    arm_name: str,
    suite_cfg: dict,
    task_name: str,
    jobs_dir: Path,
    job_name: str,
    max_retries: int,
    timeout_multiplier: float,
    auth_mode: str | None,
    dry_run: bool,
) -> list[str]:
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
        "--max-retries",
        str(max_retries),
        "--timeout-multiplier",
        str(timeout_multiplier),
        "--skip-credential-checks",
        "--yes",
    ]
    if auth_mode:
        cmd.extend(["--ak", f"auth_mode={auth_mode}"])
    for err in RETRY_ERRORS:
        cmd.extend(["--retry-include", err])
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
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--timeout-multiplier", type=float, default=1.0)
    parser.add_argument("--auth-mode", default=None, choices=["host_export", "scoped_env", "mock"])
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    selected_arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    for a in selected_arms:
        if a not in cfg["arms"]:
            parser.error(f"Unknown arm {a!r}")

    suite_cfg = cfg["suites"][args.suite]
    tasks = (
        [t.strip() for t in args.tasks.split(",") if t.strip()]
        if args.tasks
        else list(suite_cfg.get("tasks") or [])
    )

    tag = args.tag or f"{args.suite}-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_jobs_dir = BENCH_ROOT / "jobs" / tag
    run_jobs_dir.mkdir(parents=True, exist_ok=True)

    # Interleaved randomized schedule: for each (repeat, task), randomize arm order
    rng = random.Random(args.seed)
    schedule: list[dict[str, str | int]] = []
    for rep in range(1, args.repeats + 1):
        for task in tasks:
            order = list(selected_arms)
            rng.shuffle(order)
            for arm in order:
                schedule.append({"repeat": rep, "task": task, "arm": arm})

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
    for idx, item in enumerate(schedule, 1):
        arm = str(item["arm"])
        task = str(item["task"])
        rep = int(item["repeat"])
        safe_task = task.replace("/", "_")
        job_name = f"r{rep}-{safe_task}-{arm}"
        cmd = build_harbor_cmd(
            arm_name=arm,
            suite_cfg=suite_cfg,
            task_name=task,
            jobs_dir=run_jobs_dir,
            job_name=job_name,
            max_retries=args.max_retries,
            timeout_multiplier=args.timeout_multiplier,
            auth_mode=args.auth_mode,
            dry_run=args.dry_run,
        )
        print(f"\n=== [{idx}/{len(schedule)}] rep={rep} task={task} arm={arm} ===", flush=True)
        proc = subprocess.run(cmd, cwd=BENCH_ROOT, env=env)
        if proc.returncode != 0:
            failures.append((job_name, proc.returncode))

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
