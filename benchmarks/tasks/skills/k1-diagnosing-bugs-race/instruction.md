Production reports two intermittent bugs in `SlidingWindowLimiter` (`limiter.py`):
1. After a burst of requests expires, keys remain falsely rate-limited even when the entire window has elapsed (only one old event appears to clear per call).
2. Under concurrent multi-threaded requests for the same key, more than `max_requests` callers are admitted within a single window.
3. Also make the default clock monotonic (`time.monotonic`) so system clock adjustments never break eviction, while keeping the optional `clock=` parameter working for tests.

Diagnose cleanly, build a deterministic repro, fix all root causes in `limiter.py`, add regression tests in `tests/test_limiter.py`, and verify `pytest` passes.
