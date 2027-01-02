"""The choices that change between studies. Sealed with the release, so a run can never read a newer copy."""

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from providers import PROVIDERS


# No setting or later approval can go above this, per provider and run. Raising it is a code change.
MOST_APPROVABLE = Decimal("10")
# The grader in grader/ is qualified on this model only, and always runs on Azure.
GRADER_MODEL = "gpt-6.2-sol"
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
UPSTREAM = r"[a-z0-9][a-z0-9.-]{0,63}(/[a-z0-9][a-z0-9.-]{0,63}){0,3}"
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
    need(type(agent.get("provider")) is str and agent["provider"] in PROVIDERS, f"provider is one of {', '.join(PROVIDERS)}")
    need(type(agent["model"]) is str and agent["model"] in PROVIDERS[agent["provider"]].models,
         "the model has no price for this provider in runtime/providers.py")
    need(same_model(agent["serves_as"], agent["model"]), "serves_as is the one name the provider answers with for this model")
    routed = agent["provider"] == "openrouter"
    need(agent.keys() == {"provider", "model", "serves_as", "effort", "cap_usd"} | ({"upstream"} if routed else set())
         and settings["grader"].keys() == {"cap_usd"}, "unknown or missing agent or grader setting")
    need(not routed or (type(agent["upstream"]) is str and re.fullmatch(UPSTREAM, agent["upstream"])),
         "upstream is the one OpenRouter host that answers, such as openai or google-vertex/global")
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
AGENT_PROVIDER = PROVIDERS[AGENT["provider"]]
AGENT_MODEL = AGENT_PROVIDER.models[AGENT["model"]]
AGENT_ROUTE = AGENT_PROVIDER.routes[AGENT_MODEL.format]
# What the agent program calls its provider. The model can see this name.
CLIENT_ID = f"canary-{AGENT['provider']}"
