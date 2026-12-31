"""Offline deterministic tests for bin/toolkit installer, render, attach/detach, doctor, telemetry & rollback."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import subprocess
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

import sys

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lib.toolkit.config_merge import redact_value, strip_jsonc  # noqa: E402
from lib.toolkit.doctor import run_doctor  # noqa: E402
from lib.toolkit.qualifications import QUALIFICATION_STATES  # noqa: E402
from lib.toolkit.installer import (  # noqa: E402
    ToolkitPaths,
    attach_profile,
    clear_agent_model,
    detach_profile,
    install_toolkit,
    list_agent_models,
    render_opencode_config,
    rollback_toolkit,
    set_agent_model,
    uninstall_toolkit,
)
from lib.toolkit.telemetry import export_readonly_telemetry  # noqa: E402


def _make_source_git_repo(dst: Path) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    for item in ("global", "agents", "commands", "skills", "configs", "manifests", "prompts"):
        src = REPO_ROOT / item
        if src.exists():
            subprocess.run(["cp", "-a", str(src), str(dst / item)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dst, check=True)
    subprocess.run(["git", "config", "user.email", "ci@local"], cwd=dst, check=True)
    subprocess.run(["git", "config", "user.name", "CI"], cwd=dst, check=True)
    subprocess.run(["git", "add", "-A"], cwd=dst, check=True)
    subprocess.run(["git", "commit", "-qm", "v0.1.0"], cwd=dst, check=True)
    subprocess.run(["git", "tag", "v0.1.0"], cwd=dst, check=True)
    return dst


def test_immutable_install_branch_isolation_and_rollback(tmp_path: Path):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)

    # Pre-existing unrelated files + original symlink + custom config
    paths.opencode_config_dir.mkdir(parents=True)
    (paths.opencode_config_dir / "service-prod.json").write_text('{"port":9999}\n', encoding="utf-8")
    (paths.opencode_config_dir / "opencode.json").write_text('{"legacy": true}\n', encoding="utf-8")
    orig_target = tmp_path / "orig-agents.md"
    orig_target.write_text("# Original Agents\n", encoding="utf-8")
    os.symlink(str(orig_target), str(paths.opencode_config_dir / "AGENTS.md"))

    # Machine-local overlay
    paths.toolkit_config_dir.mkdir(parents=True)
    paths.machine_overlay_file.write_text(
        '// local overlay\n{"agents": {"reviewer": {"model": "provider/cross-family#high"}}, "mcp": {"servers": {"ctx": {"url": "https://user:secret@example.com"}}}}\n',
        encoding="utf-8",
    )
    os.chmod(paths.machine_overlay_file, 0o600)

    # Install from immutable git archive
    res = install_toolkit(src_repo, paths, ref="v0.1.0")
    rel_dir = Path(res["release_dir"])
    assert not (rel_dir / ".git").exists()
    assert (rel_dir.stat().st_mode & 0o222) == 0, "Release dir must be read-only"

    # Rendered opencode.json must be 0600, keep base provider-agnostic, and merge overlay cleanly
    cfg_path = paths.opencode_config_dir / "opencode.json"
    assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600
    rendered = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "model" not in rendered
    assert rendered["agents"]["explore"]["disabled"] is True
    assert rendered["agents"]["reviewer"]["model"] == "provider/cross-family#high"
    assert "ctx" in rendered["mcp"]["servers"]

    # Redaction strips URL creds
    redacted = redact_value(rendered)
    assert "secret" not in json.dumps(redacted)

    # Switching source checkout branch and modifying files MUST NOT affect live installed files
    subprocess.run(["git", "checkout", "-qb", "wip-mutated"], cwd=src_repo, check=True)
    (src_repo / "global" / "AGENTS.md").write_text("# MUTATED WIP\n", encoding="utf-8")
    assert "MUTATED WIP" not in (paths.opencode_config_dir / "AGENTS.md").read_text(encoding="utf-8")

    # Doctor passes on clean install
    doc = run_doctor(paths, check_opencode_cli=False)
    assert doc["ok"], doc["issues"]
    assert "execute-end-to-end" in doc["info"]["effective_skills"]
    assert "lead-end-to-end" in doc["info"]["effective_skills"]
    lead = paths.opencode_config_dir / "skills/lead-end-to-end"
    assert lead.is_symlink() and lead.resolve(strict=True) == rel_dir / "skills/core/lead-end-to-end"
    assert (lead / "SKILL.md").read_bytes() == (REPO_ROOT / "skills/core/lead-end-to-end/SKILL.md").read_bytes()
    assert (lead / "scripts/check_programme_board.py").is_file()
    assert (lead / "references/child-dispatch-template.md").is_file()
    assert not (lead / "candidate.md").exists()
    assert (rel_dir / "prompts/master-lead-prompt.md").is_file()

    # Drift detection blocks silent overwrite on render without --force
    cfg_path.write_text('{"manual_drift": true}\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="local drift"):
        render_opencode_config(paths)
    doc_drift = run_doctor(paths, check_opencode_cli=False)
    assert not doc_drift["ok"]

    # Rollback restores original symlink target faithfully & preserves unrelated service-prod.json
    rb = rollback_toolkit(paths, res["backup_id"])
    assert rb["rolled_back_to"] == res["backup_id"]
    assert not lead.is_symlink() and not lead.exists()
    assert (paths.opencode_config_dir / "AGENTS.md").is_symlink()
    assert os.readlink(paths.opencode_config_dir / "AGENTS.md") == str(orig_target)
    assert json.loads(cfg_path.read_text(encoding="utf-8")) == {"legacy": True}
    assert (paths.opencode_config_dir / "service-prod.json").is_file()


def test_per_repo_attach_detach_collision_and_isolation(tmp_path: Path):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    install_toolkit(src_repo, paths, ref="v0.1.0")

    # Science repo + unrelated repo
    sci_repo = tmp_path / "sci-repo"
    sci_repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=sci_repo, check=True)
    other_repo = tmp_path / "other-repo"
    other_repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other_repo, check=True)

    # Attach science profile strictly to sci_repo
    att = attach_profile(paths, sci_repo, "science")
    assert ".opencode/skills/sciencejournal-safety" in att["attached"]

    # Doctor confirms science skills exist in sci_repo and ZERO domain skills leak into other_repo
    d_sci = run_doctor(paths, repo=sci_repo, check_opencode_cli=False)
    assert d_sci["ok"], d_sci["issues"]
    assert "sciencejournal-safety" in d_sci["info"]["effective_skills"]

    d_other = run_doctor(paths, repo=other_repo, check_opencode_cli=False)
    assert d_other["ok"], d_other["issues"]
    assert "sciencejournal-safety" not in d_other["info"]["effective_skills"]
    assert "openchamber-extension" not in d_other["info"]["effective_skills"]

    # Reject collision with git-tracked file
    ext_repo = tmp_path / "ext-repo"
    (ext_repo / ".opencode" / "skills" / "openchamber-extension").mkdir(parents=True)
    (ext_repo / ".opencode" / "skills" / "openchamber-extension" / "SKILL.md").write_text("tracked\n")
    subprocess.run(["git", "init", "-q"], cwd=ext_repo, check=True)
    subprocess.run(["git", "config", "user.email", "ci@local"], cwd=ext_repo, check=True)
    subprocess.run(["git", "config", "user.name", "CI"], cwd=ext_repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=ext_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "tracked skill"], cwd=ext_repo, check=True)
    with pytest.raises(RuntimeError, match="git-tracked"):
        attach_profile(paths, ext_repo, "extensions")

    # Reject collision with unowned untracked file
    unowned_repo = tmp_path / "unowned-repo"
    (unowned_repo / ".opencode" / "skills" / "openchamber-extension").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="unowned"):
        attach_profile(paths, unowned_repo, "extensions")

    # Detach removes journaled links & cleans .git/info/exclude
    det = detach_profile(paths, sci_repo, profile="science")
    assert ".opencode/skills/sciencejournal-safety" in det["removed"]
    assert not (sci_repo / ".opencode/skills/sciencejournal-safety").exists()
    excl = (sci_repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert "agent-toolkit managed" not in excl

    # Uninstall leaves unrelated files intact
    (paths.opencode_config_dir / "custom-user-note.txt").write_text("keep me\n")
    un = uninstall_toolkit(paths)
    assert "AGENTS.md" in un["removed_links"]
    assert (paths.opencode_config_dir / "custom-user-note.txt").is_file()


def test_readonly_telemetry_never_writes_or_leaks_credentials(tmp_path: Path):
    db_path = tmp_path / "opencode.db"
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
    synth_tok = "gho_" + "SYNTHETICTESTTOKEN000000"
    conn.execute("INSERT INTO credential VALUES ('c1', ?)", (synth_tok,))
    conn.execute("INSERT INTO session_v2 VALUES ('s1', NULL, 'build', '{}', ?)", (now_ms,))
    conn.execute(
        "INSERT INTO session_message VALUES ('m1', 's1', 'user', '{\"text\":\"PRIVATE USER PROMPT\"}', ?)",
        (now_ms,),
    )
    conn.execute(
        "INSERT INTO session_message VALUES ('m2', 's1', 'assistant', ?, ?)",
        (
            json.dumps(
                {
                    "agent": "build",
                    "model": {"providerID": "github-copilot", "id": "gpt-6.2-sol", "variant": "high"},
                    "tokens": {"input": 100, "output": 50, "cache": {"read": 900, "write": 0}},
                }
            ),
            now_ms,
        ),
    )
    old_session_ms = now_ms - 10 * 86400 * 1000
    conn.execute("INSERT INTO session_v2 VALUES ('s_old', NULL, 'build', '{}', ?)", (old_session_ms,))
    conn.execute(
        "INSERT INTO session_part VALUES ('m2', 's1', 'tool', ?, ?)",
        (
            json.dumps(
                {
                    "name": "execute",
                    "state": {
                        "status": "completed",
                        "input": {"code": "const secret = 'PRIVATE_CODE_PAYLOAD'; await tools.context7['query-docs']();"},
                        "metadata": {
                            "toolCalls": [
                                {
                                    "tool": "context7.resolve-library-id",
                                    "status": "completed",
                                    "input": {"libraryName": "PRIVATE_INTERNAL_LIB"},
                                },
                                {
                                    "tool": "context7.query-docs",
                                    "status": "error",
                                    "input": {"query": "SECRET_QUERY_TEXT"},
                                },
                                {
                                    "tool": "acme_internal_mcp.query_payroll",
                                    "status": "error",
                                },
                                {
                                    "tool": "bad tool name with spaces / secret",
                                    "status": "completed",
                                },
                                {
                                    "tool": "path/like/secret-file",
                                    "status": "completed",
                                },
                            ]
                        },
                    },
                }
            ),
            now_ms,
        ),
    )
    conn.execute(
        "INSERT INTO session_part VALUES ('m2', 's1', 'tool', ?, ?)",
        (
            json.dumps(
                {
                    "name": "webfetch",
                    "state": {
                        "status": "error",
                        "input": {"url": "https://private.internal/secret-path"},
                        "error": {"message": "SENSITIVE_ERROR_BODY"},
                    },
                }
            ),
            now_ms,
        ),
    )
    conn.execute(
        "INSERT INTO session_part VALUES ('m2', 's1', 'tool', ?, ?)",
        (
            json.dumps(
                {
                    "name": "private_corp_tool",
                    "state": {"status": "error"},
                }
            ),
            now_ms,
        ),
    )
    # Recent tool activity inside a 10-day-old session MUST still be counted in a 7-day window!
    conn.execute(
        "INSERT INTO session_part VALUES ('m_old', 's_old', 'tool', ?, ?)",
        (
            json.dumps(
                {
                    "name": "execute",
                    "state": {
                        "status": "completed",
                        "metadata": {
                            "toolCalls": [
                                {"tool": "context7.resolve-library-id", "status": "error"},
                            ]
                        },
                    },
                }
            ),
            now_ms,
        ),
    )
    conn.execute(
        "INSERT INTO session_part VALUES ('m_old', 's_old', 'tool', ?, ?)",
        (
            json.dumps({"name": "shell", "state": {"status": "error"}}),
            now_ms,
        ),
    )
    # Non-object valid JSON rows (null, [], scalar) in session_part and session_message must be skipped cleanly
    conn.execute("INSERT INTO session_message VALUES ('m_null', 's1', 'assistant', 'null', ?)", (now_ms,))
    conn.execute("INSERT INTO session_message VALUES ('m_arr', 's1', 'assistant', '[]', ?)", (now_ms,))
    conn.execute("INSERT INTO session_part VALUES ('m2', 's1', 'tool', 'null', ?)", (now_ms,))
    conn.execute("INSERT INTO session_part VALUES ('m2', 's1', 'tool', '[]', ?)", (now_ms,))
    conn.execute("INSERT INTO session_part VALUES ('m_old', 's_old', 'tool', '\"just-a-string\"', ?)", (now_ms,))
    conn.commit()
    conn.close()

    # Make DB and parent dir strictly read-only to prove zero write attempts (no wal_checkpoint!)
    os.chmod(db_path, 0o444)
    try:
        out = export_readonly_telemetry(db_path, days=7)
        assert out["present"] is True
        assert out["schema_version"] == 2
        assert out["totals"]["root_sessions"] == 1
        assert out["totals"]["assistant_steps"] == 1
        assert out["totals"]["cache_hit_rate"] == 0.9
        # Direct tool_calls and tool_errors align on both part-timestamp window and key set
        assert list(out["tool_calls"].keys()) == list(out["tool_errors"].keys())
        assert out["tool_calls"] == {"execute": 2, "other": 1, "shell": 1, "webfetch": 1}
        assert out["tool_errors"] == {"execute": 0, "other": 1, "shell": 1, "webfetch": 1}
        assert out["tool_omitted"] == {"calls": 0, "errors": 0}
        cm = out["codemode"]
        assert cm["execute_parts_total"] == 2
        assert cm["execute_parts_with_metadata"] == 2
        assert cm["execute_parts_with_calls"] == 2
        # calls and errors MUST share the exact same displayed key set
        assert list(cm["calls"].keys()) == list(cm["errors"].keys())
        assert cm["calls"]["context7.resolve-library-id"] == 2
        assert cm["errors"]["context7.resolve-library-id"] == 1
        assert cm["calls"]["context7.query-docs"] == 1
        assert cm["errors"]["context7.query-docs"] == 1
        assert cm["calls"]["other"] == 3
        assert cm["errors"]["other"] == 1
        assert cm["omitted"] == {"calls": 0, "errors": 0}
        assert cm["by_namespace"]["context7"] == {"calls": 3, "errors": 2}
        assert cm["by_namespace"]["other"] == {"calls": 3, "errors": 1}
        # Only check redacted new counters + full export for private aliases/payloads
        raw_new = json.dumps({"tool_errors": out["tool_errors"], "codemode": out["codemode"], "totals": out["totals"]})
        assert "acme_internal_mcp" not in raw_new
        assert "query_payroll" not in raw_new
        assert "private_corp_tool" not in raw_new
        raw = json.dumps(out)
        assert synth_tok not in raw
        assert "PRIVATE USER PROMPT" not in raw
        assert "PRIVATE_CODE_PAYLOAD" not in raw
        assert "PRIVATE_INTERNAL_LIB" not in raw
        assert "SECRET_QUERY_TEXT" not in raw
        assert "SENSITIVE_ERROR_BODY" not in raw
        assert "private.internal" not in raw
        assert "secret-file" not in raw
        assert "acme_internal_mcp" not in raw
        assert "query_payroll" not in raw
        assert "private_corp_tool" not in raw
    finally:
        os.chmod(db_path, 0o644)


def test_readonly_telemetry_aligns_codemode_calls_errors_and_omitted(tmp_path: Path):
    from lib.toolkit.telemetry import APPROVED_PUBLIC_CODEMODE_TOOLS

    db_path = tmp_path / "opencode-trunc.db"
    conn = sqlite3.connect(str(db_path))
    now_ms = int(time.time() * 1000)
    conn.executescript(
        """
        CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        CREATE TABLE session_part (message_id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER);
        """
    )
    conn.execute("INSERT INTO session_v2 VALUES ('s1', NULL, 'build', '{}', ?)", (now_ms,))
    tools_sorted = sorted(APPROVED_PUBLIC_CODEMODE_TOOLS)
    assert len(tools_sorted) >= 35
    calls_payload = []
    # First 30 tools get 2 completed calls each; tools 30..34 get 1 call (last two with errors)
    for idx, tid in enumerate(tools_sorted[:35]):
        if idx < 30:
            calls_payload.append({"tool": tid, "status": "completed"})
            calls_payload.append({"tool": tid, "status": "completed"})
        else:
            calls_payload.append({"tool": tid, "status": "error" if idx >= 33 else "completed"})
    conn.execute(
        "INSERT INTO session_part VALUES ('m1', 's1', 'tool', ?, ?)",
        (json.dumps({"name": "execute", "state": {"status": "completed", "metadata": {"toolCalls": calls_payload}}}), now_ms),
    )
    conn.commit()
    conn.close()

    out = export_readonly_telemetry(db_path, days=30)
    cm = out["codemode"]
    assert len(cm["calls"]) == 30
    assert list(cm["calls"].keys()) == list(cm["errors"].keys())
    assert cm["omitted"] == {"calls": 5, "errors": 2}


def test_strip_jsonc_preserves_commas_inside_strings():
    raw = '// comment\n{"a": "keep,]and,}", "b": ["x,]", "y,}",], /* block */ }\n'
    parsed = json.loads(strip_jsonc(raw))
    assert parsed == {"a": "keep,]and,}", "b": ["x,]", "y,}"]}


def test_preflight_refuses_drift_without_mutating_current_and_corrupt_backup_blocked(tmp_path: Path):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    paths.opencode_config_dir.mkdir(parents=True)
    (paths.opencode_config_dir / "opencode.json").write_text('{"initial": true}\n', encoding="utf-8")
    res1 = install_toolkit(src_repo, paths, ref="v0.1.0")
    first_release = paths.current_link.resolve()

    # Commit v0.2.0 in source repo
    (src_repo / "global" / "AGENTS.md").write_text("# v0.2.0\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=src_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "v0.2.0"], cwd=src_repo, check=True)
    subprocess.run(["git", "tag", "v0.2.0"], cwd=src_repo, check=True)

    # Introduce manual drift into live opencode.json -> install of v0.2.0 MUST fail BEFORE mutating current!
    cfg_path = paths.opencode_config_dir / "opencode.json"
    cfg_path.write_text('{"drifted": true}\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="local drift"):
        install_toolkit(src_repo, paths, ref="v0.2.0")
    assert paths.current_link.resolve() == first_release, "current must not advance on preflight drift failure"

    # Corrupt a backed-up file and verify rollback aborts BEFORE deleting live install
    broot = paths.backups_dir / res1["backup_id"]
    bfile = broot / "files" / "opencode.json"
    bfile.write_text("CORRUPTED", encoding="utf-8")
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        rollback_toolkit(paths, res1["backup_id"])
    assert cfg_path.is_file() and json.loads(cfg_path.read_text()) == {"drifted": True}


def test_attach_and_detach_reject_symlinked_parent_escape(tmp_path: Path):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    install_toolkit(src_repo, paths, ref="v0.1.0")

    shared = tmp_path / "shared-skills"
    shared.mkdir()
    tricky_repo = tmp_path / "tricky-repo"
    (tricky_repo / ".opencode").mkdir(parents=True)
    os.symlink(str(shared), str(tricky_repo / ".opencode" / "skills"))
    with pytest.raises(RuntimeError, match="symlinked parent"):
        attach_profile(paths, tricky_repo, "science")
    assert list(shared.iterdir()) == []

    # Also verify detach refuses if a previously attached repo's parent dir is later replaced with a symlink
    clean_repo = tmp_path / "clean-repo"
    clean_repo.mkdir()
    attach_profile(paths, clean_repo, "science")
    shutil.rmtree(clean_repo / ".opencode" / "skills")
    os.symlink(str(shared), str(clean_repo / ".opencode" / "skills"))
    with pytest.raises(RuntimeError, match="symlinked parent"):
        detach_profile(paths, clean_repo, profile="science")


def test_install_rolls_back_on_state_write_failure_and_rollback_validates_dir_trees(tmp_path: Path, monkeypatch):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    # Create an existing directory under ~/.config/opencode/skills/agent-maintainer so backup snapshots a dir tree
    pre_skill = paths.opencode_config_dir / "skills" / "agent-maintainer"
    pre_skill.mkdir(parents=True)
    (pre_skill / "SKILL.md").write_text("original-skill\n", encoding="utf-8")

    res1 = install_toolkit(src_repo, paths, ref="v0.1.0")
    first_release = paths.current_link.resolve()

    # Corrupt nested file inside the backed-up directory -> rollback must abort BEFORE touching live install!
    bfile = paths.backups_dir / res1["backup_id"] / "files" / "skills" / "agent-maintainer" / "SKILL.md"
    bfile.write_text("TAMPERED\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="directory file tree mismatch"):
        rollback_toolkit(paths, res1["backup_id"])
    assert paths.current_link.resolve() == first_release

    # Commit v0.2.0 and inject failure on final state_file write -> must roll back current & opencode.json!
    (src_repo / "global" / "AGENTS.md").write_text("# v0.2.0\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=src_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "v0.2.0"], cwd=src_repo, check=True)
    subprocess.run(["git", "tag", "v0.2.0"], cwd=src_repo, check=True)

    import lib.toolkit.installer as inst_mod
    real_save = inst_mod._save_json_private

    def failing_save(path: Path, data: dict):
        if path == paths.state_file:
            raise OSError("simulated disk full during state publication")
        return real_save(path, data)

    monkeypatch.setattr(inst_mod, "_save_json_private", failing_save)
    with pytest.raises(OSError, match="simulated disk full"):
        install_toolkit(src_repo, paths, ref="v0.2.0")
    assert paths.current_link.resolve() == first_release
    assert json.loads(paths.state_file.read_text(encoding="utf-8"))["release_id"] == res1["release_id"]


def test_cli_attach_supports_all_profiles_and_rejects_traversal(tmp_path: Path):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    install_toolkit(src_repo, paths, ref="v0.1.0")

    cli = REPO_ROOT / "bin" / "toolkit"
    vec_repo = tmp_path / "vec-repo"
    vec_repo.mkdir()
    p_vec = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "attach", "--profile", "vector", str(vec_repo)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert ".opencode/skills/clean-vector-svg" in json.loads(p_vec.stdout)["attached"]

    bl_repo = tmp_path / "bl-repo"
    bl_repo.mkdir()
    p_bl = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "attach", "--profile", "blender", str(bl_repo)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert ".opencode/skills/blender-modeling" in json.loads(p_bl.stdout)["attached"]

    ui_repo = tmp_path / "ui-repo"
    ui_repo.mkdir()
    ui = ui_repo / ".opencode/skills/ui-clarity"
    assert not (paths.opencode_config_dir / "skills/ui-clarity").exists()
    result = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "attach", "--profile", "ui", str(ui_repo)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["attached"] == [".opencode/skills/ui-clarity"]
    assert ui.is_symlink()
    assert (ui / "SKILL.md").read_bytes() == (REPO_ROOT / "skills/profiles/ui/ui-clarity/SKILL.md").read_bytes()
    assert not (paths.opencode_config_dir / "skills/ui-clarity").exists()
    assert not (vec_repo / ".opencode/skills/ui-clarity").exists()
    detach_profile(paths, ui_repo, profile="ui")
    assert not ui.is_symlink()

    for bad_profile in ("nonexistent", "../core", "a/b"):
        bad = subprocess.run(
            [sys.executable, str(cli), "--home", str(fake_home), "attach", "--profile", bad_profile, str(bl_repo)],
            capture_output=True,
            text=True,
        )
        assert bad.returncode == 2
        assert "Unknown skill profile" in bad.stderr


def test_install_dry_run_preflights_overlay_drift_and_shadowing_warnings(tmp_path: Path):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    # Dry-run previews the working tree; real Git installs stage the selected commit.
    (src_repo / "agents" / "worktree-only.md").write_text(
        "---\ndescription: working-tree preview probe\nmode: subagent\n---\nProbe\n",
        encoding="utf-8",
    )
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    paths.opencode_config_dir.mkdir(parents=True)
    paths.toolkit_config_dir.mkdir(parents=True)

    # Broken JSONC in machine.local.jsonc must fail during --dry-run
    paths.machine_overlay_file.write_text("{not-valid-json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        install_toolkit(src_repo, paths, ref="v0.1.0", dry_run=True)

    # Valid overlay + sibling opencode.jsonc -> dry-run returns preview + shadowing warning
    paths.machine_overlay_file.write_text('{"lsp": true}\n', encoding="utf-8")
    (paths.opencode_config_dir / "opencode.jsonc").write_text('{"share": "disabled"}\n', encoding="utf-8")
    dry = install_toolkit(src_repo, paths, ref="v0.1.0", dry_run=True)
    assert dry["rendered_preview"]["redacted_preview"]["lsp"] is True
    assert "agents/worktree-only.md" in dry["managed_links"]
    assert any("opencode.jsonc" in w for w in dry["warnings"])

    # Real install warns and doctor flags opencode.jsonc as a blocking issue
    res = install_toolkit(src_repo, paths, ref="v0.1.0")
    assert "agents/worktree-only.md" not in res["managed_links"]
    assert any("opencode.jsonc" in w for w in res["warnings"])
    doc = run_doctor(paths, check_opencode_cli=False)
    assert not doc["ok"]
    assert any("opencode.jsonc" in i for i in doc["issues"])

    # Removing opencode.jsonc restores clean doctor; manual drift in opencode.json blocks dry-run too
    (paths.opencode_config_dir / "opencode.jsonc").unlink()
    assert run_doctor(paths, check_opencode_cli=False)["ok"]
    (paths.opencode_config_dir / "opencode.json").write_text('{"drifted": true}\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="local drift"):
        install_toolkit(src_repo, paths, ref="v0.1.0", dry_run=True)


def test_doctor_flags_invalid_v2_policies_and_legacy_config_files(tmp_path: Path):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    paths.toolkit_config_dir.mkdir(parents=True)
    paths.machine_overlay_file.write_text(
        json.dumps(
            {
                "policies": [
                    {"action": "*", "resource": "provider:example*", "effect": "deny"},
                ]
            }
        )
        + "\n",
        encoding="utf-8",
    )

    res = install_toolkit(src_repo, paths, ref="v0.1.0")
    assert any("Invalid OpenCode V2 policy" in w for w in res["warnings"])

    # Legacy config.json should produce a non-blocking warning
    (paths.opencode_config_dir / "config.json").write_text("{}\n", encoding="utf-8")

    doc = run_doctor(paths, check_opencode_cli=False)
    assert not doc["ok"]
    assert any("Invalid OpenCode V2 policy" in i for i in doc["issues"])
    assert any("config.json" in w for w in doc["warnings"])


def test_attach_detach_and_doctor_support_git_worktrees_and_bind_mount_aliases(tmp_path: Path, monkeypatch):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    install_toolkit(src_repo, paths, ref="v0.1.0")

    # Real Git repository + linked worktree (where .git is a regular file, not a directory)
    main_repo = tmp_path / "main-repo"
    main_repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=main_repo, check=True)
    subprocess.run(["git", "config", "user.email", "ci@local"], cwd=main_repo, check=True)
    subprocess.run(["git", "config", "user.name", "CI"], cwd=main_repo, check=True)
    (main_repo / "README.md").write_text("# repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=main_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=main_repo, check=True)

    wt_repo = tmp_path / "wt-repo"
    subprocess.run(["git", "worktree", "add", "-q", "-b", "feat", str(wt_repo)], cwd=main_repo, check=True)
    assert (wt_repo / ".git").is_file()

    # Attach distinct profiles to main checkout and linked worktree sharing one common info/exclude
    attach_profile(paths, main_repo, "extensions")
    attach_profile(paths, wt_repo, "vector")

    exclude_file = main_repo / ".git" / "info" / "exclude"
    excl_text = exclude_file.read_text(encoding="utf-8")
    assert ".opencode/skills/openchamber-extension" in excl_text
    assert ".opencode/skills/clean-vector-svg" in excl_text
    assert subprocess.check_output(["git", "status", "--short"], cwd=main_repo, text=True).strip() == ""
    assert subprocess.check_output(["git", "status", "--short"], cwd=wt_repo, text=True).strip() == ""
    assert run_doctor(paths, repo=main_repo, check_opencode_cli=False)["ok"]
    assert run_doctor(paths, repo=wt_repo, check_opencode_cli=False)["ok"]

    # Detaching from main_repo must retain worktree's managed entry in shared info/exclude
    detach_profile(paths, main_repo, profile="extensions")
    excl_after_main = exclude_file.read_text(encoding="utf-8")
    assert ".opencode/skills/openchamber-extension" not in excl_after_main
    assert ".opencode/skills/clean-vector-svg" in excl_after_main

    # Detaching from worktree removes the managed block cleanly
    detach_profile(paths, wt_repo, profile="vector")
    assert "agent-toolkit managed" not in exclude_file.read_text(encoding="utf-8")

    # Simulate bind-mount alias: journaled under alias_key with identical (st_dev, st_ino) as main_repo
    attach_profile(paths, main_repo, "extensions")
    alias_path = tmp_path / "bind-mount-alias"
    alias_path.mkdir()
    att = json.loads(paths.attachments_file.read_text(encoding="utf-8"))
    rec = att.pop(str(main_repo.resolve()))
    att[str(alias_path.resolve())] = rec
    paths.attachments_file.write_text(json.dumps(att, indent=2) + "\n", encoding="utf-8")

    import lib.toolkit.installer as inst_mod

    real_stat_id = inst_mod.repo_stat_identity
    shared_id = real_stat_id(main_repo)

    def aliased_stat_id(p: Path):
        if p.resolve() == alias_path.resolve():
            return shared_id
        return real_stat_id(p)

    monkeypatch.setattr(inst_mod, "repo_stat_identity", aliased_stat_id)
    doc_alias = run_doctor(paths, repo=main_repo, check_opencode_cli=False)
    assert doc_alias["ok"], doc_alias["issues"]

    # Deleting the managed link inside the bind-mount-aliased repo must still be caught without mutating attachments.json
    alias_link = main_repo / ".opencode" / "skills" / "openchamber-extension"
    alias_target = os.readlink(alias_link)
    att_before_alias_check = paths.attachments_file.read_bytes()
    alias_link.unlink()
    doc_alias_missing = run_doctor(paths, repo=main_repo, check_opencode_cli=False)
    assert not doc_alias_missing["ok"]
    assert any("Missing attached skill symlink" in i for i in doc_alias_missing["issues"])
    assert paths.attachments_file.read_bytes() == att_before_alias_check
    os.symlink(alias_target, alias_link)
    assert run_doctor(paths, repo=main_repo, check_opencode_cli=False)["ok"]

    det_alias = detach_profile(paths, main_repo)
    assert ".opencode/skills/openchamber-extension" in det_alias["removed"]
    assert json.loads(paths.attachments_file.read_text(encoding="utf-8")) == {}


def test_doctor_reports_stale_repo_attachments_and_managed_skill_link_drift(tmp_path: Path):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    install_toolkit(src_repo, paths, ref="v0.1.0")
    cli = REPO_ROOT / "bin" / "toolkit"

    repo_a = tmp_path / "repo-a"
    repo_a.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo_a, check=True)
    attach_profile(paths, repo_a, "science")

    repo_b = tmp_path / "repo-b"
    repo_b.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo_b, check=True)
    attach_profile(paths, repo_b, "vector")

    # Healthy attachments pass globally, with --repo, and via CLI `doctor --skip-cli`
    assert run_doctor(paths, check_opencode_cli=False)["ok"]
    assert run_doctor(paths, repo=repo_a, check_opencode_cli=False)["ok"]
    assert run_doctor(paths, repo=repo_b, check_opencode_cli=False)["ok"]
    p_ok = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "doctor", "--skip-cli"],
        capture_output=True,
        text=True,
    )
    assert p_ok.returncode == 0, p_ok.stdout + p_ok.stderr

    att_snapshot = paths.attachments_file.read_bytes()
    link_a = repo_a / ".opencode" / "skills" / "sciencejournal-safety"
    expected_target_a = os.readlink(link_a)

    # 1. Deleted managed skill symlink fails both global and --repo doctor without mutating files or attachments.json
    link_a.unlink()
    d_global_missing = run_doctor(paths, check_opencode_cli=False)
    assert not d_global_missing["ok"]
    assert any("Missing attached skill symlink" in i and "sciencejournal-safety" in i for i in d_global_missing["issues"])
    d_repo_missing = run_doctor(paths, repo=repo_a, check_opencode_cli=False)
    assert not d_repo_missing["ok"]
    assert any("Missing attached skill symlink" in i and "sciencejournal-safety" in i for i in d_repo_missing["issues"])
    assert not link_a.exists() and not link_a.is_symlink()
    assert paths.attachments_file.read_bytes() == att_snapshot

    p_fail = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "doctor", "--skip-cli"],
        capture_output=True,
        text=True,
    )
    assert p_fail.returncode == 1
    fail_payload = json.loads(p_fail.stdout)
    assert fail_payload["ok"] is False
    assert set(fail_payload.keys()) == {"ok", "issues", "warnings", "info"}

    # 2. Replaced managed skill path (regular directory instead of symlink) fails doctor without mutating it
    link_a.mkdir()
    (link_a / "SKILL.md").write_text("# replaced\n", encoding="utf-8")
    d_replaced = run_doctor(paths, repo=repo_a, check_opencode_cli=False)
    assert not d_replaced["ok"]
    assert any("replaced" in i and "sciencejournal-safety" in i for i in d_replaced["issues"])
    assert link_a.is_dir() and not link_a.is_symlink()
    assert paths.attachments_file.read_bytes() == att_snapshot
    shutil.rmtree(link_a)

    # 3. Retargeted (redirected) symlink pointing to another existing directory fails doctor without mutating it
    alt_dir = tmp_path / "alt-skill-dir"
    alt_dir.mkdir()
    os.symlink(str(alt_dir), str(link_a))
    d_retargeted = run_doctor(paths, check_opencode_cli=False)
    assert not d_retargeted["ok"]
    assert any("target drift" in i and "sciencejournal-safety" in i for i in d_retargeted["issues"])
    assert os.readlink(link_a) == str(alt_dir)
    assert paths.attachments_file.read_bytes() == att_snapshot
    link_a.unlink()

    # 4. Broken symlink pointing to a nonexistent target fails doctor without mutating it
    broken_target = tmp_path / "does-not-exist"
    os.symlink(str(broken_target), str(link_a))
    d_broken = run_doctor(paths, repo=repo_a, check_opencode_cli=False)
    assert not d_broken["ok"]
    assert any("Broken attached skill symlink" in i and "sciencejournal-safety" in i for i in d_broken["issues"])
    assert link_a.is_symlink() and os.readlink(link_a) == str(broken_target)
    assert paths.attachments_file.read_bytes() == att_snapshot
    link_a.unlink()

    # 5. Symlinked parent directory inside attached repo fails doctor without mutating files or attachments.json
    outside_skills = tmp_path / "outside-skills"
    outside_skills.mkdir()
    os.symlink(expected_target_a, str(outside_skills / "sciencejournal-safety"))
    skills_parent = repo_a / ".opencode" / "skills"
    shutil.rmtree(skills_parent)
    os.symlink(str(outside_skills), str(skills_parent))
    d_sym_parent = run_doctor(paths, repo=repo_a, check_opencode_cli=False)
    assert not d_sym_parent["ok"]
    assert any("symlinked parent directory" in i for i in d_sym_parent["issues"])
    assert skills_parent.is_symlink()
    assert paths.attachments_file.read_bytes() == att_snapshot
    skills_parent.unlink()
    skills_parent.mkdir(parents=True)

    # 6. Restoring the healthy symlink restores clean doctor pass
    os.symlink(expected_target_a, str(link_a))
    assert run_doctor(paths, check_opencode_cli=False)["ok"]
    assert run_doctor(paths, repo=repo_a, check_opencode_cli=False)["ok"]

    # 7. Moved repo fails global doctor without mutating attachments.json or moved repo
    moved_b = tmp_path / "repo-b-moved"
    repo_b.rename(moved_b)
    d_moved = run_doctor(paths, check_opencode_cli=False)
    assert not d_moved["ok"]
    assert any("missing" in i.lower() and str(repo_b.resolve()) in i for i in d_moved["issues"])
    assert moved_b.is_dir()
    assert paths.attachments_file.read_bytes() == att_snapshot

    # 8. Deleted repo also fails doctor without mutating attachments.json
    shutil.rmtree(moved_b)
    d_deleted = run_doctor(paths, check_opencode_cli=False)
    assert not d_deleted["ok"]
    assert any("missing" in i.lower() and str(repo_b.resolve()) in i for i in d_deleted["issues"])
    assert paths.attachments_file.read_bytes() == att_snapshot

    # 9. Malformed attachment metadata: traversal profile ID, missing/mismatched managed profile,
    # embedded-NUL key under --repo inode lookup, and unstat'able path (ENAMETOOLONG) all report JSON issues without crashing
    base_att = json.loads(att_snapshot.decode("utf-8"))
    base_att.pop(str(repo_b.resolve()), None)
    repo_a_key = str(repo_a.resolve())

    # 9a. Traversal-style, >255-byte, and lone-surrogate profile IDs fail both global and --repo doctor
    from lib.toolkit.doctor import _is_valid_attachment_key, _is_valid_profile_id

    assert _is_valid_profile_id("p" * 255) is True
    assert _is_valid_profile_id("p" * 256) is False
    assert _is_valid_profile_id("\ud800") is False
    assert _is_valid_attachment_key(os.fsdecode(b"/tmp/repo-\xff")) is True
    assert _is_valid_attachment_key("/bad\ud800repo") is False
    assert _is_valid_attachment_key("/bad\x00repo") is False
    trav_att = json.loads(json.dumps(base_att))
    trav_att[repo_a_key]["profiles"] = ["../profiles/science", "p" * 256, "\ud800"]
    trav_att[repo_a_key]["managed_paths"][".opencode/skills/sciencejournal-safety"]["profile"] = "\ud800"
    paths.attachments_file.write_text(json.dumps(trav_att, indent=2) + "\n", encoding="utf-8")
    d_trav_global = run_doctor(paths, check_opencode_cli=False)
    assert not d_trav_global["ok"]
    assert set(d_trav_global.keys()) == {"ok", "issues", "warnings", "info"}
    assert any("Malformed profiles list" in i for i in d_trav_global["issues"])
    assert any("profile metadata" in i for i in d_trav_global["issues"])
    d_trav_repo = run_doctor(paths, repo=repo_a, check_opencode_cli=False)
    assert not d_trav_repo["ok"]
    assert set(d_trav_repo.keys()) == {"ok", "issues", "warnings", "info"}
    assert any("Malformed profiles list" in i for i in d_trav_repo["issues"])
    assert any("profile metadata" in i for i in d_trav_repo["issues"])

    # 9b. Managed-path entry missing or mismatched `profile` fails doctor even with healthy symlink
    no_prof_att = json.loads(json.dumps(base_att))
    no_prof_att[repo_a_key]["managed_paths"][".opencode/skills/sciencejournal-safety"].pop("profile")
    paths.attachments_file.write_text(json.dumps(no_prof_att, indent=2) + "\n", encoding="utf-8")
    d_no_prof = run_doctor(paths, repo=repo_a, check_opencode_cli=False)
    assert not d_no_prof["ok"]
    assert any("profile metadata" in i for i in d_no_prof["issues"])

    mismatch_prof_att = json.loads(json.dumps(base_att))
    mismatch_prof_att[repo_a_key]["managed_paths"][".opencode/skills/sciencejournal-safety"]["profile"] = "vector"
    paths.attachments_file.write_text(json.dumps(mismatch_prof_att, indent=2) + "\n", encoding="utf-8")
    d_mismatch = run_doctor(paths, repo=repo_a, check_opencode_cli=False)
    assert not d_mismatch["ok"]
    assert any("not in recorded profiles" in i for i in d_mismatch["issues"])

    # 9c. Embedded NUL key + ENAMETOOLONG repo path do not crash --repo doctor; CLI still prints 4-key JSON
    unattached_repo = tmp_path / "unattached-repo"
    unattached_repo.mkdir()
    corrupt_att = json.loads(json.dumps(base_att))
    corrupt_att["/bad\x00repo"] = {"profiles": ["science"], "managed_paths": {}}
    long_component_repo = "/" + ("a" * 300)
    corrupt_att[long_component_repo] = {"profiles": ["science"], "managed_paths": {}}
    corrupt_att[repo_a_key]["managed_paths"][".opencode/skills/" + ("b" * 300)] = {
        "profile": "science",
        "target": expected_target_a,
    }
    paths.attachments_file.write_text(json.dumps(corrupt_att, indent=2) + "\n", encoding="utf-8")
    p_corrupt = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "doctor", "--skip-cli", "--repo", str(unattached_repo)],
        capture_output=True,
        text=True,
    )
    assert p_corrupt.returncode == 1, p_corrupt.stderr
    corrupt_payload = json.loads(p_corrupt.stdout)
    assert corrupt_payload["ok"] is False
    assert set(corrupt_payload.keys()) == {"ok", "issues", "warnings", "info"}
    assert any("Malformed attachment key" in i for i in corrupt_payload["issues"])
    assert any(
        "Could not inspect attached repo" in i or "Attached repo path is missing" in i
        for i in corrupt_payload["issues"]
    )
    assert any(
        "Could not inspect attached skill symlink" in i or "Missing attached skill symlink" in i
        for i in corrupt_payload["issues"]
    )


def test_uninstall_detach_all_and_remaining_attachments_notice(tmp_path: Path):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    install_toolkit(src_repo, paths, ref="v0.1.0")

    repo = tmp_path / "ext-repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    attach_profile(paths, repo, "extensions")

    # Default uninstall reports remaining attachments & rollback guidance
    un_default = uninstall_toolkit(paths)
    assert str(repo.resolve()) in un_default["remaining_attachments"]
    assert "rollback" in un_default["note"]
    assert (repo / ".opencode" / "skills" / "openchamber-extension").is_symlink()

    # Re-install and invoke CLI `uninstall --detach-all`
    install_toolkit(src_repo, paths, ref="v0.1.0", force=True)
    cli = REPO_ROOT / "bin" / "toolkit"
    proc = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "uninstall", "--detach-all"],
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout)
    assert out["remaining_attachments"] == []
    assert ".opencode/skills/openchamber-extension" in out["detached_repos"][str(repo.resolve())]
    assert not (repo / ".opencode" / "skills" / "openchamber-extension").exists()


def test_toolkit_model_cli_set_clear_validation_and_rollback(tmp_path: Path, monkeypatch):
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    fake_home = tmp_path / "home"
    paths = ToolkitPaths.from_env(fake_home)
    install_toolkit(src_repo, paths, ref="v0.1.0")
    cli = REPO_ROOT / "bin" / "toolkit"

    # Initial state: default_model is None and all 5 specialist agents inherit session model
    initial = list_agent_models(paths)
    assert initial["schema_version"] == 1
    assert initial["default_model"] is None
    agent_ids = [a["id"] for a in initial["agents"]]
    assert set(agent_ids) == {"architect", "artist", "explorer", "reviewer", "security-reviewer"}
    assert all(a["model"] is None and a["inherits"] is True for a in initial["agents"])

    # Pre-seed unrelated machine.local.jsonc setting to confirm preservation across model mutations
    paths.toolkit_config_dir.mkdir(parents=True, exist_ok=True)
    paths.machine_overlay_file.write_text('{"lsp": true}\n', encoding="utf-8")
    os.chmod(paths.machine_overlay_file, 0o600)

    # CLI `toolkit model set default ...` and `toolkit model set reviewer ...`
    p_def = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "model", "set", "default", "provider-a/model-1#high"],
        capture_output=True,
        text=True,
        check=True,
    )
    out_def = json.loads(p_def.stdout)
    assert out_def["default_model"] == "provider-a/model-1#high"
    assert stat.S_IMODE(paths.machine_overlay_file.stat().st_mode) == 0o600
    assert stat.S_IMODE((paths.opencode_config_dir / "opencode.json").stat().st_mode) == 0o600

    p_rev = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "model", "set", "reviewer", "provider-b/review-2#medium"],
        capture_output=True,
        text=True,
        check=True,
    )
    out_rev = json.loads(p_rev.stdout)
    rev_entry = next(a for a in out_rev["agents"] if a["id"] == "reviewer")
    assert rev_entry["model"] == "provider-b/review-2#medium"
    assert rev_entry["inherits"] is False

    rendered = json.loads((paths.opencode_config_dir / "opencode.json").read_text(encoding="utf-8"))
    assert rendered["lsp"] is True
    assert rendered["model"] == "provider-a/model-1#high"
    assert rendered["agents"]["reviewer"]["model"] == "provider-b/review-2#medium"
    assert rendered["agents"]["explore"]["disabled"] is True
    assert run_doctor(paths, check_opencode_cli=False)["ok"]

    # CLI `toolkit model` (default list) reflects active state
    p_list = subprocess.run(
        [sys.executable, str(cli), "--home", str(fake_home), "model"],
        capture_output=True,
        text=True,
        check=True,
    )
    listed = json.loads(p_list.stdout)
    assert listed["default_model"] == "provider-a/model-1#high"
    assert next(a for a in listed["agents"] if a["id"] == "reviewer")["model"] == "provider-b/review-2#medium"

    # Validation rejects unknown targets and malformed model refs with exit code 2
    for bad_args in (
        ["model", "set", "nonexistent", "provider-a/model-1"],
        ["model", "set", "../escape", "provider-a/model-1"],
        ["model", "set", "reviewer", "no-provider-slash"],
        ["model", "set", "reviewer", "provider-a/bad model"],
        ["model", "set", "reviewer", "provider-a/bad//model"],
        ["model", "set", "reviewer", "provider-a/model#"],
        ["model", "clear", "unknown-agent"],
    ):
        bad = subprocess.run(
            [sys.executable, str(cli), "--home", str(fake_home), *bad_args],
            capture_output=True,
            text=True,
        )
        assert bad.returncode == 2, f"Expected exit 2 for {bad_args}, got {bad.returncode}"

    # Clear overrides and verify empty agents entry is pruned while unrelated overlay keys stay intact
    clr_rev = clear_agent_model(paths, "reviewer")
    assert next(a for a in clr_rev["agents"] if a["id"] == "reviewer")["inherits"] is True
    clr_def = clear_agent_model(paths, "default")
    assert clr_def["default_model"] is None
    rendered_after = json.loads((paths.opencode_config_dir / "opencode.json").read_text(encoding="utf-8"))
    assert rendered_after["lsp"] is True
    assert "model" not in rendered_after
    assert "reviewer" not in rendered_after["agents"]
    assert run_doctor(paths, check_opencode_cli=False)["ok"]

    # Drift in opencode.json must abort set_agent_model BEFORE mutating machine.local.jsonc
    prev_overlay = paths.machine_overlay_file.read_text(encoding="utf-8")
    (paths.opencode_config_dir / "opencode.json").write_text('{"drifted": true}\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="local drift"):
        set_agent_model(paths, "reviewer", "provider-c/model-3#high")
    assert paths.machine_overlay_file.read_text(encoding="utf-8") == prev_overlay

    # Failure during state.json publication AFTER opencode.json write must roll back ALL THREE files
    render_opencode_config(paths, force=True)
    prev_overlay = paths.machine_overlay_file.read_text(encoding="utf-8")
    prev_rendered = (paths.opencode_config_dir / "opencode.json").read_text(encoding="utf-8")
    prev_state = paths.state_file.read_text(encoding="utf-8")
    import lib.toolkit.installer as inst_mod

    real_save_json = inst_mod._save_json_private

    def fail_on_state_save(p: Path, data: dict):
        if p == paths.state_file:
            raise OSError("simulated state.json publication failure")
        return real_save_json(p, data)

    monkeypatch.setattr(inst_mod, "_save_json_private", fail_on_state_save)
    with pytest.raises(OSError, match="simulated state.json publication failure"):
        set_agent_model(paths, "reviewer", "provider-c/model-3#high")
    assert paths.machine_overlay_file.read_text(encoding="utf-8") == prev_overlay
    assert (paths.opencode_config_dir / "opencode.json").read_text(encoding="utf-8") == prev_rendered
    assert paths.state_file.read_text(encoding="utf-8") == prev_state
    monkeypatch.setattr(inst_mod, "_save_json_private", real_save_json)
    assert run_doctor(paths, check_opencode_cli=False)["ok"]
    # Subsequent model update must succeed with zero local drift
    after_recover = set_agent_model(paths, "explorer", "provider-d/fast-1#high")
    assert next(a for a in after_recover["agents"] if a["id"] == "explorer")["model"] == "provider-d/fast-1#high"

    # Concurrent CLI model updates on distinct agents must serialize via inter-process lock (no lost write)
    p1 = subprocess.Popen(
        [sys.executable, str(cli), "--home", str(fake_home), "model", "set", "reviewer", "provider-x/rev-1#high"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    p2 = subprocess.Popen(
        [sys.executable, str(cli), "--home", str(fake_home), "model", "set", "architect", "provider-y/arch-1#high"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out1, err1 = p1.communicate(timeout=30)
    out2, err2 = p2.communicate(timeout=30)
    assert p1.returncode == 0, err1
    assert p2.returncode == 0, err2
    final_models = {a["id"]: a["model"] for a in list_agent_models(paths)["agents"]}
    assert final_models["reviewer"] == "provider-x/rev-1#high"
    assert final_models["architect"] == "provider-y/arch-1#high"
    assert run_doctor(paths, check_opencode_cli=False)["ok"]

    # Symlinked machine.local.jsonc must be refused
    external = tmp_path / "external.jsonc"
    external.write_text("{}\n", encoding="utf-8")
    paths.machine_overlay_file.unlink()
    os.symlink(str(external), str(paths.machine_overlay_file))
    with pytest.raises(RuntimeError, match="symlinked overlay"):
        set_agent_model(paths, "reviewer", "provider-c/model-3#high")


def _fixture_qualification_manifest() -> dict:
    states = {name: f"{name} state definition" for name in QUALIFICATION_STATES}
    legacy_status = {
        "qualified": "keep",
        "experimental": "keep",
        "maintainer_exception": "keep",
        "rejected": "rejected",
        "retired": "consolidated",
    }
    collections = {"skill": [], "agent": [], "mcp_server": []}
    for state, kind in (
        ("qualified", "skill"),
        ("experimental", "agent"),
        ("maintainer_exception", "skill"),
        ("rejected", "agent"),
        ("retired", "mcp_server"),
    ):
        entry = {
            "id": f"fixture-{state}",
            "status": legacy_status[state],
            "qualification": {
                "state": state,
                "qualified": state == "qualified",
                "evaluated_at": "2026-12-30",
                "decided_at": "2026-12-30",
                "models": ["provider/fixture#high"],
                "evidence": ["docs/SKILL_EVAL_LEDGER.md"],
                "limits": [f"fixture limit for {state}"],
                "reassessment_conditions": [f"fixture reassessment for {state}"],
            },
        }
        if state == "rejected":
            entry["rejected_at"] = "2026-12-30"
        collections[kind].append(entry)
    return {
        "schema_version": 2,
        "updated_at": "2026-12-30",
        "qualification_states": states,
        "skills": collections["skill"],
        "agents": collections["agent"],
        "mcp_servers": collections["mcp_server"],
    }


def _write_fixture_release(paths: ToolkitPaths, manifest: dict, release_id: str = "fixture-release") -> None:
    release = paths.releases_dir / release_id
    (release / "manifests").mkdir(parents=True, exist_ok=True)
    (release / "manifests" / "skill-decisions.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (release / "release-manifest.json").write_text(
        json.dumps({"release_id": release_id, "files": {}}, indent=2) + "\n", encoding="utf-8"
    )
    paths.toolkit_data_dir.mkdir(parents=True, exist_ok=True)
    if paths.current_link.is_symlink():
        paths.current_link.unlink()
    os.symlink(str(release), str(paths.current_link))
    paths.state_file.write_text(json.dumps({"release_id": release_id}) + "\n", encoding="utf-8")


def test_qualification_cli_exposes_states_filters_and_fails_closed(tmp_path: Path):
    cli = REPO_ROOT / "bin" / "toolkit"
    empty_home = tmp_path / "empty-home"

    # Without an installed release, the CLI reads the checked-out manifest.
    base = subprocess.run(
        [sys.executable, str(cli), "--home", str(empty_home), "qualification", "list"],
        capture_output=True,
        text=True,
        check=True,
    )
    listing = json.loads(base.stdout)
    assert listing["schema_version"] == 1
    assert listing["manifest_schema_version"] == 2
    assert listing["release_id"] is None
    assert listing["states"] == list(QUALIFICATION_STATES)
    assert set(listing["state_definitions"]) == set(QUALIFICATION_STATES)
    assert listing["total"] == len(listing["entries"]) == 34
    assert listing["counts"] == {
        "qualified": 12,
        "experimental": 2,
        "maintainer_exception": 2,
        "rejected": 16,
        "retired": 2,
    }
    for entry in listing["entries"]:
        assert entry["state"] in QUALIFICATION_STATES
        assert entry["qualified"] is (entry["state"] == "qualified")
        assert isinstance(entry["evaluated_at"], str) and len(entry["evaluated_at"]) == 10
        assert isinstance(entry["decided_at"], str) and len(entry["decided_at"]) == 10
        assert isinstance(entry["models"], list)
        assert entry["evidence"] and entry["limits"] and entry["reassessment_conditions"]

    # Filter the two shipped exceptions and verify failed qualifications stay visible.
    exc = json.loads(
        subprocess.run(
            [
                sys.executable, str(cli), "--home", str(empty_home),
                "qualification", "list", "--state", "maintainer_exception",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert {entry["id"] for entry in exc["entries"]} == {"ui-clarity", "lead-end-to-end"}
    assert exc["counts"]["maintainer_exception"] == 2
    for entry in exc["entries"]:
        assert entry["state"] == "maintainer_exception"
        assert entry["qualified"] is False
        assert entry["models"] and entry["limits"] and entry["reassessment_conditions"]
        assert any("Qualification" in limit or "qualification" in limit for limit in entry["limits"])
        assert any(ref.startswith("site/archive.toml#") for ref in entry["evidence"])

    experimental = json.loads(
        subprocess.run(
            [
                sys.executable, str(cli), "--home", str(empty_home),
                "qualification", "list", "--state", "experimental",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert {entry["id"] for entry in experimental["entries"]} == {"neuledge-context", "blender-mcp"}
    assert all(entry["qualified"] is False for entry in experimental["entries"])

    mcps = json.loads(
        subprocess.run(
            [
                sys.executable, str(cli), "--home", str(empty_home),
                "qualification", "list", "--kind", "mcp_server",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert {entry["id"]: entry["state"] for entry in mcps["entries"]} == {
        "context7": "rejected",
        "neuledge-context": "experimental",
        "llmref": "rejected",
        "gitmcp": "rejected",
        "deepwiki": "rejected",
        "blender-mcp": "experimental",
        "lean-beam-mcp": "rejected",
        "inkscape-mcp": "rejected",
    }
    assert all(entry["kind"] == "mcp_server" for entry in mcps["entries"])

    blender = json.loads(
        subprocess.run(
            [sys.executable, str(cli), "--home", str(empty_home), "qualification", "show", "blender-mcp"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert blender["entry"]["id"] == "blender-mcp"
    assert blender["entry"]["kind"] == "mcp_server"
    assert blender["entry"]["state"] == "experimental"
    assert blender["entry"]["qualified"] is False
    assert any("disabled by default" in limit for limit in blender["entry"]["limits"])
    assert any("token isolation" in limit for limit in blender["entry"]["limits"])

    bare = subprocess.run(
        [sys.executable, str(cli), "--home", str(empty_home), "qualification"],
        capture_output=True,
        text=True,
        check=True,
    )
    bare_listing = json.loads(bare.stdout)
    assert bare_listing["schema_version"] == 1 and bare_listing["total"] == 34

    shown = json.loads(
        subprocess.run(
            [sys.executable, str(cli), "--home", str(empty_home), "qualification", "show", "ui-clarity"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert shown["schema_version"] == 1
    assert shown["entry"]["id"] == "ui-clarity"
    assert shown["entry"]["state"] == "maintainer_exception"
    assert shown["entry"]["qualified"] is False

    missing = subprocess.run(
        [sys.executable, str(cli), "--home", str(empty_home), "qualification", "show", "not-a-skill"],
        capture_output=True,
        text=True,
    )
    assert missing.returncode == 2 and "unknown qualification id" in missing.stderr
    bad_state = subprocess.run(
        [
            sys.executable, str(cli), "--home", str(empty_home),
            "qualification", "list", "--state", "bogus",
        ],
        capture_output=True,
        text=True,
    )
    assert bad_state.returncode == 2

    # An installed release is preferred and reports its release_id.
    src_repo = _make_source_git_repo(tmp_path / "src-repo")
    installed_home = tmp_path / "installed-home"
    paths = ToolkitPaths.from_env(installed_home)
    res = install_toolkit(src_repo, paths, ref="v0.1.0")
    installed = json.loads(
        subprocess.run(
            [
                sys.executable, str(cli), "--home", str(installed_home),
                "qualification", "list", "--kind", "skill", "--state", "qualified",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert installed["release_id"] == res["release_id"]
    assert installed["total"] == 7
    assert all(entry["kind"] == "skill" and entry["state"] == "qualified" for entry in installed["entries"])

    # All five states are exposed through the CLI from the versioned manifest fixture.
    fixture_home = tmp_path / "fixture-home"
    fixture_paths = ToolkitPaths.from_env(fixture_home)
    _write_fixture_release(fixture_paths, _fixture_qualification_manifest())
    fixture = json.loads(
        subprocess.run(
            [sys.executable, str(cli), "--home", str(fixture_home), "qualification", "list"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert fixture["release_id"] == "fixture-release"
    assert fixture["counts"] == {state: 1 for state in QUALIFICATION_STATES}
    assert {entry["state"] for entry in fixture["entries"]} == set(QUALIFICATION_STATES)
    assert {entry["qualified"] for entry in fixture["entries"] if entry["state"] == "qualified"} == {True}
    assert {entry["qualified"] for entry in fixture["entries"] if entry["state"] != "qualified"} == {False}

    # Inconsistent or absent metadata fails closed without fabricating a qualified state.
    bad_manifest = _fixture_qualification_manifest()
    bad_manifest["skills"][1]["qualification"]["qualified"] = True
    _write_fixture_release(fixture_paths, bad_manifest, release_id="bad-release")
    bad = subprocess.run(
        [sys.executable, str(cli), "--home", str(fixture_home), "qualification", "list"],
        capture_output=True,
        text=True,
    )
    assert bad.returncode == 2 and "inconsistent state" in bad.stderr

    legacy_manifest = _fixture_qualification_manifest()
    legacy_manifest["schema_version"] = 1
    _write_fixture_release(fixture_paths, legacy_manifest, release_id="legacy-release")
    legacy = subprocess.run(
        [sys.executable, str(cli), "--home", str(fixture_home), "qualification", "list"],
        capture_output=True,
        text=True,
    )
    assert legacy.returncode == 2 and "unsupported qualification manifest schema_version" in legacy.stderr


def test_qualification_cli_fails_closed_on_broken_release_and_contradictions(tmp_path: Path):
    cli = REPO_ROOT / "bin" / "toolkit"
    commands = (["qualification", "list"], ["qualification", "show", "fixture-qualified"])

    def run(home: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(cli), "--home", str(home), *args],
            capture_output=True,
            text=True,
        )

    def fresh_release(name: str) -> tuple[Path, ToolkitPaths]:
        home = tmp_path / name
        paths = ToolkitPaths.from_env(home)
        _write_fixture_release(paths, _fixture_qualification_manifest(), release_id=f"{name}-release")
        return home, paths

    broken_cases = []
    # State exists but the active release link is missing.
    home, paths = fresh_release("missing-link")
    paths.current_link.unlink()
    broken_cases.append((home, "active toolkit release link is missing"))

    # Active release link exists but state.json is missing.
    home, paths = fresh_release("missing-state")
    paths.state_file.unlink()
    broken_cases.append((home, "active toolkit release state is missing"))

    # Malformed state.json must not fall back to checked-out metadata.
    home, paths = fresh_release("bad-state")
    paths.state_file.write_text("{not json\n", encoding="utf-8")
    broken_cases.append((home, "could not read active toolkit state"))

    # Broken symlink or mismatched release identity must fail closed.
    home, paths = fresh_release("bad-link")
    paths.current_link.unlink()
    os.symlink(str(tmp_path / "does-not-exist"), str(paths.current_link))
    broken_cases.append((home, "active toolkit release link is broken"))

    home, paths = fresh_release("dir-mismatch")
    paths.state_file.write_text(json.dumps({"release_id": "other-release"}) + "\n", encoding="utf-8")
    broken_cases.append((home, "does not match state release_id"))

    home, paths = fresh_release("missing-release-manifest")
    (paths.current_link.resolve() / "release-manifest.json").unlink()
    broken_cases.append((home, "active toolkit release manifest is missing"))

    home, paths = fresh_release("release-manifest-mismatch")
    (paths.current_link.resolve() / "release-manifest.json").write_text(
        json.dumps({"release_id": "other-release"}) + "\n", encoding="utf-8"
    )
    broken_cases.append((home, "does not match release-manifest.json"))

    home, paths = fresh_release("missing-qualification-manifest")
    (paths.current_link.resolve() / "manifests" / "skill-decisions.json").unlink()
    broken_cases.append((home, "qualification manifest is missing from active release"))

    for home, expected_error in broken_cases:
        for args in commands:
            result = run(home, args)
            assert result.returncode == 2, (home.name, args, result.stdout, result.stderr)
            assert expected_error in result.stderr, (home.name, args, result.stderr)
            assert not result.stdout.strip()

    # Contradictory legacy status vs qualification state must fail closed.
    home, paths = fresh_release("status-conflict")
    manifest = _fixture_qualification_manifest()
    manifest["agents"][1]["status"] = "keep"  # fixture-rejected is legacy rejected
    _write_fixture_release(paths, manifest, release_id="status-conflict-release")
    for args in commands:
        result = run(home, args)
        assert result.returncode == 2
        assert "incompatible legacy status" in result.stderr

    # Rejected qualification dates must match the retained rejection date.
    home, paths = fresh_release("date-conflict")
    manifest = _fixture_qualification_manifest()
    manifest["agents"][1]["qualification"]["decided_at"] = "2026-12-31"
    _write_fixture_release(paths, manifest, release_id="date-conflict-release")
    for args in commands:
        result = run(home, args)
        assert result.returncode == 2
        assert "must match rejected_at" in result.stderr

    # Non-string metadata values must produce validation errors, never tracebacks.
    for field, mutate in (
        ("status", lambda m: m["skills"][0].__setitem__("status", ["keep"])),
        ("state", lambda m: m["skills"][0]["qualification"].__setitem__("state", ["qualified"])),
    ):
        home, paths = fresh_release(f"nonstring-{field}")
        manifest = _fixture_qualification_manifest()
        mutate(manifest)
        _write_fixture_release(paths, manifest, release_id=f"nonstring-{field}-release")
        for args in commands:
            result = run(home, args)
            assert result.returncode == 2
            assert "must be one of" in result.stderr
            assert "Traceback" not in result.stderr
            assert not result.stdout.strip()


def test_cli_version_flag_and_metadata_sync():
    import re
    import tomllib
    from lib.toolkit import __version__

    cli = REPO_ROOT / "bin" / "toolkit"
    proc = subprocess.run(
        [sys.executable, str(cli), "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout.strip() == f"toolkit {__version__}"
    assert proc.stderr == ""

    pyproject = tomllib.loads((REPO_ROOT / "benchmarks" / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == __version__

    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    match = re.search(r"^## \[(\d+\.\d+\.\d+)\]\s*-\s*\d{4}-\d{2}-\d{2}\s*$", changelog, re.MULTILINE)
    assert match is not None, "CHANGELOG.md must contain a dated semantic release heading"
    assert match.group(1) == __version__





def _commit_all(root: Path, message: str, date: str = "2026-12-01T00:00:00Z", *, init: bool = False) -> None:
    env = dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    if init:
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True, env=env)
        subprocess.run(["git", "config", "user.email", "ci@local"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.name", "CI"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, env=env)
    subprocess.run(["git", "commit", "-qm", message], cwd=root, check=True, env=env)


def _cli_failure(root: Path, expected: str) -> None:
    cli = REPO_ROOT / "bin" / "toolkit"
    proc = subprocess.run(
        [sys.executable, str(cli), "benchmark-upkeep", "--repo", str(root)],
        capture_output=True, text=True,
    )
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert expected in proc.stderr, proc.stderr
    assert "Traceback" not in proc.stderr
    assert not proc.stdout.strip()


def _fixture_upkeep_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    manifest = _fixture_qualification_manifest()
    evidence = {
        ("skills", "fixture-qualified"): ["benchmarks/reports/report-zero/summary.json"],
        ("agents", "fixture-experimental"): ["benchmarks/reports/report-unknown/summary.json"],
        ("skills", "fixture-maintainer"): ["benchmarks/reports/report-maintainer/summary.json"],
        ("agents", "fixture-rejected"): ["benchmarks/reports/report-rejected/report.md"],
        ("mcp_servers", "fixture-retired"): ["benchmarks/reports/report-rejected/report.md"],
    }
    ids = {
        ("skills", 0): "fixture-qualified",
        ("agents", 0): "fixture-experimental",
        ("skills", 1): "fixture-maintainer",
        ("agents", 1): "fixture-rejected",
        ("mcp_servers", 0): "fixture-retired",
    }
    for (collection, index), entry_id in ids.items():
        entry = manifest[collection][index]
        entry["id"] = entry_id
        entry["qualification"]["evidence"] = evidence[(collection, entry_id)]
        if entry["qualification"]["state"] == "rejected":
            entry["rejected_at"] = entry["qualification"]["decided_at"]
    (root / "manifests").mkdir(parents=True, exist_ok=True)
    (root / "manifests" / "skill-decisions.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    reports = root / "benchmarks" / "reports"
    report_zero = reports / "report-zero"
    report_zero.mkdir(parents=True)
    (report_zero / "report.md").write_text("# zero\n", encoding="utf-8")
    (report_zero / "summary.json").write_text(
        json.dumps({
            "timestamp": "2026-12-01T00:00:00Z", "total_trials": 2,
            "grand_total_billed_usd": 0.0, "estimated_savings_usd": 0.0,
            "trials": [{"billed_usd": 0.0}, {"billed_usd": 0.0}],
        }),
        encoding="utf-8",
    )
    report_unknown = reports / "report-unknown"
    report_unknown.mkdir(parents=True)
    (report_unknown / "report.md").write_text("# unknown\n", encoding="utf-8")
    (report_unknown / "summary.json").write_text(
        json.dumps({
            "timestamp": "2026-12-01T12:00:00Z", "model": "provider/fixture#high",
            "trials": [{"outcome": "pass"}],
        }),
        encoding="utf-8",
    )
    report_maintainer = reports / "report-maintainer"
    report_maintainer.mkdir(parents=True)
    (report_maintainer / "report.md").write_text("# maintainer\n", encoding="utf-8")
    (report_maintainer / "summary.json").write_text(
        json.dumps({
            "timestamp": "2026-12-01T18:00:00Z", "estimated_savings_usd": 0.00002,
            "arms": {"treatment": {"total_billed_usd": 0.00001, "scored": 2, "passes": 2}},
        }),
        encoding="utf-8",
    )
    report_mixed = reports / "report-mixed"
    report_mixed.mkdir(parents=True)
    (report_mixed / "report.md").write_text("# mixed\n", encoding="utf-8")
    (report_mixed / "summary.json").write_text(
        json.dumps({
            "timestamp": "2026-12-01T20:00:00Z",
            "trials": [{"billed_usd": 0.25}, {"outcome": "pass"}],
            "arms": {"treatment": {"total_billed_usd": 5.0, "scored": 2, "passes": 2}},
        }),
        encoding="utf-8",
    )
    for name in ("report-rejected", "report-unlinked"):
        directory = reports / name
        directory.mkdir(parents=True)
        (directory / "report.md").write_text(f"# {name}\n", encoding="utf-8")
    (root / "configs").mkdir(parents=True)
    (root / "configs" / "shared-runner.txt").write_text("# shared runner outside benchmarks\n", encoding="utf-8")

    (root / "site").mkdir(parents=True, exist_ok=True)
    archive = """published = 2026-12-30
revision = "0000000000000000000000000000000000000000"

[setups]
"report-rejected" = ["Shared runner", "configs/shared-runner.txt"]

[[notes]]
number = 1
slug = "zero"
title = "Zero cost"
topic = "Testing"
decision = "Keep zero explicit"
decision_detail = "Explicit zero stays zero"
runs = [["report-zero", "Zero"]]

[[notes]]
number = 2
slug = "unknown"
title = "Unknown cost"
topic = "Testing"
decision = "Keep unknown explicit"
decision_detail = "Missing cost stays null"
runs = [["report-unknown", "Unknown"]]

[[notes]]
number = 3
slug = "maintainer"
title = "Maintainer exception"
topic = "Testing"
decision = "Reassess bounded"
decision_detail = "Maintainer exception"
runs = [["report-maintainer", "Maintainer"]]

[[notes]]
number = 4
slug = "rejected"
title = "Rejected capability"
topic = "Testing"
decision = "Assess suite"
decision_detail = "Capability rejection alone is advisory"
runs = [["report-rejected", "Rejected"]]
"""
    (root / "site" / "archive.toml").write_text(archive, encoding="utf-8")

    env0 = dict(os.environ, GIT_AUTHOR_DATE="2026-11-30T00:00:00Z", GIT_COMMITTER_DATE="2026-11-30T00:00:00Z")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True, env=env0)
    subprocess.run(["git", "config", "user.email", "ci@local"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "CI"], cwd=root, check=True)
    (reports / "report-rejected" / "protocol.md").write_text("# protocol not a report file\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "configs/shared-runner.txt", "benchmarks/reports/report-rejected/protocol.md"],
        cwd=root, check=True, env=env0,
    )
    subprocess.run(["git", "commit", "-qm", "shared runner before reports"], cwd=root, check=True, env=env0)
    _commit_all(root, "initial evidence", "2026-12-01T00:00:00Z")
    with (report_zero / "report.md").open("a", encoding="utf-8") as handle:
        handle.write("\npost-publication clarification\n")
    _commit_all(root, "clarify zero report", "2026-12-02T00:00:00Z")
    return root


def test_benchmark_upkeep_tracks_unknowns_zero_costs_decisions_and_dispositions(tmp_path: Path):
    from lib.toolkit.benchmark_upkeep import build_benchmark_upkeep_report, render_benchmark_upkeep_markdown

    root = _fixture_upkeep_repo(tmp_path / "upkeep-repo")
    report = build_benchmark_upkeep_report(root)
    assert report["schema_version"] == 1
    assert report["read_only"] is True
    assert report["scope"]["live_calls"] == "none"
    assert report["scope"]["manual_entry_required"] is False
    assert report["scope"]["recommendations_advisory"] is True
    assert report["scope"]["unknowns_are_null_not_zero"] is True
    assert report["scope"]["revision"] == subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True
    ).strip()
    assert report["totals"]["reports"] == 6
    assert report["totals"]["families"] == 6

    by_id = {entry["id"]: entry for entry in report["reports"]}
    assert set(by_id) == {
        "report-zero", "report-unknown", "report-maintainer",
        "report-mixed", "report-rejected", "report-unlinked",
    }
    zero = by_id["report-zero"]
    assert zero["inference"]["status"] == "known"
    assert zero["inference"]["estimated_usd"] == 0.0
    assert zero["estimated_savings"]["status"] == "known" and zero["estimated_savings"]["usd"] == 0.0
    assert zero["regressions_caught"]["status"] == "known"
    assert zero["regressions_caught"]["count"] == 0
    assert zero["disposition"]["action"] == "keep_evidence" and zero["disposition"]["advisory"] is True
    assert zero["decision"]["qualification_decisions"][0]["id"] == "fixture-qualified"
    assert zero["last_decision_informed"]["status"] == "known"
    assert zero["development_upkeep"]["active_agent_effort"]["status"] == "unknown"
    assert zero["development_upkeep"]["active_agent_effort"]["minutes"] is None
    assert zero["development_upkeep"]["recorded_changes"]["status"] == "known"
    assert zero["development_upkeep"]["recorded_changes"]["commits_touching_evidence"] == 2
    assert zero["development_upkeep"]["recorded_changes"]["post_publication_commits"] == 1

    unknown = by_id["report-unknown"]
    assert unknown["inference"]["status"] == "unknown"
    assert unknown["inference"]["estimated_usd"] is None
    assert unknown["inference"]["trials"] == 1
    assert unknown["estimated_savings"]["status"] == "unknown" and unknown["estimated_savings"]["usd"] is None
    assert unknown["disposition"]["action"] == "reassess_bounded"

    maintainer = by_id["report-maintainer"]
    assert maintainer["inference"]["status"] == "known"
    assert maintainer["inference"]["estimated_usd"] == 0.00001
    assert maintainer["inference"]["trials"] == 2
    assert maintainer["estimated_savings"]["usd"] == 0.00002
    assert maintainer["regressions_caught"]["count"] == 1
    assert maintainer["disposition"]["action"] == "reassess_bounded"

    mixed = by_id["report-mixed"]
    assert mixed["inference"]["status"] == "known"
    assert mixed["inference"]["estimated_usd"] == 5.0
    assert mixed["inference"]["basis"] == "sum(arms[].total_billed_usd)"
    assert mixed["inference"]["trials"] == 2
    assert mixed["disposition"]["action"] == "needs_decision_link"

    rejected = by_id["report-rejected"]
    assert rejected["inference"]["status"] == "unknown"
    assert rejected["inference"]["estimated_usd"] is None
    assert rejected["recorded_at"] == {
        "status": "known", "date": "2026-12-01", "source": "git.first_report_change_date"
    }
    assert rejected["development_upkeep"]["recorded_changes"]["first_change_date"] == "2026-11-30"
    assert rejected["development_upkeep"]["recorded_changes"]["commits_touching_evidence"] == 2
    assert rejected["regressions_caught"]["status"] == "known"
    assert rejected["regressions_caught"]["count"] == 2
    # Capability rejection alone is advisory; the family is not frozen.
    assert rejected["disposition"]["action"] == "assess_suite"
    assert rejected["disposition"]["advisory"] is True
    assert "does not establish suite retirement" in rejected["disposition"]["basis"][0]

    unlinked = by_id["report-unlinked"]
    assert unlinked["inference"]["estimated_usd"] is None
    assert unlinked["decision"]["field_notes"] is None
    assert unlinked["regressions_caught"]["status"] == "unknown"
    assert unlinked["regressions_caught"]["count"] is None
    assert unlinked["last_decision_informed"]["status"] == "unknown"
    assert unlinked["disposition"]["action"] == "needs_decision_link"

    totals = report["totals"]
    inference = totals["inference"]
    assert inference["reports_with_known_total"] == 3
    assert inference["reports_with_partial_total"] == 0
    assert inference["reports_with_unknown_total"] == 3
    assert inference["known_estimated_usd"] == 5.00001
    assert inference["partial_recorded_usd"] is None
    assert inference["explicit_zero_cost_reports"] == ["report-zero"]
    assert set(inference["unknown_cost_reports"]) == {"report-unknown", "report-rejected", "report-unlinked"}
    assert inference["trials_where_recorded"] == 7
    assert set(inference["reports_with_trials"]) == {
        "report-maintainer", "report-mixed", "report-zero", "report-unknown"
    }
    assert totals["estimated_savings"]["known_reports"] == 2
    assert totals["estimated_savings"]["unknown_reports"] == 4
    assert totals["estimated_savings"]["recorded_usd"] == 0.00002
    assert totals["estimated_savings"]["explicit_zero_savings_reports"] == ["report-zero"]
    expected_dispositions = {
        "keep_evidence": 1, "reassess_bounded": 2, "assess_suite": 1,
        "freeze_evidence": 0, "needs_decision_link": 2,
    }
    assert totals["report_dispositions"] == expected_dispositions
    assert totals["family_dispositions"] == expected_dispositions
    assert totals["development_upkeep"]["active_agent_effort_recorded"] is False

    markdown = render_benchmark_upkeep_markdown(report)
    assert "Benchmark upkeep summary" in markdown
    assert "Advisory read-only" in markdown and "No live calls" in markdown
    assert "| zero | keep_evidence |" in markdown and "$0.0000" in markdown
    assert "| maintainer | reassess_bounded |" in markdown and "$0.000010" in markdown
    assert "| rejected | assess_suite |" in markdown
    assert "3 complete reports; 0 partial reports" in markdown
    assert "Recommendation meanings (advisory)" in markdown

    cli = REPO_ROOT / "bin" / "toolkit"
    cli_proc = subprocess.run(
        [sys.executable, str(cli), "benchmark-upkeep", "--repo", str(root)],
        capture_output=True, text=True, check=True,
    )
    cli_data = json.loads(cli_proc.stdout)
    assert cli_data["totals"] == report["totals"]
    md_proc = subprocess.run(
        [sys.executable, str(cli), "benchmark-upkeep", "--repo", str(root), "--format", "markdown"],
        capture_output=True, text=True, check=True,
    )
    assert md_proc.stdout == markdown


def test_benchmark_upkeep_snapshot_isolation_validation_and_history(tmp_path: Path):
    from lib.toolkit.benchmark_upkeep import build_benchmark_upkeep_report

    # Working-tree edits, untracked files and working-tree symlinks cannot affect committed inventory.
    root = _fixture_upkeep_repo(tmp_path / "snapshot")
    clean = build_benchmark_upkeep_report(root)
    zero_summary = root / "benchmarks" / "reports" / "report-zero" / "summary.json"
    zero_summary.write_text(json.dumps({"grand_total_billed_usd": 9999, "total_trials": 99}), encoding="utf-8")
    untracked = root / "benchmarks" / "reports" / "untracked-report"
    untracked.mkdir()
    (untracked / "report.md").write_text("# untracked\n", encoding="utf-8")
    external = tmp_path / "external.md"
    external.write_text("# external secret-like content\n", encoding="utf-8")
    unknown_report = root / "benchmarks" / "reports" / "report-unknown" / "report.md"
    unknown_report.unlink()
    os.symlink(str(external), unknown_report)
    assert build_benchmark_upkeep_report(root) == clean
    initial = subprocess.check_output(["git", "rev-parse", "HEAD~1"], cwd=root, text=True).strip()
    prior = build_benchmark_upkeep_report(root, rev=initial)
    assert prior["scope"]["revision"] == initial
    assert prior["scope"]["revision_ref"] == initial

    # Root validation rejects missing, non-Git and nested-enclosing paths.
    _cli_failure(tmp_path / "missing", "repository path is not a directory")
    plain = tmp_path / "plain"
    plain.mkdir()
    _cli_failure(plain, "git rev-parse --show-toplevel failed")
    nested_dir = root / "subdir"
    nested_dir.mkdir()
    _cli_failure(nested_dir, "must be the Git checkout root")

    # A committed symlink in evidence paths is rejected.
    symlink_root = _fixture_upkeep_repo(tmp_path / "committed-symlink")
    target = symlink_root / "benchmarks" / "reports" / "report-zero" / "summary.json"
    target.unlink()
    os.symlink(str(external), target)
    _commit_all(symlink_root, "commit symlink", "2026-12-03T00:00:00Z")
    _cli_failure(symlink_root, "must be a regular committed file")

    # Missing or out-of-tree manifest evidence references fail closed.
    for label, bad_evidence, expected in (
        ("missing-dir", "benchmarks/reports/missing-report/report.md", "references missing evidence file"),
        ("missing-file", "benchmarks/reports/report-zero/missing.md", "references missing evidence file"),
        ("out-of-tree", "../outside-evidence.md", "references invalid evidence path"),
    ):
        broken = _fixture_upkeep_repo(tmp_path / label)
        manifest_path = broken / "manifests" / "skill-decisions.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["skills"][0]["qualification"]["evidence"] = [bad_evidence]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        _commit_all(broken, "bad evidence ref", "2026-12-03T00:00:00Z")
        with pytest.raises(ValueError, match=expected):
            build_benchmark_upkeep_report(broken)

    # Malformed archive, setup, run, study and summary records fail closed with clean CLI diagnostics.
    malformed_cases = [
        ("archive-note", lambda r: (r / "site" / "archive.toml").write_text("notes = [1]\n", encoding="utf-8"), "notes[0] must be a table"),
        (
            "archive-run",
            lambda r: (r / "site" / "archive.toml").write_text(
                (r / "site" / "archive.toml").read_text(encoding="utf-8").replace(
                    '[["report-zero", "Zero"]]', '[["report-zero", "Zero"], ["bad-row"]]'
                ), encoding="utf-8",
            ),
            "runs[1] must be [report_id, label]",
        ),
        (
            "archive-setup",
            lambda r: (r / "site" / "archive.toml").write_text(
                (r / "site" / "archive.toml").read_text(encoding="utf-8").replace(
                    '"report-rejected" = ["Shared runner", "configs/shared-runner.txt"]',
                    '"report-rejected" = "not-a-pair"',
                ), encoding="utf-8",
            ),
            "setup for 'report-rejected' must be [label, path]",
        ),
        (
            "summary-scalar",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text("123", encoding="utf-8"),
            "must be an object or array of objects",
        ),
        (
            "summary-trial-row",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"trials": [1]}', encoding="utf-8"
            ),
            "trials[0] must be an object",
        ),
        (
            "summary-arm",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"arms": {"treatment": []}}', encoding="utf-8"
            ),
            "arms.treatment must be an object",
        ),
        (
            "summary-nested-arm",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"arms": {"model": {"treatment": "bad"}}}', encoding="utf-8"
            ),
            "arms.model must be an arm object or nested arm group",
        ),
        (
            "summary-track",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"track1_by_arm": {"a": []}, "track2_by_arm": {}}', encoding="utf-8"
            ),
            "track1_by_arm.a must be an object",
        ),
        (
            "summary-counts",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"counts": {"x": "bad"}}', encoding="utf-8"
            ),
            "counts.x must be a non-negative integer",
        ),
        (
            "study-field",
            lambda r: (
                (r / "site" / "studies").mkdir(),
                (r / "site" / "studies" / "bad.toml").write_text(
                    'report = "report-zero"\ndecision = 123\n', encoding="utf-8"
                ),
            ),
            "site/studies/bad.toml.decision must be a string",
        ),
    ]
    for name, mutate, expected in malformed_cases:
        broken = _fixture_upkeep_repo(tmp_path / name)
        mutate(broken)
        _commit_all(broken, f"malformed {name}", "2026-12-03T00:00:00Z")
        _cli_failure(broken, expected)

    # Field Notes references resolve at family scope; stale archive fragments fail closed.
    fields_root = _fixture_upkeep_repo(tmp_path / "fields")
    manifest_path = fields_root / "manifests" / "skill-decisions.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["skills"][0]["qualification"]["evidence"] = ["site/archive.toml#zero"]
    manifest["skills"][1]["qualification"]["evidence"] = ["site/studies/featured.toml"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    (fields_root / "site" / "studies").mkdir(parents=True)
    (fields_root / "site" / "studies" / "featured.toml").write_text(
        'title = "Featured"\ntopic = "Testing"\npublished = 2026-12-30\n'
        'report = "report-mixed"\ndecision = "Study decision"\ndecision_detail = "Study detail"\n',
        encoding="utf-8",
    )
    _commit_all(fields_root, "field notes links", "2026-12-03T00:00:00Z")
    fields_report = build_benchmark_upkeep_report(fields_root)
    families = {entry["id"]: entry for entry in fields_report["families"]}
    reports = {entry["id"]: entry for entry in fields_report["reports"]}
    zero_family = families["zero"]
    assert "fixture-qualified" in zero_family["decisions"]["qualification_ids"]
    assert zero_family["last_decision_informed"]["ids"] == ["fixture-qualified"]
    assert zero_family["disposition"]["action"] == "keep_evidence"
    assert reports["report-zero"]["decision"]["qualification_decisions"] == []
    study_family = families["study/featured"]
    assert "fixture-maintainer" in study_family["decisions"]["qualification_ids"]
    assert study_family["last_decision_informed"]["ids"] == ["fixture-maintainer"]
    assert study_family["disposition"]["action"] == "reassess_bounded"

    stale = _fixture_upkeep_repo(tmp_path / "stale-field-notes")
    stale_manifest_path = stale / "manifests" / "skill-decisions.json"
    stale_manifest = json.loads(stale_manifest_path.read_text(encoding="utf-8"))
    stale_manifest["skills"][0]["qualification"]["evidence"] = ["site/archive.toml#missing-note"]
    stale_manifest_path.write_text(json.dumps(stale_manifest), encoding="utf-8")
    _commit_all(stale, "stale fragment", "2026-12-03T00:00:00Z")
    _cli_failure(stale, "references missing Field Notes note")

    # Shallow history is marked incomplete rather than presented as known upkeep.
    shallow = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", f"file://{root}", str(shallow)],
        check=True,
    )
    shallow_report = build_benchmark_upkeep_report(shallow)
    shallow_zero = next(entry for entry in shallow_report["reports"] if entry["id"] == "report-zero")
    assert shallow_zero["development_upkeep"]["recorded_changes"]["status"] == "unknown"
    assert "shallow" in shallow_zero["development_upkeep"]["recorded_changes"]["basis"]
    assert shallow_report["totals"]["development_upkeep"]["git_history_status"] == "incomplete"

    # First-parent merge commits contribute their changed report files to the proxy.
    merge_root = tmp_path / "merge-history"
    (merge_root / "manifests").mkdir(parents=True)
    manifest = _fixture_qualification_manifest()
    (merge_root / "manifests" / "skill-decisions.json").write_text(json.dumps(manifest), encoding="utf-8")
    (merge_root / "docs").mkdir()
    (merge_root / "docs" / "SKILL_EVAL_LEDGER.md").write_text("# doc\n", encoding="utf-8")
    merge_report = merge_root / "benchmarks" / "reports" / "merge-report"
    merge_report.mkdir(parents=True)
    (merge_report / "report.md").write_text("# merge report\n", encoding="utf-8")
    _commit_all(merge_root, "initial", "2026-12-01T00:00:00Z", init=True)
    subprocess.run(["git", "checkout", "-q", "-b", "feature"], cwd=merge_root, check=True)
    with (merge_report / "report.md").open("a", encoding="utf-8") as handle:
        handle.write("branch change\n")
    _commit_all(merge_root, "branch", "2026-12-02T00:00:00Z")
    subprocess.run(["git", "checkout", "-q", "main"], cwd=merge_root, check=True)
    merge_env = dict(os.environ, GIT_AUTHOR_DATE="2026-12-03T00:00:00Z", GIT_COMMITTER_DATE="2026-12-03T00:00:00Z")
    subprocess.run(
        ["git", "merge", "-q", "--no-ff", "feature", "-m", "merge feature"],
        cwd=merge_root, check=True, env=merge_env,
    )
    merged = build_benchmark_upkeep_report(merge_root)
    merged_entry = next(entry for entry in merged["reports"] if entry["id"] == "merge-report")
    assert merged_entry["development_upkeep"]["recorded_changes"]["status"] == "known"
    assert merged_entry["development_upkeep"]["recorded_changes"]["commits_touching_evidence"] == 2
    assert merged_entry["development_upkeep"]["recorded_changes"]["post_publication_commits"] == 1


def _tiny_upkeep_root(root: Path, summaries: dict[str, dict | None]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifests").mkdir()
    manifest = _fixture_qualification_manifest()
    for collection in ("skills", "agents", "mcp_servers"):
        for entry in manifest[collection]:
            entry["qualification"]["evidence"] = ["docs/SKILL_EVAL_LEDGER.md"]
    (root / "manifests" / "skill-decisions.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "SKILL_EVAL_LEDGER.md").write_text("# doc\n", encoding="utf-8")
    for name, summary in summaries.items():
        directory = root / "benchmarks" / "reports" / name
        directory.mkdir(parents=True)
        (directory / "report.md").write_text("# report\n", encoding="utf-8")
        if summary is not None:
            (directory / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    _commit_all(root, "tiny evidence", init=True)
    return root


def test_benchmark_upkeep_partial_costs_trials_suite_freeze_and_same_day_decisions(tmp_path: Path):
    from lib.toolkit.benchmark_upkeep import build_benchmark_upkeep_report, render_benchmark_upkeep_markdown

    partial = _tiny_upkeep_root(
        tmp_path / "partial",
        {"partial-zero": {"trials": [{"billed_usd": 0.0}, {"outcome": "pass"}]}},
    )
    report = build_benchmark_upkeep_report(partial)
    entry = report["reports"][0]
    assert entry["inference"]["status"] == "partial"
    assert entry["inference"]["estimated_usd"] == 0.0
    inference = report["totals"]["inference"]
    assert inference["reports_with_known_total"] == 0
    assert inference["reports_with_partial_total"] == 1
    assert inference["partial_recorded_usd"] == 0.0
    assert inference["explicit_zero_cost_reports"] == []
    assert inference["partial_cost_reports"] == ["partial-zero"]
    assert inference["unknown_cost_reports"] == []
    assert "0 complete reports; 1 partial reports record $0.0000 subtotal" in render_benchmark_upkeep_markdown(report)

    all_unknown = _tiny_upkeep_root(tmp_path / "unknown-trials", {"only": {"model": "provider/m#high"}})
    report_unknown = build_benchmark_upkeep_report(all_unknown)
    assert report_unknown["reports"][0]["inference"]["trials"] is None
    assert report_unknown["families"][0]["inference"]["trials"] is None
    assert report_unknown["totals"]["inference"]["trials_where_recorded"] is None

    zero_trials = _tiny_upkeep_root(tmp_path / "zero-trials", {"only": {"total_trials": 0}})
    report_zero = build_benchmark_upkeep_report(zero_trials)
    assert report_zero["reports"][0]["inference"]["trials"] == 0
    assert report_zero["families"][0]["inference"]["trials"] == 0
    assert report_zero["totals"]["inference"]["trials_where_recorded"] == 0

    cost_cases = _tiny_upkeep_root(
        tmp_path / "cost-cases",
        {
            "derived": {"arms": {"a": {"avg_cost_usd": 1.0, "scored": 2}}},
            "declared": {"total_trials": 3, "trials": [{"billed_usd": 1.0}]},
            "flagged": {"trials": [
                {"billed_usd": 1.0, "unpriced_models": ["provider/model"]}, {"billed_usd": 2.0}
            ]},
            "flagged-summary": {
                "grand_total_billed_usd": 1.0,
                "integrity_errors": ["Unpriced model(s) ['provider/model'] in arm/task"],
            },
        },
    )
    cost_reports = {e["id"]: e for e in build_benchmark_upkeep_report(cost_cases)["reports"]}
    derived = cost_reports["derived"]["inference"]
    assert derived["status"] == "partial" and derived["estimated_usd"] == 2.0
    assert any("derived from scored-only" in note for note in derived["notes"])
    declared = cost_reports["declared"]["inference"]
    assert declared["status"] == "partial" and declared["trials"] == 3
    assert any("1 of 3 declared attempts" in note for note in declared["notes"])
    flagged = cost_reports["flagged"]["inference"]
    assert flagged["status"] == "partial" and flagged["estimated_usd"] == 2.0
    assert any("no usable cost" in note for note in flagged["notes"])
    flagged_summary = cost_reports["flagged-summary"]["inference"]
    assert flagged_summary["status"] == "partial" and flagged_summary["estimated_usd"] == 1.0
    assert any("integrity_errors" in note for note in flagged_summary["notes"])

    unrecognized = _tiny_upkeep_root(
        tmp_path / "unrecognized-regressions", {"unrecognized": {"mystery_key": True}}
    )
    unrecognized_report = build_benchmark_upkeep_report(unrecognized)
    assert unrecognized_report["reports"][0]["regressions_caught"]["status"] == "unknown"
    assert unrecognized_report["reports"][0]["regressions_caught"]["count"] is None

    same_day = tmp_path / "same-day"
    (same_day / "manifests").mkdir(parents=True)
    manifest = _fixture_qualification_manifest()
    manifest["agents"], manifest["mcp_servers"] = [], []
    manifest["skills"] = manifest["skills"][:2]
    summaries = {
        "alpha": {"timestamp": "2026-12-01T00:00:00Z", "arms": {"a": {"total_billed_usd": 1.0, "scored": 1}}},
        "beta": {"arms": {"a": {"total_billed_usd": 2.0, "scored": 1}}},
    }
    for name, qualification in zip(("alpha", "beta"), manifest["skills"]):
        qualification["id"] = name
        qualification["qualification"]["evidence"] = [f"benchmarks/reports/{name}/report.md"]
        directory = same_day / "benchmarks" / "reports" / name
        directory.mkdir(parents=True)
        (directory / "report.md").write_text("# report\n", encoding="utf-8")
        (directory / "summary.json").write_text(json.dumps(summaries[name]), encoding="utf-8")
    (same_day / "manifests" / "skill-decisions.json").write_text(json.dumps(manifest), encoding="utf-8")
    (same_day / "site").mkdir()
    (same_day / "site" / "archive.toml").write_text(
        'published = 2026-12-30\nrevision = "0000000000000000000000000000000000000000"\n'
        '[[notes]]\nnumber = 1\nslug = "same"\ntitle = "Same"\ntopic = "Test"\n'
        'decision = "Grouped"\ndecision_detail = "Same day"\n'
        'runs = [["alpha", "Alpha"], ["beta", "Beta"]]\n',
        encoding="utf-8",
    )
    _commit_all(same_day, "same day", init=True)
    same_report = build_benchmark_upkeep_report(same_day)
    family = same_report["families"][0]
    last = family["last_decision_informed"]
    assert last["status"] == "known" and last["date"] == "2026-12-30"
    assert last["ids"] == ["alpha", "beta"]
    assert last["states"] == ["maintainer_exception", "qualified"]
    assert family["inference"]["known_estimated_usd"] == 3.0
    assert family["inference"]["partial_recorded_usd"] is None
    # In incomplete (shallow) history, beta has no timestamp and cannot outrank dated alpha for latest cost.
    same_shallow = tmp_path / "same-shallow"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", f"file://{same_day}", str(same_shallow)],
        check=True,
    )
    shallow_family = build_benchmark_upkeep_report(same_shallow)["families"][0]
    assert shallow_family["estimated_savings"]["latest_recorded_run_cost"] == {
        "report": "alpha", "usd": 1.0, "status": "known"
    }

    # Explicit suite-level evidence can report a freeze; capability rejection alone cannot.
    frozen = _tiny_upkeep_root(tmp_path / "frozen", {"suite-frozen": {"model": "provider/m#high"}})
    (frozen / "site").mkdir()
    (frozen / "site" / "archive.toml").write_text(
        'published = 2026-12-30\nrevision = "0000000000000000000000000000000000000000"\n'
        '[[notes]]\nnumber = 1\nslug = "frozen"\ntitle = "Frozen"\ntopic = "Test"\n'
        'decision = "Explicit suite freeze"\ndecision_detail = "Explicit evidence"\n'
        'suite_disposition = "freeze"\nruns = [["suite-frozen", "Frozen"]]\n',
        encoding="utf-8",
    )
    _commit_all(frozen, "explicit freeze", "2026-12-02T00:00:00Z")
    frozen_report = build_benchmark_upkeep_report(frozen)
    assert frozen_report["families"][0]["disposition"]["action"] == "freeze_evidence"
    assert frozen_report["families"][0]["disposition"]["advisory"] is True
    assert "explicit suite-level evidence" in frozen_report["families"][0]["disposition"]["basis"][0]
    assert frozen_report["reports"][0]["disposition"]["action"] == "freeze_evidence"

    nested = _tiny_upkeep_root(tmp_path / "nested", {"parent": {"model": "provider/m#high"}, "parent/child": None})
    nested_report = build_benchmark_upkeep_report(nested)
    nested_by_id = {entry["id"]: entry for entry in nested_report["reports"]}
    assert nested_by_id["parent/child"]["family"] == "parent"
    assert nested_by_id["parent/child"]["decision"]["field_notes"] is None
    assert nested_report["families"][0]["runs"] == ["parent", "parent/child"]
    assert nested_report["families"][0]["disposition"]["action"] == "needs_decision_link"

    unpriced = _tiny_upkeep_root(
        tmp_path / "unpriced",
        {
            "grand": {"grand_total_billed_usd": 0.0, "unpriced_trigger_attempts": [{"task": "T1"}]},
            "trials": {"trials": [{"billed_usd": 1.0}], "unpriced_trigger_attempts": [{"task": "T1"}]},
            "track": {
                "track1_by_arm": {"a": {"total_billed_usd": 1.0, "valid_n": 1}},
                "track2_by_arm": {"a": {"total_combined_usd": 0.0, "valid_n": 1}},
                "unpriced_trigger_attempts": [{"task": "T1"}],
            },
            "arms": {
                "arms": {"a": {"total_billed_usd": 1.0, "scored": 1}},
                "unpriced_trigger_attempts": [{"task": "T1"}],
            },
        },
    )
    unpriced_report = build_benchmark_upkeep_report(unpriced)
    for item in unpriced_report["reports"]:
        assert item["inference"]["status"] == "partial"
        assert any("unpriced" in note for note in item["inference"]["notes"])
    assert unpriced_report["totals"]["inference"]["explicit_zero_cost_reports"] == []
    assert set(unpriced_report["totals"]["inference"]["partial_cost_reports"]) == {
        "grand", "trials", "track", "arms"
    }
    assert unpriced_report["totals"]["inference"]["reports_with_known_total"] == 0

    incomplete = _tiny_upkeep_root(
        tmp_path / "incomplete-arms",
        {"arms-gap": {"arms": {"control": {"total_billed_usd": 0, "scored": 1}, "treatment": {}}}},
    )
    gap = build_benchmark_upkeep_report(incomplete)["reports"][0]
    assert gap["inference"]["status"] == "partial"
    assert gap["inference"]["estimated_usd"] == 0.0
    assert any("arms have no total cost" in note for note in gap["inference"]["notes"])

    partial_signal = _tiny_upkeep_root(
        tmp_path / "partial-signal", {"partial-signal": {"unknown_shape": True}}
    )
    manifest_path = partial_signal / "manifests" / "skill-decisions.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["agents"][1]["qualification"]["evidence"] = ["benchmarks/reports/partial-signal/report.md"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    _commit_all(partial_signal, "linked partial signal", "2026-12-02T00:00:00Z")
    partial_signal_report = build_benchmark_upkeep_report(partial_signal)
    assert partial_signal_report["reports"][0]["regressions_caught"]["status"] == "partial"
    assert partial_signal_report["families"][0]["regressions_caught"]["status"] == "partial"
    assert "1 partial" in render_benchmark_upkeep_markdown(partial_signal_report)

    mixed_family = _tiny_upkeep_root(
        tmp_path / "mixed-family",
        {
            "known-cost": {"arms": {"a": {"total_billed_usd": 1.0, "scored": 1}}},
            "unknown-cost": {"model": "provider/m#high"},
        },
    )
    (mixed_family / "site").mkdir()
    (mixed_family / "site" / "archive.toml").write_text(
        'published = 2026-12-30\nrevision = "0000000000000000000000000000000000000000"\n'
        '[[notes]]\nnumber = 1\nslug = "mixed"\ntitle = "Mixed"\ntopic = "Test"\n'
        'decision = "Keep partial visible"\ndecision_detail = "Unknown member"\n'
        'runs = [["known-cost", "Known"], ["unknown-cost", "Unknown"]]\n',
        encoding="utf-8",
    )
    _commit_all(mixed_family, "add archive", "2026-12-02T00:00:00Z")
    mixed_report = build_benchmark_upkeep_report(mixed_family)
    mixed_entry = mixed_report["families"][0]
    assert mixed_entry["inference"]["status"] == "partial"
    assert mixed_entry["inference"]["known_estimated_usd"] == 1.0
    assert mixed_entry["inference"]["partial_recorded_usd"] is None
    assert "$1.0000 (partial; 1 unknown report)" in render_benchmark_upkeep_markdown(mixed_report)


def test_benchmark_upkeep_real_repository_evidence_and_cli():
    from lib.toolkit.benchmark_upkeep import build_benchmark_upkeep_report

    report = build_benchmark_upkeep_report(REPO_ROOT)
    assert report["schema_version"] == 1
    assert report["scope"]["live_calls"] == "none"
    assert report["scope"]["manual_entry_required"] is False
    assert report["scope"]["recommendations_advisory"] is True
    assert report["scope"]["revision"] == subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True
    ).strip()
    assert report["totals"]["reports"] > 60
    assert report["totals"]["families"] >= 18
    reports = {entry["id"]: entry for entry in report["reports"]}
    families = {entry["id"]: entry for entry in report["families"]}

    reviewer = reports["reviewer-unbounded-eval"]
    assert reviewer["inference"]["status"] == "known"
    assert reviewer["inference"]["estimated_usd"] > 0
    assert reviewer["inference"]["trials"] == 60
    assert {item["id"] for item in reviewer["decision"]["qualification_decisions"]} == {
        "reviewer", "security-reviewer",
    }
    assert reviewer["disposition"]["action"] == "keep_evidence"
    assert reviewer["regressions_caught"]["status"] == "known"
    assert reviewer["regressions_caught"]["count"] == 0

    ui = reports["ui-clarity"]
    assert ui["inference"]["status"] == "unknown" and ui["inference"]["estimated_usd"] is None
    assert ui["inference"]["models"] == ["openai/gpt-6-luna#high", "openai/gpt-6.2-sol#high"]
    assert ui["disposition"]["action"] == "reassess_bounded"
    assert ui["decision"]["qualification_decisions"][0]["state"] == "maintainer_exception"
    ui_copy = reports["ui-clarity/copy-pass-study"]
    assert ui_copy["family"] == "ui-clarity"
    assert ui_copy["inference"]["estimated_usd"] is None
    assert any(
        item.get("signal") == "improvement_threshold_not_met"
        for item in ui_copy["regressions_caught"]["items"]
    )
    assert ui_copy["disposition"]["action"] == "reassess_bounded"

    issue44 = reports["issue-44-scope-guidance"]
    assert issue44["disposition"]["action"] == "needs_decision_link"
    assert issue44["inference"]["estimated_usd"] is None
    assert issue44["regressions_caught"]["status"] == "unknown"
    assert issue44["regressions_caught"]["count"] is None

    # Leadership cost coverage and explicit failure flags are decoded.
    lead_six = reports["lead-six-arm"]
    assert lead_six["inference"]["status"] == "partial"
    assert lead_six["inference"]["trials"] == 388
    assert any("216 of 388 declared attempts" in note for note in lead_six["inference"]["notes"])
    assert any(
        item.get("signal") == "qualification_gate_failed" and item.get("field") == "compact_qualifies"
        for item in lead_six["regressions_caught"]["items"]
    )
    lead_confirm = reports["lead-confirmation"]
    assert lead_confirm["inference"]["status"] == "partial"
    assert lead_confirm["inference"]["trials"] == 328
    assert any("156 of 328 declared attempts" in note for note in lead_confirm["inference"]["notes"])
    assert any(note.endswith("unpriced") for note in lead_confirm["inference"]["notes"])
    assert any(
        item.get("signal") == "infrastructure_errors" and item.get("field") == "infra" and item.get("count") == 1
        for item in lead_confirm["regressions_caught"]["items"]
    )
    assert any(
        item.get("signal") == "qualification_gate_failed"
        for item in lead_confirm["regressions_caught"]["items"]
    )

    # Recorded model routes survive map-shaped summary fields.
    assert reports["track-a-full-25"]["inference"]["models"] == [
        "github-copilot/gpt-6-luna#high", "github-copilot/gpt-6.1-terra#medium",
        "github-copilot/gpt-6.2-sol#high",
    ]
    assert reports["track-b-complete"]["inference"]["models"] == [
        "github-copilot/gpt-6-luna#high", "github-copilot/gpt-6.1-terra#medium",
        "github-copilot/gpt-6.2-sol#high", "github-copilot/gpt-6.2-sol#xhigh",
    ]
    assert reports["path-a-verify-bounded"]["inference"]["models"] == [
        "github-copilot/claude-opus-5.5#medium", "github-copilot/gpt-6.2-sol#high",
    ]
    assert reports["lead-six-arm"]["inference"]["models"] == [
        "github-copilot/gpt-6-luna#high", "github-copilot/gpt-6.2-sol#high",
        "openai/gpt-6-luna#high", "openai/gpt-6.2-sol#high",
    ]
    assert reports["hosted-review-policy-eval"]["inference"]["models"] == [
        "github-copilot/claude-opus-5.5#medium", "github-copilot/claude-sonnet-5.5#high",
        "github-copilot/gpt-6-luna#high", "github-copilot/gpt-6.2-sol#high",
    ]

    # Advisory recommendations require explicit suite-level freeze evidence.
    assert families["lean-delegation"]["disposition"]["action"] == "assess_suite"
    assert families["research-skills"]["disposition"]["action"] == "assess_suite"
    assert families["explicit-leadership"]["disposition"]["action"] == "reassess_bounded"
    assert families["ui-clarity"]["disposition"]["action"] == "reassess_bounded"
    assert families["documentation-tool-overhead"]["disposition"]["action"] == "reassess_bounded"
    assert families["study/docs-access"]["disposition"]["action"] == "reassess_bounded"
    assert families["study/review-checklist"]["disposition"]["action"] == "keep_evidence"
    assert families["milestone-handoff"]["disposition"]["action"] == "keep_evidence"
    assert all(family["disposition"]["advisory"] is True for family in report["families"])
    assert all(family["disposition"]["action"] != "freeze_evidence" for family in report["families"])

    totals = report["totals"]
    assert totals["inference"]["known_estimated_usd"] is not None
    assert totals["inference"]["reports_with_unknown_total"] > 0
    assert totals["estimated_savings"]["known_reports"] + totals["estimated_savings"]["unknown_reports"] == totals["reports"]
    assert totals["development_upkeep"]["active_agent_effort_recorded"] is False
    for family in report["families"]:
        assert family["development_upkeep"]["active_agent_effort"]["status"] == "unknown"
        assert family["development_upkeep"]["active_agent_effort"]["minutes"] is None
        savings = family["estimated_savings"]
        assert (savings["usd"] is None) == (savings["status"] == "unknown")
    for entry in report["reports"]:
        for key in ("report", "summary"):
            relative = entry["paths"][key]
            if relative:
                assert (REPO_ROOT / relative).is_file()

    cli = REPO_ROOT / "bin" / "toolkit"
    proc = subprocess.run(
        [sys.executable, str(cli), "benchmark-upkeep"],
        capture_output=True, text=True, check=True,
    )
    assert json.loads(proc.stdout)["schema_version"] == 1
    md = subprocess.run(
        [sys.executable, str(cli), "benchmark-upkeep", "--format", "markdown"],
        capture_output=True, text=True, check=True,
    )
    assert "Benchmark upkeep summary" in md.stdout
    assert "Estimated savings:" in md.stdout and "unknown (not zero)" in md.stdout
    assert "Recommendation meanings (advisory)" in md.stdout
    assert "freeze_evidence" in md.stdout and "assess_suite" in md.stdout
