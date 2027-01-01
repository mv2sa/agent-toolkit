"""Events between two dates picked by the customer."""


def custom_events(events, start, end):
    if end < start:
        raise ValueError("the end is before the start")
    return [event for event in events if start <= event["at"].date() <= end]
