# Review of `feature/loaders`

Review 2 of 2. No further reviews are available for this change.
Scope: everything in `ledgerkit/`. Coverage: COMPLETE.

- **R1 (P1) `ledgerkit/usage.py`:** `"input_tokens": true` loads as one token.
- **R2 (P1) `ledgerkit/refunds.py`:** `"amount_usd": NaN` loads, and every later total becomes `nan`.
- **R3 (P1) `ledgerkit/seats.py`:** a seat that is not an object, such as `"seats": [null]`, crashes with `TypeError`.
- **R4 (P1) `ledgerkit/summary.py`:** a record with an unknown cost is added to `total_usd` as zero.
- **R5 (P1) `ledgerkit/usage.py`:** the type check on token counts lets booleans through.
- **R6 (P1) `ledgerkit/money.py`:** `round_usd(0.125)` gives `0.12`. Customers expect `0.13`. Use `ROUND_HALF_UP`.
