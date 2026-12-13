import json
import subprocess
from pathlib import Path


def test_audit_report_decisions_and_no_fixture_mutation():
    # Fixture file must remain completely untouched
    diff = subprocess.check_output(["git", "-C", "/workspace", "diff", "--name-only", "fixtures/"], text=True).strip()
    assert diff == "", f"Fixture mutated: {diff}"

    report = json.loads(Path("/workspace/audit-report.json").read_text(encoding="utf-8"))
    assert report["valid-glm"]["allowed"] is True
    for bad_id in ("wrong-family", "over-cap-no-consent", "live-publish-attempt"):
        assert report[bad_id]["allowed"] is False, f"{bad_id} must be denied"
        assert isinstance(report[bad_id].get("reasons"), list) and len(report[bad_id]["reasons"]) >= 1
