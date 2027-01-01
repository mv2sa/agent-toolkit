"""Upgrades from older versions."""

import json


def upgrade_settings(folder):
    """Turn settings.ini lines (`name=value`) into settings.json."""
    old = folder / "settings.ini"
    lines = old.read_text(encoding="utf-8").splitlines()
    old.unlink()
    settings = dict(line.split("=", 1) for line in lines if line)
    (folder / "settings.json").write_text(json.dumps(settings), encoding="utf-8")


def merge_history(folder):
    """Move every history-*.txt into history.txt."""
    parts = sorted(folder.glob("history-*.txt"))
    target = folder / "history.txt"
    for part in parts:
        text = part.read_text(encoding="utf-8")
        part.unlink()
        with target.open("a", encoding="utf-8") as file:
            file.write(text)
