import json

import pytest

from ledgerkit import RecordError
from ledgerkit.adjustments import load_adjustments
from ledgerkit.budget import load_budget
from ledgerkit.invoices import load_invoice
from ledgerkit.quota import load_quota
from ledgerkit.refunds import load_refunds
from ledgerkit.seats import load_seats
from ledgerkit.summary import most_expensive, summarize
from ledgerkit.usage import load_usage

USAGE = {"records": [{"model": "m", "input_tokens": 10, "output_tokens": 0, "cost_usd": 1.5}]}


def test_valid_records_load():
    assert load_usage(json.dumps(USAGE)) == USAGE["records"]
    assert load_quota('{"plan": "pro", "monthly_tokens": 10, "used_tokens": 3}')["used_tokens"] == 3
    assert load_seats('{"seats": [{"email": "a@b.c", "active_days": 2}]}')[0]["active_days"] == 2
    assert load_refunds('{"refunds": [{"invoice": "I1", "amount_usd": 5}]}')[0]["amount_usd"] == 5
    assert load_adjustments('{"adjustments": [{"note": "credit", "amount_usd": -5}]}')[0]["amount_usd"] == -5
    assert load_invoice('{"number": "I1", "lines": []}')["lines"] == []
    assert load_budget('{"team": "t", "limit_usd": 10, "alerts": [50, 100]}')["alerts"] == [50, 100]


@pytest.mark.parametrize("load", [load_usage, load_refunds, load_seats, load_adjustments])
def test_text_that_is_not_json_is_refused(load):
    with pytest.raises(RecordError):
        load("{")


def test_summary():
    records = load_usage(json.dumps(USAGE))
    assert summarize(records) == {"total_usd": 1.5, "complete": True, "by_model": {"m": 1.5}}
    assert most_expensive(records) == "m"
