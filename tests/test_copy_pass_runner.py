"""Offline, synthetic end-to-end checks for the copy-pass runner and worker contract."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys

import pytest


RUNNER = Path(__file__).resolve().parents[1] / "benchmarks/scripts/run_copy_pass.py"
WORKER = """
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import sys

raw = sys.stdin.buffer.read()
request = json.loads(raw)
binding = sha256(raw).hexdigest()
if "viewports" in request:
    assert "COPY_TEST_LOG" not in os.environ
    assert request["viewports"] == {"desktop": [1280, 800], "mobile": [390, 844]}
    assert "unique_detail" not in request and "arm" not in request
    views = {"desktop": [], "mobile": []}
    if "fact1" not in request["rows"]:
        views = {"desktop": ["required-fact-not-in-view"], "mobile": ["required-fact-not-in-view"]}
    if AUDIT_ERROR:
        views.pop("mobile")
    print(json.dumps({"views": views, "request_sha256": binding}))
    sys.exit()

assert request["tools"] == [] and request["max_output_tokens"] == 4096
slot = request["slot"]
mode = os.environ.get("COPY_TEST_MODE")
with Path(os.environ["COPY_TEST_LOG"]).open("a") as log:
    log.write(json.dumps(request) + "\\n")
if mode == "worker-error":
    print("synthetic private worker message", file=sys.stderr)
    sys.exit(3)
if mode == "wait-for-cancel":
    with Path(os.environ["COPY_TEST_READY"]).open("w") as ready:
        ready.write(f"{os.getpid()} {os.getppid()}\\n")
    signal.pause()
if mode == "replace-workers" and slot == 1:
    for name in ("COPY_TEST_ADAPTER", "COPY_TEST_AUDITOR"):
        original = Path(os.environ[name])
        update = original.with_suffix(".update")
        update.write_text(f"#!{sys.executable}\\nraise SystemExit(3)\\n")
        update.chmod(0o700)
        update.replace(original)
base = json.loads(request["messages"][1]["content"])
assert set(base) == {"state", "fact1", "explanation1", "primary", "secondary"}
text = '{"explanation1":""}'
if mode == "leak":
    text = '{"explanation1":"Edit the copy on this existing screen"}'
elif mode == "guard-echo":
    text = '{"explanation1":"State and fact rows are locked."}'
elif mode == "short-task-echo":
    text = '{"explanation1":"Keep the layout and action labels."}'
elif mode == "inline-spaces":
    text = json.dumps({"explanation1": "Display 10\\u00a0MB or 10\\u202fMB."})
elif mode == "line-break":
    text = json.dumps({"explanation1": "First line.\\nSecond line."})
elif mode == "control-character":
    text = json.dumps({"explanation1": "Unexpected\\u202e control."})
elif mode == "unknown":
    text = '{"unexpected":"Synthetic text"}'
elif mode == "duplicate-key":
    text = '{"explanation1":"","explanation1":"Synthetic text"}'
elif mode == "task-fail":
    guarded = "state and fact rows are locked" in request["messages"][0]["content"]
    text = '{"state":""}' if guarded else '{"fact1":""}'
elif mode == "ordinary-action-edit":
    guarded = "state and fact rows are locked" in request["messages"][0]["content"]
    text = '{"explanation1":""}' if guarded else '{"primary":"Synthetic action"}'
receipt = {
    "status": "reconciled",
    "route": request["route"],
    "request_sha256": binding,
    "response_id_sha256": sha256(str(1 if mode == "reuse-response" else slot).encode()).hexdigest(),
    "requests": 1,
    "output_sha256": sha256(text.encode()).hexdigest(),
    "text": text,
    "usage": {"input_tokens": 12, "output_tokens": 8, "total_tokens": 20},
}
if mode == "wrong-route":
    receipt["route"] = "other/synthetic#test"
elif mode == "extra-request":
    receipt["requests"] = 2
elif mode == "bad-binding":
    receipt["request_sha256"] = "0" * 64
elif mode == "bad-output":
    receipt["output_sha256"] = "0" * 64
elif mode == "bad-usage":
    receipt["usage"]["total_tokens"] = 21
print(json.dumps(receipt))
"""


def worker_source(*, audit_error=False):
    return f"#!{sys.executable}\n" + WORKER.replace("AUDIT_ERROR", str(audit_error))


def read_json(path):
    return json.loads(path.read_bytes())


@pytest.fixture
def copy_run(tmp_path):
    spec = {
        "schema_version": 1,
        "route": "fixture/synthetic#test",
        "seed": None,
        "leak_markers": ["synthetic marker for another case"],
        "cases": [
            {
                "id": f"fixture-{index}",
                "group": "status",
                "state": "Synthetic operation completed.",
                "facts": ["The result remains on the device."],
                "prose": ["The synthetic operation has now completed."],
                "actions": ["Open result", "Close"],
                "keep": ["assessor-only synthetic field"],
            }
            for index in (1, 2)
        ],
    }
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(spec), encoding="utf-8")
    run_dir = tmp_path / "private"
    run_dir.mkdir(mode=0o700)
    adapter = tmp_path / "adapter"
    auditor = tmp_path / "auditor"
    for worker in (adapter, auditor):
        worker.write_text(worker_source(), encoding="utf-8")
        worker.chmod(0o700)
    calls = tmp_path / "calls.jsonl"

    def invoke(operation, *, pair=None, mode=None, background=False, ready=None):
        argv = [
            sys.executable, str(RUNNER), operation, str(manifest), str(run_dir),
            "--adapter", str(adapter), "--auditor", str(auditor), "--required-mib", "1",
        ]
        if pair is not None:
            argv += ["--pair", str(pair)]
        env = dict(os.environ, COPY_TEST_LOG=str(calls), COPY_TEST_ADAPTER=str(adapter), COPY_TEST_AUDITOR=str(auditor))
        if mode:
            env["COPY_TEST_MODE"] = mode
        if ready is not None:
            env["COPY_TEST_READY"] = str(ready)
        if background:
            return subprocess.Popen(argv, cwd=tmp_path, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return subprocess.run(argv, cwd=tmp_path, env=env, text=True, capture_output=True, timeout=15)

    return invoke, spec, manifest, run_dir, adapter, auditor, calls


def test_runner_freezes_matched_pairs_and_writes_blinded_packets(copy_run):
    invoke, spec, _, run_dir, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    assert invoke("run-pair", pair=2).returncode == 1
    assert not calls.exists()
    for pair in (1, 2):
        result = invoke("run-pair", pair=pair)
        assert result.returncode == 0, result.stderr
    assert invoke("run-pair", pair=1).returncode == 1

    observed = [json.loads(line) for line in calls.read_text().splitlines()]
    assert [item["slot"] for item in observed] == [1, 2, 3, 4]
    assert {item["route"] for item in observed} == {spec["route"]}
    for left, right in zip(observed[::2], observed[1::2], strict=True):
        assert left["messages"][1] == right["messages"][1]
        assert "assessor-only" not in json.dumps([left, right])
    assert ["state and fact rows are locked" in slot["messages"][0]["content"] for slot in observed] == [
        False, True, True, False,
    ]

    for number in (1, 2):
        pair = run_dir / f"pair-{number:03d}"
        packet = read_json(pair / "blind.json")
        key = read_json(pair / "key.json")
        assert set(packet) == {"case", "baseline", "unique_detail", "left", "right"}
        assert {entry["arm"] for entry in key.values()} == {"A", "B"}
        assert all(entry["contract"] == [] for entry in key.values())
        for side in packet["left"], packet["right"]:
            assert set(side) == {"rows", "views"}
            assert "explanation1" not in side["rows"]
            assert side["views"] == {"desktop": [], "mobile": []}
        assert read_json(pair / "status.json")["status"] == "complete"
        assert (pair / "blind.json").stat().st_mode & 0o077 == 0
        receipt = read_json(pair / f"slot-{number * 2}-receipt.json")
        assert "text" not in receipt
        assert receipt["output_sha256"] == hashlib.sha256(b'{"explanation1":""}').hexdigest()


@pytest.mark.parametrize(
    ("mode", "failure"),
    [
        ("wrong-route", "receipt-status-or-route"),
        ("extra-request", "receipt-request-count"),
        ("bad-binding", "receipt-request"),
        ("bad-output", "receipt-output"),
        ("bad-usage", "usage"),
        ("leak", "instruction-leak"),
        ("guard-echo", "instruction-leak"),
        ("short-task-echo", "instruction-leak"),
        ("line-break", "copy-text"),
        ("control-character", "copy-text"),
        ("unknown", "response-schema"),
        ("duplicate-key", "duplicate-json-keys"),
        ("worker-error", "worker-exit"),
    ],
)
def test_invalid_evidence_stops_before_second_slot_and_cannot_be_retried(copy_run, mode, failure):
    invoke, _, _, run_dir, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    result = invoke("run-pair", pair=1, mode=mode)
    assert result.returncode == 1 and failure in result.stderr
    assert "synthetic private worker message" not in result.stderr
    assert len(calls.read_text().splitlines()) == 1
    pair = run_dir / "pair-001"
    assert read_json(pair / "status.json")["status"] == "incomplete"
    assert not (pair / "blind.json").exists()
    assert invoke("run-pair", pair=1).returncode == 1
    assert invoke("run-pair", pair=2).returncode == 1
    assert len(calls.read_text().splitlines()) == 1


def test_short_task_sentence_already_present_in_screen_is_not_a_leak(copy_run):
    invoke, spec, manifest, run_dir, _, _, _ = copy_run
    original = "Keep the layout and action labels."
    spec["cases"][0]["facts"] = [original]
    manifest.write_text(json.dumps(spec), encoding="utf-8")
    assert invoke("freeze").returncode == 0
    result = invoke("run-pair", pair=1, mode="short-task-echo")
    assert result.returncode == 0, result.stderr
    packet = read_json(run_dir / "pair-001/blind.json")
    assert packet["left"]["rows"]["explanation1"]["text"] == original
    assert packet["right"]["rows"]["explanation1"]["text"] == original


def test_nonbreaking_spaces_survive_in_manifest_and_proposed_copy(copy_run):
    invoke, spec, manifest, run_dir, _, _, calls = copy_run
    fact = "Reserve 10\u00a0MB of space."
    replacement = "Display 10\u00a0MB or 10\u202fMB."
    spec["cases"][0]["facts"] = [fact]
    manifest.write_text(json.dumps(spec), encoding="utf-8")
    assert invoke("freeze").returncode == 0
    result = invoke("run-pair", pair=1, mode="inline-spaces")
    assert result.returncode == 0, result.stderr
    packet = read_json(run_dir / "pair-001/blind.json")
    assert packet["baseline"]["fact1"]["text"] == fact
    for side in ("left", "right"):
        assert packet[side]["rows"]["explanation1"]["text"] == replacement
    for call in calls.read_text().splitlines():
        assert json.loads(json.loads(call)["messages"][1]["content"])["fact1"]["text"] == fact


@pytest.mark.parametrize(("mode", "locked_arm"), [("task-fail", "B"), ("ordinary-action-edit", "A")])
def test_runner_preserves_valid_task_failures_without_revealing_arms(copy_run, mode, locked_arm):
    invoke, _, _, run_dir, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    result = invoke("run-pair", pair=1, mode=mode)
    assert result.returncode == 0, result.stderr
    assert len(calls.read_text().splitlines()) == 2
    pair = run_dir / "pair-001"
    packet, key = read_json(pair / "blind.json"), read_json(pair / "key.json")
    assert all(set(packet[side]) == {"rows", "views"} for side in ("left", "right"))
    assert "locked-row" not in (pair / "blind.json").read_text()
    contracts = {entry["arm"]: entry["contract"] for entry in key.values()}
    assert contracts == {arm: ["locked-row"] if arm == locked_arm else [] for arm in ("A", "B")}
    if mode == "task-fail":
        ordinary = next(side for side, entry in key.items() if entry["arm"] == "A")
        assert packet[ordinary]["views"] == {
            "desktop": ["required-fact-not-in-view"], "mobile": ["required-fact-not-in-view"],
        }
    assert read_json(pair / "status.json")["status"] == "complete"


@pytest.mark.parametrize("changed", ["manifest", "adapter", "auditor"])
def test_runner_refuses_drift_before_starting_a_worker(copy_run, changed):
    invoke, _, manifest, _, adapter, auditor, calls = copy_run
    assert invoke("freeze").returncode == 0
    with {"manifest": manifest, "adapter": adapter, "auditor": auditor}[changed].open("ab") as stream:
        stream.write(b"\n")
    result = invoke("run-pair", pair=1)
    assert result.returncode == 1 and "freeze-drift" in result.stderr
    assert not calls.exists()


def test_missing_viewport_stops_the_pair(copy_run):
    invoke, _, _, run_dir, _, auditor, calls = copy_run
    auditor.write_text(worker_source(audit_error=True), encoding="utf-8")
    assert invoke("freeze").returncode == 0
    result = invoke("run-pair", pair=1)
    assert result.returncode == 1 and "audit-viewports" in result.stderr
    assert len(calls.read_text().splitlines()) == 1
    assert not (run_dir / "pair-001/blind.json").exists()


def test_runner_rejects_a_response_reused_across_pairs(copy_run):
    invoke, _, _, _, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    assert invoke("run-pair", pair=1).returncode == 0
    result = invoke("run-pair", pair=2, mode="reuse-response")
    assert result.returncode == 1 and "receipt-response" in result.stderr
    assert len(calls.read_text().splitlines()) == 3


def test_runner_refuses_a_changed_preceding_pair_packet(copy_run):
    invoke, _, _, run_dir, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    assert invoke("run-pair", pair=1).returncode == 0
    (run_dir / "pair-001/blind.json").write_text("{}\n", encoding="utf-8")
    result = invoke("run-pair", pair=2)
    assert result.returncode == 1 and "previous-pair-artifact-drift" in result.stderr
    assert len(calls.read_text().splitlines()) == 2


@pytest.mark.parametrize(("reservation", "diagnostic"), [
    ("pair-002", "pair-reservation-gap"),
    ("pair-999", "unexpected-pair-reservation"),
])
def test_runner_refuses_out_of_schedule_reservations(copy_run, reservation, diagnostic):
    invoke, _, _, run_dir, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    (run_dir / reservation).mkdir()
    result = invoke("run-pair", pair=1)
    assert result.returncode == 1 and diagnostic in result.stderr
    assert not calls.exists()


def test_runner_does_not_follow_symlinks_to_preceding_evidence(copy_run, tmp_path):
    invoke, _, _, run_dir, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    assert invoke("run-pair", pair=1).returncode == 0
    packet = run_dir / "pair-001/blind.json"
    other = tmp_path / "copied-packet.json"
    packet.rename(other)
    packet.symlink_to(other)
    assert invoke("run-pair", pair=2).returncode == 1
    assert len(calls.read_text().splitlines()) == 2


def test_two_commands_cannot_launch_the_same_pair(copy_run):
    invoke, _, _, _, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(invoke, "run-pair", pair=1) for _ in range(2)]
    assert sorted(attempt.result().returncode for attempt in attempts) == [0, 1]
    assert len(calls.read_text().splitlines()) == 2


def test_pair_keeps_the_frozen_workers_when_the_operator_redeploys_them(copy_run):
    invoke, _, _, run_dir, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    result = invoke("run-pair", pair=1, mode="replace-workers")
    assert result.returncode == 0, result.stderr
    assert read_json(run_dir / "pair-001/status.json")["status"] == "complete"
    result = invoke("run-pair", pair=2)
    assert result.returncode == 1 and "freeze-drift" in result.stderr
    assert len(calls.read_text().splitlines()) == 2


def test_stale_and_competing_calls_cannot_advance_an_interrupted_pair(copy_run, tmp_path):
    invoke, spec, manifest, run_dir, _, _, calls = copy_run
    spec["cases"].append({**spec["cases"][-1], "id": "fixture-3"})
    manifest.write_text(json.dumps(spec), encoding="utf-8")
    assert invoke("freeze").returncode == 0
    assert invoke("run-pair", pair=1).returncode == 0
    ready = tmp_path / "worker-ready"
    os.mkfifo(ready, 0o600)
    fd = os.open(ready, os.O_RDWR | os.O_NONBLOCK)
    runners = [invoke("run-pair", pair=2, mode="wait-for-cancel", background=True, ready=ready) for _ in range(2)]
    stale = invoke("run-pair", pair=1, background=True)
    pid = None
    try:
        assert select.select([fd], [], [], 10)[0], "worker did not report readiness"
        pid, parent = map(int, os.read(fd, 64).split())
        winner = next(runner for runner in runners if runner.pid == parent)
        loser = next(runner for runner in runners if runner.pid != parent)
        loser.communicate(timeout=5)
        stale.communicate(timeout=5)
        assert loser.returncode == stale.returncode == 1
        winner.terminate()
        _, stderr = winner.communicate(timeout=5)
        assert winner.returncode == 128 + signal.SIGTERM, stderr
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
        pid = None
    finally:
        os.close(fd)
        for runner in [*runners, stale]:
            if runner.poll() is None:
                runner.kill()
                runner.communicate(timeout=5)
        if pid is not None:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
    assert sorted(path.name for path in run_dir.glob("pair-*")) == ["pair-001", "pair-002"]
    assert read_json(run_dir / "pair-002/status.json")["status"] == "incomplete"
    assert sorted(path.name for path in (run_dir / "pair-002").glob("*-attempt.json")) == ["slot-3-attempt.json"]
    for pair in (1, 2, 3):
        assert invoke("run-pair", pair=pair).returncode == 1
    assert [json.loads(call)["slot"] for call in calls.read_text().splitlines()] == [1, 2, 3]


def test_runner_refuses_a_symlink_run_directory_before_writing(copy_run):
    invoke, _, _, run_dir, _, _, calls = copy_run
    actual = run_dir.with_name("actual")
    run_dir.rename(actual)
    run_dir.symlink_to(actual)
    result = invoke("freeze")
    assert result.returncode == 1 and "run-directory-must-be-private" in result.stderr
    assert not list(actual.iterdir()) and not calls.exists()
