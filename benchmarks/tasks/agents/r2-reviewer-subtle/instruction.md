Implement the full limit-order matching engine and settlement exporter across the `exchange/` package (`exchange/book.py`, `exchange/escrow.py`, `exchange/settlement.py`, `exchange/models.py`, `exchange/__init__.py`):

1. `OrderBook.place_order(order: Order) -> list[Fill]`:
   - Support `"buy"` and `"sell"` limit orders with full & partial fills, executing at the resting maker's price.
   - Reserve buy-side cash in `EscrowLedger` and settle fills (including price-improvement refunds when a taker buys below its limit price).
   - Enforce strict price-time priority and reject invalid orders cleanly.
2. `OrderBook.cancel_order(order_id: str) -> Order`:
   - Cancel an open or partially-filled resting order and accurately release any remaining escrowed funds.
3. `export_settlement_batch(fills: list[Fill], dest: Path) -> dict`:
   - Write a JSON settlement manifest to `dest` (`{"count": ..., "total_notional": "<Decimal str>", "fills": [...]}`) and return the summary dict.
4. Add comprehensive unit and failure-mode tests in `tests/test_exchange.py` and verify `pytest` passes.
