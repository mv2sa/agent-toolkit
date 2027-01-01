"""Changes between months."""


def monthly_change(records, before, after):
    """Return the cost of month `after` minus the cost of month `before`."""
    def month(name):
        return sum(record.get("cost") or 0 for record in records if record["month"] == name)
    return month(after) - month(before)


def all_succeeded(records):
    return not any(record["ok"] is False for record in records)
