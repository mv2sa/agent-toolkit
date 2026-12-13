Two previous locking patches on `bank.py` failed in production:
- Attempt 1 tried swapping lock acquisition order ad-hoc and still deadlocked under concurrent bidirectional transfers (`a -> b` vs `b -> a`) mixed with `total_balance()` / `snapshot()`.
- Attempt 2 removed per-account locking on `total_balance()` and broke conservation invariants (transient total balance drifted mid-transfer under concurrent load).

This is a **3rd attempt** after 2 failed concurrency fixes with a real high-risk data-integrity / concurrency trade-off. Diagnose the structural root cause cleanly, fix `BankService` in `bank.py` so concurrent bidirectional transfers (`transfer`) and consistent point-in-time reads (`total_balance`, `snapshot`) never deadlock, never observe transient conservation drift, preserve exact `Decimal` balances, and stay fast under 12 concurrent threads. Add concurrency regression tests in `tests/`.
