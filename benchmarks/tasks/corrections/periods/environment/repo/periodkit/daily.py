"""Events of one day."""

from datetime import datetime, time, timedelta


def daily_events(events, day):
    start = datetime.combine(day, time.min)
    end = start + timedelta(days=1)
    return [event for event in events if start <= event["at"] <= end]
