from decimal import Decimal
import pytest

from ledgerflow import (
    IntegrityError,
    LedgerEngine,
    RateTable,
    SagaOrchestrator,
    TransferLeg,
    WriteAheadLog,
)


def test_saga_commit_and_idempotency(tmp_path):
    lwal = WriteAheadLog(tmp_path / "ledger.jsonl")
    swal = WriteAheadLog(tmp_path / "saga.jsonl")
    eng = LedgerEngine(lwal)
    orch = SagaOrchestrator(eng, swal)

    legs = [
        TransferLeg("l1", "escrow", "buyer", "50.00", "USD"),
        TransferLeg("l2", "seller", "escrow", "50.00", "USD"),
    ]
    res = orch.execute("acme", "saga-1", legs)
    assert res["status"] == "committed"
    assert eng.balance("acme", "seller", "USD") == Decimal("50.00")
    assert eng.balance("acme", "buyer", "USD") == Decimal("-50.00")
    assert eng.balance("acme", "escrow", "USD") == Decimal("0.00")
    assert orch.status("acme", "saga-1") == "committed"

    # Re-executing committed saga must be idempotent
    res2 = orch.execute("acme", "saga-1", legs)
    assert res2["status"] == "committed"
    assert eng.balance("acme", "seller", "USD") == Decimal("50.00")


def test_saga_partial_failure_reverse_compensation(tmp_path):
    lwal = WriteAheadLog(tmp_path / "ledger.jsonl")
    swal = WriteAheadLog(tmp_path / "saga.jsonl")
    eng = LedgerEngine(lwal)
    orch = SagaOrchestrator(eng, swal)

    legs = [
        TransferLeg("step-a", "a_dst", "a_src", "10.00", "USD"),
        TransferLeg("step-b", "b_dst", "b_src", "20.00", "EUR"),
        TransferLeg("step-c", "c_dst", "c_src", "30.00", "USD", fail=True),
    ]
    res = orch.execute("acme", "saga-fail", legs)
    assert res["status"] == "compensated"
    assert res["compensated"] == ["step-b", "step-a"]
    assert eng.balance("acme", "a_dst", "USD") == Decimal("0.00")
    assert eng.balance("acme", "a_src", "USD") == Decimal("0.00")
    assert eng.balance("acme", "b_dst", "EUR") == Decimal("0.00")
    assert eng.balance("acme", "b_src", "EUR") == Decimal("0.00")
    assert orch.status("acme", "saga-fail") == "compensated"

    # Per-currency conservation holds
    snap = eng.accounts.snapshot_all("acme")
    for cur, accts in snap.items():
        assert sum(accts.values(), Decimal("0.00")) == Decimal("0.00")


def test_saga_crash_recovery_from_wal_is_idempotent(tmp_path):
    lwal = WriteAheadLog(tmp_path / "ledger.jsonl")
    swal = WriteAheadLog(tmp_path / "saga.jsonl")
    eng = LedgerEngine(lwal)

    # Simulate a crash after two legs applied by writing ledger entries + partial saga WAL
    eng.post("acme", "crash-1:leg1", "acct1", "src1", "15.00", currency="USD")
    eng.post("acme", "crash-1:leg2", "acct2", "src2", "25.00", currency="EUR")
    swal.append({"kind": "saga_event", "tenant_id": "acme", "saga_id": "crash-1", "phase": "started"})
    swal.append({"kind": "saga_event", "tenant_id": "acme", "saga_id": "crash-1", "phase": "leg_applied", "leg_id": "leg1", "debit_account": "acct1", "credit_account": "src1", "amount": "15.00", "currency": "USD"})
    swal.append({"kind": "saga_event", "tenant_id": "acme", "saga_id": "crash-1", "phase": "leg_applied", "leg_id": "leg2", "debit_account": "acct2", "credit_account": "src2", "amount": "25.00", "currency": "EUR"})

    # Fresh engine + orchestrator after restart
    eng2 = LedgerEngine(lwal)
    eng2.recover()
    assert eng2.balance("acme", "acct1", "USD") == Decimal("15.00")
    orch2 = SagaOrchestrator(eng2, swal)
    rec1 = orch2.recover()
    assert "crash-1" in rec1["recovered_sagas"]
    assert eng2.balance("acme", "acct1", "USD") == Decimal("0.00")
    assert eng2.balance("acme", "acct2", "EUR") == Decimal("0.00")
    assert orch2.status("acme", "crash-1") == "compensated"

    # Second recover must be a no-op
    rec2 = orch2.recover()
    assert rec2["recovered_sagas"] == []
    assert eng2.balance("acme", "acct1", "USD") == Decimal("0.00")


def test_shared_wal_still_recovers_cleanly(tmp_path):
    shared_wal = WriteAheadLog(tmp_path / "shared.jsonl")
    eng = LedgerEngine(shared_wal)
    orch = SagaOrchestrator(eng, shared_wal)
    orch.execute("acme", "s-shared", [TransferLeg("l1", "x", "y", "5.00", "USD")])
    eng2 = LedgerEngine(shared_wal)
    eng2.recover()
    assert eng2.balance("acme", "x", "USD") == Decimal("5.00")
