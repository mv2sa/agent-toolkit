"""Offline wire-size and refresh controls for the provenance history."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from lib.toolkit import provenance as p  # noqa: E402
from lib.toolkit.installer import ToolkitPaths  # noqa: E402
from tests.test_provenance import _init_git_repo  # noqa: E402

CUTOFF_A = "2025-01-01T00:00:00Z"
CUTOFF_B = "2025-01-01T00:00:02Z"
LONG_REFS = [f"{'p' * 64}/{'m' * 126}{i:02d}#{'v' * 24}" for i in range(10)]
HUMAN_REVIEWS = ["human:independent_human:full_diff:LGTM=human"] * 10
ROOT = "ses_SYNTHETICROOT"


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    _, base, head = _init_git_repo(repo)
    for variable in (
        "OPENCODE_SESSION_ID", "CODEX_THREAD_ID",
        "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID",
    ):
        monkeypatch.delenv(variable, raising=False)
    return {"repo": repo, "base_ref": "main"}, base, head


def advance(repo):
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-qm", "next"],
        cwd=repo, check=True,
    )
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()


def body(result):
    return p.render_pr_provenance_markdown(result["payload"], context_payload=result["context"])


def set_recorded_time(result, recorded_at):
    result["payload"]["current"]["recorded_at"] = recorded_at
    result["context"]["current"]["recorded_at"] = recorded_at


def wire_size(payload):
    return len(p.canonical_json(payload).encode("utf-8")) + 1


def compact_fixture_body(result):
    prefix, core = body(result).split("<!-- pr-provenance:v1\n", 1)
    _, suffix = core.split("\n-->", 1)
    fixture = f"{prefix}<!-- pr-provenance:v1\n{p.canonical_json(result['payload'])}\n-->{suffix}"
    assert p.validate_pr_provenance_body(fixture)["ok"]
    return fixture


def write_reused_session(path):
    cutoff = p._parse_iso_utc_ms(CUTOFF_B)
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER);
            CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
            CREATE TABLE session_part (message_id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        """)
        conn.execute("INSERT INTO session_v2 VALUES (?, NULL, 'build', '{}', ?)", (ROOT, cutoff - 1_000))
        for name, offset, tokens in (("middle", -250, 5_100), ("early-current", -100, 300), ("current", 1_000, 1_200)):
            completed = cutoff + offset
            data = {
                "agent": "build", "finish": "stop",
                "model": {"providerID": "example", "id": name},
                "time": {"created": completed - 1, "completed": completed},
                "tokens": {"input": tokens},
            }
            conn.execute(
                "INSERT INTO session_message VALUES (?, ?, 'assistant', ?, ?)",
                (name, ROOT, json.dumps(data), completed - 1),
            )


@pytest.mark.parametrize("middle_ai", [False, True])
def test_wire_compaction_preserves_the_same_head_refresh_cutoff(checkout, tmp_path, middle_ai):
    args, base, oldest_head = checkout
    oldest = p.collect_pr_provenance(**args, dev_declarations=["example/earlier-ai"])
    set_recorded_time(oldest, CUTOFF_A)
    middle_head = advance(args["repo"])
    middle_options = (
        {"dev_declarations": LONG_REFS}
        if middle_ai else {"manual_only": True, "review_pass_declarations": HUMAN_REVIEWS}
    )
    middle = p.collect_pr_provenance(**args, prior_body=body(oldest), **middle_options)
    set_recorded_time(middle, CUTOFF_B)
    current_head = advance(args["repo"])
    declared = [f"{role}={ref}" for role in sorted(p.DEV_ROLES)[:4] for ref in LONG_REFS * 2][:66]
    current_options = {
        "dev_declarations": declared,
        "review_pass_declarations": ["code_reviewer=example/code", "security_reviewer=example/security"],
        "review_strategy": "unknown",
    }
    standalone = p.collect_pr_provenance(**args, **current_options)["payload"]
    assert 30_000 < wire_size(standalone) <= p.PROV_MAX_BYTES
    current = p.collect_pr_provenance(**args, **current_options, prior_body=body(middle))
    current_body = body(current)
    checked = p.validate_pr_provenance_body(current_body, expected_head_sha=current_head, expected_merge_base_sha=base)
    assert checked["ok"] and checked["contextStatus"] == "present"
    assert checked["payload"]["current"]["development"] == standalone["current"]["development"]
    assert checked["payload"]["current"]["internal_review"] == standalone["current"]["internal_review"]
    revisions = checked["payload"]["revisions"]
    assert revisions[-1]["head_sha"] == middle_head and revisions[-1]["recorded_at"] == CUTOFF_B
    assert sum(len(rev["dev_succeeded"]) for rev in revisions) == 1
    if not middle_ai:
        assert revisions[0]["head_sha"] == oldest_head
    assert [r["head_sha"] for r in checked["context"]["revisions"]] == [r["head_sha"] for r in revisions]

    db = tmp_path / "synthetic.db"
    write_reused_session(db)
    refresh = {"session_ids": [ROOT], "db_path": db, "prior_body": current_body}
    coarse = p.collect_pr_provenance(**args, **refresh)
    assert coarse["local_metrics"]["exact_tokens"]["input"] == 1_200
    assert [m["model"] for d in coarse["payload"]["current"]["development"] for m in d["succeeded"]] == ["current"]
    if middle_ai:
        paths = ToolkitPaths.from_env(tmp_path / "home")
        p.append_local_provenance_ledger(
            paths, payload=middle["payload"], pr_ref="example/repo#1",
            local_metrics={"watermark_done_ms": p._parse_iso_utc_ms(CUTOFF_B) - 250},
        )
        exact = p.collect_pr_provenance(**args, **refresh, paths=paths)
        assert exact["local_metrics"]["exact_tokens"]["input"] == 1_500


@pytest.mark.parametrize("limit", ["bytes", "count"])
def test_manual_history_preserves_older_ai_use_and_the_latest_cutoff(checkout, tmp_path, limit):
    args, base, head = checkout
    previous = p.collect_pr_provenance(**args, manual_only=True, review_pass_declarations=HUMAN_REVIEWS)
    older_ai = p.collect_pr_provenance(**args, dev_declarations=["example/earlier-ai"])
    payload, context = previous["payload"], previous["context"]
    ai_summary = p._archive_prior_revision(older_ai["payload"], "f" * 40)[0]
    human_summary = p._archive_prior_revision(payload, "f" * 40)[0]
    history = payload["revisions"]
    older_head = "1" * 40
    history.append({**ai_summary, "head_sha": older_head})
    for index in range(2, 51):
        summary = {**human_summary, "head_sha": f"{index:040x}"}
        if limit == "count":
            summary.update(internal_review_mode="none", internal_review_succeeded=[])
        history.append(summary)
        if wire_size(payload) > p.PROV_MAX_BYTES:
            history.pop()
            break
    assert (len(history) == 50) == (limit == "count")
    context["revisions"] = [{**context["current"], "head_sha": r["head_sha"]} for r in (history[0], history[-1])]
    context["revisions"][0]["recorded_at"] = history[0]["recorded_at"]
    prior = tmp_path / "prior.md"
    prior.write_text(compact_fixture_body(previous), encoding="utf-8")
    next_head = advance(args["repo"])
    cli = [sys.executable, str(REPO_ROOT / "bin/toolkit"), "--home", str(tmp_path / "home"), "provenance"]
    options = ["--base", "main", "--manual-only", "--prior-body", str(prior)]
    for review in HUMAN_REVIEWS:
        options.extend(["--review-pass", review])
    result = subprocess.check_output([*cli, "collect", "--format", "markdown", *options], cwd=args["repo"], text=True)
    checked = p.validate_pr_provenance_body(result, expected_head_sha=next_head, expected_merge_base_sha=base)
    assert checked["ok"] and checked["contextStatus"] == "present"
    observed = checked["payload"]
    assert observed["telemetry_status"] == "manual_declared"
    assert len(observed["current"]["internal_review"]["passes"]) == len(HUMAN_REVIEWS)
    assert observed["revisions"][0]["head_sha"] == older_head
    assert observed["revisions"][-1]["head_sha"] == head
    assert "earlier revisions used AI models" in p.render_plain_disclosure(observed)
    if limit == "bytes":
        record = subprocess.check_output([*cli, "record", "--pr-ref", "example/repo#1", *options], cwd=args["repo"], text=True)
        assert json.loads(record)["ok"]


def test_archive_review_limit_keeps_an_ai_review_after_ten_human_passes(checkout):
    args, _, head = checkout
    prior = p.collect_pr_provenance(
        **args, dev_declarations=["human_manual=human"],
        review_pass_declarations=[*HUMAN_REVIEWS, "security_reviewer=example/late-ai-review"],
    )
    advance(args["repo"])
    current = p.collect_pr_provenance(**args, manual_only=True, prior_body=body(prior))["payload"]
    archive = current["revisions"][0]
    reviews = archive["internal_review_succeeded"]
    assert archive["head_sha"] == head and not archive["dev_succeeded"]
    assert len(reviews) == 10 and reviews[-1]["model"] == "late-ai-review"
    assert "earlier revisions used AI models" in p.render_plain_disclosure(current)
    assert "example/late-ai-review" in p.render_upstream_models_markdown(current)


def test_missing_telemetry_keeps_its_status_and_cutoff_with_a_near_limit_prior(checkout):
    args, base, head = checkout
    prior = p.collect_pr_provenance(**args, dev_declarations=["example/previous"])
    payload = prior["payload"]
    archive = p._archive_prior_revision(payload, "f" * 40)[0]
    entries = []
    for index in range(1, 31):
        refs = [dict(archive["dev_succeeded"][0]) for _ in range(5)]
        entries.extend(refs)
        payload["revisions"].append({**archive, "head_sha": f"{index:040x}", "dev_succeeded": refs})
    width, remainder = divmod(p.PROV_MAX_BYTES - 4 - wire_size(payload), len(entries))
    for index, ref in enumerate(entries):
        ref["model"] += "m" * (width + (index < remainder))
    prior_body = compact_fixture_body(prior)
    next_head = advance(args["repo"])
    missing = p.collect_pr_provenance(**args, prior_body=prior_body)
    checked = p.validate_pr_provenance_body(body(missing), expected_head_sha=next_head, expected_merge_base_sha=base)
    assert checked["ok"] and checked["contextStatus"] == "present"
    assert checked["payload"]["telemetry_status"] == "missing"
    assert checked["payload"]["revisions"][-1]["head_sha"] == head


def test_collection_fails_when_declarations_and_the_cutoff_alone_exceed_the_limit(checkout):
    args, _, _ = checkout
    prior = p.collect_pr_provenance(**args, manual_only=True)
    advance(args["repo"])
    declared = [f"{role}={ref}" for role in sorted(p.DEV_ROLES)[:4] for ref in LONG_REFS * 2][:72]
    current = p.collect_pr_provenance(**args, dev_declarations=declared)["payload"]
    assert p.PROV_MAX_BYTES - 100 < wire_size(current) <= p.PROV_MAX_BYTES
    with pytest.raises(ValueError, match="exceeds the v1 byte budget"):
        p.collect_pr_provenance(**args, dev_declarations=declared, prior_body=body(prior))
