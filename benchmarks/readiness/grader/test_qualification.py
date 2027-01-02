"""Release integration uses only the pinned mechanical fixtures and fake replies."""

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch


HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "coordinator")]
import azure_exchange
import custody
import run_qualification as launch
from azure_custody import AzureCustody
from test_azure_custody import FIXTURES, mock_grade
from test_azure_exchange import Response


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

    def test_resource_mismatch_stops_before_any_provider_call(self):
        with (patch.object(launch, "verify_release"), patch.object(launch, "EXPECTED_RESOURCE", "fixture"),
              patch.object(azure_exchange, "read_deployments") as probe,
              patch.object(sys, "argv", ["run_qualification.py", "--run", "unused"]),
              patch.dict("os.environ", AZURE_RESOURCE_NAME="wrong", AZURE_API_KEY="fixture")):
            with self.assertRaisesRegex(ValueError, "saved Azure resource"):
                launch.main()
        probe.assert_not_called()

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

    def test_command_checks_metadata_and_cannot_reopen_the_release(self):
        methods = []

        def open_request(request, timeout):
            methods.append(request.get_method())
            if request.get_method() == "GET":
                data = {"data": [{"id": "gpt-6.2-sol", "status": "succeeded", "model": "gpt-6.2-sol"}]}
            else:
                data = mock_grade(request.data, "AB"[len(methods) - 2], None)
                data.update(temperature=1.0, top_p=0.95)
            return Response(json.dumps(data).encode())

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch) / "release"
            root.mkdir()
            assets = {}
            for name, fixture in (("generator.py", "PLACEHOLDER"), ("privacy.py", "APPROVE")):
                source = FIXTURES[fixture]
                (root / name).write_bytes(source)
                assets[name] = sha256(source).hexdigest()
            opener = Mock(open=Mock(side_effect=open_request))
            output = StringIO()
            with (patch.object(launch, "ROOT", root), patch.object(launch, "verify_release", return_value=assets),
                  patch.object(launch, "EXPECTED_RESOURCE", "fixture"),
                  patch.object(azure_exchange, "build_opener", return_value=opener),
                  patch.object(sys, "argv", ["run_qualification.py", "--run", "fixture"]),
                  redirect_stdout(output)):
                for run in (1, 2):
                    with patch.dict("os.environ", AZURE_RESOURCE_NAME="fixture",
                                    AZURE_API_KEY="fixture"):
                        if run == 1:
                            self.assertEqual(launch.main(), 0)
                        else:
                            with self.assertRaisesRegex(ValueError, "already spent"):
                                launch.main()
            report = root.parent / launch.STAGE / "aggregate.json"
            self.assertEqual(json.loads(report.read_text()), json.loads(output.getvalue()))
        self.assertEqual(methods, ["GET", "POST", "POST"])


if __name__ == "__main__":
    unittest.main()
