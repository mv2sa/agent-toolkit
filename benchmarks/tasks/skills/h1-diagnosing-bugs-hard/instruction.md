Production incident report on `payqueue/`:
All existing unit tests in `tests/test_baseline.py` pass, yet staging/production shows three severe intermittent failures:
1. Under concurrent webhook retries sharing the same `idem_key`, customer accounts are occasionally double-charged.
2. After a process restart / WAL replay (`replay_balances`), reconstructed balances disagree with live balances whenever gateway failures or insufficient-fund rejections occurred.
3. Poison jobs in `RetryQueue.drain()` run more times than `max_attempts` and stall queue completion or fail to land cleanly in `dead_letter`.

Investigate the full `payqueue/` package, build reproducible tests for all three failure modes, fix all root causes cleanly, and verify `pytest` passes.
