from datetime import date
from billing import prorate_cents, split_invoice_cents


def test_smoke():
    assert prorate_cents(3000, date(2025, 4, 1), date(2025, 4, 16)) == 1500
    assert split_invoice_cents(100, [1, 1]) == [50, 50]
