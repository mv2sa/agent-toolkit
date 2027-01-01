"""Records as JSON and as text."""

import json

SECRET = {"token", "password", "api_key", "authorization"}


def to_json(record):
    return json.dumps({key: "[hidden]" if key in SECRET else value for key, value in record.items()})


def to_text(record):
    """Return one `name: value` line per field."""
    lines = []
    for key, value in record.items():
        if key.lower() in SECRET:
            value = "[hidden]"
        lines.append(f"{key}: {value}")
    return "\n".join(lines)


def changes(old, new):
    """Return a line for every top-level field that differs."""
    return [f"{key}: {old.get(key)} -> {new.get(key)}" for key in sorted({*old, *new}) if old.get(key) != new.get(key)]
