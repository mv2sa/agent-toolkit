#!/usr/bin/env python3
"""Deterministic delivery-state guard: checks git tree, branches, and secret leaks (read-only).

Delegates repository discovery, config resolution, `safe.directory` ownership checks, worktrees,
and `GIT_*` environment handling to Git itself so behavior stays portable across Linux, macOS,
and Windows (Git 2.15+). Secret scanning avoids symlink traversal outside the worktree and
non-regular file blocking (FIFOs/sockets/devices). Concurrent filesystem swaps by an active local
attacker during execution are out of scope for this single-user local pre-delivery helper.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{20,}|gh[pou]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+ PRIVATE KEY-----)"
)
MAX_SCAN_BYTES = 512_000


def _json_safe(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _strip_git_line_ending(raw: bytes) -> bytes:
    if os.name == "nt" and raw.endswith(b"\r\n"):
        return raw[:-2]
    if raw.endswith(b"\n"):
        return raw[:-1]
    return raw


def _resolve_git_executable() -> tuple[str | None, str | None]:
    found = shutil.which("git")
    if found is None:
        return None, "git executable not found"
    # Resolve relative PATH entries against the caller's cwd without dereferencing
    # versioned symlinks such as `git -> git-2.53.0`.
    try:
        return os.path.abspath(found), None
    except OSError as exc:
        return None, str(exc)


def _run_git(
    repo: Path, args: list[str]
) -> tuple[subprocess.CompletedProcess[bytes] | None, str | None]:
    git_exe, exe_err = _resolve_git_executable()
    if git_exe is None:
        return None, f"git {args[0]} failed to execute: {exe_err or 'git executable not found'}"
    # Read the real local history only: no replacement objects, and no fetching of objects a partial clone lacks.
    cmd = [
        git_exe, "-c", "core.fsmonitor=", "--no-optional-locks", "--no-replace-objects", "-C", os.fsdecode(repo), *args
    ]
    # Git hooks and some tools export these, and they would override the repository asked for.
    redirects = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE")
    env = {key: value for key, value in os.environ.items() if key not in redirects} | {"GIT_NO_LAZY_FETCH": "1"}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=False, check=False, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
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


def _scan_file_for_secret_posix(root_fd: int, rel_raw: bytes) -> tuple[bool, str | None]:
    rel_path = Path(os.fsdecode(rel_raw))
    if rel_path.is_absolute() or not rel_path.parts or ".." in rel_path.parts:
        return False, f"refusing to scan path outside worktree: {_json_safe(rel_raw)}"

    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    nonblock = getattr(os, "O_NONBLOCK", 0)

    cur_fd = root_fd
    owns_cur_fd = False
    try:
        for parent in rel_path.parts[:-1]:
            try:
                next_fd = os.open(parent, dir_flags | nofollow, dir_fd=cur_fd)
            except OSError as exc:
                if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                    return False, None
                return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"
            if owns_cur_fd:
                os.close(cur_fd)
            cur_fd = next_fd
            owns_cur_fd = True

        leaf = rel_path.parts[-1]
        try:
            leaf_fd = os.open(leaf, os.O_RDONLY | nofollow | nonblock, dir_fd=cur_fd)
        except OSError as exc:
            if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.EISDIR, errno.ELOOP):
                return False, None
            if exc.errno == errno.ENXIO:
                try:
                    if stat.S_ISSOCK(os.lstat(leaf, dir_fd=cur_fd).st_mode):
                        return False, None
                except OSError:
                    pass
            return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"

        try:
            fst = os.fstat(leaf_fd)
        except OSError as exc:
            os.close(leaf_fd)
            return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"

        if not stat.S_ISREG(fst.st_mode) or fst.st_size > MAX_SCAN_BYTES:
            os.close(leaf_fd)
            return False, None

        try:
            fh = os.fdopen(leaf_fd, "rb")
        except OSError as exc:
            os.close(leaf_fd)
            return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"
        except BaseException:
            os.close(leaf_fd)
            raise

        try:
            with fh:
                raw = fh.read(MAX_SCAN_BYTES + 1)
        except OSError as exc:
            return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"
        if len(raw) > MAX_SCAN_BYTES:
            return False, None
        return bool(SECRET_RE.search(raw.decode("utf-8", errors="ignore"))), None
    finally:
        if owns_cur_fd:
            os.close(cur_fd)


def _scan_file_for_secret_fallback(scan_root: Path, rel_raw: bytes) -> tuple[bool, str | None]:
    rel_path = Path(os.fsdecode(rel_raw))
    if rel_path.is_absolute() or not rel_path.parts or ".." in rel_path.parts:
        return False, f"refusing to scan path outside worktree: {_json_safe(rel_raw)}"

    cur = scan_root
    for part in rel_path.parts:
        cur = cur / part
        try:
            lst = os.lstat(cur)
        except FileNotFoundError:
            return False, None
        except OSError as exc:
            return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"
        if stat.S_ISLNK(lst.st_mode):
            return False, None

    if not stat.S_ISREG(lst.st_mode) or lst.st_size > MAX_SCAN_BYTES:
        return False, None
    try:
        with cur.open("rb") as fh:
            raw = fh.read(MAX_SCAN_BYTES + 1)
    except OSError as exc:
        return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"
    if len(raw) > MAX_SCAN_BYTES:
        return False, None
    return bool(SECRET_RE.search(raw.decode("utf-8", errors="ignore"))), None


def inspect_delivery_state(repo: Path) -> dict:
    errors: list[str] = []
    try:
        resolved_repo = repo.resolve()
    except (OSError, RuntimeError) as exc:
        return {
            "ok": False,
            "repo": _json_safe(os.fsencode(repo)),
            "branches": [],
            "changed_files": [],
            "untracked_files": [],
            "secret_hits": [],
            "errors": [f"failed to resolve target path: {exc}"],
        }

    if not resolved_repo.is_dir():
        return {
            "ok": False,
            "repo": _json_safe(os.fsencode(resolved_repo)),
            "branches": [],
            "changed_files": [],
            "untracked_files": [],
            "secret_hits": [],
            "errors": [f"target is not a directory: {_json_safe(os.fsencode(resolved_repo))}"],
        }

    status, status_err = _run_git(
        resolved_repo, ["status", "--porcelain=v1", "-z", "--untracked-files=all"]
    )
    branches, branches_err = _run_git(
        resolved_repo, ["branch", "--no-column", "--format=%(refname:short)"]
    )

    changed_raw: list[bytes] = []
    untracked_raw: list[bytes] = []
    if status_err is not None or status is None:
        errors.append(status_err or "git status failed")
    else:
        changed_raw, untracked_raw = _parse_porcelain_z(status.stdout)
        status_stderr = _json_safe(status.stderr).strip()
        if status_stderr:
            errors.append(f"git status reported warnings: {status_stderr}")

    branch_list: list[str] = []
    if branches_err is not None or branches is None:
        errors.append(branches_err or "git branch failed")
    else:
        branch_list = [b.strip() for b in _json_safe(branches.stdout).splitlines() if b.strip()]
        branch_stderr = _json_safe(branches.stderr).strip()
        if branch_stderr:
            errors.append(f"git branch reported warnings: {branch_stderr}")

    secret_hits: list[str] = []
    scan_targets = list(dict.fromkeys([*changed_raw, *untracked_raw]))
    if status_err is None and scan_targets:
        toplevel, top_err = _run_git(resolved_repo, ["rev-parse", "--show-toplevel"])
        if top_err is not None or toplevel is None:
            errors.append(top_err or "git rev-parse --show-toplevel failed")
        else:
            raw_root = _strip_git_line_ending(toplevel.stdout)
            if not raw_root or b"\x00" in raw_root:
                errors.append("git rev-parse --show-toplevel returned an invalid path")
            else:
                scan_root = Path(os.fsdecode(raw_root))
                if os.name != "nt" and hasattr(os, "O_NOFOLLOW"):
                    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                    try:
                        root_fd = os.open(scan_root, dir_flags)
                    except (OSError, ValueError) as exc:
                        errors.append(
                            f"failed to open worktree root {_json_safe(raw_root)}: {exc}"
                        )
                    else:
                        try:
                            for rel_raw in scan_targets:
                                hit, scan_err = _scan_file_for_secret_posix(root_fd, rel_raw)
                                if scan_err is not None:
                                    errors.append(scan_err)
                                elif hit:
                                    secret_hits.append(_json_safe(rel_raw))
                        finally:
                            os.close(root_fd)
                else:
                    for rel_raw in scan_targets:
                        hit, scan_err = _scan_file_for_secret_fallback(scan_root, rel_raw)
                        if scan_err is not None:
                            errors.append(scan_err)
                        elif hit:
                            secret_hits.append(_json_safe(rel_raw))

    return {
        "ok": len(errors) == 0 and len(secret_hits) == 0,
        "repo": _json_safe(os.fsencode(resolved_repo)),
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
