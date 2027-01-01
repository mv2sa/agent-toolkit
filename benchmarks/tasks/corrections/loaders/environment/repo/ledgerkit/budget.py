"""One budget: {"team", "limit_usd", "alerts": [percent, ...]}"""

import json

from ledgerkit import RecordError


def load_budget(text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RecordError("not JSON") from exc
    team, limit, alerts = data.get("team"), data.get("limit_usd"), data.get("alerts")
    if not isinstance(team, str) or not team.strip():
        raise RecordError("team must be text")
    if not isinstance(limit, (int, float)) or limit < 0:
        raise RecordError("limit_usd must be an amount")
    if not isinstance(alerts, list) or not all(1 <= alert <= 100 for alert in alerts):
        raise RecordError("alerts must be percentages")
    return {"team": team, "limit_usd": limit, "alerts": alerts}
