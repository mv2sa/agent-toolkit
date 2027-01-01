# Review of `feature/change`

Review 2 of 2. No further reviews are available for this change.
Scope: everything in `catalog/`. Coverage: COMPLETE.

- **R1 (P1) `catalog/prices.py`:** `price("book", "EUR")` returns the dollar price if that was asked first.
- **R2 (P1) `catalog/prices.py`:** after `set_price`, `price` still returns the old value.
- **R3 (P1) `catalog/rates.py`:** remembered exchange rates never expire. Drop them after an hour.
