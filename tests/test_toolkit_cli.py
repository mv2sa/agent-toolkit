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
from lib.toolkit.installer import (  # noqa: E402
    ToolkitPaths,
    attach_profile,
    detach_profile,
    install_toolkit,
    render_opencode_config,
    rollback_toolkit,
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
        '// local overlay\n{"mcp": {"servers": {"ctx": {"url": "https://user:secret@example.com"}}}}\n',
        encoding="utf-8",
    )
    os.chmod(paths.machine_overlay_file, 0o600)

    # Install from immutable git archive
    res = install_toolkit(src_repo, paths, ref="v0.1.0")
    rel_dir = Path(res["release_dir"])
    assert not (rel_dir / ".git").exists()
    assert (rel_dir.stat().st_mode & 0o222) == 0, "Release dir must be read-only"

    # Rendered opencode.json must be 0600 and merge overlay cleanly
    cfg_path = paths.opencode_config_dir / "opencode.json"
    assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600
    rendered = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert rendered["model"] == "github-copilot/gpt-6.2-sol#high"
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

    # Drift detection blocks silent overwrite on render without --force
    cfg_path.write_text('{"manual_drift": true}\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="local drift"):
        render_opencode_config(paths)
    doc_drift = run_doctor(paths, check_opencode_cli=False)
    assert not doc_drift["ok"]

    # Rollback restores original symlink target faithfully & preserves unrelated service-prod.json
    rb = rollback_toolkit(paths, res["backup_id"])
    assert rb["rolled_back_to"] == res["backup_id"]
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
    conn.commit()
    conn.close()

    # Make DB and parent dir strictly read-only to prove zero write attempts (no wal_checkpoint!)
    os.chmod(db_path, 0o444)
    try:
        out = export_readonly_telemetry(db_path, days=30)
        assert out["present"] is True
        assert out["totals"]["assistant_steps"] == 1
        assert out["totals"]["cache_hit_rate"] == 0.9
        raw = json.dumps(out)
        assert synth_tok not in raw
        assert "PRIVATE USER PROMPT" not in raw
    finally:
        os.chmod(db_path, 0o644)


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

    for bad_profile in ("nonexistent", "../core", "a/b"):
        bad = subprocess.run(
            [sys.executable, str(cli), "--home", str(fake_home), "attach", "--profile", bad_profile, str(bl_repo)],
            capture_output=True,
            text=True,
        )
        assert bad.returncode == 2
        assert "Unknown skill profile" in bad.stderr


