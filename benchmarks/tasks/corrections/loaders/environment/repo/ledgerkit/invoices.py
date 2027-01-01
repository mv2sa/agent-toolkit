"""One invoice: {"number", "lines": [{"sku", "quantity", "unit_price_usd"}]}"""

import json

from ledgerkit import RecordError


def _line(line):
    sku, quantity, price = line["sku"], line["quantity"], line["unit_price_usd"]
    if not isinstance(sku, str) or not sku:
        raise RecordError("sku must be text")
    if quantity != int(quantity) or quantity < 0:
        raise RecordError("quantity must be a count")
    if float(price) < 0:
        raise RecordError("unit_price_usd must be an amount")
    return {"sku": sku, "quantity": quantity, "unit_price_usd": price}


def load_invoice(text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RecordError("not JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("number"), str) or not data["number"]:
        raise RecordError("number must be text")
    if not data.get("lines"):
        return {"number": data["number"], "lines": []}
    try:
        return {"number": data["number"], "lines": [_line(line) for line in data["lines"]]}
    except (KeyError, TypeError) as exc:
        raise RecordError("invalid line") from exc
