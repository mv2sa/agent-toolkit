from decimal import Decimal
from bank import BankService


def test_single_transfer():
    b = BankService({"a": Decimal("100"), "b": Decimal("100")})
    b.transfer("a", "b", Decimal("25"))
    assert b.snapshot() == {"a": Decimal("75"), "b": Decimal("125")}
    assert b.total_balance() == Decimal("200")
