"""Seat activity: {"seats": [{"email", "active_days"}]}"""

import json

from ledgerkit import RecordError


def load_seats(text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RecordError("not JSON") from exc
    seats = data.get("seats") if isinstance(data, dict) else None
    if not isinstance(seats, list):
        raise RecordError("seats must be a list")
    for seat in seats:
        if "email" not in seat or "active_days" not in seat:
            raise RecordError("email and active_days are required")
        if not isinstance(seat["email"], str) or not seat["email"]:
            raise RecordError("email must be text")
        if type(seat["active_days"]) not in (int, bool) or seat["active_days"] < 0:
            raise RecordError("active_days must be a count")
    return [{"email": seat["email"], "active_days": seat["active_days"]} for seat in seats]
