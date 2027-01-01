from tracker.changes import label_names, latest_review, list_files
from tracker.commits import list_commits
from tracker.issues import count_open, list_comments, list_issues
from tracker.people import is_member, list_members, list_teams
from tracker.releases import find_release


def one_page(*items):
    return lambda path, page: {"items": list(items), "next": None}


def test_short_lists():
    issues = [{"id": 1, "open": True}, {"id": 2, "open": False}]
    assert list_issues(one_page(*issues), "p") == issues
    assert count_open(one_page(*issues), "p") == 1
    for read in (list_comments, list_members, list_teams, list_files, list_commits):
        assert read(one_page("a", "b"), "p") == ["a", "b"]
    assert is_member(one_page("ann"), "p", "ann")
    assert latest_review(one_page("old", "new"), "c") == "new"
    assert label_names(one_page("b", "a"), "c") == ["a", "b"]
    assert find_release(one_page({"name": "v1"}), "p", "v1") == {"name": "v1"}
