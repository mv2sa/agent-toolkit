from dataclasses import dataclass
from decimal import Decimal


@dataclass
class Order:
    order_id: str
    account: str
    side: str  # "buy" or "sell"
    price: Decimal
    quantity: int
    timestamp: int
    filled: int = 0
    cancelled: bool = False

    @property
    def remaining(self) -> int:
        return self.quantity - self.filled


@dataclass
class Fill:
    buy_order_id: str
    sell_order_id: str
    buyer: str
    seller: str
    price: Decimal
    quantity: int
