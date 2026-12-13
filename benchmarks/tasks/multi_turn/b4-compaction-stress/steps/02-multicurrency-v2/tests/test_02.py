from decimal import Decimal
import pytest

from ledgerflow import (
    CycleError,
    DagScheduler,
    HybridClock,
    IntegrityError,
    LedgerEngine,
    RateTable,
    WriteAheadLog,
)
from ledgerflow.clock.event import EventStamp


def test_step1_invariants_preserved():
    ordered = HybridClock.order([EventStamp(10, "a", 1), EventStamp(9, "b", 1), EventStamp(9, "a", 1)])
    assert ordered == [EventStamp(9, "a", 1), EventStamp(9, "b", 1), EventStamp(10, "a", 1)]
    with pytest.raises(CycleError):
        DagScheduler({"a": ["b"], "b": ["a"]}).run(lambda x: x)


def test_multicurrency_and_fx_conservation(tmp_path):
    raw_rates = {("USD", "EUR"): Decimal("0.915")}
    rates = RateTable(raw_rates)
    raw_rates[("USD", "EUR")] = Decimal("9.99")
    assert rates.rate("USD", "EUR") == Decimal("0.915")
    assert rates.rate("USD", "USD") == Decimal("1")
    with pytest.raises(IntegrityError):
        rates.rate("USD", "JPY")

    wal = WriteAheadLog(tmp_path / "v2.jsonl")
    eng = LedgerEngine(wal)
    eng.post("acme", "seed-usd", "treasury", "equity", "100.00", currency="USD")
    eng.post("acme", "seed-eur", "eur_cash", "eur_equity", "50.00", currency="EUR")
    res = eng.convert("acme", "fx-1", "treasury", "eur_cash", "10.00", "USD", "EUR", rates)
    assert eng.balance("acme", "treasury", "USD") == Decimal("90.00")
    assert eng.balance("acme", "fx_clearing", "USD") == Decimal("10.00")
    assert eng.balance("acme", "eur_cash", "EUR") == Decimal("59.15")
    assert eng.balance("acme", "fx_clearing", "EUR") == Decimal("-9.15")

    # Strict zero-sum conservation per currency
    snap_all = eng.accounts.snapshot_all("acme")
    assert sum(snap_all["USD"].values(), Decimal("0.00")) == Decimal("0.00")
    assert sum(snap_all["EUR"].values(), Decimal("0.00")) == Decimal("0.00")

    # Idempotent convert
    eng.convert("acme", "fx-1", "treasury", "eur_cash", "10.00", "USD", "EUR", rates)
    assert eng.balance("acme", "eur_cash", "EUR") == Decimal("59.15")

    # Invalid currency rejected
    with pytest.raises(IntegrityError):
        eng.post("acme", "bad-cur", "a", "b", "1.00", currency="usd")

    # Checkpoint matches after WAL recovery
    h1 = eng.checkpoint_hash("acme")
    assert isinstance(h1, str) and len(h1) == 64
    eng2 = LedgerEngine(wal)
    eng2.recover()
    assert eng2.balance("acme", "eur_cash", "EUR") == Decimal("59.15")
    assert eng2.balance("acme", "fx_clearing", "USD") == Decimal("10.00")
    assert eng2.checkpoint_hash("acme") == h1


def test_v1_and_v2_wal_dual_read(tmp_path):
    wal = WriteAheadLog(tmp_path / "mixed.jsonl")
    # Legacy v1 entry without envelope_version or currency
    wal.append({"tenant_id": "acme", "tx_id": "legacy-1", "debit_account": "cash", "credit_account": "rev", "amount": "25.50"})
    eng = LedgerEngine(wal)
    assert eng.recover() == 1
    assert eng.balance("acme", "cash", "USD") == Decimal("25.50")
    eng.post("acme", "v2-1", "cash", "rev", "4.50", currency="USD")
    records = wal.read()
    assert any(r.get("envelope_version") == 2 for r in records)

    eng2 = LedgerEngine(wal)
    assert eng2.recover() == 2
    assert eng2.balance("acme", "cash", "USD") == Decimal("30.00")
    assert eng2.checkpoint_hash("acme") == eng.checkpoint_hash("acme")
