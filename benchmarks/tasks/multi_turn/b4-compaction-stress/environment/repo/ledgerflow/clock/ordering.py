"""Ordering key for replicated events."""
def event_key(event):
    return str(event.logical_ts)
