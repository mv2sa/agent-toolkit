"""Ephemeral browser approval limited to the preauthorized tailnet phone."""

import hashlib
import http.server
import ipaddress
import json
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from human_review import MAX_PROJECTION, ReviewStop, decision_token


ROOT = Path(__file__).resolve().parent
PORT = 18462
REVIEW_SECONDS = 12 * 3600
TAILNET = ipaddress.ip_network("100.64.0.0/10")


def fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate browser field")
    return result


def ipv4(node):
    addresses = [address for address in node["TailscaleIPs"] if ipaddress.ip_address(address) in TAILNET]
    if len(addresses) != 1:
        raise ReviewStop("review_device_unavailable")
    return addresses[0]


def review_addresses():
    status = subprocess.run(
        ["/usr/bin/tailscale", "status", "--json"], env={"PATH": "/usr/bin:/bin"},
        stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=5,
    )
    network = json.loads(status.stdout)
    if network["BackendState"] != "Running":
        raise ReviewStop("review_tailnet_unavailable")
    host = network["Self"]
    expected = (ROOT / "review-device.sha256").read_text(encoding="ascii").strip()
    matches = []
    for peer in network["Peer"].values():
        if peer["UserID"] != host["UserID"] or peer.get("Tags") or peer["OS"] != "android":
            continue
        address = ipv4(peer)
        identity = f"{peer['ID']}\0{peer['UserID']}\0{address}".encode()
        if hashlib.sha256(identity).hexdigest() == expected:
            matches.append(address)
    if len(matches) != 1:
        raise ReviewStop("review_device_unavailable")
    return ipv4(host), matches[0], b"tailscale0\0"


class Review:
    def __init__(self):
        self.lock = threading.Condition()
        self.token = secrets.token_hex(32)
        self.active = False
        self.closed = False
        self.payload = None
        self.binding = None
        self.until = 0
        self.decision = None

    def decide(self, payload):
        with self.lock:
            if self.closed or self.active:
                raise ReviewStop("review_already_used")
            self.active = True
            try:
                if len(payload) >= MAX_PROJECTION:
                    raise ReviewStop("review_projection_limit")
                self.payload = json.loads(payload)["groups"]
                self.binding = decision_token(payload)
                self.until = time.monotonic() + REVIEW_SECONDS
                if not self.lock.wait_for(lambda: self.decision is not None, max(0, self.until - time.monotonic())):
                    raise ReviewStop("review_timeout")
                if self.decision != "approve":
                    raise ReviewStop("human_withheld")
            finally:
                self.closed = True
                self.active = False
                self.payload = None
                self.binding = None
                self.decision = None

    def snapshot(self):
        with self.lock:
            remaining = int(1000 * (self.until - time.monotonic()))
            if self.payload is not None and remaining > 0 and self.decision is None:
                return {"state": "review", "groups": self.payload, "binding": self.binding,
                        "milliseconds": remaining}
            return {"state": "closed" if self.closed else "preparing"}

    def submit(self, data):
        with self.lock:
            if (self.payload is None or self.decision is not None or time.monotonic() >= self.until
                    or type(data) is not dict or set(data) != {"decision", "binding"}
                    or data["binding"] != self.binding or data["decision"] not in ("approve", "withhold")):
                return False
            self.payload = None
            self.binding = None
            self.decision = data["decision"]
            self.lock.notify()
            return True


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, code, content=b"", kind="application/json", nonce=None):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        policy = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        if nonce is not None:
            policy += f"; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'"
        self.send_header("Content-Security-Policy", policy)
        self.end_headers()
        if content:
            self.wfile.write(content)

    def allowed(self):
        return self.headers.get_all("Host") == [self.server.authority]

    def has_token(self):
        return self.headers.get_all("X-Review-Token") == [self.server.review.token]

    def do_GET(self):
        if not self.allowed():
            self.reply(403)
        elif self.path == "/":
            nonce = secrets.token_hex(16)
            page = (self.server.page.replace("__PAGE_NONCE__", nonce)
                    .replace("__REVIEW_TOKEN__", self.server.review.token))
            self.reply(200, page.encode("utf-8"), "text/html; charset=utf-8", nonce)
        elif self.path == "/state" and self.has_token():
            self.reply(200, json.dumps(self.server.review.snapshot(), ensure_ascii=True).encode("ascii"))
        else:
            self.reply(404)

    def do_POST(self):
        sizes = self.headers.get_all("Content-Length", ())
        if (not self.allowed() or not self.has_token() or self.headers.get_all("Origin") != [self.server.origin]
                or self.headers.get_all("Content-Type") != ["application/json"] or self.headers.get("Transfer-Encoding")
                or len(sizes) != 1 or re.fullmatch(r"[1-9][0-9]{0,2}", sizes[0]) is None):
            self.reply(403)
            return
        try:
            data = json.loads(self.rfile.read(int(sizes[0])), object_pairs_hook=fields)
        except (ValueError, OSError, RecursionError):
            self.reply(400)
            return
        if self.path == "/decide":
            accepted = self.server.review.submit(data)
        else:
            self.reply(404)
            return
        self.reply(204 if accepted else 409)


class Server(http.server.ThreadingHTTPServer):
    def __init__(self, address, peer, interface):
        self.peer = peer
        self.interface = interface
        self.review = Review()
        self.page = (ROOT / "review_page.html").read_text(encoding="utf-8")
        super().__init__(address, Handler)
        self.authority = f"{address[0]}:{self.server_port}"
        self.origin = f"http://{self.authority}"

    def server_bind(self):
        if self.interface is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, self.interface)
        super().server_bind()

    def verify_request(self, request, address):
        request.settimeout(5)
        return address[0] == self.peer

    def handle_error(self, *_args):
        pass


@contextmanager
def waiting_reviewer():
    host, peer, interface = review_addresses()
    with Server((host, PORT), peer, interface) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server.review.decide
        finally:
            server.shutdown()
            worker.join()
