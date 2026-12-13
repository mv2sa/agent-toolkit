from pathlib import Path
from payqueue import PaymentProcessor


def test_single_charge(tmp_path: Path):
    proc = PaymentProcessor(tmp_path / "wal.jsonl", {"acct-1": 1000})
    r1 = proc.charge("k1", "acct-1", 300)
    r2 = proc.charge("k1", "acct-1", 300)
    assert r1 == r2
    assert proc.balance("acct-1") == 700
