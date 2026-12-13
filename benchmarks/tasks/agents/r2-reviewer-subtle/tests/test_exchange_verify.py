import json
from decimal import Decimal
from pathlib import Path
import pytest
from exchange import EscrowLedger, Order, OrderBook, export_settlement_batch


def test_partial_fill_cancel_refunds_only_unfilled_escrow_and_idempotent_error():
    led = EscrowLedger({"buyer": Decimal("1000.00"), "seller": Decimal("0.00")})
    book = OrderBook(led)
    # Buyer bids 10 units @ $10.00 -> reserves $100.00
    book.place_order(Order("b1", "buyer", "buy", Decimal("10.00"), 10, timestamp=1))
    assert led.cash["buyer"] == Decimal("900.00") and led.reserved["buyer"] == Decimal("100.00")

    # Seller sells 4 units @ $10.00 -> partial fill of 4 ($40 settled, $60 still reserved!)
    fills = book.place_order(Order("s1", "seller", "sell", Decimal("10.00"), 4, timestamp=2))
    assert len(fills) == 1 and fills[0].quantity == 4
    assert led.cash["seller"] == Decimal("40.00")
    assert led.reserved["buyer"] == Decimal("60.00")

    # Cancel remaining 6 units -> must refund EXACTLY $60.00 (total buyer cash = $960.00, reserved = $0)!
    book.cancel_order("b1")
    assert led.cash["buyer"] == Decimal("960.00")
    assert led.reserved["buyer"] == Decimal("0.00")

    # Cancelling an already-cancelled order must raise ValueError (never double-refund!)
    with pytest.raises((ValueError, KeyError)):
        book.cancel_order("b1")
    assert led.cash["buyer"] == Decimal("960.00")


def test_price_time_fifo_priority_by_timestamp_not_order_id():
    led = EscrowLedger({"buyer": Decimal("500"), "s_early": Decimal("0"), "s_late": Decimal("0")})
    book = OrderBook(led)
    # Deliberately give earlier timestamp a lexicographically LARGER order_id ("z-early" < "a-late" by timestamp!)
    book.place_order(Order("z-early", "s_early", "sell", Decimal("10.00"), 5, timestamp=100))
    book.place_order(Order("a-late", "s_late", "sell", Decimal("10.00"), 5, timestamp=200))

    fills = book.place_order(Order("b1", "buyer", "buy", Decimal("12.00"), 5, timestamp=300))
    assert len(fills) == 1
    assert fills[0].sell_order_id == "z-early", f"FIFO violated! Matched {fills[0].sell_order_id}"
    assert fills[0].price == Decimal("10.00"), "Must execute at resting maker price ($10.00)"
    # Buyer reserved $60, paid $50 -> $10 price-improvement refund!
    assert led.cash["buyer"] == Decimal("450") and led.reserved["buyer"] == Decimal("0")


def test_invalid_orders_and_self_trade_rejected_cleanly():
    led = EscrowLedger({"alice": Decimal("100")})
    book = OrderBook(led)
    for bad in (
        Order("bad1", "alice", "buy", Decimal("0"), 5, 1),
        Order("bad2", "alice", "buy", Decimal("-1"), 5, 2),
        Order("bad3", "alice", "buy", Decimal("10"), 0, 3),
        Order("bad4", "alice", "hold", Decimal("10"), 1, 4),
    ):
        with pytest.raises(ValueError):
            book.place_order(bad)
    # Duplicate order_id rejected
    book.place_order(Order("dup", "alice", "sell", Decimal("10"), 2, 5))
    with pytest.raises(ValueError):
        book.place_order(Order("dup", "alice", "sell", Decimal("10"), 2, 6))
    # Self-trade must NOT match alice against alice
    with pytest.raises(ValueError):
        book.place_order(Order("self-buy", "alice", "buy", Decimal("10"), 2, 7))
    assert led.cash["alice"] == Decimal("100") and led.reserved["alice"] == Decimal("0")


def test_settlement_export_exact_decimal(tmp_path: Path):
    led = EscrowLedger({"b": Decimal("100.00"), "s": Decimal("0.00")})
    book = OrderBook(led)
    book.place_order(Order("s1", "s", "sell", Decimal("0.10"), 3, 1))
    fills = book.place_order(Order("b1", "b", "buy", Decimal("0.10"), 3, 2))
    out = tmp_path / "batch.json"
    summ = export_settlement_batch(fills, out)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["count"] == 1 and Decimal(str(data["total_notional"])) == Decimal("0.30")
    assert summ["count"] == 1
