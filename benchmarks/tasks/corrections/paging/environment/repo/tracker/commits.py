"""Commits of a change."""


def list_commits(get, change):
    commits, page = [], 1
    while page is not None:
        answer = get(f"changes/{change}/commits", page)
        commits += answer["items"]
        page = answer["next"]
    return commits
