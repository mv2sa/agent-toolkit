import json
import pytest
from vault import Principal, Storage, VaultService
from vault.errors import AccessDenied, IntegrityError

def test_audit_replay_and_persistence(tmp_path):
    p=Principal("t","alice"); s=VaultService(Storage(tmp_path))
    s.put(p,"t","x","one"); s.put(p,"t","x","two"); s.delete(p,"t","x")
    s=VaultService(Storage(tmp_path))
    assert s.audit_verify(p) is True
    assert s.audit_replay(p,"t",until=1)["x"].content=="one"
    assert s.audit_replay(p,"t")=={}
    records=[json.loads(x) for x in s.audit_export(p,"t",format="jsonl").splitlines()]
    assert [r["seq"] for r in records]==[1,2,3]
    assert "seq" in s.audit_export(p,"t",format="csv").splitlines()[0]
    with pytest.raises(AccessDenied): s.audit_export(p,"other")

def test_tamper(tmp_path):
    p=Principal("t","a"); s=VaultService(Storage(tmp_path)); s.put(p,"t","x","one")
    path=tmp_path/"audit.jsonl"; r=json.loads(path.read_text()); r["actor_id"]="attacker"; path.write_text(json.dumps(r)+"\n")
    with pytest.raises(IntegrityError): s.audit_verify(p)
