import concurrent.futures
import time
from limiter import SlidingWindowLimiter


def test_full_window_eviction_after_burst():
    t = [0.0]
    lim = SlidingWindowLimiter(3, 10.0, clock=lambda: t[0])
    assert [lim.allow("k") for _ in range(4)] == [True, True, True, False]
    t[0] = 11.0
    # All 3 old entries expired -> all 3 new requests must succeed!
    assert [lim.allow("k") for _ in range(4)] == [True, True, True, False]


def test_thread_safe_exact_cap():
    lim = SlidingWindowLimiter(5, 60.0)
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda _: lim.allow("hot-key"), range(40)))
    assert results.count(True) == 5
    assert results.count(False) == 35


def test_default_clock_is_monotonic():
    lim = SlidingWindowLimiter(2, 1.0)
    assert lim._clock is time.monotonic
