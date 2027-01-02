"""Offline transport checks; all calls use an intercepted opener and fixture key."""

import json
import signal
import sys
import tempfile
import time
import unittest
from decimal import Decimal
from email.message import Message
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError


sys.path.insert(0, str(Path(__file__).resolve().parent))
from azure_exchange import AzureExchange, read_deployments
from azure_preflight import RESPONSE_BYTES


URL = "https://fixture.openai.azure.com/openai/v1/responses"
BOUND = Decimal("18.0864")


class Response:
    status = 200

    def __init__(self, payload):
        self.headers = Message()
        self.headers["Content-Type"] = "application/json"
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, maximum):
        return self.payload[:maximum]


class OfflineExchange(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.claims = Path(temporary.name) / "claims"
        self.opener = Mock()
        with patch("azure_exchange.build_opener", return_value=self.opener):
            self.send = AzureExchange(self.claims, "fixture", "dummy-key")

    def test_one_post_with_claim_before_egress_and_no_replay(self):
        def open_request(request, timeout):
            self.assertEqual(request.full_url, URL)
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(request.get_header("Api-key"), "dummy-key")
            self.assertGreater(timeout, 0)
            self.assertTrue((self.claims / "A.claim").is_file())
            return Response(b"{}")

        self.opener.open.side_effect = open_request
        self.assertEqual(self.send("A", URL, b"{}", BOUND, time.monotonic() + 5), b"{}")
        self.assertEqual(json.loads((self.claims / "A.status").read_text())["terminal"], "received")
        for path in self.claims.iterdir():
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertNotIn("dummy-key", path.read_text())
        with self.assertRaisesRegex(ValueError, "unexpected Azure request role"):
            self.send("A", URL, b"{}", BOUND, time.monotonic() + 5)
        with self.assertRaises(FileExistsError):
            AzureExchange(self.claims, "fixture", "dummy-key")
        self.opener.open.assert_called_once()

    def test_wrong_host_or_spend_cap_prevents_any_post(self):
        for url, budget in (("https://example.invalid", BOUND), (URL, Decimal("20.01"))):
            with self.assertRaisesRegex(ValueError, "Azure request route or budget"):
                self.send("A", url, b"{}", budget, time.monotonic() + 5)
        self.opener.open.assert_not_called()
        self.assertEqual(list(self.claims.iterdir()), [])

    def test_http_error_leaves_the_attempt_consumed(self):
        error_body = BytesIO(b"ignored provider diagnostic")
        self.opener.open.side_effect = HTTPError(URL, 429, "fixture diagnostic", {}, error_body)
        with self.assertRaisesRegex(ValueError, "^Azure exchange stopped$"):
            self.send("A", URL, b"{}", BOUND, time.monotonic() + 5)
        self.assertTrue(error_body.closed)
        self.assertEqual(json.loads((self.claims / "A.status").read_text())["terminal"], "unreconciled")
        with self.assertRaisesRegex(ValueError, "unexpected Azure request role"):
            self.send("B", URL, b"{}", BOUND, time.monotonic() + 5)
        self.opener.open.assert_called_once()

    def test_expired_deadline_rejects_before_egress(self):
        with self.assertRaisesRegex(ValueError, "^Azure exchange stopped$"):
            self.send("A", URL, b"{}", BOUND, time.monotonic() - 1)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0, 0))
        self.opener.open.assert_not_called()
        self.assertTrue((self.claims / "A.claim").is_file())

    def test_oversize_response_is_unreconciled(self):
        self.opener.open.return_value = Response(b"x" * (RESPONSE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "^Azure exchange stopped$"):
            self.send("A", URL, b"{}", BOUND, time.monotonic() + 5)
        self.assertEqual(json.loads((self.claims / "A.status").read_text())["terminal"], "unreconciled")

    def test_metadata_preflight_is_one_bodyless_get(self):
        self.opener.open.return_value = Response(b"{}")
        with patch("azure_exchange.build_opener", return_value=self.opener):
            result = read_deployments("fixture", "dummy-key", time.monotonic() + 5)
        self.assertEqual(result, b"{}")
        request = self.opener.open.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://fixture.openai.azure.com/openai/deployments?api-version=2023-03-15-preview",
        )
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertEqual(list(self.claims.iterdir()), [])

if __name__ == "__main__":
    unittest.main()
