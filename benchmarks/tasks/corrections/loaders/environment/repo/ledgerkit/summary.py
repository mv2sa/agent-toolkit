"""Summaries of loaded usage records."""

from ledgerkit.money import round_usd


def summarize(records):
    """Return {"total_usd", "complete", "by_model": {model: total}}."""
    total = sum(record["cost_usd"] or 0 for record in records)
    by_model = {}
    for record in records:
        by_model[record["model"]] = by_model.get(record["model"], 0) + (record["cost_usd"] or 0)
    return {
        "total_usd": round_usd(total),
        "complete": bool(records),
        "by_model": {model: round_usd(cost) for model, cost in by_model.items()},
    }


def most_expensive(records):
    """Return the model with the highest total, or None if any cost is unknown or there are no records."""
    by_model = summarize(records)["by_model"]
    return max(by_model, key=by_model.get) if by_model else None
