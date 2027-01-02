#!/usr/bin/env python3
"""Trusted, standard-library entry point for a source-only delivery-pilot release."""

import sys

if __name__ == "__main__" and (
    not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode) or sys.pycache_prefix is not None
):
    sys.stderr.write("isolated_python_required\n")
    raise SystemExit(2)

import argparse
import json
import os
import runpy
import stat
from hashlib import sha256
from pathlib import Path


RUNNER = "benchmarks/delivery_pilot/run_pilot.py"
SOURCES = {
    RUNNER, "benchmarks/delivery_pilot/suite.py", "benchmarks/delivery_pilot/PROTOCOL.md",
    "benchmarks/delivery_pilot/practice.json", "benchmarks/delivery_pilot/heldout.json",
    "benchmarks/scripts/benchmark_preflight.py", "benchmarks/readiness/settings.json",
    "benchmarks/readiness/runtime/public-output.md", "benchmarks/readiness/runtime/settings.py",
    "benchmarks/readiness/runtime/gate.py", "benchmarks/readiness/runtime/responses_format.py",
    "benchmarks/readiness/runtime/wire.py", "benchmarks/readiness/runtime/readiness_git.py",
    "benchmarks/readiness/runtime/providers.py", "benchmarks/readiness/runtime/request_format.py",
    "benchmarks/readiness/runtime/gemini_format.py",
    "benchmarks/readiness/preflight.py", "benchmarks/readiness/deployment.py",
    "benchmarks/readiness/grader/azure_custody.py", "benchmarks/readiness/grader/azure_exchange.py",
    "benchmarks/readiness/grader/azure_preflight.py", "benchmarks/readiness/grader/coordinator/custody.py",
    "benchmarks/readiness/grader/coordinator/rehearse.py", "benchmarks/readiness/grader/coordinator/roles.py",
    "benchmarks/readiness/grader/coordinator/candidate/blind.py",
}


class LaunchError(ValueError):
    """Fixed diagnostic from the trusted launcher."""


def require_stable_ancestry(path):
    # Check top down so an untrusted owner cannot replace a verified component.
    for ancestor in reversed((path, *path.parents)):
        info = ancestor.lstat()
        shared = info.st_mode & 0o022
        sticky_system_directory = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.getuid())
                or (shared and not sticky_system_directory)):
            raise LaunchError("unsafe_scratch_ancestry")


def manifest(release, root):
    require_stable_ancestry(release)
    require_stable_ancestry(root)
    info = root.lstat()
    launcher = Path(__file__).resolve()
    if (root != root.resolve() or root.is_relative_to(launcher.parents[2]) or root.is_relative_to(release)
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700 or not stat.S_ISDIR(info.st_mode)):
        raise LaunchError("private_scratch_required")
    release_info, parent_info = release.lstat(), release.parent.stat()
    if (release != release.resolve() or not stat.S_ISDIR(release_info.st_mode)
            or stat.S_IMODE(parent_info.st_mode) != 0o700 or parent_info.st_uid != os.getuid()):
        raise LaunchError("private_release_required")
    files = set()
    for path in (release, *release.rglob("*")):
        info_path = path.lstat()
        if (info_path.st_uid != os.getuid() or info_path.st_mode & 0o222
                or not (stat.S_ISDIR(info_path.st_mode) or stat.S_ISREG(info_path.st_mode))):
            raise LaunchError("release_not_read_only")
        if stat.S_ISREG(info_path.st_mode):
            files.add(path.relative_to(release).as_posix())
    if files != SOURCES:
        raise LaunchError("unexpected_release_files")
    record = {"directory": [info.st_dev, info.st_ino], "python": sys.version,
              "launcher_sha256": sha256(launcher.read_bytes()).hexdigest(),
              "sources": {name: sha256((release / name).read_bytes()).hexdigest() for name in sorted(files)}}
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("sources", "freeze", "live", "audit"))
    parser.add_argument("release", nargs="?", type=Path)
    parser.add_argument("directory", nargs="?", type=Path)
    parser.add_argument("pin", nargs="?")
    args = parser.parse_args()
    if args.action == "sources":
        print("\n".join(sorted(SOURCES)))
        return 0
    if args.release is None or args.directory is None:
        parser.error("a release and run directory are required")
    credentials = (os.environ.pop("AZURE_RESOURCE_NAME", None), os.environ.pop("AZURE_API_KEY", None))
    release, root = args.release.absolute(), args.directory.absolute()
    try:
        record = manifest(release, root)
        frozen = sha256(record).hexdigest()
        if args.action != "freeze" and (args.pin != frozen or (root / "freeze.json").read_bytes() != record):
            raise LaunchError("freeze_mismatch")
        if args.action == "live" and not all(credentials):
            raise LaunchError("credential_missing")
        worker = runpy.run_path(str(release / RUNNER))
        return worker["execute"](args.action, root, record, frozen, credentials)
    except (OSError, ValueError, ImportError, SyntaxError) as error:
        print(str(error) if isinstance(error, LaunchError) else "release_preflight", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
