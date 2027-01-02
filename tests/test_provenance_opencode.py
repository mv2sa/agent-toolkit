"""Offline controls for the OpenCode host receipt, not a recording of a live session."""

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
from tests.test_provenance import _init_git_repo, _make_readonly_opencode_db  # noqa: E402

ROOT = "ses_TESTROOT0001"
CHILD = "ses_TESTCHILD001"
MODEL = {"providerID": "example", "id": "observed-engine", "variant": "high"}
REQUESTED = {"providerID": "example", "id": "requested-route", "variant": "low"}
ZERO_USAGE = {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}


def step(number, *, agent="build", session=ROOT, turn=1, finish="stop", tokens=ZERO_USAGE):
    return {
        "session_id": session,
        "parent_id": None if session == ROOT else ROOT,
        "turn_id": f"msg_TESTTURN{turn:03}",
        "requested_model": REQUESTED,
        "message": {
            "type": "assistant",
            "id": f"msg_TESTSTEP{number:03}",
            "agent": agent,
            "model": MODEL,
            "finish": finish,
            "time": {"created": 1_800_000_000_000, "completed": 1_800_000_000_001},
            "tokens": tokens,
        },
    }


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    _, base, head = _init_git_repo(repo)
    monkeypatch.setenv("OPENCODE_SESSION_ID", ROOT)
    for name in ("CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID", RECEIPT_ENV):
        monkeypatch.delenv(name, raising=False)
    receipt = {"version": 1, "client": "opencode", "root_session_id": ROOT, "worktree": str(repo), "head_sha": head}
    return repo, base, head, receipt


def test_automatic_opencode_cli_uses_bound_metadata_once(checkout, monkeypatch):
    repo, base, head, receipt = checkout
    failed = step(1, finish="error")
    failed["message"]["error"] = {"type": "provider.rate-limit"}
    success = step(2)
    reviewer = step(3, agent="security-reviewer", session=CHILD, turn=2)
    second_review = step(4, agent="security-reviewer", session=CHILD, turn=3)
    success["message"]["tokens"] = {**ZERO_USAGE, "input": 1100}
    receipt["attempts"] = [failed, success, success, reviewer, second_review]
    monkeypatch.setenv(RECEIPT_ENV, json.dumps(receipt))
    args = [sys.executable, str(REPO_ROOT / "bin/toolkit"), "provenance", "collect", "--base", "main", "--format", "markdown"]
    body = subprocess.check_output(args, cwd=repo, text=True)
    checked = provenance.validate_pr_provenance_body(
        body, expected_head_sha=head, expected_merge_base_sha=base, expected_base_ref="main"
    )
    assert checked["ok"]
    payload = checked["payload"]
    assert payload["telemetry_status"] == "auto_collected"
    current = payload["current"]
    dev = current["development"][0]
    assert dev["configured"] == {"provider": "example", "model": "requested-route", "effort": "low"}
    assert dev["succeeded"] == [{"provider": "example", "model": "observed-engine", "effort": "high"}]
    assert [item["outcome"] for item in dev["attempts"]] == ["failed", "succeeded"]
    assert dev["attempts"][0]["failure_category"] == "rate-limit"
    assert current["coarse_tokens"]["input"] == 1000
    assert current["coarse_tokens"]["output"] == 0
    reviews = current["internal_review"]["passes"]
    assert len(reviews) == 2  # Distinct native turns can start at the same millisecond.
    assert all(
        p["role"] == "security_reviewer"
        and p["independence"] == "unknown"
        and p["head_sha"] == head
        and p["scope"] == "unknown"
        and p["coverage"] == "unconfirmed"
        for p in reviews
    )
    assert checked["context"]["current"]["runtimes"] == [{"name": "opencode", "version": None}]
    assert not any(value in body for value in (ROOT, CHILD, "msg_TEST", str(repo), "PRIVATE_"))


def test_opencode_rejects_unbound_stale_ambiguous_and_conflicting_receipts(checkout, monkeypatch, tmp_path):
    repo, base, _, receipt = checkout
    legacy_db = tmp_path / "opencode.db"
    _make_readonly_opencode_db(legacy_db)
    other = tmp_path / "sibling"
    subprocess.run(["git", "worktree", "add", "--detach", str(other)], cwd=repo, capture_output=True, check=True)
    receipt["attempts"] = [step(1)]
    conflict = copy.deepcopy(receipt["attempts"][0])
    conflict["message"]["finish"] = "tool-calls"
    content = copy.deepcopy(receipt["attempts"][0])
    content["message"]["content"] = [{"text": "PRIVATE_ASSISTANT_CONTENT"}]
    cases = [
        "",
        json.dumps({**receipt, "head_sha": base}),
        json.dumps({**receipt, "worktree": str(other)}),
        json.dumps({**receipt, "root_session_id": CHILD}),
        json.dumps({**receipt, "attempts": [step(1), conflict]}),
        json.dumps({**receipt, "attempts": [content]}),
        json.dumps({**receipt, "attempts": [{**step(1, session=CHILD), "parent_id": "ses_UNRELATED01"}]}),
        json.dumps(receipt).replace('"version": 1', '"version": 0, "version": 1'),
        json.dumps({**receipt, "oversized": "x" * 65536}),
    ]
    for raw in cases:
        monkeypatch.setenv(RECEIPT_ENV, raw)
        assert provenance.collect_pr_provenance(repo=repo, base_ref="main", db_path=legacy_db)["payload"]["telemetry_status"] == "missing"
    monkeypatch.setenv(RECEIPT_ENV, json.dumps(receipt))
    for args in ({"repo": other}, {"repo": repo, "head_rev": base}, {"repo": repo, "review_head_rev": base}):
        assert provenance.collect_pr_provenance(base_ref="main", **args)["payload"]["telemetry_status"] == "missing"
    monkeypatch.setenv("CODEX_THREAD_ID", "00000000-0000-4000-8000-000000000001")
    assert provenance.collect_pr_provenance(repo=repo, base_ref="main")["payload"]["telemetry_status"] == "missing"

    root = "ses_ROOT00000001"
    assert provenance.collect_pr_provenance(
        repo=repo, base_ref="main", session_ids=[root], db_path=legacy_db
    )["payload"]["telemetry_status"] == "auto_collected"


@pytest.mark.parametrize("usage", [None, ZERO_USAGE, {**ZERO_USAGE, "output": False}])
def test_opencode_resume_missing_route_and_usage_stay_distinct(checkout, monkeypatch, usage):
    repo, _, _, receipt = checkout
    resumed = step(2, agent="reviewer", turn=2, tokens=usage)
    resumed["message"]["model"] = {"id": "/private/path", "providerID": ROOT, "variant": "msg_TESTSTEP001"}
    del resumed["requested_model"]
    receipt["attempts"] = [step(1), resumed]
    monkeypatch.setenv(RECEIPT_ENV, json.dumps(receipt))
    result = provenance.collect_pr_provenance(repo=repo, base_ref="main")
    current = result["payload"]["current"]
    review = current["internal_review"]["passes"][0]
    assert review["independence"] == "self_same_session"
    assert review["succeeded"] == {"provider": "unknown", "model": "unknown", "effort": "unknown"}
    assert review["configured"] is None
    assert result["local_metrics"]["exact_cost_usd"] is None
    if usage is ZERO_USAGE:
        assert result["local_metrics"]["exact_tokens"]["input"] == 0
        assert current["coarse_tokens"]["input"] == 0
    else:
        assert current["coarse_tokens"] is None


@pytest.mark.parametrize("session", [ROOT, CHILD])
def test_opencode_reviewer_only_receipt_cannot_prove_freshness(checkout, monkeypatch, session):
    repo, _, _, receipt = checkout
    receipt["attempts"] = [step(1, session=session)]
    monkeypatch.setenv(RECEIPT_ENV, json.dumps(receipt))
    before = provenance.collect_pr_provenance(repo=repo, base_ref="main")
    prior_body = provenance.render_pr_provenance_markdown(before["payload"], context_payload=before["context"])
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-qm", "next"],
        cwd=repo, check=True,
    )
    receipt["head_sha"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    receipt["attempts"] = [step(2, agent="reviewer", session=session, turn=2)]
    monkeypatch.setenv(RECEIPT_ENV, json.dumps(receipt))
    payload = provenance.collect_pr_provenance(repo=repo, base_ref="main", prior_body=prior_body)["payload"]
    assert payload["telemetry_status"] == "partial"
    review = payload["current"]["internal_review"]
    assert review["mode"] == review["passes"][0]["independence"] == "unknown"
    assert payload["revisions"][0]["head_sha"] == before["payload"]["current"]["head_sha"]


@pytest.mark.parametrize("declare_review", [False, True])
def test_in_bounds_opencode_receipt_fits_v1_after_expansion(checkout, monkeypatch, declare_review):
    repo, base, head, receipt = checkout
    attempts = [step(1)]
    for i in range(2, 122):
        item = step(i, agent="reviewer", session=CHILD, turn=(i - 2) // 10 + 2)
        item["message"]["model"] = {"providerID": "p" * 64, "id": "m" * 122 + str(i), "variant": "v" * 24}
        del item["message"]["tokens"]
        del item["requested_model"]
        attempts.append(item)
    raw = json.dumps({**receipt, "attempts": attempts}, separators=(",", ":"))
    assert len(raw.encode()) < 65536
    monkeypatch.setenv(RECEIPT_ENV, raw)
    args = [sys.executable, str(REPO_ROOT / "bin/toolkit"), "provenance", "collect", "--base", "main", "--format", "markdown"]
    if declare_review:
        args.extend(["--review-mode", "unknown", "--review-strategy", "unknown", "--self-reviewed"])
    body = subprocess.check_output(args, cwd=repo, text=True)
    checked = provenance.validate_pr_provenance_body(body, expected_head_sha=head, expected_merge_base_sha=base)
    assert checked["ok"] and checked["payload"]["telemetry_status"] == "partial"
    review = checked["payload"]["current"]["internal_review"]
    passes = review["passes"]
    if declare_review:
        assert review["mode"] == review["strategy"] == "unknown"
        assert passes[-1]["independence"] == "self_same_session"
        passes = passes[:-1]
    assert 0 < len(passes) < 12
    assert passes[-1]["succeeded"]["model"].endswith("121")


@pytest.mark.parametrize("with_receipt", [False, True])
def test_opencode_next_head_fits_prior_history_without_losing_declarations(checkout, monkeypatch, tmp_path, with_receipt):
    repo, base, head, receipt = checkout
    monkeypatch.setenv(RECEIPT_ENV, json.dumps({**receipt, "attempts": [step(1)]}))
    previous = provenance.collect_pr_provenance(repo=repo, base_ref="main")
    payload, context = previous["payload"], previous["context"]
    archive = provenance._archive_prior_revision(payload, "f" * 40)[0]
    for i in range(1, 31):
        payload["revisions"].append({
            **archive,
            "head_sha": f"{i:040x}",
            "dev_succeeded": [{**archive["dev_succeeded"][0]} for _ in range(5)],
        })
    refs = [ref for revision in payload["revisions"] for ref in revision["dev_succeeded"]]
    available = provenance.PROV_MAX_BYTES - 8 - len(provenance.canonical_json(payload).encode("utf-8"))
    width, remainder = divmod(available, len(refs))
    assert width > 0
    for i, ref in enumerate(refs):
        ref["model"] += "m" * (width + (i < remainder))
    context["revisions"] = [
        {**context["current"], "head_sha": revision["head_sha"]} for revision in payload["revisions"]
    ]
    prior = tmp_path / "prior.md"
    prior.write_text(provenance.render_pr_provenance_markdown(payload, context_payload=context), encoding="utf-8")
    prior_check = provenance.validate_pr_provenance_body(prior.read_text(encoding="utf-8"))
    assert prior_check["ok"] and prior_check["contextStatus"] == "present"

    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-qm", "next"],
        cwd=repo, check=True,
    )
    next_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    args = [
        sys.executable, str(REPO_ROOT / "bin/toolkit"), "provenance", "collect",
        "--base", "main", "--prior-body", str(prior), "--format", "markdown",
    ]
    if with_receipt:
        monkeypatch.setenv(RECEIPT_ENV, json.dumps({**receipt, "head_sha": next_head, "attempts": [step(2)]}))
        args.extend([
            "--review-strategy", "unknown",
            "--review-pass", "code_reviewer=example/declared-code",
            "--review-pass", "security_reviewer=example/declared-security",
        ])
    else:
        monkeypatch.delenv(RECEIPT_ENV)
    body = subprocess.check_output(args, cwd=repo, text=True)
    checked = provenance.validate_pr_provenance_body(body, expected_head_sha=next_head, expected_merge_base_sha=base)
    assert checked["ok"] and checked["contextStatus"] == "present"
    kept_heads = [revision["head_sha"] for revision in checked["payload"]["revisions"]]
    assert len(kept_heads) < 31 and kept_heads[-1] == head
    assert [revision["head_sha"] for revision in checked["context"]["revisions"]] == kept_heads
    assert checked["payload"]["telemetry_status"] == ("partial" if with_receipt else "missing")
    if with_receipt:
        review = checked["payload"]["current"]["internal_review"]
        assert review["strategy"] == "unknown"
        assert [p["succeeded"]["model"] for p in review["passes"]] == ["declared-code", "declared-security"]
