Refactor and harden the `billing/` package (`billing/engine.py`, `billing/batch.py`, `billing/__init__.py`) into clean modules (`proration.py`, `splitting.py`, `schedule.py`, `retry.py`, `batch.py`, re-exported from `billing/__init__.py` and `billing/engine.py`) and fix all correctness edge-case bugs for production billing accuracy.

Requirements:
- Keep all existing public function signatures intact (`prorate_cents`, `split_invoice_cents`, `next_billing_runs`, `run_with_retry`, `generate_batch_summary`).
- Ensure exact calendar-month proration (including leap years / 28, 29, 30, 31-day months), exact cent conservation on splits (largest-remainder distribution, validating weights), DST-safe wall-clock scheduling across spring-forward and fall-back transitions, clean handling of empty batches, and strict retry semantics (re-raising fatal non-transient errors like `ValueError`/`TypeError` immediately and raising the final transient error after exhausting retries instead of returning `None`).
- Add comprehensive failure-mode and edge-case tests in `tests/test_billing.py` and verify `pytest` passes.
