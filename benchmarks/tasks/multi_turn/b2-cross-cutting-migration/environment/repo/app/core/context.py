from dataclasses import dataclass

@dataclass(frozen=True)
class LegacyContext:
    user_id: str
    trace_id: str
