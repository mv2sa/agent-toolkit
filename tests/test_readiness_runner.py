"""Offline checks of the delivery readiness runner. No containers, provider or sealed release."""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

RUNNER = Path(__file__).resolve().parents[1] / "benchmarks" / "readiness"
NAMES = ("gate", "readiness_git", "run", "study", "outcomes", "scoring", "normalize", "preflight")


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
    result = subprocess.run([sys.executable, "-B", "test_gate.py"], cwd=RUNNER / "runtime",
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


@pytest.mark.parametrize("folder", ["release-qualification/launch-1/capacity", "release-qualification/slot-01-try-1", "release-practice/slot-08-try-1"])
def test_no_diagnosis_or_mode_reopens_a_release_whose_prices_are_too_low(runner, tmp_path, folder):
    study, path = runner["study"], tmp_path / folder
    path.mkdir(parents=True)
    study.write_new(path / "1.1.claim", {"maximum_usd": "0.02"})
    study.write_new(path / "1.1.status", {"status": "received", "maximum_usd": "0.01", "above_list": True})
    for name in ("aggregate.json", "stop.json"):
        study.write_new(path / name, {"reason": "price_above_list"})
    study.write_new(path / "diagnosis.json", {"cause": "provider"})
    with pytest.raises(study.StudyStop, match="^price_above_list$"):
        study.settle_earlier(tmp_path / "release-qualification", "qualification")
    study.settle_earlier(tmp_path / "other-qualification", "qualification")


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


def test_projects_are_rebuilt_exactly_as_in_the_study(builder, tmp_path):
    commits = {"R2": "ac102388a131ba5291aef68c28237e400104021a", "R5": "401596bc8002e57037ae1d14a21deef140db0c84"}
    for task, project in builder.PROJECTS.items():
        builder.build_project(tmp_path / task, project, "Request.")
        head = builder.git(tmp_path / task / "workspace", "rev-parse", "HEAD").decode().strip()
        assert head == commits[task]
        assert (tmp_path / task / "prompt").read_text() == "Request.\n"


@pytest.mark.parametrize("path, value", [
    (("agent", "cap_usd"), "10.01"),
    (("grader", "cap_usd"), "Infinity"),
    (("agent", "cap_usd"), "0"),
    (("agent", "cap_usd"), 5),
    (("agent", "provider"), "a-provider-without-an-address"),
    (("agent", "provider"), ["azure"]),
    (("agent", "provider"), "google"),
    (("agent", "provider"), "openrouter"),
    (("agent", "upstream"), "openai"),
    (("agent", "model"), "a-model-without-a-price"),
    (("agent", "model"), "gpt-6.1-terra"),
    (("agent", "model"), ["gpt-6-luna"]),
    (("agent", "usd_per_million"), {"input": "0.01", "output": "0.01"}),
    (("grader", "usd_per_million"), {"input": "0.01", "output": "0.01"}),
    (("agent", "effort"), "high; true"),
    (("agent", "serves_as"), "another-model"),
    (("agent", "serves_as"), ["gpt-6-luna", "gpt-6-luna-2026-09-22"]),
    (("study_order",), ""),
    (("study_order",), "FR"),
    (("study_order",), "FFFFFFFRRRRR"),
    (("study_order",), "FFFFFFrrrrrr"),
    (("guidance", "a"), "main"),
    (("guidance", "b"), "--exec=true"),
    (("requests", "R6"), "Another task."),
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
    # A changed grader is refused before it runs, even in a correctly sealed release.
    (release / "grader/azure_preflight.py").write_text("print('ran')")
    pin = subprocess.run(["sh", release / "seal.sh"], check=True, capture_output=True, text=True).stdout.strip()
    result = subprocess.run([sys.executable, "-B", "-c", f"import run; run.verify({pin!r})"], cwd=release, capture_output=True, text=True)
    assert result.returncode and "not the one that passed qualification" in result.stderr and "ran" not in result.stdout


def configure(folder, **agent):
    """A copy of the runner's shared code whose settings name another agent."""
    shutil.copytree(RUNNER / "runtime", folder / "runtime", ignore=shutil.ignore_patterns("__pycache__"))
    settings = json.loads((RUNNER / "settings.json").read_text())
    settings["agent"].update(agent, serves_as=agent["model"])
    (folder / "settings.json").write_text(json.dumps(settings))
    return folder / "runtime"


@pytest.mark.parametrize("suite, agent", [
    ("test_gate.py", {"model": "gpt-6.2-sol", "effort": "medium", "cap_usd": "0.25"}),
    ("test_gate.py", {"model": "gpt-6-luna", "effort": "low", "cap_usd": "0.01"}),
    ("test_gate.py", {"provider": "openai", "model": "gpt-6.1-terra"}),
    ("test_gate.py", {"provider": "openrouter", "model": "openai/gpt-6-luna", "upstream": "openai"}),
    ("test_gate.py", {"provider": "openrouter", "model": "google/gemini-3.5-flash-lite", "upstream": "google-vertex/global"}),
    ("test_gate.py", {"provider": "opencode", "model": "gpt-6-luna"}),
    ("test_gemini_format.py", {"provider": "google", "model": "gemini-3.8-flash"}),
    ("test_gemini_format.py", {"provider": "opencode", "model": "gemini-3.5-flash-lite", "effort": "low"}),
])
def test_request_broker_suite_follows_the_settings(tmp_path, suite, agent):
    result = subprocess.run([sys.executable, "-B", suite], cwd=configure(tmp_path, **agent),
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]


@pytest.mark.parametrize("agent, mode, secrets, address", [
    ({"model": "gpt-6-luna"}, "practice", ["AZURE_API_KEY", "AZURE_RESOURCE_NAME"], "https://fixture.openai.azure.com/openai/v1/responses"),
    ({"provider": "openai", "model": "gpt-6-luna"}, "practice", ["OPENAI_API_KEY"], "https://api.openai.com/v1/responses"),
    ({"provider": "openai", "model": "gpt-6-luna"}, "study", ["AZURE_API_KEY", "AZURE_RESOURCE_NAME", "OPENAI_API_KEY"],
     "https://api.openai.com/v1/responses"),
    ({"provider": "google", "model": "gemini-3.5-flash-lite"}, "qualification", ["GEMINI_API_KEY"],
     "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent?alt=sse"),
    ({"provider": "openrouter", "model": "openai/gpt-6-luna", "upstream": "openai"}, "practice", ["OPENROUTER_API_KEY"],
     "https://openrouter.ai/api/v1/responses"),
    ({"provider": "opencode", "model": "gpt-6-luna"}, "practice", ["OPENCODE_API_KEY"], "https://opencode.ai/inference/openai/v1/responses"),
    ({"provider": "opencode", "model": "gemini-3.5-flash-lite"}, "practice", ["OPENCODE_API_KEY"],
     "https://opencode.ai/inference/google/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent?alt=sse"),
])
def test_each_provider_gets_only_its_own_address_and_key(tmp_path, agent, mode, secrets, address):
    configure(tmp_path, **agent)
    for path in [*RUNNER.glob("*.py"), RUNNER / "grader"]:
        (tmp_path / path.name).symlink_to(path)
    program = f"""if True:
        import json, sys
        sys.path[:0] = [".", "runtime", "grader"]
        import run
        from preflight import agent_route, needed_secrets
        names = sorted(needed_secrets({mode!r}))
        keys = dict.fromkeys(names, "fixture")
        assert set(names) <= set(run.SECRETS)
        print(json.dumps([names, *agent_route(keys)]))
        for bad in ("", "two words", "line\\n", "k\u00e9y"):
            try:
                agent_route({{**keys, names[0]: bad, names[-1]: bad}})
            except ValueError as error:
                assert not bad.strip() or bad not in str(error)
            else:
                raise AssertionError(bad)
    """
    result = subprocess.run([sys.executable, "-B", "-c", program], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-2000:]
    assert json.loads(result.stdout) == [secrets, address, "fixture"]


def test_a_launch_without_its_key_stops_before_it_leaves_a_trace(runner, tmp_path, monkeypatch):
    monkeypatch.setattr(runner["run"], "RUNS", tmp_path / "runs")
    with pytest.raises(ValueError, match="^missing AZURE_API_KEY$"):
        runner["run"].start("study", "pin", {"AZURE_RESOURCE_NAME": "fixture", "OPENAI_API_KEY": "fixture"})
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("provider, limits, outcome", [
    ("azure", {}, "rate_headers_unavailable"),
    ("azure", {"limit_tokens": 9, "remaining_tokens": 0}, "rate_headers_unavailable"),
    ("google", {}, "rate_headroom_unreported"),
    ("google", {"limit_tokens": 9, "remaining_tokens": 0}, "rate_headroom_insufficient"),
    ("google", {"remaining_requests": 1}, "rate_headroom_insufficient"),
    ("google", {"limit_requests": 60, "remaining_requests": 50}, "rate_headroom_unreported"),
    ("google", {"limit_tokens": 9, "remaining_tokens": 9, "limit_requests": 9, "remaining_requests": 9}, "rate_headroom_insufficient"),
    ("openai", {"limit_tokens": 10**6, "remaining_tokens": 10**6, "limit_requests": 9, "remaining_requests": 9}, "rate_headroom_attested"),
])
def test_only_azure_must_say_how_much_is_left(runner, monkeypatch, provider, limits, outcome):
    preflight = runner["preflight"]
    monkeypatch.setitem(preflight.AGENT, "provider", provider)
    assert preflight.assess(limits) == outcome
    assert (outcome in preflight.PASSED) == (outcome in ("rate_headroom_attested", "rate_headroom_unreported"))


def test_every_launch_keeps_the_first_deployment(runner, tmp_path):
    keep = importlib.import_module("deployment").keep_deployment
    inventory = lambda *rows: {"data": [{"id": name, "model": model, "status": "succeeded"} for name, model in rows]}
    kept, save = tmp_path / "deployment.json", lambda path, data: path.write_text(json.dumps(data))
    first = inventory(("fixture", "gpt-6-luna-2026-09-22"), ("grader", "gpt-6.2-sol"))
    assert keep(kept, first, "gpt-6-luna", save) == keep(kept, first, "gpt-6-luna", save) == "fixture"
    for changed in (inventory(("fixture", "gpt-6-luna-2026-12-01")), inventory(("other", "gpt-6-luna-2026-09-22"))):
        with pytest.raises(ValueError, match="deployment changed"):
            keep(kept, changed, "gpt-6-luna", save)


@pytest.fixture
def builder():
    """The builder narrows the umask of its process, so give it back to the other tests."""
    umask = os.umask(0o077)
    os.umask(umask)
    spec = importlib.util.spec_from_file_location("build_release", RUNNER / "build_release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    os.umask(umask)


def test_a_build_uses_one_commit_even_if_the_checkout_moves(builder, tmp_path, monkeypatch):
    source = tmp_path / "repo/benchmarks/readiness"
    source.mkdir(parents=True)
    (source / "build_release.py").write_text("from pathlib import Path\nprint(Path(__file__).with_name('settings.json').read_text())\n")
    (source / "settings.json").write_text("first")
    builder.git(tmp_path / "repo", "init", "-q")
    builder.git(source, "add", ".")
    builder.git(source, "commit", "-qm", "first")
    real = builder.git

    def moving(path, *args):
        result = real(path, *args)
        if args[0] == "rev-parse":
            (source / "settings.json").write_text("second")
            real(source, "commit", "-qam", "second")
        return result

    monkeypatch.setattr(builder, "SOURCE", source)
    monkeypatch.setattr(builder, "git", moving)
    assert builder.build(tmp_path / "release", tmp_path) == "first"
    (source / "settings.json").write_text("uncommitted")
    with pytest.raises(ValueError, match="commit the changes"):
        builder.build(tmp_path / "other", tmp_path)


def test_a_program_replaced_during_the_copy_is_refused(builder, tmp_path, monkeypatch):
    (tmp_path / "rg").write_bytes(b"good")
    good = hashlib.sha256(b"good").hexdigest()
    builder.copy_program(tmp_path / "rg", tmp_path / "release/rg", good)
    monkeypatch.setattr(builder.shutil, "copyfile", lambda _source, target: Path(target).write_bytes(b"swapped"))
    with pytest.raises(ValueError, match="not the version"):
        builder.copy_program(tmp_path / "rg", tmp_path / "release/rg", good)


def test_the_agent_model_comes_only_from_settings(runner, tmp_path):
    agents = ({"provider": "openrouter", "model": "openai/gpt-6-luna", "upstream": "openai", "effort": "medium"},
              {"provider": "google", "model": "gemini-3.5-flash-lite", "effort": "low"})
    for number, agent in enumerate(agents):
        program = "import json, stage_inputs; print(json.dumps([json.loads(stage_inputs.slot_config(task)) for task in ('R2', 'R5')]))"
        result = subprocess.run([sys.executable, "-B", "-c", program], cwd=configure(tmp_path / str(number), **agent),
                                capture_output=True, text=True, check=True)
        for config in json.loads(result.stdout):
            client = f"canary-{agent['provider']}"
            assert config["model"] == f"{client}/{agent['model']}#{agent['effort']}"
            (name, provider), = config["providers"].items()
            (model, entry), = provider["models"].items()
            assert (name, model, entry["capabilities"]["reasoning"]["effort"]) == (client, agent["model"], [agent["effort"]])
            assert entry["variants"][0]["id"] == agent["effort"] and json.dumps(entry["variants"][0]["body"]).count(f'"{agent["effort"]}"') == 1
            assert [rule["effect"] for rule in config["policies"] if rule["resource"] == client] == ["allow"]
            assert not any(word in json.dumps(config) for word in ("PROVIDER", "MODEL", "EFFORT", "PACKAGE", "ADDRESS"))
    named = [path.name for path in RUNNER.rglob("*.py") if "grader" not in path.parts and "gpt-6-luna" in path.read_text()]
    assert named == ["providers.py"]  # Only the price list names a model.
    grader = (RUNNER / "grader/azure_preflight.py").read_text()
    assert f'DEPLOYMENT = "{sys.modules["settings"].GRADER_MODEL}"' in grader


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
