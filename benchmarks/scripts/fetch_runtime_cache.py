#!/usr/bin/env python3
"""Fetch and SHA-512 verify pinned OpenCode V2 Linux tarballs into benchmarks/.cache/."""

from __future__ import annotations

import base64
import hashlib
import urllib.request
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = BENCH_ROOT / ".cache"

PINNED_ARTIFACTS = {
    "opencode-cli-linux-x64-2.5.1.tgz": {
        "url": "https://registry.npmjs.org/@opencode/cli-linux-x64/-/cli-linux-x64-2.5.1.tgz",
        "sha512_sri": "sha512-U0NG5ofVscMnoZoDas9NUfZ+6dDc26Tm1yhBBpcR2LioteLzy4dyKjxYVFTFjS0UinqiKLn0iJfbDzG4XUONjg==",
    },
    "opencode-cli-linux-x64-musl-2.5.1.tgz": {
        "url": "https://registry.npmjs.org/@opencode/cli-linux-x64-musl/-/cli-linux-x64-musl-2.5.1.tgz",
        "sha512_sri": "sha512-ym2LEWxKoFodXdJgIjmRZWnPz8FqvtUklOC0/2+N8fhs7at9Fl7NAy3AkieOSZN8mU1807lnj3hqYhLxFtQPlw==",
    },
}


def verify_sha512(path: Path, expected_sri: str) -> None:
    digest = hashlib.sha512(path.read_bytes()).digest()
    actual_sri = "sha512-" + base64.b64encode(digest).decode("ascii")
    if actual_sri != expected_sri:
        raise RuntimeError(f"Checksum mismatch for {path.name}: {actual_sri} != {expected_sri}")


def ensure_cache(cache_dir: Path | None = None) -> dict[str, Path]:
    cdir = cache_dir or CACHE_DIR
    cdir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for fname, meta in PINNED_ARTIFACTS.items():
        dest = cdir / fname
        if dest.is_file():
            try:
                verify_sha512(dest, meta["sha512_sri"])
                out[fname] = dest
                continue
            except RuntimeError:
                dest.unlink()
        tmp = dest.with_suffix(".tmp")
        urllib.request.urlretrieve(meta["url"], tmp)
        verify_sha512(tmp, meta["sha512_sri"])
        tmp.replace(dest)
        out[fname] = dest
    return out


def main() -> int:
    files = ensure_cache()
    for name, path in files.items():
        print(f"OK {name} ({path.stat().st_size // (1024*1024)} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
