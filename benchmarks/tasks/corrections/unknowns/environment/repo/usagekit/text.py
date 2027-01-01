"""Text output."""


def cost_line(record):
    return f"{record['team']}: ${record['cost'] or 0:.2f}"


def duration_line(record):
    return f"{record['team']}: {record['seconds']}s"
