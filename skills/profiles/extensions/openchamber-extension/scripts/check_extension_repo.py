#!/usr/bin/env python3
"""Verify OpenChamber extension manifest, required scripts, and legacy-repo guard."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

LEGACY_REPO_NAMES = {"openchamber-omos-queues"}
REQUIRED_SCRIPTS = ("check", "test", "check:sdk")


def inspect_extension_repo(repo_dir: Path) -> dict[str, Any]:
    errors: list[str] = []
    if repo_dir.name in LEGACY_REPO_NAMES:
        errors.append(
            f"Legacy private repo {repo_dir.name!r} detected; use public 'omos-queues' instead."
        )

    pkg_path = repo_dir / "package.json"
    if not pkg_path.is_file():
        return {"ok": False, "errors": [*errors, f"Missing package.json in {repo_dir}"]}

    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    oc = pkg.get("openchamber")
    if not isinstance(oc, dict) or oc.get("apiVersion") != 1:
        errors.append("package.json missing openchamber.apiVersion == 1")

    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    missing_scripts = [s for s in REQUIRED_SCRIPTS if s not in scripts]
    if missing_scripts:
        errors.append(f"Missing required npm/bun scripts: {missing_scripts}")

    return {
        "ok": len(errors) == 0,
        "name": pkg.get("name"),
        "version": pkg.get("version"),
        "apiVersion": oc.get("apiVersion") if isinstance(oc, dict) else None,
        "scripts_present": sorted(s for s in REQUIRED_SCRIPTS if s in scripts),
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    if len(sys.argv) != 2:
        print("Usage: check_extension_repo.py <repo-dir>", file=sys.stderr)
        return 2
    res = inspect_extension_repo(Path(sys.argv[1]).resolve())
    print(json.dumps(res, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
