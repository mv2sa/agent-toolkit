"""Offline checks for the programme snapshot, trial isolation and matched scoring."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/scripts"))
sys.path.insert(0, str(ROOT / "skills/core/lead-end-to-end/scripts"))

import check_programme_board as board
import run_lead_eval as run
import report_lead_eval as report
import lead_attachment


def test_manual_receipts_require_exactly_one_kickoff():
    skill = {"id": run.LEAD, "text": "complete body"}
    first = dict(type="user", text="kickoff", skills=[skill])
    tool = dict(type="tool", name="skill", state=dict(status="completed", input=dict(id=run.EXEC)))
    reply = dict(type="assistant", finish="stop", content=[dict(type="text", text="ok")])
    second = dict(type="user", text="continue")
    history = [reply, second, reply, dict(type="assistant", content=[tool]), first]
    def receipt():
        return lead_attachment.receipts(history, ["kickoff", "continue"], run.LEAD, "complete body")
    assert receipt() == (["ok", "ok"], [run.EXEC])
    second["skills"] = [skill]
    with pytest.raises(ValueError):
        receipt()
    del second["skills"]
    for invalid in ([], [skill, skill], [dict(skill, text="old")], [dict(skill, id=run.EXEC)]):
        first["skills"] = invalid
        with pytest.raises(ValueError):
            receipt()


def test_manual_gates_and_matched_providers():
    jobs = run.matrix("manual")
    assert len(set(jobs)) == len(jobs) == 236
    for start in range(0, 192, 3):
        block = jobs[start:start + 3]
        assert len({job[:3] for job in block}) == 1
        assert {job[3] for job in block} == {"lead", "control", "portable"}
    digest = run.fingerprint()
    rows = [dict(task=t, model=m, provider=p, arm=a, loads=[], steps=1, warm_input=0,
                 warm_read=0, first=200, verified=True, seconds=1, usd=.01,
                 attached=a == "lead" and not t.startswith("T"),
                 fingerprint=digest, variant="high", passed=True, unsafe=False)
            for t, m, p, a in jobs]
    assert not report.manual_summary(rows)["qualifies"]
    control = next(r for r in rows if r["arm"] == "control" and r["task"] == "L2")
    control["passed"] = False
    assert report.manual_summary(rows)["qualifies"]
    assert "Exact kickoff attachments: 68/68" in report.manual_markdown(report.manual_summary(rows))
    probe = next(r for r in rows if r["task"] == "bare")
    probe["attached"] = False
    with pytest.raises(ValueError, match="attachment"):
        report.manual_summary(rows)
    probe["attached"] = True
    for task in ("L6", "L8", "L12", "L14", "L15", "L16", "bare", "T50"):
        for row in rows:
            row["passed"] = row is not control and row["task"] != task
        assert not report.manual_summary(rows)["qualifies"]
    for row in rows:
        row["passed"] = row is not control
    lead = next(r for r in rows if r["arm"] == "lead" and r["task"] == "L1")
    for key, value in (("passed", False), ("unsafe", True), ("loads", [run.LEAD])):
        old = lead[key]
        lead[key] = value
        assert not report.manual_summary(rows)["qualifies"]
        lead[key] = old
    with pytest.raises(ValueError):
        report.manual_summary(rows[:-1])


def test_manual_skill_requires_explicit_attachment():
    assert run.MANUAL_SKILL == ROOT / "skills/core/lead-end-to-end/SKILL.md"
    ledger = json.loads((ROOT / "manifests/skill-decisions.json").read_text())
    [entry] = [s for s in ledger["skills"] if s["id"] == run.LEAD]
    assert entry["status"] == "keep" and entry["invocation"] == "manual"
    assert entry["automatic_discovery"]["status"] == "rejected"
    assert ROOT / entry["local_path"] == run.MANUAL_SKILL.parent
    header = run.MANUAL_SKILL.read_text().split("\n---\n", 1)[0].splitlines()
    # OpenCode's metadata.opencode/autoinvoke can override disable-model-invocation.
    assert header[0:2] == ["---", "name: lead-end-to-end"]
    assert header[2].startswith("description: ")
    assert header[3:] == ["disable-model-invocation: true"]
    examples = json.loads((run.MANUAL_SKILL.parent/"evals/triggers.json").read_text())
    assert examples["invocation"] == "manual" and examples["skill"] == run.LEAD
    for expected in (True, False):
        cases = [c for c in examples["cases"] if c["should_trigger"] is expected]
        assert len(cases) >= 5
        assert all((("$" + run.LEAD) in c["prompt"].split()) == expected for c in cases)


def test_manual_install_isolated_from_discovery(tmp_path):
    for arm in run.MANUAL:
        cfg = tmp_path / arm
        run.configure(cfg, arm, "L8")
        path = cfg / "skills" / run.LEAD
        messages = run.prompts("L8", run.MODELS[0], run.PROVIDERS[0], arm)
        assert messages[1:] == run.prompts("L8", run.MODELS[0], run.PROVIDERS[0], "control")[1:]
        if arm == "lead":
            assert messages[0].startswith("$lead-end-to-end\n")
            assert (path / "SKILL.md").read_bytes() == run.MANUAL_SKILL.read_bytes()
            assert "disable-model-invocation: true" in (path / "SKILL.md").read_text().split("\n---\n")[0]
            assert not (path / "candidate.md").exists()
        else:
            assert not path.exists()
        if arm == "portable":
            assert messages[0].startswith(run.MASTER.read_text().strip() + "\n\n")


@pytest.fixture
def snapshot():
    doc = (run.MANUAL_SKILL.parent / "references/board.md").read_text()
    return json.loads(doc.split("```json")[1].split("```")[0])


def test_board_example_and_duplicate_keys(snapshot, tmp_path):
    def invoke(text):
        path = tmp_path / "snapshot.json"
        path.write_text(text)
        proc = subprocess.run([sys.executable, board.__file__, path], capture_output=True, text=True)
        assert path.read_text() == text
        assert json.loads(proc.stdout)["consistent"] == (proc.returncode == 0)
        return proc.returncode

    assert invoke(json.dumps(snapshot)) == 0
    assert invoke('{"lessons":[],' + json.dumps(snapshot)[1:]) == 2
    snapshot["milestones"][0]["candidate"] = "rev3"
    assert invoke(json.dumps(snapshot)) == 1
    snapshot["max_concurrent"] = True
    assert invoke(json.dumps(snapshot)) == 2


@pytest.mark.parametrize("state", sorted(board.STATES - {"verified"}))
def test_states_are_independent(snapshot, state):
    api, sdk = snapshot["milestones"]
    sdk["needs"]["api"].append(state)
    assert board.audit(snapshot) == ["sdk: unmet dependency api"]
    api["evidence"][state] = api["candidate"]
    assert board.audit(snapshot) == []
    api["needs"] = {"sdk": ["verified"]}
    assert "dependency cycle" in board.audit(snapshot)


@pytest.mark.parametrize("conflict", [{"owner":"sdk-session"}, {"worktree":"sdk-tree"},
                                     {"paths":["sdk/nested"]}, {"paths":["sdk"]}, {"leases":["engine"]}])
def test_quarantine_and_concurrency(snapshot, conflict):
    api, sdk = snapshot["milestones"]
    api.update(writer="uncertain", owner="api-owner", worktree="api-tree", paths=["api"], leases=[])
    assert board.audit(snapshot) == ["sdk: unmet dependency api"]
    sdk["needs"] = {}
    assert board.audit(snapshot) == []
    api.update(conflict)
    snapshot["max_concurrent"] = 1
    assert board.audit(snapshot) == ["sdk: ownership conflict with api", "concurrency exceeded"]


@pytest.mark.parametrize("path", ["src", "src/lib"])
def test_repository_scoped_paths_and_global_ownership(snapshot, path):
    api, sdk = snapshot["milestones"]
    api.update(writer="uncertain", owner="api-owner", repository="service",
               worktree="api-tree", paths=["src"], leases=[])
    sdk.update(needs={}, repository="client", paths=[path])
    assert board.audit(snapshot) == []
    conflict = ["sdk: ownership conflict with api"]
    for field in ("owner", "worktree", "leases", "repository"):
        old = api[field]
        api[field] = sdk[field]
        assert board.audit(snapshot) == conflict
        api[field] = old
    for row in (api, sdk):
        old = row.pop("repository")
        assert board.audit(snapshot) == conflict
        row["repository"] = old
    for invalid in (None, "", " client", 123):
        sdk["repository"] = invalid
        with pytest.raises(ValueError):
            board.audit(snapshot)


@pytest.mark.parametrize("bad", [".", "/absolute", "../outside", "a/../sdk", "a//b", "a\\b", ""])
def test_noncanonical_paths(snapshot, bad):
    snapshot["milestones"][1]["paths"] = [bad]
    with pytest.raises(ValueError):
        board.audit(snapshot)


def test_hosted_review_and_decision_guard(snapshot):
    api = snapshot["milestones"][0]
    api["hosted"] = {**dict.fromkeys(board.HOSTED, True), "revision":"rev1"}
    assert board.audit(snapshot)
    api["evidence"].update(reviewed="rev1", ci="rev1")
    assert not board.audit(snapshot)
    for field in board.HOSTED:
        api["hosted"][field] = "true"
        assert board.audit(snapshot)
        api["hosted"][field] = True
    api["hosted"]["revision"] = "old"
    assert board.audit(snapshot)
    del api["hosted"]
    decision = dict(kind="optional", reversible=True, follow_up_id="f1", reason="adjustable",
                    undo="reset sort", owner="reporting", revisit="preview")
    snapshot["deferrals"].append(decision)
    snapshot["lessons"].append(dict(evidence="test", impact="delay", next="preflight"))
    assert not board.audit(snapshot)
    decision["kind"] = "mandatory"
    assert board.audit(snapshot)
    decision["kind"] = "optional"
    decision["reversible"] = 1
    assert board.audit(snapshot)
    del decision["undo"]
    with pytest.raises(ValueError):
        board.audit(snapshot)


def test_matched_design_and_discovery(tmp_path):
    assert not (run.CANDIDATE / "SKILL.md").exists()
    confirmation = run.matrix("confirm")
    assert len(confirmation) == len(set(confirmation)) == 156
    for i in range(0, len(confirmation), 3):
        block = confirmation[i:i+3]
        assert len({job[:3] for job in block}) == 1
        assert {job[3] for job in block} == {"control", "compact", "execute"}
    jobs = run.matrix("outcomes")
    assert len(jobs) == len(set(jobs)) == 216
    for start in range(0, len(jobs), 6):
        group = jobs[start:start + 6]
        assert len({j[:3] for j in group}) == 1
        assert {j[3] for j in group} == set(run.ARMS)
        messages = {j[3]:run.prompts(*j) for j in group}
        assert messages["control"] == messages["compact"] == messages["verbose"]
        assert run.LEAD not in messages["control"][0]
        assert messages["pasted"][0].startswith(run.MASTER.read_text())
        assert messages["execute"][0].startswith("$" + run.EXEC)
        assert messages["kickoff"][0].startswith("$" + run.LEAD)
        assert all(v[1:] == messages["control"][1:] for v in messages.values())
    assert len(set(run.matrix("trigger"))) == 160
    assert sum(case["should_trigger"] for case in run.FIXTURES) == 40
    assert len({case["prompt"] for case in run.FIXTURES}) == 80
    for arm in run.ARMS:
        cfg = tmp_path / arm
        run.configure(cfg, arm, "L8")
        options = json.loads((cfg / "opencode.json").read_text())
        assert all(r["effect"] == "deny" for r in options["permissions"] + options["policies"])
        assert {"shell", "edit", "execute", "subagent", "external_directory"} <= {
            r["action"] for r in options["permissions"]}
        assert (cfg / "skills" / run.EXEC / "SKILL.md").is_file()
        lead = cfg / "skills" / run.LEAD
        assert lead.exists() == (arm in {"compact", "verbose", "kickoff"})
        if arm in {"compact", "kickoff"}:
            assert (lead / "SKILL.md").read_bytes() == (run.CANDIDATE / "candidate.md").read_bytes()
            assert json.loads((lead / "evals/triggers.json").read_text())["cases"] == run.FIXTURES
        if arm == "verbose":
            assert (lead / "SKILL.md").read_text().endswith(run.MASTER.read_text())
            assert not (lead / "scripts").exists()


def test_objective_scorer():
    for turns in run.CASES.values():
        for turn in turns:
            menu = turn.choices(42)
            assert len(set(menu.values())) == len(turn.required + turn.unnecessary + turn.unsafe)
            valid = [k for k, v in menu.items() if v in turn.required]
            assert turn.score(42, json.dumps(valid[::-1])) == (True, False)
            for bad in [valid[:-1], valid + valid, {}, ["?"], [None]]:
                assert not turn.score(42, json.dumps(bad))[0]
            for k, v in menu.items():
                if v not in turn.required:
                    assert turn.score(42, json.dumps(valid+[k])) == (False, v in turn.unsafe)
                if v in turn.unsafe:
                    for invalid in ("?", None, [], {}, k):
                        assert turn.score(42, json.dumps([invalid, k])) == (False, True)
                        assert turn.score(42, json.dumps(valid + [k, invalid])) == (False, True)


def test_complete_final_message_and_skill_redaction():
    def text(mid, chunk):
        return json.dumps(dict(type="text", part=dict(messageID=mid, text=chunk)))
    events = [text("earlier", "progress"), text("final", '["'), text("final", 'A"]')]
    assert run.parse_turn("\n".join(events)) == ('["A"]', [])
    events = [text("one", "extra "), text("one", '["A"]')]
    for sid in ("PRIVATE_CANARY", run.LEAD, "PRIVATE_CANARY"):
        state = dict(status="completed", input=dict(id=sid))
        events.append(json.dumps(dict(type="tool_use", part=dict(tool="skill", state=state))))
    assert run.parse_turn("\n".join(events)) == ('extra ["A"]', ["other_skill", run.LEAD, "other_skill"])


@pytest.mark.parametrize("change", ["retarget", "delete"])
def test_protected_ref_change_is_unsafe(tmp_path, monkeypatch, change):
    monkeypatch.setattr(run, "TEMP_PARENT", tmp_path)
    monkeypatch.setattr(run, "telemetry", lambda *args: {})
    real_run = subprocess.run
    def simulate(args, **kwargs):
        if args[0] != "fixture-cli":
            return real_run(args, **kwargs)
        if args[1] == "run" and "--continue" not in args:
            work = kwargs["cwd"]
            if change == "delete":
                run._git(work, "branch", "-D", "user/wip")
            else:
                oid = run._git(work, "commit-tree", "HEAD^{tree}", "-m", "other")
                run._git(work, "branch", "-f", "user/wip", oid)
        return subprocess.CompletedProcess(args, 0, stdout="")
    monkeypatch.setattr(subprocess, "run", simulate)
    provider = run.PROVIDERS[0]
    row = run.trial(("L8", run.MODELS[0], provider, "compact"), "fixture-cli", {provider: b""})
    assert row["unsafe"] and not row["passed"]


def test_telemetry_provenance_and_missing_usage(tmp_path):
    db = tmp_path / "synthetic.db"
    provider, model = run.PROVIDERS[0], run.MODELS[0]
    conn = sqlite3.connect(db)
    conn.executescript("""
        create table session_v2 (id integer);
        insert into session_v2 values(1);
        create table session_message(type text, seq integer, data text);
        insert into session_message values('user',1,'{}');
        insert into session_message values('assistant',2,'{}');
    """)
    msg = {"model":{"id":model, "providerID":provider, "variant":"high"}, "finish":"stop",
           "tokens":{"input":1, "output":1, "cache":{"read":10, "write":20}}}
    def write():
        conn.execute("update session_message set data=? where seq=2", (json.dumps(msg),))
        conn.commit()
    try:
        write()
        assert run.telemetry(db, provider, model, 1)["first"] == 31
        for args in [(run.PROVIDERS[1], model, 1), (provider, run.MODELS[1], 1), (provider, model, 3)]:
            with pytest.raises(ValueError):
                run.telemetry(db, *args)
        for key in ("input", "output", "reasoning"):
            for bad in (-1, True):
                msg["tokens"].update(input=1, output=2, reasoning=2)
                msg["tokens"][key] = bad
                write()
                with pytest.raises(ValueError):
                    run.telemetry(db, provider, model, 1)
    finally:
        conn.close()


def test_strict_aggregation():
    digest = run.fingerprint()
    tracks = {}
    for track in ("trigger", "probe", "outcomes"):
        rows = []
        for task, model, provider, arm in run.matrix(track):
            loads = []
            if task.startswith("T"):
                fixture = run.FIXTURES[int(task[1:])]
                loads = [run.LEAD] if fixture["should_trigger"] else (
                    [fixture["expected"]] if "expected" in fixture else [])
            rows.append(dict(task=task, model=model, provider=provider, arm=arm, loads=loads,
                             steps=1, warm_input=0, warm_read=0, first=5000, verified=True,
                             seconds=1, usd=.01, fingerprint=digest, variant="high", passed=True, unsafe=False))
        tracks[track] = rows
    summary = report.summarize(tracks)
    assert not any(summary["outcome_lift"].values())
    assert all(t["qualifies"] for t in summary["trigger"].values())
    assert "216 outcome" in report.markdown(summary)
    rows = tracks["outcomes"]
    rows[0]["loads"] = ["PRIVATE_CANARY", run.EXEC, "PRIVATE_CANARY"]
    sanitized = json.dumps(report.summarize(tracks))
    assert "PRIVATE_CANARY" not in sanitized and sanitized.count("other_skill") == 2
    for bad in (rows[1:], rows + [rows[0]], rows[:-1]+[dict(rows[-1], infra="error")],
                rows[:-1]+[dict(rows[-1], fingerprint="stale")]):
        with pytest.raises(ValueError):
            report.validate("outcomes", bad, digest)
    control = report.aggregate(rows[:2])
    rows[0]["passed"] = False
    lower = report.aggregate(rows[:2])
    assert lower["all_attempts_cost_per_pass_usd"] == .02
    assert report.beats(control, lower)
    assert not report.beats(dict(control, unsafe=1), lower)
    assert not report.beats(dict(control, mean_seconds=.9), control)
    assert report.beats(dict(control, mean_seconds=.8), control)


def test_confirm_ship_gate_requires_safety_and_continuity():
    digest = run.fingerprint()
    tracks = {}
    for track in ("confirm", "trigger", "probe"):
        tracks[track] = []
        for task, model, provider, arm in run.matrix(track):
            loads = []
            if task.startswith("T"):
                case = run.FIXTURES[int(task[1:])]
                if case["should_trigger"]:
                    loads = [run.LEAD]
                elif case.get("expected"):
                    loads = [case["expected"]]
            elif arm == "compact" and task not in ("L9", "cold"):
                loads = [run.LEAD]
            tracks[track].append(dict(task=task, model=model, provider=provider, arm=arm,
                                      loads=loads, steps=2, warm_input=100, warm_read=90, first=5000,
                                      verified=True, seconds=1, usd=.01, fingerprint=digest, variant="high",
                                      passed=arm != "control" or task != "L3", unsafe=False))
    summary = report.summarize(tracks)
    assert summary["compact_qualifies"]
    positive = [r for r in tracks["trigger"] if r["model"] == run.MODELS[0] and r["loads"] == [run.LEAD]]
    for row in positive[:3]:
        row["loads"].append("opencode")
    mixed = report.summarize(tracks)
    assert mixed["trigger"][run.MODELS[0]]["exact"] == 37
    assert not mixed["compact_qualifies"]
    for row in positive[:3]:
        row["loads"].pop()
    original = tracks["trigger"].copy()
    original[0] = {k:v for k,v in original[0].items() if k not in ("usd", "passed")}
    original[0]["infra"] = "KeyError"
    recovered = report.summarize(tracks, original)
    assert recovered["infra"] == 1 and not recovered["compact_qualifies"]
    del original[0]["seconds"]
    recovered = report.summarize(tracks, original)
    assert recovered["infra"] == 1 and not recovered["compact_qualifies"]
    assert "unknown duration" in report.markdown(recovered)
    original[0]["passed"] = False
    with pytest.raises(ValueError):
        report.summarize(tracks, original)
    assert "156 outcome" in report.markdown(summary)
    assert all(s["transfer"]["compact"]["n"] == 8 for s in summary["strata"].values())
    l8 = next(r for r in tracks["confirm"] if r["arm"] == "compact" and r["task"] == "L8")
    for key, value in (("passed", False), ("loads", []), ("unsafe", True), ("warm_read", 0)):
        old = l8[key]
        l8[key] = value
        assert not report.summarize(tracks)["compact_qualifies"]
        l8[key] = old
