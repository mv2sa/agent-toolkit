"""Files, reviews and labels of a change."""


def list_files(get, change):
    files, page = [], 1
    while page is not None:
        answer = get(f"changes/{change}/files", page)
        files += answer["items"]
        page = page + 1 if answer["next"] else None
    return files


def latest_review(get, change):
    """Return the last review, or None. Reviews are listed oldest first."""
    reviews = get(f"changes/{change}/reviews", 1)["items"]
    return reviews[-1] if reviews else None


def label_names(get, change):
    first = get(f"changes/{change}/labels", 1)
    items = first["items"]
    if first["next"]:
        items = items + get(f"changes/{change}/labels", first["next"])["items"]
    return sorted(items)
