from dataclasses import dataclass

@dataclass(frozen=True)
class ShippingRecord:
    key: str
    amount: int
