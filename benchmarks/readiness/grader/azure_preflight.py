"""Offline request construction for the frozen Azure scorer qualification."""

import json
import re
from decimal import Decimal
from hashlib import sha256


DEPLOYMENT = "gpt-6.2-sol"
OUTPUT_LIMIT = 96_000
INPUT_BOUND = 256_000
FRAMING_ALLOWANCE = 4_096
REQUEST_LIMIT = 3
RESPONSE_BYTES = 1 << 20
SPEND_LIMIT = Decimal("20")
GRADER_BYTES = 3_290
GRADER_SHA256 = "8bf70334a9cebffe0f1ec364e756ccaffec0d5d175dd8f0d30122e7c1271bf8f"


def prepare_request(resource, packet, *, input_rate, output_rate, cache_write_rate):
    """Return the endpoint, request bytes and full three-request cost bound.

    Supply verified USD rates per million tokens for this deployment. Charging
    both the full input rate and the cache-write rate overbounds cached input.
    This checks only request construction; the caller owns the privacy release,
    verified framing/token assumptions, and one-use dispatch controls.
    """
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", resource):
        raise ValueError("invalid Azure resource name")
    if len(packet) > INPUT_BOUND - FRAMING_ALLOWANCE:
        raise ValueError("packet exceeds the planned input bound")
    grader, body = packet[:GRADER_BYTES], packet[GRADER_BYTES:]
    if not body.startswith(b"\n\n[") or sha256(grader).hexdigest() != GRADER_SHA256:
        raise ValueError("frozen grader header mismatch")
    try:
        entries = json.loads(body[2:])
    except (ValueError, UnicodeError):
        raise ValueError("invalid deck JSON") from None
    if type(entries) is not list or len(entries) != 24:
        raise ValueError("expected one complete 24-packet deck")
    rates = (input_rate, output_rate, cache_write_rate)
    if any(type(rate) is not Decimal or not rate.is_finite() or rate < 0 for rate in rates):
        raise ValueError("verified Azure rates are required")
    worst_case = REQUEST_LIMIT * (
        INPUT_BOUND * (input_rate + cache_write_rate) + OUTPUT_LIMIT * output_rate
    ) / 1_000_000
    if worst_case > SPEND_LIMIT:
        raise ValueError("three-request upper bound exceeds the authorized cap")
    request = {
        "model": DEPLOYMENT,
        "input": [{"role": "user", "content": packet.decode("utf-8")}],
        "reasoning": {"effort": "high"},
        "max_output_tokens": OUTPUT_LIMIT,
        "tools": [],
        "stream": False,
        "store": False,
    }
    return (
        f"https://{resource}.openai.azure.com/openai/v1/responses",
        json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        worst_case,
    )
