from dataclasses import dataclass

@dataclass(frozen=True)
class OrdersRecord:
    key: str
    amount: int
