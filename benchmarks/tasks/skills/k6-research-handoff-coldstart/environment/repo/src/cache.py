"""TTL cache with planted expiration boundary bug."""
import time

class TTLCache:
    def __init__(self, ttl: float):
        self.ttl = ttl
        self._data: dict[str, tuple[float, object]] = {}

    def put(self, key: str, value: object) -> None:
        self._data[key] = (time.monotonic(), value)

    def get(self, key: str):
        item = self._data.get(key)
        if not item:
            return None
        ts, val = item
        if time.monotonic() - ts > self.ttl:
            return None  # BUG: never deletes expired entry; also fails exact >= boundary
        return val
