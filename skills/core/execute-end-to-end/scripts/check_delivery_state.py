#!/usr/bin/env python3
"""Deterministic delivery-state guard: checks git tree, branches, and secret leaks (read-only)."""

from __future__ import annotations

import argparse
import errno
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


def _strip_git_line_ending(raw: bytes) -> bytes:
    if os.name == "nt" and raw.endswith(b"\r\n"):
        return raw[:-2]
    if raw.endswith(b"\n"):
        return raw[:-1]
    return raw


def _run_git(
    repo: Path,
    args: list[str],
    *,
    cwd_fd: int | None = None,
    env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[bytes] | None, str | None]:
    use_fd = cwd_fd is not None and hasattr(os, "fchdir")
    if use_fd:
        cmd = ["git", "--no-optional-locks", *args]
    else:
        cmd = ["git", "--no-optional-locks", "-C", os.fsdecode(repo), *args]
    run_kwargs: dict = {
        "capture_output": True,
        "text": False,
        "check": False,
    }
    if env is not None:
        run_kwargs["env"] = env
    if use_fd:
        assert cwd_fd is not None

        def _chdir_fd() -> None:
            os.fchdir(cwd_fd)
            os.close(cwd_fd)

        run_kwargs["pass_fds"] = (cwd_fd,)
        run_kwargs["preexec_fn"] = _chdir_fd
    try:
        proc = subprocess.run(cmd, **run_kwargs)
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


def _open_scan_root(scan_root: Path) -> tuple[int | None, str | None]:
    dir_flag = getattr(os, "O_DIRECTORY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    dir_flags = os.O_RDONLY | dir_flag
    traverse_base = getattr(os, "O_PATH", os.O_RDONLY) | dir_flag
    root_label = _json_safe(os.fsencode(scan_root))

    if os.name == "nt" or not scan_root.is_absolute():
        try:
            return os.open(scan_root, dir_flags | nofollow), None
        except OSError as exc:
            return None, f"failed to open worktree root {root_label}: {exc}"

    parts = scan_root.parts[1:]
    if ".." in parts:
        return None, f"failed to open worktree root {root_label}: unexpected '..' component"

    try:
        cur_fd = os.open(scan_root.anchor, traverse_base if parts else dir_flags)
    except OSError as exc:
        return None, f"failed to open worktree root {root_label}: {exc}"

    try:
        for idx, part in enumerate(parts):
            flags = (dir_flags | nofollow) if idx == len(parts) - 1 else (traverse_base | nofollow)
            next_fd = os.open(part, flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = next_fd
        return cur_fd, None
    except OSError as exc:
        os.close(cur_fd)
        return None, f"failed to open worktree root {root_label}: {exc}"


def _scan_file_for_secret(root_fd: int, rel_raw: bytes) -> tuple[bool, str | None]:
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
            return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"

        try:
            fst = os.fstat(leaf_fd)
        except OSError as exc:
            os.close(leaf_fd)
            return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"

        if not stat.S_ISREG(fst.st_mode) or fst.st_size > 512_000:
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
                txt = fh.read().decode("utf-8", errors="ignore")
                return bool(SECRET_RE.search(txt)), None
        except OSError as exc:
            return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"
    finally:
        if owns_cur_fd:
            os.close(cur_fd)


def _fd_identity(fd: int) -> tuple[int, int]:
    st = os.fstat(fd)
    return (st.st_dev, st.st_ino)


def _subdir_matches_identity(root_fd: int, rel_dir: Path, expected_id: tuple[int, int]) -> bool:
    dir_flag = getattr(os, "O_DIRECTORY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    traverse_flags = getattr(os, "O_PATH", os.O_RDONLY) | dir_flag | nofollow
    cur_fd = root_fd
    owns_cur_fd = False
    try:
        for part in rel_dir.parts:
            try:
                next_fd = os.open(part, traverse_flags, dir_fd=cur_fd)
            except OSError:
                return False
            if owns_cur_fd:
                os.close(cur_fd)
            cur_fd = next_fd
            owns_cur_fd = True
        return _fd_identity(cur_fd) == expected_id
    except OSError:
        return False
    finally:
        if owns_cur_fd:
            os.close(cur_fd)


def inspect_delivery_state(repo: Path) -> dict:
    repo = repo.resolve()
    errors: list[str] = []

    initial_fd, initial_err = _open_scan_root(repo)
    if initial_fd is None:
        errors.append(
            initial_err or f"failed to open target directory: {_json_safe(os.fsencode(repo))}"
        )
        return {
            "ok": False,
            "repo": _json_safe(os.fsencode(repo)),
            "branches": [],
            "changed_files": [],
            "untracked_files": [],
            "secret_hits": [],
            "errors": errors,
        }

    root_fd: int | None = None
    root_id: tuple[int, int] | None = None
    scan_root: Path | None = None
    toplevel_err: str | None = None
    root_binding_err: str | None = None
    env_work_tree = os.environ.get("GIT_WORK_TREE")

    try:
        initial_id = _fd_identity(initial_fd)
        toplevel, toplevel_err = _run_git(
            repo,
            ["rev-parse", "--show-toplevel"],
            cwd_fd=initial_fd,
        )
        if toplevel_err is None and toplevel is not None:
            raw_toplevel = _strip_git_line_ending(toplevel.stdout)
            if not raw_toplevel:
                toplevel_err = "git rev-parse --show-toplevel returned empty path"
            else:
                candidate = Path(os.fsdecode(raw_toplevel))
                if not candidate.is_absolute():
                    toplevel_err = (
                        f"git rev-parse --show-toplevel returned non-absolute path: "
                        f"{_json_safe(raw_toplevel)}"
                    )
                else:
                    scan_root = candidate
                    opened_fd, open_err = _open_scan_root(candidate)
                    if open_err is not None or opened_fd is None:
                        root_binding_err = open_err or "failed to open worktree root"
                    else:
                        opened_id = _fd_identity(opened_fd)
                        if candidate == repo:
                            identity_ok = opened_id == initial_id
                        elif repo.is_relative_to(candidate):
                            identity_ok = _subdir_matches_identity(
                                opened_fd, repo.relative_to(candidate), initial_id
                            )
                        elif env_work_tree is not None:
                            identity_ok = True
                        else:
                            identity_ok = False
                        if not identity_ok:
                            os.close(opened_fd)
                            root_binding_err = (
                                f"worktree root changed during inspection: "
                                f"{_json_safe(raw_toplevel)}"
                            )
                        else:
                            root_fd = opened_fd
                            root_id = opened_id

        pinned_env: dict[str, str] | None = None
        git_cwd_fd = initial_fd
        if env_work_tree is not None and root_fd is not None and root_binding_err is None:
            if not hasattr(os, "fchdir"):
                root_binding_err = (
                    "cannot bind external GIT_WORK_TREE to retained directory descriptor on this platform"
                )
            else:
                git_dir_proc, git_dir_err = _run_git(
                    repo,
                    ["rev-parse", "--absolute-git-dir"],
                    cwd_fd=initial_fd,
                )
                raw_git_dir = (
                    _strip_git_line_ending(git_dir_proc.stdout)
                    if git_dir_proc is not None
                    else b""
                )
                if git_dir_err is not None or not raw_git_dir:
                    root_binding_err = (
                        git_dir_err or "git rev-parse --absolute-git-dir returned empty path"
                    )
                else:
                    pinned_env = dict(os.environ)
                    pinned_env["GIT_DIR"] = os.fsdecode(raw_git_dir)
                    pinned_env["GIT_WORK_TREE"] = "."
                    for env_var in ("GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"):
                        val = pinned_env.get(env_var)
                        if val and not Path(val).is_absolute():
                            pinned_env[env_var] = os.fsdecode(repo / val)
                    alt_objs = pinned_env.get("GIT_ALTERNATE_OBJECT_DIRECTORIES")
                    if alt_objs:
                        resolved_alts = [
                            os.fsdecode(repo / part) if part and not Path(part).is_absolute() else part
                            for part in alt_objs.split(os.pathsep)
                        ]
                        pinned_env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = os.pathsep.join(
                            resolved_alts
                        )
                    git_cwd_fd = root_fd

        status, status_err = _run_git(
            repo,
            ["status", "--porcelain=v1", "-z", "--untracked-files=all"],
            cwd_fd=git_cwd_fd,
            env=pinned_env,
        )
        branches, branches_err = _run_git(
            repo,
            ["branch", "--no-column", "--format=%(refname:short)"],
            cwd_fd=git_cwd_fd,
            env=pinned_env,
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
            branch_list = [
                b.strip() for b in _json_safe(branches.stdout).splitlines() if b.strip()
            ]

        secret_hits: list[str] = []
        scan_targets = list(dict.fromkeys([*changed_raw, *untracked_raw]))
        if status_err is None and root_binding_err is not None:
            errors.append(root_binding_err)
        elif status_err is None:
            if root_fd is not None and root_id is not None and scan_root is not None:
                verify_fd, verify_err = _open_scan_root(scan_root)
                if verify_err is not None or verify_fd is None:
                    errors.append(
                        verify_err or "worktree root became inaccessible during inspection"
                    )
                else:
                    try:
                        if _fd_identity(verify_fd) != root_id:
                            errors.append(
                                f"worktree root changed during inspection: "
                                f"{_json_safe(os.fsencode(scan_root))}"
                            )
                    finally:
                        os.close(verify_fd)
                if repo != scan_root:
                    if repo.is_relative_to(scan_root):
                        if not _subdir_matches_identity(
                            root_fd, repo.relative_to(scan_root), initial_id
                        ):
                            errors.append(
                                f"invocation directory moved during inspection: "
                                f"{_json_safe(os.fsencode(repo))}"
                            )
                    else:
                        verify_repo_fd, verify_repo_err = _open_scan_root(repo)
                        if verify_repo_err is not None or verify_repo_fd is None:
                            errors.append(
                                verify_repo_err
                                or "invocation directory became inaccessible during inspection"
                            )
                        else:
                            try:
                                if _fd_identity(verify_repo_fd) != initial_id:
                                    errors.append(
                                        f"invocation directory changed during inspection: "
                                        f"{_json_safe(os.fsencode(repo))}"
                                    )
                            finally:
                                os.close(verify_repo_fd)
                if env_work_tree is not None:
                    wt_path = Path(env_work_tree)
                    try:
                        wt_st = (
                            os.stat(wt_path)
                            if wt_path.is_absolute()
                            else os.stat(wt_path, dir_fd=initial_fd)
                        )
                    except OSError as exc:
                        errors.append(
                            f"worktree root became inaccessible during inspection: {exc}"
                        )
                    else:
                        if (wt_st.st_dev, wt_st.st_ino) != root_id:
                            errors.append(
                                f"worktree root changed during inspection: "
                                f"{_json_safe(os.fsencode(wt_path))}"
                            )
                for rel_raw in scan_targets:
                    hit, scan_err = _scan_file_for_secret(root_fd, rel_raw)
                    if scan_err is not None:
                        errors.append(scan_err)
                    elif hit:
                        secret_hits.append(_json_safe(rel_raw))
            else:
                errors.append(toplevel_err or "failed to open worktree root")
    finally:
        if root_fd is not None:
            os.close(root_fd)
        os.close(initial_fd)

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
