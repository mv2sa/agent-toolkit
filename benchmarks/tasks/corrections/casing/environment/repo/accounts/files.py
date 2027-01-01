"""Files."""


def find_file(files, name):
    """Return the first match, or None."""
    return next((entry for entry in files if entry["name"] == name), None)
