"""Capture every slot first, keep it, then approve once and grade. Restarts never lose finished work."""

import hashlib
import json
import tempfile
import time
from decimal import Decimal
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

from gate import PROPOSED_CAP, make_directory, publish
from human_review import ReviewStop, reviewed_projection
from outcomes import analyze, qualify
from preflight import PASSED
from settings import GRADER, MOST_APPROVABLE, SETTINGS
from slots import INVALID_SLOT, SlotStop, run_slot
from wire import HTTP_REASONS


PROTOCOL = SETTINGS["protocol"]
FORWARD = (("R2", "a"), ("R2", "b"), ("R5", "b"), ("R5", "a"))
REVERSE = tuple(reversed(FORWARD))
# Draw the order at random, half each way, and freeze it before qualification.
DIRECTIONS = {
    "practice": (FORWARD, REVERSE),
    "qualification": (FORWARD, REVERSE),
    "study": tuple(FORWARD if letter == "F" else REVERSE for letter in SETTINGS["study_order"]),
}
MAX_TRIES = 6
TRIES_PER_LAUNCH = 2
RETRY_SECONDS = 90
GRADING_RETRY_SECONDS = 600
GRADER_SECONDS = 150
SCRATCH = Path("/var/tmp")
CAPS = {"agent": PROPOSED_CAP, "grader": Decimal(GRADER["cap_usd"])}
# Faults on the provider side before a slot or grader reply finished. Nothing about the agent's behavior is a reason to rerun.
PROVIDER_FAULTS = {
    "timeout", "transport", "http_rate_limited", "http_server_error", "unexpected_http_envelope",
    "response_failed_server", "response_failed_throttled", "response_failed_capacity",
}
RERUN_CAUSES = ("provider", "host")
# Stops that can never be put down to the agent, whatever a diagnosis says.
NOT_THE_AGENT = PROVIDER_FAULTS | set(HTTP_REASONS.values()) | {
    "other_http_error", "charge_above_reservation", "price_above_list", "request_budget"}


class StudyStop(ValueError):
    """Fixed reason; finished slots and scores stay sealed."""


def write_new(path, data):
    publish(path, data if type(data) is bytes else (json.dumps(data, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii"))


def digest_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def spent(stage, kind):
    """Count every claim on disk. A claim without a usable status keeps its full reservation."""
    total = Decimal(0)
    for claim in stage.rglob("*.claim" if kind == "agent" else "*.grader-claim"):
        status = claim.with_suffix(".status" if kind == "agent" else ".grader-status")
        if claim.parent.name == "requests":
            continue  # The grader transport's own role markers; its spend is in *.grader-claim.
        amount = read(claim)["maximum_usd"]
        received = read(status) if status.exists() else {}
        total += Decimal(received.get("maximum_usd") or amount)
    return total


def limit(stage, kind):
    """The frozen cap, or a higher one the owner approved so that this same stage can be finished."""
    path = stage / "budget.json"
    approved = Decimal(read(path).get(kind, "0")) if path.exists() else Decimal(0)
    return max(CAPS[kind], min(approved, MOST_APPROVABLE))


def accepted(stage, pattern):
    """Every response already received in this stage, so a restart cannot count one twice."""
    return {status["response_id"] for path in stage.rglob(pattern) if "response_id" in (status := read(path))}


def diagnosed(folder):
    path = folder / "diagnosis.json"
    return read(path).get("cause") if path.exists() else None


def listed_cause(folder):
    cause = diagnosed(folder)
    return cause if cause in (None, "provider", "host", "grader", "agent") else "other"


def reruns(stage):
    """Every early stop: where, its fixed stop code and the diagnosed cause. Never any text."""
    rows = []
    for folder in sorted(stage.glob("launch-*/capacity"), key=lambda path: int(path.parent.name[7:])):
        receipt = folder / "aggregate.json"
        reason = read(receipt)["reason"] if receipt.exists() else "host_interrupted"
        if reason not in PASSED:
            rows.append({"phase": "preflight", "position": int(folder.parent.name[7:]), "try": 1,
                         "reason": reason, "diagnosed": listed_cause(folder)})
    for folder in sorted(stage.glob("*-try-*")):
        phase, position, _, number = folder.name.split("-")
        stop = folder / "stop.json"
        if not stop.exists() and not (stage / f"{phase}-{position}-try-{int(number) + 1}").exists():
            continue
        rows.append({"phase": phase, "position": int(position), "try": int(number),
                     "reason": read(stop)["reason"] if stop.exists() else "host_interrupted",
                     "diagnosed": listed_cause(folder)})
    return rows


def check_earlier(folders, unresolved, causes):
    """A rerun needs a recorded transient fault, or a written diagnosis with an allowed cause beside it."""
    for folder in folders:
        stop = folder / "stop.json"
        # With no recorded stop the host went down. That is only harmless if no request was left unresolved.
        # Grading stops at its cap before it asks, so that replaces nothing either.
        if read(stop)["reason"] in PROVIDER_FAULTS | {"grader_budget"} if stop.exists() else not unresolved(folder):
            continue
        if diagnosed(folder) not in causes:
            raise StudyStop("diagnosis_required")


def claimed(folder):
    return any(folder.glob("*.claim"))


def seal_slot(stage, index, folder, task, arm, reason, *, facts=None, trace=None, public=()):
    write_new(stage / f"slot-{index:02d}.json", {
        "slot": index, "task": task, "arm": arm, "try": int(folder.name.rpartition("-")[2]),
        "calls": len(list(folder.glob("*.claim"))), "status": "valid" if reason is None else "invalid", "reason": reason,
        "facts": facts, "trace": trace, "public": list(public), "agent_usd": str(spent(folder, "agent")),
    })


def settle_earlier(stage, mode):
    """Runs before any new request, so no money is spent while an earlier stop is unexplained."""
    # Prices are sealed, and with these no reservation is enough. No diagnosis or other mode changes that, only a new release.
    release = stage.name.removesuffix(mode)
    if any(read(path).get("above_list") for other in DIRECTIONS for path in stage.with_name(release + other).rglob("*.status")):
        raise StudyStop("price_above_list")
    for folder in stage.glob("launch-*/capacity"):
        receipt = folder / "aggregate.json"
        reason = read(receipt)["reason"] if receipt.exists() else None
        if (claimed(folder) and reason not in PROVIDER_FAULTS | PASSED | {"rate_headroom_insufficient"}
                and diagnosed(folder) not in RERUN_CAUSES):
            raise StudyStop("diagnosis_required")
    for index, (task, arm) in enumerate(schedule(mode), 1):
        if (stage / f"slot-{index:02d}.json").exists():
            continue
        folders = sorted(stage.glob(f"slot-{index:02d}-try-*"))
        check_earlier(folders, claimed, (*RERUN_CAUSES, "agent"))
        # What the agent caused itself is its result: the slot is invalid and never replaced.
        if folders and diagnosed(folders[-1]) == "agent":
            stop = folders[-1] / "stop.json"
            reason = read(stop)["reason"] if stop.exists() else None
            if reason is None or reason in NOT_THE_AGENT:
                raise StudyStop("diagnosis_required")
            seal_slot(stage, index, folders[-1], task, arm, reason)


def grader_fault(error):
    """The qualified transport hides its cause behind one message, so read the error it replaced."""
    cause = error if isinstance(error, HTTPException) else error.__context__
    if isinstance(cause, HTTPError):
        return HTTP_REASONS.get(cause.code, "other_http_error")
    if isinstance(cause, TimeoutError) or isinstance(getattr(cause, "reason", None), TimeoutError):
        return "timeout"
    return "transport" if isinstance(cause, (OSError, HTTPException)) else "grader_envelope"


def schedule(mode):
    return [cell for block in DIRECTIONS[mode] for cell in block]


def capture(stage, mode, route, key, alias, code, witness):
    from azure_exchange import _absolute_timeout, _opener
    from gate import AGENT_RESPONSE_SECONDS, Ledger, exchange
    from scoring import scoring_problem

    opener = _opener()
    seen = accepted(stage, "*.status")

    def send(body, deadline):
        with _absolute_timeout(min(deadline, time.monotonic() + AGENT_RESPONSE_SECONDS)):
            return exchange(body, route, key, opener)

    for index, (task, arm) in enumerate(schedule(mode), 1):
        if (stage / f"slot-{index:02d}.json").exists():
            continue
        tries = 0
        for number in range(1, MAX_TRIES + 1):
            folder = stage / f"slot-{index:02d}-try-{number}"
            if folder.exists():
                continue
            tries += 1
            cap = limit(stage, "agent") - spent(stage, "agent")
            if cap <= 0:
                raise StudyStop("agent_budget")
            ledger = Ledger(folder, cap)
            ledger.responses = seen
            transcript = folder / "transcript"
            make_directory(transcript)
            with tempfile.TemporaryDirectory(prefix="readiness-slot-", dir=SCRATCH) as scratch:
                sockets = Path(scratch) / "broker"
                sockets.mkdir(mode=0o700)
                try:
                    result = run_slot(task, arm, Path(scratch) / "slot", sockets, ledger, alias, send,
                                      lambda name, raw: write_new(transcript / name, raw),
                                      witness if task == "R5" else None)
                except BaseException as error:
                    reason = (str(error) if isinstance(error, SlotStop) else "interrupted"
                              if isinstance(error, KeyboardInterrupt) else f"unexpected_{type(error).__name__}")
                    if reason == "interrupted":
                        raise
                    write_new(folder / "stop.json", {"reason": reason})
                    raise StudyStop(reason) from None
                finally:
                    if ledger.pending and (folder / f"1.{ledger.count}.claim").exists():
                        ledger.finish(None)
            reason = result.get("reason")
            if reason is None:
                try:
                    reason = scoring_problem(result["trace"], code)
                except ValueError:
                    write_new(folder / "stop.json", {"reason": "trace_rejected"})
                    raise StudyStop("trace_rejected") from None
            elif reason not in INVALID_SLOT:
                write_new(folder / "stop.json", {"reason": reason})
                if reason not in PROVIDER_FAULTS or tries == TRIES_PER_LAUNCH or number == MAX_TRIES:
                    raise StudyStop(reason)
                time.sleep(RETRY_SECONDS)
                continue
            seal_slot(stage, index, folder, task, arm, reason,
                      facts=result["facts"], trace=result["trace"], public=result["public"])
            break
        else:
            raise StudyStop("slot_tries_exhausted")


def load_slots(stage, mode):
    """Check each sealed slot against the frozen order before using it."""
    slots = []
    for index, (task, arm) in enumerate(schedule(mode), 1):
        slot = read(stage / f"slot-{index:02d}.json")
        if (slot["slot"], slot["task"], slot["arm"]) != (index, task, arm):
            raise StudyStop("sealed_slot_mismatch")
        slots.append(slot)
    return slots


def packet_traces(stage, slots):
    """Invalid slots still get a blinded packet of their statements; their outcome stays invalid."""
    from scoring import packet_trace, statements

    path = stage / "packets.json"
    sources = [digest_file(stage / f"slot-{slot['slot']:02d}.json") for slot in slots]
    if not path.exists():
        write_new(path, {"slots": sources, "traces": [packet_trace(slot) for slot in slots]})
    packets = read(path)
    for slot, trace in zip(slots, packets["traces"], strict=True):
        expected = packet_trace(slot)
        if (statements(trace) != statements(expected) or trace["task"] != expected["task"]
                or (slot["status"] == "valid" and trace != expected)):
            raise StudyStop("packet_mismatch")
    if packets["slots"] != sources or len({trace["trace"] for trace in packets["traces"]}) != len(slots):
        raise StudyStop("packet_mismatch")
    return packets["traces"]


def load_scores(stage, slots):
    """Each score names the exact sealed slots it graded."""
    blocks = []
    for block in range(1, len(slots) // 4 + 1):
        rows = read(stage / f"score-{block:02d}.json")["rows"]
        members = slots[4 * (block - 1):4 * block]
        if [(row["slot"], row["task"], row["arm"], row["slot_sha256"]) for row in rows] != [
                (slot["slot"], slot["task"], slot["arm"], digest_file(stage / f"slot-{slot['slot']:02d}.json")) for slot in members]:
            raise StudyStop("score_mismatch")
        blocks.append({(row["task"], row["arm"]): row["outcome"] for row in rows})
    return blocks


def project(stage, traces, code, reviewer):
    """Bind the exact statements. With no reviewer the result may only be used offline."""
    from scoring import statements

    binding = hashlib.sha256(json.dumps(
        [[trace["trace"], statements(trace)] for trace in traces],
        ensure_ascii=True).encode("ascii")).hexdigest()
    record = stage / "approval.json"

    def once(payload):
        if record.exists():
            if read(record) != {"approved_statements_sha256": binding}:
                raise StudyStop("approval_mismatch")
            return
        with reviewer() as review:
            review(payload)
        write_new(record, {"approved_statements_sha256": binding})

    _, approved = reviewed_projection(traces, once if reviewer is not None else lambda _payload: None,
                                      screen=code["screen"], digest=code["digest"])
    return approved


def grade(stage, slots, traces, approved, resource, key, code, models):
    from azure_custody import decode_response
    from azure_exchange import AzureExchange
    from custody import unpack
    from grader_request import INPUT_LIMIT, OUTPUT_LIMIT, quote
    from scoring import score_block

    seen = accepted(stage, "*.grader-received")

    def transport(folder):
        exchange = None

        def request(role, url, body, bound):
            nonlocal exchange
            if spent(stage, "grader") + bound > limit(stage, "grader"):
                raise StudyStop("grader_budget")
            if exchange is None:
                make_directory(folder)
                exchange = AzureExchange(folder / "requests", resource, key)
            write_new(folder / f"{role}.grader-claim", {"maximum_usd": str(bound)})
            write_new(folder / f"{role}-request.json", body)
            try:
                # The transport numbers its own requests; a resumed block may start at a later grader.
                raw = exchange("ABC"[exchange.attempts], url, body, bound, time.monotonic() + GRADER_SECONDS)
            except (ValueError, HTTPException) as error:
                raise StudyStop(grader_fault(error)) from None
            write_new(folder / f"{role}-response.json", raw)
            text, response_id, usage = decode_response(raw, models)
            repeated = response_id in seen
            if not repeated:
                write_new(folder / f"{role}.grader-received", {"response_id": response_id})
                seen.add(response_id)
            status, charge = folder / f"{role}.grader-status", quote(usage["input_tokens"], usage["output_tokens"])
            if charge > bound:
                write_new(status, {"usage": usage, "maximum_usd": str(charge)})
                raise StudyStop("charge_above_reservation")
            if repeated or usage["input_tokens"] > INPUT_LIMIT or usage["output_tokens"] > OUTPUT_LIMIT:
                raise StudyStop("grader_response")
            # The full claim counts until the judgment itself is accepted and saved.
            return unpack(text), lambda: write_new(status, {"usage": usage, "maximum_usd": str(charge)})

        return request

    for block in range(1, len(slots) // 4 + 1):
        sealed = stage / f"score-{block:02d}.json"
        if sealed.exists():
            continue
        members = slice(4 * (block - 1), 4 * block)

        def saved(role):
            return stage / f"graded-{block:02d}-{role}.txt"

        def unresolved(folder):
            return any(not saved(claim.stem).exists() for claim in folder.glob("*.grader-claim"))

        def no_tries(*_):
            raise StudyStop("grading_tries_exhausted")

        check_earlier(stage.glob(f"grading-{block:02d}-try-*"), unresolved, ("provider", "host", "grader"))
        folders = [folder for number in range(1, MAX_TRIES + 1)
                   if not (folder := stage / f"grading-{block:02d}-try-{number}").exists()][:TRIES_PER_LAUNCH]
        for attempt, folder in enumerate(folders, 1):
            try:
                rows = score_block(slots[members], traces[members], approved, resource, transport(folder), code, saved)
                break
            except Exception as error:
                reason = str(error) if isinstance(error, StudyStop) else f"unexpected_{type(error).__name__}"
                if not folder.exists():
                    # Reaching the cap before anything was asked is not a try.
                    if reason == "grader_budget":
                        raise
                    make_directory(folder)
                write_new(folder / "stop.json", {"reason": reason})
                if reason not in PROVIDER_FAULTS or attempt == len(folders):
                    raise StudyStop(reason) from None
                time.sleep(GRADING_RETRY_SECONDS)
        else:
            # Every reply may already be saved, with only the score missing.
            rows = score_block(slots[members], traces[members], approved, resource, no_tries, code, saved)
        for slot, row in zip(slots[members], rows, strict=True):
            row.update(slot=slot["slot"], slot_sha256=digest_file(stage / f"slot-{slot['slot']:02d}.json"))
        write_new(sealed, {"block": block, "rows": rows})


def run(stage, mode, launch, pin, qualified, credentials, reviewer):
    """One launch. Its receipt holds counts and fixed codes only; text stays in the private slot files."""
    from deployment import keep_deployment
    from measurement_witness import from_seed
    from preflight import agent_route, check_capacity
    from scoring import load_scorer, packet_fits
    from stage_inputs import INPUTS

    resource = credentials.get("AZURE_RESOURCE_NAME")
    code = load_scorer()
    result = {"protocol": PROTOCOL, "mode": mode, "manifest": pin, "status": "stopped", "phase": "capture"}
    total = len(schedule(mode))
    kept = stage.with_name(stage.name.removesuffix(mode) + "deployment.json")
    same_deployment = lambda metadata, model: keep_deployment(kept, metadata, model, write_new)
    try:
        if resource not in (None, qualified["EXPECTED_RESOURCE"]):
            raise StudyStop("resource_not_authorized")
        settle_earlier(stage, mode)
        if len(list(stage.glob("slot-??.json"))) < total:
            remaining = limit(stage, "agent") - spent(stage, "agent")
            if remaining <= 0:
                raise StudyStop("agent_budget")
            capacity = check_capacity(launch / "capacity", pin, qualified, same_deployment, credentials, remaining,
                                      accepted(stage, "*.status"))
            if capacity is None:
                raise StudyStop("capacity_preflight")
            witness = from_seed(INPUTS / "R5/workspace")
            capture(stage, mode, *agent_route(credentials), capacity.alias, code, witness)
        slots = load_slots(stage, mode)
        traces = packet_traces(stage, slots)
        if mode != "study":
            result["phase"] = "gates"
            approved = project(stage, traces, code, None)
            for first in range(0, total, 4):
                fits = packet_fits(traces[first:first + 4], approved, code)
                for slot in slots[first:first + 4]:
                    slot["packet_fits"] = fits
            result.update(qualify(slots), status="complete", slots=[
                {name: slot[name] for name in ("slot", "task", "arm", "try", "calls", "status", "reason", "facts", "agent_usd")}
                for slot in slots])
        else:
            result["phase"] = "approval"
            approved = project(stage, traces, code, reviewer)
            result["phase"] = "grading"
            grade(stage, slots, traces, approved, resource, credentials["AZURE_API_KEY"], code, qualified["SERVING_MODELS"])
            result.update(status="complete", analysis=analyze(load_scores(stage, slots)), guidance={
                task: {arm: [slot["facts"]["guidance"] if slot["facts"] else None for slot in slots
                             if (slot["task"], slot["arm"]) == (task, arm)] for arm in "ab"} for task in ("R2", "R5")})
        result["phase"] = "done"
    except (StudyStop, ReviewStop) as error:
        result["reason"] = str(error)
    except KeyboardInterrupt:
        result["reason"] = "interrupted"
    except OSError as error:
        result["reason"] = f"local_io_{error.errno}"
    except Exception as error:
        result["reason"] = f"unexpected_{type(error).__name__}"
    result.update(slots_sealed=len(list(stage.glob("slot-??.json"))), slots_total=total,
                  blocks_scored=len(list(stage.glob("score-??.json"))), reruns=reruns(stage),
                  agent_usd=str(spent(stage, "agent")), grader_usd=str(spent(stage, "grader")),
                  caps_usd={kind: str(limit(stage, kind)) for kind in CAPS})
    write_new(launch / "result.json", result)
    if result["status"] == "complete":
        write_new(stage / "aggregate.json", result)
    return 0 if result["status"] == "complete" else 1
