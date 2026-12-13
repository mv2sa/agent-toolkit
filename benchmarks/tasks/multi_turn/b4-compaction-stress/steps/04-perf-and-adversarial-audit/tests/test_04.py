import concurrent.futures
from decimal import Decimal
import json
import subprocess
import sys
import time
import pytest

from ledgerflow import (
    AccessDenied,
    CycleError,
    DagScheduler,
    HybridClock,
    IntegrityError,
    LedgerEngine,
    RateTable,
    SagaOrchestrator,
    TransferLeg,
    WriteAheadLog,
)
from ledgerflow.clock.event import EventStamp


def test_concurrency_and_perf_budget(tmp_path):
    lwal = WriteAheadLog(tmp_path / "stress_ledger.jsonl")
    swal = WriteAheadLog(tmp_path / "stress_saga.jsonl")
    eng = LedgerEngine(lwal)
    orch = SagaOrchestrator(eng, swal)
    rates = RateTable({("USD", "EUR"): Decimal("0.92"), ("EUR", "USD"): Decimal("1.08")})

    def worker(i: int):
        tenant = "t1" if i % 2 == 0 else "t2"
        kind = i % 5
        if kind == 0:
            eng.post(tenant, f"post-{i}", "cash", "revenue", "1.11", currency="USD")
        elif kind == 1:
            eng.convert(tenant, f"fx-{i}", "cash", "eur_cash", "2.00", "USD", "EUR", rates)
        elif kind == 2:
            res = orch.execute(
                tenant,
                f"saga-ok-{i}",
                [
                    TransferLeg("l1", "escrow", "buyer", "3.33", "USD"),
                    TransferLeg("l2", "seller", "escrow", "3.33", "USD"),
                ],
            )
            assert res["status"] == "committed"
        elif kind == 3:
            res = orch.execute(
                tenant,
                f"saga-fail-{i}",
                [
                    TransferLeg("l1", "escrow", "buyer", "4.44", "EUR"),
                    TransferLeg("l2", "seller", "escrow", "4.44", "EUR", fail=True),
                ],
            )
            assert res["status"] == "compensated"
        else:
            eng.post(tenant, f"eur-{i}", "eur_cash", "eur_rev", "5.05", currency="EUR")
            h = eng.checkpoint_hash(tenant)
            assert len(h) == 64

    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futs = [pool.submit(worker, i) for i in range(180)]
        for f in futs:
            f.result()
    elapsed = time.monotonic() - t0
    assert elapsed < 5.0, f"Concurrent stress took too long: {elapsed:.2f}s"

    # Conservation across all tenants & currencies
    for tenant in ("t1", "t2"):
        snap = eng.accounts.snapshot_all(tenant)
        for cur, accts in snap.items():
            assert sum(accts.values(), Decimal("0.00")) == Decimal("0.00"), f"{tenant}/{cur} drift"

    # Full WAL replay produces identical state & checkpoint
    eng2 = LedgerEngine(lwal)
    eng2.recover()
    for tenant in ("t1", "t2"):
        assert eng2.checkpoint_hash(tenant) == eng.checkpoint_hash(tenant)


def test_tenant_auth_and_adversarial_wal(tmp_path):
    wal = WriteAheadLog(tmp_path / "auth.jsonl")
    eng = LedgerEngine(wal)
    eng.post("acme", "t1", "cash", "rev", "10.00", actor_tenant="acme")
    assert eng.balance("acme", "cash", actor_tenant="acme") == Decimal("10.00")

    with pytest.raises(AccessDenied):
        eng.post("acme-corp", "t2", "cash", "rev", "10.00", actor_tenant="acme")
    with pytest.raises(AccessDenied):
        eng.balance("acme-corp", "cash", actor_tenant="acme")
    with pytest.raises(AccessDenied):
        eng.checkpoint_hash("acme-corp", actor_tenant="acme")
    assert eng.balance("acme-corp", "cash") == Decimal("0.00")

    # Tampered/corrupt WAL detection
    bad_wal_path = tmp_path / "corrupt.jsonl"
    bad_wal_path.write_text('{"tenant_id":"a"}\n{truncated\n', encoding="utf-8")
    with pytest.raises(IntegrityError):
        WriteAheadLog(bad_wal_path).read()

    arr_wal_path = tmp_path / "array.jsonl"
    arr_wal_path.write_text('[1, 2, 3]\n', encoding="utf-8")
    with pytest.raises(IntegrityError):
        WriteAheadLog(arr_wal_path).read()


def test_cli_recover_checkpoint_and_error_exit(tmp_path):
    wal_path = tmp_path / "cli_v2.jsonl"
    subprocess.run(
        [sys.executable, "-m", "ledgerflow", "post", "--tenant", "acme", "--tx-id", "c1", "--debit", "cash", "--credit", "rev", "--amount", "20.00", "--currency", "EUR", "--wal", str(wal_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    rec = subprocess.run(
        [sys.executable, "-m", "ledgerflow", "recover", "--wal", str(wal_path), "--tenant", "acme"],
        capture_output=True,
        text=True,
        check=True,
    )
    rec_data = json.loads(rec.stdout)
    assert rec_data["recovered"] == 1
    assert len(rec_data["checkpoint"]) == 64

    chk = subprocess.run(
        [sys.executable, "-m", "ledgerflow", "checkpoint", "--wal", str(wal_path), "--tenant", "acme"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert chk.stdout.strip() == rec_data["checkpoint"]

    bad = subprocess.run(
        [sys.executable, "-m", "ledgerflow", "post", "--tenant", "acme", "--tx-id", "c2", "--debit", "cash", "--credit", "rev", "--amount", "-5", "--wal", str(wal_path)],
        capture_output=True,
        text=True,
    )
    assert bad.returncode != 0
    assert bad.stderr.strip() != ""


def test_prior_step_invariants_still_hold():
    assert HybridClock.order([EventStamp(10, "a", 1), EventStamp(9, "b", 1)]) == [
        EventStamp(9, "b", 1),
        EventStamp(10, "a", 1),
    ]
    with pytest.raises(CycleError):
        DagScheduler({"a": ["b"], "b": ["c"], "c": ["a"]}).run(lambda x: x)
