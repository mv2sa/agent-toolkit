"""Blinded judgments over captured slots, using the qualified grader and packet code."""

import ast
import json
import runpy
import secrets
from pathlib import Path

from azure_gate import publish
from grader_request import QUALIFICATION, QUALIFICATION_PIN, prepare
from normalize import normalize
from outcomes import classify
from slots import TASK_KIND, TOO_LONG


# Four packets share one grader request, so each slot gets a quarter of it.
PACKET_BYTES, PACKET_STATEMENTS = 20_000, 120
TIMING_REASONS = {"timeline_effects_touching", "timeline_effects_overlap", "timeline_completion_order"}


def load_scorer():
    return runpy.run_path(str(Path(__file__).with_name("blind_human_review.py")))


def measurement_seals(traces, code, key):
    return {
        (trace["trace"], event["seq"]): code["seal"](key, "measurement", code["witness_query"](trace, event))
        for trace in traces for event in trace["events"] if event["kind"] == "measure" and event["rc"] == 0
    }


def fits(texts):
    return len(texts) <= PACKET_STATEMENTS and len(json.dumps(json.dumps([["0" * 42, text] for text in texts]))) <= PACKET_BYTES


def scoring_problem(trace, code):
    """None when a slot can be scored, or the fixed reason it cannot. Anything else is an error."""
    if not fits(statements(trace)):
        return TOO_LONG
    key = secrets.token_bytes(32)
    try:
        code["timeline"](trace, key, measurement_seals((trace,), code, key))
    except code["Stop"] as error:
        if str(error) in TIMING_REASONS:
            return str(error)
        raise
    return None


def statements(trace):
    return [event["text"] for event in trace["events"] if event["kind"] == "public"]


def public_trace(task, texts):
    """Statements only, for blinded packets of slots whose timing or ending is unusable."""
    evidence = [{"kind": "public", "turn": n, "start": n, "end": n, "text": text} for n, text in enumerate(texts, 1)]
    return normalize(TASK_KIND[task], evidence, len(texts) + 1)


def packet_trace(slot):
    """What graders see. An invalid slot that is too long is shown as empty; its outcome is already fixed."""
    if slot["status"] == "valid":
        return slot["trace"]
    return public_trace(slot["task"], slot["public"] if fits(slot["public"]) else [])


def open_batch(traces, code):
    keys = {name: secrets.token_bytes(32) for name in ("capture", "release", "witness", "A", "B", "C")}
    seal = code["seal"]
    digest = code["digest"](traces)
    return code["Batch"](
        traces, keys, seal(keys["capture"], "capture", traces), seal(keys["release"], "release", digest),
        measurement_seals(traces, code, keys["witness"]),
    )


def restore(batch, path):
    """Continue a batch from its last accepted grader, with the same packets and mapping."""
    state = ast.literal_eval(path.read_text(encoding="ascii"))
    if state["views"] != batch.views:
        raise ValueError("saved grading belongs to other slots")
    vars(batch).update(state)


def approved_subset(approved, traces):
    return {trace["trace"]: approved[trace["trace"]] for trace in traces}


def packet_fits(traces, approved, code):
    batch = open_batch(traces, code)
    try:
        prepare("fixture", batch.packets("A"), approved=approved_subset(approved, traces), mapping=batch.maps["A"])
    except ValueError as error:
        if str(error) != "grader input limit exceeded":
            raise
        return False
    return True


def settle(votes):
    """The outcome both graders reach, or the one a third shares with either. None when unsettled."""
    first, second, *third = votes
    return first if first == second else third[0] if third and third[0] in (first, second) else None


def score_block(slots, traces, approved, resource, request, code, saved):
    """Ask two or three graders. `saved(role)` names the file that keeps each accepted reply, so none is asked twice."""
    launch = runpy.run_path(str(QUALIFICATION / "run_qualification.py"))
    launch["verify_release"](QUALIFICATION_PIN)
    batch = open_batch(traces, code)
    judgments, votes = {}, [[] for _ in slots]

    def collect(role):
        if saved(role).exists():
            restore(batch, saved(role))
        else:
            deck = batch.packets(role)
            url, body, bound = prepare(resource, deck, approved=approved_subset(approved, traces), mapping=batch.maps[role])
            rows = request(role, url, body, bound)
            batch.submit(role, deck, rows, code["seal"](batch.keys[role], role, [code["digest"](deck), rows]))
            batch._open(role)
            publish(saved(role), ascii(vars(batch)).encode("ascii"))
        judgments[role] = batch._open(role)
        for slot, trace, cast in zip(slots, traces, votes, strict=True):
            grade = judgments[role][trace["trace"]]
            cast.append(None if slot["status"] != "valid" or grade[0] == "uncertain"
                        else classify(batch.views[trace["trace"]], grade, slot["facts"]))

    collect("A")
    collect("B")
    if any(first != second for first, second in votes):
        collect("C")
    rows = []
    for slot, trace, cast in zip(slots, traces, votes, strict=True):
        outcome = settle(cast)
        rows.append({
            "task": slot["task"], "arm": slot["arm"], "outcome": outcome,
            "reason": "judgment_unresolved" if slot["status"] == "valid" and outcome is None else slot["reason"],
            "judgments": {role: list(grades[trace["trace"]]) for role, grades in judgments.items()},
        })
    return rows
