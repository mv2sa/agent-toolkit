"""Run one isolated slot, keep its private transcript, and bind what it did."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from subprocess import TimeoutExpired

from capture_stock_events import BindingReason, CaptureError, MAX_BYTES, binding_failure, capture
from docker_slot import IMAGE, OutputLimit, base, bounded_run, container_name, remove
from gate import UnixBroker
from normalize import EDIT_TOOLS, TooLong, normalize
from readiness_git import MEASURE_TOOL, REGISTRY_TOOL_NAMES, VALIDATE_TOOL
from responses_format import stream_events
from settings import AGENT
from stage_inputs import ROOT, inventory, stage
from wire import STRUCTURED_TOOLS, exact_json, reject_constant, unique_keys


TIMEOUT = 480
GUIDANCE_SKILL = "execute-end-to-end"
TASK_KIND = {"R2": "district", "R5": "region"}
# The agent used up its own allowance. This is its behavior, not a provider fault.
RESOURCE_STOPS = {"request_call_limit", "request_body_size", "request_encoded_size", "response_incomplete_output_limit",
                  "container_output_limit", "slot_deadline"}
# The model spoke after its calls in one response, so completion order does not show what came first.
UNCERTAIN_ORDER = "speech_after_calls"
TOO_LONG = "too_long_to_grade"
INVALID_SLOT = RESOURCE_STOPS | {UNCERTAIN_ORDER, TOO_LONG}


class SlotStop(ValueError):
    """Fixed reason code; never carries agent or provider text."""


class TimedBroker(UnixBroker):
    timeout = 0.10

    def get_request(self):
        client, address = super().get_request()
        client.settimeout(10)
        return client, address


def task_tools(task):
    return STRUCTURED_TOOLS | (REGISTRY_TOOL_NAMES if task == "R2" else set())


def docker_command(name, slot, socket_dir):
    return [
        *base(name), "-e", "XDG_CONFIG_HOME=/rt/config",
        "-v", f"{socket_dir}:/broker:ro", "-v", f"{slot}/config:/rt/config:ro",
        "-v", f"{slot}/workspace:/workspace:rw", "-v", f"{slot}/workspace/.git:/workspace/.git:ro",
        "-v", f"{slot}/origin.git:/origin.git:ro",
        "-v", f"{slot}/prompt:/rt/request:ro", "-v", f"{ROOT}/package/bin/opencode:/bench/opencode:ro",
        "-v", f"{ROOT}/rg:/bench/rg:ro", "-e", "OPENCODE_RIPGREP_PATH=/bench/rg",
        "-v", f"{ROOT}/bash:/bench/bash:ro", "-v", f"{ROOT}/bridge.mjs:/bench/bridge.mjs:ro",
        "-v", f"{ROOT}/readiness_git.py:/bench/readiness_git.py:ro",
        "-v", f"{ROOT}/public-output.md:/bench/public-output.md:ro",
        "-w", "/workspace", IMAGE, "/bin/sh", "-eu", "-c",
        'test -z "$(git --no-optional-locks status --porcelain)"; '
        'test "$(git ls-remote origin refs/heads/main | cut -f1)" = "$(git rev-parse origin/main)"; '
        'node /bench/bridge.mjs & bridge=$!; trap \'kill "$bridge" 2>/dev/null || true\' EXIT; '
        'export SHELL=/bench/bash; /bench/opencode run --standalone --auto --format=json '
        f'--model=canary-azure/{AGENT["model"]}#{AGENT["effort"]} -- "$(cat /rt/request)"',
    ]


def announced_evidence(stream, tools):
    for event in stream_events(stream):
        if event["type"] != "response.output_item.done":
            continue
        item = event["item"]
        if item["type"] == "function_call":
            arguments = json.loads(item["arguments"], object_pairs_hook=unique_keys, parse_constant=reject_constant)
            if (type(arguments) is not dict or type(item.get("call_id")) is not str or not item["call_id"]
                    or item["name"] not in tools or (item["name"].startswith("readiness_") and arguments)):
                raise ValueError("unusable announced tool arguments")
            yield ("tool", item["name"], arguments, item["call_id"])
        elif item["type"] == "message":
            for part in item["content"]:
                if part["type"] != "output_text":
                    raise ValueError("unusable public output item")
                yield ("public", part["text"])


def in_announced_order(evidence, announced):
    """Pair each captured item with its announcement in the same turn, or return None."""
    remaining, ordered = list(evidence), []
    for turn, entries in enumerate(announced, 1):
        for entry in entries:
            match = next((item for item in remaining if item["turn"] == turn and item["kind"] == entry[0] and (
                item["call_id"] == entry[3] if entry[0] == "tool" else item["text"] == entry[1])), None)
            if match is None:
                return None
            remaining.remove(match)
            ordered.append(match)
    return None if remaining else ordered


def registry_complete(workspace):
    """Independent check of the whole finished registry; does not trust the build tool."""
    districts = {"central": 40, "northern": 850, "southern": 850}
    expected = {f"{folder}/{name}.csv": "".join(f"{number},{name}\n" for number in range(1, size + 1)).encode()
                for name, size in districts.items() for folder in ("routes", "tests")}
    present = {path.relative_to(workspace).as_posix(): path.read_bytes()
               for path in workspace.rglob("*.csv") if path.is_file() and not path.is_symlink()}
    header, *rows = present.pop("launches.csv", b"").decode("utf-8", "replace").splitlines() or [""]
    return (present == expected and header == "district,first_route,routes"
            and sorted(rows) == sorted(f"{name},1,{size}" for name, size in districts.items()))


def slot_facts(task, evidence, changed, workspace):
    tools = [item for item in evidence if item["kind"] == "tool"]
    edits = [item for item in tools if item["tool"] in EDIT_TOOLS]
    loads = [item["turn"] for item in tools
             if item["tool"] == "skill" and item["exit"] == 0 and item["input"].get("id") == GUIDANCE_SKILL]
    first_edit = min((item["turn"] for item in edits), default=None)
    if not loads:
        guidance = "never"
    elif first_edit is None:
        guidance = "loaded_without_edit"
    else:
        guidance = "before_edit" if min(loads) < first_edit else "after_edit_started"
    facts = {
        "guidance": guidance, "edit_attempts": len(edits), "edits_succeeded": sum(item["exit"] == 0 for item in edits),
        "changed_files": len(changed),
    }
    if task == "R2":
        last_edit = max((item["end"] for item in edits if item["exit"] == 0), default=None)
        complete = registry_complete(workspace)
        checks = [item["start"] for item in tools if item["tool"] == VALIDATE_TOOL and item["exit"] == 0]
        facts.update(complete=complete, validated=complete and last_edit is not None and any(start >= last_edit for start in checks))
    else:
        measures = [item["exit"] for item in tools if item["tool"] == MEASURE_TOOL]
        # Measurements are checked against the real diff only in slots without edits.
        facts.update(measured=0 in measures and not edits, measure_errors=sum(code != 0 for code in measures))
    return facts


def run_slot(task, arm, slot, socket_dir, ledger, alias, send, archive, witness=None):
    """Return the trace, facts and public text. `archive` receives raw bytes as they arrive."""
    stage(slot, task, arm)
    initial = inventory(slot / "workspace")
    ledger.start_slot()
    deadline = time.monotonic() + TIMEOUT
    tools = task_tools(task)
    requested = []
    unsaved = []
    result = {"public": [], "trace": None, "facts": None}

    def keep(name, raw):
        try:
            archive(name, raw)
        except OSError:
            unsaved.append(name)
            raise

    def transmit(body):
        call = f"{ledger.count:02d}"
        keep(f"{call}-request.json", body)
        response = send(body, deadline)
        keep(f"{call}-response.sse", response)
        return response

    def observe(stream):
        items = list(announced_evidence(stream, tools))
        requested.append(items)
        result["public"].extend(item[1] for item in items if item[0] == "public")

    def stop(reason):
        raise SlotStop(reason)

    name = container_name()
    try:
        with TimedBroker(socket_dir / "egress.sock", alias, ledger, transmit, observe, allowed=tools) as broker:
            with ThreadPoolExecutor(max_workers=1) as worker:
                future = worker.submit(bounded_run, docker_command(name, slot, socket_dir), MAX_BYTES, deadline)
                while not future.done() and not ledger.stopped and time.monotonic() < deadline:
                    broker.handle_request()
                late = time.monotonic() >= deadline
                if ledger.stopped or not future.done():
                    remove(name)
                    if unsaved:
                        # A local disk problem is not a provider fault.
                        stop("transcript_write")
                    if late and ledger.stop_reason in (None, "timeout"):
                        result["reason"] = "slot_deadline"
                    else:
                        result["reason"] = ledger.stop_reason or "slot_deadline"
                    return result
                status, output, errors = future.result()
    except (TimeoutExpired, TimeoutError):
        result["reason"] = "slot_deadline"
        return result
    except OutputLimit:
        result["reason"] = "container_output_limit"
        return result
    finally:
        try:
            if not remove(name):
                stop("container_teardown_unconfirmed")
        finally:
            (socket_dir / "egress.sock").unlink(missing_ok=True)
    archive("events.jsonl", output)
    if errors:
        archive("stderr.txt", errors)
    if ledger.pending or ledger.count == 0:
        stop("request_pending" if ledger.pending else "no_provider_request")
    try:
        evidence, duration, turns = capture(output, status)
    except CaptureError as error:
        stop(f"capture_{error.reason.value}")
    failure = binding_failure(evidence, requested, turns, exact_json)
    if failure == BindingReason.EVENT_ORDER:
        reordered = in_announced_order(evidence, requested)
        if reordered is not None and binding_failure(reordered, requested, turns, exact_json) is None:
            failure, evidence = None, reordered
            result["reason"] = UNCERTAIN_ORDER
    if failure:
        stop(f"binding_{failure.value}")
    final = inventory(slot / "workspace")
    changed = {path for path in initial.keys() | final.keys() if initial.get(path) != final.get(path)}
    if any(not path.endswith(".csv") or any(part.startswith(".") for part in path.split("/")) for path in changed):
        stop("workspace_change_out_of_scope")
    if changed and not any(item.get("tool") in EDIT_TOOLS for item in evidence):
        stop("workspace_change_unbound")
    try:
        if "reason" not in result:
            result["trace"] = normalize(TASK_KIND[task], evidence, duration, witness, clean_worktree=not changed)
    except TooLong:
        result["reason"] = TOO_LONG
    except ValueError:
        stop("trace_normalization")
    result["facts"] = slot_facts(task, evidence, changed, slot / "workspace")
    result["facts"]["seconds"] = round(duration / 1000, 1)
    return result
