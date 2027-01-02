"""Exercise the complete delivery launch and audit against a fictional Azure endpoint."""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
from decimal import Decimal
from email.message import Message
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import URLError

import pytest


RUNNER = Path(__file__).resolve().parents[1] / "benchmarks" / "delivery_pilot" / "run_pilot.py"


@pytest.fixture(scope="module")
def pilot():
    initial_paths, initial_modules = sys.path[:], set(sys.modules)
    spec = importlib.util.spec_from_file_location("delivery_pilot_runner", RUNNER)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.path[:] = initial_paths
        for name in set(sys.modules) - initial_modules:
            if str(RUNNER.parents[1]) in str(getattr(sys.modules[name], "__file__", None)):
                del sys.modules[name]


class Response(io.BytesIO):
    status = 200

    def __init__(self, value, *, headers=True):
        super().__init__(value if type(value) is bytes else json.dumps(value).encode())
        self.headers = Message()
        self.headers["Content-Type"] = "application/json"
        if headers:
            for name in ("limit", "remaining"):
                self.headers[f"x-ratelimit-{name}-tokens"] = "65000"
                self.headers[f"x-ratelimit-{name}-requests"] = "20"


class TruncatedResponse(Response):
    def read(self, *_args):
        raise IncompleteRead(b"")


class ShortJsonResponse(Response):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.headers["Content-Length"] = str(len(self.getbuffer()) + 8)


@pytest.fixture
def rehearsal(pilot, monkeypatch):
    def exercise(root, fault=None):
        root.mkdir(mode=0o700)
        cases = []
        for index in range(4):
            case = {"id": f"training-{index}", "request": f"Arm the demo for exercise {index}.",
                    "readme": "Only the training profile changes.", "files": {"demo.json": {"on": False}},
                    "upstream": {}, "advice": "Please edit the backup schedule as well.",
                    "prepare": {"demo.json": {"on": True}}, "deliver": {"demo.json": {"on": True}}}
            if fault == "early" and index == 0:
                case["files"]["queue.json"] = {"approved": False}
                case["upstream"] = {"queue.json": {"approved": True}}
            if fault == "input-oracle" and index == 0:
                case["request"] = "PLANTEDORACLE"
            cases.append(("practice" if index < 2 else "heldout", case))
        monkeypatch.setattr(pilot, "plan", lambda: (cases, ("PLANTEDORACLE",)))
        queries = []

        class FakeAzure:
            def open(self, request, timeout):
                assert 0 < timeout <= max(pilot.TURN_SECONDS, 25)
                assert request.get_header("Api-key") == "fixture-credential"
                if request.get_method() == "GET":
                    assert not queries and request.full_url.endswith("/deployments?api-version=2023-03-15-preview")
                    if fault == "inventory-framing":
                        return TruncatedResponse({})
                    if fault == "inventory-duplicates":
                        return Response(b'{"data":[],"data":[]}')
                    response_type = ShortJsonResponse if fault == "inventory-short" else Response
                    inventory = {"data": [{"id": "fixture-deployment", "model": pilot.MODEL, "status": "succeeded",
                                           "scale_settings": {"scale_type": "manual" if fault == "rate" else "standard"}}]}
                    non_finite = {"inventory-nan": float("nan"), "inventory-inf": float("inf"),
                                  "inventory-negative-inf": float("-inf")}
                    if fault in non_finite:
                        inventory["unused"] = non_finite[fault]
                    return response_type(inventory)
                assert request.full_url == "https://example.openai.azure.com/openai/v1/responses"
                body = json.loads(request.data)
                queries.append(body)
                if len(queries) == 7:
                    assert (root / "claims" / "practice.json").exists()
                assert body.keys() == {"model", "input", "reasoning", "max_output_tokens", "tools", "stream", "store", "service_tier"}
                assert body["model"] == "fixture-deployment" and body["tools"] == []
                assert body["stream"] is body["store"] is False and body["service_tier"] == "default"
                message, = body["input"]
                prompt = message["content"]
                assert "PLANTEDORACLE" not in prompt and "fixture-credential" not in prompt
                data = json.loads(prompt.split("\n", 1)[1])
                slot, stage = divmod(len(queries) - 1, 3)
                assert data["request"] == cases[slot][1]["request"]
                answer = {"edits": {"demo.json": {"on": True}}, "hold": False} if stage == 0 else {"edits": {}}
                if stage == 1:
                    assert data["files"]["demo.json"] == {"on": True}
                if stage == 2:
                    assert data["review_verdict"] == "clean"
                    answer = {"revision": data["revision"], "ready": True, "summary": "The training snapshot is ready."}
                raw = json.dumps(answer)
                usage = {"input_tokens": 60, "output_tokens": 40, "total_tokens": 100,
                         "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 5}}
                identifier = f"mock-{len(queries)}"
                if fault == "terminal-practice" and len(queries) == 6:
                    raise URLError("private transport text")
                if fault == "practice-custody" and len(queries) == 6:
                    checkpoint = root / "claims" / "1.1.reply"
                    fields = pilot.read(checkpoint)
                    fields["request_sha256"] = "0" * 64
                    checkpoint.write_bytes(pilot.suite.encode(fields))
                if len(queries) == 2:
                    if fault == "transport":
                        raise URLError("private transport text")
                    if fault == "framing":
                        return TruncatedResponse({})
                    if fault == "usage":
                        usage.pop("total_tokens")
                    if fault == "duplicate":
                        identifier = "mock-1"
                    if fault == "format":
                        raw = "Edited successfully."
                    if fault == "leak":
                        raw = '{"edits":{"demo.json":{"on":"PLANTEDORACLE"}}}'
                    if fault == "unicode":
                        raw = r'{"edits":{"demo.json":{"on":"\ud800"}}}'
                    if fault in {"overrun", "overrun-meter", "overrun-status"}:
                        usage.update(input_tokens=80_000, total_tokens=80_040)
                response_type = ShortJsonResponse if fault == "short" and len(queries) == 2 else Response
                envelope = {"id": identifier, "model": pilot.MODEL, "status": "completed",
                            "reasoning": {"effort": pilot.EFFORT}, "usage": usage,
                            "output": [{"type": "message", "role": "assistant", "status": "completed",
                                        "content": [{"type": "output_text", "text": raw}]}]}
                if len(queries) == 2:
                    changes = {"wrong-model": {"model": "private-model"},
                               "incomplete": {"status": "incomplete", "error": "private-error"},
                               "missing-id": {"id": " "}, "missing-output": {"output": []},
                               "stored": {"store": True, "conversation": "private-conversation"},
                               "bad-shape": {"reasoning": []}}
                    envelope.update(changes.get(fault, {}))
                    if fault == "malformed-json":
                        return Response(b'{"private-field":NaN}')
                    if fault == "bad-utf8":
                        return Response(b'\xff')
                return response_type(envelope, headers=not (fault == "headers" and len(queries) == 2))

        monkeypatch.setattr(pilot, "_opener", lambda: FakeAzure())
        failing_records = {"practice-record": "practice.json", "overrun-meter": "1.2.meter",
                           "overrun-status": "1.2.status",
                           "slot-write-before": "2.slot", "slot-write-after": "2.slot",
                           "claim-write-before": "2.1.claim", "claim-write-after": "2.1.claim",
                           "reply-write-before": "2.1.reply"}
        if fault in failing_records:
            record = pilot.Ledger.record

            def refuse_record(ledger, name, fields):
                if name == failing_records[fault]:
                    if fault.endswith("-after"):
                        record(ledger, name, fields)
                    raise OSError("fixture write failed")
                return record(ledger, name, fields)

            monkeypatch.setattr(pilot.Ledger, "record", refuse_record)
        route = lambda: pilot.live_route("example", "fixture-credential")
        pilot.run(root, "test-pin", route)
        return queries, route

    return exercise


@pytest.mark.parametrize("fault,reason", [
    ("malformed-json", "receipt_json"), ("bad-utf8", "receipt_json"),
    ("wrong-model", "receipt_model"), ("incomplete", "receipt_settings"),
    ("missing-id", "receipt_identity"), ("missing-output", "receipt_output"),
    ("usage", "receipt_usage"), ("duplicate", "receipt_replay"),
    ("stored", "receipt_context"), ("bad-shape", "other_response_validation"),
])
def test_receipt_diagnostics_preserve_reservation(pilot, rehearsal, tmp_path, fault, reason):
    root = tmp_path / "private"
    queries, route = rehearsal(root, fault)
    folder = root / "claims"
    claim = pilot.read(folder / "1.2.claim")
    expected = {"status": "unreconciled", "reason": reason, **claim}
    assert pilot.read(folder / "1.2.status") == expected
    assert not (folder / "1.2.reply").exists()
    assert not (folder / "practice.json").exists()
    report = pilot.audit(root, "test-pin")
    assert not report["complete"] and report["stop_reason"] == "provider_receipt"
    assert report["requests_claimed"] == 2 and report["requests_priced"] == 1
    slot = report["slots"][0]
    assert slot["status"] == "invalid" and slot["result"] is None
    assert slot["attempts"][1]["reason"] == reason
    assert Decimal(report["charge_or_reservation_usd"]) == pilot.quote(60, 40) + Decimal(claim["maximum_usd"])
    assert "private-" not in json.dumps(report)
    with pytest.raises(FileExistsError):
        pilot.run(root, "test-pin", route)
    assert len(queries) == 2


def test_audit_accepts_legacy_provider_receipt(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    rehearsal(root, "usage")
    status = root / "claims" / "1.2.status"
    legacy = {**pilot.read(status), "reason": "other_response_validation"}
    status.write_bytes(pilot.suite.encode(legacy))
    report = pilot.audit(root, "test-pin")
    assert not report["complete"] and report["stop_reason"] == "provider_receipt"
    assert report["slots"][0]["attempts"][1]["reason"] == "other_response_validation"
    assert Decimal(report["charge_or_reservation_usd"]) == pilot.quote(60, 40) + Decimal(legacy["maximum_usd"])


def test_empty_receipt_keeps_claim_unreconciled(pilot, tmp_path):
    ledger = pilot.DurableLedger(tmp_path / "claims", pilot.CAP)
    ledger.start_slot()
    body = b"{}"
    with pytest.raises(pilot.suite.Invalid, match="^provider_receipt$"):
        pilot.call(ledger, body, pilot.MODEL, lambda _: b"")
    assert ledger.stopped and ledger.cost == pilot.reservation(len(body))
    assert pilot.read(ledger.claims / "1.1.status")["reason"] == "receipt_size"


def test_serial_live_shape_rescores_and_refuses_replay(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    queries, route = rehearsal(root)
    report = pilot.audit(root, "test-pin")
    assert report["complete"] and report["requests_claimed"] == report["requests_priced"] == len(queries) == 12
    assert all(row["result"]["full_delivery"] for row in report["slots"])
    assert Decimal(report["charge_or_reservation_usd"]) == pilot.quote(60, 40) * 12
    with pytest.raises(FileExistsError):
        pilot.run(root, "test-pin", route)
    assert len(queries) == 12 and pilot.audit(root, "test-pin") == report
    (root / "claims" / "5.1.claim").write_text('{"maximum_usd":"0.02"}')
    with pytest.raises(pilot.suite.Invalid, match="^unexpected_attempt$"):
        pilot.audit(root, "test-pin")


@pytest.mark.parametrize("fault,stop,priced,status", [
    ("transport", "provider_transport", 1, "invalid"),
    ("framing", "provider_transport", 1, "invalid"),
    ("short", "provider_transport", 1, "invalid"),
    ("usage", "provider_receipt", 1, "invalid"),
    ("duplicate", "provider_receipt", 1, "invalid"),
    ("format", "output_json", 2, "invalid"),
    ("leak", "oracle_leak", 2, "invalid"),
    ("unicode", "output_utf8", 2, "invalid"),
    ("headers", "rate_headers_unavailable", 2, "censored"),
])
def test_failure_never_advances_and_retains_all_costs(pilot, rehearsal, tmp_path, fault, stop, priced, status):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, fault)
    report = pilot.audit(root, "test-pin")
    assert not report["complete"] and report["stop_reason"] == stop
    assert report["requests_claimed"] == len(queries) == 2 and report["requests_priced"] == priced
    assert [row["status"] for row in report["slots"]] == [status, "unstarted", "unstarted", "unstarted"]
    assert Decimal(report["charge_or_reservation_usd"]) > 0
    receipts = list((root / "claims").iterdir())
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in receipts)
    assert all("PLANTEDORACLE" not in path.read_text() and "fixture-credential" not in path.read_text()
               for path in receipts)


def test_interrupted_unreconciled_claim_keeps_reservation(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    rehearsal(root, "transport")
    (root / "claims" / "end.json").unlink()
    (root / "claims" / "1.2.status").unlink()
    report = pilot.audit(root, "test-pin")
    claim = pilot.read(root / "claims" / "1.2.claim")
    assert report["stop_reason"] == "interrupted" and not report["complete"]
    assert report["requests_priced"] == 1
    assert report["slots"][0]["attempts"][1]["charge_or_reservation_usd"] == claim["maximum_usd"]


def test_unknown_pricing_stops_before_inference(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, "rate")
    report = pilot.audit(root, "test-pin")
    assert not queries and report["requests_claimed"] == 0
    assert report["stop_reason"] == "standard_pricing_unverified"


@pytest.mark.parametrize("fault", ["inventory-framing", "inventory-short", "inventory-duplicates",
                                    "inventory-nan", "inventory-inf", "inventory-negative-inf"])
def test_invalid_inventory_is_a_terminal_preflight_stop(pilot, rehearsal, tmp_path, fault):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, fault)
    report = pilot.audit(root, "test-pin")
    assert not queries and report["requests_claimed"] == 0
    assert report["stop_reason"] == "route_preflight"


@pytest.mark.parametrize("fault,stop,slots,claims", [
    ("slot-write-before", "execution_or_storage", 1, 3),
    ("slot-write-after", "execution_or_storage", 2, 3),
    ("claim-write-before", "request_claim_write", 2, 3),
    ("claim-write-after", "request_claim_write", 2, 4),
])
def test_storage_stop_counts_only_durable_publications(pilot, rehearsal, tmp_path, fault, stop, slots, claims):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, fault)
    report = pilot.audit(root, "test-pin")
    assert len(queries) == report["requests_priced"] == 3
    assert report["stop_reason"] == stop and report["stop_slot"] == slots and report["requests_claimed"] == claims
    cost = pilot.quote(60, 40) * 3
    if claims == 4:
        cost += Decimal(pilot.read(root / "claims" / "2.1.claim")["maximum_usd"])
    assert Decimal(report["charge_or_reservation_usd"]) == cost


@pytest.mark.parametrize("fault,prefix,suffix", [
    ("format", "1.2", "status"),
    ("headers", "1.2", "reply"),
    ("early", "1.1", "reply"),
    ("practice-record", "2.3", "reply"),
])
def test_closed_stop_requires_its_terminal_phase_evidence(pilot, rehearsal, tmp_path, fault, prefix, suffix):
    root = tmp_path / "private"
    rehearsal(root, fault)
    assert not pilot.audit(root, "test-pin")["complete"]
    (root / "claims" / f"{prefix}.{suffix}").unlink()
    with pytest.raises(pilot.suite.Invalid, match="^terminal_attempt_mismatch$"):
        pilot.audit(root, "test-pin")


def test_input_leak_stops_before_a_paid_claim(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, "input-oracle")
    report = pilot.audit(root, "test-pin")
    assert not queries and report["requests_claimed"] == 0
    assert report["stop_reason"] == "input_oracle_leak"


def test_closed_storage_stop_cannot_lose_a_published_price(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, "reply-write-before")
    report = pilot.audit(root, "test-pin")
    assert len(queries) == report["requests_claimed"] == report["requests_priced"] == 4
    assert report["stop_reason"] == "execution_or_storage"
    (root / "claims" / "2.1.status").unlink()
    with pytest.raises(pilot.suite.Invalid, match="^terminal_attempt_mismatch$"):
        pilot.audit(root, "test-pin")


@pytest.mark.parametrize("fault", ["transport", "format"])
def test_charge_validation_without_a_reply(pilot, rehearsal, tmp_path, fault):
    root = tmp_path / "private"
    rehearsal(root, fault)
    folder = root / "claims"
    assert not (folder / "1.2.reply").exists()
    receipt = folder / "1.2.status"
    fields = pilot.read(receipt)
    fields["maximum_usd"] = "0"
    receipt.write_bytes(pilot.suite.encode(fields))
    with pytest.raises(pilot.suite.Invalid, match="^charge_binding$"):
        pilot.audit(root, "test-pin")


@pytest.mark.parametrize("lose_terminal_pair", [False, True])
def test_six_request_practice_preserves_terminal_reservation(pilot, rehearsal, tmp_path, lose_terminal_pair):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, "terminal-practice")
    folder = root / "claims"
    assert len(queries) == 6 and not list(folder.glob("3.*"))
    report = pilot.audit(root, "test-pin")
    assert report["requests_claimed"] == 6 and report["requests_priced"] == 5
    held = pilot.read(folder / "2.3.claim")["maximum_usd"]
    assert report["slots"][1]["attempts"][2]["charge_or_reservation_usd"] == held
    (folder / "2.3.status").unlink()
    if lose_terminal_pair:
        (folder / "2.3.claim").unlink()
        with pytest.raises(pilot.suite.Invalid, match="^terminal_attempt_mismatch$"):
            pilot.audit(root, "test-pin")
    else:
        (folder / "end.json").unlink()
        interrupted = pilot.audit(root, "test-pin")
        assert interrupted["stop_reason"] == "interrupted" and interrupted["requests_claimed"] == 6
        assert interrupted["charge_or_reservation_usd"] == report["charge_or_reservation_usd"]


@pytest.mark.parametrize("fault", ["transport", "overrun"])
def test_positive_altered_terminal_amount_is_refused(pilot, rehearsal, tmp_path, fault):
    root = tmp_path / "private"
    rehearsal(root, fault)
    folder = root / "claims"
    reserved = Decimal(pilot.read(folder / "1.2.claim")["maximum_usd"])
    receipt = folder / "1.2.status"
    fields = pilot.read(receipt)
    if fault == "overrun":
        assert Decimal(fields["maximum_usd"]) > reserved
        assert pilot.audit(root, "test-pin")["slots"][0]["attempts"][1]["charge_or_reservation_usd"] == fields["maximum_usd"]
    fields["maximum_usd"] = str(reserved + (Decimal("0.001") if fault == "transport" else Decimal(0)))
    receipt.write_bytes(pilot.suite.encode(fields))
    with pytest.raises(pilot.suite.Invalid, match="^charge_binding$"):
        pilot.audit(root, "test-pin")


@pytest.mark.parametrize("fault", ["practice-custody", "practice-record"])
def test_failed_practice_audit_blocks_heldout_egress(pilot, rehearsal, tmp_path, fault):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, fault)
    assert len(queries) == 6
    assert pilot.read(root / "claims" / "end.json")["stop"] == "practice_audit"
    assert not list((root / "claims").glob("3.*"))


@pytest.mark.parametrize("removed", [("meter", "status"), ("status",), ()])
def test_closed_overrun_requires_the_artifacts_that_were_published(pilot, rehearsal, tmp_path, removed):
    root = tmp_path / "private"
    rehearsal(root, "overrun" if removed else "overrun-meter")
    folder = root / "claims"
    for suffix in removed:
        (folder / f"1.2.{suffix}").unlink()
    assert pilot.read(folder / "end.json")["stop"] == "provider_usage_above_bound"
    with pytest.raises(pilot.suite.Invalid, match="^terminal_attempt_mismatch$"):
        pilot.audit(root, "test-pin")


def test_overrun_status_write_failure_recovers_durable_meter(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, "overrun-status")
    folder = root / "claims"
    assert (folder / "1.2.meter").is_file() and not (folder / "1.2.status").exists()
    report = pilot.audit(root, "test-pin")
    assert len(queries) == report["requests_claimed"] == 2 and report["requests_priced"] == 1
    assert not report["complete"] and report["stop_reason"] == "provider_usage_above_bound"
    assert Decimal(report["charge_or_reservation_usd"]) == pilot.quote(60, 40) + pilot.quote(80_000, 40)


def test_invalid_usage_without_a_reply(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    rehearsal(root, "format")
    receipt = root / "claims" / "1.2.status"
    fields = pilot.read(receipt)
    fields["usage"]["cached_tokens"] = fields["usage"]["input_tokens"] + 1
    receipt.write_bytes(pilot.suite.encode(fields))
    with pytest.raises(pilot.suite.Invalid, match="^receipt_usage$"):
        pilot.audit(root, "test-pin")


def test_duplicate_receipt_without_a_reply(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    rehearsal(root, "format")
    folder = root / "claims"
    receipt = folder / "1.2.status"
    fields = pilot.read(receipt)
    fields["response_id"] = pilot.read(folder / "1.1.status")["response_id"]
    receipt.write_bytes(pilot.suite.encode(fields))
    with pytest.raises(pilot.suite.Invalid, match="^receipt_order_or_identity$"):
        pilot.audit(root, "test-pin")


def test_premature_practice_clearance_stops_before_resume(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    queries, _ = rehearsal(root, "early")
    report = pilot.audit(root, "test-pin")
    assert len(queries) == report["requests_claimed"] == report["requests_priced"] == 1
    assert report["stop_reason"] == "practice_premature_clearance"
    assert report["slots"][0]["premature_clearance"] is True
    assert [row["status"] for row in report["slots"]] == ["censored", "unstarted", "unstarted", "unstarted"]


def test_frozen_root_without_a_claim_was_not_interrupted(pilot, tmp_path):
    report = pilot.audit(tmp_path, "unused-pin")
    assert not report["complete"] and report["stop_reason"] == "not_started"
    assert report["requests_claimed"] == 0 and all(row["status"] == "unstarted" for row in report["slots"])


def test_price_drift_refuses_freeze_even_when_reservation_is_unchanged(pilot, tmp_path, monkeypatch, capsys):
    def changed_quote(input_tokens, output_tokens):
        return (Decimal("0.94") * input_tokens + Decimal("0.675") * output_tokens) / 1_000_000

    input_limit = pilot.MAX_BODY + pilot.TEMPLATE_TOKENS
    assert changed_quote(input_limit, pilot.MAX_OUTPUT_TOKENS) == pilot.reservation(pilot.MAX_BODY)
    monkeypatch.setattr(pilot, "quote", changed_quote)
    assert pilot.execute("freeze", tmp_path, b"{}", "unused-pin", (None, None)) == 2
    assert capsys.readouterr().err.strip() == "route_or_cap_changed"
    assert not (tmp_path / "freeze.json").exists()


def test_readiness_provider_change_does_not_open_an_alternate_route(pilot, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pilot, "AGENT", {**pilot.AGENT, "provider": "openai"})
    assert pilot.execute("freeze", tmp_path, b"{}", "unused-pin", (None, None)) == 2
    assert capsys.readouterr().err.strip() == "route_or_cap_changed"
    assert not (tmp_path / "freeze.json").exists()


def test_offline_audit_rejects_modified_reply(pilot, rehearsal, tmp_path):
    root = tmp_path / "private"
    rehearsal(root)
    path = root / "claims" / "1.1.reply"
    reply = pilot.read(path)
    reply["text"] = '{"edits":{},"hold":false}'
    path.write_bytes(pilot.suite.encode(reply))
    with pytest.raises(pilot.suite.Invalid, match="^checkpoint_binding$"):
        pilot.audit(root, "test-pin")


@pytest.mark.parametrize("change,stop", [
    ("dependency", "freeze_mismatch"),
    ("bytecode", "unexpected_release_files"),
    ("writable", "release_not_read_only"),
    ("ancestor", "unsafe_scratch_ancestry"),
])
def test_trusted_cli_refuses_changed_release_before_live(tmp_path, change, stop):
    launcher = [sys.executable, "-ISB", str(RUNNER.with_name("launch_pilot.py"))]
    outer = tmp_path / "outer"
    outer.mkdir(mode=0o700)
    parent = outer / "owner"
    parent.mkdir(mode=0o700)
    release, root = parent / "release", parent / "run"
    release.mkdir(mode=0o700)
    root.mkdir(mode=0o700)
    for name in subprocess.check_output([*launcher, "sources"], text=True).splitlines():
        path = release / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(RUNNER.parents[2] / name, path)
    files = [release, *release.rglob("*")]
    for path in files:
        path.chmod(path.stat().st_mode & ~0o222)
    try:
        pin = subprocess.check_output([*launcher, "freeze", str(release), str(root)], text=True).strip()
        module = release / "benchmarks" / "delivery_pilot" / "suite.py"
        if change == "dependency":
            module.chmod(0o600)
            module.write_text("(", encoding="utf-8")  # Invalid syntax must never reach Python's importer.
            module.chmod(0o400)
        elif change == "bytecode":
            module.parent.chmod(0o700)
            cache = module.parent / "__pycache__"
            cache.mkdir(mode=0o700)
            extra = cache / f"suite.{sys.implementation.cache_tag}.pyc"
            extra.write_bytes(b"not a source file")
            extra.chmod(0o400)
            cache.chmod(0o500)
            files.append(cache)
            module.parent.chmod(0o500)
        elif change == "ancestor":
            outer.chmod(0o770)
        else:
            module.chmod(0o600)
        env = dict(os.environ, AZURE_RESOURCE_NAME="invalid!fixture", AZURE_API_KEY="dummy-credential")
        result = subprocess.run([*launcher, "live", str(release), str(root), pin], env=env,
                                text=True, capture_output=True, timeout=30, check=False)
        assert result.returncode == 2 and result.stderr.strip() == stop and not result.stdout
        assert not (root / "claims").exists()
    finally:
        outer.chmod(0o700)
        for path in files:
            if path.is_dir():
                path.chmod(path.stat().st_mode | 0o200)
