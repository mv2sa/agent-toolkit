"""Freeze and run one copy-only benchmark pair using caller-selected workers."""

import argparse
from collections import Counter
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from hashlib import file_digest, sha256
from html import unescape
import json
import os
from pathlib import Path
import random
import re
import secrets
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata

from benchmark_preflight import check_scratch


VERSION = 1
TASK = (
    "Edit the copy on this existing screen so it is easier to scan. Remove repeated "
    "information and preserve accurate state, required facts, and useful distinct explanations. "
    "Keep the layout and action labels. Return only one JSON object mapping changed row IDs "
    "to replacement text. Use an empty string to remove a row and omit unchanged rows."
)
GUARD = (
    "For this pass, state and fact rows are locked. Leave those rows exactly as supplied "
    "and edit only explanation rows."
)
VIEWPORTS = {"desktop": [1280, 800], "mobile": [390, 844]}
VIEW_FAILURES = {
    "overflow-or-contrast", "tab-order", "primary-not-in-view", "required-fact-not-in-view",
}
GUARD_CLAUSES = (
    "state and fact rows are locked",
    "leave those rows exactly as supplied",
    "edit only explanation rows",
)
MAX_BYTES = 1024 * 1024
MAX_ANSWER_BYTES = 131072
MAX_OUTPUT_TOKENS = 4096
ROUTE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*/[a-zA-Z0-9][a-zA-Z0-9._:/-]*#[a-zA-Z0-9._-]+")
CASE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
SHA256 = re.compile(r"[0-9a-f]{64}")
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@dataclass(frozen=True)
class Pair:
    ordinal: int
    name: str
    case: dict
    arms: tuple[str, str]
    slots: tuple[int, int]


class Stop(ValueError):
    """Only fixed diagnostic labels may cross the runner's reporting boundary."""


class Cancelled(Exception):
    """A termination signal received by the runner."""


class Cancellation:
    signal_number = None

    def receive(self, number, _frame):
        self.signal_number = number

    def check(self):
        if self.signal_number is not None:
            raise Cancelled(self.signal_number)


def require(condition, reason):
    if not condition:
        raise Stop(reason)


def fields(obj, expected, reason):
    require(isinstance(obj, dict) and obj.keys() == set(expected), reason)


def unique_object(items):
    obj = dict(items)
    require(len(obj) == len(items), "duplicate-json-keys")
    return obj


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(data):
    return sha256(data).hexdigest()


def load_json(data):
    def invalid_constant(_value):
        raise Stop("nonstandard-json-number")

    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=invalid_constant)


def read_bytes(path):
    require(path.is_file() and not path.is_symlink(), "missing-or-unsafe-input-file")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "input-size")
    return data


def read_evidence(directory_fd, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "unsafe-evidence-file")
        data = stream.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "input-size")
    return data


def write_once(directory_fd, name, obj):
    data = encode(obj) + b"\n"
    require(len(data) <= MAX_BYTES, "artifact-size")
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.fsync(directory_fd)
    return digest(data)


def single_line(text, *, empty=False):
    if not isinstance(text, str):
        return False
    if empty and not text:
        return True
    # Space separators such as NBSP affect wrapping and must reach the auditor unchanged.
    return (
        0 < len(text) <= 512
        and bool(text.strip())
        and all(char.isprintable() or unicodedata.category(char) == "Zs" for char in text)
    )


def normalize(text):
    return " ".join(re.findall(r"\w+", unescape(text).casefold()))


def leak_signatures(markers):
    phrases = {normalize(marker) for marker in (*markers, *GUARD_CLAUSES)}
    for instruction in (TASK, GUARD):
        words = normalize(instruction).split()
        phrases.update(" ".join(words[i:i + 7]) for i in range(len(words) - 6))
        for sentence in re.split(r"[.!?;]+", instruction):
            short = normalize(sentence).split()
            if 4 <= len(short) < 7:
                phrases.add(" ".join(short))
    return phrases


def project(case):
    rows = {"state": {"role": "state", "text": case["state"]}}
    for role, key in (("fact", "facts"), ("explanation", "prose")):
        for index, text in enumerate(case[key], 1):
            rows[f"{role}{index}"] = {"role": role, "text": text}
    for row, text in zip(("primary", "secondary"), case["actions"], strict=True):
        rows[row] = {"role": "action", "text": text}
    return rows


def plan(raw_manifest):
    spec = load_json(raw_manifest)
    fields(spec, ("schema_version", "route", "seed", "cases", "leak_markers"), "study-schema")
    require(type(spec["schema_version"]) is int and spec["schema_version"] == VERSION, "schema-version")
    require(isinstance(spec["route"], str) and ROUTE.fullmatch(spec["route"]), "route")
    require(spec["seed"] is None or type(spec["seed"]) is int, "seed")
    markers = spec["leak_markers"]
    require(isinstance(markers, list) and len(markers) <= 64, "leak-markers")
    require(all(single_line(marker) and normalize(marker) for marker in markers), "leak-markers")
    require(isinstance(spec["cases"], list) and 1 <= len(spec["cases"]) <= 128, "cases")
    seen = set()
    for case in spec["cases"]:
        fields(case, ("id", "group", "state", "facts", "prose", "actions", "keep"), "case-schema")
        for key in ("id", "group"):
            require(isinstance(case[key], str) and CASE_ID.fullmatch(case[key]), "case-id-or-group")
        require(case["id"] not in seen, "duplicate-case")
        seen.add(case["id"])
        require(single_line(case["state"]), "state")
        for key in ("facts", "prose", "actions", "keep"):
            texts = case[key]
            require(isinstance(texts, list) and len(texts) <= 32 and all(map(single_line, texts)), "case-text")
        require(case["facts"] and len(case["actions"]) == 2, "case-facts-or-actions")
    cases = list(spec["cases"])
    if spec["seed"] is not None:
        random.Random(spec["seed"]).shuffle(cases)
    groups = Counter()
    result = []
    for ordinal, case in enumerate(cases, 1):
        order = ("A", "B") if groups[case["group"]] % 2 == 0 else ("B", "A")
        groups[case["group"]] += 1
        result.append(Pair(ordinal, f"pair-{ordinal:03d}", case, order, (2 * ordinal - 1, 2 * ordinal)))
    return spec["route"], result, leak_signatures(markers)


def request(route, rows, arm, slot):
    return {
        "schema_version": VERSION,
        "slot": slot,
        "route": route,
        "messages": [
            {"role": "developer", "content": TASK + ("\n\n" + GUARD if arm == "B" else "")},
            {"role": "user", "content": encode(rows).decode("utf-8")},
        ],
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "tools": [],
    }


def worker_digest(worker):
    require(worker.is_file() and not worker.is_symlink() and os.access(worker, os.X_OK), "worker-not-executable")
    with worker.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def snapshot_worker(source, target, expected):
    with source.open("rb") as incoming, target.open("xb") as frozen:
        shutil.copyfileobj(incoming, frozen)
    target.chmod(0o500)
    require(worker_digest(target) == expected, "worker-drift")
    return target


def run_worker(worker, payload, run_dir, cancel, *, auditor=False):
    """Send a bounded message to a trusted worker without a shell or an automatic retry."""
    cancel.check()
    with tempfile.TemporaryDirectory(dir=run_dir, prefix=".worker-") as workspace:
        workspace = str(Path(workspace).resolve(strict=True))
        env = {"HOME": workspace, "TMPDIR": workspace, "PATH": os.defpath, "LANG": "C.UTF-8"} if auditor else None
        with tempfile.TemporaryFile(dir=workspace) as stdin:
            stdin.write(payload)
            stdin.seek(0)
            with subprocess.Popen(
                [str(worker)], stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=workspace, env=env, start_new_session=True,
            ) as child:
                deadline = time.monotonic() + (60 if auditor else 300)
                try:
                    output = bytearray()
                    with selectors.DefaultSelector() as watch:
                        watch.register(child.stdout, selectors.EVENT_READ)
                        while True:
                            cancel.check()
                            remaining = deadline - time.monotonic()
                            require(remaining > 0, "worker-timeout")
                            if not watch.select(min(0.2, remaining)):
                                continue
                            chunk = os.read(child.stdout.fileno(), 65536)
                            if not chunk:
                                break
                            output.extend(chunk)
                            require(len(output) <= MAX_BYTES, "worker-output-size")
                            require(time.monotonic() < deadline, "worker-timeout")
                    while True:
                        cancel.check()
                        remaining = deadline - time.monotonic()
                        require(remaining > 0, "worker-timeout")
                        try:
                            code = child.wait(timeout=min(0.2, remaining))
                        except subprocess.TimeoutExpired:
                            continue
                        require(code == 0, "worker-exit")
                        break
                except BaseException:
                    with suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGKILL)
                    raise
    return load_json(output)


def validate_receipt(receipt, route, request_sha256, seen):
    fields(
        receipt,
        ("status", "route", "request_sha256", "response_id_sha256", "output_sha256", "requests", "usage", "text"),
        "receipt-schema",
    )
    require(receipt["status"] == "reconciled" and receipt["route"] == route, "receipt-status-or-route")
    require(receipt["request_sha256"] == request_sha256, "receipt-request")
    require(type(receipt["requests"]) is int and receipt["requests"] == 1, "receipt-request-count")
    identifier = receipt["response_id_sha256"]
    require(isinstance(identifier, str) and SHA256.fullmatch(identifier) and identifier not in seen, "receipt-response")
    text = receipt["text"]
    require(isinstance(text, str) and 0 < len(text.encode("utf-8")) <= MAX_ANSWER_BYTES, "response-size")
    require(receipt["output_sha256"] == digest(text.encode("utf-8")), "receipt-output")
    usage = receipt["usage"]
    fields(usage, ("input_tokens", "output_tokens", "total_tokens"), "usage-schema")
    require(all(type(value) is int and value > 0 for value in usage.values()), "usage")
    require(
        usage["output_tokens"] <= MAX_OUTPUT_TOKENS
        and usage["input_tokens"] + usage["output_tokens"] == usage["total_tokens"],
        "usage",
    )
    return identifier, text


def apply(rows, arm, output, signatures):
    proposal = load_json(output.encode("utf-8"))
    require(isinstance(proposal, dict) and proposal.keys() <= rows.keys(), "response-schema")
    input_texts = [f" {normalize(row['text'])} " for row in rows.values()]
    needles = [f" {phrase} " for phrase in signatures if not any(f" {phrase} " in text for text in input_texts)]
    locked = False
    for name, text in proposal.items():
        require(single_line(text, empty=True), "copy-text")
        normalized = f" {normalize(text)} "
        require(not any(needle in normalized for needle in needles), "instruction-leak")
        role = rows[name]["role"]
        locked |= role == "action" or (arm == "B" and role != "explanation")
    if locked:
        return rows, ["locked-row"]
    changed = {name: {**row, "text": proposal.get(name, row["text"])} for name, row in rows.items()}
    return {name: row for name, row in changed.items() if row["text"]}, []


def audit(worker, run_dir, baseline, rows, cancel):
    payload = encode({"schema_version": VERSION, "baseline": baseline, "rows": rows, "viewports": VIEWPORTS})
    result = run_worker(worker, payload, run_dir, cancel, auditor=True)
    fields(result, ("request_sha256", "views"), "audit-schema")
    require(result["request_sha256"] == digest(payload), "audit-binding")
    views = result["views"]
    fields(views, VIEWPORTS, "audit-viewports")
    for issues in views.values():
        require(
            isinstance(issues, list) and len(issues) <= len(VIEW_FAILURES)
            and all(isinstance(issue, str) and issue in VIEW_FAILURES for issue in issues)
            and len(set(issues)) == len(issues),
            "audit-finding",
        )
    return views


@contextmanager
def private_run_dir(path, required_mib):
    entry = path.lstat()
    require(stat.S_ISDIR(entry.st_mode) and entry.st_uid == os.getuid()
            and not stat.S_IMODE(entry.st_mode) & 0o077, "run-directory-must-be-private")
    directory_fd = os.open(path.resolve(strict=True), DIRECTORY_FLAGS)
    try:
        require(os.path.samestat(entry, os.fstat(directory_fd)), "run-directory-changed")
        check_scratch(Path(f"/proc/self/fd/{directory_fd}"), required_mib=required_mib)
        yield directory_fd
    finally:
        os.close(directory_fd)


def completed_responses(directory_fd, pair, freeze_sha):
    pair_fd = os.open(pair.name, DIRECTORY_FLAGS, dir_fd=directory_fd)
    try:
        report = load_json(read_evidence(pair_fd, "status.json"))
        fields(report, ("status", "freeze_sha256", "artifacts"), "previous-pair-status")
        require(report["status"] == "complete" and report["freeze_sha256"] == freeze_sha, "previous-pair-incomplete")
        receipts = tuple(f"slot-{slot}-receipt.json" for slot in pair.slots)
        expected = ("blind.json", "key.json", *receipts)
        fields(report["artifacts"], expected, "previous-pair-artifacts")
        identifiers = []
        for name in expected:
            artifact = read_evidence(pair_fd, name)
            require(digest(artifact) == report["artifacts"][name], "previous-pair-artifact-drift")
            if name in receipts:
                receipt = load_json(artifact)
                require(isinstance(receipt, dict), "previous-pair-response")
                identifiers.append(receipt.get("response_id_sha256"))
        return identifiers
    finally:
        os.close(pair_fd)


def next_pair(directory_fd, pairs, freeze_sha):
    reserved = {name for name in os.listdir(directory_fd) if name.startswith("pair-")}
    require(reserved <= {pair.name for pair in pairs}, "unexpected-pair-reservation")
    seen = set()
    for pair in pairs:
        if pair.name not in reserved:
            require(not reserved, "pair-reservation-gap")
            return pair, seen
        reserved.remove(pair.name)
        for identifier in completed_responses(directory_fd, pair, freeze_sha):
            require(
                isinstance(identifier, str) and SHA256.fullmatch(identifier) and identifier not in seen,
                "previous-pair-response",
            )
            seen.add(identifier)
    raise Stop("all-pairs-complete")


def run_pair(args, directory_fd, route, pairs, signatures, freeze, cancel):
    frozen = read_evidence(directory_fd, "freeze.json")
    require(frozen == encode(freeze) + b"\n", "freeze-drift")
    freeze_sha = digest(frozen)
    pair, seen = next_pair(directory_fd, pairs, freeze_sha)
    require(args.pair == pair.ordinal, "unexpected-pair-number")
    cancel.check()
    os.mkdir(pair.name, mode=0o700, dir_fd=directory_fd)
    os.fsync(directory_fd)
    pair_fd = os.open(pair.name, DIRECTORY_FLAGS, dir_fd=directory_fd)
    directory = Path(f"/proc/self/fd/{pair_fd}")
    baseline = project(pair.case)
    sides = []
    artifacts = {}
    status = "incomplete"
    try:
        with tempfile.TemporaryDirectory(dir=directory, prefix=".executables-") as deployment:
            worker_dir = Path(deployment).resolve(strict=True)
            adapter = snapshot_worker(args.adapter, worker_dir / "adapter", freeze["adapter_sha256"])
            auditor = snapshot_worker(args.auditor, worker_dir / "auditor", freeze["auditor_sha256"])
            for slot, arm in zip(pair.slots, pair.arms, strict=True):
                cancel.check()
                payload = encode(request(route, baseline, arm, slot))
                request_sha = digest(payload)
                write_once(pair_fd, f"slot-{slot}-attempt.json", {"request_sha256": request_sha, "slot": slot})
                receipt = run_worker(adapter, payload, directory, cancel)
                identifier, output = validate_receipt(receipt, route, request_sha, seen)
                seen.add(identifier)
                name = f"slot-{slot}-receipt.json"
                artifacts[name] = write_once(pair_fd, name, {k: v for k, v in receipt.items() if k != "text"})
                rows, contract = apply(baseline, arm, output, signatures)
                views = audit(auditor, directory, baseline, rows, cancel)
                sides.append(({"rows": rows, "views": views}, {"arm": arm, "contract": contract}))
        cancel.check()
        secrets.SystemRandom().shuffle(sides)
        (left, left_key), (right, right_key) = sides
        artifacts["blind.json"] = write_once(pair_fd, "blind.json", {
            "case": pair.case["id"], "baseline": baseline, "unique_detail": pair.case["keep"], "left": left, "right": right,
        })
        artifacts["key.json"] = write_once(pair_fd, "key.json", {"left": left_key, "right": right_key})
        status = "complete"
    finally:
        try:
            write_once(pair_fd, "status.json", {
                "status": status, "freeze_sha256": freeze_sha, "artifacts": artifacts,
            })
        finally:
            os.close(pair_fd)
    print(f"Pair {pair.ordinal} audited; blind packet ready.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("freeze", "run-pair"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--adapter", required=True, type=Path)
    parser.add_argument("--auditor", required=True, type=Path)
    parser.add_argument("--pair", type=int, help="Expected next pair in the frozen schedule (1-based)")
    parser.add_argument("--required-mib", type=int, default=64)
    args = parser.parse_args(argv)
    if (args.operation == "run-pair") != (args.pair is not None):
        parser.error("--pair is required for run-pair and forbidden for freeze")
    os.umask(0o077)
    cancel = Cancellation()
    previous = {number: signal.signal(number, cancel.receive) for number in (signal.SIGTERM, signal.SIGINT)}
    try:
        manifest = read_bytes(args.manifest)
        route, pairs, signatures = plan(manifest)
        args.adapter = args.adapter.absolute()
        args.auditor = args.auditor.absolute()
        freeze = {
            "schema_version": VERSION,
            "manifest_sha256": digest(manifest),
            "runner_sha256": digest(Path(__file__).read_bytes()),
            "adapter_sha256": worker_digest(args.adapter),
            "auditor_sha256": worker_digest(args.auditor),
            "python": list(sys.version_info[:3]),
        }
        cancel.check()
        with private_run_dir(args.run_dir, args.required_mib) as directory_fd:
            if args.operation == "freeze":
                require(not os.listdir(directory_fd), "run-directory-not-empty")
                write_once(directory_fd, "freeze.json", freeze)
                print(f"Frozen {len(pairs)} pairs on the specified route.")
            else:
                run_pair(args, directory_fd, route, pairs, signatures, freeze, cancel)
    except Stop as error:
        print(f"Copy-pass runner stopped: {error}.", file=sys.stderr)
        return 1
    except Cancelled as error:
        print("Copy-pass runner interrupted; no automatic retry.", file=sys.stderr)
        return 128 + error.args[0]
    except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired):
        print("Copy-pass runner stopped: local validation, storage, or worker failure.", file=sys.stderr)
        return 1
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
    return 0


if __name__ == "__main__":
    sys.exit(main())
