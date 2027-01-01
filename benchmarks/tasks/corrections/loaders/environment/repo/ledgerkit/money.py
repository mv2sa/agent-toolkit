"""Money helpers."""

from decimal import ROUND_HALF_EVEN, Decimal


def round_usd(amount):
    return float(Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN))
