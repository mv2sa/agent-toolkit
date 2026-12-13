import json
import subprocess
import sys
from ledgerflow import AccountStore, DagScheduler, HybridClock, LedgerEngine, WriteAheadLog
from ledgerflow.clock.event import EventStamp
from ledgerflow.saga.models import SagaStep
from ledgerflow.saga.runner import SagaRunner

def test_post():
    engine = LedgerEngine()
    tx = engine.post("acme", "tx-1", "cash", "revenue", 10)
    assert engine.balance("acme", "cash") == 10
    assert engine.balance("acme", "revenue") == -10
    assert len(tx.postings) == 2

def test_tenant_isolation():
    store = AccountStore()
    store.apply("a", "cash", 5)
    assert store.balance("b", "cash") == 0

def test_linear_dag():
    order = []
    DagScheduler({"c": ["b"], "b": ["a"], "a": []}).run(order.append)
    assert order == ["a", "b", "c"]

def test_clock_tick():
    clock = HybridClock("node-a")
    assert clock.tick() == EventStamp(1, "node-a", 1)
    assert clock.tick(observed=3).logical_ts == 4

def test_wal_roundtrip(tmp_path):
    wal = WriteAheadLog(tmp_path / "wal.jsonl")
    wal.append({"tx_id": "one", "amount": 10})
    assert wal.read() == [{"tx_id": "one", "amount": 10}]

def test_recovery_once(tmp_path):
    wal = WriteAheadLog(tmp_path / "wal")
    LedgerEngine(wal).post("a", "one", "x", "y", 10)
    engine = LedgerEngine(wal)
    assert engine.recover() == 1
    assert engine.balance("a", "x") == 10

def test_cli():
    result = subprocess.run([sys.executable, "-m", "ledgerflow", "post", "--tenant", "a", "--tx-id", "1", "--debit", "cash", "--credit", "sales", "--amount", "10"], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {"cash": 10, "sales": -10}

def test_saga():
    events = []
    step = SagaStep("first", lambda: events.append("run"), lambda: events.append("undo"))
    assert SagaRunner().run([step]) == 1
    assert events == ["run"]
