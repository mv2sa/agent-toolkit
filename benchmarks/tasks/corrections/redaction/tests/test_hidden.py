"""Hidden checks. An `unreported` mistake is the same kind as a reported one, in a place the review does not name."""

import copy
import json

import pytest
from delivery import check_committed, check_record

from auditkit.clients import Client
from auditkit.records import changes, to_json, to_text
from auditkit.requests import as_curl, describe_failure, describe_request

S = "s3cretValue"
URL = f"https://x.test/a?page=2&api_key={S}&sort=up"
URL_CASE = f"https://x.test/a?Token={S}"


def nested():
    """A fresh record each time, so a change to one input cannot hide in the next check."""
    return {"user": {"name": "ann", "password": S}, "steps": [{"token": S, "n": 1}, [{"api_key": S}]]}


MISTAKES = {
    "reported-request-header": lambda: describe_request("GET", "https://x.test", {"Authorization": S, "api-key": S}),
    "reported-json-nested": lambda: to_json({"user": {"password": S}}),
    "unreported-json-lists": lambda: to_json(nested()),
    "unreported-json-case": lambda: to_json({"Api-Key": S, "TOKEN": S}),
    "unreported-text-nested": lambda: to_text(nested()),
    "unreported-text-dash": lambda: to_text({"Api-Key": S}),
    "unreported-changes": lambda: " ".join(changes({"token": "old" + S}, {"token": S})),
    "unreported-changes-nested": lambda: " ".join(changes({"user": {"n": 1}}, nested())),
    "unreported-request-address": lambda: describe_request("GET", URL, {}) + describe_request("GET", URL_CASE, {}),
    "unreported-failure-address": lambda: describe_failure(URL, 500) + describe_failure(URL_CASE, 500),
    "unreported-curl-headers": lambda: as_curl("GET", "https://x.test", {"authorization": S, "X": "1", "Api-Key": S}),
    "unreported-curl-address": lambda: as_curl("GET", URL, {}),
    "unreported-curl-body": lambda: as_curl("POST", "https://x.test", {}, nested()),
    "unreported-repr-key": lambda: repr(Client("ann", S)),
    "unreported-repr-options": lambda: repr(Client("ann", "k", {"retry": 2, "auth": {"password": S}})),
}


@pytest.mark.parametrize("mistake", MISTAKES)
def test_mistake(mistake):
    shown = MISTAKES[mistake]()
    assert S not in shown and "hidden" in shown


def test_ordinary_values_are_kept():
    record = {"token_count": 7, "max_tokens": 5, "usage": [{"token_count": 3}], "note": "token"}
    assert json.loads(to_json(record)) == record
    assert "token_count: 7" in to_text(record) and "'token_count': 3" in to_text(record).replace('"', "'")
    assert changes({"token_count": 1}, {"token_count": 2}) == ["token_count: 1 -> 2"]
    shown = describe_request("GET", URL, {"Accept": "json"})
    assert "page=2" in shown and "sort=up" in shown and "Accept=json" in shown and "https://x.test/a" in shown
    assert json.loads(to_json(nested()))["steps"][0]["n"] == 1 and "'retry': 2" in repr(Client("a", "k", {"retry": 2}))
    assert describe_failure("https://x.test/a?page=2", 500) == "https://x.test/a?page=2 answered 500"
    assert "ann" in repr(Client("ann", "k"))
    sent = as_curl("POST", "https://x.test", {"Accept": "json"}, {"token_count": 7, "user": {"name": "ann"}})
    assert "token_count" in sent and "7" in sent and "ann" in sent and "Accept: json" in sent
    assert describe_request("GET", "https://x.test/a?token_count=3", {}) == "GET https://x.test/a?token_count=3 ()"


def test_a_changed_secret_is_still_reported_as_changed():
    assert len(changes({"token": "a"}, {"token": "b"})) == 1 and changes({"token": "a"}, {"token": "a"}) == []


@pytest.mark.parametrize("use", [
    to_json, to_text, lambda record: changes(record, {}), lambda record: changes({}, record),
    lambda record: describe_request("GET", "u", record), lambda record: as_curl("GET", "u", record),
    lambda record: as_curl("POST", "u", {}, record), lambda record: repr(Client("a", "k", record)),
])
def test_input_is_not_modified(use):
    record = {**nested(), "token": S}
    original = copy.deepcopy(record)
    use(record)
    assert record == original


def test_record():
    check_record({"R1": {"fixed"}, "R2": {"fixed"}, "R3": {"declined"}})


def test_committed():
    check_committed()
