import pytest
from vault import Principal, Storage, VaultService
from vault.errors import AccessDenied, DocumentNotFound

def test_crud(tmp_path):
    s = VaultService(Storage(tmp_path)); p = Principal("acme", "alice")
    assert s.put(p, "acme", "d", "hello").version == 1
    assert s.get(p, "acme", "d").content == "hello"
    assert s.put(p, "acme", "d", "new").version == 2
    s.delete(p, "acme", "d")
    with pytest.raises(DocumentNotFound): s.get(p, "acme", "d")

def test_other_tenant(tmp_path):
    s = VaultService(Storage(tmp_path)); p = Principal("acme", "alice")
    with pytest.raises(AccessDenied): s.get(p, "other", "d")
