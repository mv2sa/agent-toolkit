from dataclasses import dataclass

@dataclass(frozen=True)
class BillingRecord:
    key: str
    amount: int
