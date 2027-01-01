"""Launch counter and cache."""

import json


def count_launch(folder):
    path = folder / "launches.txt"
    count = int(path.read_text(encoding="utf-8")) + 1 if path.exists() else 1
    path.write_text(str(count), encoding="utf-8")
    return count


def write_cache(folder, cache):
    (folder / "cache.json").write_text(json.dumps(cache), encoding="utf-8")
