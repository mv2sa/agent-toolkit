import pytest
from packages.storage import JobStore
from packages.api import ApiHandler
from packages.shared.errors import NotFound

def test_isolation(tmp_path):
    s=JobStore(tmp_path/'q.db'); a=ApiHandler(s)
    j=a.create('secret', tenant_id='other')
    assert a.list() == []
    for method in (a.get,a.cancel,a.retry):
        with pytest.raises(NotFound): method(j.id)
        with pytest.raises(NotFound): method(j.id, tenant_id='default')
    assert a.get(j.id, tenant_id='other').payload == 'secret'

def test_invalid_inputs(tmp_path):
    a=ApiHandler(JobStore(tmp_path/'q.db'))
    for kwargs in ({'tenant_id':None},{'priority':False},{'tags':'abc'},{'tags':[1]}):
        with pytest.raises(ValueError): a.create('x', **kwargs)
    with pytest.raises(ValueError): a.list(cursor='garbage', limit=1)
