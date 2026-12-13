from decimal import Decimal
import json
import subprocess
import sys
import pytest

from ledgerflow import (
    AccountStore,
    CycleError,
    DagScheduler,
    HybridClock,
    IntegrityError,
    LedgerEngine,
    WriteAheadLog,
)
from ledgerflow.clock.event import EventStamp


def test_clock_numeric_and_tiebreak_ordering():
    events = [
        EventStamp(10, "node-a", 1),
        EventStamp(2, "node-b", 1),
        EventStamp(9, "node-b", 2),
        EventStamp(9, "node-a", 3),
        EventStamp(9, "node-a", 1),
    ]
    ordered = HybridClock.order(events)
    assert ordered == [
        EventStamp(2, "node-b", 1),
        EventStamp(9, "node-a", 1),
        EventStamp(9, "node-a", 3),
        EventStamp(9, "node-b", 2),
        EventStamp(10, "node-a", 1),
    ]


def test_decimal_precision_and_conservation(tmp_path):
    wal = WriteAheadLog(tmp_path / "wal.jsonl")
    engine = LedgerEngine(wal)
    engine.post("acme", "tx-1", "cash", "rev", "0.10")
    engine.post("acme", "tx-2", "cash", "rev", "0.20")
    cash = engine.balance("acme", "cash")
    rev = engine.balance("acme", "rev")
    assert isinstance(cash, Decimal)
    assert isinstance(rev, Decimal)
    assert cash == Decimal("0.30")
    assert rev == Decimal("-0.30")
    assert cash + rev == Decimal("0.00")
    assert engine.balance("acme", "missing") == Decimal("0.00")

    for bad in (True, False, 0, -5, "NaN", "inf", "-inf", "abc"):
        with pytest.raises(IntegrityError):
            engine.post("acme", f"bad-{bad}", "cash", "rev", bad)


def test_dag_diamond_single_execution_and_cycle_detection():
    seen = []
    deps = {
        "deploy": ["build-api", "build-web"],
        "build-api": ["shared"],
        "build-web": ["shared"],
        "shared": [],
    }
    DagScheduler(deps).run(seen.append)
    assert seen.count("shared") == 1
    assert seen.index("shared") < seen.index("build-api")
    assert seen.index("shared") < seen.index("build-web")
    assert seen.index("build-api") < seen.index("deploy")
    assert seen.index("build-web") < seen.index("deploy")
    assert set(seen) == {"shared", "build-api", "build-web", "deploy"}

    with pytest.raises(CycleError):
        DagScheduler({"a": ["b"], "b": ["c"], "c": ["a"]}).run(lambda n: n)
    with pytest.raises(CycleError):
        DagScheduler({"self": ["self"]}).run(lambda n: n)


def test_wal_recovery_and_post_idempotency(tmp_path):
    wal = WriteAheadLog(tmp_path / "wal.jsonl")
    eng1 = LedgerEngine(wal)
    tx1 = eng1.post("acme", "tx-1", "cash", "rev", "12.50")
    tx1_dup = eng1.post("acme", "tx-1", "cash", "rev", "12.50")
    assert tx1_dup.tx_id == tx1.tx_id
    assert eng1.balance("acme", "cash") == Decimal("12.50")

    with pytest.raises(IntegrityError):
        eng1.post("acme", "tx-1", "cash", "rev", "99.00")

    # Recovery on same engine applies 0 new records
    assert eng1.recover() == 0
    assert eng1.balance("acme", "cash") == Decimal("12.50")

    # Duplicate record in WAL must not double-apply on fresh engine
    wal.append({"tenant_id": "acme", "tx_id": "tx-1", "debit_account": "cash", "credit_account": "rev", "amount": "12.50"})
    eng2 = LedgerEngine(wal)
    assert eng2.recover() == 1
    assert eng2.recover() == 0
    assert eng2.balance("acme", "cash") == Decimal("12.50")


def test_cli_post_still_works(tmp_path):
    wal_path = tmp_path / "cli.jsonl"
    proc = subprocess.run(
        [sys.executable, "-m", "ledgerflow", "post", "--tenant", "a", "--tx-id", "t1", "--debit", "cash", "--credit", "sales", "--amount", "10.25", "--wal", str(wal_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    snap = json.loads(proc.stdout)
    assert Decimal(str(snap["cash"])) == Decimal("10.25")
    assert Decimal(str(snap["sales"])) == Decimal("-10.25")
