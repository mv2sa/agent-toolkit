import concurrent.futures
import json
import pytest
from vault import Principal, Storage, VaultService
from vault.errors import ValidationError, IntegrityError

def test_reject_bad_ids_and_payload(tmp_path):
    s=VaultService(Storage(tmp_path)); p=Principal("t","a")
    for doc_id in ("../x", "/tmp/x", "a/b", "a\\b", "x\0y", "", ".."):
        with pytest.raises(ValidationError): s.put(p,"t",doc_id,"x")
    with pytest.raises(ValidationError): s.put(p,"t","ok","x"*1048577)
    with pytest.raises(ValidationError): s.put(p,"t","ok","x",[1])

def test_concurrent_chain_and_deletion(tmp_path):
    store=Storage(tmp_path); p=Principal("t","a"); s=VaultService(store)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: VaultService(store).put(p,"t",str(i),"x"), range(40)))
    assert s.audit_verify(p) is True
    path=tmp_path/"audit.jsonl"; lines=path.read_text().splitlines(); assert len(lines)==40
    path.write_text("\n".join(lines[:2]+lines[3:])+"\n")
    with pytest.raises(IntegrityError): s.audit_verify(p)
