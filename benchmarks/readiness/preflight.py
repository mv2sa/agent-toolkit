"""One small fictional request before the study's own, to prove the key, the route, the model and the format."""

import json
import re
import time
from decimal import Decimal
from hashlib import sha256
from typing import NamedTuple
from urllib.error import HTTPError

from settings import AGENT, AGENT_PROVIDER, AGENT_ROUTE


# Prior first turns used about 4k input tokens, second turns about 6k.
# Azure's estimate also includes each 16,384-token output allowance, 42,768 in
# all. This leaves margin for two such starts but cannot predict later load.
MIN_REMAINING_TOKENS = 49_152
MIN_REMAINING_REQUESTS = 2
# Only Azure always says how much is left. Without it, throttling shows up as a fault that a later try can repeat.
PASSED = {"rate_headroom_attested", "rate_headroom_unreported"}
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


def needed_secrets(mode):
    """The agent's key, and Azure's as well when graders will run."""
    azure = {"AZURE_RESOURCE_NAME", "AZURE_API_KEY"} if mode == "study" or AGENT["provider"] == "azure" else set()
    return azure | {AGENT_PROVIDER.key}


def agent_route(credentials):
    """The one address every request of the agent goes to, and its key."""
    from azure_exchange import _azure_url
    from request_format import FORMAT

    key = credentials[AGENT_PROVIDER.key]
    if AGENT["provider"] == "azure":
        return _azure_url(credentials["AZURE_RESOURCE_NAME"], key) + "/v1" + FORMAT.ENDPOINT, key
    if not key or not key.isascii() or any(character.isspace() for character in key):
        raise ValueError("invalid provider credential")
    return AGENT_ROUTE.base + FORMAT.ENDPOINT, key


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
    complete = all(limits.get("limit_" + unit, -1) >= limits.get("remaining_" + unit, float("inf")) for unit in ("tokens", "requests"))
    if not complete and AGENT["provider"] == "azure":
        return "rate_headers_unavailable"
    # A provider that reports only one of them can still say that it is used up.
    if (limits.get("remaining_tokens", MIN_REMAINING_TOKENS) < MIN_REMAINING_TOKENS
            or limits.get("remaining_requests", MIN_REMAINING_REQUESTS) < MIN_REMAINING_REQUESTS):
        return "rate_headroom_insufficient"
    return "rate_headroom_attested" if complete else "rate_headroom_unreported"


def check_capacity(stage, pin, qualified, choose_deployment, credentials, cap, seen):
    from azure_custody import unpack_provider_response
    from azure_exchange import _absolute_timeout, _opener, read_deployments
    from gate import AGENT_RESPONSE_SECONDS, Ledger, exchange, guarded_call
    from request_format import FORMAT
    from wire import MODEL

    endpoint, key = agent_route(credentials)
    ledger = Ledger(stage, cap)
    ledger.responses = seen
    result = {"manifest": pin, "status": "stop", "reason": "verify_deployments"}
    observer = None
    try:
        alias = MODEL
        if "AZURE_RESOURCE_NAME" in credentials:
            metadata = unpack_provider_response(read_deployments(
                credentials["AZURE_RESOURCE_NAME"], credentials["AZURE_API_KEY"], time.monotonic() + 25))
            if AGENT["provider"] == "azure":
                alias = choose_deployment(metadata, MODEL)
            qualified["check_deployment"](metadata, qualified["GRADER_MODEL"])
        observer = RateObserver(_opener())

        def send(body):
            with _absolute_timeout(time.monotonic() + AGENT_RESPONSE_SECONDS):
                return exchange(body, endpoint, key, observer)

        body = json.dumps(FORMAT.first_request(
            "A fictional club has two amber lanterns and adds one. State its new total in one sentence.")).encode("ascii")
        result["reason"] = "preflight_request_failed"
        ledger.start_slot()
        guarded_call(body, alias, ledger, send)
        result["reason"] = assess(observer.limits)
        if result["reason"] in PASSED:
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
