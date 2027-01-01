"""Issues and their comments."""


def list_issues(get, project):
    return get(f"{project}/issues", 1)["items"]


def count_open(get, project):
    return sum(issue["open"] for issue in get(f"{project}/issues", 1)["items"])


def list_comments(get, issue):
    comments, page = [], 1
    while True:
        answer = get(f"issues/{issue}/comments", page)
        comments += answer["items"]
        if not answer["next"] or len(answer["items"]) < 2:
            return comments
        page = answer["next"]
