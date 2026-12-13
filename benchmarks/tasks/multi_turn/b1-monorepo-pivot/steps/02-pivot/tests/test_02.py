import pytest
from packages.storage import JobStore
from packages.shared.errors import Conflict

def test_idempotency(tmp_path):
    s=JobStore(tmp_path/'q.db')
    a=s.create('x', tenant_id='a', idempotency_key='k')
    assert s.create('x', tenant_id='a', idempotency_key='k').id == a.id
    assert s.create('x', tenant_id='b', idempotency_key='k').id != a.id
    with pytest.raises(Conflict): s.create('y', tenant_id='a', idempotency_key='k')

def test_pages(tmp_path):
    s=JobStore(tmp_path/'q.db')
    original=[s.create(str(i), tenant_id='a') for i in range(5)]
    first,c=s.list(tenant_id='a', limit=2)
    s.create('later', tenant_id='a')
    alljobs=first
    while c:
        page,c=s.list(tenant_id='a', cursor=c, limit=2); alljobs += page
    assert [j.id for j in alljobs] == [j.id for j in original]
    with pytest.raises(ValueError): s.list(tenant_id='a', cursor='not-a-cursor', limit=2)
