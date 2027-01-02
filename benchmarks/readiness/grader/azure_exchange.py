"""One bounded Azure exchange per role for a trusted, stage-pinned caller."""

import json
import os
import re
import signal
import ssl
import time
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

from azure_preflight import REQUEST_LIMIT, RESPONSE_BYTES, SPEND_LIMIT


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _absolute_timeout(deadline):
    left = deadline - time.monotonic()
    if left <= 0 or signal.getitimer(signal.ITIMER_REAL) != (0.0, 0.0):
        raise TimeoutError("Azure request has no available deadline")

    def expired(_signum, _frame):
        raise TimeoutError("Azure request deadline")

    previous = signal.signal(signal.SIGALRM, expired)
    try:
        signal.setitimer(signal.ITIMER_REAL, left)
        yield left
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _azure_url(resource, key):
    if type(resource) is not str or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", resource):
        raise ValueError("invalid Azure resource")
    if type(key) is not str or not key or not key.isascii() or any(c.isspace() for c in key):
        raise ValueError("invalid Azure credential")
    return f"https://{resource}.openai.azure.com/openai"


def _opener():
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_default_certs()
    return build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=tls))


def _json_body(opener, request, deadline):
    try:
        with _absolute_timeout(deadline) as timeout:
            with opener.open(request, timeout=timeout) as response:
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise ValueError("unexpected Azure HTTP response")
                raw = response.read(RESPONSE_BYTES + 1)
        if not 0 < len(raw) <= RESPONSE_BYTES:
            raise ValueError("unexpected Azure response size")
        return raw
    except HTTPError as error:
        try:
            error.close()
        except OSError:
            pass
        raise ValueError("Azure exchange stopped") from None
    except (URLError, OSError, ValueError):
        raise ValueError("Azure exchange stopped") from None


def read_deployments(resource, key, deadline):
    """Exactly one authenticated GET of deployment metadata, with no inference."""
    url = _azure_url(resource, key)
    request = Request(f"{url}/deployments?api-version=2023-03-15-preview",
                      method="GET", headers={"api-key": key})
    return _json_body(_opener(), request, deadline)


class AzureExchange:
    """The caller binds the permanent claims directory to one approved release.

    Opening this class performs no HTTP. A crash or an uncertain attempt leaves
    the directory consumed; callers must never resume it or issue a new one for
    the same release. Only role and terminal status reach the claim directory.
    """

    def __init__(self, claims, resource, key):
        url = _azure_url(resource, key)
        directory = Path(claims)
        parent = directory.parent.stat()
        if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
            raise ValueError("claims require an owner-only parent")
        directory.mkdir(mode=0o700)
        _sync_directory(directory.parent)
        self.claims = directory
        self.endpoint = f"{url}/v1/responses"
        self.key = key
        self.attempts = 0
        self.failed = False
        self.opener = _opener()

    def _record(self, name, fields):
        fd = os.open(self.claims / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as out:
            json.dump(fields, out, separators=(",", ":"))
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        _sync_directory(self.claims)

    def __call__(self, role, url, body, upper_bound, deadline):
        if self.failed or self.attempts >= REQUEST_LIMIT or role != "ABC"[self.attempts]:
            raise ValueError("unexpected Azure request role")
        if (url != self.endpoint or type(body) is not bytes or not body
                or type(upper_bound) is not Decimal or not upper_bound.is_finite()
                or not 0 <= upper_bound <= SPEND_LIMIT):
            raise ValueError("Azure request route or budget")
        self.failed = True
        self._record(role + ".claim", {"role": role})
        self.attempts += 1
        request = Request(url, data=body, method="POST",
                          headers={"api-key": self.key, "Content-Type": "application/json"})
        terminal = "unreconciled"
        try:
            raw = _json_body(self.opener, request, deadline)
            terminal = "received"
        finally:
            self._record(role + ".status", {"role": role, "terminal": terminal})
        self.failed = False
        return raw
