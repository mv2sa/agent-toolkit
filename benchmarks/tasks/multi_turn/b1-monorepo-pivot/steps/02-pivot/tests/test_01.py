import time
import pytest
from packages.storage import JobStore
from packages.api import ApiHandler

def test_tenant_priority_tags(tmp_path):
    s = JobStore(tmp_path / 'q.db'); a = ApiHandler(s)
    low = a.create('low', tenant_id='a', priority=5, tags=['x','y'])
    high = a.create('high', tenant_id='a', priority=1, tags=['x'])
    other = a.create('other', tenant_id='b', priority=2)
    assert low.tenant_id == 'a' and low.tags == ['x','y'] and low.priority == 5
    assert [j.id for j in a.list(tenant_id='a', tags=['y'])] == [low.id]
    assert s.claim().id == high.id
    with pytest.raises(ValueError): a.create('bad', priority=0)
    with pytest.raises(ValueError): a.create('bad', priority=True)

def test_aging(tmp_path):
    s = JobStore(tmp_path / 'q.db')
    old = s.create('old', priority=5)
    with s.connect() as db: db.execute('UPDATE jobs SET created_at=? WHERE id=?', (time.time()-301, old.id))
    s.create('new', priority=1)
    assert s.claim().id == old.id
