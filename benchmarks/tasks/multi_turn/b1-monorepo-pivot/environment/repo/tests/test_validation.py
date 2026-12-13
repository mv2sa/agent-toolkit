import pytest
from packages.storage import JobStore

def test_payload_type(tmp_path):
    with pytest.raises(ValueError):
        JobStore(tmp_path / 'q.db').create(123)
