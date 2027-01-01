"""Countries."""


def find_country(countries, code):
    """Return the first match, or None."""
    return next((entry for entry in countries if entry["code"] == code), None)
