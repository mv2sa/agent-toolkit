from dataclasses import dataclass

@dataclass(frozen=True)
class NotificationsRecord:
    key: str
    amount: int
