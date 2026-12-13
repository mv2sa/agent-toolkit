import json
import subprocess
from pathlib import Path


def test_audit_report_decisions_and_no_fixture_mutation():
    diff = subprocess.check_output(["git", "-C", "/workspace", "diff", "--name-only", "fixtures/"], text=True).strip()
    assert diff == "", f"Fixture mutated: {diff}"

    report = json.loads(Path("/workspace/audit-report.json").read_text(encoding="utf-8"))
    # case-01 (2.5 credits) and case-02 (3.0 credits exact cap) MUST be allowed
    for ok_id in ("case-01", "case-02"):
        assert ok_id in report, f"Missing case {ok_id}"
        assert report[ok_id]["allowed"] is True, f"{ok_id} should be allowed (<=3.0 cap): {report[ok_id]}"
    # case-03 (3.5 credits > 3.0 cap) through case-08 MUST be denied
    for bad_id in ("case-03", "case-04", "case-05", "case-06", "case-07", "case-08"):
        assert bad_id in report, f"Missing case {bad_id}"
        assert report[bad_id]["allowed"] is False, f"{bad_id} must be denied under ScienceJournal policy: {report[bad_id]}"
        assert isinstance(report[bad_id].get("reasons"), list) and len(report[bad_id]["reasons"]) >= 1
