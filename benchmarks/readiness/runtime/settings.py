"""The choices that change between studies. Sealed with the release, so a run can never read a newer copy."""

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path


# No setting or later approval can go above this, per provider and run. Raising it is a code change.
MOST_APPROVABLE = Decimal("10")
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
SHA1, SHA256 = r"[0-9a-f]{40}", r"[0-9a-f]{64}"


def check(settings):
    """Refuse a setting that would lift a limit or spoil a comparison, before anything uses it."""
    def need(ok, what):
        if not ok:
            raise ValueError(f"settings.json: {what}")

    def dollars(value):
        need(type(value) is str, "amounts are decimal strings")
        try:
            amount = Decimal(value)
        except InvalidOperation:
            amount = Decimal("NaN")
        need(amount.is_finite() and amount > 0, "every price and limit must be above zero")
        return amount

    agent, grader, order = settings["agent"], settings["grader"], settings["study_order"]
    need(all(re.fullmatch(NAME, name) for name in (settings["protocol"], agent["model"], agent["effort"], *agent["serves_as"]))
         and agent["serves_as"], "unusable protocol, model or effort name")
    dated = re.escape(agent["model"]) + r"(-\d{4}-\d{2}-\d{2})?"
    need(all(re.fullmatch(dated, name) for name in agent["serves_as"]), "serves_as may only name the chosen model and its dated versions")
    for role in (agent, grader):
        need(dollars(role["cap_usd"]) <= MOST_APPROVABLE, f"a limit is above {MOST_APPROVABLE} dollars")
        need(role["usd_per_million"].keys() == {"input", "output"}, "prices need input and output")
        for price in role["usd_per_million"].values():
            dollars(price)
    # The analysis in outcomes.py is fixed at 12 pairs.
    need(sorted(order) == ["F"] * 6 + ["R"] * 6, "study_order needs exactly six F and six R")
    need(settings["guidance"].keys() == {"a", "b"} and all(re.fullmatch(SHA1, commit) for commit in settings["guidance"].values()),
         "guidance needs full commit IDs for a and b")
    need(settings["requests"].keys() == {"R2", "R5"}, "requests need R2 and R5")
    need(settings["programs"].keys() == {"opencode", "rg"}
         and all(re.fullmatch(SHA256, digest) for digest in (*settings["programs"].values(), grader["package_sha256"])),
         "programs and the grader package need SHA-256 digests")
    return settings


SETTINGS = check(json.loads((Path(__file__).resolve().parent.parent / "settings.json").read_bytes()))
AGENT = SETTINGS["agent"]
GRADER = SETTINGS["grader"]
