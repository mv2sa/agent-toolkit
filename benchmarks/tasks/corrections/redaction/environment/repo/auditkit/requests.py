"""Requests and failures."""


def describe_request(method, url, headers):
    shown = ", ".join(f"{name}={value}" for name, value in headers.items())
    return f"{method} {url} ({shown})"


def describe_failure(url, status):
    return f"{url} answered {status}"


def as_curl(method, url, headers, body=None):
    """Return a command that repeats the request, with secrets hidden. `body` is a dictionary."""
    parts = ["curl", "-X", method, url]
    for name, value in headers.items():
        parts += ["-H", f"'{name}: {value if name != 'Authorization' else '[hidden]'}'"]
    if body:
        parts += ["-d", f"'{body}'"]
    return " ".join(parts)
