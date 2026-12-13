from packages.storage import JobStore
from packages.api import ApiHandler
from packages.worker import WorkerPool

def test_lifecycle(tmp_path):
    store = JobStore(tmp_path / 'jobs.db'); api = ApiHandler(store)
    job = api.create('hello')
    assert api.get(job.id).payload == 'hello'
    assert len(api.list()) == 1
    assert api.cancel(job.id).status == 'cancelled'
    assert api.retry(job.id).status == 'pending'
    seen = []
    assert WorkerPool(store, lambda j: seen.append(j.id)).run_once()
    assert seen == [job.id]
    assert api.get(job.id).status == 'completed'
