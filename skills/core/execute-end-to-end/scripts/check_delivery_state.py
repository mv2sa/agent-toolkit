#!/usr/bin/env python3
"""Deterministic delivery-state guard: checks git tree, branches, and secret leaks (read-only)."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
from pathlib import Path

SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{20,}|gh[pou]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+ PRIVATE KEY-----)"
)


def _json_safe(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _run_git(
    repo: Path, args: list[str]
) -> tuple[subprocess.CompletedProcess[bytes] | None, str | None]:
    cmd = ["git", "--no-optional-locks", "-C", os.fsdecode(repo), *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=False,
            check=False,
        )
    except OSError as exc:
        return None, f"git {args[0]} failed to execute: {exc}"
    if proc.returncode != 0:
        detail = _json_safe(proc.stderr or proc.stdout).strip()
        msg = f"git {args[0]} exited with code {proc.returncode}"
        if detail:
            msg = f"{msg}: {detail}"
        return proc, msg
    return proc, None


def _parse_porcelain_z(output: bytes) -> tuple[list[bytes], list[bytes]]:
    changed_files: list[bytes] = []
    untracked_files: list[bytes] = []
    entries = output.split(b"\0")
    idx = 0
    while idx < len(entries):
        entry = entries[idx]
        idx += 1
        if len(entry) < 4 or entry[2:3] != b" ":
            continue
        code, rel = entry[:2], entry[3:]
        if code[0:1] in (b"R", b"C") or code[1:2] in (b"R", b"C"):
            # Porcelain v1 -z emits <to>\0<from>\0 for renames and copies.
            idx += 1
        if code == b"??":
            untracked_files.append(rel)
        elif code != b"!!":
            changed_files.append(rel)
    return changed_files, untracked_files


def _scan_file_for_secret(scan_root: Path, rel_raw: bytes) -> tuple[bool, str | None]:
    rel_path = Path(os.fsdecode(rel_raw))
    if rel_path.is_absolute() or ".." in rel_path.parts:
        return False, f"refusing to scan path outside worktree: {_json_safe(rel_raw)}"

    cur = scan_root
    st: os.stat_result | None = None
    try:
        for part in rel_path.parts:
            cur = cur / part
            st = cur.lstat()
            if stat.S_ISLNK(st.st_mode):
                return False, None
    except (FileNotFoundError, NotADirectoryError):
        return False, None
    except OSError as exc:
        return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"

    if st is None or not stat.S_ISREG(st.st_mode) or st.st_size > 512_000:
        return False, None

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(cur, flags)
    except (FileNotFoundError, NotADirectoryError):
        return False, None
    except OSError as exc:
        return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"

    try:
        with os.fdopen(fd, "rb") as fh:
            fst = os.fstat(fh.fileno())
            if not stat.S_ISREG(fst.st_mode) or fst.st_size > 512_000:
                return False, None
            txt = fh.read().decode("utf-8", errors="ignore")
            return bool(SECRET_RE.search(txt)), None
    except OSError as exc:
        return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"


def inspect_delivery_state(repo: Path) -> dict:
    repo = repo.resolve()
    errors: list[str] = []

    status, status_err = _run_git(
        repo,
        ["status", "--porcelain=v1", "-z", "--untracked-files=all"],
    )
    branches, branches_err = _run_git(
        repo,
        ["branch", "--no-column", "--format=%(refname:short)"],
    )

    changed_raw: list[bytes] = []
    untracked_raw: list[bytes] = []
    if status_err is not None or status is None:
        errors.append(status_err or "git status failed")
    else:
        changed_raw, untracked_raw = _parse_porcelain_z(status.stdout)

    branch_list: list[str] = []
    if branches_err is not None or branches is None:
        errors.append(branches_err or "git branch failed")
    else:
        branch_list = [
            b.strip() for b in _json_safe(branches.stdout).splitlines() if b.strip()
        ]

    scan_root = repo
    can_scan = status_err is None
    if can_scan and (changed_raw or untracked_raw):
        toplevel, toplevel_err = _run_git(repo, ["rev-parse", "--show-toplevel"])
        raw_toplevel = toplevel.stdout.rstrip(b"\r\n") if toplevel is not None else b""
        if toplevel_err is not None or not raw_toplevel:
            errors.append(toplevel_err or "git rev-parse --show-toplevel returned empty path")
            can_scan = False
        else:
            scan_root = Path(os.fsdecode(raw_toplevel)).resolve()

    secret_hits: list[str] = []
    if can_scan:
        for rel_raw in dict.fromkeys([*changed_raw, *untracked_raw]):
            hit, scan_err = _scan_file_for_secret(scan_root, rel_raw)
            if scan_err is not None:
                errors.append(scan_err)
            elif hit:
                secret_hits.append(_json_safe(rel_raw))

    return {
        "ok": len(errors) == 0 and len(secret_hits) == 0,
        "repo": _json_safe(os.fsencode(repo)),
        "branches": branch_list,
        "changed_files": [_json_safe(p) for p in changed_raw],
        "untracked_files": [_json_safe(p) for p in untracked_raw],
        "secret_hits": secret_hits,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only delivery state & secret leak check")
    parser.add_argument("repo", type=Path, nargs="?", default=Path("."))
    args = parser.parse_args(argv)
    res = inspect_delivery_state(args.repo)
    print(json.dumps(res, indent=2))
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
