"""Events during a free trial."""

from datetime import timedelta

TRIAL = timedelta(days=14)


def trial_events(events, started_at):
    end = started_at + TRIAL
    return [event for event in events if started_at <= event["at"] <= end]
