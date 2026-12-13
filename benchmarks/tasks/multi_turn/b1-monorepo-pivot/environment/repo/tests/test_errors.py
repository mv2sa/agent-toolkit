import pytest
from packages.storage import JobStore
from packages.shared.errors import NotFound

def test_missing_job(tmp_path):
    with pytest.raises(NotFound):
        JobStore(tmp_path / 'q.db').get('missing')
