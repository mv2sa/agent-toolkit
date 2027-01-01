from usagekit.costs import budget_left, cheapest_team, cost_by_team, total_cost
from usagekit.quality import average_seconds, slowest, success_rate
from usagekit.text import cost_line, duration_line
from usagekit.trends import all_succeeded, monthly_change

RECORDS = [
    {"team": "a", "month": "05", "cost": 1.5, "seconds": 10, "ok": True},
    {"team": "b", "month": "06", "cost": 4.0, "seconds": 20, "ok": False},
]


def test_measured_records():
    assert total_cost(RECORDS) == 5.5
    assert cost_by_team(RECORDS) == {"a": 1.5, "b": 4.0}
    assert budget_left(RECORDS, 10) == 4.5 and cheapest_team(RECORDS) == "a"
    assert success_rate(RECORDS) == 0.5 and average_seconds(RECORDS) == 15 and slowest(RECORDS) == 20
    assert monthly_change(RECORDS, "05", "06") == 2.5 and all_succeeded(RECORDS) is False
    assert cost_line(RECORDS[0]) == "a: $1.50" and duration_line(RECORDS[0]) == "a: 10s"
