"""One plan's quota: {"plan", "monthly_tokens", "used_tokens"}"""

import json

from ledgerkit import RecordError


def load_quota(text):
    try:
        data = json.loads(text)
        quota = {
            "plan": data["plan"],
            "monthly_tokens": int(data["monthly_tokens"]),
            "used_tokens": int(data["used_tokens"]),
        }
    except (KeyError, ValueError) as exc:
        raise RecordError("invalid quota") from exc
    if not quota["plan"] or quota["monthly_tokens"] < 0 or quota["used_tokens"] < 0:
        raise RecordError("invalid quota")
    return quota
