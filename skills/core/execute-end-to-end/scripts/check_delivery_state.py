#!/usr/bin/env python3
"""Deterministic delivery-state guard: checks git tree, branches, and secret leaks (read-only)."""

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


def _json_safe(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _strip_git_line_ending(raw: bytes) -> bytes:
    if os.name == "nt" and raw.endswith(b"\r\n"):
        return raw[:-2]
    if raw.endswith(b"\n"):
        return raw[:-1]
    return raw


def _resolve_git_executable(env: dict[str, str] | None) -> str | None:
    search_path = (env if env is not None else os.environ).get("PATH")
    found = shutil.which("git", path=search_path)
    if found is None:
        return None
    return os.path.abspath(found)


def _run_git(
    repo: Path,
    args: list[str],
    *,
    cwd_fd: int | None = None,
    env: dict[str, str] | None = None,
    extra_pass_fds: tuple[int, ...] = (),
) -> tuple[subprocess.CompletedProcess[bytes] | None, str | None]:
    git_exe = _resolve_git_executable(env)
    if git_exe is None:
        return None, f"git {args[0]} failed to execute: git executable not found"
    use_fd = cwd_fd is not None and hasattr(os, "fchdir")
    if use_fd:
        cmd = [git_exe, "--no-optional-locks", *args]
    else:
        cmd = [git_exe, "--no-optional-locks", "-C", os.fsdecode(repo), *args]
    run_kwargs: dict = {
        "capture_output": True,
        "text": False,
        "check": False,
    }
    if env is not None:
        run_kwargs["env"] = env
    pass_fds: list[int] = list(extra_pass_fds)
    if use_fd:
        assert cwd_fd is not None
        if cwd_fd not in pass_fds:
            pass_fds.append(cwd_fd)

        def _chdir_fd() -> None:
            os.fchdir(cwd_fd)
            if cwd_fd not in extra_pass_fds:
                os.close(cwd_fd)

        run_kwargs["preexec_fn"] = _chdir_fd
    if pass_fds:
        run_kwargs["pass_fds"] = tuple(pass_fds)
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


def _fd_dir_path(fd: int) -> Path | None:
    for prefix in ("/proc/self/fd", "/dev/fd"):
        candidate = Path(f"{prefix}/{fd}")
        if candidate.is_dir():
            return candidate
    return None


_C_UNESCAPE_MAP: dict[bytes, bytes] = {
    b"a": b"\a",
    b"b": b"\b",
    b"f": b"\f",
    b"n": b"\n",
    b"r": b"\r",
    b"t": b"\t",
    b"v": b"\v",
    b"\\": b"\\",
    b'"': b'"',
}

_C_ESCAPE_MAP: dict[int, bytes] = {
    ord("\a"): b"\\a",
    ord("\b"): b"\\b",
    ord("\f"): b"\\f",
    ord("\n"): b"\\n",
    ord("\r"): b"\\r",
    ord("\t"): b"\\t",
    ord("\v"): b"\\v",
    ord("\\"): b"\\\\",
    ord('"'): b'\\"',
}


def _parse_git_alt_odb_entries(raw: bytes, sep: bytes) -> list[bytes]:
    entries: list[bytes] = []
    i = 0
    n = len(raw)
    while i < n:
        if raw[i : i + 1] == b'"':
            i += 1
            buf = bytearray()
            closed = False
            while i < n:
                ch = raw[i : i + 1]
                if ch == b'"':
                    i += 1
                    closed = True
                    break
                if ch == b"\\":
                    i += 1
                    if i >= n:
                        raise ValueError("unterminated escape in GIT_ALTERNATE_OBJECT_DIRECTORIES")
                    esc = raw[i : i + 1]
                    if esc in _C_UNESCAPE_MAP:
                        buf.extend(_C_UNESCAPE_MAP[esc])
                        i += 1
                    elif i + 3 <= n and all(0x30 <= b <= 0x37 for b in raw[i : i + 3]):
                        val = int(raw[i : i + 3], 8)
                        if val > 255:
                            raise ValueError("octal escape out of range in GIT_ALTERNATE_OBJECT_DIRECTORIES")
                        buf.append(val)
                        i += 3
                    else:
                        raise ValueError("invalid escape in GIT_ALTERNATE_OBJECT_DIRECTORIES")
                else:
                    buf.append(raw[i])
                    i += 1
            if not closed:
                raise ValueError("unterminated quote in GIT_ALTERNATE_OBJECT_DIRECTORIES")
            if i < n:
                if raw[i : i + 1] != sep:
                    raise ValueError(
                        "unexpected characters after quoted entry in GIT_ALTERNATE_OBJECT_DIRECTORIES"
                    )
                i += 1
            entries.append(bytes(buf))
        else:
            next_sep = raw.find(sep, i)
            if next_sep == -1:
                entries.append(raw[i:])
                break
            entries.append(raw[i:next_sep])
            i = next_sep + 1
    return entries


def _quote_git_alt_odb_entry(entry: bytes, sep: bytes) -> bytes:
    needs_quote = (
        entry.startswith(b'"')
        or sep in entry
        or any(b < 0x20 or b == 0x7F or b in (ord('"'), ord("\\")) for b in entry)
    )
    if not needs_quote:
        return entry
    out = bytearray(b'"')
    for b in entry:
        if b in _C_ESCAPE_MAP:
            out.extend(_C_ESCAPE_MAP[b])
        elif b < 0x20 or b == 0x7F:
            out.extend(f"\\{b:03o}".encode("ascii"))
        else:
            out.append(b)
    out.append(ord('"'))
    return bytes(out)


def _rebase_git_alt_odb(raw_value: str, base_dir: Path) -> str:
    sep = os.pathsep.encode("ascii")
    entries = _parse_git_alt_odb_entries(os.fsencode(raw_value), sep)
    rebased: list[bytes] = []
    for entry in entries:
        if not entry:
            continue
        entry_path = Path(os.fsdecode(entry))
        if not entry_path.is_absolute():
            entry = os.fsencode(base_dir / entry_path)
        rebased.append(_quote_git_alt_odb_entry(entry, sep))
    return os.fsdecode(sep.join(rebased))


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
    git_dir_fd: int | None = None
    git_dir_id: tuple[int, int] | None = None
    git_dir_path: Path | None = None
    toplevel_err: str | None = None
    root_binding_err: str | None = None
    env_work_tree = os.environ.get("GIT_WORK_TREE")
    env_wt_fd: int | None = None
    env_wt_id: tuple[int, int] | None = None

    try:
        initial_id = _fd_identity(initial_fd)
        if env_work_tree is not None:
            wt_path_init = Path(env_work_tree)
            wt_dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
            try:
                if wt_path_init.is_absolute():
                    env_wt_fd = os.open(wt_path_init, wt_dir_flags)
                else:
                    env_wt_fd = os.open(wt_path_init, wt_dir_flags, dir_fd=initial_fd)
                env_wt_id = _fd_identity(env_wt_fd)
            except OSError as exc:
                root_binding_err = (
                    f"failed to open GIT_WORK_TREE {_json_safe(os.fsencode(wt_path_init))}: {exc}"
                )

        raw_toplevel = b""
        raw_git_dir = b""
        toplevel, toplevel_err = _run_git(
            repo,
            ["rev-parse", "--show-toplevel", "--absolute-git-dir"],
            cwd_fd=initial_fd,
        )
        if toplevel_err is None and toplevel is not None:
            rev_body = _strip_git_line_ending(toplevel.stdout)
            rev_parts = rev_body.split(b"\n")
            if len(rev_parts) == 2 and rev_parts[0] and rev_parts[1]:
                raw_toplevel, raw_git_dir = rev_parts[0], rev_parts[1]
            else:
                # Embedded newline in path (e.g. `repo\n`): query toplevel alone to find the exact
                # split point in `rev_body`, preserving `raw_git_dir` from the initial discovery.
                solo_top, toplevel_err = _run_git(
                    repo,
                    ["rev-parse", "--show-toplevel"],
                    cwd_fd=initial_fd,
                )
                if toplevel_err is None and solo_top is not None:
                    raw_toplevel = _strip_git_line_ending(solo_top.stdout)
                    prefix = raw_toplevel + b"\n"
                    if not raw_toplevel or not rev_body.startswith(prefix):
                        root_binding_err = (
                            f"worktree root changed during inspection: "
                            f"{_json_safe(raw_toplevel)}"
                        )
                    else:
                        raw_git_dir = rev_body[len(prefix) :]

        if toplevel_err is None:
            if not raw_toplevel:
                toplevel_err = "git rev-parse --show-toplevel returned empty path"
            else:
                candidate = Path(os.fsdecode(raw_toplevel))
                if not candidate.is_absolute():
                    toplevel_err = (
                        f"git rev-parse --show-toplevel returned non-absolute path: "
                        f"{_json_safe(raw_toplevel)}"
                    )
                elif root_binding_err is None:
                    scan_root = candidate
                    opened_fd, open_err = _open_scan_root(candidate)
                    if open_err is not None or opened_fd is None:
                        root_binding_err = open_err or "failed to open worktree root"
                    else:
                        opened_id = _fd_identity(opened_fd)
                        if env_work_tree is not None:
                            identity_ok = env_wt_id is not None and opened_id == env_wt_id
                        elif candidate == repo:
                            identity_ok = opened_id == initial_id
                        elif repo.is_relative_to(candidate):
                            identity_ok = _subdir_matches_identity(
                                opened_fd, repo.relative_to(candidate), initial_id
                            )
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
        extra_pass_fds: tuple[int, ...] = ()
        if root_fd is not None and root_binding_err is None:
            needs_root_rebind = env_work_tree is not None or repo != scan_root
            if needs_root_rebind and not hasattr(os, "fchdir"):
                root_binding_err = (
                    "cannot bind worktree to retained directory descriptor on this platform"
                )
            elif hasattr(os, "fchdir"):
                if not raw_git_dir:
                    root_binding_err = "git rev-parse --absolute-git-dir returned empty path"
                else:
                    gd_candidate = Path(os.fsdecode(raw_git_dir))
                    if not gd_candidate.is_absolute():
                        root_binding_err = (
                            f"git rev-parse --absolute-git-dir returned non-absolute path: "
                            f"{_json_safe(raw_git_dir)}"
                        )
                    else:
                        opened_gd_fd, gd_open_err = _open_scan_root(gd_candidate)
                        if gd_open_err is not None or opened_gd_fd is None:
                            root_binding_err = gd_open_err or "failed to open git directory"
                        else:
                            git_dir_fd = opened_gd_fd
                            git_dir_id = _fd_identity(git_dir_fd)
                            git_dir_path = gd_candidate

                if root_binding_err is None and git_dir_fd is not None and git_dir_path is not None:
                    gd_fd_path = _fd_dir_path(git_dir_fd)
                    init_fd_path = _fd_dir_path(initial_fd)
                    if gd_fd_path is None or init_fd_path is None:
                        root_binding_err = (
                            "cannot bind git metadata to retained file descriptors on this platform"
                        )
                    else:
                        pinned_env = dict(os.environ)
                        pinned_env["GIT_DIR"] = os.fsdecode(gd_fd_path)
                        pinned_env["GIT_WORK_TREE"] = "."
                        pass_fd_list: list[int] = [git_dir_fd]
                        uses_initial_fd = False
                        for env_var in ("GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"):
                            val = pinned_env.get(env_var)
                            if val and not Path(val).is_absolute():
                                pinned_env[env_var] = os.fsdecode(init_fd_path / val)
                                uses_initial_fd = True
                        alt_objs = pinned_env.get("GIT_ALTERNATE_OBJECT_DIRECTORIES")
                        if alt_objs:
                            try:
                                pinned_env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = _rebase_git_alt_odb(
                                    alt_objs, init_fd_path
                                )
                                uses_initial_fd = True
                            except ValueError as exc:
                                root_binding_err = str(exc)
                        if root_binding_err is None:
                            if uses_initial_fd and initial_fd not in pass_fd_list:
                                pass_fd_list.append(initial_fd)
                            extra_pass_fds = tuple(pass_fd_list)
                            git_cwd_fd = root_fd

        status, status_err = _run_git(
            repo,
            ["status", "--porcelain=v1", "-z", "--untracked-files=all"],
            cwd_fd=git_cwd_fd,
            env=pinned_env,
            extra_pass_fds=extra_pass_fds,
        )
        branches, branches_err = _run_git(
            repo,
            ["branch", "--no-column", "--format=%(refname:short)"],
            cwd_fd=git_cwd_fd,
            env=pinned_env,
            extra_pass_fds=extra_pass_fds,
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
                if git_dir_path is not None and git_dir_id is not None:
                    verify_gd_fd, verify_gd_err = _open_scan_root(git_dir_path)
                    if verify_gd_err is not None or verify_gd_fd is None:
                        errors.append(
                            verify_gd_err or "git directory became inaccessible during inspection"
                        )
                    else:
                        try:
                            if _fd_identity(verify_gd_fd) != git_dir_id:
                                errors.append(
                                    f"git directory changed during inspection: "
                                    f"{_json_safe(os.fsencode(git_dir_path))}"
                                )
                        finally:
                            os.close(verify_gd_fd)
                for rel_raw in scan_targets:
                    hit, scan_err = _scan_file_for_secret(root_fd, rel_raw)
                    if scan_err is not None:
                        errors.append(scan_err)
                    elif hit:
                        secret_hits.append(_json_safe(rel_raw))
            else:
                errors.append(toplevel_err or "failed to open worktree root")
    finally:
        if git_dir_fd is not None:
            os.close(git_dir_fd)
        if root_fd is not None:
            os.close(root_fd)
        if env_wt_fd is not None:
            os.close(env_wt_fd)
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
