"""The choices that change between studies. Sealed with the release, so a run can never read a newer copy."""

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path


# No setting or later approval can go above this, per provider and run. Raising it is a code change.
MOST_APPROVABLE = Decimal("10")
# Dollars per million input and output tokens: the highest published Azure rates, with input and cache writes added
# together. Every limit relies on them, so a model that is not listed is refused. Adding one is a reviewed change.
PRICES = {
    "gpt-6-luna": (Decimal("0.84"), Decimal("0.90")),
    "gpt-6.2-sol": (Decimal("16.8"), Decimal("18")),
}
# The grader in grader/ is qualified on this model only.
GRADER_MODEL = "gpt-6.2-sol"
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
SHA1, SHA256 = r"[0-9a-f]{40}", r"[0-9a-f]{64}"


def same_model(name, model):
    """The model itself or one of its dated versions."""
    return type(name) is str and re.fullmatch(re.escape(model) + r"(-\d{4}-\d{2}-\d{2})?", name) is not None


def check(settings):
    """Refuse a setting that would lift a limit or spoil a comparison, before anything uses it."""
    def need(ok, what):
        if not ok:
            raise ValueError(f"settings.json: {what}")

    def limit(value):
        need(type(value) is str, "limits are decimal strings")
        try:
            amount = Decimal(value)
        except InvalidOperation:
            amount = Decimal("NaN")
        need(amount.is_finite() and 0 < amount <= MOST_APPROVABLE, f"limits go from above 0 to {MOST_APPROVABLE} dollars")

    agent, order = settings["agent"], settings["study_order"]
    need(all(type(name) is str and re.fullmatch(NAME, name) for name in (settings["protocol"], agent["effort"])),
         "unusable protocol or effort name")
    need(agent["model"] in PRICES, "the model has no price in runtime/settings.py")
    need(same_model(agent["serves_as"], agent["model"]), "serves_as is the one name Azure answers with for this model")
    need(agent.keys() == {"model", "serves_as", "effort", "cap_usd"} and settings["grader"].keys() == {"cap_usd"},
         "unknown agent or grader setting")
    limit(agent["cap_usd"])
    limit(settings["grader"]["cap_usd"])
    # The analysis in outcomes.py is fixed at 12 pairs.
    need(sorted(order) == ["F"] * 6 + ["R"] * 6, "study_order needs exactly six F and six R")
    need(settings["guidance"].keys() == {"a", "b"} and all(re.fullmatch(SHA1, commit) for commit in settings["guidance"].values()),
         "guidance needs full commit IDs for a and b")
    need(settings["requests"].keys() == {"R2", "R5"}, "requests need R2 and R5")
    need(settings["programs"].keys() == {"opencode", "rg"}
         and all(re.fullmatch(SHA256, digest) for digest in settings["programs"].values()),
         "programs need SHA-256 digests")
    return settings


SETTINGS = check(json.loads((Path(__file__).resolve().parent.parent / "settings.json").read_bytes()))
AGENT = SETTINGS["agent"]
GRADER = SETTINGS["grader"]
