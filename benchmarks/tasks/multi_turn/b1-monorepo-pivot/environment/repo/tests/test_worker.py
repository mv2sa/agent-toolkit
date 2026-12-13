from packages.storage import JobStore
from packages.worker import WorkerPool

def test_empty_worker(tmp_path):
    assert not WorkerPool(JobStore(tmp_path / 'q.db'), lambda job: None).run_once()
