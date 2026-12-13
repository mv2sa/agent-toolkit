#!/usr/bin/env python3
"""Deterministic delivery-state guard: checks git tree, branches, and secret leaks (read-only)."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{20,}|gh[pou]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+ PRIVATE KEY-----)"
)


def inspect_delivery_state(repo: Path) -> dict:
    repo = repo.resolve()
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    branches = subprocess.run(
        ["git", "-C", str(repo), "branch", "--format=%(refname:short)"],
        capture_output=True,
        text=True,
        check=False,
    )
    changed_files: list[str] = []
    untracked_files: list[str] = []
    for line in status.stdout.splitlines():
        if len(line) < 4:
            continue
        code, rel = line[:2], line[3:].strip()
        if code == "??":
            untracked_files.append(rel)
        else:
            changed_files.append(rel)

    secret_hits: list[str] = []
    for rel in [*changed_files, *untracked_files]:
        p = repo / rel
        if p.is_file() and p.stat().st_size <= 512_000:
            txt = p.read_text(encoding="utf-8", errors="ignore")
            if SECRET_RE.search(txt):
                secret_hits.append(rel)

    return {
        "ok": len(secret_hits) == 0,
        "repo": str(repo),
        "branches": [b.strip() for b in branches.stdout.splitlines() if b.strip()],
        "changed_files": changed_files,
        "untracked_files": untracked_files,
        "secret_hits": secret_hits,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only delivery state & secret leak check")
    parser.add_argument("repo", type=Path, nargs="?", default=Path("."))
    args = parser.parse_args()
    res = inspect_delivery_state(args.repo)
    print(json.dumps(res, indent=2))
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
