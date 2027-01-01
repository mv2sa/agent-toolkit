"""Vouchers."""


def find_voucher(vouchers, code):
    """Return the first match, or None."""
    return next((entry for entry in vouchers if entry["code"] == code), None)
