import concurrent.futures
import threading
import time
import pytest
from mvcc import MVCCStore, SerializationError


def test_prevents_classic_write_skew():
    # Two doctors on call: invariant sum(on_call) >= 1
    store = MVCCStore({"doc:alice": 1, "doc:bob": 1})
    b = threading.Barrier(2)
    committed = []
    aborted = []

    def leave_shift(me: str, other: str):
        tx = store.begin()
        v_me = tx.get(me)
        v_other = tx.get(other)
        b.wait(timeout=5)
        if v_me + v_other >= 2:
            tx.put(me, 0)
            try:
                tx.commit()
                committed.append(me)
            except SerializationError:
                aborted.append(me)

    t1 = threading.Thread(target=leave_shift, args=("doc:alice", "doc:bob"))
    t2 = threading.Thread(target=leave_shift, args=("doc:bob", "doc:alice"))
    t1.start(); t2.start(); t1.join(5); t2.join(5)
    assert len(committed) == 1 and len(aborted) == 1, f"Write skew allowed! committed={committed} aborted={aborted}"
    snap = store.begin()
    assert snap.get("doc:alice") + snap.get("doc:bob") >= 1


def test_prevents_phantom_insert_on_scan_prefix():
    store = MVCCStore({"shift:alice": 1})
    tx1 = store.begin()
    rows = tx1.scan_prefix("shift:")
    assert rows == {"shift:alice": 1}

    # Concurrent tx2 inserts a NEW key matching prefix "shift:" and commits!
    tx2 = store.begin()
    tx2.put("shift:bob", 1)
    tx2.commit()

    # Now tx1 writes based on stale prefix scan -> MUST fail serializability!
    tx1.put("summary:count", len(rows))
    with pytest.raises(SerializationError):
        tx1.commit()


def test_non_blocking_concurrent_readonly_and_disjoint_writers():
    store = MVCCStore({f"k:{i}": 0 for i in range(16)})
    # Hold a read-only tx open while 12 disjoint writers commit concurrently (must NOT block or deadlock!)
    ro = store.begin()
    assert ro.get("k:0") == 0

    def writer(idx: int):
        for step in range(25):
            while True:
                tx = store.begin()
                cur = tx.get(f"k:{idx}")
                tx.put(f"k:{idx}", cur + 1)
                try:
                    tx.commit()
                    break
                except SerializationError:
                    continue

    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(writer, i) for i in range(12)]
        for f in futs:
            f.result(timeout=10)
    elapsed = time.monotonic() - t0
    assert elapsed < 8.0, f"Too slow / blocking: {elapsed:.2f}s"
    # Read-only snapshot still sees original value 0!
    assert ro.get("k:0") == 0
    ro.commit()

    check = store.begin()
    for i in range(12):
        assert check.get(f"k:{i}") == 25


def test_high_contention_bank_invariant_under_16_threads():
    store = MVCCStore({"checking": 500, "savings": 500})
    # Invariant: checking + savings >= 0 even when concurrent withdrawals check combined total and debit disjoint accounts
    def withdraw(acct: str, other: str, amt: int):
        for _ in range(15):
            tx = store.begin()
            c = tx.get(acct)
            o = tx.get(other)
            if c + o >= amt:
                tx.put(acct, c - amt)
                try:
                    tx.commit()
                except SerializationError:
                    pass
            else:
                tx.abort()

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        futs = [
            pool.submit(withdraw, "checking" if i % 2 == 0 else "savings", "savings" if i % 2 == 0 else "checking", 100)
            for i in range(16)
        ]
        for f in futs:
            f.result(timeout=15)

    final = store.begin()
    total = final.get("checking") + final.get("savings")
    assert total >= 0, f"Negative combined balance due to write skew: {total}"
