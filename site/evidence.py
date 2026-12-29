"""Small adapters between pinned public benchmark summaries and Field Notes."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Figure:
    title: str
    unit: str
    # Each row carries a numeric value for the bar and a label for readers.
    rows: list[tuple[str, float, str]]


def gaia_review(data):
    checklist, panel = "arm_c_flat_checks", "arm_d_7subagents"
    arms = [("Checklist", checklist), ("Prompted to delegate", panel)]
    review, repair = data["track1_by_arm"], data["track2_by_arm"]
    prices = {arm: review[arm]["total_billed_usd"] / review[arm]["passes"] for _, arm in arms}
    metrics = {
        "check_passes": review[checklist]["passes"],
        "check_trials": review[checklist]["valid_n"],
        "panel_trials": review[panel]["valid_n"],
        "saving": round(100 * (1 - prices[checklist] / prices[panel])),
        "skipped": data["arm_d_delegation_breakdown"]["zero_delegation"]["valid_n"],
        "repair_trials": repair[checklist]["valid_n"],
    }
    figures = {
        "review": Figure("Cost per passing review", "USD per pass", [
            (name, prices[arm], f"${prices[arm]:.3f}") for name, arm in arms
        ]),
        "repair": Figure("Verified repairs", "Passes / trials", [
            (name, repair[arm]["pass_rate"], f'{repair[arm]["passes"]}/{repair[arm]["valid_n"]}')
            for name, arm in arms
        ]),
    }
    return metrics, figures, data["models"]


def docs_access(data):
    rows = []
    metrics = {}
    for name, arm, key in [
        ("Web access", "control_native_web", "web_record"),
        ("Web + Context7", "arm_context7", "context_record"),
    ]:
        results = [model[arm] for model in data["summary"].values()]
        passes = sum(row["d1_d3_passes"] for row in results)
        total = sum(row["d1_d3_total"] for row in results)
        metrics[key] = f"{passes}/{total}"
        rows.append((name, passes / total, metrics[key]))
    return metrics, {"docs": Figure("Documentation trials passed", "Passes / trials", rows)}, data["models"]


ADAPTERS = {"gaia_review": gaia_review, "docs_access": docs_access}
