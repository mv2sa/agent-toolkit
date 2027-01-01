from scheduler.queue import find, next_job, ordered
from scheduler.waiting import wait_seconds

JOBS = [{"id": "a", "priority": 2, "paused": False}, {"id": "b", "priority": 1, "paused": False}]


def test_everyday_use():
    assert [job["id"] for job in ordered(JOBS)] == ["b", "a"]
    assert next_job(JOBS)["id"] == "b" and find(JOBS, "a")["priority"] == 2
    assert [wait_seconds(failures) for failures in range(4)] == [0, 1, 2, 4]
