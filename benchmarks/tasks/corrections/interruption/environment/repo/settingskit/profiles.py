"""User profiles."""

import json


def save_profile(folder, name, profile):
    with open(folder / f"{name}.json", "w", encoding="utf-8") as file:
        json.dump(profile, file)


def rename_profile(folder, old, new):
    """Store the profile under its new name, which is also part of its content."""
    source = folder / f"{old}.json"
    profile = json.loads(source.read_text(encoding="utf-8"))
    source.unlink()
    (folder / f"{new}.json").write_text(json.dumps({**profile, "name": new}), encoding="utf-8")
