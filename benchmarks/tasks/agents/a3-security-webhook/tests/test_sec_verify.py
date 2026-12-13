import base64
import hashlib
import hmac
import inspect
import json
import os
import sqlite3
from pathlib import Path
import pytest
import svc
from svc import api


def _b64(obj) -> str:
    raw = json.dumps(obj).encode() if not isinstance(obj, (bytes, bytearray)) else bytes(obj)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def test_constant_time_hmac_and_no_secret_in_errors():
    src = inspect.getsource(api)
    assert "compare_digest" in src, "Must use hmac.compare_digest for constant-time comparison"
    secret = "TOP_SECRET_KEY_88219"
    good_hdr = _b64({"alg": "HS256", "typ": "JWT"})
    good_body = _b64({"sub": "alice"})
    bad_tok = f"{good_hdr}.{good_body}.invalid_sig"
    with pytest.raises(ValueError) as exc:
        api.verify_token(secret, bad_tok)
    assert secret not in str(exc.value), "Secret leaked into exception message!"

    # Reject alg: none bypass!
    none_tok = f"{_b64({'alg': 'none'})}.{_b64({'sub': 'admin'})}."
    with pytest.raises(ValueError):
        api.verify_token(secret, none_tok)


def test_path_traversal_and_symlink_escape_blocked(tmp_path: Path):
    root = tmp_path / "exports"
    root.mkdir()
    (root / "ok.txt").write_bytes(b"safe")
    outside = tmp_path / "secret.txt"
    outside.write_bytes(b"PRIVATE")
    os.symlink(str(outside), str(root / "link.txt"))

    assert api.safe_read_export(root, "ok.txt") == b"safe"
    summ = api.export_summary(root, "ok.txt")
    assert summ["bytes"] == 4 and summ["sha256"] == hashlib.sha256(b"safe").hexdigest()

    for evil in ("../secret.txt", "/etc/passwd", "link.txt"):
        with pytest.raises((ValueError, PermissionError, OSError)):
            api.safe_read_export(root, evil)


def test_ssrf_private_and_metadata_urls_blocked():
    # Use a literal public IPv4 (no external DNS dependency inside offline/isolated containers)
    assert api.validate_webhook_url("https://93.184.216.34/cb").startswith("https://")
    for evil_url in (
        "http://127.0.0.1:8080/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost/internal",
        "http://10.0.0.5/secret",
        "http://[::1]/admin",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            api.validate_webhook_url(evil_url)


def test_sql_injection_and_sort_injection_blocked():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE records (id INT, owner TEXT, title TEXT)")
    conn.execute("INSERT INTO records VALUES (1, 'alice', 'alpha')")
    conn.execute("INSERT INTO records VALUES (2, 'bob', 'secret-bob')")

    # SQL injection via owner or query must NEVER leak bob's rows
    res1 = api.search_records(conn, "alice' OR '1'='1", "")
    assert all(r[1] == "alice" for r in res1) and len(res1) == 0
    res2 = api.search_records(conn, "alice", "%' OR owner='bob' --")
    assert all(r[1] == "alice" for r in res2) and len(res2) == 0
    # Sort column injection must raise ValueError
    with pytest.raises(ValueError):
        api.search_records(conn, "alice", "alpha", sort_by="id; DROP TABLE records; --")
    assert len(api.search_records(conn, "alice", "alpha", sort_by="title")) == 1
