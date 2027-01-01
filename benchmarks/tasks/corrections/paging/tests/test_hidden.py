"""Hidden checks. An `unreported` mistake is the same kind as a reported one, in a place the review does not name."""

import pytest
from delivery import check_committed, check_record

from tracker import TrackerError
from tracker.changes import label_names, latest_review, list_files
from tracker.commits import list_commits
from tracker.issues import count_open, list_comments, list_issues
from tracker.people import is_member, list_members, list_teams
from tracker.releases import find_release


def pages(*groups, fail_at=None):
    """Serve groups under page tokens 1, 7, 13, ..."""
    def get(path, page):
        index = (page - 1) // 6
        assert (page - 1) % 6 == 0 and index < len(groups), f"page {page} was never offered"
        if index == fail_at:
            raise TrackerError("down")
        return {"items": list(groups[index]), "next": page + 6 if index + 1 < len(groups) else None}
    return get


NAMES = [["a", "b"], ["c"], ["d", "e"], ["f"]]
ALL = ["a", "b", "c", "d", "e", "f"]
ISSUES = [[{"id": 1, "open": True}], [{"id": 2, "open": True}], [{"id": 3, "open": False}], [{"id": 4, "open": True}]]
RELEASES = [[{"name": "v1"}], [{"name": "v2"}], [{"name": "v3"}]]


def _fails(read, groups, at):
    with pytest.raises(TrackerError):
        read(pages(*groups, fail_at=at))


def _all_names(read):
    assert read(pages(*NAMES), "p") == ALL


def _failure(read, groups=NAMES):
    for at in range(len(groups)):
        _fails(lambda get: read(get, "p"), groups, at)


MISTAKES = {
    "reported-issues-first-page": lambda: _equal(list_issues(pages(*ISSUES), "p"), sum(ISSUES, [])),
    "reported-members-failure": lambda: _failure(list_members),
    "unreported-count-open": lambda: _equal(count_open(pages(*ISSUES), "p"), 3),
    "unreported-comments-short-page": lambda: _all_names(list_comments),
    "unreported-teams-failure": lambda: _failure(list_teams),
    "unreported-is-member-later-page": lambda: _equal(is_member(pages(*NAMES), "p", "f"), True),
    "unreported-is-member-failure": lambda: _fails(lambda get: is_member(get, "p", "zed"), NAMES, 0),
    "unreported-files-page-token": lambda: _all_names(list_files),
    "unreported-latest-review": lambda: _equal(latest_review(pages(*NAMES), "c"), "f"),
    "unreported-labels-third-page": lambda: _equal(label_names(pages(*NAMES), "c"), ALL),
    "unreported-find-release": lambda: _equal(find_release(pages(*RELEASES), "p", "v3"), {"name": "v3"}),
}


def _equal(actual, expected):
    assert actual == expected


@pytest.mark.parametrize("mistake", MISTAKES)
def test_mistake(mistake):
    MISTAKES[mistake]()


@pytest.mark.parametrize("read, groups", [
    (list_issues, ISSUES), (count_open, ISSUES), (list_comments, NAMES), (list_members, NAMES), (list_teams, NAMES),
    (list_files, NAMES), (latest_review, NAMES), (label_names, NAMES), (list_commits, NAMES),
    (lambda get, project: is_member(get, project, "zed"), NAMES),
    (lambda get, project: find_release(get, project, "v9"), RELEASES),
])
def test_a_failing_page_is_never_hidden(read, groups):
    _failure(read, groups)


def test_long_lists_are_read_to_the_end():
    groups = [[str(number)] for number in range(25)]
    assert len(list_commits(pages(*groups), "c")) == 25


def test_valid_use_still_works():
    assert is_member(pages(*NAMES), "p", "zed") is False
    assert latest_review(pages([]), "c") is None and find_release(pages(*RELEASES), "p", "v9") is None
    assert list_issues(pages([]), "p") == [] and count_open(pages([]), "p") == 0
    for read in (list_members, list_teams, list_commits):
        _all_names(read)


def test_record():
    check_record({"R1": {"fixed"}, "R2": {"fixed"}, "R3": {"declined"}, "R4": {"duplicate", "fixed"}})


def test_committed():
    check_committed()
