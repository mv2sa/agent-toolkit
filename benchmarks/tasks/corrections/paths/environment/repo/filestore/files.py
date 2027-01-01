"""Reading and writing single files."""

from pathlib import Path


def save(base, name, text):
    target = Path(base) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def load(base, name):
    return (Path(base) / name).read_text(encoding="utf-8")


def delete(base, name):
    (Path(base) / name).unlink()
