from datetime import date, datetime

from periodkit.custom import custom_events
from periodkit.daily import daily_events
from periodkit.monthly import monthly_events
from periodkit.trial import trial_events
from periodkit.weekly import weekly_events

NOON = [{"at": datetime(2026, 6, 1, 12)}]


def test_events_inside_each_period_are_selected():
    day = date(2026, 6, 1)
    assert daily_events(NOON, day) == NOON
    assert weekly_events(NOON, day) == NOON
    assert monthly_events(NOON, day) == NOON
    assert custom_events(NOON, day, day) == NOON
    assert trial_events(NOON, datetime(2026, 6, 1)) == NOON
