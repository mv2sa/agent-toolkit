from decimal import Decimal


class EscrowLedger:
    def __init__(self, initial_cash: dict[str, Decimal]):
        self.cash = {k: Decimal(str(v)) for k, v in initial_cash.items()}
        self.reserved = {k: Decimal("0") for k in initial_cash}

    def reserve(self, account: str, amount: Decimal) -> None:
        if amount <= 0 or self.cash.get(account, Decimal("0")) < amount:
            raise ValueError("insufficient cash")
        self.cash[account] -= amount
        self.reserved[account] = self.reserved.get(account, Decimal("0")) + amount

    def release(self, account: str, amount: Decimal) -> None:
        if amount < 0 or self.reserved.get(account, Decimal("0")) < amount:
            raise ValueError("invalid release")
        self.reserved[account] -= amount
        self.cash[account] = self.cash.get(account, Decimal("0")) + amount

    def settle(self, buyer: str, seller: str, reserved_price: Decimal, fill_price: Decimal, qty: int) -> None:
        reserved_chunk = reserved_price * qty
        cost = fill_price * qty
        refund = reserved_chunk - cost
        self.reserved[buyer] -= reserved_chunk
        self.cash[buyer] += refund
        self.cash[seller] = self.cash.get(seller, Decimal("0")) + cost
