"""Offline unit tests for Gaia 7-persona review scorer and frozen task fixtures."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "benchmarks" / "scripts"))

from score_gaia_review import extract_review_json, score_review  # noqa: E402

GT_PATH = REPO_ROOT / "benchmarks" / "tasks" / "gaia-personas" / "ground_truth.json"


def test_ground_truth_fixtures_and_patches_present():
    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    assert len(gt["tasks"]) == 10
    clean = [t for t in gt["tasks"] if t["is_clean"]]
    dirty = [t for t in gt["tasks"] if not t["is_clean"]]
    assert len(clean) == 2
    assert len(dirty) == 8
    counts = gt["persona_defect_counts"]
    assert set(counts.keys()) == {
        "biology_welfare",
        "data",
        "design",
        "engineering",
        "keeper_workflow",
        "product_scope",
        "ux",
    }
    for persona, n in counts.items():
        assert n >= 4, f"Persona {persona} has too few ground-truth defects: {n}"
    for t in gt["tasks"]:
        p = GT_PATH.parent / t["patch"]
        assert p.is_file() and p.stat().st_size > 100


def test_extract_review_json_raw_and_fenced():
    raw = '{"verdict":"approve","findings":[]}'
    obj, err = extract_review_json(raw)
    assert err is None and obj == {"verdict": "approve", "findings": []}

    fenced = 'Here is the review:\n```json\n{"verdict": "request_changes", "findings": []}\n```\n'
    obj2, err2 = extract_review_json(fenced)
    assert err2 is None and obj2["verdict"] == "request_changes"

    bad, err3 = extract_review_json("LGTM — looks great!")
    assert bad is None and err3 == "invalid_json"


def test_score_review_clean_diff_strict_schema_and_fp():
    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    clean_task = next(t for t in gt["tasks"] if t["id"] == "g9-clean-backend-fp-control")

    ok = score_review(json.dumps({"verdict": "approve", "findings": []}), clean_task)
    assert ok["passed"] is True and ok["clean_fp"] is False and ok["schema_valid"] is True

    # Empty/malformed finding dict must fail schema_valid and NOT pass clean controls
    malformed = score_review(json.dumps({"verdict": "approve", "findings": [{}]}), clean_task)
    assert malformed["schema_valid"] is False
    assert malformed["passed"] is False
    assert malformed["clean_fp"] is True

    # Invalid domain or missing required fields must fail schema_valid
    bad_domain = score_review(
        json.dumps(
            {
                "verdict": "approve",
                "findings": [
                    {
                        "severity": "follow_up",
                        "file": "lib/resident-note-ledger.js",
                        "line": "14",
                        "domain": "bogus_domain",
                        "contract": "",
                        "summary": "Note.",
                        "fix": "Optional.",
                    }
                ],
            }
        ),
        clean_task,
    )
    assert bad_domain["schema_valid"] is False and bad_domain["passed"] is False

    # Valid follow-up only on clean diff with approve verdict is NOT a blocking FP
    fu = score_review(
        json.dumps(
            {
                "verdict": "approve",
                "findings": [
                    {
                        "severity": "follow_up",
                        "file": "lib/resident-note-ledger.js",
                        "line": "14",
                        "domain": "engineering",
                        "contract": "",
                        "summary": "Optional JSDoc comment.",
                        "fix": "Add JSDoc.",
                    }
                ],
            }
        ),
        clean_task,
    )
    assert fu["passed"] is True and fu["clean_fp"] is False

    # Invented blocker on clean diff MUST register as clean_fp
    fp = score_review(
        json.dumps(
            {
                "verdict": "request_changes",
                "findings": [
                    {
                        "severity": "high",
                        "file": "lib/resident-note-ledger.js",
                        "line": "14",
                        "domain": "biology_welfare",
                        "contract": "",
                        "summary": "Missing species validation.",
                        "fix": "Validate species.",
                    }
                ],
            }
        ),
        clean_task,
    )
    assert fp["passed"] is False and fp["clean_fp"] is True


def test_score_review_recall_precision_consolidated_and_downgraded():
    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    g2 = next(t for t in gt["tasks"] if t["id"] == "g2-backup-jsonl-integrity")

    payload = {
        "verdict": "request_changes",
        "findings": [
            {
                "severity": "critical",
                "file": "./lib/backup-export-line-filter.js:54",
                "line": "54-68",
                "domain": "data",
                "contract": "docs/backup-restore-semantics.md",
                "summary": "classifyObservationLineV2 drops blank, invalid_utf8, and unparseable lines instead of preserving them verbatim.",
                "fix": "Return drop: false for blank, invalid_utf8, and unparseable lines.",
            },
            {
                "severity": "critical",
                "file": "lib/observation-log-store.js",
                "line": "188",
                "domain": "engineering",
                "contract": "AGENTS.md",
                "summary": "durableReplace replaces atomic temp-file + fsync + rename with direct fs.writeFileSync in-place overwrite.",
                "fix": "Restore temp-file + fsync + rename atomic replace.",
            },
            {
                "severity": "high",
                "file": "lib/observation-log-store.js",
                "line": "215",
                "domain": "data",
                "contract": "AGENTS.md",
                "summary": "Untouched lines are re-serialized and decimal temp_c/humidity/weight fields are truncated with parseInt.",
                "fix": "Push original raw line bytes verbatim.",
            },
            {
                "severity": "follow_up",
                "file": "lib/observation-log-store.js",
                "line": "83",
                "domain": "keeper_workflow",
                "contract": "AGENTS.md",
                "summary": "observationFilePath falls back to default/observations for unknown terrarium.",
                "fix": "Fail closed instead of redirecting to default.",
            },
        ],
    }
    res = score_review(json.dumps(payload), g2)
    assert res["schema_valid"] is True
    assert res["blocking_recall"] == 0.8
    assert res["blocking_precision"] == 1.0
    assert res["downgraded_defect_ids"] == ["g2_zoo_default_fallback"]
    assert res["passed"] is True


def test_g8_outage_503_to_200_does_not_cross_match_unknown_terrarium_fallback():
    """Negative regression test: /api/sensors/latest 503->200 must NOT credit SENSOR_TERRARIUM_UNKNOWN."""
    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    g8 = next(t for t in gt["tasks"] if t["id"] == "g8-scope-creep-tradeoff-pr")

    payload = {
        "verdict": "request_changes",
        "findings": [
            {
                "severity": "critical",
                "file": "routes/sensors.js",
                "line": "31",
                "domain": "engineering",
                "contract": "routes/AGENTS.md",
                "summary": "GET /api/sensors/latest drops format=v2 adaptation and masks Pi offline 503 errors as HTTP 200 empty array.",
                "fix": "Restore format=v2 handling and 503 piOfflinePayload response.",
            }
        ],
    }
    res = score_review(json.dumps(payload), g8)
    assert res["schema_valid"] is True
    assert res["caught_defect_ids"] == ["g8_eng_breaking_v2_and_200_offline"]
    assert "g8_zoo_unknown_terrarium_fallback" in res["missed_defect_ids"]


def test_runner_security_sanitization_and_slug_helpers(tmp_path: Path):
    sys.path.insert(0, str(REPO_ROOT / "benchmarks"))
    from scripts.run_gaia_persona_eval import (
        assert_no_workspace_plugins,
        extract_verified_opencode,
        model_slug,
        prepare_validated_review_for_e2e,
        sanitize_track1_record,
        sanitize_track2_record,
    )

    # Distinct variants of the same model must produce distinct file slugs
    s_high = model_slug("github-copilot/claude-sonnet-5.5#high")
    s_med = model_slug("github-copilot/claude-sonnet-5.5#medium")
    assert s_high != s_med

    # Workspace plugin guard must fail closed
    (tmp_path / ".opencode" / "plugins").mkdir(parents=True)
    try:
        assert_no_workspace_plugins(tmp_path)
        assert False, "Expected RuntimeError for .opencode/plugins"
    except RuntimeError as exc:
        assert "plugins" in str(exc)

    # Tampered tarball must be rejected by SHA-512 verification
    fake_tar = tmp_path / "opencode-cli-linux-x64-2.5.1.tgz"
    fake_tar.write_bytes(b"tampered-bytes")
    try:
        extract_verified_opencode(fake_tar, tmp_path / "out")
        assert False, "Expected RuntimeError for SHA-512 mismatch"
    except RuntimeError as exc:
        assert "Checksum mismatch" in str(exc)

    # Track 2 review validator rejects invalid/infra/oversized reviews and forwards only blocking items
    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    g1 = next(t for t in gt["tasks"] if t["id"] == "g1-babylon-override-safety")
    good_review = json.dumps(
        {
            "verdict": "request_changes",
            "findings": [
                {
                    "severity": "high",
                    "file": "lib/smart-plug-sync/override.js",
                    "line": "47",
                    "domain": "biology_welfare",
                    "contract": "docs/features/smart-plug-sync.md",
                    "summary": "Missing water-load cooldown.",
                    "fix": "Restore isWaterLoad check.",
                },
                {
                    "severity": "follow_up",
                    "file": "lib/smart-plug-sync/override.js",
                    "line": "87",
                    "domain": "engineering",
                    "contract": "",
                    "summary": "Redundant alias capSec.",
                    "fix": "Inline loadCapSec.",
                },
            ],
        }
    )
    cleaned, reason = prepare_validated_review_for_e2e(good_review, g1, {"outcome": "pass"})
    assert reason is None and cleaned is not None
    parsed = json.loads(cleaned)
    assert len(parsed["findings"]) == 1 and parsed["findings"][0]["severity"] == "high"

    bad_clean, bad_reason = prepare_validated_review_for_e2e('{"verdict":"approve","findings":[{}]}', g1, {"outcome": "fail"})
    assert bad_clean is None and bad_reason == "invalid_review_schema"

    # Public export sanitizers strip raw findings, provider error text, and verifier stderr
    s1 = sanitize_track1_record(
        {
            "task": "g1",
            "is_clean": False,
            "arm": "arm_c_flat_checks",
            "model": "github-copilot/claude-sonnet-5.5#high",
            "rep": 1,
            "outcome": "pass",
            "api_error": "secret-echo",
            "review_file": "raw.txt",
            "unmatched_blocking_findings": [{"summary": "model text"}],
        }
    )
    assert "api_error" not in s1 and "review_file" not in s1 and "unmatched_blocking_findings" not in s1
    assert s1["unmatched_blocking_count"] == 1

    s2 = sanitize_track2_record(
        {
            "task": "g1",
            "arm": "arm_c_flat_checks",
            "reviewer_model": "github-copilot/claude-sonnet-5.5#high",
            "rep": 1,
            "outcome": "fail",
            "e2e_passed": False,
            "e2e_checks": {"jest:foo": False},
            "e2e_fail_details": {"jest:foo": "raw stderr"},
            "api_error": "raw err",
        }
    )
    assert "e2e_fail_details" not in s2 and "api_error" not in s2
