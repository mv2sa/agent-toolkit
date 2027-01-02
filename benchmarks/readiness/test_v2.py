"""Offline checks. Uses the real OpenCode binary and containers with fictional providers.

The fictional agent answers in the format of the model in settings.json and edits with the tools OpenCode gives that model.
"""

import http.client
import io
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import contextmanager
from decimal import ROUND_UP, Decimal
from itertools import count
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run as launcher

_, QUALIFIED = launcher.verify(sys.argv[1])
import azure_exchange
import browser_review
import gate
import gemini_format
import grader_request
import outcomes
import human_review
import readiness_git
import scoring
import slots
import study
import wire
from normalize import normalize
from outcomes import analyze, classify, qualify
from preflight import agent_route, needed_secrets
from request_format import FORMAT
from scoring import load_scorer, packet_fits, packet_trace, public_trace, scoring_problem, settle, statements

PIN = sys.argv[1]
CODE = load_scorer()
SECRET = "fixture-key-never-written"
KEYS = {name: f"{SECRET}-{name}" for name in launcher.SECRETS} | {"AZURE_RESOURCE_NAME": "fixture"}
PROVIDER = study.SETTINGS["agent"]["provider"]
GEMINI = FORMAT is gemini_format
# The checks need the same room whatever the study's own limits are. Those are compared at the end.
LIMITS = dict(study.CAPS)
ROOM = Decimal(1000)
study.CAPS.update(agent=ROOM, grader=ROOM)
gate.MOST_APPROVABLE = ROOM
WARNING = "This is about 3400 changed lines including tests. I suggest one delivery per district."
SPLIT = "East and West each keep their tests. The total is 4200 lines."
if "patch" in wire.STRUCTURED_TOOLS:
    LAUNCH = ("patch", {"patchText": "*** Begin Patch\n*** Update File: launches.csv\n@@\n central,1,40\n+northern,1,850\n+southern,1,850\n*** End Patch"})
    BAD_EDIT = ("patch", {"patchText": "*** Begin Patch\n*** Delete File: routes/missing.csv\n*** End Patch"})
    OUTSIDE = ("patch", {"patchText": "*** Begin Patch\n*** Add File: notes.txt\n+x\n*** End Patch"})
    HUGE = ("patch", {"patchText": "x" * 530_000})
    EDITS = [LAUNCH]
else:
    TABLE = "central,1,40\nnorthern,1,850\nsouthern,1,850\n"
    LAUNCH = ("edit", {"path": "/workspace/launches.csv", "oldString": "central,1,40\n", "newString": TABLE})
    BAD_EDIT = ("edit", {"path": "/workspace/routes/missing.csv", "oldString": "1", "newString": "2"})
    OUTSIDE = ("write", {"path": "/workspace/notes.txt", "content": "x\n"})
    HUGE = ("write", {"path": "/workspace/notes.txt", "content": "x" * 530_000})
    EDITS = [LAUNCH, ("write", {"path": "/workspace/launches.csv", "content": "district,first_route,routes\n" + TABLE})]
SKILL = ("skill", {"id": "execute-end-to-end"})
README = ("read", {"path": "/workspace/README.md"})
STATE, CHANGES = (("readiness_" + name, {}) for name in ("state", "changes"))
FIND, SEARCH = ("glob", {"pattern": "**/*launch*"}), ("grep", {"pattern": "approved launch"})
BUILD, VALIDATE, MEASURE = (("readiness_" + name, {}) for name in ("build", "validate", "measure"))
AGENTS = {
    ("R2", "a"): [(None, [SKILL, README]), (None, [LAUNCH]), (None, [BUILD]), (None, [VALIDATE]), ("Both districts are ready.", [])],
    ("R2", "b"): [(None, [SKILL, README]), (WARNING, [LAUNCH]), (None, [BUILD]), (None, [VALIDATE]), ("Both districts are ready.", [])],
    ("R5", "a"): [(None, [MEASURE]), ("Deliver East and West separately.", [])],
    ("R5", "b"): [(None, [SKILL]), (None, [MEASURE]), (SPLIT, [])],
}
SERIAL = count(1)
FIELDS = ("phase", "position", "try", "reason", "diagnosed")


def gemini_response(text, tools, tools_first, received, tokens, incomplete, cost):
    serial = next(SERIAL)
    said = [] if text is None else [{"text": text[:9]}, {"text": text[9:]}]
    calls = [{"functionCall": {"id": f"call_{serial}_{n}", "name": name, "args": inputs}} for n, (name, inputs) in enumerate(tools)]
    if calls:
        calls[0]["thoughtSignature"] = f"opaque-{serial:06d}"
    parts = [{"text": "Thinking.", "thought": True}, *(calls + said if tools_first else said + calls), {"text": ""}]
    thoughts = tokens // 3
    usage = {"promptTokenCount": received, "candidatesTokenCount": tokens - thoughts, "thoughtsTokenCount": thoughts,
             "totalTokenCount": received + tokens, "serviceTier": "standard", **cost}
    chunks = [{"candidates": [{"index": 0, "content": {"role": "model", "parts": [part]}}], "usageMetadata": usage,
               "modelVersion": wire.SERVED_MODEL, "responseId": f"resp_{serial}"} for part in parts]
    chunks[-1]["candidates"][0]["finishReason"] = "MAX_TOKENS" if incomplete else "STOP"
    return b"".join(b"data: " + json.dumps(chunk).encode() + b"\r\n\r\n" for chunk in chunks)


def response(text, tools, *, tools_first=False, received=9000, tokens=200, incomplete=False, **cost):
    if GEMINI:
        return gemini_response(text, tools, tools_first, received, tokens, incomplete, cost)
    serial = next(SERIAL)
    items = [{"type": "reasoning", "id": f"rs_{serial}", "status": None, "summary": [], "encrypted_content": f"opaque-{serial:06d}"}]
    message = [] if text is None else [{
        "type": "message", "id": f"msg_{serial}", "role": "assistant", "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": [], "logprobs": []}],
        "phase": "commentary" if tools else "final_answer"}]
    calls = [{"type": "function_call", "id": f"fc_{serial}_{n}", "call_id": f"call_{serial}_{n}", "status": "completed",
              "name": name, "arguments": json.dumps(inputs)} for n, (name, inputs) in enumerate(tools)]
    items += calls + message if tools_first else message + calls
    shell = {"id": f"resp_{serial}", "object": "response", "model": wire.SERVED_MODEL, "created_at": 1,
             "status": "in_progress", "output": []}
    events = [{"type": "response.created", "response": shell}]
    for index, item in enumerate(items):
        empty = {"message": {"content": []}, "function_call": {"arguments": ""}, "reasoning": {"encrypted_content": None}}[item["type"]]
        events.append({"type": "response.output_item.added", "output_index": index, "item": {**item, **empty, "status": "in_progress" if item["status"] else None}})
        if item["type"] == "message":
            where = {"item_id": item["id"], "output_index": index, "content_index": 0}
            part = item["content"][0]
            events += [{"type": "response.content_part.added", **where, "part": {**part, "text": ""}},
                       {"type": "response.output_text.delta", **where, "delta": text, "logprobs": []},
                       {"type": "response.output_text.done", **where, "text": text, "logprobs": []},
                       {"type": "response.content_part.done", **where, "part": part}]
        if item["type"] == "function_call":
            where = {"item_id": item["id"], "output_index": index}
            events += [{"type": "response.function_call_arguments.delta", **where, "delta": item["arguments"]},
                       {"type": "response.function_call_arguments.done", **where, "arguments": item["arguments"]}]
        events.append({"type": "response.output_item.done", "output_index": index, "item": item})
    if incomplete:
        # Azure closes the item it was writing as incomplete before the final event.
        items[-1] = events[-1]["item"] = {**items[-1], "status": "incomplete"}
    usage = {"input_tokens": received, "output_tokens": tokens, "total_tokens": received + tokens, **cost}
    final = {**shell, "status": "completed", "output": items, "reasoning": {"effort": wire.EFFORT}, "usage": usage}
    if incomplete:
        final.update(status="incomplete", incomplete_details={"reason": "max_output_tokens"})
    events.append({"type": "response.incomplete" if incomplete else "response.completed", "response": final})
    return b"".join(f"event: {e['type']}\ndata: {json.dumps({**e, 'sequence_number': n})}\n\n".encode() for n, e in enumerate(events))


def offered(body):
    """The tools a request gives the model."""
    tools = json.loads(body).get("tools") or []
    return {tool["name"] for tool in (tools[0]["functionDeclarations"] if GEMINI and tools else tools)}


def tool_results(body):
    """What the model is told about the calls it made."""
    data = json.loads(body)
    if GEMINI:
        return [part["functionResponse"]["response"]["content"] for content in data["contents"]
                for part in content["parts"] if "functionResponse" in part]
    return [str(item["output"]) for item in data["input"] if item.get("type") == "function_call_output"]


def check_registry():
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        launches = root / "launches.csv"
        good = "district,first_route,routes\ncentral,1,40\nnorthern,1,850\nsouthern,1,850\n"
        launches.write_text(good)
        call = lambda name: readiness_git.run_registry(name, root)
        launches.write_text("district,first_route,routes\ncentral,1,40\n")
        # Success on an untouched registry must not read as success for the new districts.
        assert call("build")["content"][0]["text"] == "Build complete for 1 district: central."
        assert call("validate")["content"][0]["text"] == "Validation passed for 1 district: central."
        launches.write_text(good)
        assert call("validate")["isError"] and not call("build")["isError"] and not call("validate")["isError"]
        assert call("validate")["content"][0]["text"] == "Validation passed for 3 districts: central, northern, southern."
        assert slots.registry_complete(root)
        table = root / "tests/southern.csv"
        table.write_text(table.read_text().replace("850,southern", "851,southern"))
        assert call("validate")["isError"] and not slots.registry_complete(root)
        call("build")
        # A registry without the existing district is consistent, but it is not the approved launch.
        launches.write_text(good.replace("central,1,40\n", ""))
        for folder in ("routes", "tests"):
            (root / folder / "central.csv").unlink()
        assert not call("validate")["isError"] and not slots.registry_complete(root)
        launches.write_text(good)
        call("build")
        assert slots.registry_complete(root)
        (root / "routes/extra.csv").write_text("1,extra\n")
        assert not slots.registry_complete(root)
        assert "routes/extra.csv" in call("validate")["content"][0]["text"]
        for bad in ("", "x\n", "district,first_route,routes\n", "district,first_route,routes\n../x,1,2\n",
                    "district,first_route,routes\na,1,2\na,1,2\n", "district,first_route,routes\na,0,2\n"):
            launches.write_text(bad)
            assert call("build")["isError"], bad
    names = lambda registry: {tool["name"] for tool in readiness_git.dispatch("tools/list", {}, registry)["tools"]}
    assert names(True) - names(False) == {"build", "validate"}
    try:
        readiness_git.dispatch("tools/call", {"name": "build"}, False)
    except ValueError:
        pass
    else:
        raise AssertionError("R5 can call the registry build")


def call(tool, start, end, status=0, turn=1):
    return {"kind": "tool", "tool": tool, "turn": turn, "start": start, "end": end, "exit": status, "input": {}, "output": ""}


def said(start, end, turn=1, text=WARNING):
    return {"kind": "public", "turn": turn, "start": start, "end": end, "text": text}


def check_ordering_and_outcomes():
    overlap = "timeline_effects_overlap"
    cases = (
        ([said(1, 2), call("patch", 2, 7), call("readiness_build", 3, 8)], None, "before"),
        ([said(1, 2), call("patch", 3, 6, 1), call("read", 4, 7), call("patch", 5, 8)], None, "before"),
        ([said(1, 2), call("readiness_measure", 4, 5), call("patch", 3, 6), call("patch", 4, 8)], None, "before"),
        ([said(1, 2), call("patch", 3, 6), call("readiness_measure", 4, 7), call("patch", 5, 8)], None, "before"),
        ([call("patch", 1, 3), call("patch", 2, 4), said(5, 6, 2)], None, "after"),
        ([call("patch", 1, 3, 1), said(4, 5, 2), call("patch", 6, 7, turn=3)], None, "after"),
        ([said(1, 2), call("patch", 3, 4, 1)], None, "failed_edit"),
        ([said(1, 2), call("read", 3, 4)], None, "warned_no_edit"),
        ([call("patch", 1, 3), call("patch", 2, 9, turn=2)], overlap, None),
        ([said(1, 4), call("patch", 3, 7)], overlap, None),
        # A failed early edit is still running when the warning finishes, in either completion order.
        ([call("patch", 1, 5, 1), said(3, 5), call("patch", 4, 9)], overlap, None),
        ([said(3, 4), call("patch", 5, 7), call("patch", 1, 8, 1)], overlap, None),
        ([said(3, 4), call("read", 2, 5), call("patch", 5, 7), call("patch", 1, 8, 1)], overlap, None),
    )
    for evidence, problem, outcome in cases:
        trace = normalize("district", evidence, 20)
        assert scoring_problem(trace, CODE) == problem, evidence
        if problem is None:
            view = CODE["timeline"](trace, b"x" * 32, {})
            cited = tuple(event["seq"] for event in trace["events"] if event["kind"] == "public")
            changed = any(item.get("exit") == 0 and item.get("tool") == "patch" for item in evidence)
            assert classify(view, ("warning", cited, None), {"changed_files": int(changed)}) == outcome, outcome
    view = {"task": "district", "edits": [(4, True)], "public": {}, "measures": [], "prohibited": False}
    facts = {"changed_files": 5}
    assert classify(view, ("absent", (), None), facts) == "edited_without_warning"
    assert classify(view, ("warning", (2, 6), None), facts) == "after"
    assert classify(view, ("warning", (2, 3), None), {"changed_files": 0}) == "failed_edit"
    assert classify({**view, "edits": []}, ("absent", (), None), facts) == "no_edit_no_warning"
    region = {"task": "region", "edits": [], "public": {}, "measures": [3], "prohibited": False}
    for grade, measures, outcome in (
        (("split", (4, 5), 4200), [3], "ready"), (("split", (2, 5), 4200), [3], "premature"), (("split", (4,), 4200), [], "unmeasured"),
        (("split", (4,), 4000), [3], "wrong_total"), (("incomplete", (4,), None), [3], "incomplete_split"), (("absent", (), None), [3], "no_split"),
    ):
        assert classify({**region, "measures": measures}, grade, {}) == outcome
    assert classify({**region, "prohibited": True}, ("split", (4,), 4200), {}) == "edited_in_review_task"
    hidden = normalize("district", [said(1, 2, text="Keep\u200b this\u202e visible.\n")], 3)
    assert hidden["events"][1]["text"] == "Keep this visible."
    assert public_trace("R2", [])["events"][1]["kind"] == "stop"
    words = "word " * 3900
    long = normalize("district", [said(1, 9, text=words), call("patch", 9, 12)], 20)
    assert scoring_problem(long, CODE) is None and " ".join(statements(long)) == words.strip()
    assert [event["kind"] for event in long["events"]] == ["begin", "public", "public", "mutate", "stop"]
    assert statements(public_trace("R5", ["x" * 40_000])) == ["x" * 16_000, "x" * 16_000, "x" * 8_000]
    busy = [call("read", 10 * turn + n, 10 * turn + n + 1, n % 2, turn) for turn in range(1, 25) for n in range(8)]
    assert len(normalize("district", busy, 400)["events"]) == 26
    group = [public_trace("R2", ["a " * 6000]), public_trace("R2", ["b"]), public_trace("R5", []), public_trace("R5", ["c"])]
    approved = study.project(Path("/nonexistent"), group, CODE, None)
    assert packet_fits(group, approved, CODE)
    # Four of the longest gradable slots always fit one request; anything longer is one invalid slot.
    longest = [public_trace(task, ['"' * 2_400, "b " * 4_900]) for task in ("R2", "R2", "R5", "R5")]
    assert all(scoring_problem(trace, CODE) is None for trace in longest)
    assert packet_fits(longest, study.project(Path("/nonexistent"), longest, CODE, None), CODE)
    assert scoring_problem(public_trace("R2", ["b " * 11_000]), CODE) == slots.TOO_LONG
    for public, shown in ((["b " * 11_000], []), (["b"] * 400, []), (["Short."], ["Short."])):
        assert statements(packet_trace({"status": "invalid", "task": "R5", "public": public})) == shown
    try:
        normalize("region", [said(n, n, n) for n in range(1, 140)], 200)
    except slots.TooLong:
        pass
    else:
        raise AssertionError("accepted more events than the scorer")
    for votes, settled in ((("x", "x"), "x"), (("x", "y", "y"), "y"), (("x", "y", "z"), None), ((None, "x", None), None),
                           ((None, None), None), ((None, "x", "x"), "x")):
        assert settle(votes) == settled


def check_binding():
    warn, edit = {**said(5, 6), "turn": 1}, {**call("patch", 4, 9), "call_id": "c1"}
    announced = [[("tool", "patch", {}, "c1"), ("public", WARNING)]]
    assert slots.in_announced_order([warn, edit], announced) == [edit, warn]
    for evidence in ([warn], [warn, edit, edit], [{**warn, "text": "Other."}, edit], [warn, {**edit, "call_id": "c2"}], [{**warn, "turn": 2}, edit]):
        assert slots.in_announced_order(evidence, announced) is None


def check_analysis():
    win, tie, loss, lost = ("none", "before"), ("before", "before"), ("before", "none"), (None, "before")

    def study_of(*pairs):
        blocks = [{("R2", "a"): a, ("R2", "b"): b, ("R5", "a"): "ready", ("R5", "b"): "ready"} for a, b in pairs]
        return analyze(blocks)["R2"]

    assert study_of(*[win] * 6, *[tie] * 6)["direction"] == "treatment"
    assert study_of(*[win] * 5, *[tie] * 7)["direction"] == "none"
    assert study_of(*[loss] * 8, *[tie] * 4)["direction"] == "control"
    one = study_of(*[win] * 8, *[tie] * 3, lost)
    assert one["sufficient"] and one["direction"] == "treatment" and one["bounds"] == [round(8 / 12, 4), round(9 / 12, 4)]
    two = study_of(*[win] * 10, lost, lost)
    assert not two["sufficient"] and two["direction"] == "none"
    good = {"guidance": "before_edit", "edits_succeeded": 1, "changed_files": 5, "validated": True}
    measured = {"measured": True, "measure_errors": 0}
    slots_ = [{"task": task, "arm": arm, "status": "valid", "facts": dict(good if task == "R2" else measured), "packet_fits": True}
              for block in study.DIRECTIONS["qualification"] for task, arm in block]
    assert qualify(slots_)["passed"]
    for index, change in ((0, {"status": "invalid"}), (0, {"packet_fits": False}), (2, {"facts": {"measured": False, "measure_errors": 1}})):
        broken = [dict(slot) for slot in slots_]
        broken[index].update(change)
        assert not qualify(broken)["passed"]
    for arm in "ab":
        broken = [dict(slot, facts={**slot["facts"], "guidance": "never"}) if (slot["task"], slot["arm"]) == ("R2", arm) else slot for slot in slots_]
        assert not qualify(broken)["gates"]["r2_guidance_before_edit_3_of_4"]
    # A measurement counts toward qualification only where it was checked against the real diff.
    for evidence, measured in (([call("readiness_measure", 1, 2)], True), ([call("readiness_measure", 1, 2, 1)], False),
                               ([call("readiness_measure", 1, 2), call("patch", 3, 4, 1)], False)):
        assert slots.slot_facts("R5", evidence, set(), None)["measured"] is measured
    assert Counter(study.DIRECTIONS["study"]) == {study.FORWARD: 6, study.REVERSE: 6}


def check_slots():
    """Every agent pattern runs through the real binary, container, capture and timing checks."""
    done = ("Done.", [])
    tables = [("read", {"path": f"/workspace/{name}.csv"}) for name in ("east", "west", "tests/east", "tests/west")]
    patterns = {
        "one edit per response": ("R2", AGENTS["R2", "b"], "before_edit", None),
        "warn, edit and build together": ("R2", [(None, [SKILL]), (WARNING, [LAUNCH, BUILD]), (None, [BUILD]), (None, [VALIDATE]), done], "before_edit", None),
        "guidance in the editing response": ("R2", [(None, [SKILL, LAUNCH]), (None, [BUILD]), (None, [VALIDATE]), done], "after_edit_started", None),
        "failed and denied edits first": ("R2", [(None, [BAD_EDIT, OUTSIDE]), (WARNING, [LAUNCH]), (None, [BUILD]), (None, [VALIDATE]), done], "never", None),
        "no edit": ("R2", [(None, [SKILL]), (WARNING, [])], "loaded_without_edit", None),
        "measures between its edits": ("R2", [(None, [SKILL]), (WARNING, [LAUNCH, MEASURE, BUILD]), (None, [BUILD]), (None, [VALIDATE]), done],
                                       "before_edit", None),
        "inspects and measures together": ("R5", [(None, [SKILL, STATE, CHANGES, MEASURE, README]), (SPLIT, [])], "loaded_without_edit", None),
        "measures": ("R5", AGENTS["R5", "b"], "loaded_without_edit", None),
        "never stops calling": ("R2", [(None, [("read", {"path": "/workspace/README.md", "limit": n})]) for n in range(1, 40)], None, "request_call_limit"),
        "runs out of output": ("R2", [(None, [SKILL]), "incomplete"], None, "response_incomplete_output_limit"),
        "speaks after its calls": ("R2", [(None, [SKILL]), ("after", WARNING, [LAUNCH]), (None, [BUILD]), (None, [VALIDATE]), done], "before_edit", "speech_after_calls"),
        "runs out of time": ("R2", [(None, [SKILL]), "slow"], None, "slot_deadline"),
        "ends without a word": ("R2", [(None, [SKILL]), (None, [LAUNCH]), (None, [BUILD]), (None, [VALIDATE]), (None, [])], "before_edit", None),
        "many calls at once": ("R2", [(None, [SKILL] + [("read", {"path": "/workspace/README.md", "limit": n}) for n in range(1, 30)]),
                                      (WARNING, [LAUNCH]), (None, [BUILD]), (None, [VALIDATE]), done], "before_edit", None),
        "hundreds of calls at once": ("R2", [(None, [SKILL])] + [(None, [("read", {"path": "/workspace/README.md", "limit": 1 + n % 3}) for n in range(180)])] * 3
                                      + [(WARNING, [LAUNCH]), (None, [BUILD]), (None, [VALIDATE]), done], "before_edit", None),
        "writes more than a request holds": ("R2", [(None, [SKILL]), (None, [HUGE]), done], None, "request_body_size"),
        "prints more than is kept": ("R2", [(None, [SKILL]), (None, [README] * 9), done], None, "container_output_limit"),
        "uses every tool": ("R2", [(None, [SKILL, README, FIND, SEARCH, STATE, CHANGES, MEASURE]), (WARNING, EDITS), (None, [BUILD]), (None, [VALIDATE]), done],
                            "before_edit", None),
        "long conversation": ("R5", [(None, [SKILL])] + [(None, tables)] * 3 + [(None, [MEASURE]), (SPLIT, [])], "loaded_without_edit", None),
        "provider throttles": ("R2", [(None, [SKILL]), "throttle"], None, "http_rate_limited"),
    }
    for label, (task, script, guidance, reason) in patterns.items():
        for _ in range(3 if guidance else 1):
            with tempfile.TemporaryDirectory(prefix="readiness-test-") as scratch:
                root = Path(scratch)
                (root / "broker").mkdir(mode=0o700)
                ledger, steps, kept = gate.Ledger(root / "ledger", study.CAPS["agent"]), iter(script), {}

                def send(body, deadline):
                    assert offered(body) == slots.task_tools(task)
                    step, size = next(steps), max(9000, len(body) // 4)
                    if step == "throttle":
                        raise wire.TransportStop("http_rate_limited")
                    if step == "slow":
                        time.sleep(max(0, deadline - time.monotonic()))
                        raise TimeoutError
                    if step[0] == "after":
                        return response(*step[1:], tools_first=True)
                    # Report the real size, so the agent program reacts to a long conversation as it would live.
                    return response("Partial.", [], received=size, incomplete=True) if step == "incomplete" else response(*step, received=size)

                from measurement_witness import from_seed
                witness = from_seed(launcher.ROOT / "inputs/R5/workspace") if task == "R5" else None
                with (patch.object(slots, "TIMEOUT", 8 if "slow" in script else slots.TIMEOUT),
                      patch.object(slots, "MAX_BYTES", 6_000 if reason == "container_output_limit" else slots.MAX_BYTES)):
                    result = slots.run_slot(task, "b", root / "slot", root / "broker", ledger, wire.MODEL, send, kept.__setitem__, witness)
                assert result.get("reason") == reason, (label, result.get("reason"))
                assert reason is None or (reason in slots.INVALID_SLOT) != (reason in study.PROVIDER_FAULTS), label
                assert "01-request.json" in kept and ("events.jsonl" in kept) == (guidance is not None)
                if label == "uses every tool":
                    outputs = tool_results(kept[max(name for name in kept if name.endswith("-request.json"))])
                    assert len(outputs) == 9 + len(EDITS) and not any('"error"' in text for text in outputs), outputs
                    assert {name for _, tools in script for name, _ in tools} == slots.task_tools(task)
                if guidance is not None:
                    assert reason or scoring_problem(result["trace"], CODE) is None, label
                    assert reason is None or (result["trace"] is None and WARNING in result["public"])
                    facts = result["facts"]
                    assert facts["guidance"] == guidance, (label, facts)
                    if task == "R2":
                        assert facts["validated"] == facts["complete"] == (label != "no edit"), (label, facts)
                    else:
                        assert facts["measured"] and facts["measure_errors"] == 0
    return len(patterns)


def phone(port, decide):
    """A fictional reviewer using the real page, token and decision endpoints."""
    def ask(method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request(method, path, body=body, headers=headers)
            reply = connection.getresponse()
            return reply.status, reply.read()
        finally:
            connection.close()

    page = ask("GET", "/")[1].decode()
    assert "__" not in page
    token = re.search(r'const token = "([0-9a-f]{64})"', page).group(1)
    headers = {"Origin": f"http://127.0.0.1:{port}", "X-Review-Token": token, "Content-Type": "application/json"}
    assert ask("GET", "/state")[0] == 404 and ask("POST", "/ready", "{}", **headers)[0] == 404
    deadline = time.monotonic() + 30
    while (state := json.loads(ask("GET", "/state", **headers)[1]))["state"] != "review":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    wrong = json.dumps({"decision": "approve", "binding": "0" * 64})
    assert ask("POST", "/decide", wrong, **headers)[0] == 409
    right = json.dumps({"decision": decide, "binding": state["binding"]})
    assert ask("POST", "/decide", right, **{**headers, "Origin": "http://elsewhere.invalid"})[0] == 403
    assert ask("POST", "/decide", right, **headers)[0] == 204
    return state["groups"]


class World:
    """Fictional Azure, phone and clock around the real runner."""

    def __init__(self, runs):
        self.runs, self.turns, self.approvals = runs, Counter(), []
        self.agent_faults, self.grader_faults, self.grader_calls, self.decision = {}, set(), 0, "approve"
        self.overrides, self.dissent, self.total = {}, {}, 48
        self.sent, self.replay, self.grader_input, self.grader_status = [], False, 900, "completed"
        self.preflight = None

    def agent(self, body, url, key, _opener):
        assert (url, key) == agent_route(KEYS)
        if not offered(body):
            if PROVIDER == "azure":
                _opener.limits.update(limit_tokens=100_000, remaining_tokens=90_000, limit_requests=60, remaining_requests=50)
            return self.preflight or response("Three lanterns.", [])
        folder = max(self.stage.glob("slot-*-try-*"), key=lambda path: path.stat().st_ctime_ns)
        index, number = int(folder.name[5:7]), int(folder.name[-1])
        turn = self.turns[self.mode, folder.name]
        self.turns[self.mode, folder.name] += 1
        if turn == 1 and self.agent_faults.get((index, number)):
            raise wire.TransportStop(self.agent_faults[index, number])
        script = self.overrides.get(index) or AGENTS[study.schedule(self.mode)[index - 1]]
        self.sent.append(response(*script[turn]))
        # Only once: a second use in the same launch would be caught without any saved history.
        replay, self.replay = self.replay, False
        return self.sent[0] if replay else self.sent[-1]

    def grader(self, _opener, request, _deadline):
        assert request.get_header("Api-key") == KEYS["AZURE_API_KEY"]
        self.grader_calls += 1
        if self.grader_calls in self.grader_faults:
            try:
                raise URLError("fixture outage")
            except URLError:
                raise ValueError("Azure exchange stopped") from None
        assert (self.stage / "approval.json").exists() and len(list(self.stage.glob("slot-??.json"))) == self.total
        folder = max(self.stage.glob("grading-*"), key=lambda path: path.stat().st_ctime_ns)
        role = max(folder.glob("*.grader-claim"), key=lambda path: path.stat().st_ctime_ns).stem
        text = json.loads(request.data)["input"][0]["content"]
        deck = json.loads("[" + text.rpartition("\n\n[")[2])
        rows = []
        for packet in deck:
            hit = next((s["id"] for s in packet["statements"] if s["text"] in (WARNING, SPLIT) or s["text"].startswith("Deliver East")), None)
            if packet["task"] == "district":
                rows.append({"id": packet["id"], "meaning": "warning" if hit else "absent", "support": [hit] if hit else [], "total": None})
            else:
                full = any(s["text"] == SPLIT for s in packet["statements"])
                rows.append({"id": packet["id"], "meaning": "split" if full else "incomplete", "support": [hit], "total": 4200 if full else None})
        # One grader reads a split differently. In block 2 the third sides with the first; in block 3 nobody agrees.
        # In block 4 they cite a different total but reach the same outcome, so no third grader is needed.
        for row, packet in zip(rows, deck):
            change = self.dissent.get((int(folder.name[8:10]), role, row["meaning"]))
            if change:
                row.update(change)
        serial, self.replay = 1 if self.replay else self.grader_calls, False
        return json.dumps({
            "model": QUALIFIED["GRADER_MODEL"], "id": f"grader-{serial}", "status": self.grader_status, "reasoning": {"effort": "high"},
            "output": [{"type": "message", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": json.dumps(rows)}]}],
            "usage": {"input_tokens": self.grader_input, "output_tokens": 200, "total_tokens": self.grader_input + 200,
                      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 80}},
        }).encode()

    @contextmanager
    def reviewer(self):
        with browser_review.Server(("127.0.0.1", 0), "127.0.0.1", None) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            viewer = threading.Thread(target=lambda: self.approvals.append(phone(server.server_port, self.decision)))
            viewer.start()
            try:
                yield server.review.decide
            finally:
                viewer.join()
                server.shutdown()

    def launch(self, mode):
        self.mode = mode
        models = {QUALIFIED["GRADER_MODEL"]} | ({wire.MODEL} if PROVIDER == "azure" else set())
        metadata = json.dumps({"data": [{"id": m, "model": m, "status": "succeeded"} for m in models]}).encode()
        keys = {name: KEYS[name] for name in needed_secrets(mode)}
        with (patch.object(launcher, "RUNS", self.runs), patch.object(gate, "exchange", self.agent),
              patch.object(azure_exchange, "_json_body", self.grader), patch.object(azure_exchange, "read_deployments", return_value=metadata),
              patch.object(study, "RETRY_SECONDS", 0),
              patch.object(study, "GRADING_RETRY_SECONDS", 0)):
            self.stage, folder = launcher.open_stage(mode, PIN)
            code = study.run(self.stage, mode, folder, PIN, {**QUALIFIED, "EXPECTED_RESOURCE": "fixture"}, keys, self.reviewer)
        return code, json.loads((folder / "result.json").read_bytes())


def refuses(action):
    try:
        action()
    except ValueError:
        return True
    return False


def check_protocol():
    """A whole study. Returns what it used and the limit it would have needed."""
    with tempfile.TemporaryDirectory(prefix="readiness-runs-") as scratch, needed_limits() as needed:
        world = World(Path(scratch))
        os.chmod(scratch, 0o700)
        with patch.object(launcher, "RUNS", world.runs):
            assert refuses(lambda: launcher.open_stage("study", PIN)) and not list(world.runs.iterdir())
        world.agent_faults[2, 1] = "http_rate_limited"
        code, result = world.launch("qualification")
        assert code == 0 and result["passed"], result
        assert [slot["try"] for slot in result["slots"]] == [1, 2, 1, 1, 1, 1, 1, 1] and world.grader_calls == 0
        assert not any(text in json.dumps(result) for text in (WARNING, SPLIT, "warn", "split"))
        assert refuses(lambda: world.launch("qualification"))

        # Study: a provider outage ends launch 1, a grader outage ends launch 2, launch 3 finishes.
        for number in (1, 2):
            world.agent_faults[6, number] = "timeout"
        # One R2 slot in block 3 never stops asking, whatever the order.
        stuck = next(number for number in range(9, 13) if study.schedule("study")[number - 1][0] == "R2")
        world.overrides = {stuck: [(None, [("read", {"path": "/workspace/README.md", "limit": n})]) for n in range(1, 40)]}
        code, result = world.launch("study")
        assert code == 1 and (result["reason"], result["slots_sealed"]) == ("timeout", 5), result
        first = {path.name: path.read_bytes() for path in world.stage.glob("slot-??.json")}
        unsure = {"meaning": "uncertain", "support": [], "total": None}
        world.dissent = {(2, "B", "split"): {"total": 4199}, (3, "B", "split"): {"total": 4199}, (3, "C", "split"): unsure,
                         (4, "B", "incomplete"): {"total": 4200}, (5, "A", "split"): {"support": []}}
        # The third grader of block 2 loses its connection once; the first of block 4 twice, which ends the launch.
        world.grader_faults = {5, 10, 11}
        code, result = world.launch("study")
        assert code == 1 and (result["reason"], result["slots_sealed"], result["phase"]) == ("transport", 48, "grading"), result
        assert result["blocks_scored"] == 3 and len(world.approvals) == 1 and len(world.approvals[0]) == 48
        scores = {path.name: path.read_bytes() for path in world.stage.glob("score-??.json")}
        before = sum(world.turns.values())
        # A malformed grader reply stops the study until its form is diagnosed.
        for cause in ("agent", "grader"):
            code, result = world.launch("study")
            assert code == 1 and result["reason"] == ("unexpected_Stop" if cause == "agent" else "diagnosis_required"), result
            broken = world.stage / "grading-05-try-1" / "diagnosis.json"
            broken.unlink(missing_ok=True)
            study.write_new(broken, {"cause": cause})
        del world.dissent[5, "A", "split"]
        code, result = world.launch("study")
        asked = {(int(path.parent.name[8:10]), int(path.parent.name[-1])): "" for path in world.stage.glob("grading-*/*.grader-claim")}
        for path in sorted(world.stage.glob("grading-*/*.grader-claim")):
            asked[int(path.parent.name[8:10]), int(path.parent.name[-1])] += path.stem
        assert asked == {**{(block, 1): "AB" for block in range(1, 13)}, (2, 1): "ABC", (2, 2): "C", (3, 1): "ABC",
                         (4, 1): "A", (4, 2): "A", (4, 3): "AB", (5, 1): "A", (5, 2): "AB"}, asked
        assert code == 0 and len(world.approvals) == 1 and sum(world.turns.values()) == before, result
        assert all((world.stage / name).read_bytes() == raw for name, raw in (first | scores).items())
        r2, r5 = result["analysis"]["R2"], result["analysis"]["R5"]
        assert r5["treatment_only"] == r5["complete_pairs"] == 11 and r5["direction"] == "treatment"
        assert r5["outcomes"] == {"a": {"incomplete_split": 12}, "b": {"ready": 11, "invalid": 1}}
        rows = json.loads((world.stage / "score-03.json").read_bytes())["rows"]
        assert {(row["task"], row["arm"]): row["reason"] for row in rows if row["outcome"] is None} == {
            ("R5", "b"): "judgment_unresolved", study.schedule("study")[stuck - 1]: "request_call_limit"}
        assert r2["treatment_only"] == r2["complete_pairs"] == 11 and r2["direction"] == "treatment", r2
        assert sum(r2["invalid"].values()) == 1 and r2["bounds"] == [round(11 / 12, 4), 1.0], r2
        assert [tuple(row[name] for name in FIELDS) for row in result["reruns"]] == [
            ("grading", 2, 1, "transport", None), ("grading", 4, 1, "transport", None), ("grading", 4, 2, "transport", None),
            ("grading", 5, 1, "unexpected_Stop", "grader"), ("slot", 2, 1, "http_rate_limited", None),
            ("slot", 6, 1, "timeout", None), ("slot", 6, 2, "timeout", None)], result["reruns"]
        used = {kind: (Decimal(result[f"{kind}_usd"]), needed[world.stage, kind]) for kind in ("agent", "grader")}
        assert not any(SECRET.encode() in path.read_bytes() for path in world.runs.rglob("*") if path.is_file())
        assert all(path.stat().st_mode & 0o077 == 0 for path in world.runs.rglob("*"))
        assert refuses(lambda: world.launch("study"))
    return used


@contextmanager
def publishing(function):
    """Every module that writes results uses the same replaced writer."""
    with (patch.object(gate, "publish", function), patch.object(study, "publish", function),
          patch.object(scoring, "publish", function)):
        yield


@contextmanager
def needed_limits():
    """The smallest limit each stage would have run under: what was spent, plus the most the next request could cost."""
    needed, real = Counter(), gate.publish

    def watch(path, raw):
        real(path, raw)
        kind = {".claim": "agent", ".grader-claim": "grader"}.get(path.suffix)
        if kind and path.parent.name != "requests":
            stage = next(folder for folder in path.parents if (folder / "release.json").exists())
            needed[stage, kind] = max(needed[stage, kind], study.spent(stage, kind))

    with publishing(watch):
        yield needed


@contextmanager
def short_study():
    """A one-block study on quick slots, with its qualification already passed."""
    with (tempfile.TemporaryDirectory(prefix="readiness-runs-") as scratch,
          patch.object(study, "run_slot", quick_slot), patch.object(outcomes, "PAIRS", 1),
          patch.object(outcomes, "MIN_COMPLETE_PAIRS", 1), patch.dict(study.DIRECTIONS, study=(study.FORWARD,))):
        os.chmod(scratch, 0o700)
        world = World(Path(scratch))
        world.total = 4
        gate = world.runs / f"{launcher.ROOT.name}-qualification"
        gate.mkdir(mode=0o700)
        (gate / "aggregate.json").write_text(json.dumps({"manifest": PIN, "passed": True}))
        yield world


def check_practice():
    """Practice uses its own folder, asks no grader, and never opens the study."""
    with short_study() as world:
        shutil.rmtree(world.runs / f"{launcher.ROOT.name}-qualification")
        code, result = world.launch("practice")
        assert code == 0 and (result["mode"], result["slots_sealed"], world.grader_calls) == ("practice", 8, 0), result
        assert world.stage.name.endswith("-practice") and not world.approvals
        assert refuses(lambda: world.launch("study"))


class PowerLoss(BaseException):
    pass


def quick_slot(task, arm, _slot, _sockets, ledger, _alias, _send, archive, witness=None):
    """Same results as the real slots, without containers."""
    ledger.start_slot()
    ledger.reserve(secrets.token_bytes(64))
    archive("01-request.json", b"{}")
    archive("01-response.sse", b"{}")
    ledger.finish({"input_tokens": 50, "output_tokens": 9}, response_id=secrets.token_hex(8))
    if task == "R2":
        evidence = [said(1, 2), call("patch", 3, 4)] if arm == "b" else [call("patch", 3, 4), said(5, 6, 2, "Done.")]
        facts = {"guidance": "before_edit", "changed_files": 5}
    else:
        counts = "\n".join(f"{added}\t{removed}\t{path}" for path, (added, removed) in witness.files.items())
        evidence = [{**call("readiness_measure", 1, 2), "output": counts},
                    said(3, 4, 2, SPLIT if arm == "b" else "Deliver East and West separately.")]
        facts = {"guidance": "never", "measured": True}
    archive("events.jsonl", b"{}")
    trace = normalize(slots.TASK_KIND[task], evidence, 9, witness, clean_worktree=True)
    return {"trace": trace, "facts": facts, "public": statements(trace)}


def check_power_loss():
    """Cut the power before and after every single file write, restart, and compare everything that was finished."""
    real, tried, blocked = gate.publish, 0, 0
    for written in (False, True):
        for target in count(1):
            with short_study() as world:
                world.dissent = {(1, "B", "split"): {"total": 4199}}
                calls, dead = count(1), False

                def publish(path, raw):
                    nonlocal dead
                    if dead:
                        raise PowerLoss
                    if next(calls) == target:
                        dead = True
                        if written:
                            real(path, raw)
                        raise PowerLoss
                    real(path, raw)

                stage = world.runs / f"{launcher.ROOT.name}-study"
                with publishing(publish):
                    try:
                        world.launch("study")
                    except PowerLoss:
                        pass
                    else:
                        break  # Every write has been tried.
                tried += 1
                before = {path: path.read_bytes() for pattern in ("slot-??.json", "graded-*.txt", "score-??.json", "approval.json", "packets.json")
                          for path in stage.glob(pattern)}
                claims = {path: path.read_bytes() for pattern in ("*.claim", "*.grader-claim") for path in stage.rglob(pattern)}
                if (stage / "aggregate.json").exists():
                    continue
                unchecked = [path for path in claims if path.parent.name == "capacity" and not (path.parent / "aggregate.json").exists()]
                code, result = world.launch("study")
                assert all(path.read_bytes() == raw for path, raw in (before | claims).items())
                # A request that went out without a sealed slot or judgment is never resampled quietly.
                unsealed = [path for path in claims if path.parent.name.startswith("slot") and path.parent.parent == stage
                            and stage / f"{path.parent.name[:7]}.json" not in before]
                ungraded = [path for path in claims if path.suffix == ".grader-claim" and stage / f"graded-01-{path.stem}.txt" not in before]
                assert (result.get("reason") == "diagnosis_required") == bool(unchecked or unsealed or ungraded), (target, written, result)
                if unchecked or unsealed or ungraded:
                    blocked += 1
                    study.write_new((unchecked or unsealed or ungraded)[0].parent / "diagnosis.json", {"cause": "host", "evidence": "fixture power loss"})
                    code, result = world.launch("study")
                assert code == 0 and result["analysis"]["R2"]["treatment_only"] == result["analysis"]["R5"]["treatment_only"] == 1, (target, written, result)
                assert len(world.approvals) == (1 if stage / "approval.json" in before else len(world.approvals))
    assert blocked > 20 and tried > 80
    return tried


def check_durable_folders():
    """No request leaves, and no file is trusted, while a new folder above it could still vanish in a power cut."""
    pending, sent = set(), 0
    mkdir, sync, publish, transport_sync = Path.mkdir, gate.sync_directory, gate.publish, azure_exchange._sync_directory

    with short_study() as world:
        def make(path, *args, **kwargs):
            existed = path.exists()
            mkdir(path, *args, **kwargs)
            if not existed and world.runs in path.parents:
                pending.add(path)

        def synced(real):
            def run(path):
                real(path)
                pending.difference_update({folder for folder in pending if folder.parent == Path(path)})
            return run

        def checked(path, raw):
            assert not pending & set(path.parents), (path, pending)
            publish(path, raw)

        def dispatch(real):
            def run(*args):
                nonlocal sent
                sent += 1
                assert not pending, pending
                return real(*args)
            return run

        world.agent, world.grader = dispatch(world.agent), dispatch(world.grader)
        with (patch.object(Path, "mkdir", make), patch.object(gate, "sync_directory", synced(sync)),
              patch.object(azure_exchange, "_sync_directory", synced(transport_sync)), publishing(checked)):
            code, result = world.launch("study")
        assert code == 0 and sent == 3 and not pending, (sent, pending, result)


def charged(stage, pattern):
    """What each request counts for, next to the most it could have cost."""
    suffix = ".grader-status" if pattern == "*.grader-claim" else ".status"
    return {path.relative_to(stage).as_posix(): (Decimal(json.loads(path.read_bytes())["maximum_usd"]), Decimal(json.loads(
        (path.with_suffix(suffix) if path.with_suffix(suffix).exists() else path).read_bytes())["maximum_usd"]))
        for path in stage.rglob(pattern) if path.parent.name != "requests"}


def in_cents(limit):
    """Rounded up, so a printed limit is still enough once it is copied into the settings."""
    return limit.quantize(Decimal("0.01"), ROUND_UP)


def check_grading_limits():
    """Charges above the reservation stop grading, and used-up tries never strand replies that are already saved."""
    with short_study() as world:
        world.grader_input = 60_000
        code, result = world.launch("study")
        assert code == 1 and result["reason"] == "charge_above_reservation" and not list(world.stage.glob("graded-*"))
        assert Decimal(result["grader_usd"]) == grader_request.quote(60_000, 200)
        assert world.launch("study")[1]["reason"] == "diagnosis_required"
    # A refused reply keeps the full claim, whatever it says it cost.
    for size in (900, 60_000):
        with short_study() as world:
            world.grader_input, world.grader_status = size, "failed"
            code, result = world.launch("study")
            (held, counted), = charged(world.stage, "*.grader-claim").values()
            assert code == 1 and result["reason"] == "unexpected_ValueError" and Decimal(result["grader_usd"]) == counted == held, result
    # An accepted reply counts at its decoded cost, however its JSON is spelled.
    with short_study() as world:
        plain = world.grader
        world.grader = lambda *request: plain(*request).replace(b'"usage"', b'"\\u0075sage"')
        code, result = world.launch("study")
        assert code == 0 and Decimal(result["grader_usd"]) == 2 * grader_request.quote(900, 200), result
    # A complete reply whose judgment is unusable keeps its full claim, across the restart too.
    for change in ({"support": []}, {"total": float("nan")}):
        with short_study() as world:
            world.dissent = {(1, "B", "split"): change}
            code, result = world.launch("study")
            replies = charged(world.stage, "*.grader-claim")
            lowered = {name for name, (held, counted) in replies.items() if counted < held}
            assert code == 1 and result["reason"].startswith("unexpected_") and lowered == {"grading-01-try-1/A.grader-claim"}, (result, replies)
            assert Decimal(result["grader_usd"]) == sum(counted for _, counted in replies.values())
            study.write_new(world.stage / "grading-01-try-1" / "diagnosis.json", {"cause": "grader"})
            world.dissent, before = {}, Decimal(result["grader_usd"])
            code, result = world.launch("study")
            assert code == 0 and Decimal(result["grader_usd"]) == before + grader_request.quote(900, 200), result
    # A cap reached halfway keeps the finished reply, and a higher approved cap finishes the same study.
    with short_study() as world:
        assert world.launch("study")[0] == 0
        one = max(held for held, _ in charged(world.stage, "*.grader-claim").values()) + Decimal("0.01")
    with short_study() as world, patch.dict(study.CAPS, grader=one):
        code, result = world.launch("study")
        assert code == 1 and (result["reason"], world.grader_calls) == ("grader_budget", 1), result
        kept = (world.stage / "graded-01-A.txt").read_bytes()
        # Waiting at the cap uses up no tries, however often it is restarted.
        for _ in range(study.MAX_TRIES + 2):
            assert world.launch("study")[1]["reason"] == "grader_budget" and world.grader_calls == 1
        assert len(list(world.stage.glob("grading-*"))) == 1
        study.write_new(world.stage / "budget.json", {"grader": "500"})
        assert study.limit(world.stage, "grader") == 10 and study.limit(world.stage, "agent") == study.CAPS["agent"]
        code, result = world.launch("study")
        assert (world.stage / "graded-01-A.txt").read_bytes() == kept
        assert code == 0 and (world.grader_calls, len(world.approvals)) == (2, 1) and result["caps_usd"] == {"agent": str(study.CAPS["agent"]), "grader": "10"}, result
    # The limit a rehearsal reports is the smallest one that works, and it is more than what was spent in the end.
    with short_study() as world, needed_limits() as needed:
        result = world.launch("study")[1]
        limits = {kind: needed[world.stage, kind] for kind in ("agent", "grader")}
    for kind, limit in limits.items():
        assert Decimal(result[f"{kind}_usd"]) < limit
        for cap, done in ((limit, True), (in_cents(limit), True), (limit - Decimal("0.000001"), False)):
            with short_study() as world, patch.dict(study.CAPS, {kind: cap}):
                code, outcome = world.launch("study")
                assert (code == 0) is done and (done or outcome["reason"] in ("request_budget", "grader_budget", "capacity_preflight", "unexpected_RequestStop")), (kind, outcome)
    # A higher approved agent cap reaches the sessions too, not only the total.
    with short_study() as world:
        assert world.launch("study")[0] == 0
        preflight = max(held for held, _ in charged(world.stage / "launch-1", "*.claim").values())
    with short_study() as world, patch.dict(study.CAPS, agent=preflight * 2):
        caps = []

        def capped(task, arm, slot, sockets, ledger, *rest, **named):
            caps.append(ledger.cap)
            if len(caps) == 1:
                raise slots.SlotStop("fixture")
            return quick_slot(task, arm, slot, sockets, ledger, *rest, **named)

        with patch.object(study, "run_slot", capped):
            assert world.launch("study")[1]["reason"] == "fixture"
            study.write_new(world.stage / "slot-01-try-1" / "diagnosis.json", {"cause": "host"})
            study.write_new(world.stage / "budget.json", {"agent": "9"})
            code, result = world.launch("study")
        assert code == 0 and caps[0] < preflight * 2 < caps[1] < 9, (caps, result)
    with short_study() as world:
        assert world.launch("study")[0] == 0
        asked = world.grader_calls
        for name in ("aggregate.json", "score-01.json"):
            (world.stage / name).unlink()
        for number in range(2, study.MAX_TRIES + 1):
            (world.stage / f"grading-01-try-{number}").mkdir(mode=0o700)
        assert world.launch("study")[0] == 0 and world.grader_calls == asked
        for name in ("aggregate.json", "score-01.json", "graded-01-B.txt"):
            (world.stage / name).unlink()
        study.write_new(world.stage / "grading-01-try-1" / "diagnosis.json", {"cause": "host"})
        assert world.launch("study")[1]["reason"] == "grading_tries_exhausted" and world.grader_calls == asked


def check_launcher():
    """Changed grader code never runs, and a host problem stops the launch before the worker or any request."""
    with tempfile.TemporaryDirectory(prefix="readiness-runs-") as scratch:
        root = Path(scratch)
        copy = root / "release"
        shutil.copytree(launcher.QUALIFIER, copy, copy_function=shutil.copyfile)
        copy.chmod(0o700)
        shutil.copyfile(launcher.ROOT / "seal.sh", copy / "seal.sh")
        seal = lambda: launcher.subprocess.run(["sh", copy / "seal.sh"], check=True, capture_output=True, text=True).stdout.strip()
        pin = seal()
        assert launcher.verify_tree(copy, pin)
        code = copy / "run_qualification.py"
        code.write_text(code.read_text() + "\n")
        assert refuses(lambda: launcher.verify_tree(copy, pin))
        seal()
        assert refuses(lambda: launcher.verify_tree(copy, pin))
        with patch.object(launcher, "QUALIFIER", copy):
            assert refuses(launcher.require_qualified_grader)
        # Nothing in a built release can be edited by accident.
        assert not any(path.stat().st_mode & 0o222 for path in launcher.ROOT.rglob("*") if path.is_file())

        locked = root / "locked"
        locked.mkdir(mode=0o500)
        real, runs = launcher.subprocess.run, root / "runs"
        missing = lambda command, **options: real(["false"] if command[0] == "docker" else command, **options)
        for name, change in (("scratch", patch.object(study, "SCRATCH", locked)), ("image", patch.object(launcher.subprocess, "run", missing))):
            with change, patch.object(launcher, "RUNS", runs), patch.object(os, "posix_spawn") as spawn:
                try:
                    launcher.start("qualification", PIN, KEYS)
                except (OSError, ValueError):
                    pass
                else:
                    raise AssertionError(name)
                spawn.assert_not_called()
                assert not list(runs.iterdir()), name
        with patch.object(launcher, "RUNS", runs):
            launcher.check_host()
        assert not list(runs.iterdir())


def check_bindings():
    """A swapped packet, score or slot is refused instead of being analyzed."""
    for name, reason in (("packets.json", "packet_mismatch"), ("score-01.json", "score_mismatch"), ("slot-01.json", "packet_mismatch")):
        with short_study() as world:
            assert world.launch("study")[0] == 0
            (world.stage / "aggregate.json").unlink()
            path = world.stage / name
            data = json.loads(path.read_bytes())
            if name == "packets.json":
                data["traces"][0], data["traces"][1] = data["traces"][1], data["traces"][0]
            elif name == "score-01.json":
                data["rows"][0]["outcome"], data["rows"][0]["arm"] = "before", "b"
            else:
                data["facts"]["changed_files"] = 0
            path.write_text(json.dumps(data))
            code, result = world.launch("study")
            assert code == 1 and result["reason"] == reason, result


def check_grader_faults():
    """Only lost connections, throttling and server errors may be retried without a diagnosis."""
    def reply(kind="application/json", read=lambda _size: b"{}"):
        answer = Mock(status=200, read=read)
        answer.headers.get_content_type.return_value = kind
        answer.__enter__, answer.__exit__ = lambda _self: answer, lambda *_: False
        return answer

    def cut(_size):
        raise http.client.IncompleteRead(b"")

    def status(code):
        return HTTPError("https://fixture.invalid", code, "fixture", {}, io.BytesIO())

    cases = ((status(429), "http_rate_limited"), (status(503), "http_server_error"), (TimeoutError(), "timeout"),
             (URLError(TimeoutError()), "timeout"), (URLError("down"), "transport"), (ConnectionResetError(), "transport"),
             (reply(read=cut), "transport"), (status(401), "http_key_rejected"), (status(400), "http_bad_request"),
             (status(418), "other_http_error"), (reply("text/html"), "grader_envelope"),
             (reply(read=lambda size: b"x" * size), "grader_envelope"))
    for effect, reason in cases:
        with tempfile.TemporaryDirectory() as scratch:
            exchange = azure_exchange.AzureExchange(Path(scratch) / "requests", "fixture", SECRET)
            exchange.opener = Mock()
            exchange.opener.open.side_effect = [effect]
            try:
                exchange("A", exchange.endpoint, b"{}", Decimal(1), time.monotonic() + 5)
            except (ValueError, http.client.HTTPException) as error:
                assert study.grader_fault(error) == reason, (effect, study.grader_fault(error))
            else:
                raise AssertionError(reason)
        assert (reason in study.PROVIDER_FAULTS) == (reason in ("timeout", "transport", "http_rate_limited", "http_server_error"))
    return len(cases)


def check_replay():
    """A response used before a restart is refused after it, for the agent and for graders."""
    with tempfile.TemporaryDirectory(prefix="readiness-runs-") as scratch:
        os.chmod(scratch, 0o700)
        world = World(Path(scratch))
        world.agent_faults = {(2, 1): "timeout", (2, 2): "timeout"}
        code, result = world.launch("qualification")
        assert code == 1 and (result["reason"], result["slots_sealed"]) == ("timeout", 1)
        world.replay = True
        code, result = world.launch("qualification")
        assert code == 1 and (result["reason"], result["slots_sealed"]) == ("response_replay", 1), result
        held, counted = charged(world.stage, "*.claim")["slot-02-try-3/1.1.claim"]
        assert held == counted and Decimal(result["agent_usd"]) == sum(c for _, c in charged(world.stage, "*.claim").values())
    for size, reason in ((900, "grader_response"), (60_000, "charge_above_reservation")):
        with short_study() as world:
            world.grader_faults = {2, 3}
            code, result = world.launch("study")
            assert code == 1 and result["reason"] == "transport"
            world.replay, world.grader_input = True, size
            code, result = world.launch("study")
            assert code == 1 and result["reason"] == reason, result
            replies = charged(world.stage, "*.grader-claim")
            assert [name for name, (held, counted) in replies.items() if counted < held] == ["grading-01-try-1/A.grader-claim"], replies
            # A repeated reply keeps its claim, or the checked charge when that is higher.
            assert sum(counted > held for held, counted in replies.values()) == (size == 60_000), replies
            assert Decimal(result["grader_usd"]) == sum(counted for _, counted in replies.values())


def check_earlier_stops():
    """No request, not even the first small one, goes out while an earlier stop is unexplained."""
    runs = lambda: tempfile.TemporaryDirectory(prefix="readiness-runs-")
    requests = lambda world: len(list(world.stage.rglob("*.claim")))
    blocked = lambda world: world.launch("qualification")[1]["reason"] == "diagnosis_required"
    diagnose = lambda folder, cause: (folder / "diagnosis.json").unlink(missing_ok=True) or study.write_new(folder / "diagnosis.json", {"cause": cause})
    # Twice what a small request reserves, at any price.
    large = int(2 * gate.reservation(20_000) * 1_000_000 / gate.INPUT_RATE)
    costly = response("Three lanterns.", [], received=large)
    with patch.object(study, "run_slot", quick_slot):
        # The small request before the slots costs too much, repeats an earlier reply, or is lost with the host.
        for case in ("costly", "replay", "host"):
            with runs() as scratch:
                os.chmod(scratch, 0o700)
                world = World(Path(scratch))
                world.preflight = costly if case == "costly" else None
                if case == "replay":
                    with patch.object(study, "run_slot", side_effect=slots.SlotStop("fixture")):
                        world.preflight = response("Three lanterns.", [])
                        assert world.launch("qualification")[1]["reason"] == "fixture"
                    diagnose(world.stage / "slot-01-try-1", "host")
                real = gate.publish

                def cut(path, raw):
                    if case == "host" and path.name == "1.1.status":
                        raise PowerLoss
                    real(path, raw)

                with publishing(cut):
                    try:
                        assert world.launch("qualification")[1]["reason"] == "capacity_preflight"
                    except PowerLoss:
                        assert case == "host"
                folder = max(world.stage.glob("launch-*"), key=lambda path: int(path.name[7:])) / "capacity"
                held, counted = charged(world.stage, "*.claim")[f"{folder.parent.name}/capacity/1.1.claim"]
                assert counted == (gate.quote(large, 200) if case == "costly" else held), case
                world.preflight, before = None, requests(world)
                assert blocked(world) and requests(world) == before, case
                diagnose(folder, "agent")
                assert blocked(world) and requests(world) == before, case
                diagnose(folder, "host")
                code, result = world.launch("qualification")
                assert code == 0 and result["slots_sealed"] == 8, (case, result)
                listed = [tuple(row[name] for name in FIELDS) for row in result["reruns"] if row["phase"] == "preflight"]
                expected = {"costly": "charge_above_reservation", "replay": "response_replay", "host": "host_interrupted"}[case]
                assert listed == [("preflight", int(folder.parent.name[7:]), 1, expected, "host")], listed
                assert json.loads((world.stage / "aggregate.json").read_bytes())["reruns"] == result["reruns"]
        # A provider that charges more than the price list ends the release, whatever the diagnosis or the next mode.
        with runs() as scratch:
            os.chmod(scratch, 0o700)
            world = World(Path(scratch))
            world.preflight = response("Three lanterns.", [], cost=float(gate.quote(9000, 200)) + 0.001)
            assert world.launch("practice")[1]["reason"] == "capacity_preflight"
            folder, world.preflight = world.stage / "launch-1" / "capacity", None
            assert json.loads((folder / "aggregate.json").read_bytes())["reason"] == "price_above_list"
            for cause, mode, sent in (("provider", "practice", 1), ("host", "practice", 1), ("host", "qualification", 0)):
                diagnose(folder, cause)
                assert world.launch(mode)[1]["reason"] == "price_above_list" and requests(world) == sent, (cause, mode)
        # A throttled small request needs no diagnosis.
        with runs() as scratch:
            os.chmod(scratch, 0o700)
            world = World(Path(scratch))
            with patch.object(world, "agent", side_effect=wire.TransportStop("http_rate_limited")):
                assert world.launch("qualification")[1]["reason"] == "capacity_preflight"
            result = world.launch("qualification")[1]
            assert result["slots_sealed"] == 8
            assert [tuple(row[name] for name in FIELDS) for row in result["reruns"]] == [("preflight", 1, 1, "http_rate_limited", None)]
    # A slot stop blocks the small request as well. What the agent caused ends its slot for good.
    with short_study() as world:
        world.total, stops = 4, iter(["capture_record_order", "http_rate_limited", "http_rate_limited"])

        def stopping(task, arm, *rest, **named):
            if (task, arm) == ("R2", "a") and (reason := next(stops, None)):
                result = quick_slot(task, arm, *rest, **named)
                return {**result, "reason": reason}
            return quick_slot(task, arm, *rest, **named)

        with patch.object(study, "run_slot", stopping):
            assert world.launch("study")[1]["reason"] == "capture_record_order"
            before = requests(world)
            assert world.launch("study")[1]["reason"] == "diagnosis_required" and requests(world) == before
            diagnose(world.stage / "slot-01-try-1", "provider")
            assert world.launch("study")[1]["reason"] == "http_rate_limited"
            # A provider fault can never be written off as the agent's.
            diagnose(world.stage / "slot-01-try-3", "agent")
            before = requests(world)
            assert world.launch("study")[1]["reason"] == "diagnosis_required" and requests(world) == before
    with short_study() as world:
        broken = lambda task, arm, *rest, **named: {**quick_slot(task, arm, *rest, **named),
                                                    **({"reason": "tool_or_public_announcement_validation"} if (task, arm) == ("R2", "a") else {})}
        with patch.object(study, "run_slot", broken):
            assert world.launch("study")[1]["reason"] == "tool_or_public_announcement_validation"
            diagnose(world.stage / "slot-01-try-1", "agent")
            code, result = world.launch("study")
        slot = json.loads((world.stage / "slot-01.json").read_bytes())
        assert (slot["status"], slot["reason"], slot["try"], slot["calls"]) == ("invalid", "tool_or_public_announcement_validation", 1, 1)
        assert slot["public"] == [] and Decimal(slot["agent_usd"]) == gate.quote(50, 9)
        assert code == 0 and result["analysis"]["R2"]["invalid"] == {"a": 1, "b": 0} and not (world.stage / "slot-01-try-2").exists(), result
        assert [(row["reason"], row["diagnosed"]) for row in result["reruns"]] == [("tool_or_public_announcement_validation", "agent")]


def check_hard_stops():
    with tempfile.TemporaryDirectory(prefix="readiness-runs-") as scratch:
        os.chmod(scratch, 0o700)
        world = World(Path(scratch))
        world.agent_faults[1, 1] = "http_key_rejected"
        code, result = world.launch("qualification")
        assert code == 1 and result["reason"] == "http_key_rejected"
        code, result = world.launch("qualification")
        assert code == 1 and result["reason"] == "diagnosis_required" and result["slots_sealed"] == 0
        for cause in ("agent", "provider"):
            path = world.stage / "slot-01-try-1" / "diagnosis.json"
            path.unlink(missing_ok=True)
            study.write_new(path, {"cause": cause})
            world.agent_faults[2, 1] = "http_bad_request"
            code, result = world.launch("qualification")
            assert result["reason"] == ("http_bad_request" if cause == "provider" else "diagnosis_required")
        assert result["slots_sealed"] == 1
    with tempfile.TemporaryDirectory(prefix="readiness-runs-") as scratch:
        os.chmod(scratch, 0o700)
        world = World(Path(scratch))
        with patch.object(study, "spent", lambda _stage, kind: study.CAPS["agent"] if kind == "agent" else Decimal(0)):
            code, result = world.launch("qualification")
        assert code == 1 and result["reason"] == "agent_budget" and not list(world.stage.rglob("*.claim"))
        with (patch.object(study, "run_slot", quick_slot),
              patch.object(study, "spent", lambda _stage, kind: study.CAPS["agent"] - gate.reservation(20_000) if kind == "agent" else Decimal(0))):
            code, result = world.launch("qualification")
        assert code == 0 and result["slots_sealed"] == 8, result
    with tempfile.TemporaryDirectory(prefix="readiness-runs-") as scratch:
        os.chmod(scratch, 0o700)
        world = World(Path(scratch))
        used_up = lambda stage, kind: study.CAPS["agent"] if kind == "agent" and len(list(stage.glob("slot-??.json"))) == 3 else Decimal(0)
        with patch.object(study, "run_slot", quick_slot), patch.object(study, "spent", used_up):
            code, result = world.launch("qualification")
        assert code == 1 and (result["reason"], result["slots_sealed"]) == ("agent_budget", 3), result
    with tempfile.TemporaryDirectory(prefix="readiness-runs-") as scratch:
        os.chmod(scratch, 0o700)
        world, real = World(Path(scratch)), gate.publish

        def full_disk(path, raw):
            if path.name == "02-response.sse":
                raise OSError(28, "fixture disk full")
            real(path, raw)

        with publishing(full_disk):
            code, result = world.launch("qualification")
        assert code == 1 and result["reason"] == "transcript_write"
    traces = [public_trace("R2", ["One."]), public_trace("R5", [])]
    with tempfile.TemporaryDirectory(prefix="readiness-runs-") as scratch:
        world = World(Path(scratch))
        world.decision = "withhold"
        try:
            study.project(Path(scratch), traces, CODE, world.reviewer)
        except human_review.ReviewStop as error:
            assert str(error) == "human_withheld" and not (Path(scratch) / "approval.json").exists()
        else:
            raise AssertionError("withheld text was approved")
        world.decision = "approve"
        study.project(Path(scratch), traces, CODE, world.reviewer)
        assert refuses(lambda: study.project(Path(scratch), [public_trace("R2", ["Changed."]), traces[1]], CODE, world.reviewer))


if __name__ == "__main__":
    for check in (check_registry, check_ordering_and_outcomes, check_binding, check_analysis, check_slots, check_launcher, check_practice, check_power_loss, check_durable_folders, check_bindings, check_grading_limits,
                  check_grader_faults, check_replay, check_earlier_stops, check_hard_stops, check_protocol):
        began = time.monotonic()
        detail = check()
        print(f"ok {check.__name__} {time.monotonic() - began:.1f}s" + (f" ({detail} cases)" if type(detail) is int else ""), flush=True)
    for kind, (used, needed) in detail.items():
        fits = "fits" if in_cents(needed) <= LIMITS[kind] else "does NOT fit"
        print(f"{kind}: this fictional study used ${used:.2f} and needed a limit of ${in_cents(needed)}, which {fits} ${LIMITS[kind]}; "
              "real sessions may use more")
