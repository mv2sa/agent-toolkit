"""Account transfer & batch rebalance service with subtle lock-order deadlock + lost-snapshot race."""
from __future__ import annotations
import threading
import time
from decimal import Decimal


class BankService:
    def __init__(self, initial: dict[str, Decimal]):
        self._balances = {k: Decimal(str(v)) for k, v in initial.items()}
        self._locks = {k: threading.Lock() for k in initial}
        self._meta_lock = threading.Lock()

    def transfer(self, src: str, dst: str, amount: Decimal) -> None:
        amount = Decimal(str(amount))
        if amount <= 0 or src == dst:
            raise ValueError("invalid transfer")
        # BUG 1: acquires src then dst without canonical ordering -> ABBA deadlock under bidirectional transfers!
        with self._locks[src]:
            time.sleep(0.0005)
            with self._locks[dst]:
                if self._balances[src] < amount:
                    raise ValueError("insufficient funds")
                self._balances[src] -= amount
                self._balances[dst] += amount

    def total_balance(self) -> Decimal:
        # BUG 2: reads balances individually without atomic snapshot -> observes transient conservation drift mid-transfer!
        total = Decimal("0")
        for k in list(self._balances):
            with self._locks[k]:
                time.sleep(0.0005)
                total += self._balances[k]
        return total

    def snapshot(self) -> dict[str, Decimal]:
        out: dict[str, Decimal] = {}
        for k in list(self._balances):
            with self._locks[k]:
                out[k] = self._balances[k]
        return out
