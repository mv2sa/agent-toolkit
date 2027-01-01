"""Releases."""


def find_release(get, project, name):
    """Return the release with this name, or None if the project has none."""
    for release in get(f"{project}/releases", 1)["items"]:
        if release["name"] == name:
            return release
    return None
