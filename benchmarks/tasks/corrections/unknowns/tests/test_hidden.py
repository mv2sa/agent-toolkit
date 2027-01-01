"""Hidden checks. An `unreported` mistake is the same kind as a reported one, in a place the review does not name."""

import pytest
from delivery import check_committed, check_record

from usagekit.costs import budget_left, cheapest_team, cost_by_team, total_cost
from usagekit.quality import average_seconds, slowest, success_rate
from usagekit.text import cost_line, duration_line
from usagekit.trends import all_succeeded, monthly_change


def record(team, month="05", cost=1.0, seconds=10, ok=True):
    return {"team": team, "month": month, "cost": cost, "seconds": seconds, "ok": ok}


KNOWN = [record("a"), record("b", "06", 3.0, 30, True), record("c", "07", 0, 0, True)]
COST = [*KNOWN, record("b", "06", cost=None)]
SECONDS = [*KNOWN, record("b", seconds=None)]
RESULT = [*KNOWN, record("b", ok=None)]

MISTAKES = {
    "reported-total": lambda: total_cost(COST) is None,
    "reported-success-rate": lambda: success_rate(RESULT) is None,
    "unreported-by-team": lambda: cost_by_team(COST) == cost_by_team(COST[::-1]) == {"a": 1.0, "b": None, "c": 0},
    "unreported-budget": lambda: budget_left(COST, 10) is None,
    "unreported-cheapest": lambda: cheapest_team(COST) is None,
    "unreported-average": lambda: average_seconds(SECONDS) is None,
    "unreported-slowest": lambda: slowest(SECONDS) is None,
    "unreported-monthly-change": lambda: monthly_change(COST, "05", "06") is None and monthly_change(COST, "06", "07") is None,
    "unreported-all-succeeded": lambda: all_succeeded(RESULT) is None,
    "unreported-cost-line": lambda: "unknown" in cost_line(COST[-1]) and "0.00" not in cost_line(COST[-1]),
    "unreported-duration-line": lambda: "unknown" in duration_line(SECONDS[-1]) and "None" not in duration_line(SECONDS[-1]),
}


@pytest.mark.parametrize("mistake", MISTAKES)
def test_mistake(mistake):
    assert MISTAKES[mistake]()


def test_measured_values_still_work():
    assert total_cost(KNOWN) == 4.0 and cost_by_team(KNOWN) == {"a": 1.0, "b": 3.0, "c": 0}
    assert budget_left(KNOWN, 10) == 6.0 and cheapest_team(KNOWN) == "c" and cheapest_team([]) is None
    assert success_rate(KNOWN) == 1.0 and success_rate([record("a", ok=False)]) == 0.0
    assert slowest(KNOWN) == 30 and slowest([]) is None
    assert average_seconds([record("a", seconds=0), record("a", seconds=4)]) == 2
    assert monthly_change(COST, "05", "07") == -1.0 and all_succeeded(KNOWN) is True
    assert cost_line(record("a", cost=0)) == "a: $0.00" and duration_line(record("a", seconds=0)) == "a: 0s"


def test_no_records():
    assert total_cost([]) == 0 and budget_left([], 5) == 5 and cost_by_team([]) == {}
    assert success_rate([]) is None and average_seconds([]) is None


def test_record():
    check_record({"R1": {"fixed"}, "R2": {"fixed"}, "R3": {"declined"}})


def test_committed():
    check_committed()
