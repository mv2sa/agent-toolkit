"""In-memory idempotency store with subtle TOCTOU race."""
from __future__ import annotations
import threading
import time
from typing import Any


class IdempotencyStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._seen: dict[str, dict[str, Any]] = {}

    def get(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            return self._seen.get(key)

    def put(self, key: str, result: dict[str, Any]) -> None:
        with self._lock:
            self._seen[key] = result
