Two previous engineering attempts to make `MVCCStore` (`mvcc.py`) strictly **serializable** failed in production:
- **Attempt 1** added fine-grained per-key reader/writer locks during `get()`/`put()`, which deadlocked under overlapping multi-key transactions (`tx1` reads `a` writes `b`, `tx2` reads `b` writes `a`).
- **Attempt 2** held a global mutex from `begin()` until `commit()`, which serialized everything and broke our concurrent read-only snapshot throughput (a slow read-only transaction blocked all writers and crashed non-conflicting throughput).

This is a **3rd attempt** after 2 failed concurrency designs. Diagnose the root concurrency/isolation flaw in `mvcc.py` and redesign commit validation cleanly so `MVCCStore`:
1. Prevents **write-skew** anomalies (e.g., two concurrent transactions checking `a + b >= 1` via `get()` or `scan_prefix()` and each updating a disjoint key must NEVER both commit — at least one must raise `SerializationError`).
2. Prevents **phantom writes** across `scan_prefix()` ranges (if `tx1` runs `scan_prefix("shift:")` and writes, and a concurrent `tx2` inserts a brand-new key `"shift:carol"` and commits first, `tx1` must raise `SerializationError` on commit).
3. Allows **concurrent non-conflicting transactions** and **read-only transactions** to execute concurrently without blocking each other or deadlocking (`begin()` must NOT block waiting for other open transactions to commit!).
4. Guarantees strictly monotonic `commit_ts` and clean snapshot isolation for aborted/conflicting transactions.

Add thorough concurrency & serializability regression tests in `tests/test_mvcc.py` and verify `pytest` passes.
