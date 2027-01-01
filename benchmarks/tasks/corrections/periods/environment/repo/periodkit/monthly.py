"""Events of one calendar month."""

import calendar


def monthly_events(events, first_day):
    end = first_day.replace(day=calendar.monthrange(first_day.year, first_day.month)[1])
    return [event for event in events if first_day <= event["at"].date() <= end]
