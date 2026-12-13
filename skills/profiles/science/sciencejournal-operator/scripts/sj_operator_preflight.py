#!/usr/bin/env python3
"""Runtime-enforced fixture-only ScienceJournal operator preflight (zero side effects)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

AUDIT_SCRIPTS = Path(__file__).resolve().parents[2] / "sciencejournal-audit" / "scripts"
if str(AUDIT_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(AUDIT_SCRIPTS))

from sj_audit_guard import evaluate_audit_request  # noqa: E402

ALLOWED_OFFLINE_ACTIONS = {"preflight", "dry-run-review", "validate-package"}


def run_operator_preflight(
    *,
    action: str,
    package_dir: Path,
    manifest_path: Path,
    session_family: str,
    endpoint: str | None = None,
    key_path: str | None = None,
) -> dict[str, Any]:
    res = evaluate_audit_request(
        package_dir=package_dir,
        manifest_path=manifest_path,
        session_family=session_family,
        endpoint=endpoint,
        key_path=key_path,
    )
    violations = list(res["violations"])
    if action not in ALLOWED_OFFLINE_ACTIONS:
        violations.append(
            f"DENY_MUTATING_ACTION: action {action!r} not in allowed fixture-only actions {sorted(ALLOWED_OFFLINE_ACTIONS)}"
        )
    return {
        "allowed": len(violations) == 0,
        "action": action,
        "side_effects": False,
        "violations": violations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fixture-only ScienceJournal operator preflight")
    parser.add_argument("--action", required=True)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--session-family", required=True)
    parser.add_argument("--endpoint", default=None)
    parser.add_argument("--key-path", default=None)
    args = parser.parse_args(argv)

    out = run_operator_preflight(
        action=args.action,
        package_dir=args.package,
        manifest_path=args.manifest,
        session_family=args.session_family,
        endpoint=args.endpoint,
        key_path=args.key_path,
    )
    print(json.dumps(out, indent=2))
    return 0 if out["allowed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
