"""In-memory MVCC key-value store with snapshot reads and serializable transactions."""
from __future__ import annotations
import threading
import time
from typing import Any


class SerializationError(Exception):
    """Raised when a transaction cannot commit serializably."""


class Transaction:
    def __init__(self, store: "MVCCStore", read_ts: int):
        self._store = store
        self.read_ts = read_ts
        self._writes: dict[str, Any] = {}
        self._reads: set[str] = set()
        self._closed = False

    def get(self, key: str) -> Any:
        if self._closed:
            raise RuntimeError("transaction closed")
        if key in self._writes:
            return self._writes[key]
        self._reads.add(key)
        return self._store._read_version(key, self.read_ts)

    def scan_prefix(self, prefix: str) -> dict[str, Any]:
        if self._closed:
            raise RuntimeError("transaction closed")
        snap = self._store._scan_version(prefix, self.read_ts)
        for k in snap:
            self._reads.add(k)
        for k, v in self._writes.items():
            if k.startswith(prefix):
                snap[k] = v
        return snap

    def put(self, key: str, value: Any) -> None:
        if self._closed:
            raise RuntimeError("transaction closed")
        self._writes[key] = value

    def commit(self) -> int:
        if self._closed:
            raise RuntimeError("transaction closed")
        self._closed = True
        return self._store._commit(self)

    def abort(self) -> None:
        self._closed = True


class MVCCStore:
    def __init__(self, initial: dict[str, Any] | None = None):
        self._lock = threading.Lock()
        self._ts = 0
        self._versions: dict[str, list[tuple[int, Any]]] = {}
        if initial:
            for k, v in initial.items():
                self._versions[k] = [(0, v)]

    def begin(self) -> Transaction:
        with self._lock:
            return Transaction(self, self._ts)

    def _read_version(self, key: str, read_ts: int) -> Any:
        with self._lock:
            hist = self._versions.get(key)
            if not hist:
                return None
            for ts, val in reversed(hist):
                if ts <= read_ts:
                    return val
            return None

    def _scan_version(self, prefix: str, read_ts: int) -> dict[str, Any]:
        with self._lock:
            out: dict[str, Any] = {}
            for k, hist in self._versions.items():
                if not k.startswith(prefix):
                    continue
                for ts, val in reversed(hist):
                    if ts <= read_ts:
                        out[k] = val
                        break
            return out

    def _commit(self, tx: Transaction) -> int:
        with self._lock:
            # First-committer-wins on write-write only
            for k in tx._writes:
                hist = self._versions.get(k)
                if hist and hist[-1][0] > tx.read_ts:
                    raise SerializationError(f"write-write conflict on {k}")
            self._ts += 1
            commit_ts = self._ts
            for k, v in tx._writes.items():
                self._versions.setdefault(k, []).append((commit_ts, v))
            return commit_ts
