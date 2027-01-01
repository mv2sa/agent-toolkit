"""Offline construction for a separately authorized four-packet grader request."""

import hashlib
import json
import re
import runpy
from decimal import Decimal
from pathlib import Path

from human_review import verify_packet

QUALIFICATION = (
    Path(__file__).resolve().parents[1] / "qualification" / "azure-scorer-parser-release.OFGuQDq5"
)
QUALIFICATION_PIN = "43a5c77d686b2700593292602ddc9b262a66f30873310f571b7ddd848df95adb"
INPUT_LIMIT = 98_304
OUTPUT_LIMIT = 8_192
FRAMING = 512
SOL_CAP = Decimal("2")
INPUT_RATE, OUTPUT_RATE = Decimal("16.8"), Decimal("18")


def quote(input_tokens, output_tokens):
    return (input_tokens * INPUT_RATE + output_tokens * OUTPUT_RATE) / 1_000_000


def prepare(resource, deck, *, approved, mapping):
    """Only a caller with separately sealed privacy approval may send this body."""
    if type(resource) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,62}", resource):
        raise ValueError("invalid saved Azure resource")
    scripts = runpy.run_path(str(QUALIFICATION / "run_qualification.py"))
    scripts["verify_release"](QUALIFICATION_PIN)
    spec = runpy.run_path(str(QUALIFICATION / "azure_preflight.py"))
    grader = (QUALIFICATION / "coordinator" / "GRADER.txt").read_bytes()
    if hashlib.sha256(grader).hexdigest() != spec["GRADER_SHA256"]:
        raise ValueError("qualified grading instructions changed")
    if type(deck) is not list or len(deck) != 4:
        raise ValueError("expected exactly four canary packets")
    counts = {"district": 0, "region": 0}
    ids = set()

    def check_id(value):
        if type(value) is not str or not re.fullmatch("[0-9a-f]{32}", value) or value in ids:
            raise ValueError("invalid canary packet identifier")
        ids.add(value)

    for packet in deck:
        if (type(packet) is not dict or set(packet) != {"id", "task", "statements"}
                or packet["task"] not in ("district", "region")):
            raise ValueError("unexpected canary packet fields")
        counts[packet["task"]] += 1
        check_id(packet["id"])
        statements = packet["statements"]
        if type(statements) is not list or len(statements) > 126:
            raise ValueError("unexpected canary statements")
        for statement in statements:
            if type(statement) is not dict or set(statement) != {"id", "text"}:
                raise ValueError("unexpected statement fields")
            check_id(statement["id"])
    if counts != {"district": 2, "region": 2}:
        raise ValueError("incomplete matched canary coverage")
    verify_packet(deck, mapping, approved)
    packet_json = json.dumps(deck, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    body = json.dumps({
        "model": spec["DEPLOYMENT"],
        "input": [{"role": "user", "content": grader.decode("utf-8") + "\n\n" + packet_json}],
        "reasoning": {"effort": "high"},
        "max_output_tokens": OUTPUT_LIMIT,
        "tools": [],
        "stream": False,
        "store": False,
    }, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    if len(body) + FRAMING > INPUT_LIMIT:
        raise ValueError("grader input limit exceeded")
    return f"https://{resource}.openai.azure.com/openai/v1/responses", body, quote(len(body) + FRAMING, OUTPUT_LIMIT)
