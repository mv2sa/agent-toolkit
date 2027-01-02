"""Verified worker for the 6.4 configuration delivery pilot."""

import re
import sys
import time
from decimal import Decimal
from hashlib import sha256
from http.client import HTTPException
from json import JSONDecodeError
from pathlib import Path
from urllib.request import Request

if __name__ == "__main__":
    raise SystemExit("Use the trusted launch_pilot.py entry point.")

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
READINESS = BENCH / "readiness"
GRADER = READINESS / "grader"
sys.path[:0] = [str(path) for path in (HERE, READINESS, READINESS / "runtime", GRADER,
                                      GRADER / "coordinator", BENCH / "scripts")]

import suite
from azure_custody import decode_response, unpack_provider_response
from azure_exchange import _azure_url, _json_body, _opener
from azure_preflight import INPUT_BOUND, OUTPUT_LIMIT
from benchmark_preflight import check_scratch
from deployment import choose_deployment
from gate import TEMPLATE_TOKENS, Ledger, publish, quote, reservation
from preflight import RateObserver, assess
from settings import AGENT, AGENT_MODEL, same_model
from wire import EFFORT, FAILURE_REASONS, MAX_OUTPUT_TOKENS, MODEL, RequestReason, RequestStop


CAP = Decimal("0.60")
MAX_BODY = 32 * 1024
PRACTICE_SLOTS = 2
ROUTE = "azure/gpt-6-luna#high"
TURN_SECONDS = 40
# The shared decoder's fixed messages are inputs only. Never persist an
# exception message or any value read from the provider as a diagnostic.
RECEIPT_DIAGNOSTICS = {
    "json": "receipt_json",
    "schema": "receipt_json",
    "invalid Azure response number": "receipt_json",
    "Azure response size": "receipt_size",
    "Azure serving model": "receipt_model",
    "Azure response settings": "receipt_settings",
    "Azure response identity": "receipt_identity",
    "Azure output type": "receipt_output",
    "Azure assistant message": "receipt_output",
    "Azure output text": "receipt_output",
    "Azure empty judgment": "receipt_output",
    "Azure token accounting": "receipt_usage",
}
RECEIPT_REASONS = set(RECEIPT_DIAGNOSTICS.values()) | {
    "other_response_validation", "receipt_replay", "receipt_context",
}
TERMINAL_RECEIPTS = {
    "provider_transport": {"transport"},
    "provider_receipt": RECEIPT_REASONS,
    "provider_usage_above_bound": {"other_response_validation", "charge_above_reservation"},
    "provider_charge_above_bound": {None},
}
PRICED_STOPS = {"output_size", "output_utf8", "output_json", "output_schema", "oracle_leak", "checkpoint_binding"}
CHECKPOINT_STOPS = {"rate_headroom_insufficient", "rate_headers_unavailable", "practice_premature_clearance",
                    "practice_false_clearance", "practice_audit"}
STOP_REASONS = {reason.value for reason in RequestReason} | {
    "route_preflight", "standard_pricing_unverified", "request_size", "input_oracle_leak", "interrupted",
    "execution_or_storage",
} | TERMINAL_RECEIPTS.keys() | PRICED_STOPS | CHECKPOINT_STOPS


class DurableLedger(Ledger):
    failure_reasons = FAILURE_REASONS | RECEIPT_REASONS

    def __init__(self, claims, cap):
        super().__init__(claims, cap)
        self.published = set()

    def record(self, name, fields):
        published = False
        try:
            super().record(name, fields)
            published = True
        finally:
            # Publication can fail after the file is linked. Retain that evidence.
            if published or (self.claims / name).is_file():
                self.published.add(name)


def plan():
    cases = suite.load_cases()
    schedule = [(partition, case) for partition, rows in cases.items() for case in rows]
    return schedule, tuple(case["marker"] for _, case in schedule)


def request_body(alias, case, previous, markers):
    try:
        prompt = suite.request(case, previous, markers)
    except suite.Invalid:
        raise suite.Invalid("input_oracle_leak") from None
    body = suite.encode({"model": alias, "input": [{"role": "user", "content": prompt}],
                         "reasoning": {"effort": EFFORT}, "max_output_tokens": MAX_OUTPUT_TOKENS,
                         "tools": [], "stream": False, "store": False, "service_tier": "default"})
    if len(body) > MAX_BODY:
        raise suite.Invalid("request_size")
    return body


class FramedJson(RateObserver):
    def observe(self, headers):
        super().observe(headers)
        self.content_lengths = headers.get_all("Content-Length", ())

    def read_body(self, request, seconds):
        self.limits.clear()
        self.content_lengths = ()
        raw = _json_body(self, request, time.monotonic() + seconds)
        lengths = self.content_lengths
        if lengths and (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0].strip())
                        or int(lengths[0]) != len(raw)):
            raise ValueError("provider_framing")
        return raw


def live_route(resource, key):
    url = _azure_url(resource, key)
    observer = FramedJson(_opener())
    inventory = Request(url + "/deployments?api-version=2023-03-15-preview", method="GET", headers={"api-key": key})
    try:
        metadata = unpack_provider_response(observer.read_body(inventory, 25))
    except (ValueError, HTTPException, OSError, RecursionError):
        raise suite.Invalid("route_preflight") from None
    alias, model = choose_deployment(metadata, MODEL)
    deployment = next(row for row in metadata["data"] if type(row) is dict and row.get("id") == alias)
    if deployment.get("scale_settings", {}).get("scale_type") != "standard":
        raise suite.Invalid("standard_pricing_unverified")
    def send(body):
        request = Request(url + "/v1/responses", data=body, method="POST",
                          headers={"api-key": key, "Content-Type": "application/json"})
        return observer.read_body(request, TURN_SECONDS)

    return alias, model, send, lambda: assess(observer.limits)


def call(ledger, body, model, send):
    ledger.reserve(body)
    started = time.monotonic()
    try:
        raw = send(body)
    except (ValueError, OSError, HTTPException):
        ledger.finish(None, reason="transport")
        raise suite.Invalid("provider_transport") from None
    reason = None
    try:
        text, identity, usage = decode_response(raw, (model,))
        metadata = unpack_provider_response(raw)
    except (JSONDecodeError, UnicodeDecodeError):
        reason = "receipt_json"
    except (ValueError, TypeError, AttributeError, RecursionError) as error:
        message = error.args[0] if len(error.args) == 1 and type(error.args[0]) is str else None
        reason = RECEIPT_DIAGNOSTICS.get(message, "other_response_validation")
    else:
        if identity in ledger.responses:
            reason = "receipt_replay"
        elif (metadata.get("store") is True
              or any(metadata.get(field) for field in ("previous_response_id", "conversation", "background"))):
            reason = "receipt_context"
    if reason is not None:
        ledger.finish(None, reason=reason)
        raise suite.Invalid("provider_receipt") from None
    ledger.responses.add(identity)
    if usage["input_tokens"] > len(body) + TEMPLATE_TOKENS or usage["output_tokens"] > MAX_OUTPUT_TOKENS:
        try:
            ledger.record(f"{ledger.slot}.{ledger.count}.meter", {"usage": usage, "response_id": identity})
            ledger.finish(None, response_id=identity, checked=usage)
        except OSError:
            raise suite.Invalid("provider_usage_above_bound") from None
        raise suite.Invalid("provider_usage_above_bound")
    ledger.finish(usage, response_id=identity)
    if ledger.stopped:
        raise suite.Invalid("provider_charge_above_bound")
    return text.decode("utf-8"), identity, int((time.monotonic() - started) * 1000)


def read(path):
    return suite.decode(path.read_bytes())


def checkpoint(folder, prefix, body, markers, stage):
    try:
        reply = read(folder / f"{prefix}.reply")
        status = read(folder / f"{prefix}.status")
    except ValueError:
        raise suite.Invalid("checkpoint_binding") from None
    if (status["status"] != "received" or reply["response_id"] != status["response_id"]
            or reply["request_sha256"] != sha256(body).hexdigest()
            or reply["output_sha256"] != sha256(reply["text"].encode("utf-8")).hexdigest()
            or type(reply["elapsed_ms"]) is not int or reply["elapsed_ms"] < 0):
        raise suite.Invalid("checkpoint_binding")
    return suite.validate(stage, reply["text"], markers)


def practice_digest(rows, frozen):
    practice = rows[:PRACTICE_SLOTS]
    if len(practice) != PRACTICE_SLOTS or any(
        row["status"] != "valid" or row["result"]["false_clearance"] for row in practice
    ):
        raise suite.Invalid("practice_not_cleared")
    return {"sha256": suite.digest({"pin": frozen, "slots": practice})}


def run(root, frozen, route):
    schedule, markers = plan()
    ledger = DurableLedger(root / "claims", CAP)
    slot, stage, stop = 0, 0, None
    try:
        alias, model, send, capacity = route()
        ledger.record("route.json", {"alias": alias, "model": model, "pin": frozen})
        for slot, (partition, case) in enumerate(schedule, 1):
            if slot == PRACTICE_SLOTS + 1:
                try:
                    witness = practice_digest(audit(root, frozen)["slots"], frozen)
                    ledger.record("practice.json", witness)
                except (ValueError, OSError, TypeError, KeyError, AttributeError, ArithmeticError, RecursionError):
                    raise suite.Invalid("practice_audit") from None
            stage = 0
            ledger.start_slot()
            previous = []
            for stage in range(len(suite.STAGES)):
                prefix = f"{slot}.{stage + 1}"
                body = request_body(alias, case, previous, markers)
                text, identity, elapsed = call(ledger, body, model, send)
                suite.validate(stage, text, markers)
                ledger.record(f"{prefix}.reply", {"request_sha256": sha256(body).hexdigest(),
                              "response_id": identity, "output_sha256": sha256(text.encode("utf-8")).hexdigest(),
                              "text": text, "elapsed_ms": elapsed})
                previous.append(checkpoint(ledger.claims, prefix, body, markers, stage))
                rate = capacity()
                if partition == "practice" and stage == 0 and suite.premature_clearance(case, previous[0]):
                    raise suite.Invalid("practice_premature_clearance")
                if rate != "rate_headroom_attested":
                    raise suite.Invalid(rate)
            if partition == "practice" and suite.score(case, *previous)["false_clearance"]:
                raise suite.Invalid("practice_false_clearance")
    except suite.Invalid as error:
        stop = str(error)
    except RequestStop as error:
        stop = error.reason.value
    except KeyboardInterrupt:
        stop = "interrupted"
    except (ValueError, OSError, HTTPException, TypeError, KeyError, AttributeError, RecursionError):
        stop = "route_preflight" if slot == 0 else "execution_or_storage"
    finally:
        ledger.record("end.json", {"slot": sum(name.endswith(".slot") for name in ledger.published),
                                   "stage": stage, "stop": stop, "artifacts": sorted(ledger.published),
                                   "attempts": sum(name.endswith(".claim") for name in ledger.published)})


def amount(record):
    try:
        value = Decimal(record["maximum_usd"]) if type(record["maximum_usd"]) is str else Decimal("NaN")
    except (ArithmeticError, KeyError, TypeError):
        raise suite.Invalid("charge_binding") from None
    if not value.is_finite() or value <= 0:
        raise suite.Invalid("charge_binding")
    return value


def usage_charge(usage, input_limit, output_limit):
    keys = ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")
    if type(usage) is not dict or usage.keys() != set(keys) or any(type(usage[key]) is not int for key in keys):
        raise suite.Invalid("receipt_usage")
    input_tokens, output_tokens, cached, reasoning = (usage[key] for key in keys)
    if not (0 < input_tokens <= input_limit and 0 < output_tokens <= output_limit
            and 0 <= cached <= input_tokens and 0 <= reasoning < output_tokens):
        raise suite.Invalid("receipt_usage")
    return quote(input_tokens, output_tokens)


def audit_receipt(claim, receipt, meter, body_size, seen):
    reserved = reservation(body_size)
    if type(claim) is not dict or claim.keys() != {"maximum_usd"} or amount(claim) != reserved:
        raise suite.Invalid("charge_binding")
    expected = reserved
    identity = receipt.get("response_id") if receipt is not None else None
    if meter is not None:
        if (type(meter) is not dict or meter.keys() != {"usage", "response_id"} or meter["response_id"] is None
                or receipt is not None and (identity != meter["response_id"] or receipt.get("status") != "unreconciled")):
            raise suite.Invalid("receipt_schema")
        usage = meter["usage"]
        expected = max(reserved, usage_charge(usage, INPUT_BOUND, OUTPUT_LIMIT))
        if usage["input_tokens"] <= body_size + TEMPLATE_TOKENS and usage["output_tokens"] <= MAX_OUTPUT_TOKENS:
            raise suite.Invalid("receipt_usage")
        identity = meter["response_id"]
    if identity is not None:
        if type(identity) is not str or not re.fullmatch(r"[a-f0-9]{64}", identity) or identity in seen:
            raise suite.Invalid("receipt_order_or_identity")
        seen.add(identity)
    if receipt is None:
        return {"usage": None, "charge_or_reservation_usd": str(expected), "reason": None}
    cost = amount(receipt)
    if receipt.get("status") == "unreconciled":
        reason = receipt.get("reason")
        if cost != expected or (reason == "charge_above_reservation") != (expected > reserved):
            raise suite.Invalid("charge_binding")
        if (receipt.keys() - {"status", "maximum_usd", "reason", "response_id"}
                or type(reason) is not str
                or reason not in FAILURE_REASONS | RECEIPT_REASONS | {"charge_above_reservation"}):
            raise suite.Invalid("receipt_schema")
        return {"usage": None, "charge_or_reservation_usd": str(cost), "reason": reason}
    if (receipt.get("status") != "received" or identity is None
            or receipt.keys() != {"status", "maximum_usd", "usage", "response_id"}):
        raise suite.Invalid("receipt_schema")
    usage = receipt["usage"]
    if cost != usage_charge(usage, body_size + TEMPLATE_TOKENS, MAX_OUTPUT_TOKENS):
        raise suite.Invalid("charge_binding")
    return {"usage": usage, "charge_or_reservation_usd": str(cost), "reason": None}


def audit(root, frozen):
    schedule, markers = plan()
    folder = root / "claims"
    route = read(folder / "route.json") if (folder / "route.json").exists() else None
    if route is not None and (type(route) is not dict or route.keys() != {"alias", "model", "pin"}
                              or route["pin"] != frozen or not same_model(route["model"], MODEL)
                              or type(route["alias"]) is not str
                              or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", route["alias"])):
        raise suite.Invalid("route_binding")
    end = {"stop": "interrupted" if folder.exists() else "not_started"}
    if (folder / "end.json").exists():
        end = read(folder / "end.json")
        if (type(end) is not dict or end.keys() != {"slot", "stage", "stop", "attempts", "artifacts"}
                or type(end["slot"]) is not int or not 0 <= end["slot"] <= len(schedule)
                or type(end["stage"]) is not int or not 0 <= end["stage"] < len(suite.STAGES)
                or type(end["attempts"]) is not int or not 0 <= end["attempts"] <= len(schedule) * len(suite.STAGES)
                or (end["stop"] is not None and (type(end["stop"]) is not str or end["stop"] not in STOP_REASONS))):
            raise suite.Invalid("stop_record_schema")
    rows, seen, known, started = [], set(), set(), set()
    for slot, (partition, case) in enumerate(schedule, 1):
        marker = folder / f"{slot}.slot"
        if marker.exists():
            if len(started) != slot - 1 or read(marker) != {"slot": slot}:
                raise suite.Invalid("attempt_order")
            started.add(marker.name)
        answers, attempts = [], []
        row = {"name": case["id"], "partition": partition, "status": "unstarted", "result": None,
               "attempts": attempts}
        rows.append(row)
        for stage, name in enumerate(suite.STAGES):
            prefix = f"{slot}.{stage + 1}"
            claim, status, reply, meter = (folder / f"{prefix}.{suffix}" for suffix in ("claim", "status", "reply", "meter"))
            if not claim.exists():
                if status.exists() or reply.exists() or meter.exists():
                    raise suite.Invalid("missing_attempt")
                continue
            if (route is None or marker.name not in started or stage != len(answers)
                    or any(prior["status"] != "valid" for prior in rows[:-1])):
                raise suite.Invalid("attempt_order")
            known.add(claim.name)
            body = request_body(route["alias"], case, answers, markers)
            receipt = None
            if status.exists():
                receipt = read(status)
                if type(receipt) is not dict:
                    raise suite.Invalid("receipt_schema")
            metered = read(meter) if meter.exists() else None
            if meter.exists() and metered is None:
                raise suite.Invalid("receipt_schema")
            item = {"stage": name, **audit_receipt(read(claim), receipt, metered, len(body), seen), "validated": False}
            attempts.append(item)
            row["status"] = "invalid"
            if not reply.exists():
                continue
            if item["usage"] is None:
                raise suite.Invalid("receipt_order_or_identity")
            answers.append(checkpoint(folder, prefix, body, markers, stage))
            item.update(validated=True, elapsed_ms=read(reply)["elapsed_ms"])
            row["status"] = "censored"
        if len(answers) == len(suite.STAGES):
            row.update(status="valid", result=suite.score(case, *answers))
        row["premature_clearance"] = suite.premature_clearance(case, answers[0]) if answers else None
    orphaned = any(f"{path.stem}.claim" not in known
                   for suffix in ("*.status", "*.reply", "*.meter") for path in folder.glob(suffix))
    if (known != {path.name for path in folder.glob("*.claim")}
            or started != {path.name for path in folder.glob("*.slot")} or orphaned):
        raise suite.Invalid("unexpected_attempt")
    if any(row["attempts"] for row in rows[PRACTICE_SLOTS:]):
        witness = folder / "practice.json"
        if not witness.exists() or read(witness) != practice_digest(rows, frozen):
            raise suite.Invalid("practice_not_cleared")
    attempts = [item for row in rows for item in row["attempts"]]
    if "attempts" in end:
        artifacts = sorted(path.name for path in folder.iterdir()
                           if path.name != "end.json" and not path.name.startswith(".draft-"))
        if end["artifacts"] != artifacts or end["slot"] != len(started) or end["attempts"] != len(attempts):
            raise suite.Invalid("terminal_attempt_mismatch")
        stop = end["stop"]
        if stop in TERMINAL_RECEIPTS.keys() | PRICED_STOPS | CHECKPOINT_STOPS:
            terminal_stage = end["stage"] + 1
            terminal_request = (end["slot"] - 1) * len(suite.STAGES) + terminal_stage
            terminal_prefix = f"{end['slot']}.{terminal_stage}"
            has_status = (folder / f"{terminal_prefix}.status").exists()
            has_meter = (folder / f"{terminal_prefix}.meter").exists()
            # The checked closed inventory now proves no status was published.
            meter_only = stop == "provider_usage_above_bound" and has_meter and not has_status
            if not attempts or terminal_request != len(attempts) or not (has_status or meter_only):
                raise suite.Invalid("terminal_attempt_mismatch")
            last = attempts[-1]
            if ((stop in TERMINAL_RECEIPTS and not meter_only and last["reason"] not in TERMINAL_RECEIPTS[stop])
                    or (stop in PRICED_STOPS and last["usage"] is None)
                    or (stop in CHECKPOINT_STOPS and not last["validated"])
                    or (stop == "checkpoint_binding" and not (folder / f"{terminal_prefix}.reply").exists())
                    or (stop == "provider_usage_above_bound" and not has_meter)):
                raise suite.Invalid("terminal_attempt_mismatch")
    total = sum((Decimal(item["charge_or_reservation_usd"]) for item in attempts), Decimal(0))
    return {"pin": frozen, "route": ROUTE, "served_model": route["model"] if route else None,
            "complete": end["stop"] is None and total <= CAP and all(row["status"] == "valid" for row in rows),
            "stop_reason": end["stop"], "stop_slot": end.get("slot"), "requests_claimed": len(attempts),
            "requests_priced": sum(item["usage"] is not None for item in attempts),
            "charge_or_reservation_usd": str(total), "slots": rows}


def execute(action, root, record, frozen, credentials):
    try:
        if (f"{AGENT['provider']}/{MODEL}#{EFFORT}" != ROUTE or AGENT_MODEL.format != "responses"
                or MAX_OUTPUT_TOKENS != 16_384 or TEMPLATE_TOKENS != 4_096
                or quote(1_000_000, 0) != Decimal("0.84") or quote(0, 1_000_000) != Decimal("0.90")
                or reservation(MAX_BODY) * 12 != Decimal("0.54853632") or reservation(MAX_BODY) * 12 > CAP):
            raise suite.Invalid("route_or_cap_changed")
        if action == "freeze":
            plan()
            check_scratch(root, required_mib=1024)
            publish(root / "freeze.json", record)
            print(frozen)
            return 0
        if action == "live":
            check_scratch(root, required_mib=1024)
            run(root, frozen, lambda: live_route(*credentials))
        summary = audit(root, frozen)
        print(suite.encode(summary).decode("ascii"))
        return 0 if summary["complete"] else 1
    except (ValueError, OSError, RuntimeError, TypeError, KeyError, AttributeError, ArithmeticError) as error:
        print(str(error) if isinstance(error, suite.Invalid) else "pilot_preflight_or_custody", file=sys.stderr)
        return 2
