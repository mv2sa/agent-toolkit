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
import tempfile
from collections.abc import Mapping
from pathlib import Path

SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{20,}|gh[pou]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+ PRIVATE KEY-----)"
)
HEX_OID_RE = re.compile(rb"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")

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


def _json_safe(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _strip_git_line_ending(raw: bytes) -> bytes:
    if os.name == "nt" and raw.endswith(b"\r\n"):
        return raw[:-2]
    if raw.endswith(b"\n"):
        return raw[:-1]
    return raw


def _strip_gitfile_line_ending(raw: bytes) -> bytes:
    if raw.endswith(b"\r\n"):
        return raw[:-2]
    if raw.endswith(b"\n"):
        return raw[:-1]
    return raw


def _parse_git_bool(raw: str) -> tuple[bool, bool]:
    """Parse a Git boolean value matching `parse.c` (`git_parse_maybe_bool`).

    Accepts keywords (`true`/`yes`/`on`, `""`/`false`/`no`/`off`) and C-style integer literals
    (decimal, `0x` hex, leading-zero octal such as `01`/`00`, optional leading `+/-`, and
    optional `k`/`m`/`g` unit suffix). Rejects Python-only forms (`0o`, `0b`, `_`) and invalid
    octals (`08`).
    """
    val = raw.strip().lower()
    if val in {"true", "yes", "on"}:
        return True, True
    if val in {"", "false", "no", "off"}:
        return False, True

    body = val
    if body[0] in {"+", "-"}:
        body = body[1:]
    if not body:
        return False, False
    if body[-1] in {"k", "m", "g"}:
        body = body[:-1]
    if not body or "_" in body:
        return False, False

    if body.startswith("0x"):
        digits = body[2:]
        if not digits or not all(ch in "0123456789abcdef" for ch in digits):
            return False, False
        num = int(digits, 16)
    elif len(body) > 1 and body[0] == "0":
        if not all(ch in "01234567" for ch in body):
            return False, False
        num = int(body, 8)
    else:
        if not body.isascii() or not body.isdigit():
            return False, False
        num = int(body, 10)
    return num != 0, True


def _git_env_bool(raw: str | None) -> bool:
    if raw is None:
        return False
    val, valid = _parse_git_bool(raw)
    return val if valid else False


def _fd_dir_path(fd: int) -> Path | None:
    # Verify actual directory traversal (`/.`) so macOS `/dev/fd` (which stats as a dir
    # but fails ENOTDIR on subpath lookup) is never misidentified as traversable.
    for prefix in ("/proc/self/fd", "/dev/fd"):
        candidate = Path(f"{prefix}/{fd}")
        if os.path.isdir(f"{prefix}/{fd}/."):
            return candidate
    return None


def _fd_file_path(fd: int) -> Path | None:
    # Use `/proc/self/fd` only: opening it yields an independent open file description
    # with its own file offset, unlike BSD/macOS `/dev/fd`.
    candidate = Path(f"/proc/self/fd/{fd}")
    if candidate.is_file():
        return candidate
    return None


def _resolve_git_executable(env: Mapping[str, str] | None) -> tuple[str | None, str | None]:
    search_path = (env if env is not None else os.environ).get("PATH")
    found = shutil.which("git", path=search_path)
    if found is None:
        return None, "git executable not found"
    # Make relative PATH entries absolute in the parent without dereferencing
    # versioned symlinks such as `git -> git-2.53.0`.
    try:
        return os.path.abspath(found), None
    except OSError as exc:
        return None, str(exc)


def _run_git(
    repo: Path,
    args: list[str],
    *,
    cwd_fd: int | None = None,
    env: Mapping[str, str] | None = None,
    extra_pass_fds: tuple[int, ...] = (),
) -> tuple[subprocess.CompletedProcess[bytes] | None, str | None]:
    git_exe, exe_err = _resolve_git_executable(env)
    if git_exe is None:
        return None, f"git {args[0]} failed to execute: {exe_err or 'git executable not found'}"
    use_fd = cwd_fd is not None and hasattr(os, "fchdir")
    base_flags = ["-c", "core.fsmonitor=false", "--no-optional-locks"]
    if use_fd:
        cmd = [git_exe, *base_flags, *args]
    else:
        cmd = [git_exe, *base_flags, "-C", os.fsdecode(repo), *args]
    run_kwargs: dict = {
        "capture_output": True,
        "text": False,
        "check": False,
    }
    if env is not None:
        run_kwargs["env"] = dict(env)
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
                            raise ValueError(
                                "octal escape out of range in GIT_ALTERNATE_OBJECT_DIRECTORIES"
                            )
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
            entry_bytes = bytes(buf)
        else:
            next_sep = raw.find(sep, i)
            if next_sep == -1:
                entry_bytes = raw[i:]
                i = n
            else:
                entry_bytes = raw[i:next_sep]
                i = next_sep + 1
        if b"\x00" in entry_bytes:
            raise ValueError("NUL byte in GIT_ALTERNATE_OBJECT_DIRECTORIES")
        entries.append(entry_bytes)
    return entries


def _open_scan_root(scan_root: Path) -> tuple[int | None, str | None]:
    dir_flag = getattr(os, "O_DIRECTORY", 0)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    dir_flags = os.O_RDONLY | dir_flag
    traverse_base = getattr(os, "O_PATH", os.O_RDONLY) | dir_flag
    root_label = _json_safe(os.fsencode(scan_root))

    if os.name == "nt" or not scan_root.is_absolute():
        try:
            return os.open(scan_root, dir_flags | nofollow), None
        except (OSError, ValueError) as exc:
            return None, f"failed to open worktree root {root_label}: {exc}"

    parts = scan_root.parts[1:]
    if ".." in parts:
        return None, f"failed to open worktree root {root_label}: unexpected '..' component"

    try:
        cur_fd = os.open(scan_root.anchor, traverse_base if parts else dir_flags)
    except (OSError, ValueError) as exc:
        return None, f"failed to open worktree root {root_label}: {exc}"

    try:
        for idx, part in enumerate(parts):
            flags = (dir_flags | nofollow) if idx == len(parts) - 1 else (traverse_base | nofollow)
            next_fd = os.open(part, flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = next_fd
        return cur_fd, None
    except (OSError, ValueError) as exc:
        os.close(cur_fd)
        return None, f"failed to open worktree root {root_label}: {exc}"
    except BaseException:
        os.close(cur_fd)
        raise


def _open_dir_relative(base_fd: int | None, target: Path, label: str) -> tuple[int | None, str | None]:
    raw_target = os.fsencode(target)
    if not raw_target or b"\x00" in raw_target:
        return None, f"invalid {label}: empty or NUL path"
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        if target.is_absolute() or base_fd is None:
            return os.open(target, dir_flags), None
        return os.open(target, dir_flags, dir_fd=base_fd), None
    except (OSError, ValueError) as exc:
        return None, f"failed to open {label} {_json_safe(raw_target)}: {exc}"


def _read_bounded_regular_file(
    dir_fd: int, name: str, max_bytes: int, *, follow_symlinks: bool = False
) -> tuple[bytes | None, str | None]:
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    if not follow_symlinks:
        flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(name, flags, dir_fd=dir_fd)
    except (OSError, ValueError) as exc:
        return None, str(exc)
    try:
        st = os.fstat(fd)
    except OSError as exc:
        os.close(fd)
        return None, str(exc)
    if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
        os.close(fd)
        return None, "not a valid regular file within size limit"
    try:
        fh = os.fdopen(fd, "rb")
    except OSError as exc:
        os.close(fd)
        return None, str(exc)
    except BaseException:
        os.close(fd)
        raise
    try:
        with fh:
            data = fh.read(max_bytes + 1)
    except OSError as exc:
        return None, str(exc)
    if len(data) > max_bytes:
        return None, "file grew past size limit"
    return data, None


def _has_valid_head(gd_fd: int) -> bool:
    try:
        head_st = os.lstat("HEAD", dir_fd=gd_fd)
    except OSError:
        return False
    if stat.S_ISLNK(head_st.st_mode):
        try:
            target = os.readlink("HEAD", dir_fd=gd_fd)
        except OSError:
            return False
        return target.startswith("refs/")
    if not stat.S_ISREG(head_st.st_mode):
        return False
    raw, err = _read_bounded_regular_file(gd_fd, "HEAD", 65_536)
    if err is not None or raw is None:
        return False
    line = raw.strip()
    if line.startswith(b"ref:"):
        return bool(line[4:].strip())
    return bool(HEX_OID_RE.match(line))


def _is_valid_git_dir(gd_fd: int, *, has_obj_dir_override: bool = False) -> bool:
    if not _has_valid_head(gd_fd):
        return False
    has_commondir = False
    try:
        cd_st = os.stat("commondir", dir_fd=gd_fd)
        has_commondir = stat.S_ISREG(cd_st.st_mode)
    except OSError:
        pass
    if has_commondir:
        return True
    has_objects = has_obj_dir_override
    if not has_objects:
        try:
            obj_st = os.stat("objects", dir_fd=gd_fd)
            has_objects = stat.S_ISDIR(obj_st.st_mode)
        except OSError:
            has_objects = False
    if not has_objects:
        return False
    if has_obj_dir_override:
        return True
    for ref_entry in ("refs", "reftable"):
        try:
            if stat.S_ISDIR(os.stat(ref_entry, dir_fd=gd_fd).st_mode):
                return True
        except OSError:
            pass
    return False


def _open_git_dir_entry(
    parent_fd: int,
    name: str,
    *,
    has_obj_dir_override: bool = False,
    allow_missing: bool = False,
    require_valid: bool = True,
) -> tuple[int | None, bool, str | None]:
    """Open a git directory or `.git` gitfile (including symlinks to either) inside `parent_fd`.

    Returns `(gd_fd, opened_as_dir, err)` where `opened_as_dir` is True only when `name` itself
    resolved to a directory (not a regular `.git` gitfile).
    """
    dir_flag = getattr(os, "O_DIRECTORY", 0)
    try:
        st = os.stat(name, dir_fd=parent_fd)
    except FileNotFoundError:
        if allow_missing:
            return None, False, None
        return None, False, f"failed to open {name}: No such file or directory"
    except (OSError, ValueError) as exc:
        return None, False, f"failed to inspect {name}: {exc}"

    if stat.S_ISDIR(st.st_mode):
        try:
            gd_fd = os.open(name, os.O_RDONLY | dir_flag, dir_fd=parent_fd)
        except (OSError, ValueError) as exc:
            return None, False, f"failed to open {name} directory: {exc}"
        try:
            if not require_valid or _is_valid_git_dir(
                gd_fd, has_obj_dir_override=has_obj_dir_override
            ):
                return gd_fd, True, None
        except BaseException:
            os.close(gd_fd)
            raise
        os.close(gd_fd)
        return None, False, None

    if stat.S_ISREG(st.st_mode):
        raw, read_err = _read_bounded_regular_file(parent_fd, name, 65_536, follow_symlinks=True)
        if read_err is not None or raw is None:
            return None, False, f"invalid {name} gitfile: {read_err}"
        stripped = _strip_gitfile_line_ending(raw)
        if not stripped.startswith(b"gitdir: "):
            return None, False, f"invalid {name} gitfile: missing gitdir prefix"
        raw_target = stripped[len(b"gitdir: ") :]
        if not raw_target or b"\x00" in raw_target:
            return None, False, f"invalid {name} gitfile: empty or NUL gitdir target"
        gd_fd, gd_err = _open_dir_relative(parent_fd, Path(os.fsdecode(raw_target)), "gitdir")
        if gd_err is not None or gd_fd is None:
            return None, False, gd_err or f"failed to open gitdir referenced by {name} gitfile"
        try:
            if require_valid and not _is_valid_git_dir(
                gd_fd, has_obj_dir_override=has_obj_dir_override
            ):
                os.close(gd_fd)
                return None, False, f"invalid git directory referenced by {name} gitfile"
            return gd_fd, False, None
        except BaseException:
            os.close(gd_fd)
            raise

    return None, False, f"unsupported {name} entry type"


def _open_explicit_git_dir(
    initial_fd: int, raw_git_dir: str, *, has_obj_dir_override: bool
) -> tuple[int | None, bool, str | None]:
    if not raw_git_dir or "\x00" in raw_git_dir:
        return None, False, "invalid empty or NUL GIT_DIR"
    gd_path = Path(raw_git_dir)
    if _is_invalid_file_path_syntax(raw_git_dir):
        # Trailing slash or `/.` / `/..` forces directory semantics (cannot be a gitfile).
        gd_fd, gd_err = _open_dir_relative(initial_fd, gd_path, "GIT_DIR")
        return gd_fd, gd_fd is not None, gd_err
    if not gd_path.name:
        gd_fd, gd_err = _open_dir_relative(initial_fd, gd_path, "GIT_DIR")
        return gd_fd, gd_fd is not None, gd_err
    if gd_path.is_absolute():
        parent_fd, p_err = _open_dir_relative(None, gd_path.parent, "GIT_DIR parent")
    elif gd_path.parent == Path("."):
        try:
            parent_fd, p_err = os.dup(initial_fd), None
        except OSError as exc:
            return None, False, f"failed to dup initial directory fd: {exc}"
    else:
        parent_fd, p_err = _open_dir_relative(initial_fd, gd_path.parent, "GIT_DIR parent")
    if p_err is not None or parent_fd is None:
        return None, False, p_err or "failed to open GIT_DIR parent"
    try:
        return _open_git_dir_entry(
            parent_fd,
            gd_path.name,
            has_obj_dir_override=has_obj_dir_override,
            allow_missing=False,
            require_valid=False,
        )
    finally:
        os.close(parent_fd)


def _parse_git_bool_strict(raw: bytes) -> tuple[bool, bool]:
    """Parse a Git config boolean; returns `(value, is_valid)`."""
    return _parse_git_bool(_json_safe(raw))


def _is_fd_descendant(
    target_fd: int, ancestor_id: tuple[int, int], *, allow_self: bool = False
) -> bool:
    dir_flag = getattr(os, "O_DIRECTORY", 0)
    try:
        cur_fd = os.dup(target_fd)
    except OSError:
        return False
    first = True
    try:
        while True:
            try:
                st = os.fstat(cur_fd)
            except OSError:
                return False
            cur_id = (st.st_dev, st.st_ino)
            if (allow_self or not first) and cur_id == ancestor_id:
                return True
            first = False
            try:
                parent_fd = os.open("..", os.O_RDONLY | dir_flag, dir_fd=cur_fd)
            except OSError:
                return False
            try:
                parent_st = os.fstat(parent_fd)
            except OSError:
                os.close(parent_fd)
                return False
            except BaseException:
                os.close(parent_fd)
                raise
            if (parent_st.st_dev, parent_st.st_ino) == cur_id:
                os.close(parent_fd)
                return False
            os.close(cur_fd)
            cur_fd = parent_fd
    finally:
        os.close(cur_fd)


def _query_safe_directories(
    repo: Path, env: Mapping[str, str]
) -> tuple[list[bytes] | None, str | None]:
    """Query trusted (non-repository) `safe.directory` entries via system, global, and env config."""
    safe_env: dict[str, str] = {}
    for k, v in env.items():
        if (
            not k.startswith("GIT_")
            or k
            in {
                "GIT_CONFIG_NOSYSTEM",
                "GIT_CONFIG_SYSTEM",
                "GIT_CONFIG_GLOBAL",
                "GIT_CONFIG_PARAMETERS",
                "GIT_CONFIG_COUNT",
            }
            or k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
        ):
            safe_env[k] = v
    for cfg_var in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"):
        val = safe_env.get(cfg_var)
        if val and not os.path.isabs(val):
            safe_env[cfg_var] = os.path.join(os.fsdecode(repo), val)

    try:
        with tempfile.TemporaryDirectory(prefix="delivery-safe-dir-") as empty_dir:
            safe_env["GIT_CEILING_DIRECTORIES"] = os.path.dirname(empty_dir) or os.sep
            safe_env["GIT_DISCOVERY_ACROSS_FILESYSTEM"] = "0"
            dir_flag = getattr(os, "O_DIRECTORY", 0)
            empty_fd = os.open(empty_dir, os.O_RDONLY | dir_flag)
            try:
                proc, err = _run_git(
                    Path(empty_dir),
                    ["config", "--path", "--includes", "-z", "--get-all", "safe.directory"],
                    cwd_fd=empty_fd,
                    env=safe_env,
                )
            finally:
                os.close(empty_fd)
    except OSError as exc:
        return None, f"failed to query safe.directory: {exc}"

    if proc is not None and proc.returncode == 1:
        return [], None
    if err is not None or proc is None:
        return None, err or "git config safe.directory failed"

    entries = proc.stdout.split(b"\0")
    if entries and entries[-1] == b"":
        entries.pop()
    effective: list[bytes] = []
    for entry in entries:
        if entry == b"":
            effective.clear()
        else:
            effective.append(entry)
    return effective, None


def _matches_safe_directory(target_fd: int, entries: list[bytes]) -> bool:
    try:
        target_st = os.fstat(target_fd)
    except OSError:
        return False
    target_id = (target_st.st_dev, target_st.st_ino)

    for entry in entries:
        if entry == b"*":
            return True
        if b"\x00" in entry:
            continue
        raw = os.fsdecode(entry)
        is_prefix = False
        allow_self = False
        if raw == "/*":
            base = "/"
            is_prefix = True
            allow_self = True
        elif raw.endswith("/*"):
            base = raw[:-2].rstrip("/") or "/"
            is_prefix = True
        else:
            base = raw.rstrip("/") or "/"
        if not os.path.isabs(base):
            continue
        try:
            st = os.stat(base)
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode):
            continue
        entry_id = (st.st_dev, st.st_ino)
        if is_prefix:
            if _is_fd_descendant(target_fd, entry_id, allow_self=allow_self):
                return True
        elif target_id == entry_id:
            return True
    return False


def _ensure_safe_ownership(
    repo: Path,
    match_fds: tuple[int, ...],
    checked_fds: tuple[int, ...],
    extra_uids: tuple[int, ...],
    env: Mapping[str, str],
) -> str | None:
    """Enforce Git's repository ownership / `safe.directory` policy before setting `GIT_DIR`."""
    if not hasattr(os, "geteuid"):
        return None
    allowed_uids = {os.geteuid()}
    if 0 in allowed_uids:
        sudo_uid = env.get("SUDO_UID")
        if sudo_uid and sudo_uid.isascii() and sudo_uid.isdigit():
            allowed_uids.add(int(sudo_uid))

    uids: list[int] = list(extra_uids)
    for fd in checked_fds:
        try:
            uids.append(os.fstat(fd).st_uid)
        except OSError as exc:
            return f"failed to inspect repository ownership: {exc}"

    if all(uid in allowed_uids for uid in uids):
        return None

    safe_entries, safe_err = _query_safe_directories(repo, env)
    if safe_err is not None or safe_entries is None:
        return safe_err or "failed to verify safe.directory for dubious repository ownership"
    for match_fd in match_fds:
        if _matches_safe_directory(match_fd, safe_entries):
            return None
    return "detected dubious ownership in repository (add trusted path to safe.directory)"


def _open_common_dir_for_fd(
    initial_fd: int,
    gd_fd: int,
    gd_rel_from_init: Path | None,
    env: Mapping[str, str],
) -> tuple[int | None, bool, bool, str | None]:
    """Return `(common_fd, owns_common_fd, has_separate_common, err)` for `gd_fd`."""
    env_common = env.get("GIT_COMMON_DIR")
    if env_common:
        sub = _anchor_rel_path_to_git_dir(Path(env_common), gd_rel_from_init)
        if sub is not None:
            if sub == Path("."):
                try:
                    return os.dup(gd_fd), True, True, None
                except OSError as exc:
                    return None, False, True, f"failed to dup git dir fd: {exc}"
            cd_fd, cd_err = _open_dir_relative(gd_fd, sub, "GIT_COMMON_DIR")
        else:
            cd_fd, cd_err = _open_dir_relative(initial_fd, Path(env_common), "GIT_COMMON_DIR")
        if cd_err is not None or cd_fd is None:
            return None, False, True, cd_err or "failed to open GIT_COMMON_DIR"
        return cd_fd, True, True, None

    raw_cd, cd_read_err = _read_bounded_regular_file(
        gd_fd, "commondir", 65_536, follow_symlinks=True
    )
    if cd_read_err is None and raw_cd is not None:
        rel_cd = _strip_gitfile_line_ending(raw_cd)
        if rel_cd and b"\x00" not in rel_cd:
            cd_fd, cd_open_err = _open_dir_relative(
                gd_fd, Path(os.fsdecode(rel_cd)), "commondir"
            )
            if cd_open_err is not None or cd_fd is None:
                return None, False, True, cd_open_err or "failed to open worktree commondir"
            return cd_fd, True, True, None
    return gd_fd, False, False, None


def _read_config_file_keys(
    repo: Path,
    initial_fd: int,
    dir_fd: int,
    filename: str,
    pattern: str,
    clean_env: Mapping[str, str],
) -> tuple[list[tuple[bytes, bytes, bool]] | None, str | None]:
    """Read matching `(key_lower, val, has_val)` entries from `dir_fd/filename` via pinned `--file`.

    Returns `(None, None)` when the config file does not exist (matching native Git).
    """
    nonblock = getattr(os, "O_NONBLOCK", 0)
    try:
        cfg_fd = os.open(filename, os.O_RDONLY | nonblock, dir_fd=dir_fd)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as exc:
        return None, f"failed to open {filename}: {exc}"

    try:
        try:
            st = os.fstat(cfg_fd)
        except OSError as exc:
            return None, f"failed to stat {filename}: {exc}"
        if not stat.S_ISREG(st.st_mode):
            return None, f"git {filename} is not a regular file"
        cfg_fd_path = _fd_file_path(cfg_fd)
        if cfg_fd_path is None:
            return None, f"cannot bind git {filename} to retained descriptor"
        proc, err = _run_git(
            repo,
            [
                "config",
                "--file",
                os.fsdecode(cfg_fd_path),
                "--no-includes",
                "-z",
                "--get-regexp",
                pattern,
            ],
            cwd_fd=initial_fd,
            env=clean_env,
            extra_pass_fds=(cfg_fd,),
        )
    finally:
        os.close(cfg_fd)

    if proc is not None and proc.returncode == 1:
        return [], None
    if err is not None or proc is None:
        return None, err or f"git config failed for {filename}"

    entries: list[tuple[bytes, bytes, bool]] = []
    for rec in proc.stdout.split(b"\0"):
        if not rec:
            continue
        if b"\n" in rec:
            key, val = rec.split(b"\n", 1)
            entries.append((key.lower(), val, True))
        else:
            entries.append((rec.lower(), b"", False))
    return entries, None


def _query_effective_core_config(
    repo: Path,
    initial_fd: int,
    gd_fd: int,
    common_fd: int,
    has_separate_common: bool,
    env: Mapping[str, str],
) -> tuple[bytes | None, bool, str | None]:
    """Query repository/worktree `core.worktree` and `core.bare` from pinned config descriptors.

    Uses `git config --file <fd-path> --no-includes -z --get-regexp` (Git 2.15+ compatible)
    with all `GIT_*` env vars stripped so `GIT_CONFIG`, `GIT_OBJECT_DIRECTORY`, includes, and
    global/env configs cannot alter repository-format bootstrap. Operates solely on the
    caller-retained `gd_fd` and `common_fd` (never reopens `commondir` / `GIT_COMMON_DIR`).
    """
    clean_env = {k: v for k, v in env.items() if not k.startswith("GIT_")}
    shared_entries, err = _read_config_file_keys(
        repo,
        initial_fd,
        common_fd,
        "config",
        r"^(core\.(worktree|bare)|extensions\.worktreeconfig)$",
        clean_env,
    )
    if err is not None:
        return None, False, err

    core_worktree: bytes | None = None
    is_bare = False
    worktree_config_enabled = False
    for key, val, has_val in shared_entries or ():
        if key == b"core.worktree":
            if not has_val:
                return None, False, "invalid boolean core.worktree"
            core_worktree = val
        elif key == b"core.bare":
            if not has_val:
                is_bare = True
            else:
                parsed_bare, valid = _parse_git_bool_strict(val)
                if not valid:
                    return None, False, f"invalid core.bare value: {_json_safe(val)}"
                is_bare = parsed_bare
        elif key == b"extensions.worktreeconfig":
            if not has_val:
                worktree_config_enabled = True
            else:
                parsed_wtc, valid = _parse_git_bool_strict(val)
                if not valid:
                    return (
                        None,
                        False,
                        f"invalid extensions.worktreeconfig value: {_json_safe(val)}",
                    )
                worktree_config_enabled = parsed_wtc

    if has_separate_common and not worktree_config_enabled:
        core_worktree = None

    if worktree_config_enabled:
        wt_entries, wt_err = _read_config_file_keys(
            repo,
            initial_fd,
            gd_fd,
            "config.worktree",
            r"^core\.(worktree|bare)$",
            clean_env,
        )
        if wt_err is not None:
            return None, False, wt_err
        for key, val, has_val in wt_entries or ():
            if key == b"core.worktree":
                if not has_val:
                    return None, False, "invalid boolean core.worktree"
                core_worktree = val
            elif key == b"core.bare":
                if not has_val:
                    is_bare = True
                else:
                    parsed_bare, valid = _parse_git_bool_strict(val)
                    if not valid:
                        return None, False, f"invalid core.bare value: {_json_safe(val)}"
                    is_bare = parsed_bare

    return core_worktree, is_bare, None


def _collect_ceiling_ids(raw_ceilings: str | None) -> set[tuple[int, int]]:
    ids: set[tuple[int, int]] = set()
    if not raw_ceilings:
        return ids
    for entry in raw_ceilings.split(os.pathsep):
        if not entry:
            continue
        p = Path(entry)
        if not p.is_absolute():
            continue
        try:
            st = os.stat(p)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode):
            ids.add((st.st_dev, st.st_ino))
    return ids


def _discover_repo_descriptors(
    repo: Path, initial_fd: int, env: Mapping[str, str]
) -> tuple[int | None, int | None, int | None, bool, Path | None, Path | None, str | None]:
    """Discover and retain `(root_fd, git_dir_fd, common_dir_fd, set_work_tree_dot, gd_rel_from_root, gd_rel_from_init, err)`."""
    env_git_dir = env.get("GIT_DIR")
    env_work_tree = env.get("GIT_WORK_TREE")
    env_common_dir = env.get("GIT_COMMON_DIR")
    env_obj_dir = env.get("GIT_OBJECT_DIRECTORY")
    has_obj_override = bool(env_obj_dir or env_common_dir)

    if env_git_dir == "":
        return None, None, None, False, None, None, "invalid empty GIT_DIR"
    if env_work_tree == "":
        return None, None, None, False, None, None, "invalid empty GIT_WORK_TREE"
    if env_common_dir == "":
        return None, None, None, False, None, None, "invalid empty GIT_COMMON_DIR"
    if env_obj_dir == "":
        return None, None, None, False, None, None, "invalid empty GIT_OBJECT_DIRECTORY"

    if env_git_dir is not None:
        gd_fd, opened_as_dir, gd_err = _open_explicit_git_dir(
            initial_fd, env_git_dir, has_obj_dir_override=has_obj_override
        )
        if gd_err is not None or gd_fd is None:
            return None, None, None, False, None, None, gd_err or "failed to open GIT_DIR"
        gd_rel_init = (
            Path(env_git_dir)
            if opened_as_dir and not Path(env_git_dir).is_absolute()
            else None
        )
        common_fd, owns_common_fd, has_separate_common, common_err = _open_common_dir_for_fd(
            initial_fd, gd_fd, gd_rel_init, env
        )
        if common_err is not None or common_fd is None:
            os.close(gd_fd)
            return None, None, None, False, None, None, common_err or "failed to open common dir"
        retained_common = common_fd if owns_common_fd else None

        def _close_explicit_fds() -> None:
            if retained_common is not None:
                os.close(retained_common)
            os.close(gd_fd)

        if env_work_tree is not None:
            wt_fd, wt_err = _open_dir_relative(initial_fd, Path(env_work_tree), "GIT_WORK_TREE")
            if wt_err is not None or wt_fd is None:
                _close_explicit_fds()
                return None, None, None, False, None, None, wt_err or "failed to open GIT_WORK_TREE"
            return wt_fd, gd_fd, retained_common, True, None, gd_rel_init, None

        # GIT_DIR set without GIT_WORK_TREE: honor effective `core.worktree` and `core.bare`.
        effective_cw, is_bare, cfg_err = _query_effective_core_config(
            repo, initial_fd, gd_fd, common_fd, has_separate_common, env
        )
        if cfg_err is not None:
            _close_explicit_fds()
            return None, None, None, False, None, None, cfg_err
        if is_bare and effective_cw is not None:
            _close_explicit_fds()
            return None, None, None, False, None, None, "core.bare and core.worktree cannot both be set"
        if effective_cw is not None:
            if not effective_cw:
                _close_explicit_fds()
                return None, None, None, False, None, None, "invalid empty core.worktree"
            wt_fd, wt_err = _open_dir_relative(
                gd_fd, Path(os.fsdecode(effective_cw)), "core.worktree"
            )
            if wt_err is not None or wt_fd is None:
                _close_explicit_fds()
                return None, None, None, False, None, None, wt_err or "failed to open core.worktree"
            return wt_fd, gd_fd, retained_common, True, None, gd_rel_init, None
        if is_bare and not has_separate_common:
            _close_explicit_fds()
            return (
                None,
                None,
                None,
                False,
                None,
                None,
                "git status requires a work tree (core.bare is true)",
            )
        try:
            dup_fd = os.dup(initial_fd)
        except OSError as exc:
            _close_explicit_fds()
            return None, None, None, False, None, None, f"failed to dup initial fd: {exc}"
        if is_bare:
            return dup_fd, gd_fd, retained_common, False, None, gd_rel_init, None
        return dup_fd, gd_fd, retained_common, True, gd_rel_init, gd_rel_init, None

    dir_flag = getattr(os, "O_DIRECTORY", 0)
    ceiling_ids = _collect_ceiling_ids(env.get("GIT_CEILING_DIRECTORIES"))
    allow_cross_fs = _git_env_bool(env.get("GIT_DISCOVERY_ACROSS_FILESYSTEM"))
    try:
        cur_fd = os.dup(initial_fd)
    except OSError as exc:
        return None, None, None, False, None, None, f"failed to dup initial fd: {exc}"

    at_initial = True
    try:
        while True:
            gd_fd, opened_as_dir, gd_err = _open_git_dir_entry(
                cur_fd,
                ".git",
                has_obj_dir_override=has_obj_override,
                allow_missing=True,
                require_valid=True,
            )
            if gd_err is not None:
                os.close(cur_fd)
                return None, None, None, False, None, None, gd_err
            if gd_fd is not None:
                gd_init_anchor = Path(".git") if (at_initial and opened_as_dir) else None

                # Enforce repository ownership / `safe.directory` BEFORE reading repo config or
                # setting `GIT_DIR` (which otherwise bypasses Git's `safe.directory` guard).
                # Retain the validated `common_fd` across config inspection and Git binding.
                dotgit_uids: list[int] = []
                try:
                    dotgit_uids.append(os.lstat(".git", dir_fd=cur_fd).st_uid)
                    if not opened_as_dir:
                        dotgit_uids.append(os.stat(".git", dir_fd=cur_fd).st_uid)
                except OSError as exc:
                    os.close(gd_fd)
                    os.close(cur_fd)
                    return None, None, None, False, None, None, f"failed to stat .git entry: {exc}"
                common_fd, owns_common_fd, has_separate_common, common_err = (
                    _open_common_dir_for_fd(initial_fd, gd_fd, gd_init_anchor, env)
                )
                if common_err is not None or common_fd is None:
                    os.close(gd_fd)
                    os.close(cur_fd)
                    return (
                        None,
                        None,
                        None,
                        False,
                        None,
                        None,
                        common_err or "failed to open common dir",
                    )
                retained_common = common_fd if owns_common_fd else None

                def _close_auto_fds(close_cur: bool = True) -> None:
                    if retained_common is not None:
                        os.close(retained_common)
                    os.close(gd_fd)
                    if close_cur:
                        os.close(cur_fd)

                checked_fds = (
                    (cur_fd, gd_fd)
                    if retained_common is None
                    else (cur_fd, gd_fd, retained_common)
                )
                own_err = _ensure_safe_ownership(
                    repo, (cur_fd,), checked_fds, tuple(dotgit_uids), env
                )
                if own_err is not None:
                    _close_auto_fds()
                    return None, None, None, False, None, None, own_err

                if env_work_tree is not None:
                    wt_fd, wt_err = _open_dir_relative(
                        initial_fd, Path(env_work_tree), "GIT_WORK_TREE"
                    )
                    os.close(cur_fd)
                    if wt_err is not None or wt_fd is None:
                        _close_auto_fds(close_cur=False)
                        return (
                            None,
                            None,
                            None,
                            False,
                            None,
                            None,
                            wt_err or "failed to open GIT_WORK_TREE",
                        )
                    wt_own_err = _ensure_safe_ownership(repo, (wt_fd,), (wt_fd,), (), env)
                    if wt_own_err is not None:
                        os.close(wt_fd)
                        _close_auto_fds(close_cur=False)
                        return None, None, None, False, None, None, wt_own_err
                    return wt_fd, gd_fd, retained_common, True, None, gd_init_anchor, None

                # Honor effective `core.worktree` and `core.bare` across the retained repository
                # config descriptors (matching Git's setup.c bootstrap).
                effective_cw, is_bare, cfg_err = _query_effective_core_config(
                    repo, initial_fd, gd_fd, common_fd, has_separate_common, env
                )
                if cfg_err is not None:
                    _close_auto_fds()
                    return None, None, None, False, None, None, cfg_err
                if is_bare and effective_cw is not None:
                    _close_auto_fds()
                    return (
                        None,
                        None,
                        None,
                        False,
                        None,
                        None,
                        "core.bare and core.worktree cannot both be set",
                    )
                if effective_cw is not None:
                    if not effective_cw:
                        _close_auto_fds()
                        return None, None, None, False, None, None, "invalid empty core.worktree"
                    wt_fd, wt_err = _open_dir_relative(
                        gd_fd, Path(os.fsdecode(effective_cw)), "core.worktree"
                    )
                    os.close(cur_fd)
                    if wt_err is not None or wt_fd is None:
                        _close_auto_fds(close_cur=False)
                        return (
                            None,
                            None,
                            None,
                            False,
                            None,
                            None,
                            wt_err or "failed to open core.worktree",
                        )
                    wt_own_err = _ensure_safe_ownership(repo, (wt_fd,), (wt_fd,), (), env)
                    if wt_own_err is not None:
                        os.close(wt_fd)
                        _close_auto_fds(close_cur=False)
                        return None, None, None, False, None, None, wt_own_err
                    return wt_fd, gd_fd, retained_common, True, None, gd_init_anchor, None
                if is_bare:
                    if not has_separate_common:
                        _close_auto_fds()
                        return (
                            None,
                            None,
                            None,
                            False,
                            None,
                            None,
                            "git status requires a work tree (core.bare is true)",
                        )
                    return cur_fd, gd_fd, retained_common, False, None, gd_init_anchor, None

                gd_root_anchor = Path(".git") if opened_as_dir else None
                return cur_fd, gd_fd, retained_common, True, gd_root_anchor, gd_init_anchor, None

            # Stop walking upward if `cur_fd` itself is a git directory (e.g. `repo/.git` or a
            # nested bare repository): never escape upward into an enclosing worktree.
            if _is_valid_git_dir(cur_fd, has_obj_dir_override=has_obj_override):
                if env_work_tree is not None:
                    common_fd, owns_common_fd, _, common_err = _open_common_dir_for_fd(
                        initial_fd, cur_fd, None, env
                    )
                    if common_err is not None or common_fd is None:
                        os.close(cur_fd)
                        return (
                            None,
                            None,
                            None,
                            False,
                            None,
                            None,
                            common_err or "failed to open common dir",
                        )
                    retained_common = common_fd if owns_common_fd else None
                    wt_fd, wt_err = _open_dir_relative(
                        initial_fd, Path(env_work_tree), "GIT_WORK_TREE"
                    )
                    if wt_err is not None or wt_fd is None:
                        if retained_common is not None:
                            os.close(retained_common)
                        os.close(cur_fd)
                        return (
                            None,
                            None,
                            None,
                            False,
                            None,
                            None,
                            wt_err or "failed to open GIT_WORK_TREE",
                        )
                    checked_git_fds = (
                        (cur_fd,) if retained_common is None else (cur_fd, retained_common)
                    )
                    own_err = _ensure_safe_ownership(repo, (cur_fd,), checked_git_fds, (), env)
                    if own_err is None:
                        own_err = _ensure_safe_ownership(repo, (wt_fd,), (wt_fd,), (), env)
                    if own_err is not None:
                        os.close(wt_fd)
                        if retained_common is not None:
                            os.close(retained_common)
                        os.close(cur_fd)
                        return None, None, None, False, None, None, own_err
                    return wt_fd, cur_fd, retained_common, True, None, None, None
                os.close(cur_fd)
                return None, None, None, False, None, None, None

            cur_st = os.fstat(cur_fd)
            try:
                parent_fd = os.open("..", os.O_RDONLY | dir_flag, dir_fd=cur_fd)
            except OSError:
                os.close(cur_fd)
                return None, None, None, False, None, None, None
            try:
                parent_st = os.fstat(parent_fd)
            except BaseException:
                os.close(parent_fd)
                raise
            parent_id = (parent_st.st_dev, parent_st.st_ino)
            if (
                parent_id == (cur_st.st_dev, cur_st.st_ino)
                or parent_id in ceiling_ids
                or (not allow_cross_fs and parent_st.st_dev != cur_st.st_dev)
            ):
                os.close(parent_fd)
                os.close(cur_fd)
                return None, None, None, False, None, None, None
            os.close(cur_fd)
            cur_fd = parent_fd
            at_initial = False
    except BaseException:
        os.close(cur_fd)
        raise


def _anchor_rel_path_to_git_dir(
    rel_path: Path, git_dir_rel: Path | None
) -> Path | None:
    """If `rel_path` starts with `git_dir_rel` (without collapsing `..`), return remainder under `git_dir_fd`."""
    if git_dir_rel is None or rel_path.is_absolute():
        return None
    rel_parts = rel_path.parts
    gd_parts = git_dir_rel.parts
    if not gd_parts or ".." in rel_parts or ".." in gd_parts:
        return None
    if len(rel_parts) < len(gd_parts) or rel_parts[: len(gd_parts)] != gd_parts:
        return None
    remainder = rel_parts[len(gd_parts) :]
    return Path(*remainder) if remainder else Path(".")


def _is_invalid_file_path_syntax(raw_val: str) -> bool:
    if not raw_val or "\x00" in raw_val:
        return True
    if raw_val.endswith("/") or (os.sep != "/" and raw_val.endswith(os.sep)):
        return True
    stripped = raw_val.replace(os.sep, "/")
    leaf = stripped.rsplit("/", 1)[-1]
    return leaf in {"", ".", ".."}


def _bind_git_env_descriptors(
    initial_fd: int,
    root_fd: int,
    git_dir_fd: int,
    common_dir_fd: int | None,
    set_work_tree_dot: bool,
    gd_rel_from_root: Path | None,
    gd_rel_from_init: Path | None,
    env: Mapping[str, str],
) -> tuple[dict[str, str] | None, list[int], str | None]:
    """Bind GIT_DIR and all Git path env overrides to retained descriptors before Git runs."""
    if not hasattr(os, "fchdir"):
        return None, [], "cannot bind worktree to retained directory descriptor on this platform"

    gd_fd_path = _fd_dir_path(git_dir_fd)
    if gd_fd_path is None:
        return None, [], "cannot bind git metadata to retained file descriptors on this platform"

    pinned_env = dict(env)
    pinned_env["GIT_DIR"] = os.fsdecode(gd_fd_path)
    if set_work_tree_dot:
        pinned_env["GIT_WORK_TREE"] = "."
    if common_dir_fd is not None:
        cd_fd_path = _fd_dir_path(common_dir_fd)
        if cd_fd_path is None:
            return None, [], "cannot bind common git directory to retained descriptor"
        pinned_env["GIT_COMMON_DIR"] = os.fsdecode(cd_fd_path)
    elif set_work_tree_dot:
        # Pin effective common directory even when no initial `commondir` existed so a
        # post-discovery `commondir` file cannot introduce unvalidated metadata/config.
        pinned_env["GIT_COMMON_DIR"] = os.fsdecode(gd_fd_path)

    extra_fds: list[int] = []
    nonblock = getattr(os, "O_NONBLOCK", 0)

    def _cleanup_and_err(msg: str) -> tuple[dict[str, str] | None, list[int], str | None]:
        for fd in extra_fds:
            os.close(fd)
        return None, [], msg

    # Bind relative GIT_CONFIG_GLOBAL / GIT_CONFIG_SYSTEM against `initial_fd` (preserving
    # relative `[include]` resolution) so moving cwd to `root_fd` cannot swap config files.
    init_dup_path: Path | None = None
    for cfg_var in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"):
        cfg_val = pinned_env.get(cfg_var)
        if not cfg_val or Path(cfg_val).is_absolute():
            continue
        if "\x00" in cfg_val:
            return _cleanup_and_err(f"invalid NUL byte in {cfg_var}")
        sub_cfg = _anchor_rel_path_to_git_dir(Path(cfg_val), gd_rel_from_init)
        if sub_cfg is not None:
            pinned_env[cfg_var] = os.fsdecode(gd_fd_path / sub_cfg)
            continue
        if init_dup_path is None:
            try:
                init_dup = os.dup(initial_fd)
            except OSError as exc:
                return _cleanup_and_err(f"failed to dup initial_fd for {cfg_var}: {exc}")
            init_dup_path = _fd_dir_path(init_dup)
            if init_dup_path is None:
                os.close(init_dup)
                return _cleanup_and_err(f"cannot bind {cfg_var} to retained descriptor")
            extra_fds.append(init_dup)
        pinned_env[cfg_var] = f"{os.fsdecode(init_dup_path)}/{cfg_val}"

    def _open_dir_anchored(
        base_fd: int, target: Path, git_dir_rel: Path | None, label: str
    ) -> tuple[int | None, str | None]:
        sub = _anchor_rel_path_to_git_dir(target, git_dir_rel)
        if sub is not None:
            if sub == Path("."):
                try:
                    return os.dup(git_dir_fd), None
                except OSError as exc:
                    return None, f"failed to dup git_dir_fd for {label}: {exc}"
            return _open_dir_relative(git_dir_fd, sub, label)
        return _open_dir_relative(base_fd, target, label)

    # Bind GIT_INDEX_FILE (relative to worktree root_fd, anchored to git_dir_fd when under `.git`).
    idx_val = pinned_env.get("GIT_INDEX_FILE")
    if idx_val:
        if _is_invalid_file_path_syntax(idx_val):
            return _cleanup_and_err(f"invalid GIT_INDEX_FILE: {idx_val}")
        idx_path = Path(idx_val)
        sub_idx = _anchor_rel_path_to_git_dir(idx_path, gd_rel_from_root)
        if sub_idx is not None:
            if sub_idx == Path("."):
                return _cleanup_and_err(f"GIT_INDEX_FILE points to a directory: {idx_val}")
            if sub_idx.parent == Path("."):
                try:
                    parent_fd, p_err = os.dup(git_dir_fd), None
                except OSError as exc:
                    return _cleanup_and_err(f"failed to dup git_dir_fd: {exc}")
            else:
                parent_fd, p_err = _open_dir_relative(
                    git_dir_fd, sub_idx.parent, "GIT_INDEX_FILE parent"
                )
            leaf_name = sub_idx.name
        elif idx_path.is_absolute():
            parent_fd, p_err = _open_dir_relative(None, idx_path.parent, "GIT_INDEX_FILE parent")
            leaf_name = idx_path.name
        elif idx_path.parent == Path("."):
            try:
                parent_fd, p_err = os.dup(root_fd), None
            except OSError as exc:
                return _cleanup_and_err(f"failed to dup root_fd: {exc}")
            leaf_name = idx_path.name
        else:
            parent_fd, p_err = _open_dir_relative(
                root_fd, idx_path.parent, "GIT_INDEX_FILE parent"
            )
            leaf_name = idx_path.name

        if p_err is not None or parent_fd is None:
            return _cleanup_and_err(p_err or "failed to open GIT_INDEX_FILE parent directory")

        try:
            idx_fd = os.open(leaf_name, os.O_RDONLY | nonblock, dir_fd=parent_fd)
        except FileNotFoundError:
            # Reject dangling symlinks rather than treating them as unborn index files.
            try:
                os.lstat(leaf_name, dir_fd=parent_fd)
            except FileNotFoundError:
                pass
            except OSError as exc:
                os.close(parent_fd)
                return _cleanup_and_err(f"failed to stat GIT_INDEX_FILE {idx_val}: {exc}")
            else:
                os.close(parent_fd)
                return _cleanup_and_err(f"GIT_INDEX_FILE is a dangling symlink: {idx_val}")

            parent_fd_path = _fd_dir_path(parent_fd)
            if parent_fd_path is None:
                os.close(parent_fd)
                return _cleanup_and_err("cannot bind GIT_INDEX_FILE parent to retained descriptor")
            extra_fds.append(parent_fd)
            pinned_env["GIT_INDEX_FILE"] = os.fsdecode(parent_fd_path / leaf_name)
        except (OSError, ValueError) as exc:
            os.close(parent_fd)
            return _cleanup_and_err(f"failed to open GIT_INDEX_FILE {idx_val}: {exc}")
        else:
            os.close(parent_fd)
            try:
                idx_st = os.fstat(idx_fd)
            except OSError as exc:
                os.close(idx_fd)
                return _cleanup_and_err(f"failed to stat GIT_INDEX_FILE {idx_val}: {exc}")
            if not stat.S_ISREG(idx_st.st_mode):
                os.close(idx_fd)
                return _cleanup_and_err(f"GIT_INDEX_FILE is not a regular file: {idx_val}")
            idx_fd_path = _fd_file_path(idx_fd)
            if idx_fd_path is None:
                os.close(idx_fd)
                return _cleanup_and_err("cannot bind GIT_INDEX_FILE to retained descriptor")
            extra_fds.append(idx_fd)
            pinned_env["GIT_INDEX_FILE"] = os.fsdecode(idx_fd_path)

    # Bind GIT_OBJECT_DIRECTORY (anchoring only when relative to `initial_fd`).
    # `GIT_COMMON_DIR` / `commondir` was already retained and bound via `common_dir_fd` above.
    obj_val = pinned_env.get("GIT_OBJECT_DIRECTORY")
    if obj_val:
        d_fd, d_err = _open_dir_anchored(
            initial_fd, Path(obj_val), gd_rel_from_init, "GIT_OBJECT_DIRECTORY"
        )
        if d_err is not None or d_fd is None:
            return _cleanup_and_err(d_err or "failed to open GIT_OBJECT_DIRECTORY")
        d_fd_path = _fd_dir_path(d_fd)
        if d_fd_path is None:
            os.close(d_fd)
            return _cleanup_and_err("cannot bind GIT_OBJECT_DIRECTORY to retained descriptor")
        extra_fds.append(d_fd)
        pinned_env["GIT_OBJECT_DIRECTORY"] = os.fsdecode(d_fd_path)

    # Bind each GIT_ALTERNATE_OBJECT_DIRECTORIES entry (relative to root_fd, anchored to git_dir_fd).
    alt_objs = pinned_env.get("GIT_ALTERNATE_OBJECT_DIRECTORIES")
    if alt_objs:
        sep = os.pathsep.encode("ascii")
        try:
            entries = _parse_git_alt_odb_entries(os.fsencode(alt_objs), sep)
        except ValueError as exc:
            return _cleanup_and_err(str(exc))
        bound_alts: list[str] = []
        for entry in entries:
            if not entry:
                continue
            alt_fd, alt_err = _open_dir_anchored(
                root_fd,
                Path(os.fsdecode(entry)),
                gd_rel_from_root,
                "GIT_ALTERNATE_OBJECT_DIRECTORIES entry",
            )
            if alt_err is not None or alt_fd is None:
                return _cleanup_and_err(
                    alt_err or "failed to open GIT_ALTERNATE_OBJECT_DIRECTORIES entry"
                )
            alt_fd_path = _fd_dir_path(alt_fd)
            if alt_fd_path is None:
                os.close(alt_fd)
                return _cleanup_and_err(
                    "cannot bind GIT_ALTERNATE_OBJECT_DIRECTORIES entry to retained descriptor"
                )
            extra_fds.append(alt_fd)
            bound_alts.append(os.fsdecode(alt_fd_path))
        pinned_env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = os.pathsep.join(bound_alts)

    return pinned_env, extra_fds, None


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
                raw = fh.read(512_001)
                if len(raw) > 512_000:
                    return False, None
                txt = raw.decode("utf-8", errors="ignore")
                return bool(SECRET_RE.search(txt)), None
        except OSError as exc:
            return False, f"failed to scan {_json_safe(rel_raw)}: {exc}"
    finally:
        if owns_cur_fd:
            os.close(cur_fd)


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

    initial_fd, initial_err = _open_scan_root(resolved_repo)
    if initial_fd is None:
        errors.append(
            initial_err
            or f"failed to open target directory: {_json_safe(os.fsencode(resolved_repo))}"
        )
        return {
            "ok": False,
            "repo": _json_safe(os.fsencode(resolved_repo)),
            "branches": [],
            "changed_files": [],
            "untracked_files": [],
            "secret_hits": [],
            "errors": errors,
        }

    base_env = dict(os.environ)
    root_fd: int | None = None
    git_dir_fd: int | None = None
    common_dir_fd: int | None = None
    extra_env_fds: list[int] = []
    binding_err: str | None = None
    pinned_env: dict[str, str] | None = None

    try:
        (
            root_fd,
            git_dir_fd,
            common_dir_fd,
            set_work_tree_dot,
            gd_rel_from_root,
            gd_rel_from_init,
            binding_err,
        ) = _discover_repo_descriptors(resolved_repo, initial_fd, base_env)

        if binding_err is None and root_fd is not None and git_dir_fd is not None:
            pinned_env, extra_env_fds, binding_err = _bind_git_env_descriptors(
                initial_fd,
                root_fd,
                git_dir_fd,
                common_dir_fd,
                set_work_tree_dot,
                gd_rel_from_root,
                gd_rel_from_init,
                base_env,
            )

        if binding_err is not None:
            errors.append(binding_err)
            return {
                "ok": False,
                "repo": _json_safe(os.fsencode(resolved_repo)),
                "branches": [],
                "changed_files": [],
                "untracked_files": [],
                "secret_hits": [],
                "errors": errors,
            }

        is_bound = root_fd is not None and git_dir_fd is not None and pinned_env is not None
        git_cwd_fd = root_fd if is_bound else initial_fd
        git_env: Mapping[str, str] = pinned_env if is_bound and pinned_env is not None else base_env
        if is_bound and git_dir_fd is not None:
            pass_list = [git_dir_fd, *extra_env_fds]
            if common_dir_fd is not None:
                pass_list.append(common_dir_fd)
            extra_pass_fds: tuple[int, ...] = tuple(pass_list)
        else:
            extra_pass_fds = ()

        status, status_err = _run_git(
            resolved_repo,
            ["status", "--porcelain=v1", "-z", "--untracked-files=all"],
            cwd_fd=git_cwd_fd,
            env=git_env,
            extra_pass_fds=extra_pass_fds,
        )
        branches, branches_err = _run_git(
            resolved_repo,
            ["branch", "--no-column", "--format=%(refname:short)"],
            cwd_fd=git_cwd_fd,
            env=git_env,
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
            branch_stderr = _json_safe(branches.stderr).strip()
            if branch_stderr:
                errors.append(f"git branch reported warnings: {branch_stderr}")

        secret_hits: list[str] = []
        scan_targets = list(dict.fromkeys([*changed_raw, *untracked_raw]))
        if status_err is None:
            if not is_bound or root_fd is None:
                errors.append("failed to bind repository descriptors before git status")
            else:
                for rel_raw in scan_targets:
                    hit, scan_err = _scan_file_for_secret(root_fd, rel_raw)
                    if scan_err is not None:
                        errors.append(scan_err)
                    elif hit:
                        secret_hits.append(_json_safe(rel_raw))
    finally:
        for fd in extra_env_fds:
            os.close(fd)
        if common_dir_fd is not None:
            os.close(common_dir_fd)
        if git_dir_fd is not None:
            os.close(git_dir_fd)
        if root_fd is not None:
            os.close(root_fd)
        os.close(initial_fd)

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
