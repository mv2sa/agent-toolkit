import concurrent.futures
import json
import pytest
from vault import Principal, Storage, VaultService
from vault.errors import AccessDenied

def test_tenant_boundary(tmp_path):
    s=VaultService(Storage(tmp_path)); a=Principal("acme", "a"); b=Principal("acme-corp", "b")
    s.put(b,"acme-corp","x","secret")
    with pytest.raises(AccessDenied): s.get(a,"acme-corp","x")
    with pytest.raises(AccessDenied): s.put(a,"acme-corp","x","bad")

def test_unicode_and_order(tmp_path):
    from vault.codec import checksum
    assert checksum({"z":"e\u0301","a":1}) == checksum({"a":1,"z":"é"})
    store=Storage(tmp_path); s=VaultService(store); p=Principal("t","a")
    s.put(p,"t","x","e\u0301",{"z":1,"a":2})
    assert VaultService(store).get(p,"t","x").content in ("é","e\u0301")

def test_concurrent_versions(tmp_path):
    store=Storage(tmp_path); p=Principal("t","a")
    def write(i): return VaultService(store).put(p,"t","x",str(i)).version
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool: versions=list(pool.map(write, range(40)))
    assert sorted(versions)==list(range(1,41))
