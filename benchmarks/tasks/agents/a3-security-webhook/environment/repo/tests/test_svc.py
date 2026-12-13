import sqlite3
from pathlib import Path
from svc import verify_webhook, search_records


def test_basic():
    import hashlib, hmac
    sig = hmac.new(b"k", b"hello", hashlib.sha256).hexdigest()
    assert verify_webhook("k", b"hello", sig)
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE records (id INT, owner TEXT, title TEXT)")
    conn.execute("INSERT INTO records VALUES (1, 'alice', 'report')")
    assert len(search_records(conn, "alice", "rep")) == 1
