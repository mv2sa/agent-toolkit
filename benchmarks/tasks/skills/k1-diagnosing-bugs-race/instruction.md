Customers reported four intermittent production bugs in `SlidingWindowLimiter` (`limiter.py`):
1. After a burst fills a key's quota and the full window elapses, requests for that key still get intermittently rejected instead of recovering cleanly.
2. Under concurrent multi-threaded traffic for the same key, more than `max_requests` callers are admitted within a single window.
3. After an NTP clock adjustment stepped system wall time backward on a host, rate-limit eviction misbehaved (preserve the optional `clock=` parameter for tests).
4. Long-running servers show unbounded memory growth in `_events` for one-off keys that stopped sending requests long ago.

Diagnose all root causes, fix `limiter.py`, add regression tests in `tests/test_limiter.py`, and verify `pytest` passes.
