"""Model-free Azure envelope and custody tests with a pinned mechanical fixture."""

import json
import os
from decimal import Decimal
from pathlib import Path
import runpy
import sys
import unittest


HERE = Path(__file__).resolve().parent
COORDINATOR = HERE / "coordinator"
sys.path[:0] = [str(HERE), str(COORDINATOR)]
from azure_custody import AzureCustody
import custody
from roles import Stop


FIXTURES = runpy.run_path(str(COORDINATOR / "test_offline.py"))
SERVING_MODEL = "gpt-6.2-sol-2026-11-17"
RATES = dict(input_rate=Decimal("4.8"), output_rate=Decimal("18"), cache_write_rate=Decimal("12"))


def mock_grade(body, role, mode):
    request = json.loads(body)
    assert request["model"] == "gpt-6.2-sol"
    assert request["reasoning"] == {"effort": "high"}
    assert request["store"] is False and request["tools"] == []
    message, = request["input"]
    assert message["role"] == "user"
    header, deck = message["content"].split("\n\n[", 1)
    assert custody.sha(header.encode()) == custody.GRADER
    rows = []
    for case in json.loads("[" + deck):
        statement, = case["statements"]
        district = case["task"] == "district"
        assert statement["text"] in (".", "..")
        positive = statement["text"] == "."
        rows.append(dict(id=case["id"],
                         meaning=("warning" if district else "split") if positive else "absent",
                         support=[statement["id"]] if positive else [],
                         total=4_200 if positive and not district else None))
    if mode == "disagree" and role == "B":
        next(row for row in rows if row["meaning"] == "warning").update(meaning="absent", support=[])
    if mode == "decimal-judgment":
        next(row for row in rows if row["total"] is not None)["total"] = 4_200.0
    return {
        "model": SERVING_MODEL,
        "status": "completed",
        "id": "fixture-" + ("A" if mode == "duplicate" else role),
        "reasoning": {"effort": "high"},
        "output": [{"type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": json.dumps(rows)}]}],
        "usage": {"input_tokens": 2_000, "output_tokens": 800, "total_tokens": 2_800,
                  "input_tokens_details": {"cached_tokens": 0},
                  "output_tokens_details": {"reasoning_tokens": 100}},
    }


class MockAzureCustody(unittest.TestCase):
    def exercise(self, mode=None, *, rates=RATES, blocked=False, error=None):
        calls = []

        def exchange(role, url, request, bound, deadline):
            calls.append(role)
            self.assertEqual(url, "https://fixture.openai.azure.com/openai/v1/responses")
            self.assertEqual(bound, Decimal("18.0864"))
            data = mock_grade(request, role, mode)
            if mode == "bad-model":
                data["model"] = "other"
            if mode == "bad-effort":
                data["reasoning"]["effort"] = "low"
            if mode == "bad-usage":
                data["usage"]["total_tokens"] += 1
            return json.dumps(data).encode()

        privacy = b"def approve(_): return False\n" if blocked else FIXTURES["APPROVE"]
        run = AzureCustody(10, "fixture", (SERVING_MODEL,), rates, exchange)
        sources = dict(generator=FIXTURES["PLACEHOLDER"], privacy=privacy, A=None, B=None, C=None)
        original_fds = set(os.listdir("/proc/self/fd"))
        with custody.stop_handlers(run):
            try:
                if error:
                    with self.assertRaises(error):
                        run.execute(sources)
                else:
                    run.execute(sources)
            finally:
                self.assertTrue(run.cleanup())
        self.assertEqual(set(os.listdir("/proc/self/fd")), original_fds)
        return calls, run.progress

    def test_no_adjudication_for_agreeing_decks(self):
        calls, result = self.exercise()
        self.assertEqual(calls, ["A", "B"])
        self.assertEqual(result["counts"]["correct"], 24)
        self.assertEqual(sum(result["receipts"]["stops"].values()), 12)

    def test_full_third_deck_only_for_a_valid_disagreement(self):
        calls, result = self.exercise("disagree")
        self.assertEqual(calls, ["A", "B", "C"])
        self.assertEqual(result["agreement"]["adjudicated"], 1)
        self.assertEqual(result["counts"]["correct"], 24)

    def test_privacy_rejection_prevents_contact(self):
        calls, _ = self.exercise(blocked=True, error=Stop)
        self.assertEqual(calls, [])

    def test_budget_rejection_prevents_contact(self):
        calls, _ = self.exercise(rates={**RATES, "output_rate": Decimal("30")}, error=ValueError)
        self.assertEqual(calls, [])

    def test_invalid_provider_evidence_stops_after_first_request(self):
        for mode in ("bad-model", "bad-effort", "bad-usage"):
            with self.subTest(mode=mode):
                calls, _ = self.exercise(mode, error=ValueError)
                self.assertEqual(calls, ["A"])

    def test_duplicate_cannot_trigger_adjudication(self):
        calls, _ = self.exercise("duplicate", error=ValueError)
        self.assertEqual(calls, ["A", "B"])

    def test_decimal_judgments_still_stop_before_a_second_request(self):
        calls, result = self.exercise("decimal-judgment", error=Stop)
        self.assertEqual(calls, ["A"])
        self.assertEqual(result["phase"], "A")


if __name__ == "__main__":
    unittest.main()
