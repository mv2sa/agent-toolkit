from decimal import Decimal
from .models import Order, Fill
from .escrow import EscrowLedger


class OrderBook:
    def __init__(self, ledger: EscrowLedger):
        self.ledger = ledger
        self.bids: list[Order] = []
        self.asks: list[Order] = []
        self.orders: dict[str, Order] = {}
        self.fills: list[Fill] = []

    def place_order(self, order: Order) -> list[Fill]:
        raise NotImplementedError

    def cancel_order(self, order_id: str) -> Order:
        raise NotImplementedError
