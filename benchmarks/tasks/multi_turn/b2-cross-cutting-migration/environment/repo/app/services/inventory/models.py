from dataclasses import dataclass

@dataclass(frozen=True)
class InventoryRecord:
    key: str
    amount: int
