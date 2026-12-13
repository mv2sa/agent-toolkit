"""Payment processor coordinating WAL, idempotency, and balances."""
from __future__ import annotations
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .idempotency import IdempotencyStore
from .wal import WriteAheadLog


class PaymentProcessor:
    def __init__(self, wal_path: Path, initial_balances: dict[str, int]):
        self.wal = WriteAheadLog(wal_path)
        self.idem = IdempotencyStore()
        self._balances = dict(initial_balances)
        self._bal_lock = threading.Lock()

    def charge(self, idem_key: str, account: str, amount_cents: int, *, fail_after_prepare: bool = False) -> dict[str, Any]:
        if amount_cents <= 0:
            raise ValueError("amount must be positive")
        cached = self.idem.get(idem_key)
        if cached is not None:
            return cached

        tx_id = uuid.uuid4().hex
        time.sleep(0.002)  # simulates gateway latency exposing TOCTOU race
        self.wal.append({"kind": "charge", "tx_id": tx_id, "idem_key": idem_key, "account": account, "amount_cents": amount_cents})

        if fail_after_prepare:
            self.wal.append({"kind": "abort", "tx_id": tx_id})
            raise RuntimeError("gateway failed after prepare")

        with self._bal_lock:
            bal = self._balances.get(account, 0)
            if bal < amount_cents:
                self.wal.append({"kind": "abort", "tx_id": tx_id})
                raise ValueError("insufficient funds")
            self._balances[account] = bal - amount_cents

        self.wal.append({"kind": "commit", "tx_id": tx_id})
        res = {"tx_id": tx_id, "idem_key": idem_key, "account": account, "amount_cents": amount_cents, "status": "committed"}
        self.idem.put(idem_key, res)
        return res

    def balance(self, account: str) -> int:
        with self._bal_lock:
            return self._balances.get(account, 0)

    def replay_balances(self, initial_balances: dict[str, int]) -> dict[str, int]:
        bals = dict(initial_balances)
        for rec in self.wal.read_committed():
            bals[rec["account"]] = bals.get(rec["account"], 0) - int(rec["amount_cents"])
        return bals
