"""Host-only request broker for isolated agent slots: budget, receipts and transport."""

import json
import os
import re
import secrets
import socketserver
from decimal import Decimal
from hashlib import sha256
from http.client import HTTPException, IncompleteRead
from http.server import BaseHTTPRequestHandler
from urllib.error import HTTPError, URLError
from urllib.request import Request

from request_format import FORMAT
from settings import AGENT, AGENT_MODEL, AGENT_ROUTE, MOST_APPROVABLE
from wire import (FAILURE_REASONS, HTTP_REASONS, MAX_OUTPUT_TOKENS, MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES,
                  RequestReason, RequestStop, ResponseReason, ResponseStop, TransportStop)


TEMPLATE_TOKENS = 4_096
CALL_LIMIT = 24
SLOT_LIMIT = 4
AGENT_RESPONSE_SECONDS = 180
PROPOSED_CAP = Decimal(AGENT["cap_usd"])
INPUT_RATE, OUTPUT_RATE = AGENT_MODEL.input, AGENT_MODEL.output
# OpenCode Zen turns away Python's default client name.
CLIENT_NAME = "agent-toolkit-benchmark"
# A reported cost is a rounded float, so a difference this small is not a higher price.
ROUNDING = Decimal("0.000001")


def quote(input_tokens, output_tokens):
    return (input_tokens * INPUT_RATE + output_tokens * OUTPUT_RATE) / 1_000_000


def used(usage):
    """What a checked reply counts for: our price, or the provider's own figure when that is higher."""
    return max(quote(usage["input_tokens"], usage["output_tokens"]), Decimal(usage.get("reported_usd", 0)))


def reservation(size):
    """The most a request can cost: a token is never shorter than one byte of the body."""
    return quote(size + TEMPLATE_TOKENS, MAX_OUTPUT_TOKENS)


def sync_directory(path):
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def make_directory(path, *, exist_ok=False):
    """A synced file is only safe if every new folder above it is synced too."""
    path.mkdir(mode=0o700, exist_ok=exist_ok)
    sync_directory(path.parent)


def publish(path, raw):
    """Create a complete, synced file or nothing. Never replaces an existing name."""
    draft = path.parent / f".draft-{secrets.token_hex(8)}"
    fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        os.link(draft, path, follow_symlinks=False)
    finally:
        draft.unlink()
    sync_directory(path.parent)


class Ledger:
    """A caller runs slots sequentially and never reopens a claimed run."""

    failure_reasons = FAILURE_REASONS

    def __init__(self, claims, cap):
        if type(cap) is not Decimal or not cap.is_finite() or not 0 < cap <= MOST_APPROVABLE:
            raise ValueError("invalid authorized cap")
        self.claims = claims
        make_directory(self.claims)
        self.cap = cap
        self.cost = Decimal("0")
        self.reserved = Decimal("0")
        self.slot = 0
        self.count = 0
        self.pending = False
        self.stopped = False
        self.stop_reason = None
        self.requests = set()
        self.responses = set()

    def record(self, name, fields):
        publish(self.claims / name, (json.dumps(fields, separators=(",", ":")) + "\n").encode("ascii"))

    def start_slot(self):
        if self.pending or self.stopped or self.slot >= SLOT_LIMIT:
            raise ValueError("unexpected slot")
        self.slot += 1
        self.count = 0
        self.requests.clear()
        self.record(f"{self.slot}.slot", {"slot": self.slot})

    def reserve(self, body):
        if self.slot == 0 or self.pending or self.stopped:
            raise RequestStop(RequestReason.SLOT_STATE)
        if self.count >= CALL_LIMIT:
            raise RequestStop(RequestReason.CALL_LIMIT)
        amount = reservation(len(body))
        if self.cost + amount > self.cap:
            raise RequestStop(RequestReason.BUDGET)
        digest = sha256(body).digest()
        if digest in self.requests:
            raise RequestStop(RequestReason.REPLAY)
        self.requests.add(digest)
        self.count += 1
        self.cost += amount
        self.reserved = amount
        self.pending = True
        try:
            self.record(f"{self.slot}.{self.count}.claim", {"maximum_usd": str(amount)})
        except OSError:
            raise RequestStop(RequestReason.CLAIM_WRITE) from None

    def finish(self, usage, *, reason=None, response_id=None, checked=None):
        """A refused response keeps its full reservation, or what it reports (`checked`) if that cost more. An accepted one counts at its cost."""
        if not self.pending:
            raise ValueError("no reserved request")
        if usage is None:
            charge = max(self.reserved, used(checked) if checked else self.reserved)
            self.stopped = True
            self.stop_reason = reason if reason in self.failure_reasons else "other_response_validation"
        else:
            charge = used(usage)
        known = usage or checked
        # Without token counts, a refused response says nothing about the price of a token.
        above_list = bool(known and known["input_tokens"]) and used(known) > quote(known["input_tokens"], known["output_tokens"]) + ROUNDING
        if above_list:
            self.stopped = True
            self.stop_reason = "price_above_list"
        # A charge above its reservation stops the run, accepted or not.
        if charge > self.reserved:
            self.stopped = True
            self.stop_reason = "charge_above_reservation"
        self.cost += charge - self.reserved
        fields = {"status": "unreconciled", "reason": self.stop_reason} if usage is None else {"status": "received", "usage": usage}
        fields["maximum_usd"] = str(charge)
        if response_id is not None:
            fields["response_id"] = response_id
        if above_list:
            fields["above_list"] = True
        self.record(f"{self.slot}.{self.count}.status", fields)
        self.pending = False


def exchange(body, url, key, opener):
    request = Request(url, data=body, method="POST",
                      headers={AGENT_ROUTE.header: AGENT_ROUTE.prefix + key, "Content-Type": "application/json",
                               "Accept": "text/event-stream", "User-Agent": CLIENT_NAME})
    try:
        with opener.open(request, timeout=AGENT_RESPONSE_SECONDS) as response:
            if response.status != 200 or response.headers.get_content_type() != "text/event-stream":
                raise TransportStop("unexpected_http_envelope")
            return response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        try:
            error.close()
        except (OSError, HTTPException):
            pass
        raise TransportStop(HTTP_REASONS.get(error.code, "other_http_error")) from None
    except URLError as error:
        reason = "timeout" if isinstance(error.reason, TimeoutError) else "transport"
        raise TransportStop(reason) from None


def guarded_call(raw, alias, ledger, send, observe=None, *, allowed=None):
    body = FORMAT.prepare_request(raw, alias, allowed=allowed)
    ledger.reserve(body)
    phase, response_id, usage, paid = "transport", None, None, None
    try:
        response = send(body)
        phase = "response"
        paid = FORMAT.paid(response)
        response_id, usage = FORMAT.attest_stream(response)
        # The last part of a reply may leave out a cost that an earlier one reported.
        usage.update({name: value for name, value in paid.items() if name == "reported_usd"})
        if response_id in ledger.responses:
            raise ResponseStop(ResponseReason.REPLAY)
        phase = "announcement"
        if observe is not None:
            observe(response)
    except (OSError, HTTPException, ValueError, RecursionError, KeyError, TypeError) as error:
        if phase == "transport":
            reason = error.reason if isinstance(error, TransportStop) else (
                "timeout" if isinstance(error, TimeoutError) else "transport"
            )
        elif phase == "response":
            if isinstance(error, ResponseStop):
                reason = error.reason.value
            elif isinstance(error, RecursionError):
                reason = ResponseReason.NESTING.value
            else:
                reason = ResponseReason.VALIDATOR_ERROR.value
        else:
            reason = "tool_or_public_announcement_validation"
        if isinstance(error, IncompleteRead):
            paid = FORMAT.paid(error.partial)
        if response_id is not None:
            ledger.responses.add(response_id)
        ledger.finish(None, reason=reason, response_id=response_id, checked=usage or paid)
        raise ValueError("response not reconciled") from None
    ledger.responses.add(response_id)
    ledger.finish(usage, response_id=response_id)
    if ledger.stopped:
        raise ValueError("charge above its reservation or the price list")
    return response


class BrokerHandler(BaseHTTPRequestHandler):
    """Accept only one bounded model request from the isolated loopback bridge."""

    def log_message(self, *_args):
        pass

    def deny(self, reason, message):
        ledger = self.server.ledger
        ledger.stopped = True
        if ledger.stop_reason is None:
            ledger.stop_reason = reason
        self.send_error(400, message)

    def do_POST(self):
        lengths = self.headers.get_all("Content-Length", ())
        if (self.path != FORMAT.PATH or len(lengths) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}", lengths[0])
                or self.headers.get("Transfer-Encoding") is not None):
            self.deny("broker_request_shape", "Request denied")
            return
        if int(lengths[0]) > MAX_REQUEST_BYTES:
            self.deny(RequestReason.BODY_SIZE.value, "Request denied")
            return
        try:
            self.connection.settimeout(10)
            body = self.rfile.read(int(lengths[0]))
        except TimeoutError:
            self.deny("broker_request_read_timeout", "Request stopped")
            return
        except (OSError, HTTPException):
            self.deny("broker_request_read", "Request stopped")
            return
        if len(body) != int(lengths[0]):
            self.deny("broker_request_truncated", "Request stopped")
            return
        try:
            stream = guarded_call(body, self.server.alias, self.server.ledger, self.server.send, self.server.observe,
                                  allowed=self.server.allowed)
        except RequestStop as error:
            self.deny(error.reason.value, "Request stopped")
            return
        except (OSError, HTTPException, ValueError, RecursionError):
            # A rejected completion never triggers a retry with the upstream key.
            self.deny("broker_request_rejected", "Request stopped")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(stream)))
        self.end_headers()
        self.wfile.write(stream)


class UnixBroker(socketserver.UnixStreamServer):
    def __init__(self, path, alias, ledger, send, observe=None, *, allowed=None):
        self.alias = alias
        self.ledger = ledger
        self.send = send
        self.observe = observe
        self.allowed = allowed
        super().__init__(str(path), BrokerHandler)
        os.chmod(path, 0o600)

    def handle_error(self, *_args):
        self.ledger.stopped = True
        if self.ledger.stop_reason is None:
            self.ledger.stop_reason = "broker_connection_error"
