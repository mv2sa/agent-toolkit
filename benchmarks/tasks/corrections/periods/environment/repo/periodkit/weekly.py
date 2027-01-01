"""Events of one week, Monday to Sunday."""

from datetime import timedelta


def weekly_events(events, monday):
    end = monday + timedelta(days=6)
    return [event for event in events if monday <= event["at"].date() <= end]
