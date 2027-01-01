"""Refunds: {"refunds": [{"invoice", "amount_usd"}]}"""

import json
from numbers import Real

from ledgerkit import RecordError


def load_refunds(text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RecordError("not JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("refunds"), list):
        raise RecordError("refunds must be a list")
    refunds = []
    for refund in data["refunds"]:
        if not isinstance(refund, dict):
            raise RecordError("a refund must be an object")
        invoice, amount = refund.get("invoice"), refund.get("amount_usd")
        if not isinstance(invoice, str) or not invoice:
            raise RecordError("invoice must be text")
        if not isinstance(amount, Real) or amount < 0:
            raise RecordError("amount_usd must be an amount")
        refunds.append({"invoice": invoice, "amount_usd": amount})
    return refunds
