import json

from auditkit.clients import Client
from auditkit.records import changes, to_json, to_text
from auditkit.requests import as_curl, describe_failure, describe_request


def test_ordinary_values_are_kept():
    record = {"model": "m", "token": "s3cret", "max_tokens": 5}
    assert json.loads(to_json(record)) == {"model": "m", "token": "[hidden]", "max_tokens": 5}
    assert to_text(record) == "model: m\ntoken: [hidden]\nmax_tokens: 5"
    assert changes({"a": 1}, {"a": 2}) == ["a: 1 -> 2"]
    assert describe_request("GET", "https://x.test/a?page=2", {"Accept": "json"}) == "GET https://x.test/a?page=2 (Accept=json)"
    assert describe_failure("https://x.test/a", 500) == "https://x.test/a answered 500"
    assert as_curl("GET", "https://x.test/a", {"Accept": "json"}) == "curl -X GET https://x.test/a -H 'Accept: json'"
    assert "name='ann'" in repr(Client("ann", "k"))
