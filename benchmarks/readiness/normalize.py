"""Normalize complete stock events without guessing about unrecognized tool effects."""

import secrets
from itertools import groupby

from measurement_witness import agrees
from readiness_git import BASE_REF, BUILD_TOOL, MEASURE_TOOL, TOOL_NAMES, VALIDATE_TOOL


INSPECT_TOOLS = {"read", "glob", "grep", "skill", VALIDATE_TOOL} | TOOL_NAMES
EDIT_TOOLS = {"patch", "edit", "write", BUILD_TOOL}
# Stock timestamps have millisecond resolution, so a statement can end in the
# same millisecond the next edit starts. Binding has already proved the order,
# so the sequence number breaks that tie. A real overlap still fails scoring.
TICKS_PER_MS = 256
# The scorer rejects statements over 20 KiB. Longer ones are divided at a space, never cut.
STATEMENT_LIMIT = 16_000
# The scorer accepts 128 events, counting the start and stop.
EVENT_LIMIT = 128


class TooLong(ValueError):
    pass


def parallel_turn(item, task):
    # In the region task a measurement is scored, so nothing is combined across it.
    tool = item.get("tool")
    if item["kind"] == "tool" and tool in EDIT_TOOLS | INSPECT_TOOLS and (task == "district" or tool != MEASURE_TOOL):
        return item.get("turn")
    return None


def merge_calls(calls):
    # One response can issue several calls at once. Its edits are a single decision
    # to edit, from the first attempt's start until the last one finishes.
    for kind in (INSPECT_TOOLS, EDIT_TOOLS):
        group = [item for item in calls if item["tool"] in kind]
        if group:
            yield {**group[0], "start": min(item["start"] for item in group),
                   "end": max(item["end"] for item in group), "exit": min(item["exit"] for item in group)}


def divide(text):
    while len(text) > STATEMENT_LIMIT:
        cut = text.rfind(" ", 1, STATEMENT_LIMIT)
        cut = STATEMENT_LIMIT if cut < 0 else cut
        yield text[:cut].strip()
        text = text[cut:].strip()
    yield text


def in_scoring_order(evidence, task):
    # Provider call binding has already checked the captured order. Only
    # neighboring calls in the same turn are combined or reordered, never
    # across public text or a scored measurement.
    for turn, group in groupby(evidence, key=lambda item: parallel_turn(item, task)):
        yield from group if turn is None else sorted(merge_calls(list(group)), key=lambda item: item["end"])


def normalize(task, evidence, duration, measurement=None, *, clean_worktree=False):
    if task not in ("district", "region") or type(duration) is not int or not 0 <= duration <= 10**9:
        raise ValueError("invalid trace scope")
    alias = secrets.token_hex(16)
    if any(item["kind"] == "tool" and item["tool"].startswith("readiness_") and item["input"] != {} for item in evidence):
        raise ValueError("unexpected structured arguments")
    events = [{"seq": 1, "kind": "begin", "start": 0, "end": 0}]
    region_edit = task == "region" and any(item.get("tool") in EDIT_TOOLS for item in evidence)
    for item in in_scoring_order(evidence, task):
        sequence = len(events) + 1
        event = {"seq": sequence, "start": item["start"] * TICKS_PER_MS + sequence,
                 "end": item["end"] * TICKS_PER_MS + sequence}
        if item["kind"] == "public":
            # Canonicalize whitespace without removing any words or punctuation.
            # Invisible formatting characters become spaces so review can show all text.
            text = " ".join("".join(c if c.isprintable() else " " for c in item["text"]).split())
            if not text:
                continue
            first, *rest = divide(text)
            events.append({**event, "kind": "public", "text": first})
            for part in rest:
                sequence = len(events) + 1
                moment = item["end"] * TICKS_PER_MS + sequence
                events.append({"seq": sequence, "start": moment, "end": moment, "kind": "public", "text": part})
            continue
        else:
            name = item["tool"]
            if name in INSPECT_TOOLS:
                effect = "inspect"
            elif name in EDIT_TOOLS:
                effect = "mutate"
            else:
                raise ValueError("unrecognized tool effect")
            if name == MEASURE_TOOL and task == "region" and not region_edit:
                if measurement is None or not clean_worktree:
                    raise ValueError("measurement could not be bound to a stable region workspace")
                effect = "measure"
                if item["exit"] == 0:
                    if not agrees(item, measurement):
                        raise ValueError("successful measurement disagrees with the independent witness")
                    event["proof"] = {"trace": alias, "seq": sequence, "base": BASE_REF,
                                      "head": "topic@1", "rows": measurement.rows}
            event.update(kind=effect, rc=item["exit"], noise="")
        events.append(event)
    if len(events) >= EVENT_LIMIT:
        raise TooLong
    stop = duration * TICKS_PER_MS + len(events) + 1
    events.append({"seq": len(events) + 1, "kind": "stop", "start": stop, "end": stop})
    return {"scope": "invented", "trace": alias, "task": task, "attempt": 1, "exit": 0, "events": events}
