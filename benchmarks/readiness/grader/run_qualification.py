"""Offline grader qualification: known cases, a supplied exchange, and counts only. Starts no live run."""

import os
from decimal import Decimal
from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SERVING_MODELS = ("gpt-6.2-sol", "gpt-6.2-sol-2026-11-17")
RATES = dict(input_rate=Decimal("4.8"), output_rate=Decimal("18"), cache_write_rate=Decimal("12"))


def check_deployment(data, deployment):
    # The authenticated metadata GET ties the exact alias to the intended base
    # model. The inference receipt must separately attest the serving ID and effort.
    if (type(data) is not dict or type(data.get("data")) is not list
            or data.get("nextLink") or data.get("next_link") or data.get("has_more")):
        raise ValueError("Azure deployment metadata was incomplete")
    matches = [row for row in data["data"] if type(row) is dict and row.get("id") == deployment]
    if (len(matches) != 1 or matches[0].get("status") != "succeeded"
            or matches[0].get("model") not in SERVING_MODELS):
        raise ValueError("Azure deployment identity was not confirmed")


def qualify(custody, desk, expected):
    modules = {
        "generator": (ROOT / "generator.py").read_bytes(),
        "privacy": (ROOT / "privacy.py").read_bytes(),
        "A": None,
        "B": None,
        "C": None,
    }
    for name in ("generator", "privacy"):
        if sha256(modules[name]).hexdigest() != expected[f"{name}.py"]:
            raise ValueError("reviewed module changed before execution")
    before = custody.inventory()
    fds = set(os.listdir("/proc/self/fd"))
    custody.verify_static(before)
    complete = False
    preflight = None
    with custody.stop_handlers(desk):
        try:
            desk.execute(modules)
            complete = desk.progress["phase"] == "complete"
        except (Exception, KeyboardInterrupt):
            if desk.progress["phase"] == "preflight":
                preflight = desk.preflight_diagnostics()
        finally:
            clean = desk.cleanup()
            clean = clean and set(os.listdir("/proc/self/fd")) == fds and custody.inventory() == before
    disposition = "stop"
    if complete and clean and not desk.stopping:
        disposition = "matched" if desk.progress["counts"]["correct"] == 24 else "mismatch"
    result = dict(disposition=disposition, phase=desk.progress["phase"], cleanup=clean,
                  attempts=len(desk.claims), completed_responses=len(desk.provider_usage))
    if preflight is not None:
        result["preflight"] = preflight
    if complete:
        result["counts"] = desk.progress["counts"]
        result["agreement"] = desk.progress["agreement"]
        result["stop_controls"] = sum(desk.progress["receipts"]["stops"].values())
    if desk.provider_usage:
        result["tokens"] = {
            name: sum(attempt[name] for attempt in desk.provider_usage)
            for name in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")
        }
    return result
