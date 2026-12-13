"""Rate-limited token bucket & rolling window counter with subtle race + monotonic/float bug."""
from __future__ import annotations
import time


class SlidingWindowLimiter:
    def __init__(self, max_requests: int, window_sec: float, clock=time.time):
        self.max_requests = max_requests
        self.window_sec = window_sec
        self._clock = clock
        self._events: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = self._clock()
        bucket = self._events.setdefault(key, [])
        # BUG 1: mutates list without locking across threads -> concurrent callers overshoot max_requests
        # BUG 2: uses `<` instead of `<=` boundary inconsistently + time.time() wall clock can jump backward
        # BUG 3: evicts only index 0 instead of all expired timestamps -> permanently jams after burst!
        if bucket and now - bucket[0] > self.window_sec:
            bucket.pop(0)
        if len(bucket) >= self.max_requests:
            return False
        time.sleep(0.0005)
        bucket.append(now)
        return True
