"""Release integration uses only the pinned mechanical fixtures and fake replies."""

import json
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock, patch


HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "coordinator")]
import custody
import run_qualification as launch
from azure_custody import AzureCustody
from test_azure_custody import FIXTURES, mock_grade


class TestQualification(unittest.TestCase):
    def test_metadata_must_bind_the_exact_ready_deployment(self):
        fixture = {"id": "gpt-6.2-sol", "status": "succeeded", "model": "gpt-6.2-sol"}
        launch.check_deployment({"data": [fixture]}, "gpt-6.2-sol")
        for data in (
            {"data": [{**fixture, "id": "Sol-6.2"}]},
            {"data": [{**fixture, "status": "creating"}]},
            {"data": [{**fixture, "model": "gpt-6.3-astra"}]},
            {"data": [fixture, fixture]},
            {"data": [fixture], "nextLink": "partial"},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                launch.check_deployment(data, "gpt-6.2-sol")

    def test_complete_run_reports_aggregates_only(self):
        fixture = {"generator": FIXTURES["PLACEHOLDER"], "privacy": FIXTURES["APPROVE"]}
        calls = []

        def exchange(role, _url, body, _upper, _deadline):
            calls.append(role)
            return json.dumps(mock_grade(body, role, "disagree")).encode()

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            assets = {}
            for name, source in fixture.items():
                asset = f"{name}.py"
                (root / asset).write_bytes(source)
                assets[asset] = sha256(source).hexdigest()
            desk = AzureCustody(10, "fixture", launch.SERVING_MODELS, launch.RATES, exchange)
            with patch.object(launch, "ROOT", root):
                result = launch.qualify(custody, desk, assets)
        self.assertEqual(calls, ["A", "B", "C"])
        self.assertEqual(result["disposition"], "matched")
        self.assertEqual(result["counts"]["correct"], 24)
        self.assertEqual(result["stop_controls"], 12)
        self.assertTrue(result["cleanup"])
        self.assertNotIn("fixture", json.dumps(result))

    def test_preflight_diagnostic_does_not_disclose_failure_text(self):
        fixture = {"generator": FIXTURES["PLACEHOLDER"],
                   "privacy": b"def approve(_): return False\n"}
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            assets = {}
            for name, source in fixture.items():
                asset = f"{name}.py"
                (root / asset).write_bytes(source)
                assets[asset] = sha256(source).hexdigest()
            exchange = Mock()
            desk = AzureCustody(10, "fixture", launch.SERVING_MODELS, launch.RATES, exchange)
            with patch.object(launch, "ROOT", root):
                result = launch.qualify(custody, desk, assets)
        exchange.assert_not_called()
        self.assertTrue(result["cleanup"])
        self.assertEqual(result["preflight"]["role_failures"]["privacy"], "privacy projection rejected")
        self.assertNotIn("PLACEHOLDER", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
