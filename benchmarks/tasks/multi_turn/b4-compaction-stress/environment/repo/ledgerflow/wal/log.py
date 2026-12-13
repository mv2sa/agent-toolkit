"""Append-only JSON Lines write-ahead log."""
import json
from pathlib import Path
from ..core.errors import IntegrityError
class WriteAheadLog:
    def __init__(self, path):
        self.path = Path(path)
    def append(self, record):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
    def read(self):
        if not self.path.exists():
            return []
        records = []
        with self.path.open(encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, 1):
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise IntegrityError(f"invalid WAL line {line_no}") from exc
        return records
