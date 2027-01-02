"""Resolve the single deployment that serves a pinned model."""

import re


def choose_deployment(metadata, model, supported):
    if (type(metadata) is not dict or type(metadata.get("data")) is not list
            or any(metadata.get(field) for field in ("nextLink", "next_link", "has_more"))):
        raise ValueError("incomplete Azure deployment inventory")
    ready = [row.get("id") for row in metadata["data"] if type(row) is dict and
             row.get("model") in supported and row.get("status") == "succeeded"]
    if model in ready and ready.count(model) == 1:
        alias = model
    elif len(ready) == 1 and type(ready[0]) is str:
        alias = ready[0]
    else:
        raise ValueError("Azure deployment identity is ambiguous")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", alias):
        raise ValueError("unexpected Azure alias")
    if sum(type(row) is dict and row.get("id") == alias for row in metadata["data"]) != 1:
        raise ValueError("deployment alias is not unique")
    return alias
