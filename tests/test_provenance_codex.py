"""Offline Codex post-request metadata controls, without real rollout content."""

from __future__ import annotations

import copy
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
from tests.test_provenance_adapters import _clean_env, _make_codex_store  # noqa: E402

ROOT = "00000000-0000-4000-8000-000000000010"
REVIEWER = "00000000-0000-4000-8000-000000000011"
ZERO = {
    "input_tokens": 0, "cached_input_tokens": 0, "cache_write_input_tokens": 0,
    "output_tokens": 0, "reasoning_output_tokens": 0,
}


def attempt(repo, request=1, *, number=1, thread=ROOT, agent="build", status="completed", model="client-route", usage=ZERO):
    return {
        "time": {"created": 1_800_000_000_000, "completed": 1_800_000_000_001},
        "requested_model": {"provider": "example", "id": "requested-route", "effort": "xhigh"},
        "post_model_request": {
            "hook_event_name": "PostModelRequest",
            "kind": "Sampling",
            "request_id": f"00000000-0000-4000-8000-{request:012}",
            "attempt_number": number,
            "session_id": ROOT,
            "thread_id": thread,
            "turn_id": "fixture-turn",
            "cwd": str(repo),
            "agent_type": agent,
            "model": model,
            "status": status,
            "token_usage": usage,
        },
    }


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    _, base, head = _init_git_repo(repo)
    for name in ("OPENCODE_SESSION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID", "ANTIGRAVITY_CONVERSATION_ID", RECEIPT_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", ROOT)
    return repo, base, head, {
        "version": 1, "client": "codex", "root_session_id": ROOT, "worktree": str(repo), "head_sha": head,
    }


def test_codex_native_request_identity_preserves_retry_and_reviewer_roles(workspace):
    repo, base, head, receipt = workspace
    failed = attempt(repo, status="failed", model="previous-route")
    retry = attempt(repo, number=2, usage={
        **ZERO, "input_tokens": 2800, "cached_input_tokens": 1100, "output_tokens": 600, "reasoning_output_tokens": 400,
    })
    review = attempt(repo, 2, thread=REVIEWER, agent="security-reviewer")
    ancillary = attempt(repo, 3, model="ignored-compaction")
    ancillary["post_model_request"]["kind"] = "BackgroundCompaction"
    receipt["attempts"] = [retry, failed, retry, review, ancillary]
    body = subprocess.check_output(
        [sys.executable, str(REPO_ROOT / "bin/toolkit"), "provenance", "collect", "--base", "main", "--format", "markdown"],
        cwd=repo, text=True, env=_clean_env(CODEX_THREAD_ID=ROOT, **{RECEIPT_ENV: json.dumps(receipt)}),
    )
    checked = provenance.validate_pr_provenance_body(
        body, expected_head_sha=head, expected_base_ref="main", expected_merge_base_sha=base,
    )
    assert checked["ok"] and checked["payload"]["telemetry_status"] == "auto_collected"
    current = checked["payload"]["current"]
    assert current["coarse_tokens"] == {
        "granularity": "1k", "input": 2000, "output": 1000, "cache_read": 1000, "cache_write": 0, "reasoning": 1000,
    }
    dev, = current["development"]
    assert dev["configured"] == {"provider": "example", "model": "requested-route", "effort": "xhigh"}
    assert dev["succeeded"] == [{"provider": "unknown", "model": "client-route", "effort": "unknown"}]
    assert [a["outcome"] for a in dev["attempts"]] == ["failed", "succeeded"]
    reviewer, = current["internal_review"]["passes"]
    assert reviewer["independence"] == "unknown" and reviewer["role"] == "security_reviewer"
    assert reviewer["head_sha"] == head and reviewer["coverage"] == "unconfirmed"
    assert checked["context"]["current"]["runtimes"] == [{"name": "codex", "version": None}]
    assert not any(value in body for value in (ROOT, REVIEWER, str(repo), "PRIVATE_", "ignored-compaction"))


def test_codex_stale_session_git_info_and_wrong_worktree_are_not_revision_evidence(workspace, tmp_path, monkeypatch):
    repo, base, _, receipt = workspace
    store = tmp_path / "codex-store"
    ids = _make_codex_store(store)
    monkeypatch.setenv("CODEX_HOME", str(store))
    monkeypatch.setenv("CODEX_THREAD_ID", ids["root"])
    assert provenance.collect_pr_provenance(repo=repo, base_ref="main")["payload"]["telemetry_status"] == "missing"
    monkeypatch.setenv("CODEX_THREAD_ID", ROOT)
    original = attempt(repo, usage={**ZERO, "total_tokens": 0})
    receipt["attempts"] = [original]
    conflict = attempt(repo, usage={**ZERO, "total_tokens": 1})
    content = attempt(repo, status="failed")
    content["post_model_request"]["error"] = "PRIVATE_PROVIDER_RESPONSE"
    wrong_cwd = copy.deepcopy(original)
    wrong_cwd["post_model_request"]["cwd"] = str(tmp_path)
    for invalid in (
        {**receipt, "head_sha": base},
        {**receipt, "root_session_id": REVIEWER},
        {**receipt, "attempts": [original, conflict]},
        {**receipt, "attempts": [content]},
        {**receipt, "attempts": [wrong_cwd]},
    ):
        monkeypatch.setenv(RECEIPT_ENV, json.dumps(invalid))
        assert provenance.collect_pr_provenance(repo=repo, base_ref="main")["payload"]["telemetry_status"] == "missing"
    sibling = tmp_path / "sibling"
    subprocess.run(["git", "worktree", "add", "--detach", str(sibling)], cwd=repo, capture_output=True, check=True)
    monkeypatch.setenv(RECEIPT_ENV, json.dumps(receipt))
    assert provenance.collect_pr_provenance(repo=sibling, base_ref="main")["payload"]["telemetry_status"] == "missing"
    monkeypatch.setenv("CODEX_THREAD_ID", REVIEWER)
    assert provenance.collect_pr_provenance(repo=repo, base_ref="main")["payload"]["telemetry_status"] == "missing"


@pytest.mark.parametrize("usage", [None, ZERO])
def test_codex_resume_and_cancellation_preserve_unknown_or_reported_usage(workspace, monkeypatch, usage):
    repo, _, _, receipt = workspace
    later = attempt(repo, 2, model="/private/model", status="cancelled", usage=usage)
    later["post_model_request"]["turn_id"] = "resumed-turn"
    receipt["attempts"] = [attempt(repo), later]
    monkeypatch.setenv(RECEIPT_ENV, json.dumps(receipt))
    result = provenance.collect_pr_provenance(repo=repo, base_ref="main")
    attempts = result["payload"]["current"]["development"][0]["attempts"]
    assert attempts[-1]["outcome"] == "aborted" and attempts[-1]["model"] == "unknown"
    exact = result["local_metrics"]["exact_tokens"]
    assert exact is None if usage is None else exact == {
        "input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "reasoning": 0,
    }
    assert result["local_metrics"]["exact_cost_usd"] is None
