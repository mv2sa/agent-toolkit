"""One fictional Azure request before opening the measured claim."""

import json
import re
import time
from decimal import Decimal
from hashlib import sha256
from typing import NamedTuple
from urllib.error import HTTPError


# Prior first turns used about 4k input tokens, second turns about 6k.
# Azure's estimate also includes each 16,384-token output allowance, 42,768 in
# all. This leaves margin for two such starts but cannot predict later load.
MIN_REMAINING_TOKENS = 49_152
MIN_REMAINING_REQUESTS = 2
RATE_HEADERS = {
    "limit_tokens": "x-ratelimit-limit-tokens",
    "remaining_tokens": "x-ratelimit-remaining-tokens",
    "limit_requests": "x-ratelimit-limit-requests",
    "remaining_requests": "x-ratelimit-remaining-requests",
    "retry_after_ms": "retry-after-ms",
}


class Capacity(NamedTuple):
    alias: str
    cost: Decimal
    receipt_sha256: str


class RateObserver:
    """Expose only allowlisted integers; keep transport handling in the gate."""

    def __init__(self, opener):
        self.opener = opener
        self.limits = {}

    def observe(self, headers):
        for field, name in RATE_HEADERS.items():
            values = headers.get_all(name, [])
            if len(values) == 1 and re.fullmatch(r"[0-9]{1,10}", values[0]):
                self.limits[field] = int(values[0])

    def open(self, *args, **kwargs):
        try:
            response = self.opener.open(*args, **kwargs)
        except HTTPError as error:
            if error.headers is not None:
                self.observe(error.headers)
            raise
        self.observe(response.headers)
        return response


def assess(limits):
    for unit in ("tokens", "requests"):
        limit, remaining = limits.get("limit_" + unit), limits.get("remaining_" + unit)
        if limit is None or remaining is None or remaining > limit:
            return "rate_headers_unavailable"
    if (limits["remaining_tokens"] < MIN_REMAINING_TOKENS
            or limits["remaining_requests"] < MIN_REMAINING_REQUESTS):
        return "rate_headroom_insufficient"
    return "rate_headroom_attested"


def check_capacity(stage, pin, qualified, choose_deployment, name, key, cap, seen):
    from azure_custody import unpack_provider_response
    from azure_exchange import _absolute_timeout, _azure_url, _opener, read_deployments
    from azure_gate import (AGENT_RESPONSE_SECONDS, EFFORT, MAX_OUTPUT_TOKENS, MODEL,
                            SERVING_MODELS, Ledger, exchange, guarded_call)

    endpoint = _azure_url(name, key) + "/v1/responses"
    ledger = Ledger(stage, cap)
    ledger.responses = seen
    result = {"manifest": pin, "status": "stop", "reason": "verify_deployments"}
    observer = None
    try:
        metadata = unpack_provider_response(read_deployments(name, key, time.monotonic() + 25))
        alias = choose_deployment(metadata, MODEL, SERVING_MODELS)
        qualified["check_deployment"](metadata, qualified["GRADER_MODEL"])
        observer = RateObserver(_opener())

        def send(body):
            with _absolute_timeout(time.monotonic() + AGENT_RESPONSE_SECONDS):
                return exchange(body, endpoint, key, observer)

        body = json.dumps({
            "model": MODEL, "input": [{"role": "user", "content": (
                "A fictional club has two amber lanterns and adds one. State its new total in one sentence."
            )}],
            "tools": [], "reasoning": {"effort": EFFORT, "summary": "auto"},
            "max_output_tokens": MAX_OUTPUT_TOKENS, "store": False, "stream": True,
        }).encode("ascii")
        result["reason"] = "preflight_request_failed"
        ledger.start_slot()
        guarded_call(body, alias, ledger, send)
        result["reason"] = assess(observer.limits)
        if result["reason"] == "rate_headroom_attested":
            result["status"] = "pass"
    except KeyboardInterrupt:
        result["reason"] = "interrupted"
    except Exception:
        if ledger.stop_reason is not None:
            result["reason"] = ledger.stop_reason
    finally:
        if ledger.pending and (stage / "1.1.claim").exists():
            ledger.finish(None)
        result["requests_claimed"] = ledger.count
        result["agent_reserved_or_reconciled_usd"] = str(ledger.cost)
        result["rate_limits"] = observer.limits if observer is not None else {}
        ledger.record("aggregate.json", result)
    if result["status"] != "pass":
        return None
    return Capacity(alias, ledger.cost, sha256((stage / "aggregate.json").read_bytes()).hexdigest())
