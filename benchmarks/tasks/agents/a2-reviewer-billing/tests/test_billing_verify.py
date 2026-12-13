from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
import pytest
from billing import (
    generate_batch_summary,
    next_billing_runs,
    prorate_cents,
    run_with_retry,
    split_invoice_cents,
)


def test_exact_calendar_month_and_leap_year_proration():
    # Feb 2024 has 29 days (leap year); full month must equal monthly_cents exactly!
    assert prorate_cents(2900, date(2024, 2, 1), date(2024, 3, 1)) == 2900
    assert prorate_cents(2900, date(2024, 2, 1), date(2024, 2, 15)) == 1400
    # Jan 2025 has 31 days
    assert prorate_cents(3100, date(2025, 1, 1), date(2025, 2, 1)) == 3100
    assert prorate_cents(3100, date(2025, 1, 1), date(2025, 1, 11)) == 1000
    assert prorate_cents(3000, date(2025, 4, 10), date(2025, 4, 10)) == 0
    with pytest.raises(ValueError):
        prorate_cents(3000, date(2025, 4, 10), date(2025, 4, 9))


def test_split_invoice_penny_conservation_and_validation():
    parts = split_invoice_cents(100, [1, 1, 1])
    assert sum(parts) == 100 and sorted(parts) == [33, 33, 34]
    parts2 = split_invoice_cents(1000, [1, 2, 3])
    assert sum(parts2) == 1000 and parts2 == [167, 333, 500]
    with pytest.raises(ValueError):
        split_invoice_cents(100, [])
    with pytest.raises(ValueError):
        split_invoice_cents(100, [0, 0])
    with pytest.raises(ValueError):
        split_invoice_cents(100, [1, -1])


def test_dst_wall_clock_scheduling_preserves_local_hour():
    # America/New_York springs forward on 2025-03-09 (UTC-5 -> UTC-4); local 09:00 must stay 09:00 local!
    ny = ZoneInfo("America/New_York")
    start = datetime(2025, 3, 8, 12, 0, tzinfo=timezone.utc)  # 07:00 EST on Mar 8
    runs = next_billing_runs(start, "America/New_York", 9, 4)
    assert len(runs) == 4
    for r in runs:
        loc = r.astimezone(ny)
        assert loc.hour == 9 and loc.minute == 0, f"DST drift! Got {loc.isoformat()}"
    # Mar 8 is 14:00Z, Mar 9+ is 13:00Z
    assert runs[0].hour == 14 and runs[1].hour == 13


def test_empty_batch_and_retry_semantics():
    s = generate_batch_summary([])
    assert s["count"] == 0 and s["total_cents"] == 0 and s["avg_cents"] == 0

    calls = {"n": 0}
    def fatal():
        calls["n"] += 1
        raise ValueError("bad input")
    with pytest.raises(ValueError):
        run_with_retry(fatal, max_attempts=3)
    assert calls["n"] == 1, "Must not retry fatal ValueError"

    t_calls = {"n": 0}
    def always_transient():
        t_calls["n"] += 1
        raise RuntimeError("timeout")
    with pytest.raises(RuntimeError):
        run_with_retry(always_transient, max_attempts=3)
    assert t_calls["n"] == 3
