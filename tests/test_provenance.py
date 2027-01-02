"""Offline unit, security, privacy & CLI tests for toolkit provenance (pr-provenance:v1)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PARITY_FIXTURE_PATH = REPO_ROOT / "tests" / "fixtures" / "pr-provenance-parity-v1.json"
PARITY_FIXTURE_SHA256 = "007a77312929c424da465211abe240944e004e1fe7ddc0df99d3518bfb63e82e"
sys.path.insert(0, str(REPO_ROOT))

from lib.toolkit.installer import ToolkitPaths  # noqa: E402
import lib.toolkit.provenance as provenance_module  # noqa: E402
from lib.toolkit.provenance import (  # noqa: E402
    _build_provenance_context,
    append_local_provenance_ledger,
    collect_pr_provenance,
    compute_digest12,
    default_local_ledger_path,
    render_plain_disclosure,
    render_pr_provenance_markdown,
    render_upstream_models_markdown,
    round_coarse_1k,
    validate_pr_provenance_body,
)


def _init_git_repo(path: Path) -> tuple[str, str, str]:
    """Create a synthetic git repo with main branch + feature commit; return (base_sha, merge_base_sha, head_sha)."""
    path.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }

    def run(*args: str) -> str:
        res = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, env=env, check=True)
        return res.stdout.strip()

    run("init", "-b", "main")
    (path / "README.md").write_text("# Demo\n", encoding="utf-8")
    run("add", "README.md")
    run("commit", "-m", "initial")
    merge_base_sha = run("rev-parse", "HEAD")

    run("checkout", "-b", "feat/demo")
    (path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    run("add", "app.py")
    run("commit", "-m", "feat")
    head_sha = run("rev-parse", "HEAD")

    # Advance main independently to prove merge_base_sha stays anchored to the fork point.
    run("checkout", "main")
    (path / "CHANGELOG.md").write_text("v1\n", encoding="utf-8")
    run("add", "CHANGELOG.md")
    run("commit", "-m", "advance main")
    base_tip_sha = run("rev-parse", "HEAD")
    run("checkout", "feat/demo")
    return base_tip_sha, merge_base_sha, head_sha


def _write_context_release(
    paths: ToolkitPaths,
    assets: dict[str, str],
    *,
    release_id: str = "context-fixture-release",
    commit_sha: str | None = "a" * 40,
) -> Path:
    release_root = paths.releases_dir / release_id
    release_root.mkdir(parents=True)
    manifest_files: dict[str, str] = {}
    for relative, content in assets.items():
        target = release_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        manifest_files[relative] = hashlib.sha256(content.encode("utf-8")).hexdigest()
    (release_root / "release-manifest.json").write_text(
        json.dumps({"release_id": release_id, "commit_sha": commit_sha, "files": manifest_files}),
        encoding="utf-8",
    )
    paths.state_file.parent.mkdir(parents=True, exist_ok=True)
    paths.state_file.write_text(
        json.dumps({"release_id": release_id, "release_dir": str(release_root)}),
        encoding="utf-8",
    )
    paths.current_link.symlink_to(str(release_root))
    return release_root


def test_collection_does_not_invoke_configured_git_clean_filter(tmp_path: Path, monkeypatch):
    source_repo = tmp_path / "toolkit-source"
    _init_git_repo(source_repo)
    source_module = source_repo / "lib" / "toolkit" / "provenance.py"
    source_module.parent.mkdir(parents=True)
    source_module.write_text("# synthetic running source\n", encoding="utf-8")
    marker = tmp_path / "clean-filter-invoked"
    clean_filter = tmp_path / "clean-filter.py"
    clean_filter.write_text(
        "#!/usr/bin/env python3\n"
        "from pathlib import Path\n"
        "import sys\n"
        f"Path({json.dumps(str(marker))}).touch()\n"
        "sys.stdout.buffer.write(sys.stdin.buffer.read())\n",
        encoding="utf-8",
    )
    clean_filter.chmod(0o755)
    (source_repo / ".gitattributes").write_text("app.py filter=provenance-probe\n", encoding="utf-8")
    (source_repo / "app.py").write_text("print('unchanged')\n", encoding="utf-8")
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    subprocess.run(
        ["git", "-C", str(source_repo), "add", ".gitattributes", "app.py", "lib/toolkit/provenance.py"],
        check=True,
        env=env,
    )
    subprocess.run(
        ["git", "-C", str(source_repo), "commit", "-qm", "configure probe fixture"],
        check=True,
        env=env,
    )
    subprocess.run(
        ["git", "-C", str(source_repo), "config", "filter.provenance-probe.clean", str(clean_filter)],
        check=True,
    )
    app_file = source_repo / "app.py"
    stat_result = app_file.stat()
    os.utime(app_file, ns=(stat_result.st_atime_ns, stat_result.st_mtime_ns + 5_000_000_000))
    control_status = subprocess.run(
        [
            "git",
            "-C",
            str(source_repo),
            "-c",
            "core.fsmonitor=false",
            "status",
            "--porcelain",
            "--untracked-files=all",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    )
    assert control_status.returncode == 0
    assert marker.exists(), "the fixture must prove its clean filter would run"
    marker.unlink()

    pr_repo = tmp_path / "pr-repo"
    _init_git_repo(pr_repo)
    monkeypatch.setattr(provenance_module, "__file__", str(source_module))
    result = collect_pr_provenance(repo=pr_repo, base_ref="main", manual_only=True)

    assert result["context"]["current"]["toolkit"]["commit_sha"] is None
    assert not marker.exists()


def _make_readonly_opencode_db(db_path: Path) -> str:
    """Create a synthetic OpenCode V2 SQLite DB with secrets, fallback errors, and child subagent review."""
    conn = sqlite3.connect(str(db_path))
    now_ms = int(time.time() * 1000)
    conn.executescript(
        """
        CREATE TABLE credential (id TEXT, value TEXT);
        CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        CREATE TABLE session_part (message_id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        """
    )
    synth_secret = "gho_" + "SYNTHETICPROVENANCETOKEN01"
    conn.execute("INSERT INTO credential VALUES ('c1', ?)", (synth_secret,))
    conn.execute("INSERT INTO session_v2 VALUES ('ses_ROOT00000001', NULL, 'build', '{}', ?)", (now_ms,))
    conn.execute(
        "INSERT INTO session_v2 VALUES ('ses_REV000000002', 'ses_ROOT00000001', 'security-reviewer', '{}', ?)",
        (now_ms + 1000,),
    )
    conn.execute(
        "INSERT INTO session_message VALUES ('msg_USER00000001', 'ses_ROOT00000001', 'user', ?, ?)",
        (json.dumps({"text": "PRIVATE_PROMPT_NEVER_EXPORT /home/alice/secret"}), now_ms),
    )
    # Root dev attempt 1 fails with quota (contains raw secret in error message/response that must NEVER be read).
    conn.execute(
        "INSERT INTO session_message VALUES ('msg_ASST00000001', 'ses_ROOT00000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "azure", "id": "gpt-6.2-sol", "variant": "high"},
                    "finish": "error",
                    "error": {
                        "type": "provider.quota",
                        "status": 429,
                        "message": f"RAW_ERROR_SECRET {synth_secret}",
                        "response": {"body": "PRIVATE_BILLING_BODY"},
                    },
                    "content": [{"type": "text", "text": "PRIVATE_ASSISTANT_TEXT"}],
                    "tokens": {"input": 420, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "cost": 0.0012,
                    "time": {"created": now_ms, "completed": now_ms + 50},
                }
            ),
            now_ms + 50,
        ),
    )
    # Root dev attempt 2 succeeds on fallback model.
    conn.execute(
        "INSERT INTO session_message VALUES ('msg_ASST00000002', 'ses_ROOT00000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"},
                    "finish": "stop",
                    "content": [{"type": "text", "text": "PRIVATE_ASSISTANT_REPLY"}],
                    "tokens": {"input": 14123, "output": 2345, "reasoning": 1789, "cache": {"read": 80400, "write": 0}},
                    "cost": 0.145,
                    "time": {"created": now_ms + 100, "completed": now_ms + 200},
                }
            ),
            now_ms + 200,
        ),
    )
    # Child independent security-reviewer subagent succeeds.
    conn.execute(
        "INSERT INTO session_message VALUES ('msg_ASST00000003', 'ses_REV000000002', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "security-reviewer",
                    "model": {"providerID": "github-copilot", "id": "claude-opus-5.5", "variant": "medium"},
                    "finish": "stop",
                    "content": [{"type": "text", "text": "LGTM — private review text"}],
                    "tokens": {"input": 5000, "output": 600, "reasoning": 400, "cache": {"read": 20000, "write": 0}},
                    "cost": 0.055,
                    "time": {"created": now_ms + 1000, "completed": now_ms + 1500},
                }
            ),
            now_ms + 1500,
        ),
    )
    # In-flight assistant step (e.g. the live tool turn running `toolkit provenance collect`)
    # must NOT be misclassified as an unknown/fallback attempt.
    conn.execute(
        "INSERT INTO session_message VALUES ('msg_ASST00000004', 'ses_ROOT00000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"},
                    "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": now_ms + 2000},
                }
            ),
            now_ms + 2000,
        ),
    )
    conn.execute(
        "INSERT INTO session_part VALUES ('msg_ASST00000002', 'ses_ROOT00000001', 'tool', ?, ?)",
        (json.dumps({"name": "subagent", "state": {"input": {"agent": "security-reviewer"}}}), now_ms + 900),
    )
    conn.commit()
    conn.close()
    os.chmod(db_path, 0o444)
    return synth_secret


def test_collect_readonly_separates_configured_attempted_succeeded_and_redacts_secrets(tmp_path: Path):
    repo = tmp_path / "repo"
    base_tip, merge_base, head = _init_git_repo(repo)
    db_path = tmp_path / "opencode.db"
    synth_secret = _make_readonly_opencode_db(db_path)

    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    paths.toolkit_config_dir.mkdir(parents=True)
    # Configured default intentionally differs from succeeded model to prove zero conflation!
    paths.machine_overlay_file.write_text(
        json.dumps(
            {
                "model": "github-copilot/gpt-6-luna#low",
                "agents": {"security-reviewer": {"model": "github-copilot/claude-opus-5.5#medium"}},
            }
        ),
        encoding="utf-8",
    )
    _write_context_release(
        paths,
        {"agents/security-reviewer.md": "---\nname: security-reviewer\n---\nSanitized fixture.\n"},
        commit_sha=head,
    )

    try:
        res = collect_pr_provenance(
            repo=repo,
            base_ref="main",
            session_ids=["ses_ROOT00000001"],
            db_path=db_path,
            paths=paths,
            review_coverage="LGTM",
            blocking_findings=0,
        )
    finally:
        os.chmod(db_path, 0o644)

    payload = res["payload"]
    assert payload["schema_version"] == 1
    assert payload["trust"] == "author_claimed"
    assert payload["authorship_mode"] == "ai_assisted"
    assert payload["telemetry_status"] == "auto_collected"
    assert payload["missing_reason"] is None

    cur = payload["current"]
    assert cur["head_sha"] == head
    assert cur["merge_base_sha"] == merge_base
    assert cur["observed_base_sha"] == base_tip
    assert cur["merge_base_sha"] != cur["observed_base_sha"]

    dev = cur["development"][0]
    assert dev["role"] == "primary_author"
    # Configured != succeeded!
    assert dev["configured"] == {"provider": "github-copilot", "model": "gpt-6-luna", "effort": "low"}
    assert dev["attempts"] == [
        {
            "provider": "azure",
            "model": "gpt-6.2-sol",
            "effort": "high",
            "outcome": "failed",
            "failure_category": "quota",
        },
        {
            "provider": "openai",
            "model": "gpt-6.3-astra",
            "effort": "high",
            "outcome": "succeeded",
            "failure_category": None,
        },
    ]
    assert dev["succeeded"] == [{"provider": "openai", "model": "gpt-6.3-astra", "effort": "high"}]

    ir = cur["internal_review"]
    assert ir["mode"] == "independent_subagent"
    assert ir["strategy"] == "single_pass_security"
    assert len(ir["passes"]) == 1
    assert ir["passes"][0]["role"] == "security_reviewer"
    assert ir["passes"][0]["succeeded"] == {"provider": "github-copilot", "model": "claude-opus-5.5", "effort": "medium"}
    assert ir["passes"][0]["coverage"] == "LGTM"

    # Coarse public tokens are strictly multiples of 1000 while exact tokens/cost stay in local_metrics.
    ct = cur["coarse_tokens"]
    assert ct["granularity"] == "1k"
    assert ct["input"] == round_coarse_1k(420 + 14123 + 5000) == 20000
    assert ct["cache_read"] == round_coarse_1k(80400 + 20000) == 100000
    assert ct["output"] == round_coarse_1k(2345 + 600) == 3000
    assert ct["reasoning"] == round_coarse_1k(1789 + 400) == 2000
    assert res["local_metrics"]["exact_tokens"]["input"] == 19543
    assert res["local_metrics"]["exact_cost_usd"] == pytest.approx(0.2012, rel=1e-4)

    # Render & validate public markdown: zero secrets, paths, session IDs, prompts, or exact USD cost!
    assert res["context"]["current"]["head_sha"] == head
    assert res["context"]["current"]["toolkit"]["version"] == "1.3.0"
    assert res["context"]["current"]["runtimes"] == [{"name": "opencode", "version": None}]
    assert res["context"]["current"]["specialists"] is None
    assert res["context"]["current"]["skills"] is None
    assert res["context"]["current"]["policies"] is None
    assert res["context_digest"] == compute_digest12(res["context"])
    md = render_pr_provenance_markdown(payload, context_payload=res["context"])
    for forbidden in (
        synth_secret,
        "PRIVATE_PROMPT_NEVER_EXPORT",
        "RAW_ERROR_SECRET",
        "PRIVATE_BILLING_BODY",
        "PRIVATE_ASSISTANT_TEXT",
        "PRIVATE_ASSISTANT_REPLY",
        "private review text",
        "ses_ROOT00000001",
        "ses_REV000000002",
        "msg_ASST00000001",
        "/home/alice",
        "0.2012",
        "19543",
    ):
        assert forbidden not in md

    val = validate_pr_provenance_body(
        md,
        expected_head_sha=head,
        expected_base_ref="main",
        expected_merge_base_sha=merge_base,
    )
    assert val["ok"], val
    assert val["digest"] == res["digest"] == compute_digest12(payload)
    assert val["contextStatus"] == "present"
    assert val["contextDigest"] == res["context_digest"]


def test_toolkit_version_comes_from_running_package_and_commit_stays_unknown(tmp_path: Path):
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    paths = ToolkitPaths.from_env(tmp_path / "home")
    _write_context_release(
        paths,
        {"agents/build.md": "---\nname: build\n---\nOlder installed definition.\n"},
        commit_sha="b" * 40,
    )

    result = collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, paths=paths)

    assert result["context"]["current"]["toolkit"] == {
        "version": "1.3.0",
        "commit_sha": None,
    }
    assert result["context"]["current"]["specialists"] is None


def test_context_specialists_stay_unknown_without_definition_load_evidence(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    _, merge_base, _ = _init_git_repo(repo)
    paths = ToolkitPaths.from_env(tmp_path / "home")
    _write_context_release(
        paths,
        {
            "agents/build.md": "---\nname: build\n---\nBuild.\n",
            "agents/security-reviewer.md": "---\nname: security-reviewer\n---\nReview.\n",
            "agents/reviewer.md": "---\nname: reviewer\n---\nReview.\n",
        },
    )
    root_id = "ses_ROOT00000001"
    child_id = "ses_CHILD00000001"
    now_ms = int(time.time() * 1000)
    collected = {
        "found": True,
        "sessions": {
            root_id: {
                "id": root_id,
                "parent_id": None,
                "agent": "security-reviewer",
                "time_created": now_ms,
                "dev_role": None,
            },
            child_id: {
                "id": child_id,
                "parent_id": root_id,
                "agent": "reviewer",
                "time_created": now_ms + 1,
                "dev_role": None,
            },
        },
        "messages": [
            {
                "id": "msg_ASST00000001",
                "session_id": root_id,
                "agent": "build",
                "error_type": None,
                "error_status": None,
                "finish": "stop",
                "time_completed": now_ms + 2,
                "time_created": now_ms,
                "external": None,
                "provider_id": "openai",
                "model_id": "gpt-6-luna",
                "variant": "high",
                "tok_in": 1,
                "tok_out": 1,
                "tok_reas": 0,
                "tok_cread": 0,
                "tok_cwrite": 0,
                "cost_usd": 0.0,
                "has_tokens": True,
            }
        ],
        "root_ids": [root_id],
        "root_of": {root_id: root_id, child_id: root_id},
        "roots_of": {root_id: [root_id], child_id: [root_id]},
        "missing_roots": [],
        "user_turns_by_session": {},
        "dev_sessions": {root_id},
        "incomplete_tokens": False,
        "truncated": False,
    }
    monkeypatch.setattr(provenance_module, "_collect_sessions_readonly", lambda *args, **kwargs: collected)
    monkeypatch.setattr(provenance_module, "merge_collected_telemetry", lambda parts: parts[0])
    monkeypatch.setattr(provenance_module, "collect_external_telemetry", lambda *args, **kwargs: [])

    result = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        session_ids=[root_id],
        db_path=tmp_path / "unused.db",
        paths=paths,
    )
    assert result["context"]["current"]["specialists"] is None
    assert result["payload"]["current"]["merge_base_sha"] == merge_base

    collected["messages"][0]["external"] = "codex"
    collected["messages"][0]["agent"] = "reviewer"
    external_result = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        session_ids=[root_id],
        db_path=tmp_path / "unused.db",
        paths=paths,
    )
    assert external_result["context"]["current"]["specialists"] is None


def test_shared_known_answer_fixture_matches_consumer_and_context_is_optional():
    raw = PARITY_FIXTURE_PATH.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == PARITY_FIXTURE_SHA256
    fixture = json.loads(raw)
    payload = fixture["payload"]
    context = fixture["context"]
    body = render_pr_provenance_markdown(payload, context_payload=context)

    result = validate_pr_provenance_body(
        body,
        expected_head_sha=payload["current"]["head_sha"],
        expected_base_ref=payload["current"]["base_ref"],
        expected_merge_base_sha=payload["current"]["merge_base_sha"],
    )
    assert result["ok"], result
    assert result["digest"] == fixture["expected"]["core_digest"] == compute_digest12(payload)
    assert result["contextStatus"] == "present"
    assert result["contextDigest"] == fixture["expected"]["context_digest"] == compute_digest12(context)
    assert result["payload"]["revisions"][0]["head_sha"] == context["revisions"][0]["head_sha"]
    assert result["context"]["current"]["runtimes"][0]["version"] is None
    assert result["context"]["current"]["skills"] is None
    assert result["context"]["current"]["policies"] is None
    assert result["context"]["revisions"][0]["toolkit"]["version"] == "1.2.1"

    core_only = validate_pr_provenance_body(render_pr_provenance_markdown(payload))
    assert core_only["ok"], core_only
    assert core_only["digest"] == fixture["expected"]["core_digest"]
    assert core_only["contextStatus"] == "absent"

    stale_core_result = validate_pr_provenance_body(body, expected_head_sha="f" * 40)
    assert not stale_core_result["ok"]
    assert stale_core_result["contextStatus"] == "invalid"
    assert stale_core_result["context"] is None
    assert stale_core_result["contextDigest"] is None

    stale = copy.deepcopy(context)
    stale["current"]["head_sha"] = stale["revisions"][0]["head_sha"]
    stale_result = validate_pr_provenance_body(render_pr_provenance_markdown(payload, context_payload=stale))
    assert stale_result["ok"], stale_result
    assert stale_result["digest"] == fixture["expected"]["core_digest"]
    assert stale_result["contextStatus"] == "invalid"
    assert stale_result["contextDigest"] is None
    assert any("does not match" in error for error in stale_result["contextErrors"])

    private = copy.deepcopy(context)
    private["current"]["toolkit"]["version"] = "C:/private/project"
    private_result = validate_pr_provenance_body(render_pr_provenance_markdown(payload, context_payload=private))
    assert private_result["ok"], private_result
    assert private_result["digest"] == fixture["expected"]["core_digest"]
    assert private_result["contextStatus"] == "invalid"
    assert any("sensitive local data" in error for error in private_result["contextErrors"])

    private_prompt_key = "The user's prompt described a private project and its release plan"
    unknown_key_context = copy.deepcopy(context)
    unknown_key_context["current"]["toolkit"][private_prompt_key] = "extra"
    unknown_key_result = validate_pr_provenance_body(
        render_pr_provenance_markdown(payload, context_payload=unknown_key_context)
    )
    assert unknown_key_result["ok"], unknown_key_result
    assert unknown_key_result["contextStatus"] == "invalid"
    assert any("has unknown keys" in error for error in unknown_key_result["contextErrors"])
    assert private_prompt_key not in json.dumps(unknown_key_result["contextErrors"])

    escaped_context_json = json.dumps(context).replace('"1.3.0"', r'"\u0043:\u002fprivate/project"', 1)
    escaped_body = render_pr_provenance_markdown(payload) + (
        "\n<!-- pr-provenance-context:v1\n" + escaped_context_json + "\n-->\n"
    )
    escaped_result = validate_pr_provenance_body(escaped_body)
    assert escaped_result["ok"], escaped_result
    assert escaped_result["digest"] == fixture["expected"]["core_digest"]
    assert escaped_result["contextStatus"] == "invalid"
    assert any("sensitive local data" in error for error in escaped_result["contextErrors"])

    session = copy.deepcopy(context)
    session["current"]["toolkit"]["version"] = "ses_PRIVATE0000001"
    session_result = validate_pr_provenance_body(render_pr_provenance_markdown(payload, context_payload=session))
    assert session_result["ok"], session_result
    assert session_result["contextStatus"] == "invalid"

    external_session_id = "01234567-89ab-cdef-0123-456789abcdef"
    external_session = copy.deepcopy(context)
    external_session["current"]["toolkit"]["version"] = external_session_id
    raw_external_body = render_pr_provenance_markdown(payload, context_payload=external_session)
    raw_external_result = validate_pr_provenance_body(raw_external_body)
    assert raw_external_result["ok"], raw_external_result
    assert raw_external_result["digest"] == fixture["expected"]["core_digest"]
    assert raw_external_result["contextStatus"] == "invalid"
    assert any("sensitive local data" in error for error in raw_external_result["contextErrors"])

    escaped_session_id = "".join(f"\\u{ord(char):04x}" for char in external_session_id)
    escaped_external_json = json.dumps(external_session).replace(external_session_id, escaped_session_id)
    escaped_external_body = render_pr_provenance_markdown(payload) + (
        f"\n<!-- {provenance_module.PROVENANCE_CONTEXT_MARKER}\n{escaped_external_json}\n-->\n"
    )
    escaped_external_result = validate_pr_provenance_body(escaped_external_body)
    assert escaped_external_result["ok"], escaped_external_result
    assert escaped_external_result["digest"] == fixture["expected"]["core_digest"]
    assert escaped_external_result["contextStatus"] == "invalid"
    assert any("sensitive local data" in error for error in escaped_external_result["contextErrors"])

    later_payload = copy.deepcopy(payload)
    later_payload["current"]["head_sha"] = "d" * 40
    later_payload["current"]["recorded_at"] = "2027-01-02T00:00:00Z"
    later_payload["revisions"] = [
        {
            "head_sha": payload["current"]["head_sha"],
            "recorded_at": payload["current"]["recorded_at"],
        }
    ]
    for prior_body in (raw_external_body, escaped_external_body):
        later_context = _build_provenance_context(later_payload, prior_body=prior_body)
        assert later_context["revisions"] == []
        assert external_session_id not in json.dumps(later_context)

    duplicate_context = body + "\n<!-- pr-provenance-context:v1\n{}\n-->\n"
    duplicate_result = validate_pr_provenance_body(duplicate_context)
    assert duplicate_result["ok"], duplicate_result
    assert duplicate_result["digest"] == fixture["expected"]["core_digest"]
    assert duplicate_result["contextStatus"] == "invalid"
    assert any("multiple" in error for error in duplicate_result["contextErrors"])

    oversized = copy.deepcopy(context)
    oversized["current"]["toolkit"]["version"] = "v" + ("1" * 16384)
    oversized_result = validate_pr_provenance_body(render_pr_provenance_markdown(payload, context_payload=oversized))
    assert oversized_result["ok"], oversized_result
    assert oversized_result["contextStatus"] == "invalid"
    assert any("exceeds 16384 bytes" in error for error in oversized_result["contextErrors"])


def test_manual_only_missing_telemetry_and_revision_history(tmp_path: Path):
    repo = tmp_path / "repo"
    _, merge_base, head1 = _init_git_repo(repo)

    # 1. Manual-only PR passes with zero AI models.
    manual = collect_pr_provenance(repo=repo, base_ref="main", manual_only=True)
    md_manual = render_pr_provenance_markdown(manual["payload"], context_payload=manual["context"])
    val_manual = validate_pr_provenance_body(
        md_manual, expected_head_sha=head1, expected_base_ref="main", expected_merge_base_sha=merge_base
    )
    assert val_manual["ok"], val_manual
    assert val_manual["contextStatus"] == "present"
    assert val_manual["contextDigest"] == manual["context_digest"]
    assert "manual only" in render_plain_disclosure(manual["payload"]).lower()

    # 2. Missing telemetry explicitly declares reason and unknown models without fabricating.
    missing = collect_pr_provenance(repo=repo, base_ref="main", missing_telemetry="external_client")
    md_missing = render_pr_provenance_markdown(missing["payload"], context_payload=missing["context"])
    val_missing = validate_pr_provenance_body(
        md_missing, expected_head_sha=head1, expected_base_ref="main", expected_merge_base_sha=merge_base
    )
    assert val_missing["ok"], val_missing
    assert val_missing["contextStatus"] == "present"
    assert missing["payload"]["current"]["development"][0]["succeeded"] == [
        {"provider": "unknown", "model": "unknown", "effort": "unknown"}
    ]

    # 3. Pushing a second commit with --prior-body preserves head1 in revisions[].
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    (repo / "app.py").write_text("print('fixed')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "fix round"], check=True, env=env)
    head2 = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    rev2 = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        missing_telemetry="multi_machine",
        prior_body=md_missing,
    )
    assert rev2["payload"]["current"]["head_sha"] == head2
    assert rev2["payload"]["current"]["change_kind"] == "fix_round"
    assert len(rev2["payload"]["revisions"]) == 1
    assert rev2["payload"]["revisions"][0]["head_sha"] == head1
    assert len(rev2["context"]["revisions"]) == 1
    assert rev2["context"]["revisions"][0]["head_sha"] == head1
    md_rev2 = render_pr_provenance_markdown(rev2["payload"], context_payload=rev2["context"])
    valid_rev2 = validate_pr_provenance_body(
        md_rev2, expected_head_sha=head2, expected_base_ref="main", expected_merge_base_sha=merge_base
    )
    assert valid_rev2["ok"], valid_rev2
    assert valid_rev2["contextStatus"] == "present"


def test_collector_keeps_history_at_exact_context_byte_limit(tmp_path: Path):
    repo = tmp_path / "repo"
    _init_git_repo(repo)

    prior = collect_pr_provenance(repo=repo, base_ref="main", manual_only=True)
    prior_current = copy.deepcopy(prior["context"]["current"])
    entries_by_field: dict[str, list[dict[str, str]]] = {}
    for field, prefix, count in (
        ("specialists", "specialist", 64),
        ("skills", "skill", 100),
        ("policies", "policy", 16),
    ):
        entries = [{"id": f"{prefix}-{index:03d}", "version": "v"} for index in range(count)]
        prior_current[field] = entries
        entries_by_field[field] = entries

    next_current = {
        "head_sha": "d" * 40,
        "recorded_at": "2027-01-02T00:00:00Z",
        "toolkit": {"version": "1.3.0", "commit_sha": None},
        "runtimes": None,
        "specialists": None,
        "skills": None,
        "policies": None,
    }
    candidate = {
        "schema_version": 1,
        "trust": "author_claimed",
        "current": next_current,
        "revisions": [prior_current],
    }
    target = provenance_module.PROVENANCE_CONTEXT_MAX_BYTES - 1
    remaining = target - len(json.dumps(candidate, indent=2, ensure_ascii=False).encode("utf-8"))
    assert remaining > 0
    for entries in entries_by_field.values():
        for item in entries:
            extension = min(79, remaining)
            item["version"] = "v" * (1 + extension)
            remaining -= extension
            if remaining == 0:
                break
        if remaining == 0:
            break
    assert remaining == 0
    assert len(json.dumps(candidate, indent=2, ensure_ascii=False).encode("utf-8")) == target

    prior_context = {
        "schema_version": 1,
        "trust": "author_claimed",
        "current": prior_current,
        "revisions": [],
    }
    prior_body = render_pr_provenance_markdown(prior["payload"], context_payload=prior_context)
    prior_validation = validate_pr_provenance_body(prior_body)
    assert prior_validation["ok"], prior_validation
    assert prior_validation["contextStatus"] == "present"

    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    (repo / "app.py").write_text("print('exact context boundary')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "boundary fix"], check=True, env=env)
    current = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        manual_only=True,
        prior_body=prior_body,
    )

    serialized_context = json.dumps(current["context"], indent=2, ensure_ascii=False).encode("utf-8")
    assert len(serialized_context) == target
    assert len(serialized_context) + 1 == provenance_module.PROVENANCE_CONTEXT_MAX_BYTES
    assert len(current["context"]["revisions"]) == 1
    rendered = render_pr_provenance_markdown(current["payload"], context_payload=current["context"])
    validated = validate_pr_provenance_body(rendered)
    assert validated["ok"], validated
    assert validated["contextStatus"] == "present"
    assert validated["contextDigest"] == current["context_digest"]
    context_close = rendered.rfind("\n-->")
    over_limit_rendered = rendered[:context_close] + " " + rendered[context_close:]
    over_limit_validation = validate_pr_provenance_body(over_limit_rendered)
    assert over_limit_validation["ok"], over_limit_validation
    assert over_limit_validation["contextStatus"] == "invalid"
    assert any("exceeds 16384 bytes" in error for error in over_limit_validation["contextErrors"])


def test_private_local_ledger_0600_and_symlink_refusal(tmp_path: Path):
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)

    collected = collect_pr_provenance(repo=repo, base_ref="main", manual_only=True)
    rec = append_local_provenance_ledger(
        paths,
        payload=collected["payload"],
        pr_ref="upstream-org/project#42",
        scope="upstream_local",
        local_metrics={"exact_tokens": {"input": 123}, "exact_cost_usd": 0.01},
    )
    assert rec["ok"]
    ledger = default_local_ledger_path(paths)
    assert stat.S_IMODE(ledger.stat().st_mode) == 0o600
    assert stat.S_IMODE(paths.toolkit_data_dir.stat().st_mode) == 0o700
    lines = [json.loads(l) for l in ledger.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 1
    assert lines[0]["pr_ref"] == "upstream-org/project#42"
    assert lines[0]["scope"] == "upstream_local"
    assert lines[0]["local_metrics"]["exact_cost_usd"] == 0.01

    # Symlink refusal
    ledger.unlink()
    victim = tmp_path / "victim.txt"
    victim.write_text("do-not-touch", encoding="utf-8")
    ledger.symlink_to(victim)
    with pytest.raises(RuntimeError, match="symlink"):
        append_local_provenance_ledger(
            paths,
            payload=collected["payload"],
            pr_ref="upstream-org/project#43",
            scope="upstream_local",
        )
    assert victim.read_text(encoding="utf-8") == "do-not-touch"


def test_validator_adversarial_vectors_and_cli_roundtrip(tmp_path: Path):
    repo = tmp_path / "repo"
    _, merge_base, head = _init_git_repo(repo)
    db_path = tmp_path / "opencode.db"
    _make_readonly_opencode_db(db_path)

    toolkit_bin = REPO_ROOT / "bin" / "toolkit"
    fake_home = tmp_path / "home"
    try:
        proc = subprocess.run(
            [
                sys.executable,
                str(toolkit_bin),
                "--home",
                str(fake_home),
                "provenance",
                "collect",
                "--repo",
                str(repo),
                "--base",
                "main",
                "--session",
                "ses_ROOT00000001",
                "--db",
                str(db_path),
                "--format",
                "markdown",
                "--record-local",
                "--pr-ref",
                "example/repo#9",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    finally:
        os.chmod(db_path, 0o644)

    body_file = tmp_path / "pr-body.md"
    # Prepend a 4-backtick fenced doc example containing a fake provenance block to ensure fence isolation.
    body_file.write_text(
        "````markdown\n<!-- pr-provenance:v1 {\"fake\": true} -->\n````\n\n" + proc.stdout,
        encoding="utf-8",
    )

    val_proc = subprocess.run(
        [
            sys.executable,
            str(toolkit_bin),
            "--home",
            str(fake_home),
            "provenance",
            "validate",
            "--body-file",
            str(body_file),
            "--head",
            head,
            "--base-ref",
            "main",
            "--merge-base",
            merge_base,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    val_out = json.loads(val_proc.stdout)
    assert val_out["ok"] is True
    assert len(val_out["digest"]) == 12
    assert val_out["contextStatus"] == "present"
    assert len(val_out["contextDigest"]) == 12

    # Tampering a single token in the JSON block to a non-1k value must fail CLI validation with exit code 1.
    bad_body = body_file.read_text(encoding="utf-8").replace('"input": 20000', '"input": 20001', 1)
    bad_file = tmp_path / "bad-body.md"
    bad_file.write_text(bad_body, encoding="utf-8")
    bad_proc = subprocess.run(
        [
            sys.executable,
            str(toolkit_bin),
            "--home",
            str(fake_home),
            "provenance",
            "validate",
            "--body-file",
            str(bad_file),
            "--head",
            head,
            "--base-ref",
            "main",
            "--merge-base",
            merge_base,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_proc.returncode == 1
    assert any("multiple of 1000" in e for e in json.loads(bad_proc.stdout)["errors"])

    # Duplicate un-fenced blocks, session IDs, and spoofed succeeded without attempt must all fail.
    dup = proc.stdout + "\n<!-- pr-provenance:v1 {} -->\n"
    assert not validate_pr_provenance_body(dup)["ok"]

    # Check canonical digest invariance across reordered keys.
    parsed = json.loads(proc.stdout.split("<!-- pr-provenance:v1\n", 1)[1].split("\n-->", 1)[0])
    reordered = {k: parsed[k] for k in reversed(list(parsed.keys()))}
    assert compute_digest12(reordered) == compute_digest12(parsed)

    # Check spoofed succeeded without attempt fails.
    spoof = copy.deepcopy(parsed)
    spoof["current"]["development"][0]["succeeded"].append(
        {"provider": "github-copilot", "model": "gpt-6-luna", "effort": "low"}
    )
    spoof_md = render_pr_provenance_markdown(spoof)
    spoof_res = validate_pr_provenance_body(spoof_md)
    assert not spoof_res["ok"]
    assert any("no matching succeeded attempt" in e for e in spoof_res["errors"])


def test_two_commits_sharing_one_session_isolate_reviews_and_tokens(tmp_path: Path):
    repo = tmp_path / "repo"
    _, merge_base, head1 = _init_git_repo(repo)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    head1_ts = int(
        subprocess.run(["git", "-C", str(repo), "show", "-s", "--format=%ct", head1], capture_output=True, text=True, check=True).stdout.strip()
    )
    head1_ms = head1_ts * 1000
    prior_recorded_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(head1_ts + 2))

    # Create commit 2 strictly later than commit 1 and prior_recorded_iso.
    env2 = {
        **env,
        "GIT_AUTHOR_DATE": f"{head1_ts + 20} +0000",
        "GIT_COMMITTER_DATE": f"{head1_ts + 20} +0000",
    }
    (repo / "app.py").write_text("print('commit2')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True, env=env2)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "fix"], check=True, env=env2)
    head2 = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    db_path = tmp_path / "shared.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        """
    )
    conn.execute("INSERT INTO session_v2 VALUES ('ses_SHARED000001', NULL, 'build', '{}', ?)", (head1_ms - 5000,))
    conn.execute(
        "INSERT INTO session_v2 VALUES ('ses_REV000000011', 'ses_SHARED000001', 'reviewer', '{}', ?)",
        (head1_ms - 2000,),
    )
    # Commit 1 dev (10k tokens) + Commit 1 review (5k tokens), both BEFORE head1_ms.
    conn.execute(
        "INSERT INTO session_message VALUES ('msg_D1', 'ses_SHARED000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 10000, "output": 1000, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "cost": 0.10,
                    "time": {"created": head1_ms - 4000, "completed": head1_ms - 3000},
                }
            ),
            head1_ms - 4000,
        ),
    )
    conn.execute(
        "INSERT INTO session_message VALUES ('msg_R1', 'ses_REV000000011', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "reviewer",
                    "model": {"providerID": "github-copilot", "id": "claude-sonnet-5.5", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 5000, "output": 1000, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "cost": 0.05,
                    "time": {"created": head1_ms - 1500, "completed": head1_ms - 1000},
                }
            ),
            head1_ms - 1500,
        ),
    )
    # Commit 2 dev (4k tokens) AFTER prior_recorded_iso, with NO new review.
    conn.execute(
        "INSERT INTO session_message VALUES ('msg_D2', 'ses_SHARED000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "github-copilot", "id": "gpt-6.2-sol", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 4000, "output": 1000, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "cost": 0.04,
                    "time": {"created": (head1_ts + 15) * 1000, "completed": (head1_ts + 16) * 1000},
                }
            ),
            (head1_ts + 15) * 1000,
        ),
    )
    conn.commit()
    conn.close()

    # Case A: with --prior-body (recorded at head1_ts + 2), Commit 2 excludes Commit 1's review & tokens.
    rev1 = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head1,
        session_ids=["ses_SHARED000001"],
        db_path=db_path,
    )
    rev1["payload"]["current"]["recorded_at"] = prior_recorded_iso
    prior_md = render_pr_provenance_markdown(rev1["payload"])

    rev2 = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        session_ids=["ses_SHARED000001"],
        db_path=db_path,
        prior_body=prior_md,
    )
    assert rev2["payload"]["current"]["internal_review"]["mode"] == "none"
    assert rev2["payload"]["current"]["internal_review"]["passes"] == []
    assert rev2["payload"]["current"]["coarse_tokens"]["input"] == 4000
    assert rev2["local_metrics"]["exact_tokens"]["input"] == 4000
    assert len(rev2["payload"]["revisions"]) == 1
    assert rev2["payload"]["revisions"][0]["head_sha"] == head1

    # Case B: without --prior-body on a multi-commit PR, an ambiguous pre-HEAD review MUST fail closed
    # asking for --review-head rather than guessing! Passing --review-head=head1 succeeds and renders head1.
    with pytest.raises(ValueError, match="Ambiguous review pass SHA"):
        collect_pr_provenance(
            repo=repo,
            base_ref="main",
            head_rev=head2,
            session_ids=["ses_SHARED000001"],
            db_path=db_path,
        )
    explicit_rev = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        session_ids=["ses_SHARED000001"],
        db_path=db_path,
        review_head_rev=head1,
    )
    assert explicit_rev["payload"]["current"]["internal_review"]["passes"][0]["head_sha"] == head1
    assert f"@`{head1[:7]}`" in render_pr_provenance_markdown(explicit_rev["payload"])
    assert f"@{head1[:7]}" in render_plain_disclosure(explicit_rev["payload"])

    # Case C: same-HEAD refresh with --prior-body MUST preserve prior revision boundary (never re-import Commit 1!)
    # and whole-second recorded_at cutoff MUST NOT double-count millisecond rows from the same second.
    rev2_md = render_pr_provenance_markdown(rev2["payload"])
    rev2_refresh = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        session_ids=["ses_SHARED000001"],
        db_path=db_path,
        prior_body=rev2_md,
    )
    assert rev2_refresh["payload"]["current"]["coarse_tokens"]["input"] == 4000
    assert rev2_refresh["payload"]["current"]["internal_review"]["mode"] == "none"

    # Case D: archiving a revision whose pass reviewed an earlier SHA must NOT attribute that pass to the archived SHA.
    archived_only_matching = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head1,
        manual_only=True,
        prior_body=render_pr_provenance_markdown(explicit_rev["payload"]),
    )
    assert archived_only_matching["payload"]["revisions"][0]["head_sha"] == head2
    assert archived_only_matching["payload"]["revisions"][0]["internal_review_succeeded"] == []


def test_pass2_edge_cases_unterminated_escaped_privacy_aba_order_and_pass_overflow(tmp_path: Path):
    repo = tmp_path / "repo"
    _, _, head = _init_git_repo(repo)

    # 1. Truncated / unterminated <!-- pr-provenance:v1 MUST be detected as present+invalid (not silently absent!).
    truncated_body = '## Provenance\n<!-- pr-provenance:v1 {"schema_version": 1'
    trunc_val = validate_pr_provenance_body(truncated_body)
    assert trunc_val["present"] is True and trunc_val["ok"] is False
    assert any("unterminated" in e for e in trunc_val["errors"])
    with pytest.raises(ValueError, match="Invalid prior provenance"):
        collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, prior_body=truncated_body)

    # 2. JSON-escaped secrets, local paths, and session IDs MUST be caught on decoded keys & values!
    base_manual = collect_pr_provenance(repo=repo, base_ref="main", manual_only=True)["payload"]
    for escaped_val, expect in (
        (r"\u0073k-synthetic1234567890abcdef", "secret-like"),
        (r"\u0067ithub_pat_11SYNTHETIC000000000000_ABCDEF1234567890", "secret-like"),
        (r"\/home\/alice\/repo", "local filesystem path"),
        (r"\u0073es_01ABCDEF123456", "session/message ID"),
    ):
        raw = json.dumps(base_manual).replace('"main"', f'"{escaped_val}"', 1)
        body = f"## Provenance\n- HEAD `{head[:7]}`\n\n<!-- pr-provenance:v1\n{raw}\n-->\n"
        vres = validate_pr_provenance_body(body)
        assert not vres["ok"] and any(expect in e for e in vres["errors"]), vres

    # 2b. Inline code spans & blockquoted markers are ignored, while impossible calendar dates are rejected!
    inline_doc = (
        "Mentions `<!-- pr-provenance:v1 {\"inline\":true} -->` in prose.\n"
        "> <!-- pr-provenance:v1 {\"quoted\":true} -->\n\n"
        + render_pr_provenance_markdown(base_manual)
    )
    assert validate_pr_provenance_body(inline_doc, expected_head_sha=head)["ok"]
    bad_ts = copy.deepcopy(base_manual)
    bad_ts["current"]["recorded_at"] = "2026-02-30T00:00:00Z"
    assert not validate_pr_provenance_body(render_pr_provenance_markdown(bad_ts))["ok"]
    sec = int(time.time()) - 10
    db_path = tmp_path / "edge.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        """
    )
    conn.execute("INSERT INTO session_v2 VALUES ('ses_EDGE00000001', NULL, 'build', '{}', ?)", (sec * 1000,))
    conn.execute("INSERT INTO session_v2 VALUES ('ses_ABA000000002', 'ses_EDGE00000001', 'reviewer', '{}', ?)", (sec * 1000,))
    conn.execute("INSERT INTO session_v2 VALUES ('ses_MANY00000003', 'ses_EDGE00000001', 'reviewer', '{}', ?)", (sec * 1000,))
    conn.execute(
        "INSERT INTO session_message VALUES ('m_same', 'ses_EDGE00000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "azure", "id": "old-model", "variant": "low"},
                    "finish": "stop",
                    "tokens": {"input": 9000, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": sec * 1000 + 100, "completed": sec * 1000 + 450},
                }
            ),
            sec * 1000 + 100,
        ),
    )
    conn.commit()

    # Collect Rev 1 and save its private local ledger watermark (exact ms = sec*1000 + 450).
    edge_paths = ToolkitPaths.from_env(tmp_path / "edge-home")
    rev1_edge = collect_pr_provenance(
        repo=repo, base_ref="main", session_ids=["ses_EDGE00000001"], db_path=db_path, paths=edge_paths
    )
    rev1_edge["payload"]["current"]["head_sha"] = "f" * 40
    append_local_provenance_ledger(
        edge_paths,
        payload=rev1_edge["payload"],
        pr_ref="example/repo#1",
        scope="owned",
        local_metrics=rev1_edge["local_metrics"],
    )

    # Add: (a) turn created BEFORE Rev 1 that completed AFTER Rev 1, and (b) same-second turn at T.800!
    conn.execute(
        "INSERT INTO session_message VALUES ('m_inflight_done', 'ses_EDGE00000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "inflight-model", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 2000, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": (sec - 2) * 1000, "completed": (sec + 1) * 1000 + 200},
                }
            ),
            (sec - 2) * 1000,
        ),
    )
    conn.execute(
        "INSERT INTO session_message VALUES ('m_next', 'ses_EDGE00000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "new-model", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 3000, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": sec * 1000 + 700, "completed": sec * 1000 + 800},
                }
            ),
            sec * 1000 + 700,
        ),
    )
    # 4. A -> B -> A chronological reviewer attempts + >20 attempt overflow must preserve final A as succeeded!
    for i in range(25):
        model_id = "model-a" if i % 2 == 0 else "model-b"
        conn.execute(
            "INSERT INTO session_message VALUES (?, 'ses_ABA000000002', 'assistant', ?, ?)",
            (
                f"m_aba_{i:02d}",
                json.dumps(
                    {
                        "agent": "reviewer",
                        "model": {"providerID": "openai", "id": model_id, "variant": "high"},
                        "finish": "stop",
                        "tokens": {"input": 100, "output": 10, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                        "time": {"created": (sec + 2) * 1000 + i, "completed": (sec + 2) * 1000 + i + 1},
                    }
                ),
                (sec + 2) * 1000 + i,
            ),
        )
    # 5. 13 distinct user-turn passes in ses_MANY + --self-reviewed => retains newest 11 + self-review, marks partial!
    for p_idx in range(13):
        t = (sec + 3) * 1000 + p_idx * 10
        conn.execute("INSERT INTO session_message VALUES (?, 'ses_MANY00000003', 'user', '{}', ?)", (f"u_m_{p_idx:02d}", t))
        conn.execute(
            "INSERT INTO session_message VALUES (?, 'ses_MANY00000003', 'assistant', ?, ?)",
            (
                f"m_m_{p_idx:02d}",
                json.dumps(
                    {
                        "agent": "reviewer",
                        "model": {"providerID": "openai", "id": f"pass-model-{p_idx}", "variant": "high"},
                        "finish": "stop",
                        "tokens": {"input": 100, "output": 10, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                        "time": {"created": t + 1, "completed": t + 2},
                    }
                ),
                t + 1,
            ),
        )
    conn.commit()
    conn.close()

    prior_other_md = render_pr_provenance_markdown(rev1_edge["payload"])

    res = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        session_ids=["ses_EDGE00000001"],
        db_path=db_path,
        paths=edge_paths,
        prior_body=prior_other_md,
        self_reviewed=True,
    )
    dev_models = [s["model"] for d in res["payload"]["current"]["development"] for s in d["succeeded"]]
    assert dev_models == ["inflight-model", "new-model"]
    assert res["payload"]["telemetry_status"] == "partial"
    passes = res["payload"]["current"]["internal_review"]["passes"]
    assert len(passes) == 12
    assert passes[-1]["independence"] == "self_same_session"
    assert passes[-2]["succeeded"]["model"] == "pass-model-12"
    assert validate_pr_provenance_body(render_pr_provenance_markdown(res["payload"]), expected_head_sha=head)["ok"]

    res_aba = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        session_ids=["ses_ABA000000002"],
        db_path=db_path,
    )
    aba_pass = res_aba["payload"]["current"]["internal_review"]["passes"][0]
    assert aba_pass["succeeded"]["model"] == "model-a"
    assert len(aba_pass["attempts"]) == 20
    assert res_aba["payload"]["telemetry_status"] == "partial"
    assert validate_pr_provenance_body(render_pr_provenance_markdown(res_aba["payload"]), expected_head_sha=head)["ok"]


def test_copilot_round1_fixes_float_schema_remote_base_agent_switch_and_straddling_pass(tmp_path: Path):
    repo = tmp_path / "repo"
    base_tip, merge_base, head1 = _init_git_repo(repo)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }

    # 1. Float schema_version (1.0) MUST be rejected so canonical digest never diverges from JS JSON.stringify!
    manual = collect_pr_provenance(repo=repo, base_ref="main", manual_only=True)["payload"]
    float_raw = render_pr_provenance_markdown(manual).replace('"schema_version": 1', '"schema_version": 1.0', 1)
    assert not validate_pr_provenance_body(float_raw)["ok"]

    # 2. Remote-qualified --base upstream/main resolves commit from upstream remote while serializing base_ref="main"!
    subprocess.run(["git", "-C", str(repo), "remote", "add", "upstream", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/upstream/main", base_tip], check=True)
    rem = collect_pr_provenance(repo=repo, base_ref="upstream/main", manual_only=True)
    assert rem["payload"]["current"]["base_ref"] == "main"
    assert rem["payload"]["current"]["merge_base_sha"] == merge_base
    assert rem["payload"]["current"]["observed_base_sha"] == base_tip

    # 3. Root session that performed dev and then switched agent to 'reviewer' MUST be self_same_session!
    head1_ts = int(
        subprocess.run(["git", "-C", str(repo), "show", "-s", "--format=%ct", head1], capture_output=True, text=True, check=True).stdout.strip()
    )
    env2 = {**env, "GIT_AUTHOR_DATE": f"{head1_ts + 20} +0000", "GIT_COMMITTER_DATE": f"{head1_ts + 20} +0000"}
    (repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True, env=env2)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "commit 2"], check=True, env=env2)
    head2 = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    head2_ms = (head1_ts + 20) * 1000

    db_path = tmp_path / "switch.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        """
    )
    conn.execute("INSERT INTO session_v2 VALUES ('ses_SWITCH000001', NULL, 'build', '{}', ?)", (head2_ms,))
    conn.execute("INSERT INTO session_v2 VALUES ('ses_STRADDLE0002', NULL, 'reviewer', '{}', ?)", (head2_ms - 5000,))
    conn.execute(
        "INSERT INTO session_message VALUES ('m_sw1', 'ses_SWITCH000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 1000, "output": 100, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": head2_ms + 100, "completed": head2_ms + 200},
                }
            ),
            head2_ms + 100,
        ),
    )
    conn.execute(
        "INSERT INTO session_message VALUES ('m_sw2', 'ses_SWITCH000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "reviewer",
                    "model": {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 1000, "output": 100, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": head2_ms + 300, "completed": head2_ms + 400},
                }
            ),
            head2_ms + 300,
        ),
    )
    # 4. Straddling review pass: starts BEFORE head2_ms, emits final step AFTER head2_ms -> MUST require --review-head!
    conn.execute("INSERT INTO session_message VALUES ('u_str', 'ses_STRADDLE0002', 'user', '{}', ?)", (head2_ms - 5000,))
    conn.execute(
        "INSERT INTO session_message VALUES ('m_str1', 'ses_STRADDLE0002', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "reviewer",
                    "model": {"providerID": "github-copilot", "id": "claude-sonnet-5.5", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 1000, "output": 100, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": head2_ms + 500, "completed": head2_ms + 600},
                }
            ),
            head2_ms + 500,
        ),
    )
    conn.commit()
    conn.close()

    sw = collect_pr_provenance(repo=repo, base_ref="main", head_rev=head2, session_ids=["ses_SWITCH000001"], db_path=db_path)
    assert sw["payload"]["current"]["internal_review"]["mode"] == "self_review"
    assert sw["payload"]["current"]["internal_review"]["passes"][0]["independence"] == "self_same_session"

    with pytest.raises(ValueError, match="Ambiguous review pass SHA"):
        collect_pr_provenance(
            repo=repo,
            base_ref="main",
            head_rev=head2,
            session_ids=["ses_SWITCH000001", "ses_STRADDLE0002"],
            db_path=db_path,
        )

    # 5. SQLite DB path containing '?' or '#' must be URI-encoded so '?mode=ro' is preserved (never creates 'with').
    q_db = tmp_path / "with?mark#1.db"
    q_db.write_bytes(db_path.read_bytes())
    os.chmod(q_db, 0o444)
    try:
        q_res = collect_pr_provenance(
            repo=repo, base_ref="main", head_rev=head2, session_ids=["ses_SWITCH000001"], db_path=q_db
        )
        assert q_res["payload"]["telemetry_status"] == "auto_collected"
        assert not (tmp_path / "with").exists()
    finally:
        os.chmod(q_db, 0o644)

    # 6. UTF-16 code-unit length parity for base_ref (30 emoji = 60 UTF-16 units + 70 ASCII = 130 > 128).
    utf16_long = ("\U0001f680" * 30) + ("a" * 70)
    assert len(utf16_long) == 100 and (len(utf16_long.encode("utf-16-le")) // 2) == 130
    bad_ref_payload = copy.deepcopy(manual)
    bad_ref_payload["current"]["base_ref"] = utf16_long
    assert not validate_pr_provenance_body(render_pr_provenance_markdown(bad_ref_payload))["ok"]

    # 7. Plain disclosure for manual_only following prior AI revisions must NOT claim "no AI models used".
    mixed_hist = copy.deepcopy(manual)
    mixed_hist["revisions"] = [
        {
            "head_sha": "1" * 40,
            "merge_base_sha": merge_base,
            "change_kind": "initial",
            "recorded_at": "2026-12-21T19:00:00Z",
            "dev_succeeded": [{"role": "primary_author", "provider": "openai", "model": "gpt-6.3-astra", "effort": "high"}],
            "internal_review_mode": "none",
            "internal_review_succeeded": [],
            "coarse_tokens": None,
        }
    ]
    plain_mixed = render_plain_disclosure(mixed_hist)
    assert "no ai models used" not in plain_mixed.lower()
    assert "earlier revisions used ai" in plain_mixed.lower()

    # 8. Short os.write failure during ledger append rolls back to original file length (zero partial JSON line).
    rb_paths = ToolkitPaths.from_env(tmp_path / "rb-home")
    append_local_provenance_ledger(rb_paths, payload=manual, pr_ref="example/repo#1", scope="owned")
    ledger_file = default_local_ledger_path(rb_paths)
    orig_content = ledger_file.read_bytes()
    orig_write = os.write
    calls = {"n": 0}

    def failing_short_write(fd: int, data: bytes) -> int:
        calls["n"] += 1
        if calls["n"] == 1:
            return orig_write(fd, data[:10])
        raise OSError("disk full")

    monkeypatch_orig = os.write
    os.write = failing_short_write  # type: ignore[assignment]
    try:
        with pytest.raises(OSError, match="disk full"):
            append_local_provenance_ledger(rb_paths, payload=manual, pr_ref="example/repo#2", scope="owned")
    finally:
        os.write = monkeypatch_orig  # type: ignore[assignment]
    assert ledger_file.read_bytes() == orig_content

    # 9. Selecting a child reviewer session directly via --session STILL classifies it as independent_subagent!
    child_db = tmp_path / "child-direct.db"
    cc = sqlite3.connect(str(child_db))
    cc.executescript(
        """
        CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        """
    )
    cc.execute("INSERT INTO session_v2 VALUES ('ses_PARENT000001', NULL, 'build', '{}', ?)", (head2_ms,))
    cc.execute(
        "INSERT INTO session_v2 VALUES ('ses_CHILDREV0002', 'ses_PARENT000001', 'reviewer', '{}', ?)",
        (head2_ms + 100,),
    )
    cc.execute(
        "INSERT INTO session_message VALUES ('m_cr1', 'ses_CHILDREV0002', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "reviewer",
                    "model": {"providerID": "github-copilot", "id": "claude-sonnet-5.5", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 1000, "output": 100, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": head2_ms + 150, "completed": head2_ms + 200},
                }
            ),
            head2_ms + 150,
        ),
    )
    cc.commit()
    cc.close()
    direct_child = collect_pr_provenance(
        repo=repo, base_ref="main", head_rev=head2, session_ids=["ses_CHILDREV0002"], db_path=child_db
    )
    assert direct_child["payload"]["current"]["internal_review"]["passes"][0]["independence"] == "independent_subagent"

    # 10. Un-watermarked coarse second-resolution prior cutoff with a turn inside (since_ms - 1000, since_ms]
    #     explicitly reports telemetry_status="partial" instead of claiming lossless auto_collected!
    sec_c = int(time.time()) - 20
    coarse_db = tmp_path / "coarse-ambig.db"
    c3 = sqlite3.connect(str(coarse_db))
    c3.executescript(
        """
        CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        """
    )
    c3.execute("INSERT INTO session_v2 VALUES ('ses_COARSE000001', NULL, 'build', '{}', ?)", (sec_c * 1000,))
    c3.execute(
        "INSERT INTO session_message VALUES ('m_c1', 'ses_COARSE000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "m1", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 1000, "output": 100, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": sec_c * 1000 + 100, "completed": sec_c * 1000 + 200},
                }
            ),
            sec_c * 1000 + 100,
        ),
    )
    c3.execute(
        "INSERT INTO session_message VALUES ('m_c2', 'ses_COARSE000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "m2", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 1000, "output": 100, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": (sec_c + 2) * 1000, "completed": (sec_c + 2) * 1000 + 100},
                }
            ),
            (sec_c + 2) * 1000,
        ),
    )
    c3.commit()
    c3.close()
    prior_coarse = copy.deepcopy(manual)
    prior_coarse["current"]["head_sha"] = "e" * 40
    prior_coarse["current"]["recorded_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(sec_c + 1))
    res_coarse = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        session_ids=["ses_COARSE000001"],
        db_path=coarse_db,
        prior_body=render_pr_provenance_markdown(prior_coarse),
    )
    assert res_coarse["payload"]["telemetry_status"] == "partial"
    assert res_coarse["payload"]["missing_reason"] == "telemetry_unavailable"

    # 11. Trailing failed attempt after success (A succeeded -> B failed) must NOT render as "fallback after B"!
    order_payload = copy.deepcopy(manual)
    order_payload["authorship_mode"] = "ai_assisted"
    order_payload["telemetry_status"] = "auto_collected"
    order_payload["current"]["development"] = [
        {
            "role": "primary_author",
            "actor_type": "ai",
            "configured": None,
            "attempts": [
                {"provider": "openai", "model": "model-a", "effort": "high", "outcome": "succeeded", "failure_category": None},
                {"provider": "azure", "model": "model-b", "effort": "high", "outcome": "failed", "failure_category": "quota"},
            ],
            "succeeded": [{"provider": "openai", "model": "model-a", "effort": "high"}],
        }
    ]
    md_order = render_pr_provenance_markdown(order_payload)
    assert "fallback after" not in md_order
    assert "failed attempts:" in md_order


def test_partial_roots_streaming_inflight_and_standalone_or_continued_reviews(tmp_path: Path):
    repo = tmp_path / "repo"
    _, _, head = _init_git_repo(repo)
    db_path = tmp_path / "multi.db"
    now_ms = int(time.time() * 1000)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        """
    )
    # 1. Dev root session + standalone reviewer root session (2 user turns => 2 distinct passes!).
    conn.execute("INSERT INTO session_v2 VALUES ('ses_DEV000000001', NULL, 'build', '{}', ?)", (now_ms,))
    conn.execute("INSERT INTO session_v2 VALUES ('ses_FREV00000002', NULL, 'reviewer', '{}', ?)", (now_ms + 100,))
    conn.execute("INSERT INTO session_v2 VALUES ('ses_STREAM000003', NULL, 'build', '{}', ?)", (now_ms + 200,))
    conn.execute(
        "INSERT INTO session_message VALUES ('m_d1', 'ses_DEV000000001', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 2000, "output": 500, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": now_ms, "completed": now_ms + 50},
                }
            ),
            now_ms,
        ),
    )
    # Pass 1 user turn + assistant turn in standalone reviewer session.
    conn.execute("INSERT INTO session_message VALUES ('u_r1', 'ses_FREV00000002', 'user', '{}', ?)", (now_ms + 110,))
    conn.execute(
        "INSERT INTO session_message VALUES ('m_r1', 'ses_FREV00000002', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "reviewer",
                    "model": {"providerID": "github-copilot", "id": "claude-sonnet-5.5", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 1000, "output": 300, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": now_ms + 120, "completed": now_ms + 130},
                }
            ),
            now_ms + 120,
        ),
    )
    # Pass 2 user turn + assistant turn in same continued reviewer session.
    conn.execute("INSERT INTO session_message VALUES ('u_r2', 'ses_FREV00000002', 'user', '{}', ?)", (now_ms + 150,))
    conn.execute(
        "INSERT INTO session_message VALUES ('m_r2', 'ses_FREV00000002', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "reviewer",
                    "model": {"providerID": "github-copilot", "id": "claude-sonnet-5.5", "variant": "high"},
                    "finish": "stop",
                    "tokens": {"input": 1000, "output": 300, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": now_ms + 160, "completed": now_ms + 170},
                }
            ),
            now_ms + 160,
        ),
    )
    # Streaming unfinished turn WITH nonzero output tokens must NOT count as succeeded!
    conn.execute(
        "INSERT INTO session_message VALUES ('m_s1', 'ses_STREAM000003', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"},
                    "tokens": {"input": 1000, "output": 500, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    "time": {"created": now_ms + 210},
                }
            ),
            now_ms + 210,
        ),
    )
    conn.commit()
    conn.close()

    # 1. Mixed present + missing root session MUST emit telemetry_status="partial".
    mixed = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        session_ids=["ses_DEV000000001", "ses_MISSING0000999"],
        db_path=db_path,
    )
    assert mixed["payload"]["telemetry_status"] == "partial"
    assert mixed["payload"]["missing_reason"] == "telemetry_unavailable"

    # 2. Explicitly supplied reviewer root session => independent_fresh_session + 2 segmented passes (bounded_2pass)!
    #    Combined with --self-reviewed => mode="mixed", 3 passes, and self-review has ZERO fabricated attempts!
    standalone_rev = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        session_ids=["ses_DEV000000001", "ses_FREV00000002"],
        db_path=db_path,
        self_reviewed=True,
    )
    ir = standalone_rev["payload"]["current"]["internal_review"]
    assert ir["mode"] == "mixed"
    assert ir["strategy"] == "bounded_2pass"
    assert len(ir["passes"]) == 3
    assert [p["independence"] for p in ir["passes"]] == [
        "independent_fresh_session",
        "independent_fresh_session",
        "self_same_session",
    ]
    assert ir["passes"][2]["attempts"] == [] and ir["passes"][2]["succeeded"] is None
    assert validate_pr_provenance_body(render_pr_provenance_markdown(standalone_rev["payload"]), expected_head_sha=head)["ok"]

    # 3. Streaming/in-flight-only session with nonzero tok_out => missing telemetry (NOT auto_collected with empty attempts!).
    stream_only = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        session_ids=["ses_STREAM000003"],
        db_path=db_path,
        self_reviewed=True,
    )
    assert stream_only["payload"]["telemetry_status"] == "missing"
    assert stream_only["payload"]["current"]["internal_review"]["mode"] == "self_review"
    assert len(stream_only["payload"]["current"]["internal_review"]["passes"]) == 1
    assert validate_pr_provenance_body(render_pr_provenance_markdown(stream_only["payload"]), expected_head_sha=head)["ok"]


def test_strict_prior_body_unhashable_enums_and_corrupt_sqlite(tmp_path: Path):
    repo = tmp_path / "repo"
    _, merge_base, head = _init_git_repo(repo)
    toolkit_bin = REPO_ROOT / "bin" / "toolkit"
    fake_home = tmp_path / "home"

    # 1. Malformed / duplicate / oversized --prior-body MUST raise ValueError (never silently reset history).
    for bad_prior in (
        "## Provenance\n<!-- pr-provenance:v1 {not-json} -->",
        "## Provenance\n<!-- pr-provenance:v1 {} -->\n<!-- pr-provenance:v1 {} -->",
        "## Provenance\n<!-- pr-provenance:v1 " + (" " * 33000) + "{} -->",
    ):
        with pytest.raises(ValueError, match="Invalid prior provenance"):
            collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, prior_body=bad_prior)

    # Plain prior body with NO provenance block cleanly starts with empty revisions.
    clean_prior = collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, prior_body="## Summary\nHello\n")
    assert clean_prior["payload"]["revisions"] == []

    # 2. Unhashable JSON arrays/objects in enum fields must return structured errors (zero TypeError) in API & CLI!
    bad_enum_payload = {
        "schema_version": 1,
        "trust": "author_claimed",
        "authorship_mode": ["ai_assisted"],
        "telemetry_status": {"bad": 1},
        "missing_reason": ["x"],
        "current": {
            "head_sha": head,
            "base_ref": "main",
            "merge_base_sha": merge_base,
            "observed_base_sha": None,
            "change_kind": ["initial"],
            "recorded_at": "2026-12-21T20:00:00Z",
            "development": [
                {"role": ["primary_author"], "actor_type": {"x": 1}, "configured": None, "attempts": [], "succeeded": []}
            ],
            "internal_review": {
                "mode": ["none"],
                "strategy": {"s": 1},
                "passes": [
                    {
                        "pass": 1,
                        "role": ["code_reviewer"],
                        "independence": {"i": 1},
                        "scope": ["full_diff"],
                        "head_sha": head,
                        "configured": None,
                        "attempts": [],
                        "succeeded": None,
                        "coverage": ["LGTM"],
                        "blocking_findings": None,
                    }
                ],
            },
            "coarse_tokens": None,
        },
        "revisions": [
            {
                "head_sha": "0" * 40,
                "merge_base_sha": merge_base,
                "change_kind": ["initial"],
                "recorded_at": "2026-12-21T19:00:00Z",
                "dev_succeeded": [{"role": ["primary_author"], "provider": "x", "model": "y", "effort": "low"}],
                "internal_review_mode": ["none"],
                "internal_review_succeeded": [
                    {
                        "role": ["code_reviewer"],
                        "independence": ["unknown"],
                        "provider": "x",
                        "model": "y",
                        "effort": "low",
                        "coverage": ["LGTM"],
                    }
                ],
                "coarse_tokens": None,
            }
        ],
    }
    bad_enum_body = f"## Provenance\n- HEAD `{head[:7]}`\n\n<!-- pr-provenance:v1\n{json.dumps(bad_enum_payload)}\n-->\n"
    vres = validate_pr_provenance_body(bad_enum_body)
    assert not vres["ok"]
    assert any("authorship_mode invalid" in e for e in vres["errors"])

    bad_enum_file = tmp_path / "bad-enum.md"
    bad_enum_file.write_text(bad_enum_body, encoding="utf-8")
    cli_val = subprocess.run(
        [sys.executable, str(toolkit_bin), "--home", str(fake_home), "provenance", "validate", "--body-file", str(bad_enum_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli_val.returncode == 1
    assert json.loads(cli_val.stdout)["ok"] is False

    # 3. Corrupt / incompatible SQLite DB must degrade cleanly without traceback in API & CLI!
    corrupt_db = tmp_path / "corrupt.db"
    corrupt_db.write_bytes(b"NOT A SQLITE DATABASE")
    incompat_db = tmp_path / "incompat.db"
    c2 = sqlite3.connect(str(incompat_db))
    c2.execute("CREATE TABLE unrelated (id TEXT)")
    c2.commit()
    c2.close()

    for bad_db in (corrupt_db, incompat_db):
        res_bad = collect_pr_provenance(repo=repo, base_ref="main", session_ids=["ses_ANY000000001"], db_path=bad_db)
        assert res_bad["payload"]["telemetry_status"] == "missing"
        assert res_bad["payload"]["missing_reason"] == "telemetry_unavailable"

        cli_bad = subprocess.run(
            [
                sys.executable,
                str(toolkit_bin),
                "--home",
                str(fake_home),
                "provenance",
                "collect",
                "--repo",
                str(repo),
                "--base",
                "main",
                "--session",
                "ses_ANY000000001",
                "--db",
                str(bad_db),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(cli_bad.stdout)["provenance"]["telemetry_status"] == "missing"


def test_external_client_declarations_upstream_format_and_canonical_markdown_refinements(tmp_path: Path):
    repo = tmp_path / "repo"
    _, merge_base, head1 = _init_git_repo(repo)
    fake_home = tmp_path / "home"
    toolkit_bin = REPO_ROOT / "bin" / "toolkit"

    # 1. Explicit --dev + --review-pass without opencode.db emits validated manual_declared provenance
    #    and omits Coarse tokens line when coarse_tokens is null.
    declared = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        dev_declarations=["openai/gpt-6.3-astra#high"],
        review_pass_declarations=[
            "code_reviewer:independent_subagent:full_diff:LGTM=openai/gpt-6.3-astra#high",
            "security_reviewer:independent_subagent:trust_boundary:LGTM=github-copilot/claude-opus-5.5#high",
        ],
    )
    payload = declared["payload"]
    assert payload["authorship_mode"] == "ai_assisted"
    assert payload["telemetry_status"] == "manual_declared"
    assert payload["missing_reason"] is None
    assert payload["current"]["coarse_tokens"] is None
    assert payload["current"]["development"][0]["role"] == "primary_author"
    assert payload["current"]["development"][0]["succeeded"] == [
        {"provider": "openai", "model": "gpt-6.3-astra", "effort": "high"}
    ]
    assert payload["current"]["internal_review"]["mode"] == "independent_subagent"
    assert payload["current"]["internal_review"]["strategy"] == "dual_code_and_security"

    md = render_pr_provenance_markdown(payload)
    assert "- **Coarse tokens:**" not in md
    assert validate_pr_provenance_body(
        md,
        expected_head_sha=head1,
        expected_base_ref="main",
        expected_merge_base_sha=merge_base,
    )["ok"]

    # 2. Profile B (--format upstream) emits compact ## Models used bullets with NO hidden JSON.
    upstream_md = render_upstream_models_markdown(payload)
    assert upstream_md == (
        "## Models used\n\n"
        "- **Development:** `openai/gpt-6.3-astra#high`\n"
        "- **Internal review:** `openai/gpt-6.3-astra#high` (code), `github-copilot/claude-opus-5.5#high` (security)\n"
    )
    assert "pr-provenance:v1" not in upstream_md
    assert "<!--" not in upstream_md

    # 3. With --missing-telemetry external_client + --dev, telemetry_status is 'partial' with missing_reason.
    partial_decl = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        missing_telemetry="external_client",
        dev_declarations=["docs_author=google/gemini-4-neon#high"],
        review_pass_declarations=["code_reviewer:::LGTM=openai/gpt-6.3-astra#high"],
    )
    assert partial_decl["payload"]["telemetry_status"] == "partial"
    assert partial_decl["payload"]["missing_reason"] == "external_client"
    assert partial_decl["payload"]["current"]["development"][0]["role"] == "docs_author"
    assert validate_pr_provenance_body(
        render_pr_provenance_markdown(partial_decl["payload"]),
        expected_head_sha=head1,
        expected_base_ref="main",
        expected_merge_base_sha=merge_base,
    )["ok"]

    # 4. Fix round with self_review surfaces latest prior independent review in visible markdown & upstream output.
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    (repo / "app.py").write_text("print('fixed')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "fix round"], check=True, env=env)
    head2 = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    fix_round = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        prior_body=md,
        dev_declarations=["openai/gpt-6.3-astra#high"],
        self_reviewed=True,
        review_coverage="COMPLETE",
        blocking_findings=0,
    )
    assert fix_round["payload"]["current"]["change_kind"] == "fix_round"
    assert fix_round["payload"]["current"]["development"][0]["role"] == "fix_round"
    assert fix_round["payload"]["current"]["internal_review"]["mode"] == "self_review"
    fix_md = render_pr_provenance_markdown(fix_round["payload"])
    assert "- **Coarse tokens:**" not in fix_md
    assert f"latest independent review @`{head1[:7]}`:" in fix_md
    assert "`code_reviewer` `openai/gpt-6.3-astra#high` (`LGTM`)" in fix_md
    assert "`security_reviewer` `github-copilot/claude-opus-5.5#high` (`LGTM`)" in fix_md
    assert validate_pr_provenance_body(
        fix_md,
        expected_head_sha=head2,
        expected_base_ref="main",
        expected_merge_base_sha=merge_base,
    )["ok"]

    fix_upstream = render_upstream_models_markdown(fix_round["payload"])
    assert "self-review (prior independent review: `openai/gpt-6.3-astra#high` (code), `github-copilot/claude-opus-5.5#high` (security))" in fix_upstream

    # 5. CLI end-to-end: --format upstream + --record-local persists full v1 payload to 0600 private ledger.
    cli_up = subprocess.run(
        [
            sys.executable,
            str(toolkit_bin),
            "--home",
            str(fake_home),
            "provenance",
            "collect",
            "--repo",
            str(repo),
            "--base",
            "main",
            "--format",
            "upstream",
            "--dev",
            "openai/gpt-6.3-astra#high",
            "--review-pass",
            "code_reviewer:independent_subagent:full_diff:LGTM=openai/gpt-6.3-astra#high",
            "--review-pass",
            "security_reviewer:independent_subagent:trust_boundary:LGTM=github-copilot/claude-opus-5.5#high",
            "--record-local",
            "--pr-ref",
            "upstream/repo#42",
            "--scope",
            "upstream_local",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert cli_up.stdout == (
        "## Models used\n\n"
        "- **Development:** `openai/gpt-6.3-astra#high`\n"
        "- **Internal review:** `openai/gpt-6.3-astra#high` (code), `github-copilot/claude-opus-5.5#high` (security)\n"
    )
    ledger = default_local_ledger_path(ToolkitPaths.from_env(fake_home))
    assert ledger.is_file()
    assert stat.S_IMODE(ledger.stat().st_mode) == 0o600
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 1
    assert rows[0]["pr_ref"] == "upstream/repo#42"
    assert rows[0]["scope"] == "upstream_local"
    assert rows[0]["provenance"]["telemetry_status"] == "manual_declared"

    # 6. Hybrid OpenCode DB + external --review-pass marks telemetry_status='partial' with missing_reason='external_client'.
    db_path = tmp_path / "opencode.db"
    _make_readonly_opencode_db(db_path)
    try:
        hybrid = collect_pr_provenance(
            repo=repo,
            base_ref="main",
            head_rev=head1,
            session_ids=["ses_ROOT00000001"],
            db_path=db_path,
            review_pass_declarations=["code_reviewer:independent_fresh_session:full_diff:LGTM=openai/gpt-6.3-astra#high"],
        )
    finally:
        os.chmod(db_path, 0o644)
    assert hybrid["payload"]["telemetry_status"] == "partial"
    assert hybrid["payload"]["missing_reason"] == "external_client"
    assert hybrid["payload"]["current"]["internal_review"]["mode"] == "mixed"
    assert len(hybrid["payload"]["current"]["internal_review"]["passes"]) == 2
    assert "- **Coarse tokens:**" in render_pr_provenance_markdown(hybrid["payload"])

    # 7. Fail-closed validation on malformed, privacy-violating, or conflicting CLI declarations.
    for bad_dev in (
        "",
        "   ",
        "not-a-model",
        "bad_role=openai/gpt-6.3-astra#high",
        "openai/gpt-6.3-astra#",
        "openai/" + "sk-" + "1234567890abcdefghijklmno#high",
        "SK-" + "1234567890abcdefghijklmno/gpt-6.3-astra#high",
        "openai/" + "ses_" + "01ABCDEF123456#high",
        "openai/gpt-6.3-astra#" + "SES_" + "01ABCDEF123456",
        "/home/" + "alice/model",
    ):
        with pytest.raises(ValueError):
            collect_pr_provenance(repo=repo, base_ref="main", dev_declarations=[bad_dev])

    for bad_rev in (
        "",
        "   ",
        "code_reviewer",
        "bad_role=openai/gpt-6.3-astra#high",
        "code_reviewer:bad_indep=openai/gpt-6.3-astra#high",
        "code_reviewer:independent_subagent=human",
        "human:independent_subagent=openai/gpt-6.3-astra#high",
        "human:independent_human=openai/gpt-6.3-astra#high",
        "self_review:independent_subagent=openai/gpt-6.3-astra#high",
        "code_reviewer=not-a-model",
    ):
        with pytest.raises(ValueError):
            collect_pr_provenance(repo=repo, base_ref="main", review_pass_declarations=[bad_rev])

    # Conflicting flag combinations must fail closed rather than silently stripping passes or misclassifying authorship.
    with pytest.raises(ValueError, match="--review-mode none cannot be combined"):
        collect_pr_provenance(
            repo=repo,
            base_ref="main",
            dev_declarations=["human"],
            review_pass_declarations=["code_reviewer=openai/gpt-6.3-astra#high"],
            review_mode="none",
        )
    with pytest.raises(ValueError, match="--review-mode none cannot be combined"):
        collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, self_reviewed=True, review_mode="none")
    with pytest.raises(ValueError, match="conflicts with --review-pass independence"):
        collect_pr_provenance(
            repo=repo,
            base_ref="main",
            dev_declarations=["openai/gpt-6.3-astra#high"],
            review_pass_declarations=["code_reviewer:independent_subagent=openai/gpt-6.3-astra#high"],
            review_mode="self_review",
        )
    with pytest.raises(ValueError, match="--manual-only cannot be combined with --dev"):
        collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, dev_declarations=[""])
    with pytest.raises(ValueError, match="--manual-only cannot be combined with --dev"):
        collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, dev_declarations=["openai/gpt-6.3-astra#high"])
    with pytest.raises(ValueError, match="--manual-only cannot be combined with --missing-telemetry"):
        collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, missing_telemetry="external_client")
    with pytest.raises(ValueError, match="--manual-only cannot be combined with --session"):
        collect_pr_provenance(repo=repo, base_ref="main", manual_only=True, session_ids=["ses_ROOT00000001"])
    with pytest.raises(ValueError, match="--missing-telemetry cannot be combined with --session"):
        collect_pr_provenance(
            repo=repo, base_ref="main", missing_telemetry="external_client", session_ids=["ses_ROOT00000001"]
        )
    with pytest.raises(ValueError, match="--manual-only cannot declare AI"):
        collect_pr_provenance(
            repo=repo,
            base_ref="main",
            manual_only=True,
            review_pass_declarations=["code_reviewer=openai/gpt-6.3-astra#high"],
        )

    # 8. Upstream disclosure preserves earlier-revision AI development models when HEAD is a human fix-round with AI review,
    #    and labels non-succeeded AI passes explicitly instead of a bare role name.
    human_fix_ai_rev = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        prior_body=md,
        dev_declarations=["human_manual=human"],
        review_pass_declarations=["code_reviewer:independent_subagent:full_diff:LGTM=openai/gpt-6.3-astra#high"],
    )
    assert human_fix_ai_rev["payload"]["authorship_mode"] == "ai_assisted"
    human_fix_up = render_upstream_models_markdown(human_fix_ai_rev["payload"])
    assert f"human at HEAD `{head2[:7]}` (earlier revisions: `openai/gpt-6.3-astra#high`)" in human_fix_up

    no_model_rev = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        dev_declarations=["openai/gpt-6.3-astra#high"],
        review_pass_declarations=["code_reviewer:independent_subagent:full_diff:INCOMPLETE=none"],
    )
    assert "`none` (code)" in render_upstream_models_markdown(no_model_rev["payload"])

    # 9. Review follow-up regressions:
    #    (a) human=none is rejected instead of being indistinguishable from human=human.
    with pytest.raises(ValueError, match="must use '=human', not '=none'"):
        collect_pr_provenance(
            repo=repo,
            base_ref="main",
            manual_only=True,
            review_pass_declarations=["human=none"],
        )

    #    (b) --missing-telemetry + --dev without --review-pass keeps internal_review as 'unknown' (not 'none').
    partial_dev_only = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        missing_telemetry="external_client",
        dev_declarations=["openai/gpt-6.3-astra#high"],
    )
    assert partial_dev_only["payload"]["telemetry_status"] == "partial"
    assert partial_dev_only["payload"]["current"]["internal_review"]["mode"] == "unknown"
    assert "- **Internal review:** unknown\n" in render_upstream_models_markdown(partial_dev_only["payload"])

    #    (c) --manual-only --self-reviewed + --review-pass self_review=none does not duplicate self-review passes.
    dedup_self = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        manual_only=True,
        self_reviewed=True,
        review_pass_declarations=["self_review=none"],
    )
    assert len(dedup_self["payload"]["current"]["internal_review"]["passes"]) == 1

    #    (d) Prior independent human review is archived and surfaced on a later self-reviewed fix round
    #        (instead of being dropped or falling back to an older AI review), and pure human-reviewed
    #        history does not falsely claim earlier AI use.
    human_rev_r1 = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head1,
        manual_only=True,
        review_pass_declarations=["human:independent_human:full_diff:LGTM=human"],
    )
    human_rev_r1_md = render_pr_provenance_markdown(human_rev_r1["payload"])
    human_rev_r2 = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        prior_body=human_rev_r1_md,
        manual_only=True,
        self_reviewed=True,
        review_coverage="COMPLETE",
    )
    assert human_rev_r2["payload"]["revisions"][0]["internal_review_mode"] == "independent_human_local"
    assert human_rev_r2["payload"]["revisions"][0]["internal_review_succeeded"][0]["independence"] == "independent_human"
    human_rev_r2_md = render_pr_provenance_markdown(human_rev_r2["payload"])
    assert f"latest independent review @`{head1[:7]}`: `human` `human` (`LGTM`)" in human_rev_r2_md
    assert validate_pr_provenance_body(
        human_rev_r2_md, expected_head_sha=head2, expected_base_ref="main", expected_merge_base_sha=merge_base
    )["ok"]
    human_rev_r2_up = render_upstream_models_markdown(human_rev_r2["payload"])
    assert "- **Development:** manual only (no AI models)\n" in human_rev_r2_up
    assert "- **Internal review:** self-review (prior independent review: human)\n" in human_rev_r2_up
    assert "no AI models used" in render_plain_disclosure(human_rev_r2["payload"])

    #    (e) Manual-only fix round after an AI-developed revision preserves prior dev model identifiers in upstream output.
    manual_fix_after_ai = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        prior_body=md,
        manual_only=True,
    )
    manual_fix_up = render_upstream_models_markdown(manual_fix_after_ai["payload"])
    assert f"- **Development:** manual only at HEAD `{head2[:7]}` (earlier revisions: `openai/gpt-6.3-astra#high`)\n" in manual_fix_up

    #    (f) Malformed --review-pass without '=' containing a secret/path fails with sanitized privacy error (never echoes secret).
    secret_no_eq = "sk-" + "1234567890abcdefghijklmno"
    with pytest.raises(ValueError, match="secret-like token") as exc_secret:
        collect_pr_provenance(repo=repo, base_ref="main", review_pass_declarations=[secret_no_eq])
    assert secret_no_eq not in str(exc_secret.value)

    path_no_eq = "/home/" + "alice/private"
    with pytest.raises(ValueError, match="local filesystem path") as exc_path:
        collect_pr_provenance(repo=repo, base_ref="main", review_pass_declarations=[path_no_eq])
    assert path_no_eq not in str(exc_path.value)

    #    (g) Human-only mixed reviews (self_review + independent_human) fail closed consistently for both
    #        --manual-only and --dev human instead of producing schema-invalid manual_only/mixed or misclassifying as ai_assisted.
    with pytest.raises(ValueError, match="do not support internal_review mode 'mixed'"):
        collect_pr_provenance(
            repo=repo,
            base_ref="main",
            manual_only=True,
            self_reviewed=True,
            review_pass_declarations=["human=human"],
        )
    with pytest.raises(ValueError, match="do not support internal_review mode 'mixed'"):
        collect_pr_provenance(
            repo=repo,
            base_ref="main",
            dev_declarations=["human_manual=human"],
            self_reviewed=True,
            review_pass_declarations=["human=human"],
        )

    #    (h) DB-backed --session flow deduplicates --self-reviewed when --review-pass self_review=none is also given.
    try:
        os.chmod(db_path, 0o444)
        sess_dedup = collect_pr_provenance(
            repo=repo,
            base_ref="main",
            head_rev=head1,
            session_ids=["ses_ROOT00000001"],
            db_path=db_path,
            review_pass_declarations=["self_review=none"],
            self_reviewed=True,
        )
    finally:
        os.chmod(db_path, 0o644)
    self_passes = [p for p in sess_dedup["payload"]["current"]["internal_review"]["passes"] if p["independence"] == "self_same_session"]
    assert len(self_passes) == 1

    #    (i) AI-reviewed revision followed by --manual-only --review-pass human=human preserves archived AI review
    #        model tokens in upstream output alongside the current human review.
    ai_rev_only_r1 = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head1,
        dev_declarations=["human_manual=human"],
        review_pass_declarations=["security_reviewer:independent_subagent:trust_boundary:LGTM=github-copilot/claude-opus-5.5#high"],
    )
    human_after_ai_rev = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        prior_body=render_pr_provenance_markdown(ai_rev_only_r1["payload"]),
        manual_only=True,
        review_pass_declarations=["human=human"],
    )
    human_after_ai_rev_up = render_upstream_models_markdown(human_after_ai_rev["payload"])
    assert f"- **Development:** manual only at HEAD `{head2[:7]}` (earlier revisions used AI review)\n" in human_after_ai_rev_up
    assert "- **Internal review:** human (earlier revisions: `github-copilot/claude-opus-5.5#high` (security))\n" in human_after_ai_rev_up

    #    (j) Archived AI self-review followed by a revision with no review MUST NOT be labeled
    #        as a "prior independent review" in upstream output.
    ai_self_r1 = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head1,
        dev_declarations=["openai/gpt-6.3-astra#high"],
        review_pass_declarations=["self_review:self_same_session:full_diff:COMPLETE=openai/gpt-6.3-astra#high"],
    )
    no_rev_after_self = collect_pr_provenance(
        repo=repo,
        base_ref="main",
        head_rev=head2,
        prior_body=render_pr_provenance_markdown(ai_self_r1["payload"]),
        dev_declarations=["openai/gpt-6.3-astra#high"],
    )
    no_rev_up = render_upstream_models_markdown(no_rev_after_self["payload"])
    assert "prior independent review" not in no_rev_up
    assert "- **Internal review:** none (earlier revisions: `openai/gpt-6.3-astra#high` (self-review))\n" in no_rev_up

