import time
from concurrent.futures import ThreadPoolExecutor
from packages.storage import JobStore

def test_claim_contention(tmp_path):
    s=JobStore(tmp_path/'q.db'); s.create('x')
    with ThreadPoolExecutor(max_workers=12) as pool:
        results=list(pool.map(lambda _: s.claim(), range(12)))
    assert sum(x is not None for x in results)==1

def test_lease_and_cancel(tmp_path):
    s=JobStore(tmp_path/'q.db'); j=s.create('x')
    first=s.claim(lease_seconds=.05); time.sleep(.1)
    second=s.claim(lease_seconds=5)
    assert second.id == j.id and first.lease_token != second.lease_token
    s.complete(j.id, first.lease_token)
    assert s.get(j.id).status == 'running'
    s.cancel(j.id); s.complete(j.id, second.lease_token)
    assert s.get(j.id).status == 'cancelled'
