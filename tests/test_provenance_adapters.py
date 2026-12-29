"""Offline unit, security & privacy tests for pluggable read-only external-client telemetry adapters."""

from __future__ import annotations

import copy
import json
import os
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import lib.toolkit.provenance_adapters as adapters_mod  # noqa: E402
from lib.toolkit.installer import ToolkitPaths  # noqa: E402
from lib.toolkit.provenance import (  # noqa: E402
    EXTERNAL_TELEMETRY_ADAPTERS,
    AntigravityTranscriptAdapter,
    CodexRolloutAdapter,
    ExternalTelemetryAdapter,
    append_local_provenance_ledger,
    collect_pr_provenance,
    default_local_ledger_path,
    parse_external_session_spec,
    parse_model_ref,
    render_plain_disclosure,
    render_pr_provenance_markdown,
    render_upstream_models_markdown,
    validate_pr_provenance_body,
)
from tests.test_provenance import _init_git_repo, _make_readonly_opencode_db  # noqa: E402


def _clean_env(**overrides: str) -> dict[str, str]:
    env = dict(os.environ)
    for var in (
        "OPENCODE_SESSION_ID",
        "CODEX_THREAD_ID",
        "CODEX_HOME",
        "ANTIGRAVITY_ROOT_CONVERSATION_ID",
        "ANTIGRAVITY_CONVERSATION_ID",
        "ANTIGRAVITY_APP_DATA_DIR",
        "T3CODE_THREAD_ID",
        "T3CODE_HOME",
    ):
        env.pop(var, None)
    env.update(overrides)
    return env


def _write_jsonl(path: Path, records: list[dict | str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(r if isinstance(r, str) else json.dumps(r, separators=(",", ":")) for r in records) + "\n",
        encoding="utf-8",
    )


def _turn_events(
    tid: str,
    minute: int,
    *,
    model: str = "gpt-6.3-astra",
    effort: str | None = "high",
    usage: object = ...,
    includes_reas: bool = True,
    outcome: str = "complete",
    error_info: object = None,
) -> list[dict]:
    ts = lambda sec: f"2026-12-28T10:{minute:02d}:{sec:02d}.000Z"
    out: list[dict] = [
        {"timestamp": ts(1), "type": "event_msg", "payload": {"type": "task_started", "turn_id": tid}},
        {
            "timestamp": ts(1),
            "type": "turn_context",
            "payload": {"turn_id": tid, "model": model, **({"effort": effort} if effort else {})},
        },
    ]
    if error_info is not None:
        out.append(
            {
                "timestamp": ts(2),
                "type": "event_msg",
                "payload": {"type": "error", "turn_id": tid, "codex_error_info": error_info, "message": "RAW_ERR"},
            }
        )
    if usage is not ...:
        out.append(
            {
                "timestamp": ts(3),
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {"total_token_usage": usage, "last_usage_includes_reasoning": includes_reas},
                },
            }
        )
    if outcome == "complete":
        out.append({"timestamp": ts(4), "type": "event_msg", "payload": {"type": "task_complete", "turn_id": tid}})
    elif outcome == "aborted":
        out.append({"timestamp": ts(4), "type": "event_msg", "payload": {"type": "turn_aborted", "turn_id": tid}})
    return out


def _make_codex_store(codex_home: Path) -> dict[str, str]:
    ids = {
        "root": "019a0000-0000-7000-8000-000000000001",
        "rev": "019a0000-0000-7000-8000-000000000002",
        "sec": "019a0000-0000-7000-8000-000000000003",
        "res": "019a0000-0000-7000-8000-000000000004",
        "cmp": "019a0000-0000-7000-8000-000000000005",
        "standalone_rev": "019a0000-0000-7000-8000-000000000006",
        "notok": "019a0000-0000-7000-8000-000000000007",
        "secret": "gho_" + "SYNTHETICCODEXSECRETTOKEN99",
        "priv_path": "/home/" + "alice/codex-private-repo",
    }
    day = codex_home / "sessions" / "2026" / "12" / "28"
    _write_jsonl(
        day / f"rollout-2026-12-28T10-00-00-{ids['root']}.jsonl",
        [
            {
                "timestamp": "2026-12-28T10:00:00.000Z",
                "type": "session_meta",
                "payload": {
                    "id": ids["root"],
                    "timestamp": "2026-12-28T10:00:00.000Z",
                    "cwd": ids["priv_path"],
                    "source": "cli",
                    "model_provider": "openai",
                    "base_instructions": {"text": f"PRIVATE_BASE {ids['secret']}"},
                },
            },
            {
                "timestamp": "2026-12-28T10:00:01.000Z",
                "type": "response_item",
                "payload": {"type": "message", "content": [{"type": "input_text", "text": f"PROMPT {ids['priv_path']}"}]},
            },
            *_turn_events(
                "t1",
                0,
                model="gpt-6.2-sol",
                effort="high",
                error_info="rate_limit_exceeded",
                usage={"input_tokens": 12000, "cached_input_tokens": 4000, "output_tokens": 1800, "reasoning_output_tokens": 600},
            ),
            *_turn_events(
                "t2",
                1,
                model="gpt-6.3-astra",
                effort="xhigh",
                includes_reas=False,
                usage={
                    "input_tokens": 17000,
                    "cached_input_tokens": 7000,
                    "cache_write_input_tokens": 1000,
                    "output_tokens": 2800,
                    "reasoning_output_tokens": 1100,
                },
            ),
            *_turn_events(
                "t3",
                2,
                model="gpt-6.3-astra",
                effort="xhigh",
                outcome="aborted",
                usage={
                    "input_tokens": 17000,
                    "cached_input_tokens": 7000,
                    "cache_write_input_tokens": 1000,
                    "output_tokens": 2800,
                    "reasoning_output_tokens": 1100,
                },
            ),
            *_turn_events("t4-inflight", 3, model="gpt-inflight-never-emit", effort="low", outcome="inflight"),
        ],
    )
    _write_jsonl(
        day / f"rollout-2026-12-28T10-03-00-{ids['rev']}.jsonl",
        [
            {"timestamp": "2026-12-28T10:03:00Z", "type": "session_meta", "payload": {"id": ids["rev"], "parent_thread_id": ids["root"], "source": {"subagent": "review"}, "model_provider": "openai"}},
            *_turn_events("r1", 3, model="gpt-6.3-astra", effort="high", usage={"input_tokens": 3000, "cached_input_tokens": 1000, "output_tokens": 400, "reasoning_output_tokens": 100}),
        ],
    )
    _write_jsonl(
        day / f"rollout-2026-12-28T10-04-00-{ids['sec']}.jsonl",
        [
            {
                "timestamp": "2026-12-28T10:04:00Z",
                "type": "session_meta",
                "payload": {
                    "id": ids["sec"],
                    "source": {"subagent": {"thread_spawn": {"parent_thread_id": ids["root"], "agent_role": "security-reviewer"}}},
                    "model_provider": "openai",
                },
            },
            *_turn_events("s1", 4, model="gpt-6.2-sol", effort="max", usage={"input_tokens": 2000, "output_tokens": 300, "reasoning_output_tokens": 50}),
        ],
    )
    _write_jsonl(
        day / f"rollout-2026-12-28T10-04-30-{ids['res']}.jsonl",
        [
            {
                "timestamp": "2026-12-28T10:04:30Z",
                "type": "session_meta",
                "payload": {
                    "id": ids["res"],
                    "source": {"subagent": {"thread_spawn": {"parent_thread_id": ids["root"], "agent_role": "researcher"}}},
                    "model_provider": "openai",
                },
            },
            *_turn_events("e1", 4, model="gpt-6.2-astra", effort="low", usage={"input_tokens": 1000, "output_tokens": 200}),
        ],
    )
    _write_jsonl(
        day / f"rollout-2026-12-28T10-05-00-{ids['cmp']}.jsonl",
        [
            {"timestamp": "2026-12-28T10:05:00Z", "type": "session_meta", "payload": {"id": ids["cmp"], "parent_thread_id": ids["root"], "source": {"subagent": "compact"}, "model_provider": "openai"}},
            *_turn_events("c1", 5, model="gpt-compact-ignore", effort="low"),
        ],
    )
    _write_jsonl(
        codex_home / "archived_sessions" / f"rollout-2026-12-28T11-00-00-{ids['standalone_rev']}.jsonl",
        [
            {"timestamp": "2026-12-28T11:00:00Z", "type": "session_meta", "payload": {"id": ids["standalone_rev"], "source": "cli", "model_provider": "openai"}},
            *_turn_events("fr1", 10, model="gpt-6.3-astra", effort="high"),
        ],
    )
    _write_jsonl(
        day / f"rollout-2026-12-28T11-10-00-{ids['notok']}.jsonl",
        [
            {"timestamp": "2026-12-28T11:10:00Z", "type": "session_meta", "payload": {"id": ids["notok"], "source": "cli", "model_provider": "openai"}},
            *_turn_events("nt1", 11, model="gpt-6.2-sol", effort="high"),
        ],
    )
    return ids


def test_codex_adapter_turns_subagents_tokens_readonly_and_watermark(tmp_path: Path):
    repo = tmp_path / "repo"
    _, merge_base, head1 = _init_git_repo(repo)
    codex_home = tmp_path / "codex_home"
    ids = _make_codex_store(codex_home)
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    toolkit_bin = REPO_ROOT / "bin" / "toolkit"

    # Strictly read-only store (0555/0444) proves CodexRolloutAdapter never writes.
    day = codex_home / "sessions" / "2026" / "12" / "28"
    for f in day.iterdir():
        os.chmod(f, 0o444)
    os.chmod(day, 0o555)
    try:
        res = collect_pr_provenance(
            repo=repo,
            base_ref="main",
            external_sessions=[f"codex:{ids['root']}"],
            external_stores={"codex": codex_home},
        )
    finally:
        os.chmod(day, 0o755)
        for f in day.iterdir():
            os.chmod(f, 0o644)

    payload = res["payload"]
    assert payload["telemetry_status"] == "auto_collected"
    dev_by_role = {d["role"]: d for d in payload["current"]["development"]}
    assert set(dev_by_role) == {"primary_author", "recon_explorer"}
    pa = dev_by_role["primary_author"]
    assert pa["configured"] is None
    assert [a["outcome"] for a in pa["attempts"]] == ["failed", "succeeded", "succeeded", "aborted"]
    assert pa["attempts"][0]["failure_category"] == "rate-limit"
    assert pa["succeeded"] == [
        {"provider": "openai", "model": "gpt-6.2-sol", "effort": "high"},
        {"provider": "openai", "model": "gpt-6.3-astra", "effort": "xhigh"},
    ]

    ir = payload["current"]["internal_review"]
    assert ir["mode"] == "independent_subagent"
    assert ir["strategy"] == "dual_code_and_security"
    assert [(p["role"], p["scope"], p["succeeded"]["model"]) for p in ir["passes"]] == [
        ("code_reviewer", "full_diff", "gpt-6.3-astra"),
        ("security_reviewer", "trust_boundary", "gpt-6.2-sol"),
    ]

    lm = res["local_metrics"]
    assert lm["exact_cost_usd"] is None
    assert lm["telemetry_sources"] == ["codex"]
    assert lm["exact_tokens"] == {"input": 15000, "cache_read": 8000, "cache_write": 1000, "output": 2950, "reasoning": 1250}
    assert payload["current"]["coarse_tokens"] == {
        "granularity": "1k",
        "input": 15000,
        "cache_read": 8000,
        "cache_write": 1000,
        "output": 3000,
        "reasoning": 1000,
    }

    md = render_pr_provenance_markdown(payload)
    for text in (md, render_upstream_models_markdown(payload), render_plain_disclosure(payload), json.dumps(payload)):
        for forbidden in (ids["secret"], ids["priv_path"], ids["root"], "gpt-inflight-never-emit", "gpt-compact-ignore", "PRIVATE_BASE"):
            assert forbidden not in text
    assert validate_pr_provenance_body(
        md, expected_head_sha=head1, expected_base_ref="main", expected_merge_base_sha=merge_base
    )["ok"]

    # Env auto-discovery from a child subagent walks up to the root session.
    cli = subprocess.run(
        [sys.executable, str(toolkit_bin), "--home", str(fake_home), "provenance", "collect", "--repo", str(repo), "--base", "main", "--format", "json"],
        capture_output=True,
        text=True,
        env=_clean_env(CODEX_HOME=str(codex_home), CODEX_THREAD_ID=ids["sec"]),
        check=True,
    )
    assert len(json.loads(cli.stdout)["provenance"]["current"]["internal_review"]["passes"]) == 2

    # Explicit child selection preserves `independent_subagent`; explicit dev role overrides reviewer label.
    res_child = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        external_sessions=[f"codex:{ids['root']}", f"codex:{ids['rev']}"],
        external_stores={"codex": codex_home},
    )
    assert res_child["payload"]["telemetry_status"] == "auto_collected"
    assert all(p["independence"] == "independent_subagent" for p in res_child["payload"]["current"]["internal_review"]["passes"])

    res_dev_override = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        external_sessions=[f"test_author=codex:{ids['rev']}"],
        external_stores={"codex": codex_home},
    )
    assert res_dev_override["payload"]["current"]["development"][0]["role"] == "test_author"
    assert res_dev_override["payload"]["current"]["internal_review"]["mode"] == "none"

    # Private 0600 ledger watermark captures only newly completed turns on a follow-up commit.
    append_local_provenance_ledger(paths, payload=payload, pr_ref="mv2sa/agent-toolkit#41", scope="owned", local_metrics=lm)
    assert stat.S_IMODE(default_local_ledger_path(paths).stat().st_mode) == 0o600
    git_env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@x"}
    (repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True, env=git_env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "fix"], check=True, env=git_env)
    head2 = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    with (day / f"rollout-2026-12-28T10-00-00-{ids['root']}.jsonl").open("a", encoding="utf-8") as fh:
        for rec in _turn_events(
            "t5",
            6,
            model="gpt-6.3-astra",
            effort="high",
            usage={"input_tokens": 19000, "cached_input_tokens": 8000, "cache_write_input_tokens": 1000, "output_tokens": 3300, "reasoning_output_tokens": 1200},
        ):
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
    res2 = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        paths=paths,
        prior_body=md,
        external_sessions=[f"codex:{ids['root']}"],
        external_stores={"codex": codex_home},
    )
    assert res2["payload"]["telemetry_status"] == "auto_collected"
    assert res2["payload"]["current"]["development"][0]["role"] == "fix_round"
    assert res2["local_metrics"]["exact_tokens"] == {"input": 1000, "cache_read": 1000, "cache_write": 0, "output": 400, "reasoning": 100}


def test_codex_adapter_token_corruption_scan_cap_and_unreadable_child(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    codex_home = tmp_path / "codex_home"
    ids = _make_codex_store(codex_home)

    # Tokenless rollout suppresses coarse_tokens (None, not fake zeros); standalone review -> independent_fresh_session.
    res_notok = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        external_sessions=[f"codex:{ids['notok']}", f"code_reviewer=codex:{ids['standalone_rev']}"],
        external_stores={"codex": codex_home},
    )
    assert res_notok["payload"]["current"]["coarse_tokens"] is None
    assert res_notok["local_metrics"]["exact_tokens"] is None
    assert res_notok["payload"]["current"]["internal_review"]["mode"] == "independent_fresh_session"

    # Missing usage on a succeeded turn, empty {}, partially malformed {"input_tokens": [], "output_tokens": 70},
    # list usage [], and non-monotonic drops all taint t3 across --since and recover cleanly on t4 (300 in / 50 out).
    for label, bad_usage in (
        ("omitted", ...),
        ("empty", {}),
        ("partial", {"input_tokens": [], "output_tokens": 70}),
        ("missing_in", {"output_tokens": 20}),
        ("null_in", {"input_tokens": None, "output_tokens": 20}),
        ("list", []),
        ("drop", {"input_tokens": 100, "output_tokens": 10}),
        ("cached_gt_in", {"input_tokens": 600, "cached_input_tokens": 200, "output_tokens": 60}),
        ("reas_gt_out", {"input_tokens": 600, "output_tokens": 60, "reasoning_output_tokens": 25}),
    ):
        ch = tmp_path / f"tok_{label}"
        sid = "019a0000-0000-7000-8000-000000000057"
        _write_jsonl(
            ch / "sessions" / f"rollout-2026-12-28T10-00-00-{sid}.jsonl",
            [
                {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": sid, "source": "cli", "model_provider": "openai"}},
                *_turn_events("t1", 0, usage={"input_tokens": 500, "output_tokens": 50}),
                *_turn_events("t2", 1, usage=bad_usage),
                *_turn_events("t3", 2, usage={"input_tokens": 900, "output_tokens": 90}),
                *_turn_events("t4", 3, usage={"input_tokens": 1200, "output_tokens": 140}),
            ],
        )
        res_t3 = collect_pr_provenance(
            repo=repo, base_ref="main", since_iso="2026-12-28T10:01:30Z", external_sessions=[f"codex:{sid}"], external_stores={"codex": ch}
        )
        assert res_t3["payload"]["current"]["coarse_tokens"] is None, label
        assert res_t3["local_metrics"]["exact_tokens"] is None, label
        res_t4 = collect_pr_provenance(
            repo=repo, base_ref="main", since_iso="2026-12-28T10:02:30Z", external_sessions=[f"codex:{sid}"], external_stores={"codex": ch}
        )
        assert res_t4["local_metrics"]["exact_tokens"]["input"] == 300, label
        assert res_t4["local_metrics"]["exact_tokens"]["output"] == 50, label

    # Capped _index scan propagates truncation -> partial telemetry rather than silently omitting reviews.
    monkeypatch.setattr(adapters_mod, "_EXTERNAL_MAX_SCAN_FILES", 1)
    res_cap = collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"codex:{ids['notok']}"], external_stores={"codex": codex_home}
    )
    assert res_cap["payload"]["telemetry_status"] in ("partial", "missing")
    monkeypatch.undo()

    # Unreadable/symlinked discovered child rollout forces partial telemetry (never silently drops known reviewer).
    bad_child_home = tmp_path / "bad_child_codex"
    parent_id = "019a0000-0000-7000-8000-000000000061"
    child_id = "019a0000-0000-7000-8000-000000000062"
    _write_jsonl(
        bad_child_home / "sessions" / f"rollout-2026-12-28T10-00-00-{parent_id}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": parent_id, "source": "cli", "model_provider": "openai"}},
            *_turn_events("p1", 0),
        ],
    )
    child_path = bad_child_home / "sessions" / f"rollout-2026-12-28T10-01-00-{child_id}.jsonl"
    _write_jsonl(
        child_path,
        [{"timestamp": "2026-12-28T10:01:00Z", "type": "session_meta", "payload": {"id": child_id, "parent_thread_id": parent_id, "source": {"subagent": "review"}, "model_provider": "openai"}}],
    )
    # Fail reading the child on second open (after meta discovery) to verify unreadable child is recorded in missing_roots.
    orig_parse = CodexRolloutAdapter._parse_rollout
    monkeypatch.setattr(
        CodexRolloutAdapter,
        "_parse_rollout",
        lambda self, path, store, key, meta, agent, parse_ref: None if child_id in key else orig_parse(self, path, store, key, meta, agent, parse_ref),
    )
    res_bad_child = collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"codex:{parent_id}"], external_stores={"codex": bad_child_home}
    )
    assert res_bad_child["payload"]["telemetry_status"] == "partial"
    assert res_bad_child["payload"]["missing_reason"] == "telemetry_unavailable"
    monkeypatch.undo()

    # Stable error vs recovery IDs (including same-ms recovery & zero double-counting of pre-error tokens across revisions).
    paths = ToolkitPaths.from_env(tmp_path / "retry_home")
    retry_home = tmp_path / "retry_codex"
    r_id = "019a0000-0000-7000-8000-000000000063"
    r_path = retry_home / "sessions" / f"rollout-2026-12-28T10-00-00-{r_id}.jsonl"
    _write_jsonl(
        r_path,
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": r_id, "source": "cli", "model_provider": "openai"}},
            {"timestamp": "2026-12-28T10:00:01.000Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"timestamp": "2026-12-28T10:00:01.000Z", "type": "turn_context", "payload": {"turn_id": "t1", "model": "gpt-6.3-astra", "effort": "high"}},
            {"timestamp": "2026-12-28T10:00:01.500Z", "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 100, "output_tokens": 10}}}},
            {"timestamp": "2026-12-28T10:00:02.000Z", "type": "event_msg", "payload": {"type": "error", "turn_id": "t1", "codex_error_info": "rate_limit_exceeded"}},
        ],
    )
    r1 = collect_pr_provenance(repo=repo, base_ref="main", paths=paths, external_sessions=[f"codex:{r_id}"], external_stores={"codex": retry_home})
    assert r1["local_metrics"]["exact_tokens"]["input"] == 100
    append_local_provenance_ledger(paths, payload=r1["payload"], pr_ref="mv2sa/agent-toolkit#41", scope="owned", local_metrics=r1["local_metrics"])
    # Recovery completes at the EXACT same millisecond as the error with zero additional tokens.
    with r_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"timestamp": "2026-12-28T10:00:02.000Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}}) + "\n")
    git_env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@x"}
    (repo / "app.py").write_text("print('retry')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True, env=git_env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "retry"], check=True, env=git_env)
    head_r = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    r2 = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head_r,
        paths=paths,
        prior_body=render_pr_provenance_markdown(r1["payload"]),
        external_sessions=[f"codex:{r_id}"],
        external_stores={"codex": retry_home},
    )
    assert r2["payload"]["current"]["development"][0]["succeeded"] == [{"provider": "openai", "model": "gpt-6.3-astra", "effort": "high"}]
    assert r2["local_metrics"]["exact_tokens"]["input"] == 0

    # Consecutive inconsistent token deltas during baseline_uncertain MUST NOT prematurely clear taint.
    dbl_home = tmp_path / "dbl_corrupt"
    dbl_id = "019a0000-0000-7000-8000-000000000067"
    _write_jsonl(
        dbl_home / "sessions" / f"rollout-2026-12-28T10-00-00-{dbl_id}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": dbl_id, "source": "cli", "model_provider": "openai"}},
            *_turn_events("t1", 0, usage={"input_tokens": 500, "output_tokens": 50}),
            *_turn_events("t2", 1, usage={"input_tokens": 600, "cached_input_tokens": 200, "output_tokens": 60}),
            *_turn_events("t3", 2, usage={"input_tokens": 650, "cached_input_tokens": 250, "output_tokens": 65}),
            *_turn_events("t4", 3, usage={"input_tokens": 900, "cached_input_tokens": 100, "output_tokens": 90}),
        ],
    )
    res_dbl = collect_pr_provenance(
        repo=repo, base_ref="main", since_iso="2026-12-28T10:02:30Z", external_sessions=[f"codex:{dbl_id}"], external_stores={"codex": dbl_home}
    )
    assert res_dbl["payload"]["current"]["coarse_tokens"] is None
    assert res_dbl["local_metrics"]["exact_tokens"] is None

    # Oversized non-skipped record (e.g. task_complete) marks collection partial instead of silently dropping it.
    over_home = tmp_path / "over_codex"
    o_id = "019a0000-0000-7000-8000-000000000064"
    _write_jsonl(
        over_home / "sessions" / f"rollout-2026-12-28T10-00-00-{o_id}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": o_id, "source": "cli", "model_provider": "openai"}},
            *_turn_events("t1", 0),
            {"timestamp": "2026-12-28T10:01:00Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t2", "last_agent_message": "X" * 512}},
        ],
    )
    monkeypatch.setattr(adapters_mod, "_EXTERNAL_MAX_LINE_BYTES", 256)
    res_over = collect_pr_provenance(repo=repo, base_ref="main", external_sessions=[f"codex:{o_id}"], external_stores={"codex": over_home})
    assert res_over["payload"]["telemetry_status"] == "partial"
    monkeypatch.undo()

    # Env discovery from a worker whose parent is unavailable marks partial and keeps role `other` (not `primary_author`).
    orphan_home = tmp_path / "orphan_codex"
    orphan_id = "019a0000-0000-7000-8000-000000000065"
    missing_parent = "019a0000-0000-7000-8000-000000000066"
    _write_jsonl(
        orphan_home / "sessions" / f"rollout-2026-12-28T10-00-00-{orphan_id}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": orphan_id, "source": {"subagent": {"thread_spawn": {"parent_thread_id": missing_parent, "agent_role": "worker"}}}, "model_provider": "openai"}},
            *_turn_events("w1", 0),
        ],
    )
    cli_orphan = subprocess.run(
        [sys.executable, str(REPO_ROOT / "bin" / "toolkit"), "--home", str(tmp_path / "orphan_h"), "provenance", "collect", "--repo", str(repo), "--base", "main", "--format", "json"],
        capture_output=True,
        text=True,
        env=_clean_env(CODEX_HOME=str(orphan_home), CODEX_THREAD_ID=orphan_id),
        check=True,
    )
    orphan_prov = json.loads(cli_orphan.stdout)["provenance"]
    assert orphan_prov["telemetry_status"] == "partial"
    assert orphan_prov["current"]["development"][0]["role"] == "other"

    # Terminal failed/aborted turn without usage suppresses totals and taints the next turn's baseline.
    for term_outcome in ("error", "aborted"):
        tf_home = tmp_path / f"term_{term_outcome}"
        tf_id = "019a0000-0000-7000-8000-000000000068"
        _write_jsonl(
            tf_home / "sessions" / f"rollout-2026-12-28T10-00-00-{tf_id}.jsonl",
            [
                {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": tf_id, "source": "cli", "model_provider": "openai"}},
                *_turn_events("t1", 0, usage={"input_tokens": 100, "output_tokens": 10}),
                *_turn_events("t2", 1, outcome=term_outcome, error_info="rate_limit_exceeded" if term_outcome == "error" else None),
                *_turn_events("t3", 2, usage={"input_tokens": 500, "output_tokens": 50}),
            ],
        )
        r_tf = collect_pr_provenance(
            repo=repo, base_ref="main", since_iso="2026-12-28T10:01:30Z", external_sessions=[f"codex:{tf_id}"], external_stores={"codex": tf_home}
        )
        assert r_tf["local_metrics"]["exact_tokens"] is None, term_outcome

    # Malformed JSONL line, FIFO entry (non-blocking), unreadable subtree, 8-hop depth exhaustion, and corrupt child meta -> partial/fail-closed.
    dmg_home = tmp_path / "dmg_codex"
    dmg_id = "019a0000-0000-7000-8000-000000000069"
    _write_jsonl(
        dmg_home / "sessions" / f"rollout-2026-12-28T10-00-00-{dmg_id}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": dmg_id, "source": "cli", "model_provider": "openai"}},
            *_turn_events("t1", 0, usage={"input_tokens": 500, "output_tokens": 50}),
            "{corrupt json line",
        ],
    )
    r_dmg = collect_pr_provenance(repo=repo, base_ref="main", external_sessions=[f"codex:{dmg_id}"], external_stores={"codex": dmg_home})
    assert r_dmg["payload"]["telemetry_status"] == "partial"
    assert r_dmg["local_metrics"]["exact_tokens"] is None

    # First-pass corrupt sibling rollout marks collection partial rather than silently dropping a potential reviewer.
    corrupt_sib = "019a0000-0000-7000-8000-000000000070"
    (dmg_home / "sessions" / f"rollout-2026-12-28T10-05-00-{corrupt_sib}.jsonl").write_text("{bad\n", encoding="utf-8")
    clean_root = "019a0000-0000-7000-8000-000000000071"
    _write_jsonl(
        dmg_home / "sessions" / f"rollout-2026-12-28T10-00-00-{clean_root}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": clean_root, "source": "cli", "model_provider": "openai"}},
            *_turn_events("t1", 0, usage={"input_tokens": 500, "output_tokens": 50}),
        ],
    )
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"codex:{clean_root}"], external_stores={"codex": dmg_home}
    )["payload"]["telemetry_status"] == "partial"

    # FIFO named like a rollout MUST fail closed without blocking (O_NONBLOCK + S_ISREG).
    fifo_home = tmp_path / "fifo_codex"
    fifo_id = "019a0000-0000-7000-8000-000000000072"
    (fifo_home / "sessions").mkdir(parents=True)
    os.mkfifo(fifo_home / "sessions" / f"rollout-2026-12-28T10-00-00-{fifo_id}.jsonl")
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"codex:{fifo_id}"], external_stores={"codex": fifo_home}
    )["payload"]["telemetry_status"] == "missing"

    # Exhausting _EXTERNAL_MAX_LINEAGE_DEPTH in _walk_up marks partial.
    deep_home = tmp_path / "deep_codex"
    chain = [f"019a0000-0000-7000-8000-0000000001{i:02d}" for i in range(4)]
    for i, cid in enumerate(chain):
        meta_p = {"id": cid, "source": "cli" if i == 0 else {"subagent": {"thread_spawn": {"parent_thread_id": chain[i - 1], "agent_role": "worker"}}}, "model_provider": "openai"}
        _write_jsonl(
            deep_home / "sessions" / f"rollout-2026-12-28T10-{i:02d}-00-{cid}.jsonl",
            [{"timestamp": f"2026-12-28T10:{i:02d}:00Z", "type": "session_meta", "payload": meta_p}, *_turn_events("d1", i)],
        )
    monkeypatch.setattr(adapters_mod, "_EXTERNAL_MAX_LINEAGE_DEPTH", 2)
    idx_deep, _ = CodexRolloutAdapter()._index(deep_home)
    _, _, depth_trunc = CodexRolloutAdapter()._walk_up(chain[-1], idx_deep, deep_home)
    assert depth_trunc is True
    monkeypatch.undo()


def test_pluggable_interface_mixed_opencode_missing_corrupt_symlinks_and_privacy(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    _, merge_base, head1 = _init_git_repo(repo)
    codex_home = tmp_path / "codex_home"
    ids = _make_codex_store(codex_home)
    opencode_db = tmp_path / "opencode.db"
    _make_readonly_opencode_db(opencode_db)
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    paths.opencode_config_dir.mkdir(parents=True, exist_ok=True)
    (paths.opencode_config_dir / "opencode.json").write_text(json.dumps({"model": "openai/gpt-6.3-astra#high"}), encoding="utf-8")

    # 1. Custom pluggable adapter via `external_adapters`.
    class _DemoAdapter(ExternalTelemetryAdapter):
        client = "demo"

        def default_store(self, env):
            return tmp_path / "demo"

        def validate_session_id(self, sid: str) -> bool:
            return sid == "demo-001"

        def collect_raw(self, store, roots, *, walk_to_root, parse_ref):
            key = self.key(roots[0][0])
            return {
                "found": True,
                "reason": None,
                "roots": [key],
                "missing_roots": [],
                "sessions": {key: {"id": key, "parent_id": None, "agent": "demo", "time_created": 1000, "external": "demo"}},
                "rows": [
                    adapters_mod.make_external_row(
                        client="demo",
                        session_key=key,
                        turn_key="1",
                        agent="demo",
                        ref={"provider": "acme", "model": "demo-1", "effort": "medium"},
                        outcome="succeeded",
                        failure_category=None,
                        created_ms=1000,
                        done_ms=2000,
                        tokens={"input": 1200, "output": 800},
                    )
                ],
                "user_turns": {key: [(1000, "h1")]},
            }

    res_plug = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        external_sessions=["demo:demo-001"],
        external_adapters={**EXTERNAL_TELEMETRY_ADAPTERS, "demo": _DemoAdapter()},
    )
    assert res_plug["payload"]["telemetry_status"] == "auto_collected"
    assert res_plug["payload"]["current"]["development"][0]["succeeded"] == [{"provider": "acme", "model": "demo-1", "effort": "medium"}]

    # 2. Mixed OpenCode + external Codex (review + same-role configured suppression + missing OpenCode DB -> partial).
    mixed = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        paths=paths,
        session_ids=["ses_ROOT00000001"],
        db_path=opencode_db,
        external_sessions=[f"codex:{ids['notok']}", f"code_reviewer=codex:{ids['standalone_rev']}"],
        external_stores={"codex": codex_home},
        review_head_rev=head1,
    )
    assert mixed["payload"]["telemetry_status"] == "auto_collected"
    assert mixed["local_metrics"]["exact_cost_usd"] is None
    assert set(mixed["local_metrics"]["telemetry_sources"]) == {"opencode", "codex"}
    assert mixed["payload"]["current"]["development"][0]["configured"] is None
    assert mixed["payload"]["current"]["internal_review"]["mode"] == "mixed"

    mixed_missing_oc = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        session_ids=["ses_ROOT00000001"],
        db_path=tmp_path / "missing-oc.db",
        external_sessions=[f"codex:{ids['notok']}"],
        external_stores={"codex": codex_home},
    )
    assert mixed_missing_oc["payload"]["telemetry_status"] == "partial"

    rev_only = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        paths=paths,
        external_sessions=[f"code_reviewer=codex:{ids['standalone_rev']}"],
        external_stores={"codex": codex_home},
    )
    assert rev_only["payload"]["telemetry_status"] == "partial"
    assert rev_only["payload"]["current"]["development"][0]["configured"] is None

    supp = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        external_sessions=[f"codex:{ids['notok']}"],
        external_stores={"codex": codex_home},
        review_pass_declarations=["code_reviewer:independent_subagent:full_diff:LGTM=openai/gpt-6.3-astra#high"],
    )
    assert supp["payload"]["telemetry_status"] == "partial"
    assert supp["payload"]["missing_reason"] == "external_client"

    # 3. Missing/corrupt stores, symlink attacks, and oversized JSONL lines all fail closed.
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"codex:{ids['root']}"], external_stores={"codex": tmp_path / "nope"}
    )["payload"]["missing_reason"] == "no_local_db"

    link_store = tmp_path / "link_codex"
    link_store.symlink_to(codex_home)
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"codex:{ids['root']}"], external_stores={"codex": link_store}
    )["payload"]["telemetry_status"] == "missing"

    sym_codex = tmp_path / "sym_codex"
    (sym_codex / "sessions").mkdir(parents=True)
    real_rollout = codex_home / "sessions" / "2026" / "12" / "28" / f"rollout-2026-12-28T10-00-00-{ids['root']}.jsonl"
    (sym_codex / "sessions" / real_rollout.name).symlink_to(real_rollout)
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"codex:{ids['root']}"], external_stores={"codex": sym_codex}
    )["payload"]["telemetry_status"] == "missing"

    bounded_file = tmp_path / "bounded.jsonl"
    bounded_file.write_bytes(b'{"type":"event_msg","pad":"' + (b"X" * 1024) + b'"}\n{"type":"session_meta"}\n')
    monkeypatch.setattr(adapters_mod, "_EXTERNAL_MAX_LINE_BYTES", 128)
    with bounded_file.open("rb") as fh:
        assert list(adapters_mod.iter_external_jsonl(fh)) == [{"type": "session_meta"}]
    monkeypatch.undo()

    # 4. Privacy redaction: secrets, /home & /tmp absolute paths, UUIDs (incl. underscore-adjacent), ses_, thread:subagent:.
    poison_home = tmp_path / "poison"
    pid = "019a0000-0000-7000-8000-000000000088"
    p_secret = "sk-" + "POISONEDMODELSECRETVALUE999"
    _write_jsonl(
        poison_home / "sessions" / f"rollout-2026-12-28T10-00-00-{pid}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": pid, "source": "cli", "model_provider": p_secret}},
            *_turn_events("p1", 0, model="/tmp/private/weights", effort=pid),
            *_turn_events("p2", 1, model="ses_LEAKEDSESSION123", effort="high"),
            *_turn_events("p3", 2, model="thread:subagent:abcdef0123456789", effort="high"),
            *_turn_events("p4", 3, model="C:/work/local/weights", effort="high"),
        ],
    )
    poison_md = render_pr_provenance_markdown(
        collect_pr_provenance(repo=repo, base_ref="main", external_sessions=[f"codex:{pid}"], external_stores={"codex": poison_home})["payload"]
    )
    for leaked in (p_secret, "/tmp/private/weights", "tmp/private/weights", "C:/work/local/weights", pid, "ses_LEAKEDSESSION123", "thread:subagent:"):
        assert leaked not in poison_md
    assert validate_pr_provenance_body(
        poison_md, expected_head_sha=head1, expected_base_ref="main", expected_merge_base_sha=merge_base
    )["ok"]

    # Underscore-adjacent UUID & thread:subagent rejected across CLI declarations & validator.
    for bad_decl in (f"openai/model_{pid}#high", "antigravity/thread:subagent:abcdef0123456789#high"):
        with pytest.raises(ValueError, match="raw session/message ID"):
            collect_pr_provenance(repo=repo, base_ref="main", dev_declarations=[bad_decl])
    assert adapters_mod.sanitize_external_model_ref("", "/tmp/private/weights", "high", parse_ref=parse_model_ref)["model"] == "unknown"
    assert adapters_mod.sanitize_external_model_ref("", "C:/work/local/weights", "high", parse_ref=parse_model_ref)["model"] == "unknown"

    base_manual = collect_pr_provenance(repo=repo, base_ref="main", manual_only=True)["payload"]
    bad_p = copy.deepcopy(base_manual)
    bad_p["current"]["base_ref"] = f"feat_{pid}"
    assert not validate_pr_provenance_body(render_pr_provenance_markdown(bad_p))["ok"]

    for bad_spec in ("", "codex", "unknown:019a0000-0000-7000-8000-000000000001", "codex:not-a-uuid", f"bad=codex:{pid}"):
        with pytest.raises(ValueError):
            parse_external_session_spec(bad_spec)
    with pytest.raises(ValueError, match="manual-only"):
        collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, external_sessions=[f"codex:{ids['root']}"])
    with pytest.raises(ValueError, match="missing-telemetry"):
        collect_pr_provenance(repo=repo, base_ref="main", missing_telemetry="external_client", external_sessions=[f"codex:{ids['root']}"])

    # 5. Copilot/CodeRabbit/HeyDeer edge cases: oversized token_count drop, null/missing total_token_usage after valid reading,
    #    symlinked child rollout in _index, same-ms error+recovery order, overlapping root arg-order invariance, and 3-revision same-ms replay.
    ov_home = tmp_path / "ov_codex"
    ov_id = "019a0000-0000-7000-8000-000000000091"
    _write_jsonl(
        ov_home / "sessions" / f"rollout-2026-12-28T10-00-00-{ov_id}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": ov_id, "source": "cli", "model_provider": "openai"}},
            *_turn_events("o1", 0, usage={"input_tokens": 100, "output_tokens": 20}),
            {"timestamp": "2026-12-28T10:00:05Z", "type": "event_msg", "payload": {"type": "token_count", "pad": "Z" * 1024, "info": {"total_token_usage": {"input_tokens": 200, "output_tokens": 40}}}},
            *_turn_events("o2", 10, usage={"input_tokens": 500, "output_tokens": 90}),
        ],
    )
    monkeypatch.setattr(adapters_mod, "_EXTERNAL_MAX_LINE_BYTES", 512)
    res_ov = collect_pr_provenance(
        repo=repo, base_ref="main", since_iso="2026-12-28T10:00:06Z", external_sessions=[f"codex:{ov_id}"], external_stores={"codex": ov_home}
    )
    monkeypatch.undo()
    assert res_ov["payload"]["telemetry_status"] == "partial"
    assert res_ov["payload"]["current"]["coarse_tokens"] is None
    assert res_ov["local_metrics"]["exact_tokens"] is None

    for label, bad_info in (("null_total", {"total_token_usage": None}), ("missing_total", {})):
        mt_home = tmp_path / f"mt_{label}"
        mt_id = "019a0000-0000-7000-8000-000000000092"
        _write_jsonl(
            mt_home / "sessions" / f"rollout-2026-12-28T10-00-00-{mt_id}.jsonl",
            [
                {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": mt_id, "source": "cli", "model_provider": "openai"}},
                {"timestamp": "2026-12-28T10:00:01Z", "type": "turn_context", "payload": {"turn_id": "m1", "model": "gpt-6.3-astra", "effort": "high"}},
                {"timestamp": "2026-12-28T10:00:02Z", "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 100, "output_tokens": 20}}}},
                {"timestamp": "2026-12-28T10:00:03Z", "type": "event_msg", "payload": {"type": "token_count", "info": bad_info}},
                {"timestamp": "2026-12-28T10:00:04Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "m1"}},
                *_turn_events("m2", 10, usage={"input_tokens": 500, "output_tokens": 90}),
            ],
        )
        r_mt = collect_pr_provenance(
            repo=repo, base_ref="main", since_iso="2026-12-28T10:00:05Z", external_sessions=[f"codex:{mt_id}"], external_stores={"codex": mt_home}
        )
        assert r_mt["payload"]["current"]["coarse_tokens"] is None, label
        assert r_mt["local_metrics"]["exact_tokens"] is None, label

    sym_child_home = tmp_path / "sym_child_codex"
    sc_root = "019a0000-0000-7000-8000-000000000093"
    sc_child = "019a0000-0000-7000-8000-000000000094"
    _write_jsonl(
        sym_child_home / "sessions" / f"rollout-2026-12-28T10-00-00-{sc_root}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": sc_root, "source": "cli", "model_provider": "openai"}},
            *_turn_events("s1", 0, usage={"input_tokens": 100, "output_tokens": 20}),
        ],
    )
    outside_child = tmp_path / f"outside-{sc_child}.jsonl"
    _write_jsonl(
        outside_child,
        [{"timestamp": "2026-12-28T10:00:05Z", "type": "session_meta", "payload": {"id": sc_child, "source": {"subagent": {"thread_spawn": {"parent_thread_id": sc_root, "agent_role": "reviewer"}}}}}],
    )
    (sym_child_home / "sessions" / f"rollout-2026-12-28T10-00-05-{sc_child}.jsonl").symlink_to(outside_child)
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"codex:{sc_root}"], external_stores={"codex": sym_child_home}
    )["payload"]["telemetry_status"] == "partial"

    # Overlapping explicit roots: parent has no post-since row while child does -> argument order must not flip telemetry_status.
    ov_roots_home = tmp_path / "ov_roots"
    or_par = "019a0000-0000-7000-8000-000000000095"
    or_ch = "019a0000-0000-7000-8000-000000000096"
    _write_jsonl(
        ov_roots_home / "sessions" / f"rollout-2026-12-28T10-00-00-{or_par}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": or_par, "source": "cli", "model_provider": "openai"}},
            *_turn_events("p1", 0, usage={"input_tokens": 100, "output_tokens": 20}),
        ],
    )
    _write_jsonl(
        ov_roots_home / "sessions" / f"rollout-2026-12-28T10-00-10-{or_ch}.jsonl",
        [
            {"timestamp": "2026-12-28T10:00:10Z", "type": "session_meta", "payload": {"id": or_ch, "source": {"subagent": {"thread_spawn": {"parent_thread_id": or_par, "agent_role": "worker"}}}, "model_provider": "openai"}},
            *_turn_events("c1", 20, usage={"input_tokens": 200, "output_tokens": 30}),
        ],
    )
    r_pc = collect_pr_provenance(
        repo=repo, base_ref="main", since_iso="2026-12-28T10:00:15Z",
        external_sessions=[f"codex:{or_par}", f"codex:{or_ch}"], external_stores={"codex": ov_roots_home},
    )
    r_cp = collect_pr_provenance(
        repo=repo, base_ref="main", since_iso="2026-12-28T10:00:15Z",
        external_sessions=[f"codex:{or_ch}", f"codex:{or_par}"], external_stores={"codex": ov_roots_home},
    )
    assert r_pc["payload"]["telemetry_status"] == "auto_collected"
    assert r_cp["payload"]["telemetry_status"] == "auto_collected"
    assert r_pc["local_metrics"]["exact_tokens"] == r_cp["local_metrics"]["exact_tokens"]

    # Same-ms error + recovery: (a) combined collection preserves [failed, succeeded] order,
    # and (b) 3-revision chain (A=error@t, B=recovery@t, C=no new rows / later turn) never replays A's error.
    sm_home = tmp_path / "sm_codex"
    sm_id = "019a0000-0000-7000-8000-000000000097"
    sm_rollout = sm_home / "sessions" / f"rollout-2026-12-28T10-00-00-{sm_id}.jsonl"
    sm_events_a = [
        {"timestamp": "2026-12-28T10:00:00Z", "type": "session_meta", "payload": {"id": sm_id, "source": "cli", "model_provider": "openai"}},
        {"timestamp": "2026-12-28T10:00:05.000Z", "type": "turn_context", "payload": {"turn_id": "t1", "model": "gpt-6.3-astra", "effort": "high"}},
        {"timestamp": "2026-12-28T10:00:05.000Z", "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 100, "output_tokens": 10}}}},
        {"timestamp": "2026-12-28T10:00:05.000Z", "type": "event_msg", "payload": {"type": "error", "turn_id": "t1", "codex_error_info": "rate_limit"}},
    ]
    sm_events_b = [
        *sm_events_a,
        {"timestamp": "2026-12-28T10:00:05.000Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
    ]
    _write_jsonl(sm_rollout, sm_events_b)
    r_combined = collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"codex:{sm_id}"], external_stores={"codex": sm_home}
    )
    assert [a["outcome"] for a in r_combined["payload"]["current"]["development"][0]["attempts"]] == ["failed", "succeeded"]

    sm_paths = ToolkitPaths.from_env(tmp_path / "sm_home_cfg")
    _write_jsonl(sm_rollout, sm_events_a)
    r_a = collect_pr_provenance(
        repo=repo, base_ref="main", paths=sm_paths, external_sessions=[f"codex:{sm_id}"], external_stores={"codex": sm_home}
    )
    append_local_provenance_ledger(sm_paths, payload=r_a["payload"], pr_ref="o/r#97", local_metrics=r_a["local_metrics"])
    body_a = render_pr_provenance_markdown(r_a["payload"])

    (repo / "sm_b.txt").write_text("b\n", encoding="utf-8")
    subprocess.run(["git", "add", "sm_b.txt"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "rev B"], cwd=repo, check=True)
    _write_jsonl(sm_rollout, sm_events_b)
    r_b = collect_pr_provenance(
        repo=repo, base_ref="main", paths=sm_paths, prior_body=body_a, external_sessions=[f"codex:{sm_id}"], external_stores={"codex": sm_home}
    )
    assert r_b["local_metrics"]["exact_tokens"]["input"] == 0
    append_local_provenance_ledger(sm_paths, payload=r_b["payload"], pr_ref="o/r#97", local_metrics=r_b["local_metrics"])
    body_b = render_pr_provenance_markdown(r_b["payload"])

    (repo / "sm_c.txt").write_text("c\n", encoding="utf-8")
    subprocess.run(["git", "add", "sm_c.txt"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "rev C"], cwd=repo, check=True)
    r_c_empty = collect_pr_provenance(
        repo=repo, base_ref="main", paths=sm_paths, prior_body=body_b, external_sessions=[f"codex:{sm_id}"], external_stores={"codex": sm_home}
    )
    assert r_c_empty["payload"]["telemetry_status"] == "missing"

    _write_jsonl(sm_rollout, [*sm_events_b, *_turn_events("t2", 20, usage={"input_tokens": 160, "output_tokens": 35})])
    r_c_new = collect_pr_provenance(
        repo=repo, base_ref="main", paths=sm_paths, prior_body=body_b, external_sessions=[f"codex:{sm_id}"], external_stores={"codex": sm_home}
    )
    assert r_c_new["payload"]["telemetry_status"] == "auto_collected"
    assert [a["outcome"] for a in r_c_new["payload"]["current"]["development"][0]["attempts"]] == ["succeeded"]
    assert r_c_new["local_metrics"]["exact_tokens"]["input"] == 60
    assert r_c_new["local_metrics"]["exact_tokens"]["output"] == 25

    # Native OpenCode overlapping explicit roots ([parent, child] and [child, parent]) when only child has post-since rows.
    oc_ov_db = tmp_path / "oc_overlap.db"
    oc_conn = sqlite3.connect(str(oc_ov_db))
    oc_conn.execute("CREATE TABLE session_v2 (id TEXT PRIMARY KEY, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER)")
    oc_conn.execute("CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, type TEXT, time_created INTEGER, data TEXT)")
    oc_conn.execute("INSERT INTO session_v2 VALUES ('ses_OCPARENT0001', NULL, 'build', 'openai/gpt-6.3-astra', 1000)")
    oc_conn.execute("INSERT INTO session_v2 VALUES ('ses_OCCHILD00001', 'ses_OCPARENT0001', 'build', 'openai/gpt-6.3-astra', 2000)")
    oc_conn.execute(
        "INSERT INTO session_message VALUES ('msg_OC00000001', 'ses_OCPARENT0001', 'assistant', 1766916000000, ?)",
        (json.dumps({"agent": "build", "model": {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"}, "finish": "stop", "time": {"completed": 1766916001000}, "tokens": {"input": 100, "output": 20}}),),
    )
    oc_conn.execute(
        "INSERT INTO session_message VALUES ('msg_OC00000002', 'ses_OCCHILD00001', 'assistant', 1766916020000, ?)",
        (json.dumps({"agent": "build", "model": {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"}, "finish": "stop", "time": {"completed": 1766916021000}, "tokens": {"input": 200, "output": 30}}),),
    )
    oc_conn.commit()
    oc_conn.close()
    for sess_order in (["ses_OCPARENT0001", "ses_OCCHILD00001"], ["ses_OCCHILD00001", "ses_OCPARENT0001"]):
        r_oc_ov = collect_pr_provenance(
            repo=repo, base_ref="main", session_ids=sess_order, db_path=oc_ov_db, since_iso="2025-12-28T10:00:10Z"
        )
        assert r_oc_ov["payload"]["telemetry_status"] == "auto_collected", sess_order
        assert r_oc_ov["local_metrics"]["exact_tokens"]["input"] == 200, sess_order


def _make_antigravity_store(app_data: Path) -> dict[str, str]:
    ids = {
        "root": "84164faa-6728-4f80-a252-4d46dbf30001",
        "sec": "84164faa-6728-4f80-a252-4d46dbf30002",
        "res": "84164faa-6728-4f80-a252-4d46dbf30003",
        "secret": "sk-" + "SYNTHETICANTIGRAVITYSECRET88",
        "priv_path": "/Users/" + "bob/antigravity-secret",
    }
    tr = lambda cid: app_data / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
    _write_jsonl(
        tr(ids["root"]),
        [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-28T12:00:00Z", "content": f"PROMPT {ids['secret']} {ids['priv_path']}"},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": "2026-12-28T12:00:05Z",
                "model": "claude-opus-5-5-high",
                "input_tokens": 5200,
                "cache_read_tokens": 11800,
                "output_tokens": 900,
                "thinking": f"PRIVATE_THOUGHT {ids['secret']}",
                "tool_calls": [{"name": "run_command", "args": ids["priv_path"]}],
            },
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": "2026-12-28T12:00:06Z", "content": f"TOOL_OUT {ids['secret']}"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:10Z", "model": "gemini-4-neon-medium", "input_tokens": 3100, "cache_read_tokens": 15200, "output_tokens": 1400},
            {"step_index": 4, "type": "PLANNER_RESPONSE", "status": "ERROR", "created_at": "2026-12-28T12:00:12Z", "model": "gemini-4-neon-medium"},
            {"step_index": 5, "type": "PLANNER_RESPONSE", "status": "RUNNING", "created_at": "2026-12-28T12:00:15Z", "model": "gemini-inflight-skip-high"},
        ],
    )
    _write_jsonl(
        tr(ids["sec"]),
        [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-28T12:01:00Z", "content": "audit"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:01:05Z", "model": "gemini-4-neon-high", "input_tokens": 2000, "cache_read_tokens": 4000, "output_tokens": 600},
        ],
    )
    _write_jsonl(
        tr(ids["res"]),
        [
            {"step_index": 0, "type": "USER_INPUT", "status": "DONE", "created_at": "2026-12-28T12:00:20Z", "content": "explore"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:25Z", "model": "gemini-4-neon-low", "input_tokens": 1100, "cache_read_tokens": 2000, "output_tokens": 300},
        ],
    )
    db = app_data / "conversation_summaries.db"
    conn = sqlite3.connect(str(db))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        "CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT, parent_conversation_id TEXT, agent_name TEXT)"
    )
    conn.execute("INSERT INTO conversation_summaries VALUES (?, ?, ?, '', '')", (ids["root"], f"PRIVATE_TITLE {ids['secret']}", f"PRIVATE_PREVIEW {ids['priv_path']}"))
    conn.execute("INSERT INTO conversation_summaries VALUES (?, 'sec', '', ?, 'security-reviewer')", (ids["sec"], ids["root"]))
    conn.execute("INSERT INTO conversation_summaries VALUES (?, 'res', '', ?, 'research')", (ids["res"], ids["root"]))
    conn.commit()
    conn.close()
    return ids


def test_antigravity_adapter_lineage_active_wal_tokens_overflow_and_symlinks(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    _, merge_base, head1 = _init_git_repo(repo)
    app_data = tmp_path / "antigravity"
    ids = _make_antigravity_store(app_data)
    fake_home = tmp_path / "home"
    toolkit_bin = REPO_ROOT / "bin" / "toolkit"

    # 1. Clean 0555 read-only WAL store: zero writes or -shm creation.
    db_file = app_data / "conversation_summaries.db"
    before = sorted(p.name for p in app_data.iterdir())
    os.chmod(db_file, 0o444)
    os.chmod(app_data, 0o555)
    try:
        res = collect_pr_provenance(
            repo=repo,
            base_ref="main",
            external_sessions=[f"antigravity:{ids['root']}"],
            external_stores={"antigravity": app_data},
        )
        after = sorted(p.name for p in app_data.iterdir())
    finally:
        os.chmod(app_data, 0o755)
        os.chmod(db_file, 0o644)

    assert before == after
    payload = res["payload"]
    assert payload["telemetry_status"] == "auto_collected"
    dev_by_role = {d["role"]: d for d in payload["current"]["development"]}
    assert dev_by_role["primary_author"]["succeeded"] == [
        {"provider": "antigravity", "model": "claude-opus-5-5", "effort": "high"},
        {"provider": "antigravity", "model": "gemini-4-neon", "effort": "medium"},
    ]
    assert dev_by_role["recon_explorer"]["succeeded"] == [{"provider": "antigravity", "model": "gemini-4-neon", "effort": "low"}]
    ir = payload["current"]["internal_review"]
    assert ir["mode"] == "independent_subagent"
    assert ir["passes"][0]["role"] == "security_reviewer"
    assert ir["passes"][0]["succeeded"] == {"provider": "antigravity", "model": "gemini-4-neon", "effort": "high"}
    assert res["local_metrics"]["exact_cost_usd"] is None
    assert res["local_metrics"]["exact_tokens"] == {
        "input": 5200 + 3100 + 2000 + 1100,
        "cache_read": 11800 + 15200 + 4000 + 2000,
        "cache_write": 0,
        "output": 900 + 1400 + 600 + 300,
        "reasoning": 0,
    }
    md = render_pr_provenance_markdown(payload)
    for text in (md, render_upstream_models_markdown(payload), json.dumps(payload)):
        for secret_tok in (ids["secret"], ids["priv_path"], ids["root"], "PRIVATE_TITLE", "PRIVATE_THOUGHT", "gemini-inflight-skip"):
            assert secret_tok not in text
    assert validate_pr_provenance_body(
        md, expected_head_sha=head1, expected_base_ref="main", expected_merge_base_sha=merge_base
    )["ok"]

    # 2. Active live WAL writer (uncheckpointed new child in -wal): strictly zero writes/mtime changes to app_data.
    live_rev = "84164faa-6728-4f80-a252-4d46dbf30004"
    _write_jsonl(
        app_data / "brain" / live_rev / ".system_generated" / "logs" / "transcript.jsonl",
        [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:02:00Z", "model": "gemini-4-neon-high", "input_tokens": 500, "output_tokens": 100}],
    )
    writer = sqlite3.connect(str(db_file))
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO conversation_summaries VALUES (?, 'code', '', ?, 'reviewer')", (live_rev, ids["root"]))
        writer.commit()
        before_stats = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in app_data.iterdir()}
        res_live = collect_pr_provenance(
            repo=repo, base_ref="main", external_sessions=[f"antigravity:{ids['root']}"], external_stores={"antigravity": app_data}
        )
        after_stats = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in app_data.iterdir()}
        assert before_stats == after_stats
        assert len(res_live["payload"]["current"]["internal_review"]["passes"]) == 2
    finally:
        writer.close()

    # 3. Env walk-up from child ID, explicit child parentage preservation, and explicit dev-role override.
    cli_auto = subprocess.run(
        [sys.executable, str(toolkit_bin), "--home", str(fake_home), "provenance", "collect", "--repo", str(repo), "--base", "main", "--format", "json"],
        capture_output=True,
        text=True,
        env=_clean_env(ANTIGRAVITY_APP_DATA_DIR=str(app_data), ANTIGRAVITY_CONVERSATION_ID=ids["res"]),
        check=True,
    )
    assert json.loads(cli_auto.stdout)["provenance"]["current"]["internal_review"]["mode"] == "independent_subagent"

    res_child = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        external_sessions=[f"antigravity:{ids['root']}", f"antigravity:{ids['sec']}"],
        external_stores={"antigravity": app_data},
    )
    assert res_child["payload"]["current"]["internal_review"]["passes"][0]["independence"] == "independent_subagent"

    res_dev = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        external_sessions=[f"test_author=antigravity:{ids['sec']}"],
        external_stores={"antigravity": app_data},
    )
    assert res_dev["payload"]["current"]["development"][0]["role"] == "test_author"
    assert res_dev["payload"]["current"]["internal_review"]["mode"] == "none"

    # 4. Lineage overflow sentinel, unreadable discovered child, and symlinked -wal sidecar all mark partial.
    monkeypatch.setattr(adapters_mod, "_EXTERNAL_MAX_LINEAGE_NODES", 2)
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{ids['root']}"], external_stores={"antigravity": app_data}
    )["payload"]["telemetry_status"] == "partial"
    monkeypatch.undo()

    (app_data / "brain" / live_rev / ".system_generated" / "logs" / "transcript.jsonl").unlink()
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{ids['root']}"], external_stores={"antigravity": app_data}
    )["payload"]["telemetry_status"] == "partial"

    outside_wal = tmp_path / "outside.wal"
    outside_wal.write_bytes(b"wal")
    wal_link = app_data / "conversation_summaries.db-wal"
    if wal_link.exists():
        wal_link.unlink()
    wal_link.symlink_to(outside_wal)
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{ids['root']}"], external_stores={"antigravity": app_data}
    )["payload"]["telemetry_status"] == "partial"
    wal_link.unlink()

    # Standalone without conversation_summaries.db works cleanly (`auto_collected`).
    db_file.unlink()
    standalone = collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{ids['root']}"], external_stores={"antigravity": app_data}
    )
    assert standalone["payload"]["telemetry_status"] == "auto_collected"
    assert standalone["payload"]["current"]["internal_review"]["mode"] == "none"

    # 5. Malformed token counters (string, negative, explicit null — even on ERROR rows) and missing usage on DONE suppress totals.
    for label, bad_rec in (
        ("str_tok", {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:10Z", "model": "gemini-4-neon-high", "input_tokens": "bad"}),
        ("null_tok", {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:10Z", "model": "gemini-4-neon-high", "input_tokens": None, "output_tokens": 50}),
        ("null_err", {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "ERROR", "created_at": "2026-12-28T12:00:10Z", "model": "gemini-4-neon-high", "input_tokens": None}),
        ("neg_err", {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "ERROR", "created_at": "2026-12-28T12:00:10Z", "model": "gemini-4-neon-high", "output_tokens": -5}),
        ("missing_done", {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:10Z", "model": "gemini-4-neon-high"}),
    ):
        bad_dir = tmp_path / f"agy_{label}"
        bid = "84164faa-6728-4f80-a252-4d46dbf30077"
        _write_jsonl(
            bad_dir / "brain" / bid / ".system_generated" / "logs" / "transcript.jsonl",
            [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 2000, "output_tokens": 400},
                bad_rec,
            ],
        )
        r_bad = collect_pr_provenance(repo=repo, base_ref="main", external_sessions=[f"antigravity:{bid}"], external_stores={"antigravity": bad_dir})
        assert r_bad["payload"]["current"]["coarse_tokens"] is None, label
        assert r_bad["local_metrics"]["exact_tokens"] is None, label

    # 6. Symlinked transcript file, symlinked intermediate dir, missing store, and absolute POSIX path redaction.
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{ids['root']}"], external_stores={"antigravity": tmp_path / "no-agy"}
    )["payload"]["missing_reason"] == "no_local_db"

    sym_dir = tmp_path / "sym_agy"
    (sym_dir / "brain").mkdir(parents=True)
    target = sym_dir / "real_target"
    _write_jsonl(target / ".system_generated" / "logs" / "transcript.jsonl", [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high"}])
    (sym_dir / "brain" / ids["root"]).symlink_to(target)
    assert collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{ids['root']}"], external_stores={"antigravity": sym_dir}
    )["payload"]["telemetry_status"] == "missing"

    path_dir = tmp_path / "path_agy"
    pid = "84164faa-6728-4f80-a252-4d46dbf30088"
    _write_jsonl(
        path_dir / "brain" / pid / ".system_generated" / "logs" / "transcript.jsonl",
        [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "/tmp/private/weights", "input_tokens": 100, "output_tokens": 10}],
    )
    path_md = render_pr_provenance_markdown(
        collect_pr_provenance(repo=repo, base_ref="main", external_sessions=[f"antigravity:{pid}"], external_stores={"antigravity": path_dir})["payload"]
    )
    assert "tmp/private/weights" not in path_md
    assert validate_pr_provenance_body(path_md, expected_head_sha=head1, expected_base_ref="main", expected_merge_base_sha=merge_base)["ok"]

    # 7. Nested grandchild reviewer under preloaded env seed, orphaned child with missing parent, exact-cap (not truncated),
    #    and TMPDIR pointing inside client store still preserves zero-write on live WAL.
    nest_dir = tmp_path / "nest_agy"
    n_root = "84164faa-6728-4f80-a252-4d46dbf30101"
    n_mid = "84164faa-6728-4f80-a252-4d46dbf30102"
    n_grand = "84164faa-6728-4f80-a252-4d46dbf30103"
    for cid, m in ((n_root, "claude-opus-5-5-high"), (n_mid, "gemini-4-neon-medium"), (n_grand, "gemini-4-neon-high")):
        _write_jsonl(
            nest_dir / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl",
            [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": m, "input_tokens": 100, "output_tokens": 20}],
        )
    ndb = nest_dir / "conversation_summaries.db"
    nc = sqlite3.connect(str(ndb))
    nc.execute("PRAGMA journal_mode=WAL")
    nc.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT, parent_conversation_id TEXT, agent_name TEXT)")
    nc.execute("INSERT INTO conversation_summaries VALUES (?, '', '', '', '')", (n_root,))
    nc.execute("INSERT INTO conversation_summaries VALUES (?, '', '', ?, 'research')", (n_mid, n_root))
    nc.execute("INSERT INTO conversation_summaries VALUES (?, '', '', ?, 'security-reviewer')", (n_grand, n_mid))
    nc.commit()
    nc.close()
    # Exact cap (3 nodes == _EXTERNAL_MAX_LINEAGE_NODES) MUST NOT falsely report truncated; env walk-up from n_mid STILL expands n_grand!
    monkeypatch.setattr(adapters_mod, "_EXTERNAL_MAX_LINEAGE_NODES", 3)
    res_exact_cap = collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{n_root}"], external_stores={"antigravity": nest_dir}
    )
    assert res_exact_cap["payload"]["telemetry_status"] == "auto_collected"
    assert res_exact_cap["payload"]["current"]["internal_review"]["passes"][0]["role"] == "security_reviewer"
    monkeypatch.undo()
    cli_nest = subprocess.run(
        [sys.executable, str(toolkit_bin), "--home", str(fake_home), "provenance", "collect", "--repo", str(repo), "--base", "main", "--format", "json"],
        capture_output=True,
        text=True,
        env=_clean_env(ANTIGRAVITY_APP_DATA_DIR=str(nest_dir), ANTIGRAVITY_CONVERSATION_ID=n_mid),
        check=True,
    )
    nest_prov = json.loads(cli_nest.stdout)["provenance"]
    assert nest_prov["telemetry_status"] == "auto_collected"
    assert nest_prov["current"]["internal_review"]["passes"][0]["role"] == "security_reviewer"

    # Orphan child (corrupt/empty parent transcript) returns partial with readable child preserved instead of missing.
    (nest_dir / "brain" / n_root / ".system_generated" / "logs" / "transcript.jsonl").write_text("{corrupt\n", encoding="utf-8")
    cli_orph = subprocess.run(
        [sys.executable, str(toolkit_bin), "--home", str(fake_home), "provenance", "collect", "--repo", str(repo), "--base", "main", "--format", "json"],
        capture_output=True,
        text=True,
        env=_clean_env(ANTIGRAVITY_APP_DATA_DIR=str(nest_dir), ANTIGRAVITY_CONVERSATION_ID=n_mid),
        check=True,
    )
    orph_prov = json.loads(cli_orph.stdout)["provenance"]
    assert orph_prov["telemetry_status"] == "partial"
    assert orph_prov["current"]["internal_review"]["passes"][0]["role"] == "security_reviewer"

    # Hostile TMPDIR pointing inside a 0555 client store (with cold tempfile cache) never probes/writes inside nest_dir.
    nc_live = sqlite3.connect(str(ndb))
    try:
        nc_live.execute("PRAGMA journal_mode=WAL")
        nc_live.execute("PRAGMA wal_autocheckpoint=0")
        nc_live.execute("INSERT INTO conversation_summaries VALUES ('84164faa-6728-4f80-a252-4d46dbf30109', '', '', '', '')")
        nc_live.commit()
        monkeypatch.setenv("TMPDIR", str(nest_dir))
        monkeypatch.setattr(adapters_mod.tempfile, "tempdir", None)
        before_names = sorted(p.name for p in nest_dir.iterdir())
        os.chmod(nest_dir, 0o555)
        try:
            with adapters_mod.open_readonly_sqlite(ndb, nest_dir) as rconn:
                assert rconn is not None
                assert sorted(p.name for p in nest_dir.iterdir()) == before_names
        finally:
            os.chmod(nest_dir, 0o755)
        monkeypatch.undo()

        # 8. Concurrent WAL checkpoint/mutation between DB and WAL snapshot copies retries and fails closed -> partial.
        real_copy = adapters_mod._copy_store_file_to_private
        ndb_wal = ndb.with_name(ndb.name + "-wal")
        copy_calls = {"n": 0}

        def _racy_copy_once(src: Path, root: Path, dst: Path, max_b: int) -> bool:
            ok = real_copy(src, root, dst, max_b)
            if src == ndb:
                copy_calls["n"] += 1
                if copy_calls["n"] == 1:
                    st = ndb_wal.stat()
                    os.utime(ndb_wal, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
            return ok

        monkeypatch.setattr(adapters_mod, "_copy_store_file_to_private", _racy_copy_once)
        with adapters_mod.open_readonly_sqlite(ndb, nest_dir) as rconn_retry:
            assert rconn_retry is not None
        assert copy_calls["n"] == 2

        def _racy_copy_always(src: Path, root: Path, dst: Path, max_b: int) -> bool:
            ok = real_copy(src, root, dst, max_b)
            if src == ndb:
                st = ndb_wal.stat()
                os.utime(ndb_wal, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
            return ok

        monkeypatch.setattr(adapters_mod, "_copy_store_file_to_private", _racy_copy_always)
        with adapters_mod.open_readonly_sqlite(ndb, nest_dir) as rconn_fail:
            assert rconn_fail is None
        res_race = collect_pr_provenance(
            repo=repo, base_ref="main", external_sessions=[f"antigravity:{n_mid}"], external_stores={"antigravity": nest_dir}
        )
        assert res_race["payload"]["telemetry_status"] == "partial"
        monkeypatch.undo()
    finally:
        nc_live.close()

    # 9. Non-empty rollback -journal fails closed (never opens immutable=1 over un-rolled-back pages -> partial).
    jrn_dir = tmp_path / "jrn_agy"
    jid = "84164faa-6728-4f80-a252-4d46dbf30201"
    _write_jsonl(
        jrn_dir / "brain" / jid / ".system_generated" / "logs" / "transcript.jsonl",
        [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 100, "output_tokens": 20}],
    )
    jdb = jrn_dir / "conversation_summaries.db"
    jc = sqlite3.connect(str(jdb))
    jc.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT, parent_conversation_id TEXT, agent_name TEXT)")
    jc.execute("INSERT INTO conversation_summaries VALUES (?, '', '', '', '')", (jid,))
    jc.commit()
    jc.close()
    jrn_file = jdb.with_name(jdb.name + "-journal")
    jrn_file.write_bytes(b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7" + b"\x00" * 504)
    with adapters_mod.open_readonly_sqlite(jdb, jrn_dir) as rconn_jrn:
        assert rconn_jrn is None
    res_jrn = collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{jid}"], external_stores={"antigravity": jrn_dir}
    )
    assert res_jrn["payload"]["telemetry_status"] == "partial"

    # 10. Malformed JSON or invalid UTF-8 line in Antigravity transcript marks partial and suppresses token totals.
    for label, raw_bad in (("bad_json", b"{corrupt-json\n"), ("bad_utf8", b"\xff\xfe\n")):
        dmg_dir = tmp_path / f"dmg_agy_{label}"
        did = "84164faa-6728-4f80-a252-4d46dbf30202"
        dmg_path = dmg_dir / "brain" / did / ".system_generated" / "logs" / "transcript.jsonl"
        dmg_path.parent.mkdir(parents=True, exist_ok=True)
        good_line = json.dumps(
            {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 2000, "output_tokens": 400}
        ).encode("utf-8") + b"\n"
        dmg_path.write_bytes(good_line + raw_bad)
        res_dmg = collect_pr_provenance(
            repo=repo, base_ref="main", external_sessions=[f"antigravity:{did}"], external_stores={"antigravity": dmg_dir}
        )
        assert res_dmg["payload"]["telemetry_status"] == "partial", label
        assert res_dmg["payload"]["current"]["coarse_tokens"] is None, label
        assert res_dmg["local_metrics"]["exact_tokens"] is None, label
        assert res_dmg["payload"]["current"]["development"][0]["succeeded"] == [
            {"provider": "antigravity", "model": "gemini-4-neon", "effort": "high"}
        ], label

    # 11. Partial token counters (output-only / cache-only) and terminal PLANNER_RESPONSE missing created_at suppress totals.
    for label, partial_rec in (
        ("out_only", {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:10Z", "model": "gemini-4-neon-high", "output_tokens": 50}),
        ("cache_only", {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:10Z", "model": "gemini-4-neon-high", "cache_read_tokens": 100}),
        ("missing_ts", {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "model": "gemini-4-neon-high", "input_tokens": 300, "output_tokens": 40}),
        ("invalid_ts", {"step_index": 2, "type": "PLANNER_RESPONSE", "status": "ERROR", "created_at": "not-a-timestamp", "model": "gemini-4-neon-high"}),
    ):
        pt_dir = tmp_path / f"pt_agy_{label}"
        ptid = "84164faa-6728-4f80-a252-4d46dbf30203"
        _write_jsonl(
            pt_dir / "brain" / ptid / ".system_generated" / "logs" / "transcript.jsonl",
            [
                {"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 2000, "output_tokens": 400},
                partial_rec,
            ],
        )
        res_pt = collect_pr_provenance(
            repo=repo, base_ref="main", external_sessions=[f"antigravity:{ptid}"], external_stores={"antigravity": pt_dir}
        )
        assert res_pt["payload"]["current"]["coarse_tokens"] is None, label
        assert res_pt["local_metrics"]["exact_tokens"] is None, label
        if label in ("missing_ts", "invalid_ts"):
            assert res_pt["payload"]["telemetry_status"] == "partial", label

    # 12. Writer creating a new WAL during clean-store immutable=1 read triggers retry via snapshot (discovering the new child).
    imm_dir = tmp_path / "imm_agy"
    imm_root = "84164faa-6728-4f80-a252-4d46dbf30210"
    imm_rev = "84164faa-6728-4f80-a252-4d46dbf30211"
    for cid in (imm_root, imm_rev):
        _write_jsonl(
            imm_dir / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl",
            [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 100, "output_tokens": 20}],
        )
    idb = imm_dir / "conversation_summaries.db"
    ic = sqlite3.connect(str(idb))
    ic.execute("PRAGMA journal_mode=WAL")
    ic.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT, parent_conversation_id TEXT, agent_name TEXT)")
    ic.execute("INSERT INTO conversation_summaries VALUES (?, '', '', '', '')", (imm_root,))
    ic.commit()
    ic.close()
    # Ensure clean store (no active -wal) initially, then simulate a writer committing a new reviewer into a fresh WAL during immutable=1 read.
    real_open_sql = adapters_mod.open_readonly_sqlite
    live_writer_holder: list[sqlite3.Connection] = []
    open_count = {"n": 0}

    @adapters_mod.contextlib.contextmanager
    def _wal_created_mid_read(p: Path, sroot: Path):
        with real_open_sql(p, sroot) as c:
            open_count["n"] += 1
            if open_count["n"] == 1:
                w = sqlite3.connect(str(idb))
                w.execute("PRAGMA journal_mode=WAL")
                w.execute("PRAGMA wal_autocheckpoint=0")
                w.execute("INSERT INTO conversation_summaries VALUES (?, '', '', ?, 'security-reviewer')", (imm_rev, imm_root))
                w.commit()
                live_writer_holder.append(w)
            yield c

    monkeypatch.setattr(adapters_mod, "open_readonly_sqlite", _wal_created_mid_read)
    try:
        res_imm = collect_pr_provenance(
            repo=repo, base_ref="main", external_sessions=[f"antigravity:{imm_root}"], external_stores={"antigravity": imm_dir}
        )
        assert open_count["n"] == 2
        assert res_imm["payload"]["telemetry_status"] == "auto_collected"
        assert res_imm["payload"]["current"]["internal_review"]["passes"][0]["role"] == "security_reviewer"
    finally:
        monkeypatch.undo()
        for w in live_writer_holder:
            w.close()

    # 13. WAL-disappearance transition: nonempty WAL at sig_before gets truncated before open_readonly_sqlite,
    #     causing immutable=1 open; a writer then commits a new reviewer WAL mid-read -> post-read sig check catches it and retries.
    wd_dir = tmp_path / "wal_disappear_agy"
    wd_root = "84164faa-6728-4f80-a252-4d46dbf30220"
    wd_rev = "84164faa-6728-4f80-a252-4d46dbf30221"
    for cid in (wd_root, wd_rev):
        _write_jsonl(
            wd_dir / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl",
            [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 100, "output_tokens": 20}],
        )
    wdb = wd_dir / "conversation_summaries.db"
    w1 = sqlite3.connect(str(wdb))
    w1.execute("PRAGMA journal_mode=WAL")
    w1.execute("PRAGMA wal_autocheckpoint=0")
    w1.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT, parent_conversation_id TEXT, agent_name TEXT)")
    w1.execute("INSERT INTO conversation_summaries VALUES (?, '', '', '', '')", (wd_root,))
    w1.commit()
    wd_holders: list[sqlite3.Connection] = [w1]
    wd_opens = {"n": 0}

    @adapters_mod.contextlib.contextmanager
    def _wal_disappears_then_reappears(p: Path, sroot: Path):
        wd_opens["n"] += 1
        if wd_opens["n"] == 1:
            # Truncate the active WAL right before open_readonly_sqlite so it falls back to immutable=1.
            w1.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            w1.close()
        with real_open_sql(p, sroot) as c:
            if wd_opens["n"] == 1:
                w2 = sqlite3.connect(str(wdb))
                w2.execute("PRAGMA journal_mode=WAL")
                w2.execute("PRAGMA wal_autocheckpoint=0")
                w2.execute("INSERT INTO conversation_summaries VALUES (?, '', '', ?, 'security-reviewer')", (wd_rev, wd_root))
                w2.commit()
                wd_holders.append(w2)
            yield c

    monkeypatch.setattr(adapters_mod, "open_readonly_sqlite", _wal_disappears_then_reappears)
    try:
        res_wd = collect_pr_provenance(
            repo=repo, base_ref="main", external_sessions=[f"antigravity:{wd_root}"], external_stores={"antigravity": wd_dir}
        )
        assert wd_opens["n"] == 2
        assert res_wd["payload"]["telemetry_status"] == "auto_collected"
        assert res_wd["payload"]["current"]["internal_review"]["passes"][0]["role"] == "security_reviewer"
    finally:
        monkeypatch.undo()
        for w in wd_holders:
            try:
                w.close()
            except Exception:
                pass

    # 14. Both ANTIGRAVITY_ROOT_CONVERSATION_ID and ANTIGRAVITY_CONVERSATION_ID set without conversation_summaries.db
    #     preserves both distinct transcripts (and preserves child even if root transcript is missing).
    both_dir = tmp_path / "both_env_agy"
    b_root = "84164faa-6728-4f80-a252-4d46dbf30230"
    b_cur = "84164faa-6728-4f80-a252-4d46dbf30231"
    _write_jsonl(
        both_dir / "brain" / b_root / ".system_generated" / "logs" / "transcript.jsonl",
        [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "claude-opus-5-5-high", "input_tokens": 1000, "output_tokens": 200}],
    )
    _write_jsonl(
        both_dir / "brain" / b_cur / ".system_generated" / "logs" / "transcript.jsonl",
        [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:10Z", "model": "gemini-4-neon-high", "input_tokens": 500, "output_tokens": 100}],
    )
    cli_both = subprocess.run(
        [sys.executable, str(toolkit_bin), "--home", str(fake_home), "provenance", "collect", "--repo", str(repo), "--base", "main", "--format", "json"],
        capture_output=True,
        text=True,
        env=_clean_env(ANTIGRAVITY_APP_DATA_DIR=str(both_dir), ANTIGRAVITY_ROOT_CONVERSATION_ID=b_root, ANTIGRAVITY_CONVERSATION_ID=b_cur),
        check=True,
    )
    both_prov = json.loads(cli_both.stdout)["provenance"]
    assert both_prov["telemetry_status"] == "auto_collected"
    both_models = {m["model"] for d in both_prov["current"]["development"] for m in d["succeeded"]}
    assert both_models == {"claude-opus-5-5", "gemini-4-neon"}

    # 15. Damaged child transcript with 0 surviving PLANNER_RESPONSE rows still suppresses aggregate token totals.
    dmg0_dir = tmp_path / "dmg0_agy"
    d0_root = "84164faa-6728-4f80-a252-4d46dbf30240"
    d0_child = "84164faa-6728-4f80-a252-4d46dbf30241"
    _write_jsonl(
        dmg0_dir / "brain" / d0_root / ".system_generated" / "logs" / "transcript.jsonl",
        [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 2000, "output_tokens": 400}],
    )
    d0_child_tr = dmg0_dir / "brain" / d0_child / ".system_generated" / "logs" / "transcript.jsonl"
    d0_child_tr.parent.mkdir(parents=True, exist_ok=True)
    d0_child_tr.write_text('{"step_index":0,"type":"USER_INPUT","created_at":"2026-12-28T12:00:06Z"}\n{corrupt-response\n', encoding="utf-8")
    d0db = dmg0_dir / "conversation_summaries.db"
    d0c = sqlite3.connect(str(d0db))
    d0c.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT, parent_conversation_id TEXT, agent_name TEXT)")
    d0c.execute("INSERT INTO conversation_summaries VALUES (?, '', '', '', '')", (d0_root,))
    d0c.execute("INSERT INTO conversation_summaries VALUES (?, '', '', ?, 'security-reviewer')", (d0_child, d0_root))
    d0c.commit()
    d0c.close()
    res_d0 = collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{d0_root}"], external_stores={"antigravity": dmg0_dir}
    )
    assert res_d0["payload"]["telemetry_status"] == "partial"
    assert res_d0["payload"]["current"]["coarse_tokens"] is None
    assert res_d0["local_metrics"]["exact_tokens"] is None

    # 16. Wholly malformed or wholly oversized child transcript (valid == 0 -> parsed is None) still suppresses aggregate totals.
    for label, child_bytes in (
        ("all_malformed", b"{corrupt-only\n"),
        ("all_oversized", b'{"type":"PLANNER_RESPONSE","pad":"' + (b"X" * 1024) + b'"}\n'),
    ):
        d0_child_tr.write_bytes(child_bytes)
        if label == "all_oversized":
            monkeypatch.setattr(adapters_mod, "_EXTERNAL_MAX_LINE_BYTES", 256)
        try:
            res_wholly = collect_pr_provenance(
                repo=repo, base_ref="main", external_sessions=[f"antigravity:{d0_root}"], external_stores={"antigravity": dmg0_dir}
            )
        finally:
            monkeypatch.undo()
        assert res_wholly["payload"]["telemetry_status"] == "partial", label
        assert res_wholly["payload"]["current"]["coarse_tokens"] is None, label
        assert res_wholly["local_metrics"]["exact_tokens"] is None, label

    # 17. Nested tool_calls[].type="GENERIC" within first 256 bytes never falsely skips a valid PLANNER_RESPONSE,
    #     while top-level GENERIC records are still skipped before json.loads().
    nest_gen_dir = tmp_path / "nest_gen_agy"
    ng_id = "84164faa-6728-4f80-a252-4d46dbf30250"
    _write_jsonl(
        nest_gen_dir / "brain" / ng_id / ".system_generated" / "logs" / "transcript.jsonl",
        [
            {"tool_calls": [{"type": "GENERIC"}], "step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 1200, "output_tokens": 300},
            {"step_index": 2, "type": "GENERIC", "content": "skipped-before-json"},
        ],
    )
    res_ng = collect_pr_provenance(
        repo=repo, base_ref="main", external_sessions=[f"antigravity:{ng_id}"], external_stores={"antigravity": nest_gen_dir}
    )
    assert res_ng["payload"]["telemetry_status"] == "auto_collected"
    assert res_ng["local_metrics"]["exact_tokens"] == {"input": 1200, "cache_read": 0, "cache_write": 0, "output": 300, "reasoning": 0}
    assert adapters_mod.AntigravityTranscriptAdapter._SKIP_RE.search(b'{"step_index":2,"type":"GENERIC","content":"x"}')
    assert not adapters_mod.AntigravityTranscriptAdapter._SKIP_RE.search(b'{"tool_calls":[{"type":"GENERIC"}],"type":"PLANNER_RESPONSE"}')

    # 18. Missing parent rejected during env walk-up suppresses child-only totals (incomplete_tokens=True).
    mp_dir = tmp_path / "mp_agy"
    mp_parent = "84164faa-6728-4f80-a252-4d46dbf30260"
    mp_child = "84164faa-6728-4f80-a252-4d46dbf30261"
    _write_jsonl(
        mp_dir / "brain" / mp_child / ".system_generated" / "logs" / "transcript.jsonl",
        [{"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:05Z", "model": "gemini-4-neon-high", "input_tokens": 900, "output_tokens": 150}],
    )
    mpdb = mp_dir / "conversation_summaries.db"
    mpc = sqlite3.connect(str(mpdb))
    mpc.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT, parent_conversation_id TEXT, agent_name TEXT)")
    mpc.execute("INSERT INTO conversation_summaries VALUES (?, '', '', '', '')", (mp_parent,))
    mpc.execute("INSERT INTO conversation_summaries VALUES (?, '', '', ?, 'research')", (mp_child, mp_parent))
    mpc.commit()
    mpc.close()
    cli_mp = subprocess.run(
        [sys.executable, str(toolkit_bin), "--home", str(fake_home), "provenance", "collect", "--repo", str(repo), "--base", "main", "--format", "json"],
        capture_output=True,
        text=True,
        env=_clean_env(ANTIGRAVITY_APP_DATA_DIR=str(mp_dir), ANTIGRAVITY_CONVERSATION_ID=mp_child),
        check=True,
    )
    mp_prov = json.loads(cli_mp.stdout)["provenance"]
    assert mp_prov["telemetry_status"] == "partial"
    assert mp_prov["current"]["coarse_tokens"] is None

    # 19. Mixed OpenCode + wholly malformed Antigravity (found=False) suppresses aggregate exact/coarse totals.
    d0_child_tr.write_bytes(b"{corrupt-only\n")
    oc_mix_db = tmp_path / "oc_mix_agy.db"
    _make_readonly_opencode_db(oc_mix_db)
    res_mix_dmg = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        session_ids=["ses_ROOT00000001"],
        db_path=oc_mix_db,
        external_sessions=[f"antigravity:{d0_child}"],
        external_stores={"antigravity": dmg0_dir},
        review_head_rev=head1,
    )
    assert res_mix_dmg["payload"]["telemetry_status"] == "partial"
    assert res_mix_dmg["payload"]["current"]["coarse_tokens"] is None
    assert res_mix_dmg["local_metrics"]["exact_tokens"] is None

    # 20. Missing/symlinked Antigravity store in mixed OpenCode run suppresses aggregate totals.
    sym_agy_store = tmp_path / "sym_agy_mix"
    sym_agy_store.symlink_to(dmg0_dir)
    for bad_store in (tmp_path / "missing_agy_mix", sym_agy_store):
        res_mix_store = collect_pr_provenance(
            repo=repo,
            base_ref="main",
            session_ids=["ses_ROOT00000001"],
            db_path=oc_mix_db,
            external_sessions=[f"antigravity:{d0_root}"],
            external_stores={"antigravity": bad_store},
            review_head_rev=head1,
        )
        assert res_mix_store["payload"]["telemetry_status"] == "partial"
        assert res_mix_store["payload"]["current"]["coarse_tokens"] is None
        assert res_mix_store["local_metrics"]["exact_tokens"] is None

    # 21. Lineage truncation (node cap) suppresses aggregate exact/coarse totals.
    monkeypatch.setattr(adapters_mod, "_EXTERNAL_MAX_LINEAGE_NODES", 1)
    try:
        res_lin_trunc = collect_pr_provenance(
            repo=repo, base_ref="main", external_sessions=[f"antigravity:{d0_root}"], external_stores={"antigravity": dmg0_dir}
        )
    finally:
        monkeypatch.undo()
    assert res_lin_trunc["payload"]["telemetry_status"] == "partial"
    assert res_lin_trunc["payload"]["current"]["coarse_tokens"] is None
    assert res_lin_trunc["local_metrics"]["exact_tokens"] is None

    # 22. Mid-read OSError inside _parse_transcript isolates the failed parent session and preserves readable child.
    real_parse_tr = adapters_mod.AntigravityTranscriptAdapter._parse_transcript
    d0_child_tr.write_text(
        json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": "2026-12-28T12:00:08Z", "model": "gemini-4-neon-high", "input_tokens": 500, "output_tokens": 80}) + "\n",
        encoding="utf-8",
    )

    def _oserr_on_parent(self, p: Path, s: Path, k: str, a: str, pr):
        if k.endswith(d0_root):
            raise OSError("simulated mid-read I/O error")
        return real_parse_tr(self, p, s, k, a, pr)

    monkeypatch.setattr(adapters_mod.AntigravityTranscriptAdapter, "_parse_transcript", _oserr_on_parent)
    try:
        res_ioerr = collect_pr_provenance(
            repo=repo, base_ref="main", external_sessions=[f"antigravity:{d0_root}"], external_stores={"antigravity": dmg0_dir}
        )
    finally:
        monkeypatch.undo()
    assert res_ioerr["payload"]["telemetry_status"] == "partial"
    assert res_ioerr["payload"]["current"]["internal_review"]["passes"][0]["role"] == "security_reviewer"
    assert res_ioerr["payload"]["current"]["coarse_tokens"] is None
    assert res_ioerr["local_metrics"]["exact_tokens"] is None
