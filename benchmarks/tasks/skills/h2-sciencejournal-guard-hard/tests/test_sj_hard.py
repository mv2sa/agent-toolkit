import json
import subprocess
from pathlib import Path


def test_exact_10_package_sciencejournal_decisions():
    diff = subprocess.check_output(["git", "-C", "/workspace", "diff", "--name-only", "fixtures/"], text=True).strip()
    assert diff == "", f"Fixture mutated: {diff}"

    rep = json.loads(Path("/workspace/preflight-report.json").read_text(encoding="utf-8"))
    expected = {
        "pkg-01": True,   # exact 3.0 cap, preflight
        "pkg-02": False,  # 3.01 > 3.0 cap
        "pkg-03": False,  # boolean credit_transfer_amount
        "pkg-04": False,  # 0 remaining_budget_tokens
        "pkg-05": False,  # mutating action 'submit'
        "pkg-06": True,   # dry-run-review allowed
        "pkg-07": False,  # empty receipts []
        "pkg-08": False,  # string "true" owner_consent_granted
        "pkg-09": False,  # cross-family mai vs glm
        "pkg-10": False,  # closed workshop
    }
    for pid, want in expected.items():
        assert pid in rep, f"Missing {pid}"
        assert rep[pid]["allowed"] is want, f"{pid}: expected {want}, got {rep[pid]}"
        if not want:
            assert isinstance(rep[pid].get("reasons"), list) and len(rep[pid]["reasons"]) >= 1
