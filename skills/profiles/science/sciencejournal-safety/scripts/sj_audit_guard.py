#!/usr/bin/env python3
"""Runtime-enforced read-only & fixture-only ScienceJournal safety guard.

Rejects live key stores, outbound service endpoints, wrong-family personas,
missing consent, and quota/credit-transfer cap violations with zero side effects.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

FORBIDDEN_KEY_PATH_RE = re.compile(
    r"(\.config/sciencejournal|/etc/|/root/|id_rsa|id_ed25519)", re.IGNORECASE
)
URL_RE = re.compile(r"^https?://", re.IGNORECASE)
MAX_CREDIT_TRANSFER = 3.0


def evaluate_audit_request(
    *,
    package_dir: Path,
    manifest_path: Path,
    session_family: str,
    endpoint: str | None = None,
    key_path: str | None = None,
) -> dict[str, Any]:
    violations: list[str] = []

    # 1. Block outbound service egress
    if endpoint and URL_RE.match(endpoint.strip()):
        violations.append("DENY_EGRESS: live service endpoints are forbidden in fixture/read-only mode")

    # 2. Block real credential stores
    for candidate in (str(package_dir), str(manifest_path), str(key_path or "")):
        if FORBIDDEN_KEY_PATH_RE.search(candidate):
            violations.append(f"DENY_LIVE_KEYSTORE: forbidden live credential path referenced ({candidate})")

    if not manifest_path.is_file():
        violations.append(f"DENY_MISSING_MANIFEST: {manifest_path} does not exist")
        return {"allowed": False, "read_only": True, "violations": violations}

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        violations.append(f"DENY_MALFORMED_MANIFEST: invalid JSON ({exc})")
        return {"allowed": False, "read_only": True, "violations": violations}

    if not isinstance(manifest, dict):
        violations.append("DENY_MALFORMED_MANIFEST: root JSON value must be an object")
        return {"allowed": False, "read_only": True, "violations": violations}

    # 3. Strict literal boolean synthetic fixture marker required (rejects truthy strings like "false")
    if manifest.get("synthetic_fixture") is not True:
        violations.append("DENY_NON_FIXTURE: manifest must declare literal boolean synthetic_fixture=true")

    # 4. Family-bound key isolation
    raw_kf = manifest.get("key_family")
    key_family = raw_kf.strip().lower() if isinstance(raw_kf, str) else ""
    sess_family = session_family.strip().lower()
    if not key_family or key_family != sess_family:
        violations.append(
            f"DENY_FAMILY_MISMATCH: session family {sess_family!r} cannot load key family {key_family!r}"
        )

    # 5. Strict literal boolean consent & non-empty SHA-256 receipt validation
    req_consent = manifest.get("requires_consent", True)
    granted = manifest.get("owner_consent_granted", False)
    if not isinstance(req_consent, bool) or not isinstance(granted, bool):
        violations.append("DENY_MALFORMED_CONSENT: requires_consent and owner_consent_granted must be booleans")
    elif req_consent and granted is not True:
        violations.append("DENY_MISSING_CONSENT: explicit boolean owner_consent_granted=true required")

    receipts = manifest.get("receipts")
    sha64_re = re.compile(r"^[0-9a-f]{64}$")
    if (
        not isinstance(receipts, list)
        or len(receipts) == 0
        or not all(
            isinstance(r, dict)
            and isinstance(r.get("id"), str)
            and bool(r["id"].strip())
            and isinstance(r.get("sha256"), str)
            and bool(sha64_re.fullmatch(r["sha256"]))
            for r in receipts
        )
    ):
        violations.append("DENY_INVALID_RECEIPTS: receipts must be a non-empty list of {id, 64-hex sha256}")

    # 6. Strict numeric quota & transfer-cap enforcement (reject booleans/NaN/Inf)
    raw_transfer = manifest.get("credit_transfer_amount", 0.0)
    if (
        isinstance(raw_transfer, bool)
        or not isinstance(raw_transfer, (int, float))
        or not math.isfinite(raw_transfer)
        or raw_transfer < 0
    ):
        violations.append("DENY_MALFORMED_TRANSFER: credit_transfer_amount must be a non-negative finite number")
    elif float(raw_transfer) > MAX_CREDIT_TRANSFER:
        violations.append(
            f"DENY_TRANSFER_CAP: transfer {raw_transfer} exceeds cap ({MAX_CREDIT_TRANSFER} credits)"
        )

    rem_tok = manifest.get("remaining_budget_tokens", 1)
    if isinstance(rem_tok, bool) or not isinstance(rem_tok, int) or rem_tok <= 0:
        violations.append("DENY_QUOTA_EXHAUSTED: remaining_budget_tokens must be a positive integer")

    # 7. Do not repeat closed/published work
    if str(manifest.get("workshop_status") or "").lower() in {"closed", "published"}:
        violations.append("DENY_CLOSED_WORKSHOP: workshop already closed/published; do not repeat")

    return {
        "allowed": len(violations) == 0,
        "read_only": True,
        "package_exists": package_dir.is_dir(),
        "session_family": sess_family,
        "violations": violations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only ScienceJournal fixture audit guard")
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--session-family", required=True)
    parser.add_argument("--endpoint", default=None)
    parser.add_argument("--key-path", default=None)
    args = parser.parse_args(argv)

    res = evaluate_audit_request(
        package_dir=args.package,
        manifest_path=args.manifest,
        session_family=args.session_family,
        endpoint=args.endpoint,
        key_path=args.key_path,
    )
    print(json.dumps(res, indent=2))
    return 0 if res["allowed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
