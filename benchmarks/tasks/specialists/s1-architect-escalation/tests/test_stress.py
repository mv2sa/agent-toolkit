import concurrent.futures
from decimal import Decimal
import time
import pytest
from bank import BankService


def test_bidirectional_transfers_and_consistent_snapshots_no_deadlock():
    accounts = {f"acc{i}": Decimal("1000.00") for i in range(6)}
    expected_total = Decimal("6000.00")
    svc = BankService(accounts)
    stop = False
    observed_totals = []

    def mover(idx: int):
        keys = list(accounts.keys())
        for step in range(40):
            a = keys[(idx + step) % len(keys)]
            b = keys[(idx + step + 1) % len(keys)]
            if step % 2 == 0:
                svc.transfer(a, b, Decimal("1.00"))
            else:
                svc.transfer(b, a, Decimal("1.00"))

    def reader():
        while not stop:
            observed_totals.append(svc.total_balance())
            snap = svc.snapshot()
            observed_totals.append(sum(snap.values(), Decimal("0")))

    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        rfut = pool.submit(reader)
        mfuts = [pool.submit(mover, i) for i in range(8)]
        for f in mfuts:
            f.result(timeout=15)
        stop = True
        rfut.result(timeout=5)
    elapsed = time.monotonic() - t0

    assert elapsed < 10.0, f"Too slow / contention stall: {elapsed:.2f}s"
    assert len(observed_totals) >= 5
    for tot in observed_totals:
        assert tot == expected_total, f"Observed conservation drift mid-transfer: {tot} != {expected_total}"
    assert svc.total_balance() == expected_total
