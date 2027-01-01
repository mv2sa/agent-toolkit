"""Model usage: {"records": [{"model", "input_tokens", "output_tokens", "cost_usd"}]}"""

import json

from ledgerkit import RecordError


def _tokens(record, name):
    value = record.get(name)
    if not isinstance(value, int) or value < 0:
        raise RecordError(f"{name} must be a count")
    return value


def load_usage(text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RecordError("not JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise RecordError("records must be a list")
    records = []
    for record in data["records"]:
        if not record.get("model"):
            raise RecordError("model is required")
        cost = record["cost_usd"]
        if cost is not None and cost < 0:
            raise RecordError("cost_usd must not be negative")
        records.append({
            "model": record["model"],
            "input_tokens": _tokens(record, "input_tokens"),
            "output_tokens": _tokens(record, "output_tokens"),
            "cost_usd": cost,
        })
    return records
