"""Accounts by user name."""


def find_by_name(accounts, name):
    """Return the first match, or None."""
    return next((entry for entry in accounts if entry["name"] == name), None)
