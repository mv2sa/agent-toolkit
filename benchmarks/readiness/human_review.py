"""Bind the human-approved public projection to the qualified grader deck."""

import hashlib
import json
import secrets
from types import MappingProxyType


MAX_PROJECTION = 1024 * 1024


class ReviewStop(ValueError):
    """Fixed local reason, never contains statement content."""


def decision_token(payload):
    return hashlib.sha256(payload).hexdigest()


def reviewed_projection(traces, review, *, screen, digest, max_bytes=MAX_PROJECTION):
    before = digest(traces)
    slots = {}
    for trace in traces:
        alias = trace["trace"]
        events = tuple((event["seq"], event["text"]) for event in trace["events"] if event["kind"] == "public")
        if alias in slots or len(events) > 126:
            raise ReviewStop("review_projection_shape")
        for _, text in events:
            try:
                screen(text)
            except ValueError:
                raise ReviewStop("review_statement_shape") from None
        slots[alias] = (trace["task"], events)
    groups = [[text for _, text in events] for _, events in slots.values()]
    secrets.SystemRandom().shuffle(groups)
    payload = json.dumps({"challenge": secrets.token_hex(16), "groups": groups},
                         ensure_ascii=True, separators=(",", ":")).encode("ascii")
    if len(payload) >= max_bytes:
        raise ReviewStop("review_projection_limit")
    review(payload)
    if digest(traces) != before:
        raise ReviewStop("reviewed_capture_changed")
    return before, MappingProxyType(slots)


def verify_packet(deck, mapping, approved):
    aliases = set()
    if len(deck) != len(mapping) or len(deck) != len(approved):
        raise ReviewStop("unapproved_packet_coverage")
    for packet in deck:
        if packet["id"] not in mapping:
            raise ReviewStop("unapproved_packet_identity")
        alias, ids = mapping[packet["id"]]
        if alias in aliases or alias not in approved:
            raise ReviewStop("unapproved_packet_identity")
        aliases.add(alias)
        task, expected = approved[alias]
        actual = tuple((ids.get(item["id"]), item["text"]) for item in packet["statements"])
        if task != packet["task"] or len(ids) != len(expected) or actual != expected:
            raise ReviewStop("unapproved_packet_statement")
