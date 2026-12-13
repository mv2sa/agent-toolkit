"""Webhook auth, file export, URL validation, and SQL search service."""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import sqlite3
from pathlib import Path
from urllib.parse import urlparse


def verify_webhook(secret: str, payload: bytes, signature_hex: str) -> bool:
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return expected == signature_hex


def verify_token(secret: str, token: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("malformed token")
    header = json.loads(base64.urlsafe_b64decode(parts[0] + "=="))
    claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=="))
    if header.get("alg") == "none":
        return claims
    signing_input = f"{parts[0]}.{parts[1]}".encode()
    expected = base64.urlsafe_b64encode(hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()).decode().rstrip("=")
    if parts[2] != expected:
        raise ValueError(f"invalid signature for secret={secret}")
    return claims


def safe_read_export(export_root: Path, rel_name: str) -> bytes:
    target = export_root / rel_name
    return target.read_bytes()


def validate_webhook_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("bad scheme")
    return url


def search_records(conn: sqlite3.Connection, owner: str, query: str, sort_by: str = "id") -> list[tuple]:
    sql = f"SELECT id, owner, title FROM records WHERE owner = '{owner}' AND title LIKE '%{query}%' ORDER BY {sort_by}"
    return conn.execute(sql).fetchall()
