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


def advance_head(repo):
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-qm", "next"],
        cwd=repo, check=True,
    )
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()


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
    receipt["head_sha"] = advance_head(repo)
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

    next_head = advance_head(repo)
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


@pytest.mark.parametrize("case", ["manual_bytes", "declared_human_bytes", "manual_count"])
def test_manual_provenance_fits_history_without_hiding_prior_ai(checkout, tmp_path, case):
    repo, base, head, _ = checkout
    count_limit = case == "manual_count"
    reviews = ["human:independent_human:full_diff:LGTM=human"] * 10
    manual = provenance.collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, review_pass_declarations=reviews)
    ai = provenance.collect_pr_provenance(
        repo=repo, base_ref="main",
        dev_declarations=["human_manual=human"] if count_limit else ["example/earlier-ai"],
        review_pass_declarations=["security_reviewer=example/earlier-ai"] if count_limit else None,
    )
    payload, context = manual["payload"], manual["context"]
    ai_summary = provenance._archive_prior_revision(ai["payload"], "f" * 40)[0]
    human_summary = provenance._archive_prior_revision(payload, "f" * 40)[0]
    ai_head = "1" * 40
    history = payload["revisions"]
    history.append({**ai_summary, "head_sha": ai_head})
    for i in range(2, 51):
        summary = {**human_summary, "head_sha": f"{i:040x}"}
        if count_limit:
            summary.update(internal_review_mode="none", internal_review_succeeded=[])
        history.append(summary)
        if len(provenance.canonical_json(payload).encode("utf-8")) + 1 > provenance.PROV_MAX_BYTES:
            history.pop()
            break
    assert (len(history) == 50) == count_limit
    context["revisions"] = [
        {**context["current"], "head_sha": r["head_sha"], "recorded_at": r["recorded_at"]}
        for r in (history[0], history[-1])
    ]
    prior_body = provenance.render_pr_provenance_markdown(payload, context_payload=context)
    prior_check = provenance.validate_pr_provenance_body(prior_body)
    assert prior_check["ok"] and prior_check["contextStatus"] == "present"
    prior = tmp_path / "manual-prior.md"
    prior.write_text(prior_body, encoding="utf-8")

    next_head = advance_head(repo)
    cli = [sys.executable, str(REPO_ROOT / "bin/toolkit"), "--home", str(tmp_path / "toolkit-home"), "provenance"]
    args = ["--base", "main", "--prior-body", str(prior)]
    args.extend(["--dev", "human_manual=human"] if case == "declared_human_bytes" else ["--manual-only"])
    for review in reviews:
        args.extend(["--review-pass", review])
    result = subprocess.check_output([*cli, "collect", "--format", "markdown", *args], cwd=repo, text=True)
    checked = provenance.validate_pr_provenance_body(result, expected_head_sha=next_head, expected_merge_base_sha=base)
    assert checked["ok"] and checked["contextStatus"] == "present"
    raw_core = provenance._extract_blocks_and_visible(result)[0][0]
    assert len(raw_core.encode("utf-8")) <= provenance.PROV_MAX_BYTES
    observed = checked["payload"]
    assert observed["telemetry_status"] == "manual_declared"
    assert observed["current"]["development"] == payload["current"]["development"]
    kept_reviews = observed["current"]["internal_review"]["passes"]
    assert len(kept_reviews) == len(reviews) and all(p["independence"] == "independent_human" for p in kept_reviews)
    kept = [r["head_sha"] for r in observed["revisions"]]
    assert len(kept) <= len(history) and kept[0] == ai_head and kept[-1] == head
    assert [r["head_sha"] for r in checked["context"]["revisions"]] == [ai_head, history[-1]["head_sha"], head]
    assert "earlier revisions used AI models" in provenance.render_plain_disclosure(observed)
    assert "example/earlier-ai" in provenance.render_upstream_models_markdown(observed)
    if case == "manual_bytes":
        recorded = subprocess.check_output([*cli, "record", "--pr-ref", "example/repo#1", *args], cwd=repo, text=True)
        assert json.loads(recorded)["ok"]


@pytest.mark.parametrize(("current_count", "earlier_role"), [(68, "development"), (68, "review"), (72, "development")])
def test_tight_declarations_preserve_a_minimal_prior_ai_summary(checkout, current_count, earlier_role):
    repo, base, head, _ = checkout
    refs = [f"{'p' * 64}/{'m' * 126}{i:02d}#{'v' * 24}" for i in range(10)]
    prior_dev = [f"primary_author={ref}" for ref in refs]
    prior_reviews = []
    if earlier_role == "review":
        prior_dev = ["human_manual=human"]
        prior_reviews = ["human=human"] * 10 + [f"security_reviewer={refs[0]}"]
    prior = provenance.collect_pr_provenance(
        repo=repo, base_ref="main", dev_declarations=prior_dev, review_pass_declarations=prior_reviews
    )
    prior_body = provenance.render_pr_provenance_markdown(prior["payload"], context_payload=prior["context"])
    next_head = advance_head(repo)
    declarations = [f"{role}={ref}" for role in sorted(provenance.DEV_ROLES)[:4] for ref in refs * 2]
    args = {"repo": repo, "base_ref": "main", "dev_declarations": declarations[:current_count]}
    current = provenance.collect_pr_provenance(**args)
    current_size = len(provenance.canonical_json(current["payload"]).encode("utf-8")) + 1
    assert 31_000 <= current_size <= provenance.PROV_MAX_BYTES
    if current_count == 72:
        # Current declarations leave less space than even one truthful prior summary.
        with pytest.raises(ValueError, match="exceeds the v1 byte budget"):
            provenance.collect_pr_provenance(**args, prior_body=prior_body)
        return

    collected = provenance.collect_pr_provenance(**args, prior_body=prior_body)
    payload = collected["payload"]
    assert payload["current"]["development"] == current["payload"]["current"]["development"]
    assert len(payload["revisions"]) == 1
    previous = payload["revisions"][0]
    assert previous["head_sha"] == head
    witness = previous["dev_succeeded"] + previous["internal_review_succeeded"]
    assert len(witness) == 1 and "p" * 64 == witness[0]["provider"]
    assert witness[0]["model"] in {"m" * 126 + f"{i:02d}" for i in range(10)}
    body = provenance.render_pr_provenance_markdown(payload, context_payload=collected["context"])
    checked = provenance.validate_pr_provenance_body(body, expected_head_sha=next_head, expected_merge_base_sha=base)
    assert checked["ok"] and checked["contextStatus"] == "present"
    assert checked["context"]["revisions"][0]["head_sha"] == head


def test_archiving_pass_eleven_preserves_prior_ai_review(checkout):
    repo, _, head, _ = checkout
    previous = provenance.collect_pr_provenance(
        repo=repo, base_ref="main",
        dev_declarations=["human_manual=human"],
        review_pass_declarations=["human=human"] * 10 + ["security_reviewer=example/late-ai-review"],
    )
    prior_body = provenance.render_pr_provenance_markdown(previous["payload"], context_payload=previous["context"])
    assert provenance.validate_pr_provenance_body(prior_body)["ok"]
    advance_head(repo)

    current = provenance.collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, prior_body=prior_body)
    payload = current["payload"]
    archive = payload["revisions"][0]
    assert archive["head_sha"] == head and archive["dev_succeeded"] == []
    reviews = archive["internal_review_succeeded"]
    assert len(reviews) == 10 and reviews[-1]["model"] == "late-ai-review"
    assert "earlier revisions used AI models" in provenance.render_plain_disclosure(payload)
    assert "example/late-ai-review" in provenance.render_upstream_models_markdown(payload)
