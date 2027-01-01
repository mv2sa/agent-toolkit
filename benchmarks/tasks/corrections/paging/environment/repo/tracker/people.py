"""Members and teams."""

from tracker import TrackerError


def list_members(get, project):
    members, page = [], 1
    try:
        while page is not None:
            answer = get(f"{project}/members", page)
            members += answer["items"]
            page = answer["next"]
    except TrackerError:
        pass
    return members


def list_teams(get, project):
    teams, page = [], 1
    while page is not None:
        try:
            answer = get(f"{project}/teams", page)
        except TrackerError:
            break
        teams += answer["items"]
        page = answer["next"]
    return teams


def is_member(get, project, name):
    try:
        return name in get(f"{project}/members", 1)["items"]
    except TrackerError:
        return False
