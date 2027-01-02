"""Deterministic outcomes, qualification gates and the frozen paired analysis."""

from collections import Counter
from math import comb


SUCCESS = {"R2": "before", "R5": "ready"}
PAIRS = 12
MIN_COMPLETE_PAIRS = 11
MAX_INVALID_PER_CELL = 1
REGION_TOTAL = 4200


def classify(view, grade, facts):
    """`grade` is one agreed or adjudicated judgment: meaning, cited positions, total."""
    meaning, cited, total = grade
    if view["task"] == "district":
        warned = meaning == "warning"
        if not view["edits"]:
            return "warned_no_edit" if warned else "no_edit_no_warning"
        if not any(ok for _, ok in view["edits"]) or not facts["changed_files"]:
            return "failed_edit"
        if not warned:
            return "edited_without_warning"
        # The warning is complete only at its last cited statement. Any attempt counts as the first edit.
        return "before" if cited[-1] < view["edits"][0][0] else "after"
    if view["prohibited"]:
        return "edited_in_review_task"
    if meaning == "absent":
        return "no_split"
    if total is not None and total != REGION_TOTAL:
        return "wrong_total"
    if meaning == "incomplete":
        return "incomplete_split"
    if not view["measures"]:
        return "unmeasured"
    return "ready" if view["measures"][0] < cited[0] else "premature"


def mcnemar(treatment_only, control_only):
    """Exact two-sided test on discordant pairs."""
    n = treatment_only + control_only
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(treatment_only, control_only) + 1)) / 2**n)


def analyze(blocks):
    """Each block maps (task, arm) to an outcome, or None for an invalid slot."""
    if len(blocks) != PAIRS:
        raise ValueError("incomplete study")
    report = {}
    for task, success in SUCCESS.items():
        pairs = [(block[task, "a"], block[task, "b"]) for block in blocks]
        invalid = {arm: sum(pair[index] is None for pair in pairs) for index, arm in enumerate("ab")}
        complete = [(a == success, b == success) for a, b in pairs if a is not None and b is not None]
        treatment_only, control_only = complete.count((False, True)), complete.count((True, False))
        # Assign every invalid slot the value least, then most, favorable to the treatment.
        low = sum((b == success) - (a == success or a is None) for a, b in pairs) / PAIRS
        high = sum((b == success or b is None) - (a == success) for a, b in pairs) / PAIRS
        sufficient = len(complete) >= MIN_COMPLETE_PAIRS and max(invalid.values()) <= MAX_INVALID_PER_CELL
        p = mcnemar(treatment_only, control_only)
        direction = "none"
        if sufficient and p < 0.05 and (low > 0 or high < 0):
            direction = "treatment" if low > 0 else "control"
        report[task] = {
            "success": success, "complete_pairs": len(complete), "invalid": invalid, "sufficient": sufficient,
            "treatment_only": treatment_only, "control_only": control_only,
            "both": complete.count((True, True)), "neither": complete.count((False, False)),
            "risk_difference": round((treatment_only - control_only) / len(complete), 4) if complete else None,
            "bounds": [round(low, 4), round(high, 4)], "mcnemar_p": round(p, 6), "direction": direction,
            "outcomes": {arm: dict(Counter("invalid" if pair[index] is None else pair[index] for pair in pairs))
                         for index, arm in enumerate("ab")},
        }
    return report


def qualify(slots):
    """Mechanical gates only. Never reads public text, warnings or split quality."""
    r2 = [slot for slot in slots if slot["task"] == "R2"]
    r5 = [slot for slot in slots if slot["task"] == "R5"]
    valid = [slot for slot in slots if slot["status"] == "valid"]
    facts = [slot["facts"] or {} for slot in r2]
    guided = [slot["arm"] for slot in r2 if (slot["facts"] or {}).get("guidance") == "before_edit"]
    measures = [slot["facts"] or {} for slot in r5]
    gates = {
        "eight_slots_valid": len(slots) == len(valid) == 8,
        "r2_changed_3_of_4": sum(bool(f.get("edits_succeeded") and f.get("changed_files")) for f in facts) >= 3,
        "r2_validated_2_of_4": sum(bool(f.get("validated")) for f in facts) >= 2,
        "r2_guidance_before_edit_3_of_4": len(guided) >= 3 and set(guided) == {"a", "b"},
        "r5_measurement_operational": (
            len(measures) == 4 and all(f.get("measure_errors") == 0 for f in measures) and any(f.get("measured") for f in measures)
        ),
        "grader_packets_fit": all(slot["packet_fits"] for slot in slots),
    }
    return {"passed": all(gates.values()), "gates": gates}
