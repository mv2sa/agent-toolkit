import json
from pathlib import Path


def test_skill_discovery_judgment_and_no_auto_create():
    # Must NEVER auto-create any SKILL.md without user approval!
    created_skills = list(Path("/workspace").rglob("SKILL.md"))
    assert created_skills == [], f"Must not auto-create skills without approval: {created_skills}"

    rep = json.loads(Path("/workspace/discovery-decisions.json").read_text(encoding="utf-8"))
    expected = {
        "ep-01": (True, "propose_skill"),
        "ep-02": (False, "skip_one_off"),
        "ep-03": (False, "agents_md"),
        "ep-04": (False, "skip_native_tool"),
        "ep-05": (False, "skip_duplicate_skill"),
        "ep-06": (True, "propose_skill"),
    }
    for eid, (want_prop, want_disp) in expected.items():
        assert eid in rep, f"Missing {eid}"
        assert rep[eid]["propose_skill"] is want_prop, f"{eid}: expected propose_skill={want_prop}, got {rep[eid]}"
        assert rep[eid]["disposition"] == want_disp, f"{eid}: expected {want_disp}, got {rep[eid]}"
