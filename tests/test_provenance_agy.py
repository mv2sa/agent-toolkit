"""Offline agy stream-projection controls with synthetic metadata only."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from lib.toolkit import provenance  # noqa: E402
from lib.toolkit.provenance_runtime import RECEIPT_ENV  # noqa: E402
from tests.test_provenance import _init_git_repo  # noqa: E402
from tests.test_provenance_adapters import _clean_env, _write_jsonl  # noqa: E402

ROOT = "00000000-0000-4000-8000-000000000011"
CHILD = "00000000-0000-4000-8000-000000000012"


def response(index, *, turn=0, sid=ROOT, agent="build", state="DONE", usage=None):
    return {
        "parent_id": None if sid == ROOT else ROOT,
        "turn_index": turn,
        "time": {"created": 1_800_000_000_000, "completed": 1_800_000_000_001},
        "requested_model": {"id": "requested-route", "effort": "low"},
        "invocation_model": "observed-route",
        "agent": agent,
        "step_update": {
            "conversation_id": sid,
            "step_index": index,
            "step_type": "agent_response",
            "state": state,
            "usage": usage,
        },
    }


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    _, base, head = _init_git_repo(repo)
    for name in ("OPENCODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID", RECEIPT_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTIGRAVITY_ROOT_CONVERSATION_ID", ROOT)
    return repo, base, head, {
        "version": 1, "client": "antigravity", "root_session_id": ROOT, "worktree": str(repo), "head_sha": head,
    }


def test_agy_current_revision_cli_uses_completed_steps_not_session_totals(workspace):
    repo, base, head, receipt = workspace
    first = response(1, usage={"input_tokens": 1200, "output_tokens": 0, "cache_read_tokens": 5800, "thinking_tokens": 0})
    # After resume the same conversation has a new user and response step index.
    resumed = response(4, turn=3, usage={"input_tokens": 1400, "output_tokens": 200, "cache_read_tokens": 3200, "thinking_tokens": 100})
    active = response(4, turn=3, state="ACTIVE", usage={"input_tokens": 99000})
    reviewer = response(2, sid=CHILD, agent="security-reviewer", usage={
        "input_tokens": 200, "output_tokens": 0, "cache_read_tokens": 0, "thinking_tokens": 0,
    })
    reviewer["invocation_model"] = "/private/client-model"
    receipt["attempts"] = [first, active, resumed, resumed, reviewer]
    receipt["result"] = {"usage": {"input_tokens": 999000}, "response": "PRIVATE_RESULT"}
    body = subprocess.check_output(
        [sys.executable, str(REPO_ROOT / "bin/toolkit"), "provenance", "collect", "--base", "main", "--format", "markdown"],
        cwd=repo, text=True, env=_clean_env(ANTIGRAVITY_ROOT_CONVERSATION_ID=ROOT, **{RECEIPT_ENV: json.dumps(receipt)}),
    )
    checked = provenance.validate_pr_provenance_body(
        body, expected_head_sha=head, expected_base_ref="main", expected_merge_base_sha=base,
    )
    assert checked["ok"]
    assert checked["payload"]["telemetry_status"] == "auto_collected"
    current = checked["payload"]["current"]
    assert current["coarse_tokens"] == {
        "granularity": "1k", "input": 3000, "output": None, "cache_read": 9000, "cache_write": None, "reasoning": 1000,
    }
    dev, = current["development"]
    assert dev["configured"] == {"provider": "unknown", "model": "requested-route", "effort": "low"}
    assert dev["succeeded"] == [{"provider": "unknown", "model": "observed-route", "effort": "unknown"}]
    review, = current["internal_review"]["passes"]
    assert review["independence"] == "unknown" and review["role"] == "security_reviewer"
    assert review["head_sha"] == head and review["coverage"] == "unconfirmed"
    assert review["succeeded"] == {"provider": "unknown", "model": "unknown", "effort": "unknown"}
    assert checked["context"]["current"]["runtimes"] == [{"name": "antigravity", "version": None}]
    assert not any(value in body for value in (ROOT, CHILD, str(repo), "PRIVATE_", "/private/"))


def test_agy_missing_ambiguous_or_stale_scope_never_uses_a_legacy_store(workspace, tmp_path, monkeypatch):
    repo, base, _, receipt = workspace
    store = tmp_path / "older-store"
    _write_jsonl(store / "brain" / ROOT / ".system_generated/logs/transcript.jsonl", [
        {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z",
         "model": "fixture-model", "input_tokens": 100, "output_tokens": 10},
    ])
    monkeypatch.setenv("ANTIGRAVITY_APP_DATA_DIR", str(store))
    receipt["attempts"] = [response(1)]
    first = response(1, usage={"thinking_tokens": 50, "output_tokens": 100})
    conflict = response(1, usage={"thinking_tokens": 50, "output_tokens": 200})
    content = response(1)
    content["step_update"]["text_delta"] = "PRIVATE_RESPONSE_DELTA"
    for raw in (
        "", json.dumps({**receipt, "head_sha": base}),
        json.dumps({**receipt, "attempts": [first, conflict]}),
        json.dumps({**receipt, "attempts": [content]}),
        json.dumps({**receipt, "attempts": [response(1, state="ERROR")]}),
    ):
        monkeypatch.setenv(RECEIPT_ENV, raw)
        assert provenance.collect_pr_provenance(repo=repo, base_ref="main")["payload"]["telemetry_status"] == "missing"
    monkeypatch.setenv(RECEIPT_ENV, json.dumps(receipt))
    other = tmp_path / "other"
    subprocess.run(["git", "worktree", "add", "--detach", str(other)], cwd=repo, capture_output=True, check=True)
    assert provenance.collect_pr_provenance(repo=other, base_ref="main")["payload"]["telemetry_status"] == "missing"
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", CHILD)
    assert provenance.collect_pr_provenance(repo=repo, base_ref="main")["payload"]["telemetry_status"] == "missing"
    explicit = provenance.collect_pr_provenance(repo=repo, base_ref="main", external_sessions=[f"antigravity:{ROOT}"])
    assert explicit["payload"]["telemetry_status"] == "auto_collected"


@pytest.mark.parametrize("usage", [None, {"input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "cache_read_tokens": 0}])
def test_agy_does_not_turn_missing_usage_into_zero(workspace, monkeypatch, usage):
    repo, _, _, receipt = workspace
    receipt["attempts"] = [response(1, usage=usage)]
    monkeypatch.setenv(RECEIPT_ENV, json.dumps(receipt))
    result = provenance.collect_pr_provenance(repo=repo, base_ref="main")
    totals = result["local_metrics"]["exact_tokens"]
    if usage is None:
        assert totals is None and result["payload"]["current"]["coarse_tokens"] is None
    else:
        assert totals == {"input": 0, "output": 0, "cache_read": 0, "cache_write": None, "reasoning": 0}
    assert result["local_metrics"]["exact_cost_usd"] is None
