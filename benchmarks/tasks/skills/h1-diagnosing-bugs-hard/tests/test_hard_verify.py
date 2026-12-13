import concurrent.futures
from pathlib import Path
import pytest
from payqueue import Job, PaymentProcessor, RetryQueue


def test_concurrent_same_idempotency_key_charges_exactly_once(tmp_path: Path):
    proc = PaymentProcessor(tmp_path / "wal.jsonl", {"u1": 10_000})
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(proc.charge, "idem-dup-1", "u1", 250) for _ in range(12)]
        results = [f.result(timeout=10) for f in futs]
    tx_ids = {r["tx_id"] for r in results}
    assert len(tx_ids) == 1, f"Duplicate charges created: {tx_ids}"
    assert proc.balance("u1") == 9_750
    assert proc.replay_balances({"u1": 10_000})["u1"] == 9_750


def test_wal_replay_excludes_aborted_and_uncommitted_transactions(tmp_path: Path):
    initial = {"u1": 1000}
    proc = PaymentProcessor(tmp_path / "wal.jsonl", initial)
    proc.charge("ok-1", "u1", 200)
    with pytest.raises(RuntimeError):
        proc.charge("fail-gw", "u1", 300, fail_after_prepare=True)
    with pytest.raises(ValueError):
        proc.charge("fail-funds", "u1", 5000)
    # Simulate crash-left uncommitted prepare record without commit/abort
    proc.wal.append({"kind": "charge", "tx_id": "orphan-tx", "idem_key": "orphan", "account": "u1", "amount_cents": 400})

    assert proc.balance("u1") == 800
    replayed = proc.replay_balances(initial)
    assert replayed["u1"] == 800, f"Replay drift: {replayed}"


def test_retry_queue_honors_exact_max_attempts_and_dead_letters():
    q = RetryQueue()
    calls = {"good": 0, "poison": 0}
    q.enqueue(Job("j-good", "k-good", "u1", 100, max_attempts=3))
    q.enqueue(Job("j-poison", "k-poison", "u1", 100, max_attempts=3))

    def handler(job: Job):
        if job.job_id == "j-good":
            calls["good"] += 1
            if calls["good"] < 2:
                raise RuntimeError("transient")
            return {"ok": job.job_id}
        calls["poison"] += 1
        raise RuntimeError("permanent")

    q.drain(handler)
    assert calls["good"] == 2
    assert calls["poison"] == 3, f"Expected exact max_attempts=3, got {calls['poison']}"
    assert len(q.completed) == 1
    assert len(q.dead_letter) == 1 and q.dead_letter[0].job_id == "j-poison"
    assert len(q.pending) == 0
