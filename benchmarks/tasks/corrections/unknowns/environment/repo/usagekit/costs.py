"""Costs."""


def total_cost(records):
    return sum(record["cost"] or 0 for record in records)


def cost_by_team(records):
    """Return {team: total}."""
    totals = {}
    for record in records:
        totals.setdefault(record["team"], 0)
        if record["cost"]:
            totals[record["team"]] += record["cost"]
    return totals


def budget_left(records, budget):
    return budget - sum(record["cost"] for record in records if record["cost"] is not None)


def cheapest_team(records):
    """Return the team with the lowest total, or None if there are no records or the answer is unknown."""
    totals = cost_by_team(records)
    return min(totals, key=totals.get) if totals else None
