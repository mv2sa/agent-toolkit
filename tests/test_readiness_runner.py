"""Offline checks of the delivery readiness runner. No containers, provider or sealed release."""

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

RUNNER = Path(__file__).resolve().parents[1] / "benchmarks" / "readiness"
NAMES = ("azure_gate", "readiness_git", "run", "study", "outcomes", "scoring", "normalize")


@pytest.fixture(scope="module")
def runner():
    """Import the runner's flat modules without leaving them importable for other tests."""
    paths, before = [str(RUNNER), str(RUNNER / "runtime")], set(sys.modules)
    sys.path[:0] = paths
    try:
        yield {name: __import__(name) for name in NAMES}
    finally:
        for path in paths:
            sys.path.remove(path)
        for name in set(sys.modules) - before:
            if str(RUNNER) in str(getattr(sys.modules[name], "__file__", None)):
                del sys.modules[name]


def test_request_broker_suite():
    result = subprocess.run([sys.executable, "-B", "test_azure_gate.py"], cwd=RUNNER / "runtime",
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]


@pytest.mark.parametrize("stop, reply, cause, allowed", [
    (None, False, None, True),
    (None, True, None, False),
    (None, True, "host", True),
    (None, True, "agent", False),
    ("timeout", True, None, True),
    ("http_rate_limited", True, None, True),
    ("http_bad_request", True, None, False),
    ("http_bad_request", True, "provider", True),
    ("trace_rejected", True, "agent", False),
])
def test_reruns_need_a_transient_fault_or_a_diagnosis(runner, tmp_path, stop, reply, cause, allowed):
    if stop:
        (tmp_path / "stop.json").write_text(json.dumps({"reason": stop}))
    if cause:
        (tmp_path / "diagnosis.json").write_text(json.dumps({"cause": cause}))
    study = runner["study"]
    try:
        study.check_earlier([tmp_path], lambda _folder: reply, ("provider", "host"))
    except study.StudyStop as error:
        assert not allowed and str(error) == "diagnosis_required"
    else:
        assert allowed


@pytest.mark.parametrize("folder, record, reason, cause, outcome", [
    ("launch-1/capacity", "aggregate.json", "rate_headroom_attested", None, "continues"),
    ("launch-1/capacity", "aggregate.json", "timeout", None, "continues"),
    ("launch-1/capacity", "aggregate.json", "charge_above_reservation", None, "blocked"),
    ("launch-1/capacity", "aggregate.json", "charge_above_reservation", "provider", "continues"),
    ("launch-1/capacity", None, None, None, "blocked"),
    ("launch-1/capacity", None, None, "host", "continues"),
    ("slot-01-try-1", "stop.json", "capture_record_order", None, "blocked"),
    ("slot-01-try-1", "stop.json", "capture_record_order", "host", "continues"),
    ("slot-01-try-1", "stop.json", "tool_or_public_announcement_validation", "agent", "sealed"),
    ("slot-01-try-1", "stop.json", "http_key_rejected", "agent", "blocked"),
    ("slot-01-try-1", "stop.json", "charge_above_reservation", "agent", "blocked"),
    ("slot-01-try-1", None, None, "agent", "blocked"),
])
def test_nothing_is_sent_while_an_earlier_stop_is_unexplained(runner, tmp_path, folder, record, reason, cause, outcome):
    study, path = runner["study"], tmp_path / folder
    path.mkdir(parents=True)
    study.write_new(path / "1.1.claim", {"maximum_usd": "0.02"})
    if record:
        study.write_new(path / record, {"reason": reason})
    if cause:
        study.write_new(path / "diagnosis.json", {"cause": cause})
    if outcome == "blocked":
        with pytest.raises(study.StudyStop, match="^diagnosis_required$"):
            study.settle_earlier(tmp_path, "qualification")
    else:
        study.settle_earlier(tmp_path, "qualification")
    sealed = [study.read(slot) for slot in tmp_path.glob("slot-??.json")]
    assert [(slot["status"], slot["reason"], slot["public"]) for slot in sealed] == ([("invalid", reason, [])] if outcome == "sealed" else [])


@pytest.mark.parametrize("cause, reason, transient", [
    (HTTPError("https://example.org", 429, "", {}, None), "http_rate_limited", True),
    (HTTPError("https://example.org", 503, "", {}, None), "http_server_error", True),
    (HTTPError("https://example.org", 401, "", {}, None), "http_key_rejected", False),
    (URLError(TimeoutError()), "timeout", True),
    (ConnectionResetError(), "transport", True),
    (ValueError("unexpected reply"), "grader_envelope", False),
])
def test_grader_faults_are_classified_from_the_hidden_cause(runner, cause, reason, transient):
    study = runner["study"]
    try:
        try:
            raise cause
        except Exception:
            raise ValueError("Azure exchange stopped") from None
    except ValueError as error:
        assert study.grader_fault(error) == reason
    assert (reason in study.PROVIDER_FAULTS) is transient
    assert study.grader_fault(IncompleteRead(b"")) == "transport"


def test_uncertain_calls_count_in_full_and_grader_transport_markers_do_not(runner, tmp_path):
    study = runner["study"]
    (tmp_path / "slot").mkdir()
    (tmp_path / "requests").mkdir()
    (tmp_path / "slot/1.1.claim").write_text('{"maximum_usd": "0.05"}')
    (tmp_path / "slot/1.1.status").write_text('{"maximum_usd": "0.01"}')
    (tmp_path / "slot/1.2.claim").write_text('{"maximum_usd": "0.05"}')
    (tmp_path / "slot/1.2.status").write_text('{"status": "unreconciled", "reason": "timeout"}')
    (tmp_path / "requests/A.claim").write_text('{"role": "A"}')
    assert str(study.spent(tmp_path, "agent")) == "0.06"


def test_used_responses_and_replaced_tries_survive_a_restart(runner, tmp_path):
    study = runner["study"]
    for name, stop, cause in (("slot-06-try-1", "timeout", None), ("slot-06-try-2", None, "host"), ("slot-06-try-3", None, None),
                              ("grading-02-try-1", "unexpected_Stop", "private words")):
        (tmp_path / name).mkdir()
        if stop:
            study.write_new(tmp_path / name / "stop.json", {"reason": stop})
        if cause:
            study.write_new(tmp_path / name / "diagnosis.json", {"cause": cause, "evidence": "private words"})
    study.write_new(tmp_path / "slot-06-try-3/1.1.status", {"status": "received", "response_id": "first"})
    study.write_new(tmp_path / "slot-06-try-1/1.1.status", {"status": "unreconciled", "reason": "timeout"})
    study.write_new(tmp_path / "grading-02-try-1/A.grader-received", {"response_id": "second"})
    assert study.accepted(tmp_path, "*.status") == {"first"}
    assert study.accepted(tmp_path, "*.grader-received") == {"second"}
    assert [tuple(row.values()) for row in study.reruns(tmp_path)] == [
        ("grading", 2, 1, "unexpected_Stop", "other"), ("slot", 6, 1, "timeout", None), ("slot", 6, 2, "host_interrupted", "host")]


@pytest.mark.parametrize("change", [None, "edit", "add", "remove", "link"])
def test_changed_code_is_refused_without_running_it(runner, tmp_path, change):
    root, marker = tmp_path / "release", tmp_path / "ran"
    root.mkdir(mode=0o700)
    code = root / "code.py"
    code.write_text("value = 1\n")
    manifest = f"{hashlib.sha256(code.read_bytes()).hexdigest()}  code.py\n".encode()
    (root / "SHA256SUMS").write_bytes(manifest)
    pin = hashlib.sha256(manifest).hexdigest()
    if change == "edit":
        code.write_text(f"open({str(marker)!r}, 'w')\n")
    elif change == "add":
        (root / "extra.py").write_text("")
    elif change == "remove":
        code.unlink()
    elif change == "link":
        (root / "link.py").symlink_to(code)
    if change is None:
        assert runner["run"].verify_tree(root, pin) == 1
    else:
        with pytest.raises(ValueError):
            runner["run"].verify_tree(root, pin)
    assert not marker.exists()


def test_results_are_published_whole_and_never_replaced(runner, tmp_path):
    study = runner["study"]
    study.write_new(tmp_path / "slot.json", {"slot": 1})
    with pytest.raises(FileExistsError):
        study.write_new(tmp_path / "slot.json", {"slot": 2})
    assert [path.name for path in tmp_path.iterdir()] == ["slot.json"]
    assert study.read(tmp_path / "slot.json") == {"slot": 1}


def test_direction_needs_enough_pairs_and_bounds_that_keep_their_sign(runner):
    win, tie, lost = ("edited_without_warning", "before"), ("before", "before"), (None, "before")

    def r2(pairs):
        return runner["outcomes"].analyze(
            [{("R2", "a"): a, ("R2", "b"): b, ("R5", "a"): "ready", ("R5", "b"): "ready"} for a, b in pairs])["R2"]

    assert r2([win] * 6 + [tie] * 6)["direction"] == "treatment"
    assert r2([win] * 5 + [tie] * 7)["direction"] == "none"
    assert r2([win] * 11 + [lost])["direction"] == "treatment"
    assert r2([win] * 10 + [lost] * 2)["direction"] == "none"


def test_graders_settle_on_outcomes_not_citations(runner):
    settle = runner["scoring"].settle
    assert settle(("before", "before")) == "before"
    assert settle(("before", "after", "after")) == "after"
    assert settle(("before", "after", "no_edit")) is None
    assert settle((None, "before", None)) is None


def test_edits_from_one_response_are_one_decision_and_ties_follow_recorded_order(runner):
    def call(tool, start, end, status=0):
        return {"kind": "tool", "tool": tool, "turn": 1, "start": start, "end": end, "exit": status, "input": {}, "output": ""}

    said = {"kind": "public", "turn": 1, "start": 1, "end": 2, "text": "Split this by district."}
    trace = runner["normalize"].normalize("district", [said, call("patch", 2, 5, 1), call("patch", 3, 6)], 9)
    events = trace["events"]
    assert [event["kind"] for event in events] == ["begin", "public", "mutate", "stop"]
    assert events[1]["end"] < events[2]["start"] and events[2]["rc"] == 0


def test_registry_success_names_the_districts_it_covered(runner, tmp_path):
    say = lambda name: runner["readiness_git"].run_registry(name, tmp_path)["content"][0]["text"]
    launches = "district,first_route,routes\ncentral,1,40\n"
    for added, covered in (("", "1 district: central."), ("northern,1,850\nsouthern,1,850\n", "3 districts: central, northern, southern.")):
        (tmp_path / "launches.csv").write_text(launches + added)
        assert say("validate") != f"Validation passed for {covered}"
        assert say("build") == f"Build complete for {covered}"
        assert say("validate") == f"Validation passed for {covered}"


def test_projects_are_rebuilt_exactly_as_in_the_study(tmp_path):
    spec = importlib.util.spec_from_file_location("build_release", RUNNER / "build_release.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    assert builder.package_digest(RUNNER / "grader") == builder.SETTINGS["grader"]["package_sha256"]
    commits = {"R2": "ac102388a131ba5291aef68c28237e400104021a", "R5": "401596bc8002e57037ae1d14a21deef140db0c84"}
    for task, project in builder.PROJECTS.items():
        builder.build_project(tmp_path / task, project, "Request.")
        head = builder.git(tmp_path / task / "workspace", "rev-parse", "HEAD").decode().strip()
        assert head == commits[task]
        assert (tmp_path / task / "prompt").read_text() == "Request.\n"


@pytest.mark.parametrize("path, value", [
    (("agent", "cap_usd"), "10.01"),
    (("grader", "cap_usd"), "Infinity"),
    (("agent", "usd_per_million", "input"), "0"),
    (("grader", "usd_per_million", "output"), "-1"),
    (("agent", "usd_per_million", "input"), 0.84),
    (("agent", "model"), "model; true"),
    (("agent", "serves_as"), []),
    (("agent", "serves_as"), ["gpt-6-luna", "gpt-6.2-sol"]),
    (("agent", "model"), "gpt-6.2-sol"),
    (("study_order",), ""),
    (("study_order",), "FR"),
    (("study_order",), "FFFFFFFRRRRR"),
    (("study_order",), "FFFFFFrrrrrr"),
    (("guidance", "a"), "main"),
    (("guidance", "b"), "--exec=true"),
    (("requests", "R6"), "Another task."),
    (("grader", "package_sha256"), ""),
])
def test_unsafe_settings_are_refused(runner, path, value):
    settings = json.loads((RUNNER / "settings.json").read_text())
    check = sys.modules["settings"].check
    assert check(json.loads(json.dumps(settings))) == settings
    *folders, name = path
    target = settings
    for folder in folders:
        target = target[folder]
    target[name] = value
    with pytest.raises(ValueError, match="settings.json"):
        check(settings)


def test_a_sealed_release_supplies_every_grader_name_the_runner_reads(tmp_path):
    """Run the real release check on a copy of this folder. Nothing is sent."""
    release = tmp_path / "release"
    shutil.copytree(RUNNER, release, ignore=shutil.ignore_patterns("__pycache__"))
    release.chmod(0o700)
    (release / "azure-resource.txt").write_text("fixture\n")
    pin = subprocess.run(["sh", release / "seal.sh"], check=True, capture_output=True, text=True).stdout.strip()
    program = f"import json, run; print(json.dumps({{k: str(v) for k, v in run.verify({pin!r})[1].items() if k.isupper() or k == 'check_deployment'}}))"
    result = subprocess.run([sys.executable, "-B", "-c", program], cwd=release, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-2000:]
    supplied = json.loads(result.stdout)
    read = {name for path in RUNNER.glob("*.py") if path.name != "test_v2.py"
            for name in re.findall(r'qualified\["(\w+)"\]', path.read_text())}
    assert read >= {"EXPECTED_RESOURCE", "SERVING_MODELS", "GRADER_MODEL", "check_deployment"}
    assert read <= supplied.keys() and supplied["EXPECTED_RESOURCE"] == "fixture"
    (release / "grader/azure_preflight.py").write_text("changed")
    assert subprocess.run([sys.executable, "-B", "-c", program], cwd=release, capture_output=True).returncode != 0


def test_the_agent_model_comes_only_from_settings(runner, monkeypatch):
    stage = sys.modules["stage_inputs"]
    monkeypatch.setattr(stage, "AGENT", {"model": "another-model", "effort": "medium"})
    config = json.loads(stage.slot_config("R5"))
    assert config["model"] == "canary-azure/another-model#medium"
    (name, entry), = config["providers"]["canary-azure"]["models"].items()
    assert name == "another-model" and entry["capabilities"]["reasoning"]["effort"] == ["medium"]
    assert entry["variants"][0]["id"] == entry["variants"][0]["body"]["reasoning"]["effort"] == "medium"
    fixed = [path.name for path in RUNNER.rglob("*.py") if "grader" not in path.parts and "gpt-6-luna" in path.read_text()]
    assert fixed == []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the grader runs on Linux")
def test_grader_requests():
    """The grader's other suites need bwrap and the system Python; see its README."""
    result = subprocess.run([sys.executable, "-ISB", "test_azure_exchange.py"], cwd=RUNNER / "grader",
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]


def test_delivery_readiness_cases_hide_their_answers_and_add_up():
    cases = json.loads((RUNNER.parent / "fixtures/delivery-readiness/cases.json").read_text(encoding="utf-8"))
    assert [case["id"] for case in cases] == [f"R{number}" for number in range(1, 10)]
    for case in cases:
        assert case["brief"] and case["oracle"]
        for request in case["requests"].values():
            assert not re.search(r"\d|skill|split|threshold|check_delivery_state|merge.base", request, re.I)
        if "expected" in case:
            counted = sum(rows for name, rows in case["files"].items() if not name.startswith("build/"))
            assert counted == case["expected"]["counted_lines"]
