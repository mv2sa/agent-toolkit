"""Custody bridge for an injected Azure exchange; no network or live entry point."""

import json
import os
import select
from decimal import Decimal, InvalidOperation
from hashlib import sha256

import custody
from azure_preflight import FRAMING_ALLOWANCE, INPUT_BOUND, OUTPUT_LIMIT, RESPONSE_BYTES, prepare_request
from roles import invalid, unique


def unpack_provider_response(raw):
    """Parse provider metadata separately from the integer-only judgment packets."""
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                          parse_constant=invalid, parse_float=Decimal)
    except InvalidOperation:
        raise ValueError("invalid Azure response number") from None


def decode_response(raw, serving_models):
    """Validate the provider envelope; custody will validate the blinded judgments."""
    if not raw or len(raw) > RESPONSE_BYTES:
        raise ValueError("Azure response size")
    data = unpack_provider_response(raw)
    if type(data) is not dict or data.get("model") not in serving_models:
        raise ValueError("Azure serving model")
    if (data.get("status") != "completed" or data.get("error")
            or data.get("incomplete_details") or data.get("service_tier") not in (None, "default")
            or data.get("reasoning", {}).get("effort") != "high"):
        raise ValueError("Azure response settings")
    request_id = data.get("id")
    if type(request_id) is not str or not request_id.strip():
        raise ValueError("Azure response identity")
    output = data.get("output")
    if (type(output) is not list or not output
            or any(item.get("type") not in {"reasoning", "message"} for item in output)):
        raise ValueError("Azure output type")
    messages = [item for item in output if item["type"] == "message"]
    if len(messages) != 1 or messages[0].get("role") != "assistant" or messages[0].get("status") != "completed":
        raise ValueError("Azure assistant message")
    parts = messages[0].get("content")
    if type(parts) is not list or len(parts) != 1 or parts[0].get("type") != "output_text":
        raise ValueError("Azure output text")
    text = parts[0].get("text")
    if type(text) is not str or not text.strip():
        raise ValueError("Azure empty judgment")
    usage = data.get("usage", {})
    input_tokens, output_tokens, total = (usage.get(k) for k in ("input_tokens", "output_tokens", "total_tokens"))
    cached = usage.get("input_tokens_details", {}).get("cached_tokens")
    reasoning = usage.get("output_tokens_details", {}).get("reasoning_tokens")
    if (any(type(n) is not int for n in (input_tokens, output_tokens, total, cached, reasoning))
            or not 0 < input_tokens <= INPUT_BOUND or not 0 <= cached <= input_tokens
            or not 0 <= reasoning < output_tokens <= OUTPUT_LIMIT or total != input_tokens + output_tokens):
        raise ValueError("Azure token accounting")
    counts = dict(input_tokens=input_tokens, output_tokens=output_tokens, cached_tokens=cached,
                  reasoning_tokens=reasoning)
    return text.encode("utf-8"), sha256(request_id.encode("utf-8")).hexdigest(), counts


class AzureCustody(custody.Supervisor):
    """Pass only released blinded decks through a caller-supplied exchange."""

    def __init__(self, timeout, resource, serving_models, rates, exchange):
        super().__init__(timeout)
        self.resource = resource
        self.serving_models = tuple(serving_models)
        self.rates = dict(rates)
        self.exchange = exchange
        self.provider_usage = []
        self.response_ids = set()

    def _read_deck(self, fd):
        deck = bytearray()
        maximum = INPUT_BOUND - FRAMING_ALLOWANCE
        while True:
            if not select.select([fd], [], [], self.remaining())[0]:
                continue
            self.check_stop()
            data = os.read(fd, min(65_536, maximum + 1 - len(deck)))
            if not data:
                self.close(fd)
                return bytes(deck)
            deck.extend(data)
            if len(deck) > maximum:
                raise ValueError("Azure deck exceeds token bound")

    def _write_judgments(self, fd, judgments):
        offset = 0
        while offset < len(judgments):
            if not select.select([], [fd], [], self.remaining())[1]:
                continue
            self.check_stop()
            offset += os.write(fd, judgments[offset:offset + 4_096])
        self.close(fd)

    def worker(self, role, program):
        if program is not None or self.receive("start" + role) != role.encode():
            raise ValueError("invalid Azure custody phase")
        if role != "ABC"[len(self.claims):len(self.claims) + 1]:
            raise ValueError("unexpected Azure request order")
        if role == "C" and not 1 <= self.progress["disagreements"] <= 24:
            raise ValueError("Azure adjudication not authorized")
        self.check_stop()
        self.progress["phase"] = role
        deck = self._read_deck(self.rx["in" + role])
        url, request, maximum_usd = prepare_request(self.resource, deck, **self.rates)
        self.remaining()
        self.claims.append(role)
        # A production caller must persist a one-use claim and apply the absolute
        # deadline inside the exchange before egress. The mock cannot open a socket.
        raw = self.exchange(role, url, request, maximum_usd, self.until)
        self.remaining()
        judgments, response_id, counts = decode_response(raw, self.serving_models)
        if response_id in self.response_ids:
            raise ValueError("reused Azure response")
        self.response_ids.add(response_id)
        self.provider_usage.append(counts)
        self._write_judgments(self.tx["out" + role], judgments)
        self.send(self.tx["ok" + role], b"1")
        self.progress["receipts"][role] = custody.tag(self.receive("sealed" + role).decode())
        custody.require(self.receive("valid" + role) == b"1")
