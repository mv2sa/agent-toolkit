"""Waiting for a result."""


def poll(check, clock, deadline):
    """Return the first result, or None after the deadline."""
    while clock() <= deadline:
        result = check()
        if result is not None:
            return result
    return None
