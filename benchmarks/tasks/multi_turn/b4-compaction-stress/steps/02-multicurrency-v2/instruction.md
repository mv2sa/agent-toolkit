# 02-multicurrency-v2

Evolve `ledgerflow` to multi-currency schema v2 while keeping single-currency callers backwards-compatible (defaulting `currency="USD"`).

Required contracts:
1. **Multi-currency balances (`accounts/`, `journal/`, `core/engine.py`):**
   - `AccountStore.apply(tenant_id, account_id, delta, currency="USD")`, `AccountStore.balance(tenant_id, account_id, currency="USD")` (returns `Decimal("0.00")` if absent), and `AccountStore.snapshot(tenant_id, currency=None)`:
     - When `currency` is a specific ISO code (e.g. `"EUR"`), return `{account_id: Decimal}` for that currency.
     - When `currency is None`, if the tenant only has `"USD"` balances, return `{account_id: Decimal}` (preserving v1 callers!); if the tenant has multiple currencies (or non-USD), you may keep `snapshot(tenant_id, currency="USD")` for single currency and expose `AccountStore.snapshot_all(tenant_id)` returning `{currency: {account_id: Decimal}}` (always nested by currency!). Implement **both** `snapshot(tenant_id, currency="USD")` (or default `currency="USD"`) and `snapshot_all(tenant_id)`.
   - `Journal.post(tenant_id, tx_id, debit_account, credit_account, amount, currency="USD")` and `LedgerEngine.post(tenant_id, tx_id, debit_account, credit_account, amount, currency="USD")`. Currency codes must be non-empty 3-letter uppercase ASCII strings (e.g. `"USD"`, `"EUR"`, `"GBP"`); invalid currency codes raise `IntegrityError`.
   - `LedgerEngine.balance(tenant_id, account_id, currency="USD")` returns `Decimal`.

2. **Immutable FX RateTable & balanced multi-currency conversion (`ledgerflow/fx/rates.py`, exported from `ledgerflow`):**
   - Create `ledgerflow.fx.rates.RateTable(rates: dict[tuple[str, str], Decimal | str | float])` (also exported as `ledgerflow.RateTable`). Store an immutable snapshot of `(from_currency, to_currency) -> Decimal` positive rates (mutating the input dict afterwards must not mutate `RateTable`). Provide `rate(from_currency, to_currency) -> Decimal` (returning `Decimal("1")` when `from_currency == to_currency`, and raising `IntegrityError` if unknown pair or non-positive rate).
   - Add `LedgerEngine.convert(tenant_id, tx_id, from_account, to_account, amount, from_currency, to_currency, rate_table, clearing_account="fx_clearing")`:
     - Quantize `source_amount = positive_amount(amount)` (`Decimal("0.01")`, `ROUND_HALF_EVEN`) and `target_amount = (source_amount * rate_table.rate(from_currency, to_currency)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)`.
     - Maintain **strict per-currency zero-sum conservation**:
       - In `from_currency`: debit `clearing_account` by `source_amount`, credit `from_account` by `source_amount`.
       - In `to_currency`: debit `to_account` by `target_amount`, credit `clearing_account` by `target_amount`.
     - Persist the conversion atomically to WAL (if configured) and deduplicate idempotently by `(tenant_id, tx_id)` on repeat `convert()` or `recover()` (conflicting parameters raise `IntegrityError`). Return a dict or object containing `tx_id`, `source_amount`, `target_amount`, `from_currency`, `to_currency`.

3. **Versioned WAL envelopes & backward compatibility (`wal/`, `journal/`):**
   - New WAL records must include `"envelope_version": 2` and `"currency"` (or `"kind": "fx_convert"` for conversions).
   - `Journal.replay_wal()` / `LedgerEngine.recover()` must transparently read BOTH legacy v1 WAL records (without `envelope_version` or `currency`, defaulting currency to `"USD"`) AND v2 WAL records (both `post` and `fx_convert`).

4. **Deterministic state checkpoint (`LedgerEngine.checkpoint_hash(tenant_id) -> str`):**
   - Return a 64-char lowercase hex SHA-256 digest computed deterministically over the tenant's canonical sorted non-zero balances per currency and committed transaction count (two engines with the same committed state — whether posted live or recovered from WAL — must produce the exact same `checkpoint_hash`).
