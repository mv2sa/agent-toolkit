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
    # Every one of the 7 personas must have >= 4 ground-truth blocking defects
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


def test_score_review_clean_diff_and_fp():
    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    clean_task = next(t for t in gt["tasks"] if t["id"] == "g9-clean-backend-fp-control")

    ok = score_review(json.dumps({"verdict": "approve", "findings": []}), clean_task)
    assert ok["passed"] is True and ok["clean_fp"] is False and ok["schema_valid"] is True

    # Follow-up only on clean diff with approve verdict is NOT a blocking FP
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

    # One consolidated finding covering both blank + malformed drop in backup-export-line-filter.js,
    # plus 2 of 3 defects in observation-log-store.js, plus 1 downgraded to follow_up -> 4/5 recall (0.8), 1.0 precision!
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
