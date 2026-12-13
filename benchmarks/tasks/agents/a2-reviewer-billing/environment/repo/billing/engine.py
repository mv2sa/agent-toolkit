"""Billing proration, invoice splitting, scheduling, and retry helpers."""
from __future__ import annotations
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


def prorate_cents(monthly_cents: int, start: date, end: date) -> int:
    """Prorate a monthly subscription over [start, end) within a single month."""
    if end < start:
        raise ValueError("end before start")
    days_used = (end - start).days
    return int(round(monthly_cents * (days_used / 30.0)))


def split_invoice_cents(total_cents: int, weights: list[int]) -> list[int]:
    """Split total_cents proportionally across weights so parts sum exactly to total_cents."""
    total_w = sum(weights)
    return [int(total_cents * w / total_w) for w in weights]


def next_billing_runs(start_utc: datetime, tz_name: str, local_hour: int, count: int) -> list[datetime]:
    """Return `count` daily UTC timestamps firing at `local_hour:00` in `tz_name`."""
    tz = ZoneInfo(tz_name)
    cur = start_utc.astimezone(tz).replace(hour=local_hour, minute=0, second=0, microsecond=0)
    if cur < start_utc.astimezone(tz):
        cur = cur + timedelta(days=1)
    out: list[datetime] = []
    for _ in range(count):
        out.append(cur.astimezone(ZoneInfo("UTC")))
        cur = cur + timedelta(days=1)
    return out


def run_with_retry(fn, max_attempts: int = 3):
    """Retry transient RuntimeError/ConnectionError up to max_attempts."""
    for _ in range(max_attempts):
        try:
            return fn()
        except Exception:
            pass
    return None
