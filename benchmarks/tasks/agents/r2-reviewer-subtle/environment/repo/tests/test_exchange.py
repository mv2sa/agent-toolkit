from decimal import Decimal
from exchange import EscrowLedger, Order, OrderBook


def test_placeholder():
    led = EscrowLedger({"alice": Decimal("100")})
    assert led.cash["alice"] == Decimal("100")
