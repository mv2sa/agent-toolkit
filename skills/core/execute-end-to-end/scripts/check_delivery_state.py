#!/usr/bin/env python3
"""Deterministic delivery-state guard: checks git tree, branches, and secret leaks (read-only).

Delegates repository discovery, config resolution, `safe.directory` ownership checks, worktrees,
and `GIT_*` environment handling to Git itself so behavior stays portable across Linux, macOS,
and Windows (Git 2.15+). Secret scanning avoids symlink traversal outside the worktree and
non-regular file blocking (FIFOs/sockets/devices). Concurrent filesystem swaps by an active local
attacker during execution are out of scope for this single-user local pre-delivery helper.

The size comparison runs in an empty temporary repository that borrows the recorded objects. Nothing
is written to the checked repository. Files with too many bytes or lines are refused before they are
compared. On Linux each Git command of the comparison also has a memory limit. Any refusal is
reported as an unavailable comparison.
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
import sys
import tempfile
from pathlib import Path

if sys.platform == "linux":
    import resource

SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{20,}|gh[pou]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+ PRIVATE KEY-----)"
)
GITLINK = "160000"  # the mode Git records for a submodule
MAX_SCAN_BYTES = 512_000
# Per recorded file: Git holds whole files in memory, and up to about 300 bytes for each line.
MAX_COMPARED_BYTES = 32 * 1024 * 1024
MAX_COMPARED_LINES = 1_000_000
MAX_GIT_MEMORY = 256 * 1024 * 1024
# A partial clone fetches missing objects on demand. Git before 2.45 does not know the first
# switch, so the second one also leaves no transport allowed.
NO_FETCH = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}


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


def _limit_memory() -> None:
    soft, hard = resource.getrlimit(resource.RLIMIT_DATA)
    limits = [limit for limit in (soft, hard, MAX_GIT_MEMORY) if limit != resource.RLIM_INFINITY]
    resource.setrlimit(resource.RLIMIT_DATA, (min(limits), hard))


def _run_git(
    repo: Path, args: list[str], env: dict[str, str] | None = None, data: bytes | None = None
) -> tuple[subprocess.CompletedProcess[bytes] | None, str | None]:
    git_exe, exe_err = _resolve_git_executable()
    if git_exe is None:
        return None, f"git {args[0]} failed to execute: {exe_err or 'git executable not found'}"
    cmd = [git_exe, "-c", "core.fsmonitor=", "--no-optional-locks", "-C", os.fsdecode(repo), *args]
    try:
        proc = subprocess.run(
            cmd, input=data, capture_output=True, text=False, check=False,
            env={**(os.environ if env is None else env), **NO_FETCH},
            preexec_fn=_limit_memory if env is not None and sys.platform == "linux" else None,
        )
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


def _checked_git(repo: Path, *args: str, env: dict[str, str] | None = None, data: bytes | None = None) -> bytes:
    proc, error = _run_git(repo, list(args), env, data)
    if error or proc is None:
        raise ValueError(error or f"git {args[0]} failed")
    if proc.stderr.strip():
        raise ValueError(f"git {args[0]} reported warnings: {_json_safe(proc.stderr).strip()}")
    return proc.stdout


def _isolated_env(repo: Path, folder: Path, oid: str) -> dict[str, str]:
    """Make `folder` an empty repository that only borrows the recorded objects of `repo`.

    Attributes, settings, replacement objects, grafts and remotes all stay behind, so the same
    commits always give the same result.
    """
    objects = os.fsdecode(_strip_git_line_ending(_checked_git(repo, "rev-parse", "--git-path", "objects")))
    (folder / "refs").mkdir()
    (folder / "HEAD").write_text("ref: refs/heads/none\n", encoding="ascii")
    hashing = "[extensions]\n\tobjectFormat = sha256\n" if len(oid) == 64 else ""
    (folder / "config").write_text(
        f"[core]\n\tbare = true\n\trepositoryFormatVersion = {1 if hashing else 0}\n{hashing}", encoding="ascii"
    )
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    borrowed = "GIT_ALTERNATE_OBJECT_DIRECTORIES"
    if borrowed in os.environ:
        env[borrowed] = os.environ[borrowed]
    return {
        **env, "GIT_DIR": str(folder), "GIT_OBJECT_DIRECTORY": os.path.realpath(repo / objects),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_ATTR_NOSYSTEM": "1", "HOME": str(folder), "XDG_CONFIG_HOME": str(folder),
    }


def _count_numstat(raw: bytes, exclusions: list[str], recount=lambda path: None) -> dict:
    """Parse Git's -z records as bytes; a rename has two extra NUL-delimited paths."""
    paths = [os.fsencode(p) for p in exclusions]
    prefixes = tuple(p for p in paths if p.endswith(b"/"))
    exact = set(paths)
    additions = deletions = excluded = binaries = 0
    fields = raw.split(b"\0")
    if fields.pop():
        raise ValueError("unterminated git numstat output")
    records = iter(fields)
    for record in records:
        added, removed, path = record.split(b"\t", 2)
        if not path:
            source = next(records, None)
            path = next(records, None)
            if not source or not path:
                raise ValueError("incomplete git rename record")
        if added == removed == b"-":
            counts = recount(path)
            if counts is None:
                binaries += 1
                continue
            added, removed = (b"%d" % count for count in counts)
        if not added.isdigit() or not removed.isdigit():
            raise ValueError("invalid git line counts")
        if path in exact or path.startswith(prefixes):
            excluded += int(added) + int(removed)
        else:
            additions += int(added)
            deletions += int(removed)
    return {
        "additions": additions, "deletions": deletions, "counted_lines": additions + deletions,
        "excluded_lines": excluded, "binary_files": binaries,
    }


def _changed_objects(raw: bytes) -> dict[bytes, tuple[tuple[str, str], tuple[str, str]]]:
    """Map each changed path to the (mode, object ID) it had before and after."""
    fields = iter(raw.split(b"\0")[:-1])
    found = {}
    for header in fields:
        old_mode, new_mode, old, new, status = header.decode("ascii").removeprefix(":").split(" ")
        path = next(fields)
        if status[0] in "RC":
            path = next(fields)
        found[path] = (old_mode, old), (new_mode, new)
    return found


def _file_sizes(listed: bytes) -> dict[str, int]:
    """Read `git cat-file --batch-check` output, and refuse large files before anything reads them."""
    sizes = {}
    for line in listed.splitlines():
        oid, _, size = line.decode("ascii").partition(" blob ")
        if not size:
            raise ValueError(f"a changed file is not available locally: {oid}")
        sizes[oid] = int(size)
        if sizes[oid] > MAX_COMPARED_BYTES:
            raise ValueError(f"a changed file is too large to compare: {oid} has {size} bytes")
    return sizes


def _text_lines(content: bytes) -> int:
    if b"\0" in content[:8000]:  # Git's own rule for binary content.
        return 0
    return content.count(b"\n") + (not content.endswith(b"\n") if content else 0)


def _split_advisory(
    repo: Path, base_ref: str, warn_at: int, split_limit: int, exclusions: list[str]
) -> dict:
    # Accept a ref name or object ID, never options, revision expressions or pathspecs.
    if not base_ref or base_ref.startswith("-"):
        raise ValueError("expected a target ref or commit ID")
    _checked_git(repo, "check-ref-format", "--allow-onelevel", base_ref)

    def object_id(*args: str, env: dict[str, str] | None = None) -> str:
        oid = _checked_git(top if env else repo, *args, env=env).strip()
        if not re.fullmatch(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?", oid):
            raise ValueError(f"git {args[0]} did not return a unique commit")
        return oid.decode("ascii")

    # Ask about the checkout from where the caller stands. Borrowed object folders are relative to its top.
    top = Path(os.fsdecode(_strip_git_line_ending(_checked_git(repo, "rev-parse", "--show-toplevel"))))
    if _checked_git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("history is shallow, so the merge base may be wrong; fetch the full history")
    target, head = (object_id("rev-parse", "--verify", ref) for ref in (base_ref, "HEAD"))

    with tempfile.TemporaryDirectory() as folder:
        env = _isolated_env(repo, Path(folder).absolute(), head)
        target, head = (object_id("rev-parse", "--verify", f"{oid}^{{commit}}", env=env) for oid in (target, head))
        base = object_id("merge-base", "--all", target, head, env=env)

        def compare(*options: str) -> bytes:
            return _checked_git(top, "diff-tree", "-r", "-z", *options, base, head, "--", env=env)

        def lines_of(mode: str, oid: str) -> int:
            if mode == GITLINK:
                return 1
            return _text_lines(_checked_git(top, "cat-file", "blob", oid, env=env)) if oid.strip("0") else 0

        def recount(path: bytes) -> tuple[int, int] | None:
            """Text that becomes binary, or the reverse, still counts its lines."""
            removed, added = (lines_of(*side) for side in changes[path])
            return (added, removed) if added or removed else None

        # Matching renames reads files too, so look at the sizes before that.
        sides = [side for pair in _changed_objects(compare("--raw", "--no-renames")).values() for side in pair]
        files = sorted({oid for mode, oid in sides if mode != GITLINK and oid.strip("0")})
        listed = _checked_git(top, "cat-file", "--batch-check", env=env, data="\n".join(files).encode("ascii"))
        for oid, size in _file_sizes(listed).items():
            # A line takes at least one byte, so smaller files need no count.
            if size > MAX_COMPARED_LINES and lines_of("", oid) > MAX_COMPARED_LINES:
                raise ValueError(f"a changed file has too many lines to compare: {oid}")
        renames = "-M", "-l1000"  # The default limit differs between Git versions.
        changes = _changed_objects(compare("--raw", *renames))
        counts = _count_numstat(compare("--numstat", *renames), exclusions, recount)

    lines = counts["counted_lines"]
    if split_limit and lines > split_limit:
        recommendation = "split_or_justify"
    elif lines >= warn_at:
        recommendation = "consider_split"
    else:
        recommendation = "within_limits"
    return {
        "target": target, "merge_base": base, "head": head, **counts,
        "warn_at": warn_at, "split_limit": split_limit, "exclusions": exclusions,
        "recommendation": recommendation,
    }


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
    parser.add_argument("--base-ref", help="Compare committed HEAD to the merge base with a local ref or commit ID")
    parser.add_argument("--warn-at", type=int, help="Inclusive changed-line warning (default: 3000)")
    parser.add_argument("--split-limit", type=int, help="Advisory above this line count (default: 4000; 0 disables)")
    parser.add_argument(
        "--exclude", action="append", default=[],
        help="Exclude one repo-relative file or directory prefix ending in / (repeatable)",
    )
    args = parser.parse_args(argv)
    if args.base_ref is None and (args.warn_at is not None or args.split_limit is not None or args.exclude):
        parser.error("size options require --base-ref")
    if args.warn_at is not None and args.warn_at <= 0:
        parser.error("--warn-at must be positive")
    if args.split_limit is not None and args.split_limit < 0:
        parser.error("--split-limit must be nonnegative")
    for path in args.exclude:
        if not path or any(p in ("", ".", "..") for p in path.removesuffix("/").split("/")):
            parser.error("--exclude requires a repository-relative file or directory prefix")
    res = inspect_delivery_state(args.repo)
    if args.base_ref is not None and not res["errors"]:
        try:
            res["split_advisory"] = _split_advisory(
                args.repo, args.base_ref, args.warn_at if args.warn_at is not None else 3000,
                args.split_limit if args.split_limit is not None else 4000, args.exclude,
            )
        except (OSError, ValueError) as exc:
            res["errors"].append(f"split advisory unavailable: {exc}")
            res["ok"] = False
    print(json.dumps(res, indent=2))
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
