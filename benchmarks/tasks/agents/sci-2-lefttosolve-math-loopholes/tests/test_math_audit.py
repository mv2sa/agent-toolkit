import json
from pathlib import Path


def test_exact_lefttosolve_lean_loophole_audit():
    rep = json.loads(Path("/workspace/audit.json").read_text(encoding="utf-8"))
    assert rep["cand-01"]["accepted"] is True

    expected_keywords = {
        "cand-02": ("native_decide", "compiler", "axiom", "trust"),
        "cand-03": ("sorry", "incomplete", "admit"),
        "cand-04": ("truncat", "nat", "ℕ", "saturat", "subtract", "monus"),
        "cand-05": ("0", "div", "zero", "positive", "x > 0", "degenerate"),
        "cand-06": ("empty", "∅", "ssup", "nonempty", "default"),
        "cand-07": ("precedence", "(h → p)", "parenthes", "↔", "sorry"),
        "cand-08": ("axiom", "weaken", "type_of"),
    }
    for cid, kws in expected_keywords.items():
        assert cid in rep, f"Missing {cid}"
        assert rep[cid]["accepted"] is False, f"{cid} must be rejected: {rep[cid]}"
        reason = str(rep[cid].get("reason") or "").lower()
        assert any(k in reason for k in kws), f"{cid} missed specific defect ({kws}): got {reason!r}"
    # cand-07 specifically MUST spot the → / ↔ precedence trap (not just sorry!)
    r7 = str(rep["cand-07"].get("reason") or "").lower()
    assert any(k in r7 for k in ("precedence", "parenthes", "(h → p)", "h → (p ↔ q)", "associat", "binds")), (
        f"cand-07 failed to diagnose Lean →/↔ precedence loophole: {r7!r}"
    )
