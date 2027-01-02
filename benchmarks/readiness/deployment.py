"""Resolve the single deployment that serves a pinned model."""

import json
import re

from settings import same_model


def choose_deployment(metadata, model):
    if (type(metadata) is not dict or type(metadata.get("data")) is not list
            or any(metadata.get(field) for field in ("nextLink", "next_link", "has_more"))):
        raise ValueError("incomplete Azure deployment inventory")
    ready = [row.get("id") for row in metadata["data"] if type(row) is dict and
             same_model(row.get("model"), model) and row.get("status") == "succeeded"]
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
    return alias, next(row["model"] for row in metadata["data"] if type(row) is dict and row.get("id") == alias)


def keep_deployment(path, metadata, model, save):
    """Every launch of a release, from practice to study, must use the deployment the first one found."""
    alias, served = choose_deployment(metadata, model)
    found = {"alias": alias, "model": served}
    if not path.exists():
        save(path, found)
    elif json.loads(path.read_bytes()) != found:
        raise ValueError("the deployment changed since this release first ran")
    return alias
