"""Accounts by email."""


def find_by_email(accounts, email):
    """Return the first match, or None."""
    return next((entry for entry in accounts if entry["email"] == email), None)
