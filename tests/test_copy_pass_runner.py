"""Offline, synthetic end-to-end checks for the copy-pass runner and worker contract."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest


RUNNER = Path(__file__).resolve().parents[1] / "benchmarks/scripts/run_copy_pass.py"
WORKER = """#!/usr/bin/env python3
from hashlib import sha256
import json
import os
from pathlib import Path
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
base = json.loads(request["messages"][1]["content"])
assert set(base) == {"state", "fact1", "explanation1", "primary", "secondary"}
text = '{"explanation1":""}'
if mode == "leak":
    text = '{"explanation1":"Edit the copy on this existing screen"}'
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
        worker.write_text(WORKER.replace("AUDIT_ERROR", "False"), encoding="utf-8")
        worker.chmod(0o700)
    calls = tmp_path / "calls.jsonl"

    def invoke(operation, *, pair=None, mode=None):
        argv = [
            sys.executable, str(RUNNER), operation, str(manifest), str(run_dir),
            "--adapter", str(adapter), "--auditor", str(auditor), "--required-mib", "1",
        ]
        if pair is not None:
            argv += ["--pair", str(pair)]
        env = dict(os.environ, COPY_TEST_LOG=str(calls))
        if mode:
            env["COPY_TEST_MODE"] = mode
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
    auditor.write_text(WORKER.replace("AUDIT_ERROR", "True"), encoding="utf-8")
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


def test_two_commands_cannot_launch_the_same_pair(copy_run):
    invoke, _, _, _, _, _, calls = copy_run
    assert invoke("freeze").returncode == 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(invoke, "run-pair", pair=1) for _ in range(2)]
    assert sorted(attempt.result().returncode for attempt in attempts) == [0, 1]
    assert len(calls.read_text().splitlines()) == 2
