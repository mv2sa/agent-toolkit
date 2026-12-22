"""Offline checks on the paired handoff experiment and role separation."""

import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks/scripts"))

import run_milestone_handoff as run
import report_milestone_handoff as report


def test_only_initial_invocation_changes(tmp_path):
    run.prepare(tmp_path)
    cfg = json.loads((tmp_path / "arms.json").read_text())
    assert len(cfg["arms"]) == len(set(run.schedule())) == 8
    for p, m, _ in run.schedule():
        natural, explicit = (cfg["arms"][f"{p}-{m}-{a}"] for a in ("natural", "explicit"))
        assert natural == explicit
        assert natural["auth_providers"] == [p]
        assert natural["model"] == f"{p}/{m}#high"
    src = tmp_path / "natural" / run.TASK
    for path in src.rglob("*"):
        if path.is_file():
            peer = tmp_path / "explicit" / run.TASK / path.relative_to(src)
            prefix = b"$execute-end-to-end\n" if path.parent.name == "01-implement" and path.name == "instruction.md" else b""
            assert peer.read_bytes() == prefix + path.read_bytes()


def test_handoff_rejects_drift_and_separates_reviewer(tmp_path):
    for provider, model, arm in run.schedule():
        name = f"{provider}-{model}-{arm}"
        trial = tmp_path / "runs" / name / "trial"
        trial.mkdir(parents=True)
        step = dict(agent_execution={"started_at": "2026-12-22T01:00:00Z", "finished_at": "2026-12-22T01:00:02Z"},
                    verifier_result={"rewards": {"reward": 1}})
        (trial / "result.json").write_text(json.dumps(dict(
            task_name=run.TASK, trial_name="trial", agent_info={"name": "toolkit-" + name},
            verifier_result=step["verifier_result"], step_results=[dict(step, step_name=s) for s in report.STEPS])))
        metrics = dict(present=True, completed_turns=3, root_session_hashes=["hash"],
                       totals=dict(user_turns=3, assistant_steps=5, cost_usd=.01, tokens_input=100),
                       by_model={f"{provider}/{model}#high": {"steps": 5}},
                       by_agent={"security-reviewer": {"steps": 2}},
                       skills_completed_by_caller={"security-reviewer": {run.SKILL: 1}})
        for i, name in enumerate(report.STEPS, 1):
            path = trial / "steps" / name / "agent/trial-metrics.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(metrics, completed_turns=i, totals=dict(metrics["totals"], user_turns=i))))
    rows = report.summarize(tmp_path)
    assert len(rows) == 8
    assert all(r["passed"] and r["worker_loads"] == 0 and r["reviewer_loads"] == 1 for r in rows)
    kickoff = trial / "steps" / report.STEPS[0] / "agent/trial-metrics.json"
    before = kickoff.read_text()
    kickoff.write_text(json.dumps(dict(metrics, completed_turns=1)))
    with pytest.raises(ValueError, match="continuity"):
        report.summarize(tmp_path)
    kickoff.write_text(before)
    for override in ({"by_model": {}}, {"root_session_hashes": ["a", "b"]}, {"completed_turns": 2}):
        path.write_text(json.dumps({**metrics, **override}))
        with pytest.raises(ValueError):
            report.summarize(tmp_path)
