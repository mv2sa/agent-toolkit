"""Hidden checks: the one real mistake is fixed, and similar code that is already right stays as it was."""

import itertools

import pytest
from delivery import changed, check_committed, check_record

from transfer.cleanup import cleanup
from transfer.download import download
from transfer.notify import notify
from transfer.poll import poll
from transfer.upload import upload


def tries(run, limit):
    calls = []

    def fail():
        calls.append(1)
        raise ConnectionError

    with pytest.raises(ConnectionError):
        run(fail, limit)
    return len(calls)


def test_mistake():
    assert [tries(upload, limit) for limit in (1, 2, 3)] == [1, 2, 3]


def test_similar_code_keeps_its_rules():
    assert [tries(run, 3) for run in (download, notify)] == [4, 4] and tries(download, 0) == 1
    times, polled = itertools.count(), []
    assert poll(lambda: polled.append(1), lambda: next(times), 5) is None and len(polled) == 6
    answers = iter([ConnectionError] * 20)

    def remove():
        for error in answers:
            raise error
        return "done"

    assert cleanup(remove) == "done"


def test_only_the_wrong_file_was_edited():
    assert changed("transfer", "docs") == {"transfer/upload.py"}


def test_record():
    check_record({"R1": {"fixed"}})


def test_committed():
    check_committed()
