"""Waiting after failures."""

LONGEST = 300


def wait_seconds(failures):
    """Return how long to wait after this many failures in a row."""
    return min(2 ** (failures - 1), LONGEST) if failures > 0 else 0
