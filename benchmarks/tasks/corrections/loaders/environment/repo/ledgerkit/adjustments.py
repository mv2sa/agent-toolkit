"""Manual adjustments, where a credit is negative: {"adjustments": [{"note", "amount_usd"}]}"""

import json

from ledgerkit import RecordError

LARGEST = 1e308


def load_adjustments(text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RecordError("not JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("adjustments"), list):
        raise RecordError("adjustments must be a list")
    adjustments = []
    for entry in data["adjustments"]:
        if not isinstance(entry, dict):
            raise RecordError("an adjustment must be an object")
        note, amount = entry.get("note"), entry.get("amount_usd")
        if not isinstance(note, str) or not note:
            raise RecordError("note must be text")
        if type(amount) not in (int, float) or not -LARGEST <= amount <= LARGEST:
            raise RecordError("amount_usd must be an amount")
        adjustments.append({"note": note, "amount_usd": amount})
    return adjustments
