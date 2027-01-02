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
from tests.test_provenance_adapters import _turn_events, _write_jsonl  # noqa: E402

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


def test_revision_count_cap_cannot_discard_the_only_fitting_ai_reference(checkout):
    args, _, head = checkout
    small = p.collect_pr_provenance(**args, dev_declarations=["other=p/m#e"])
    large = p.collect_pr_provenance(**args, dev_declarations=[f"primary_author={LONG_REFS[0]}"])
    prior = p.collect_pr_provenance(**args, manual_only=True)
    small_summary = p._archive_prior_revision(small["payload"], "f" * 40)[0]
    large_summary = p._archive_prior_revision(large["payload"], "f" * 40)[0]
    older_head = "1" * 40
    history = prior["payload"]["revisions"]
    history.append({**small_summary, "head_sha": older_head})
    history.extend({**large_summary, "head_sha": f"{i:040x}"} for i in range(2, 51))
    prior_text = compact_fixture_body(prior)
    advance(args["repo"])
    supplied = [f"{role}={ref}" for role in sorted(p.DEV_ROLES)[:4] for ref in LONG_REFS * 2][:70]

    result = p.collect_pr_provenance(**args, dev_declarations=supplied, prior_body=prior_text)
    checked = p.validate_pr_provenance_body(body(result))
    assert checked["ok"] and checked["contextStatus"] == "present"
    kept = checked["payload"]["revisions"]
    assert [item["head_sha"] for item in kept] == [older_head, head]
    assert [item["model"] for item in kept[0]["dev_succeeded"]] == ["m"]


def test_reference_cap_preserves_an_affordable_witness_from_the_eleventh_model(checkout):
    args, _, head = checkout
    prior = p.collect_pr_provenance(
        **args, dev_declarations=[*[f"primary_author={ref}" for ref in LONG_REFS], "other=p/m#e"],
    )
    advance(args["repo"])
    supplied = [f"{role}={ref}" for role in sorted(p.DEV_ROLES)[:4] for ref in LONG_REFS * 2][:71]
    repeated = supplied[-1]
    supplied = [spec.replace("p" * 64, "p" * 32, 1) if spec == repeated else spec for spec in supplied]
    result = p.collect_pr_provenance(**args, dev_declarations=supplied, prior_body=body(prior))
    checked = p.validate_pr_provenance_body(body(result))
    assert checked["ok"] and checked["contextStatus"] == "present"
    kept = checked["payload"]["revisions"]
    assert [item["head_sha"] for item in kept] == [head]
    assert [item["model"] for item in kept[0]["dev_succeeded"]] == ["m"]
    prior["payload"]["current"]["development"].pop()
    with pytest.raises(ValueError, match="exceeds the v1 byte budget"):
        p.collect_pr_provenance(**args, dev_declarations=supplied, prior_body=body(prior))


@pytest.mark.parametrize("successful_group", ["development", "review"])
def test_oversized_automatic_telemetry_keeps_a_real_success_and_declarations(checkout, tmp_path, successful_group):
    args, _, head = checkout
    db = tmp_path / "oversized.db"
    write_reused_session(db)
    start_ms = p._parse_iso_utc_ms(CUTOFF_B)
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM session_message")  # The entire database is a disposable fixture.

        def attempt(agent, offset, index, *, succeeded):
            created = start_ms + offset
            data = {
                "agent": agent, "time": {"created": created, "completed": created + 1},
                "model": {"providerID": "p" * 64, "id": "m" * 125 + f"{index:03}", "variant": "v" * 24},
                "finish": "stop" if succeeded else "error",
            }
            conn.execute(
                "INSERT INTO session_message VALUES (?, ?, 'assistant', ?, ?)",
                (f"step-{created}", ROOT, json.dumps(data), created),
            )

        for group, agent in enumerate(("build", "architect", "artist", "explorer")):
            for index in range(20):
                attempt(agent, group * 100 + index + 1, index, succeeded=successful_group == "development" and group == index == 0)
        for turn in range(11):
            offset = 1_000 + turn * 100
            conn.execute("INSERT INTO session_message VALUES (?, ?, 'user', '{}', ?)", (f"turn-{turn}", ROOT, start_ms + offset))
            for index in range(12):
                attempt("reviewer", offset + index + 1, index, succeeded=successful_group == "review" and turn == index == 0)
    review_options = (
        {"review_mode": "self_review", "self_reviewed": True} if successful_group == "review"
        else {"review_pass_declarations": HUMAN_REVIEWS[:1]}
    )
    collected = p.collect_pr_provenance(
        **args, session_ids=[ROOT], db_path=db, dev_declarations=["human_manual=human"],
        review_strategy="unknown", **review_options,
    )
    checked = p.validate_pr_provenance_body(body(collected), expected_head_sha=head)
    assert checked["ok"] and checked["digest"] == collected["digest"]
    assert checked["payload"]["telemetry_status"] == "partial"
    current = checked["payload"]["current"]
    assert current["development"][-1]["actor_type"] == "human" and len(current["development"]) < 5
    review = current["internal_review"]
    assert review["strategy"] == "unknown" and len(review["passes"]) < 11
    assert [item["pass"] for item in review["passes"]] == list(range(1, len(review["passes"]) + 1))
    if successful_group == "review":
        assert review["mode"] == "self_review"
        assert any(item["succeeded"] and item["head_sha"] == head for item in review["passes"])
    else:
        assert review["passes"][-1]["independence"] == "independent_human"
        assert any(item["succeeded"] for item in current["development"])
    advance(args["repo"])
    manual = p.collect_pr_provenance(**args, manual_only=True, prior_body=body(collected))["payload"]
    assert "earlier revisions used AI models" in p.render_plain_disclosure(manual)


@pytest.mark.parametrize("oldest_order", ["before", "after", "rewritten"])
def test_refresh_keeps_same_watermark_hashes_after_pruning_public_history(checkout, tmp_path, oldest_order):
    args, _, oldest_head = checkout
    paths = ToolkitPaths.from_env(tmp_path / "home")
    codex_home = tmp_path / "codex"
    ledger = {"paths": paths, "pr_ref": "example/repo#1"}

    def external(index, tokens, *, delay=False):
        sid = f"019a0000-0000-7000-8000-{index:012}"
        records = _turn_events(f"turn-{index}", 0, model=f"engine-{index}", usage={"input_tokens": tokens, "output_tokens": 0})
        if delay:
            records[-1]["timestamp"] = "2026-12-28T10:00:04.001Z"
        _write_jsonl(codex_home / "sessions" / f"rollout-2026-12-28T10-00-00-{sid}.jsonl", [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": sid, "source": "cli", "model_provider": "example"}},
            *records,
        ])
        return f"codex:{sid}"

    oldest_session = external(1, 5_100)
    middle_session = external(2, 2_100)
    same_ms_session = external(3, 400)
    later_session = external(4, 500, delay=True)
    store = {"external_stores": {"codex": codex_home}, "paths": paths}
    cutoff = {"since_iso": "2026-12-28T10:00:00Z"}
    oldest = p.collect_pr_provenance(**args, **store, **cutoff, external_sessions=[oldest_session])
    if oldest_order == "rewritten":
        oldest_head = "a" * 40
        oldest["payload"]["current"]["head_sha"] = oldest_head
    if oldest_order == "before":
        p.append_local_provenance_ledger(**ledger, payload=oldest["payload"], local_metrics=oldest["local_metrics"])
    unrelated = p.collect_pr_provenance(**args, **store, **cutoff, external_sessions=[same_ms_session])
    unrelated["payload"]["current"]["head_sha"] = "d" * 40
    p.append_local_provenance_ledger(paths, pr_ref="example/other#1", payload=unrelated["payload"], local_metrics=unrelated["local_metrics"])
    middle_head = advance(args["repo"])
    middle = p.collect_pr_provenance(**args, **store, **cutoff, external_sessions=[middle_session], dev_declarations=LONG_REFS)
    p.append_local_provenance_ledger(**ledger, payload=middle["payload"], local_metrics=middle["local_metrics"])
    if oldest_order != "before":
        p.append_local_provenance_ledger(**ledger, payload=oldest["payload"], local_metrics=oldest["local_metrics"])
    # A same-PR checkpoint at the same millisecond outside B's Git ancestry
    # must not suppress C's new turn just because its ledger row exists.
    unrelated["payload"]["current"]["head_sha"] = subprocess.check_output(
        ["git", "rev-parse", "main"], cwd=args["repo"], text=True,
    ).strip()
    p.append_local_provenance_ledger(**ledger, payload=unrelated["payload"], local_metrics=unrelated["local_metrics"])
    assert oldest["local_metrics"]["watermark_done_ms"] == middle["local_metrics"]["watermark_done_ms"]
    assert not set(oldest["local_metrics"]["included_msg_hashes"]) & set(middle["local_metrics"]["included_msg_hashes"])
    middle["payload"]["revisions"] = p._archive_prior_revision(oldest["payload"], middle_head)

    advance(args["repo"])
    supplied = [f"{role}={ref}" for role in sorted(p.DEV_ROLES)[:4] for ref in LONG_REFS * 2][:67]
    refresh = {
        "external_sessions": [oldest_session, middle_session, same_ms_session, later_session],
        "dev_declarations": supplied,
    }
    current = p.collect_pr_provenance(**args, **store, **refresh, prior_body=body(middle))
    assert current["local_metrics"]["exact_tokens"]["input"] == 900
    kept = [entry["head_sha"] for entry in current["payload"]["revisions"]]
    assert kept[-1] == middle_head
    assert (oldest_head in kept) == (oldest_order == "rewritten")
    rendered = body(current)
    for record_current in (False, True):
        if record_current:
            p.append_local_provenance_ledger(**ledger, payload=current["payload"], local_metrics=current["local_metrics"])
        repeated = p.collect_pr_provenance(**args, **store, **refresh, prior_body=rendered)
        assert repeated["local_metrics"]["exact_tokens"]["input"] == 900
        assert p.validate_pr_provenance_body(body(repeated))["ok"]
    boundary = current["payload"]["revisions"][-1]
    stale = {**boundary, "recorded_at": CUTOFF_A}
    lookup = {"current_head": current["payload"]["current"]["head_sha"], "chain_head_shas": kept}
    assert p._load_local_watermark(paths, args["repo"], stale, **lookup) == (None, set(), set())
    p.append_local_provenance_ledger(paths, pr_ref="example/other#1", payload=middle["payload"], local_metrics=middle["local_metrics"])
    assert p._load_local_watermark(paths, args["repo"], boundary, **lookup) == (None, set(), set())


def test_review_witness_size_includes_inferred_mode_and_strategy(checkout):
    args, _, head = checkout
    declarations = [f"{role}={ref}" for role in sorted(p.DEV_ROLES)[:4] for ref in LONG_REFS * 2][:71]
    payload = p.collect_pr_provenance(**args, dev_declarations=declarations)["payload"]
    current = payload["current"]
    fresh = p.parse_review_pass_declaration(
        "code_reviewer:independent_fresh_session=example/a", pass_num=1,
        default_scope="full_diff", default_coverage="unconfirmed", head_sha=head, blocking_findings=None,
    )
    self_pass = p.parse_review_pass_declaration(
        "self_review=example/self-aaa", pass_num=1,
        default_scope="full_diff", default_coverage="unconfirmed", head_sha=head, blocking_findings=None,
    )
    assert p._compact_size(fresh) < p._compact_size(self_pass)
    standalone = {"mode": "independent_fresh_session", "strategy": "single_pass_code", "passes": [fresh]}
    self_review = {"mode": "self_review", "strategy": "custom", "passes": [self_pass]}
    first_dev = current["development"][0]
    original = first_dev["succeeded"][0]["model"]
    model_refs = [ref for ref in [*first_dev["attempts"], *first_dev["succeeded"]] if ref["model"] == original]
    for width in range(1, len(original) + 1):
        for ref in model_refs:
            ref["model"] = original[:width]
        current["internal_review"] = standalone
        larger = wire_size(payload)
        current["internal_review"] = self_review
        if wire_size(payload) <= p.PROV_MAX_BYTES < larger:
            break
    else:
        pytest.fail("fixture must allow only the full self-review object")

    current["internal_review"] = {
        "mode": "mixed", "strategy": "single_pass_code", "passes": [fresh, {**self_pass, "pass": 2}],
    }
    p._fit_collected_core(payload, auto_development=0, auto_reviews=2, review_mode=None, review_strategy=None, self_reviewed=False)
    assert current["internal_review"] == self_review
    assert p.validate_pr_provenance_body(p.render_pr_provenance_markdown(payload))["ok"]


@pytest.mark.parametrize("superset_first", [False, True])
def test_overlapping_replay_links_leave_room_for_current_declarations(checkout, tmp_path, superset_first):
    args, _, cutoff_head = checkout
    paths = ToolkitPaths.from_env(tmp_path / "home")
    cutoff = p.collect_pr_provenance(**args, manual_only=True)["payload"]
    watermark = p._parse_iso_utc_ms(cutoff["current"]["recorded_at"]) - 1
    earlier = p.collect_pr_provenance(**args, dev_declarations=["other=p/m#e"])["payload"]
    later = p.collect_pr_provenance(**args, dev_declarations=["other=p/m#e"])["payload"]
    subset, superset = ["a" * 16], ["a" * 16, "b" * 16]
    earliest_hashes, latest_hashes = (superset, subset) if superset_first else (subset, superset)
    for payload, head, hashes in (
        (earlier, "1" * 40, earliest_hashes),
        (later, "2" * 40, latest_hashes),
        (cutoff, cutoff_head, ["c" * 16]),
    ):
        payload["current"]["head_sha"] = head
        p.append_local_provenance_ledger(
            paths, payload=payload, pr_ref="example/repo#1",
            local_metrics={"watermark_done_ms": watermark, "included_msg_hashes": hashes},
        )
    cutoff["revisions"] = [p._archive_prior_revision(prior, cutoff_head)[0] for prior in (earlier, later)]
    current_head = advance(args["repo"])
    declarations = [f"{role}={ref}" for role in sorted(p.DEV_ROLES)[:4] for ref in LONG_REFS * 2][:70]
    observed = p.collect_pr_provenance(
        **args, paths=paths, dev_declarations=declarations,
        prior_body=p.render_pr_provenance_markdown(cutoff),
    )
    result = p.validate_pr_provenance_body(body(observed), expected_head_sha=current_head)
    assert result["ok"]
    kept = [revision["head_sha"] for revision in result["payload"]["revisions"]]
    assert kept == [("1" if superset_first else "2") * 40, cutoff_head]
    detected, excluded, _ = p._load_local_watermark(
        paths, args["repo"], result["payload"]["revisions"][-1], current_head=current_head, chain_head_shas=kept,
    )
    assert detected == watermark and excluded == {letter * 16 for letter in ("a", "b", "c")}


@pytest.mark.parametrize("cutoff_has_ai", [True, False])
def test_compacted_history_candidate_must_fit_both_revision_and_byte_limits(checkout, cutoff_has_ai):
    args, base, _ = checkout
    simple = p._archive_prior_revision(p.collect_pr_provenance(**args, manual_only=True)["payload"], "f" * 40)[0]
    optional = {**simple, "head_sha": "1" * 40, "dev_succeeded": [
        {"role": "other", "provider": "p", "model": "m", "effort": "e"},
    ]}
    human = {
        "role": "human", "independence": "independent_human",
        "provider": "unknown", "model": "unknown", "effort": "unknown", "coverage": "LGTM",
    }
    links = [
        {**simple, "head_sha": f"{i:040x}", "internal_review_mode": "independent_human_local", "internal_review_succeeded": [human]}
        for i in range(2, 51)
    ]
    cutoff = {**simple, "head_sha": "e" * 40}
    if cutoff_has_ai:
        cutoff.update(internal_review_mode="independent_fresh_session", internal_review_succeeded=[{
            "role": "security_reviewer", "independence": "independent_fresh_session",
            "provider": "p" * 64, "model": "m" * 128, "effort": "v" * 24, "coverage": "unconfirmed",
        }])
    current_head = advance(args["repo"])
    refs = [f"{role}={ref}" for role in sorted(p.DEV_ROLES)[:4] for ref in LONG_REFS * 2]
    payload = p.collect_pr_provenance(**args, dev_declarations=refs[:35])["payload"]
    payload["revisions"] = [optional, *links, cutoff]
    protected = {item["head_sha"] for item in links}
    options = {
        "auto_development": 0, "auto_reviews": 0,
        "review_mode": None, "review_strategy": None, "self_reviewed": False, "replay_links": protected,
    }
    if not cutoff_has_ai:
        with pytest.raises(ValueError, match="v1 revision limit"):
            p._fit_collected_core(payload, **options)
        return

    p._fit_collected_core(payload, **options)
    checked = p.validate_pr_provenance_body(p.render_pr_provenance_markdown(payload), expected_head_sha=current_head, expected_merge_base_sha=base)
    assert checked["ok"]
    kept = [item["head_sha"] for item in checked["payload"]["revisions"]]
    assert len(kept) == 50 and kept[-1] == cutoff["head_sha"] and set(kept[:-1]) == protected
