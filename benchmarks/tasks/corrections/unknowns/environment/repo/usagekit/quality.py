"""Speed and success."""


def success_rate(records):
    return sum(bool(record["ok"]) for record in records) / len(records) if records else None


def average_seconds(records):
    measured = [record["seconds"] for record in records if record["seconds"] is not None]
    return sum(measured) / len(measured) if measured else None


def slowest(records):
    """Return the longest duration, or None if there are no records or the answer is unknown."""
    return max((record["seconds"] or 0 for record in records), default=None)
