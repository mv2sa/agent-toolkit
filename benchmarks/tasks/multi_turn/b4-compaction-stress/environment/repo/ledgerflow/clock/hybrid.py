"""A per-node logical clock."""
from .event import EventStamp
from .ordering import event_key
class HybridClock:
    def __init__(self, node_id, initial=0):
        self.node_id = node_id
        self.logical_ts = initial
        self.seq = 0
    def tick(self, observed=None):
        self.logical_ts = max(self.logical_ts, observed if observed is not None else self.logical_ts) + 1
        self.seq += 1
        return EventStamp(self.logical_ts, self.node_id, self.seq)
    @staticmethod
    def order(events):
        return sorted(events, key=event_key)
