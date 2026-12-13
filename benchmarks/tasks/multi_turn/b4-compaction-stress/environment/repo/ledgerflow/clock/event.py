from dataclasses import dataclass
@dataclass(frozen=True)
class EventStamp:
    logical_ts: int
    node_id: str
    seq: int
