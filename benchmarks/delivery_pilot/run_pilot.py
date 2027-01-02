#!/usr/bin/env python3
"""One-use Azure runner for the 6.4 configuration delivery pilot."""

import argparse
import os
import stat
import sys
import time
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from urllib.request import Request

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
READINESS = BENCH / "readiness"
GRADER = READINESS / "grader"
sys.path[:0] = [str(path) for path in (HERE, READINESS, READINESS / "runtime", GRADER,
                                      GRADER / "coordinator", BENCH / "scripts")]

import suite
from azure_capacity import RateObserver, assess
from azure_custody import decode_response, unpack_provider_response
from azure_exchange import _azure_url, _json_body, _opener, read_deployments
from benchmark_preflight import check_scratch
from deployment import choose_deployment
from gate import TEMPLATE_TOKENS, Ledger, publish, quote, reservation
from wire import EFFORT, MAX_OUTPUT_TOKENS, MODEL, RequestStop


CAP = Decimal("0.60")
MAX_BODY = 32 * 1024
ROUTE = "azure/gpt-6-luna#high"
TURN_SECONDS = 40
SOURCES = (
    HERE / "PROTOCOL.md", HERE / "practice.json", HERE / "heldout.json",
    BENCH / "scripts/benchmark_preflight.py", READINESS / "settings.json",
    READINESS / "runtime/public-output.md", READINESS / "runtime/settings.py",
    READINESS / "runtime/gate.py", READINESS / "runtime/responses_format.py",
    READINESS / "runtime/wire.py", READINESS / "runtime/readiness_git.py",
    READINESS / "azure_capacity.py", READINESS / "deployment.py",
    READINESS / "grader/azure_custody.py", READINESS / "grader/azure_exchange.py",
    READINESS / "grader/azure_preflight.py", READINESS / "grader/coordinator/custody.py",
    READINESS / "grader/coordinator/rehearse.py", READINESS / "grader/coordinator/roles.py",
    READINESS / "grader/coordinator/candidate/blind.py", HERE / "run_pilot.py", HERE / "suite.py",
)


def manifest(root):
    info = root.stat()
    if (root != root.resolve() or root.is_relative_to(BENCH.parent)
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700 or not root.is_dir()):
        raise suite.Invalid("private_scratch_required")
    if (f"azure/{MODEL}#{EFFORT}" != ROUTE or MAX_OUTPUT_TOKENS != 16_384 or TEMPLATE_TOKENS != 4_096
            or reservation(MAX_BODY) * 12 != Decimal("0.54853632") or reservation(MAX_BODY) * 12 > CAP):
        raise suite.Invalid("route_or_cap_changed")
    return {"directory": [info.st_dev, info.st_ino], "python": sys.version, "route": ROUTE,
            "sources": {str(path.relative_to(BENCH)): sha256(path.read_bytes()).hexdigest() for path in SOURCES}}


def plan():
    cases = suite.load_cases()
    schedule = [(partition, case) for partition, rows in cases.items() for case in rows]
    return schedule, tuple(case["marker"] for _, case in schedule)


def request_body(alias, case, previous, markers):
    body = suite.encode({"model": alias, "input": [{"role": "user", "content": suite.request(case, previous, markers)}],
                         "reasoning": {"effort": EFFORT}, "max_output_tokens": MAX_OUTPUT_TOKENS,
                         "tools": [], "stream": False, "store": False, "service_tier": "default"})
    if len(body) > MAX_BODY:
        raise suite.Invalid("request_size")
    return body


def live_route(resource, key):
    endpoint = _azure_url(resource, key) + "/v1/responses"
    metadata = suite.decode(read_deployments(resource, key, time.monotonic() + 25))
    alias, model = choose_deployment(metadata, MODEL)
    deployment = next(row for row in metadata["data"] if type(row) is dict and row.get("id") == alias)
    if deployment.get("scale_settings", {}).get("scale_type") != "standard":
        raise suite.Invalid("standard_pricing_unverified")
    observer = RateObserver(_opener())

    def send(body):
        observer.limits.clear()
        request = Request(endpoint, data=body, method="POST",
                          headers={"api-key": key, "Content-Type": "application/json"})
        return _json_body(observer, request, time.monotonic() + TURN_SECONDS)

    return alias, model, send, lambda: assess(observer.limits)


def call(ledger, body, model, send):
    ledger.reserve(body)
    started = time.monotonic()
    try:
        raw = send(body)
    except (ValueError, OSError):
        ledger.finish(None, reason="transport")
        raise suite.Invalid("provider_transport") from None
    try:
        text, identity, usage = decode_response(raw, (model,))
        metadata = unpack_provider_response(raw)
        if (identity in ledger.responses or metadata.get("store") is True
                or any(metadata.get(field) for field in ("previous_response_id", "conversation", "background"))):
            raise ValueError("unexpected response context")
    except (ValueError, TypeError, AttributeError, RecursionError):
        ledger.finish(None, reason="other_response_validation")
        raise suite.Invalid("provider_receipt") from None
    ledger.responses.add(identity)
    if usage["input_tokens"] > len(body) + TEMPLATE_TOKENS or usage["output_tokens"] > MAX_OUTPUT_TOKENS:
        ledger.finish(None, response_id=identity, checked=usage)
        raise suite.Invalid("provider_usage_above_bound")
    ledger.finish(usage, response_id=identity)
    if ledger.stopped:
        raise suite.Invalid("provider_charge_above_bound")
    return text.decode("utf-8"), identity, int((time.monotonic() - started) * 1000)


def read(path):
    return suite.decode(path.read_bytes())


def checkpoint(folder, prefix, body, markers, stage):
    reply = read(folder / f"{prefix}.reply")
    status = read(folder / f"{prefix}.status")
    if (status["status"] != "received" or reply["response_id"] != status["response_id"]
            or reply["request_sha256"] != sha256(body).hexdigest()
            or reply["output_sha256"] != sha256(reply["text"].encode("utf-8")).hexdigest()):
        raise suite.Invalid("checkpoint_binding")
    return suite.validate(stage, reply["text"], markers)


def run(root, frozen, route):
    schedule, markers = plan()
    ledger = Ledger(root / "claims", CAP)
    slot, stage, stop = 0, 0, None
    try:
        alias, model, send, capacity = route()
        ledger.record("route.json", {"alias": alias, "model": model, "pin": frozen})
        for slot, (partition, case) in enumerate(schedule, 1):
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
    except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError):
        stop = "route_preflight" if slot == 0 else "execution_or_storage"
    finally:
        ledger.record("end.json", {"slot": slot, "stage": stage, "stop": stop})


def audit(root, frozen):
    schedule, markers = plan()
    folder = root / "claims"
    route = read(folder / "route.json") if (folder / "route.json").exists() else None
    end = {"stop": "interrupted" if folder.exists() else "not_started"}
    if (folder / "end.json").exists():
        end = read(folder / "end.json")
    rows, seen, known = [], set(), set()
    for slot, (partition, case) in enumerate(schedule, 1):
        answers, attempts = [], []
        row = {"name": case["id"], "partition": partition, "status": "unstarted", "result": None,
               "attempts": attempts}
        rows.append(row)
        for stage, name in enumerate(suite.STAGES):
            prefix = f"{slot}.{stage + 1}"
            claim, status, reply = (folder / f"{prefix}.{suffix}" for suffix in ("claim", "status", "reply"))
            if not claim.exists():
                if status.exists() or reply.exists():
                    raise suite.Invalid("missing_attempt")
                continue
            if (route is None or route["pin"] != frozen or stage != len(attempts)
                    or any(prior["status"] != "valid" for prior in rows[:-1])):
                raise suite.Invalid("attempt_order")
            known.add(claim.name)
            receipt = read(status) if status.exists() else {}
            priced = receipt.get("status") == "received"
            item = {"stage": name, "usage": receipt.get("usage") if priced else None,
                    "charge_or_reservation_usd": receipt.get("maximum_usd", read(claim)["maximum_usd"]),
                    "reason": receipt.get("reason"), "validated": False}
            attempts.append(item)
            row["status"] = "invalid"
            if not reply.exists():
                continue
            if stage != len(answers) or not priced or receipt["response_id"] in seen:
                raise suite.Invalid("receipt_order_or_identity")
            body = request_body(route["alias"], case, answers, markers)
            usage = item["usage"]
            if (Decimal(read(claim)["maximum_usd"]) != reservation(len(body))
                    or Decimal(item["charge_or_reservation_usd"]) != quote(usage["input_tokens"], usage["output_tokens"])):
                raise suite.Invalid("charge_binding")
            answers.append(checkpoint(folder, prefix, body, markers, stage))
            seen.add(receipt["response_id"])
            item.update(validated=True, elapsed_ms=read(reply)["elapsed_ms"])
            row["status"] = "censored"
        if len(answers) == len(suite.STAGES):
            row.update(status="valid", result=suite.score(case, *answers))
        row["premature_clearance"] = suite.premature_clearance(case, answers[0]) if answers else None
    if known != {path.name for path in folder.glob("*.claim")} or any(
        f"{path.stem}.claim" not in known for suffix in ("*.status", "*.reply") for path in folder.glob(suffix)
    ):
        raise suite.Invalid("unexpected_attempt")
    if any(row["attempts"] for row in rows[2:]) and any(
        row["status"] != "valid" or row["result"]["false_clearance"] for row in rows[:2]
    ):
        raise suite.Invalid("practice_not_cleared")
    attempts = [item for row in rows for item in row["attempts"]]
    total = sum((Decimal(item["charge_or_reservation_usd"]) for item in attempts), Decimal(0))
    return {"pin": frozen, "route": ROUTE, "served_model": route["model"] if route else None,
            "complete": end["stop"] is None and total <= CAP and all(row["status"] == "valid" for row in rows),
            "stop_reason": end["stop"], "stop_slot": end.get("slot"), "requests_claimed": len(attempts),
            "requests_priced": sum(item["usage"] is not None for item in attempts),
            "charge_or_reservation_usd": str(total), "slots": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "live", "audit"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("pin", nargs="?")
    args = parser.parse_args()
    root = args.directory.absolute()
    try:
        record = manifest(root)
        frozen = suite.digest(record)
        if args.action == "freeze":
            plan()
            check_scratch(root, required_mib=1024)
            publish(root / "freeze.json", suite.encode(record))
            print(frozen)
            return 0
        if args.pin != frozen or read(root / "freeze.json") != record:
            raise suite.Invalid("freeze_mismatch")
        if args.action == "live":
            check_scratch(root, required_mib=1024)
            resource, key = os.environ.pop("AZURE_RESOURCE_NAME"), os.environ.pop("AZURE_API_KEY")
            run(root, frozen, lambda: live_route(resource, key))
        summary = audit(root, frozen)
        print(suite.encode(summary).decode("ascii"))
        return 0 if summary["complete"] else 1
    except (ValueError, OSError, RuntimeError, TypeError, KeyError, AttributeError, ArithmeticError) as error:
        print(str(error) if isinstance(error, suite.Invalid) else "pilot_preflight_or_custody", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
