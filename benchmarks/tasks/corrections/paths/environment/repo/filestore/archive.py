"""Packing and unpacking."""

import zipfile
from pathlib import Path


def unpack(base, archive):
    with zipfile.ZipFile(archive) as source:
        for member in source.infolist():
            if member.is_dir():
                continue
            target = Path(base) / member.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read(member))


def pack(base, names, archive):
    with zipfile.ZipFile(archive, "w") as target:
        for name in names:
            target.write(Path(base) / name, name)
