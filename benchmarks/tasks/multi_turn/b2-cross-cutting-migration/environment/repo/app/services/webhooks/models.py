from dataclasses import dataclass

@dataclass(frozen=True)
class WebhooksRecord:
    key: str
    amount: int
