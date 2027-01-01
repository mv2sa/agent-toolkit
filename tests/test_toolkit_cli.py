"""Offline deterministic tests for bin/toolkit installer, render, attach/detach, doctor, telemetry & rollback."""

from __future__ import annotations

import builtins
import contextlib
import errno
import io
import json
import os
import re
import runpy
import shutil
import sqlite3
import stat
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

import sys

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lib.toolkit.config_merge import redact_value, sha256_file, strip_jsonc  # noqa: E402
from lib.toolkit.doctor import run_doctor  # noqa: E402
from lib.toolkit.qualifications import QUALIFICATION_STATES, resolve_manifest_path  # noqa: E402
from lib.toolkit.installer import (  # noqa: E402
    ToolkitPaths,
    _matches_snapshot,
    _snapshot_target,
    attach_profile,
    clear_agent_model,
    detach_profile,
    install_toolkit,
    list_agent_models,
    list_profiles,
    render_opencode_config,
    rollback_toolkit,
    set_agent_model,
    set_installation_profile,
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


def test_installation_profile_cli_lifecycle_and_worktree_overlap(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    cli = [sys.executable, str(REPO_ROOT / "bin/toolkit"), "--home", str(paths.home)]

    def run(*args):
        return subprocess.run([*cli, *args], capture_output=True, text=True, check=True)

    custom_source = str(tmp_path / "custom-skills")
    paths.machine_overlay_file.parent.mkdir(parents=True)
    paths.machine_overlay_file.write_text(json.dumps({"skills": [custom_source]}), encoding="utf-8")
    installed = run("install", "--source", str(src))
    assert "toolkit profile list" in installed.stderr
    assert "profile" in run("--help").stdout
    assert "{list,enable,disable}" in run("profile", "--help").stdout

    def ui_profile():
        return next(
            p for p in json.loads(run("profile", "list").stdout)["profiles"] if p["id"] == "ui"
        )

    location = paths.profile_registry / "ui"
    public_skill = paths.opencode_config_dir / "skills/ui-clarity"
    config = paths.opencode_config_dir / "opencode.json"
    config_before = config.read_bytes()
    assert json.loads(config_before)["skills"] == [str(paths.profile_registry), custom_source]
    state_before = paths.state_file.read_bytes()
    assert not location.is_symlink()
    assert not ui_profile()["installation_enabled"]
    assert ui_profile()["skills"][0]["id"] == "ui-clarity"
    assert "user-facing UI" in ui_profile()["skills"][0]["description"]
    assert ui_profile()["attached_checkouts"] == []
    assert "ui-clarity" not in run_doctor(paths, repo=src, check_opencode_cli=False)["info"]["effective_skills"]

    attach_profile(paths, src, "ui")
    local_link = src / ".opencode/skills/ui-clarity"
    local_target = os.readlink(local_link)
    attachments_before = paths.attachments_file.read_bytes()
    result = json.loads(run("profile", "enable", "ui").stdout)
    assert result["scope"] == "installation" and result["enabled"] is True
    assert result["undo"] == "toolkit profile disable ui"
    assert ui_profile()["installation_enabled"]
    assert ui_profile()["attached_checkouts"] == [str(src)]
    assert (location / "ui-clarity").resolve() == local_link.resolve()
    assert not public_skill.exists()
    run("profile", "enable", "ui")
    assert paths.state_file.read_bytes() == state_before
    assert config.read_bytes() == config_before

    worktree = tmp_path / "fresh-worktree"
    subprocess.run(["git", "-C", str(src), "worktree", "add", "-q", "--detach", str(worktree)], check=True)
    assert not (worktree / ".opencode/skills/ui-clarity").exists()
    for repo in (src, worktree):
        doctor = run_doctor(paths, repo=repo, check_opencode_cli=False)
        assert doctor["ok"], doctor["issues"]
        assert doctor["info"]["effective_skills"].count("ui-clarity") == 1
        assert doctor["info"]["installation_profile_skills"] == ["ui-clarity"]

    first_release = paths.current_link.resolve()
    subprocess.run(["git", "-C", str(src), "commit", "--allow-empty", "-qm", "Upgrade"], check=True)
    upgrade = install_toolkit(src, paths)
    assert paths.current_link.resolve() != first_release
    assert (location / "ui-clarity").resolve() == paths.current_link.resolve() / "skills/profiles/ui/ui-clarity"
    assert ui_profile()["installation_enabled"]
    rollback_toolkit(paths, upgrade["backup_id"])
    assert paths.current_link.resolve() == first_release
    assert ui_profile()["installation_enabled"]

    run("profile", "disable", "ui")
    run("profile", "disable", "ui")
    assert not location.is_symlink()
    assert not ui_profile()["installation_enabled"]
    assert not public_skill.exists()
    assert os.readlink(local_link) == local_target
    assert paths.attachments_file.read_bytes() == attachments_before
    assert "ui-clarity" not in run_doctor(paths, repo=worktree, check_opencode_cli=False)["info"]["effective_skills"]
    assert "ui-clarity" in run_doctor(paths, repo=src, check_opencode_cli=False)["info"]["effective_skills"]

    run("profile", "enable", "ui")
    uninstall_toolkit(paths)
    assert not location.is_symlink()
    assert local_link.is_symlink()


def test_installation_profile_preserves_unowned_and_drifted_skills(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    public_skill = paths.opencode_config_dir / "skills/ui-clarity"
    public_skill.mkdir()
    user_file = public_skill / "SKILL.md"
    user_file.write_text("User skill.\n", encoding="utf-8")
    assert any("leaked into global skills" in issue for issue in run_doctor(paths, check_opencode_cli=False)["issues"])

    set_installation_profile(paths, "ui", enabled=True)
    accidental = src / ".opencode/skills/ui-clarity"
    accidental.parent.mkdir(parents=True)
    accidental.symlink_to(public_skill)
    issues = run_doctor(paths, repo=src, check_opencode_cli=False)["issues"]
    assert any("Duplicate skill IDs" in issue for issue in issues)
    assert any("leaked into an unmanaged skill path" in issue for issue in issues)
    accidental.unlink()

    flat_skill = public_skill.with_name("ui-clarity.md")
    flat_skill.write_text("Unmanaged flat skill.\n", encoding="utf-8")
    issues = run_doctor(paths, check_opencode_cli=False)["issues"]
    assert any("Duplicate skill IDs" in issue for issue in issues)
    assert any(str(flat_skill) in issue for issue in issues)

    link = paths.profile_registry / "ui"
    link.unlink()
    link.symlink_to(public_skill)
    before = paths.state_file.read_bytes()
    issues = run_doctor(paths, check_opencode_cli=False)["issues"]
    assert any("drifted entry in the private profile registry" in issue for issue in issues)
    with pytest.raises(RuntimeError, match="Unowned or drifted"):
        set_installation_profile(paths, "ui", enabled=False)
    assert os.readlink(link) == str(public_skill)
    assert paths.state_file.read_bytes() == before
    with pytest.raises(RuntimeError, match="Unowned or drifted"):
        install_toolkit(src, paths)
    with pytest.raises(RuntimeError, match="Unowned or drifted"):
        uninstall_toolkit(paths)
    assert os.readlink(link) == str(public_skill)

    link.unlink()
    set_installation_profile(paths, "ui", enabled=True)
    uninstall_toolkit(paths)
    assert user_file.read_text(encoding="utf-8") == "User skill.\n"
    assert flat_skill.read_text(encoding="utf-8") == "Unmanaged flat skill.\n"


def test_profiles_reject_release_paths_outside_the_installation(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    set_installation_profile(paths, "ui", enabled=True)
    state = json.loads(paths.state_file.read_text(encoding="utf-8"))
    state["release_dir"] = str(src)
    paths.state_file.write_text(json.dumps(state), encoding="utf-8")

    def check_drift(message):
        doctor = run_doctor(paths, check_opencode_cli=False)
        assert not doctor["ok"]
        assert doctor["issues"] == [message]
        assert "installation_profile_skills" not in doctor["info"]
        with pytest.raises(RuntimeError, match=message.replace(".", r"\.")):
            list_profiles(paths)
        with pytest.raises(RuntimeError, match=message.replace(".", r"\.")):
            set_installation_profile(paths, "ui", enabled=False)

    check_drift("Current release does not match the release recorded in state.json.")
    paths.current_link.unlink()
    paths.current_link.symlink_to(src)
    check_drift("Current release must point to a directory inside Toolkit's releases directory.")
    assert (paths.profile_registry / "ui").is_symlink()


class _Killed(BaseException):
    """Stands in for SIGKILL: once raised, no later filesystem change happens either."""


class _InterruptedWrites:
    """Count filesystem changes and stop a command after `after` of them.

    A file whose opening is stopped is left empty, as when the disk fills up between opening and writing.
    "kill" refuses every later change, so cleanup handlers cannot run. "fail" refuses one change, like a full disk.
    """

    CALLS = ("replace", "rename", "symlink", "unlink", "remove", "mkdir", "rmdir")

    def __init__(self, monkeypatch, after: int | None = None, mode: str = "kill"):
        self.monkeypatch, self.after, self.mode, self.count = monkeypatch, after, mode, 0

    def _wrap(self, real, changes=lambda *args, **kwargs: True):
        def call(*args, **kwargs):
            if not changes(*args, **kwargs):
                return real(*args, **kwargs)
            position, self.count = self.count, self.count + 1
            if position == self.after and real is self.real_open:
                real(*args, **kwargs).close()
            if self.mode == "kill" and self.after is not None and position >= self.after:
                raise _Killed
            if self.mode == "fail" and position == self.after:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(*args, **kwargs)
        return call

    def __enter__(self):
        self.patch = self.monkeypatch.context()
        patch = self.patch.__enter__()
        self.real_open = None
        for name in self.CALLS:
            patch.setattr(os, name, self._wrap(getattr(os, name)))
        self.real_open = io.open
        patch.setattr(io, "open", self._wrap(io.open, lambda file, mode="r", *_, **__: set(mode) & set("wax+")))
        return self

    def __exit__(self, *exc):
        return self.patch.__exit__(*exc)


_USER_TEXT = ("My instructions.\n", '{"mine": true}\n', "My notes.\n", "My own skill.\n")
_TOOLKIT_LITTER = re.compile(r"(^|/)\.(toolkit-|restore-|[^/]+\.tmp\.\d+|opencode\.json\.\w{8}$)[^/]*(/|$)")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _interruption_fixture(root: Path, operation: str, extra_backup_paths: tuple[Path, ...] = ()):
    """Build a small installation that stops just before `operation`, and return it with the commands to run."""
    src, checkout, paths = root / "src", root / "checkout", ToolkitPaths.from_env(root / "home")
    config = paths.opencode_config_dir

    def commit(message):
        for args in (["add", "-A"], ["-c", "user.name=CI", "-c", "user.email=ci@local", "commit", "-qm", message]):
            subprocess.run(["git", "-C", str(src), *args], check=True)

    for repo in (src, checkout):
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _write(src / "global/AGENTS.md", "Toolkit v1.\n")
    _write(src / "skills/core/kept/SKILL.md", "Kept.\n")
    _write(src / "skills/core/retired/SKILL.md", "Retired in v2.\n")
    _write(src / "skills/profiles/ui/ui-skill/SKILL.md", "UI.\n")
    _write(src / "skills/profiles/other/other-skill/SKILL.md", "Other.\n")
    _write(src / "configs/base.jsonc", '{"version": 1}\n')
    _write(src / "agents/reviewer.md", "---\ndescription: Reviews.\n---\n")
    commit("v1")
    for rel, text in zip(("AGENTS.md", "opencode.json", "notes.txt", "skills/added/SKILL.md"), _USER_TEXT):
        _write(config / rel, text)
    if operation == "rollback to linked config":
        (config / "opencode.json").rename(paths.home / "dotfiles.json")
        (config / "opencode.json").symlink_to(paths.home / "dotfiles.json")
    for name in ("one", "two"):
        _write(root / "extra" / name, "Backed up.\n")
    _write(checkout / ".git/info/exclude", "my-scratch-folder\n")

    backups = []
    commands = {
        "install": lambda: backups.append(install_toolkit(
            src, paths, extra_backup_paths=[root / "extra", *extra_backup_paths]
        )["backup_id"]),
        "install from folder": lambda: install_toolkit(src, paths, allow_working_tree=True),
        "rollback": lambda: rollback_toolkit(paths),
        "rollback to first": lambda: rollback_toolkit(paths, backups[0]),
        "rollback to linked config": lambda: rollback_toolkit(paths, backups[0]),
        "rollback after uninstall": lambda: rollback_toolkit(paths),
        "uninstall": lambda: uninstall_toolkit(paths, detach_all=True),
        "attach": lambda: attach_profile(paths, checkout, "ui"),
        "attach other": lambda: attach_profile(paths, checkout, "other"),
        "detach": lambda: detach_profile(paths, checkout),
        "enable": lambda: set_installation_profile(paths, "ui", enabled=True),
        "disable": lambda: set_installation_profile(paths, "ui", enabled=False),
        "model": lambda: set_agent_model(paths, "reviewer", "provider/model"),
        "model --force": lambda: set_agent_model(paths, "reviewer", "provider/model", force=True),
    }
    if operation != "install":
        commands["install"]()
    if operation in ("detach", "uninstall"):
        commands["attach"]()
    if operation in ("disable", "uninstall"):
        commands["enable"]()
    if operation == "upgrade" or operation.startswith("rollback"):
        shutil.rmtree(src / "skills/core/retired")
        _write(src / "skills/core/added/SKILL.md", "Added in v2.\n")
        _write(src / "global/AGENTS.md", "Toolkit v2.\n")
        _write(src / "configs/base.jsonc", '{"version": 2}\n')
        commit("v2")
    if operation.startswith("rollback"):
        commands["install"]()
        for name in ("one", "two"):
            _write(root / "extra" / name, "Changed later.\n")
    if operation == "rollback after uninstall":
        commands["uninstall"]()
    commands["upgrade"] = commands["install"]
    return paths, checkout, commands


def _observable_state(paths: ToolkitPaths, checkout: Path) -> dict[str, object]:
    """Files and links a user or OpenCode can see, without Toolkit's own leftover temporary files."""
    seen: dict[str, object] = {}
    for root in (paths.opencode_config_dir, paths.profile_registry, checkout / ".opencode", checkout.parent / "extra"):
        for parent, dirs, files in os.walk(root):
            for path in (Path(parent) / name for name in dirs + files):
                if _TOOLKIT_LITTER.search(path.relative_to(root).as_posix()):
                    continue
                if path.is_symlink() or path.is_file():
                    seen[str(path)] = os.readlink(path) if path.is_symlink() else path.read_text(encoding="utf-8")
    current = paths.current_link
    seen["current"] = os.readlink(current) if current.is_symlink() else None
    seen["exclude"] = (checkout / ".git/info/exclude").read_text(encoding="utf-8").strip()
    state = json.loads(paths.state_file.read_text(encoding="utf-8")) if paths.state_file.is_file() else {}
    seen["state"] = {key: state.get(key) for key in ("release_id", "managed_links")}
    seen["pending"] = sorted(key for key in state if key.startswith("pending"))
    return seen


@pytest.mark.parametrize("operation, follow_ups", [
    ("install", ("install", "rollback", "uninstall")),
    ("upgrade", ("upgrade", "rollback", "uninstall")),
    ("rollback", ("rollback", "install", "uninstall")),
    ("rollback to first", ("rollback to first", "rollback", "install", "uninstall")),
    ("rollback to linked config", ("rollback to linked config", "install", "uninstall")),
    ("rollback after uninstall", ("rollback", "install", "uninstall")),
    ("uninstall", ("uninstall",)),
    ("attach", ("attach", "attach other", "detach", "uninstall")),
    ("detach", ("detach", "attach", "uninstall")),
    ("enable", ("enable", "disable")),
    ("disable", ("disable", "enable")),
    ("model", ("model", "model --force", "rollback", "uninstall")),
])
def test_every_interruption_point_is_recoverable(tmp_path: Path, monkeypatch, operation: str, follow_ups):
    """Whatever command comes next must act as if the interrupted one had either not started or finished."""
    live, saved = tmp_path / "live", tmp_path / "saved"
    live.mkdir()
    paths, checkout, commands = _interruption_fixture(live, operation)
    subprocess.run(["cp", "-a", str(live), str(saved)], check=True)

    def reset():
        subprocess.run(["chmod", "-R", "u+w", str(live)], check=True)
        shutil.rmtree(live)
        subprocess.run(["cp", "-a", str(saved), str(live)], check=True)

    def outcome(command: str):
        error = None
        try:
            commands[command]()
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        return {"error": error, **_observable_state(paths, checkout)}

    def lost_user_text():
        kept = {p.read_bytes() for p in paths.home.rglob("*") if p.is_file() and not p.is_symlink()}
        return [text for text in _USER_TEXT if text.encode() not in kept]

    with _InterruptedWrites(monkeypatch) as full_run:
        finished = outcome(operation)
    assert finished["error"] is None, finished["error"]
    accepted = {}
    for command in follow_ups:
        reset()
        from_start = outcome(command)
        reset()
        commands[operation]()
        accepted[command] = [from_start, outcome(command)]
        if command == "rollback":
            accepted[command].append(finished)

    problems = []
    for mode in ("kill", "fail"):
        for after in range(full_run.count):
            for command in follow_ups:
                reset()
                with _InterruptedWrites(monkeypatch, after, mode), contextlib.suppress(_Killed, OSError):
                    commands[operation]()
                lost = lost_user_text()
                result = outcome(command)
                if result not in accepted[command] or lost or lost_user_text():
                    detail = result["error"] or "inconsistent result"
                    problems.append(f"{mode} after {after}/{full_run.count}, then {command}: {detail} {lost or ''}")
    assert not problems, "\n".join(problems)


def test_interrupted_rollback_blocks_other_writers_and_keeps_later_user_changes(tmp_path: Path, monkeypatch):
    extra = tmp_path / "extra.txt"
    extra.write_text("Before.\n", encoding="utf-8")
    paths, checkout, commands = _interruption_fixture(tmp_path, "rollback", (extra,))
    extra.write_text("After.\n", encoding="utf-8")
    current_release = os.readlink(paths.current_link)
    after = 0
    while os.readlink(paths.current_link) == current_release:
        with _InterruptedWrites(monkeypatch, after), contextlib.suppress(_Killed):
            commands["rollback"]()
        after += 1
    unfinished = json.loads(paths.state_file.read_text(encoding="utf-8"))["pending_rollback_backup"]

    for command in ("attach", "enable", "model"):
        with pytest.raises(RuntimeError, match="A rollback was interrupted"):
            commands[command]()
    with pytest.raises(ValueError, match="A rollback was interrupted"):
        resolve_manifest_path(paths)
    assert "A rollback was interrupted. Run `toolkit rollback` to finish it." in run_doctor(
        paths, check_opencode_cli=False
    )["issues"]
    with pytest.raises(RuntimeError, match="without a backup ID first"):
        commands["rollback to first"]()

    config = paths.opencode_config_dir
    for edited in (config / "opencode.json", config / "AGENTS.md", config / "skills/added", extra):
        original = edited.with_name("original")
        os.rename(edited, original)
        _write(edited, "Mine now.\n")
        for command in ("rollback", "install", "uninstall"):
            with pytest.raises(RuntimeError, match="changed after the rollback was interrupted"):
                commands[command]()
            assert edited.read_text(encoding="utf-8") == "Mine now.\n"
        os.replace(original, edited)
    (tmp_path / "extra/my empty folder").mkdir()
    with pytest.raises(RuntimeError, match="changed after the rollback was interrupted"):
        commands["rollback"]()
    (tmp_path / "extra/my empty folder").rmdir()
    for changed in (tmp_path / "extra/one", tmp_path / "extra"):
        mode = changed.stat().st_mode
        changed.chmod(0o700)
        with pytest.raises(RuntimeError, match="changed after the rollback was interrupted"):
            commands["rollback"]()
        changed.chmod(mode)
    (config / "opencode.json").rename(config / "moved-aside.json")
    assert rollback_toolkit(paths, unfinished)["rolled_back_to"] == unfinished
    assert "pending_rollback_backup" not in json.loads(paths.state_file.read_text(encoding="utf-8"))
    assert (config / "AGENTS.md").read_text(encoding="utf-8") == "Toolkit v1.\n"
    assert json.loads((config / "opencode.json").read_text(encoding="utf-8"))["version"] == 1
    assert extra.read_text(encoding="utf-8") == "Before.\n"


class _DiskOrder:
    """Follow what a power cut could still undo, and note each step that relies on it."""

    def __init__(self, monkeypatch, records: tuple[Path, ...]):
        self.records, self.seen, self.problems = {str(path) for path in records}, 0, []
        self.changed: list[str] = []  # names added, moved or removed since the last flush
        self.unwritten: set[str] = set()  # files whose contents may not be on disk
        self.unsaved: str | None = None  # a record whose new name may not be on disk
        for name in ("replace", "rename", "symlink", "unlink", "rmdir", "mkdir", "fsync", "sync"):
            monkeypatch.setattr(os, name, self._with(getattr(os, name), getattr(self, name, self.change)))
        for module in (io, builtins):
            monkeypatch.setattr(module, "open", self._with(open, self.opened))

    @staticmethod
    def _with(real, note):
        def call(*args, **kwargs):
            if note.__name__ in ("fsync", "sync"):
                real(*args, **kwargs)  # A flush that fails saves nothing.
                return note(*args, **kwargs)
            note(*args, **kwargs)
            return real(*args, **kwargs)
        return call

    def _is_record(self, path):
        return str(path) in self.records or Path(path).name == "backup-manifest.json"

    def change(self, path, *_, **__):
        if self.unsaved:
            self.problems.append(f"{path} changed before {self.unsaved} was safe")
        self.changed.append(str(path))

    def mkdir(self, path, *_, **__):
        if not os.path.lexists(path):
            self.change(path)

    def unlink(self, path, *_, **kwargs):
        if "dir_fd" in kwargs or os.path.lexists(path):
            self._moved(path)

    def replace(self, source, target, **_):
        lost = [path for path in self.unwritten if Path(path).is_relative_to(source)]
        if lost:
            self.problems.append(f"{target} was put in place before its contents were safe")
        self._moved(target)

    rename = replace

    def _moved(self, path):
        if self._is_record(path):
            self.seen += 1
            if self.changed or self.unwritten:
                self.problems.append(f"{path} was updated before {self.changed or self.unwritten} was safe")
        self.change(path)
        if self._is_record(path):
            self.unsaved = str(path)

    def opened(self, file, mode="r", *_, **__):
        if set(mode) & set("wax+"):
            self.unwritten.add(os.readlink(f"/proc/self/fd/{file}") if isinstance(file, int) else str(file))

    def fsync(self, fd):
        path = os.readlink(f"/proc/self/fd/{fd}")
        self.unwritten.discard(path)
        self.changed = [name for name in self.changed if os.path.dirname(name) != path]
        if self.unsaved and path == str(Path(self.unsaved).parent):
            self.unsaved = None

    def sync(self):
        self.changed, self.unwritten, self.unsaved = [], set(), None


@pytest.mark.parametrize("operation, resumed_by", [
    ("install", None), ("install from folder", None), ("upgrade", None), ("upgrade", "rollback"), ("rollback", None), ("rollback", "install"),
    ("rollback to first", None), ("rollback after uninstall", None), ("uninstall", None),
    ("attach", None), ("detach", None), ("model", None),
])
def test_records_and_the_changes_they_describe_survive_a_power_cut_in_order(
    tmp_path: Path, monkeypatch, operation: str, resumed_by: str | None,
):
    """A record is on disk before the changes it announces, and those changes before the record that ends them."""
    paths, _, commands = _interruption_fixture(tmp_path, operation)
    if resumed_by:
        config, after = paths.opencode_config_dir / "opencode.json", 0
        before = config.read_bytes()
        while config.read_bytes() == before:
            with _InterruptedWrites(monkeypatch, after), contextlib.suppress(_Killed):
                commands[operation]()
            after += 1
        assert any(key.startswith("pending") for key in json.loads(paths.state_file.read_text(encoding="utf-8")))
    with monkeypatch.context() as patch:
        order = _DiskOrder(patch, (paths.state_file, paths.attachments_file, paths.machine_overlay_file))
        commands[resumed_by or operation]()
    assert order.seen
    assert not order.problems, "\n".join(order.problems)
    assert order.unsaved is None, f"{order.unsaved} was not safe when the command finished"


@pytest.mark.parametrize("error, works", [(errno.EINVAL, True), (errno.EIO, False)])
def test_a_record_that_cannot_be_made_permanent_stops_the_command(tmp_path: Path, monkeypatch, error: int, works: bool):
    """A filesystem that cannot flush a folder gets a full flush instead. A failing disk changes nothing."""
    paths, checkout, commands = _interruption_fixture(tmp_path, "upgrade")
    before, real = _observable_state(paths, checkout), os.fsync

    def fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(error, os.strerror(error))
        real(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fsync)
        order = _DiskOrder(patch, (paths.state_file, paths.attachments_file, paths.machine_overlay_file))
        with contextlib.nullcontext() if works else pytest.raises(OSError, match=os.strerror(error)):
            commands["upgrade"]()
    if works:
        assert not order.problems and order.unsaved is None
    else:
        assert _observable_state(paths, checkout) == before
        commands["upgrade"]()
    assert (paths.opencode_config_dir / "AGENTS.md").read_text(encoding="utf-8") == "Toolkit v2.\n"


def test_an_interruption_while_undoing_a_failed_final_save_is_recoverable(tmp_path: Path, monkeypatch):
    """The record that ends an upgrade can replace the recovery record and still fail to be made permanent."""
    real, after, finished = os.fsync, 0, False
    while not finished:
        root = tmp_path / str(after)
        root.mkdir()
        paths, checkout, commands = _interruption_fixture(root, "upgrade")
        before = _observable_state(paths, checkout)
        with monkeypatch.context() as patch:
            undoing = _InterruptedWrites(patch, after)

            def fsync(fd):
                state = json.loads(paths.state_file.read_text(encoding="utf-8"))
                replaced = state["release_id"] != before["state"]["release_id"]
                if stat.S_ISDIR(os.fstat(fd).st_mode) and replaced and not hasattr(undoing, "patch"):
                    undoing.__enter__()
                    raise OSError(errno.EIO, "Input/output error")
                real(fd)

            patch.setattr(os, "fsync", fsync)
            with contextlib.suppress(_Killed, OSError):
                commands["upgrade"]()
            finished = undoing.count <= after
            undoing.__exit__(None, None, None)
        if not finished:
            commands["rollback"]()
        assert _observable_state(paths, checkout) == before, f"interrupted after {after} changes"
        after += 1
    assert after > 5


@pytest.mark.parametrize("field", ["tree_modes", "tree_dirs", None])
def test_folder_snapshots_from_every_version_are_compared_as_far_as_they_go(tmp_path: Path, field: str | None):
    folder = tmp_path / "folder"
    _write(folder / "sub/file", "Text.\n")
    snapshot = _snapshot_target(folder, tmp_path / "backup", "folder")
    modes = snapshot.pop("tree_modes")
    if field:
        snapshot[field] = modes if field == "tree_modes" else ["sub"]
    assert _matches_snapshot(folder, snapshot)
    (folder / "empty").mkdir()
    assert _matches_snapshot(folder, snapshot) == (field is None)


@pytest.mark.parametrize("state, message", [
    ({"pending_rollback_backup": "b"}, "A rollback was interrupted"),
    ({"pending_install_backup": "b"}, "An upgrade was interrupted"),
])
def test_qualification_names_the_interruption_before_anything_missing(tmp_path: Path, state, message: str):
    paths = ToolkitPaths.from_env(tmp_path)
    _write(paths.state_file, json.dumps(state))
    with pytest.raises(ValueError, match=message):
        resolve_manifest_path(paths)


def test_attach_never_recreates_a_link_over_a_tracked_path(tmp_path: Path):
    paths, checkout, commands = _interruption_fixture(tmp_path, "attach")
    commands["attach"]()
    link = checkout / ".opencode/skills/ui-skill"
    subprocess.run(["git", "-C", str(checkout), "add", "-f", str(link)], check=True)
    link.unlink()
    with pytest.raises(RuntimeError, match="git-tracked"):
        commands["attach other"]()
    assert not os.path.lexists(link)


def test_attach_refuses_to_hide_a_recorded_skill_the_release_no_longer_has(tmp_path: Path):
    paths, checkout, commands = _interruption_fixture(tmp_path, "attach")
    commands["attach"]()
    (checkout / ".opencode/skills/ui-skill").unlink()
    (tmp_path / "src/skills/profiles/ui/ui-skill").rename(tmp_path / "src/skills/profiles/ui/renamed-skill")
    install_toolkit(tmp_path / "src", paths, allow_working_tree=True)
    with pytest.raises(RuntimeError, match="toolkit detach --profile ui"):
        commands["attach other"]()
    detach_profile(paths, checkout, profile="ui")
    commands["attach other"]()
    assert run_doctor(paths, repo=checkout, check_opencode_cli=False)["ok"]


@pytest.mark.parametrize("recovery", [
    "rollback", "retry", "exception", "rollback-with-skill-edit", "retry-with-config-edit", "uninstall-with-skill-edit",
    "uninstall-after-recovery", "rollback-with-release-edit", "retry-with-release-edit",
    "uninstall-with-release-edit", "exception-with-release-edit",
])
@pytest.mark.parametrize("profile_enabled", [True, False])
def test_interrupted_upgrade_preserves_profiles_and_user_paths(
    tmp_path: Path, monkeypatch, recovery: str, profile_enabled: bool,
):
    src = _make_source_git_repo(tmp_path / "src")
    data = tmp_path / "data"
    data.mkdir()
    alias = tmp_path / "data-alias"
    alias.symlink_to(data)
    config = tmp_path / "config"
    config.mkdir()
    config_alias = tmp_path / "config-alias"
    config_alias.symlink_to(config)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_alias))
    monkeypatch.setenv("XDG_DATA_HOME", str(alias))
    paths = ToolkitPaths.from_env()
    install_toolkit(src, paths)
    first_release = paths.current_link.resolve()
    if profile_enabled:
        set_installation_profile(paths, "ui", enabled=True)
    attach_profile(paths, src, "ui")
    attachment = src / ".opencode/skills/ui-clarity"
    attachment_target = os.readlink(attachment)
    attachments_before = paths.attachments_file.read_bytes()
    new_skill = src / "skills/profiles/ui/new-skill/SKILL.md"
    new_skill.parent.mkdir()
    new_skill.write_text("New Toolkit skill.\n", encoding="utf-8")
    core_skill = src / "skills/core/recovery-probe/SKILL.md"
    core_skill.parent.mkdir()
    core_skill.write_text("New core skill.\n", encoding="utf-8")
    subprocess.run(["git", "add", "--", str(new_skill), str(core_skill)], cwd=src, check=True)
    subprocess.run(["git", "commit", "-qm", "Add profile skill"], cwd=src, check=True)
    child = """
import os
import sys
from pathlib import Path
from lib.toolkit import installer

paths = installer.ToolkitPaths.from_env()
switch = installer._atomic_symlink

def introduce_user_edit(target, link):
    switch(target, link)
    user_file = paths.opencode_config_dir / "skills/new-skill/SKILL.md"
    if link == paths.current_link and not user_file.exists():
        user_file.parent.mkdir()
        user_file.write_text("My concurrent skill.\\n", encoding="utf-8")
        if sys.argv[2].endswith("-with-release-edit"):
            previous = Path(sys.argv[3])
            external = Path(sys.argv[1]).parent / "user-release"
            external.mkdir()
            (external / "keep.txt").write_text("User file.\\n", encoding="utf-8")
            previous.rename(previous.with_name(previous.name + "-original"))
            previous.symlink_to(external)
        if sys.argv[2].startswith("exception"):
            raise OSError("simulated upgrade failure")
        os._exit(93)

installer._atomic_symlink = introduce_user_edit
try:
    installer.install_toolkit(Path(sys.argv[1]), paths)
except OSError:
    sys.exit(94)
"""
    result = subprocess.run([sys.executable, "-c", child, str(src), recovery, str(first_release)], cwd=REPO_ROOT)
    assert result.returncode == (94 if recovery.startswith("exception") else 93)
    alias.unlink()
    config_alias.unlink()
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    paths = ToolkitPaths.from_env()
    if recovery.endswith("-with-release-edit"):
        operation = recovery.split("-with-", 1)[0]
        state_before = paths.state_file.read_bytes()
        state = json.loads(state_before)
        assert state.get("pending_install_backup")
        current_before = os.readlink(paths.current_link)
        assert current_before != str(first_release)
        config_file = paths.opencode_config_dir / "opencode.json"
        config_before = config_file.read_bytes()
        managed = state["managed_links"]
        if operation != "exception":
            with pytest.raises(RuntimeError, match="backup does not point to a Toolkit-owned release"):
                if operation == "rollback":
                    rollback_toolkit(paths)
                elif operation == "retry":
                    install_toolkit(src, paths)
                else:
                    uninstall_toolkit(paths, detach_all=True)
        external = tmp_path / "user-release"
        assert os.readlink(first_release) == str(external)
        assert (external / "keep.txt").read_text(encoding="utf-8") == "User file.\n"
        assert paths.state_file.read_bytes() == state_before
        assert os.readlink(paths.current_link) == current_before
        assert config_file.read_bytes() == config_before
        assert {rel: os.readlink(paths.opencode_config_dir / rel) for rel in managed} == managed
        assert paths.attachments_file.read_bytes() == attachments_before
        assert os.readlink(attachment) == attachment_target
        assert (paths.profile_registry / "ui").is_symlink() is profile_enabled
        first_release.unlink()
        first_release.with_name(first_release.name + "-original").rename(first_release)
        rollback_toolkit(paths)
        assert paths.current_link.resolve() == first_release
        assert "pending_install_backup" not in json.loads(paths.state_file.read_bytes())
        return
    if recovery == "uninstall-after-recovery":
        from lib.toolkit import installer

        replacement = tmp_path / "user-skill"
        replacement.mkdir()
        link = paths.opencode_config_dir / "skills/agent-maintainer"
        recover = installer._rollback_toolkit_unlocked

        def recover_then_retarget(recovery_paths, backup_id=None):
            result = recover(recovery_paths, backup_id)
            link.unlink()
            link.symlink_to(replacement)
            return result

        monkeypatch.setattr(installer, "_rollback_toolkit_unlocked", recover_then_retarget)
        with pytest.raises(RuntimeError, match="ownership drift"):
            uninstall_toolkit(paths)
        assert os.readlink(link) == str(replacement)
        assert paths.current_link.resolve() == first_release
        assert paths.attachments_file.read_bytes() == attachments_before
        assert "pending_install_backup" not in json.loads(paths.state_file.read_text(encoding="utf-8"))
        assert (paths.profile_registry / "ui").is_symlink() is profile_enabled
        return
    if "-with-" in recovery:
        operation, edit_kind = recovery.split("-with-")
        if edit_kind == "config-edit":
            edited = paths.opencode_config_dir / "opencode.json"
            edited.write_text('{"edited": true}\n', encoding="utf-8")
        else:
            edited = paths.opencode_config_dir / "skills/recovery-probe/SKILL.md"
            edited.parent.mkdir()
            edited.write_text("User edit after interruption.\n", encoding="utf-8")
        contents = edited.read_bytes()
        state_before = paths.state_file.read_bytes()
        current_before = paths.current_link.resolve()
        with pytest.raises(RuntimeError, match="path changed outside the install"):
            if operation == "rollback":
                rollback_toolkit(paths)
            elif operation == "retry":
                install_toolkit(src, paths)
            else:
                uninstall_toolkit(paths)
        assert edited.read_bytes() == contents
        assert paths.state_file.read_bytes() == state_before
        assert paths.current_link.resolve() == current_before
        assert paths.attachments_file.read_bytes() == attachments_before
        return
    if recovery != "exception":
        assert paths.current_link.resolve() != first_release
        assert any("interrupted" in issue for issue in run_doctor(paths, check_opencode_cli=False)["issues"])
        pending_checkout = tmp_path / "pending-checkout"
        pending_checkout.mkdir()
        for dry_run in (True, False):
            with pytest.raises(RuntimeError, match="An upgrade was interrupted"):
                attach_profile(paths, pending_checkout, "ui", dry_run=dry_run)
        assert not (pending_checkout / ".opencode").exists()
        assert paths.attachments_file.read_bytes() == attachments_before
        overlay = paths.machine_overlay_file
        rendered = paths.opencode_config_dir / "opencode.json"
        before = rendered.read_bytes(), paths.state_file.read_bytes()
        with pytest.raises(RuntimeError, match="An upgrade was interrupted"):
            render_opencode_config(paths, force=True)
        with pytest.raises(RuntimeError, match="An upgrade was interrupted"):
            set_agent_model(paths, "default", "provider/model", force=True)
        with pytest.raises(RuntimeError, match="An upgrade was interrupted"):
            clear_agent_model(paths, "default", force=True)
        assert not overlay.exists()
        assert (rendered.read_bytes(), paths.state_file.read_bytes()) == before
        if recovery == "retry":
            install_toolkit(src, paths)
        else:
            rollback_toolkit(paths)
    assert "pending_install_backup" not in json.loads(paths.state_file.read_text(encoding="utf-8"))
    assert (paths.current_link.resolve() == first_release) is (recovery != "retry")
    set_installation_profile(paths, "ui", enabled=False)
    assert not (paths.profile_registry / "ui").is_symlink()
    assert os.readlink(attachment) == attachment_target
    assert paths.attachments_file.read_bytes() == attachments_before
    user_file = paths.opencode_config_dir / "skills/new-skill/SKILL.md"
    assert user_file.read_text(encoding="utf-8") == "My concurrent skill.\n"
    assert not user_file.parent.is_symlink()
    # The user's own skill may be discoverable; no selected Toolkit skill remains on this worktree.
    fresh = tmp_path / "fresh"
    subprocess.run(["git", "worktree", "add", "-q", "--detach", str(fresh)], cwd=src, check=True)
    doctor = run_doctor(paths, repo=fresh, check_opencode_cli=False)
    assert doctor["info"]["installation_profile_skills"] == []
    assert "ui-clarity" not in doctor["info"]["effective_skills"]


def test_attachment_writer_lock_serializes_threads(tmp_path: Path):
    from lib.toolkit.installer import _config_write_lock

    paths = ToolkitPaths.from_env(tmp_path / "home")
    trying = threading.Event()
    entered = threading.Event()

    def contender():
        trying.set()
        with _config_write_lock(paths):
            entered.set()

    worker = threading.Thread(target=contender, daemon=True)
    with _config_write_lock(paths):
        with _config_write_lock(paths):
            worker.start()
            assert trying.wait(5)
            assert not entered.wait(0.1)
    worker.join(timeout=5)
    assert entered.is_set()
    assert not worker.is_alive()


@pytest.mark.parametrize("interrupt", ["exit", "error"])
@pytest.mark.parametrize("first_install", [False, True])
def test_directory_replacement_restores_the_original_when_link_creation_stops(
    tmp_path: Path, interrupt: str, first_install: bool,
):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    if not first_install:
        install_toolkit(src, paths)
        set_installation_profile(paths, "ui", enabled=True)
    previous_release = os.readlink(paths.current_link) if paths.current_link.is_symlink() else None
    destination = paths.opencode_config_dir / "skills/recovery-probe"
    destination.mkdir(parents=True)
    (destination / "SKILL.md").write_text("Original user contents.\n", encoding="utf-8")
    (destination / "reference").symlink_to("SKILL.md")
    original_inode = destination.stat().st_ino
    new_skill = src / "skills/core/recovery-probe/SKILL.md"
    new_skill.parent.mkdir()
    new_skill.write_text("New Toolkit contents.\n", encoding="utf-8")
    subprocess.run(["git", "add", "--", str(new_skill)], cwd=src, check=True)
    subprocess.run(["git", "commit", "-qm", "Add core skill"], cwd=src, check=True)
    child = """
import os
import sys
from pathlib import Path
from lib.toolkit import installer

paths = installer.ToolkitPaths.from_env(Path(sys.argv[1]))
symlink_to = Path.symlink_to

def stop_before_link(link, target, *args, **kwargs):
    if link == paths.opencode_config_dir / "skills/recovery-probe":
        if sys.argv[2] == "exit":
            os._exit(93)
        raise OSError("simulated link creation failure")
    return symlink_to(link, target, *args, **kwargs)

Path.symlink_to = stop_before_link
try:
    installer.install_toolkit(Path(sys.argv[3]), paths)
except OSError:
    sys.exit(94)
"""
    result = subprocess.run([sys.executable, "-c", child, str(paths.home), interrupt, str(src)], cwd=REPO_ROOT)
    assert result.returncode == (93 if interrupt == "exit" else 94)
    if interrupt == "exit":
        assert not destination.exists()
        rollback_toolkit(paths)
    if first_install:
        assert not os.path.lexists(paths.current_link)
        assert not paths.state_file.exists()
    else:
        assert os.readlink(paths.current_link) == previous_release
        assert run_doctor(paths, check_opencode_cli=False)["info"]["installation_profile_skills"] == ["ui-clarity"]
    assert not destination.is_symlink()
    assert destination.stat().st_ino == original_inode
    assert (destination / "SKILL.md").read_text(encoding="utf-8") == "Original user contents.\n"
    assert os.readlink(destination / "reference") == "SKILL.md"
    assert not list(destination.parent.glob(".toolkit-*"))


@pytest.mark.parametrize("dry_run", [True, False])
def test_install_rejects_symlinked_managed_parent_before_writing(tmp_path: Path, dry_run: bool):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    other = tmp_path / "external-skills"
    other.mkdir()
    existing = other / "user.md"
    existing.write_text("Owned by the user.\n", encoding="utf-8")
    paths.opencode_config_dir.mkdir(parents=True)
    (paths.opencode_config_dir / "skills").symlink_to(other)
    with pytest.raises(RuntimeError, match="symlinked parent directory"):
        install_toolkit(src, paths, dry_run=dry_run)
    assert not paths.current_link.exists()
    assert not paths.state_file.exists()
    assert list(other.iterdir()) == [existing]
    assert existing.read_text(encoding="utf-8") == "Owned by the user.\n"


@pytest.mark.parametrize("rollback_config", ["same", "different", "legacy-backup"])
def test_profile_rollback_preserves_user_skill_added_after_disabling(tmp_path: Path, rollback_config: str):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    set_installation_profile(paths, "ui", enabled=True)
    new_skill = src / "skills/profiles/ui/new-skill/SKILL.md"
    new_skill.parent.mkdir()
    new_skill.write_text("New Toolkit skill.\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=src, check=True)
    subprocess.run(["git", "commit", "-qm", "Add profile skill"], cwd=src, check=True)
    upgraded = install_toolkit(src, paths)
    set_installation_profile(paths, "ui", enabled=False)

    user_skill = paths.opencode_config_dir / "skills/new-skill/SKILL.md"
    user_skill.parent.mkdir()
    user_skill.write_text("My skill.\n", encoding="utf-8")
    rollback_paths = paths
    if rollback_config != "same":
        rollback_paths = replace(paths, opencode_config_dir=tmp_path / "other-config" / "opencode")
        # Exercise the backup checks with older live state that does not bind the config root.
        state = json.loads(paths.state_file.read_text(encoding="utf-8"))
        state.pop("opencode_config_dir")
        paths.state_file.write_text(json.dumps(state), encoding="utf-8")
        if rollback_config == "legacy-backup":
            manifest = paths.backups_dir / upgraded["backup_id"] / "backup-manifest.json"
            backup = json.loads(manifest.read_text(encoding="utf-8"))
            backup.pop("opencode_config_dir")
            manifest.write_text(json.dumps(backup), encoding="utf-8")
        before = paths.state_file.read_bytes()
        with pytest.raises(RuntimeError, match="different OpenCode config directory"):
            rollback_toolkit(rollback_paths, upgraded["backup_id"])
        assert paths.state_file.read_bytes() == before
        assert paths.current_link.resolve().name == upgraded["release_id"]
    else:
        rollback_toolkit(rollback_paths, upgraded["backup_id"])
        assert paths.current_link.resolve().name != upgraded["release_id"]
    assert user_skill.read_text(encoding="utf-8") == "My skill.\n"


@pytest.mark.parametrize("operation", ["install", "rollback", "uninstall"])
@pytest.mark.parametrize("drift", ["target", "parent"])
def test_lifecycle_cleanup_preserves_managed_path_replacements(tmp_path: Path, operation: str, drift: str):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    first = install_toolkit(src, paths)
    new_skill = src / "skills/core/retired-skill/SKILL.md"
    new_skill.parent.mkdir()
    new_skill.write_text("Managed skill.\n", encoding="utf-8")
    subprocess.run(["git", "add", "--", str(new_skill)], cwd=src, check=True)
    subprocess.run(["git", "commit", "-qm", "Add skill"], cwd=src, check=True)
    install_toolkit(src, paths)
    link = paths.opencode_config_dir / "skills/retired-skill"
    if drift == "target":
        replacement = tmp_path / "user-skill"
        replacement.mkdir()
        link.unlink()
        link.symlink_to(replacement)
        message = "ownership drift"
    else:
        moved = link.parent.with_name("user-skills")
        link.parent.rename(moved)
        link.parent.symlink_to(moved)
        message = "symlinked parent"
    target = os.readlink(link)
    before = paths.state_file.read_bytes()
    active = paths.current_link.resolve()
    with pytest.raises(RuntimeError, match=message):
        if operation == "install":
            subprocess.run(["git", "rm", "--", str(new_skill)], cwd=src, check=True)
            subprocess.run(["git", "commit", "-qm", "Retire skill"], cwd=src, check=True)
            install_toolkit(src, paths)
        elif operation == "rollback":
            rollback_toolkit(paths, first["backup_id"])
        else:
            uninstall_toolkit(paths)
    assert os.readlink(link) == target
    assert paths.state_file.read_bytes() == before
    assert paths.current_link.resolve() == active


def test_checkout_retarget_is_preserved_by_attach_and_detach(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    attach_profile(paths, src, "ui")
    link = src / ".opencode/skills/ui-clarity"
    replacement = tmp_path / "user-skill"
    replacement.mkdir()
    link.unlink()
    link.symlink_to(replacement)
    before = paths.attachments_file.read_bytes()
    with pytest.raises(RuntimeError, match="ownership drift"):
        attach_profile(paths, src, "ui")
    with pytest.raises(RuntimeError, match="ownership drift"):
        detach_profile(paths, src, profile="ui")
    assert os.readlink(link) == str(replacement)
    assert paths.attachments_file.read_bytes() == before


def test_uninstall_preserves_a_retargeted_current_link(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    set_installation_profile(paths, "ui", enabled=True)
    paths.current_link.unlink()
    paths.current_link.symlink_to(src)

    with pytest.raises(RuntimeError, match="ownership drift"):
        uninstall_toolkit(paths)
    assert os.readlink(paths.current_link) == str(src)
    assert paths.state_file.is_file()
    assert (paths.profile_registry / "ui").is_symlink()
    assert (paths.opencode_config_dir / "skills/agent-maintainer").is_symlink()


@pytest.mark.parametrize("recorded_external", [False, True])
def test_release_consumers_refuse_a_same_named_external_release(tmp_path: Path, recorded_external: bool):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    installed = install_toolkit(src, paths)
    set_agent_model(paths, "default", "provider/fixture")
    set_installation_profile(paths, "ui", enabled=True)
    attach_profile(paths, src, "ui")

    external_release = tmp_path / "external" / installed["release_id"]
    shutil.copytree(paths.current_link.resolve(), external_release)
    user_config = external_release / "configs" / "base.jsonc"
    user_config_before = user_config.read_bytes()
    paths.current_link.unlink()
    paths.current_link.symlink_to(external_release)
    if recorded_external:
        state = json.loads(paths.state_file.read_bytes())
        state["release_dir"] = str(external_release)
        paths.state_file.write_text(json.dumps(state), encoding="utf-8")

    private_files = (
        paths.state_file, paths.machine_overlay_file, paths.opencode_config_dir / "opencode.json", paths.attachments_file,
    )
    before = [path.read_bytes() for path in private_files]
    registry_link = paths.profile_registry / "ui"
    checkout_link = src / ".opencode/skills/ui-clarity"
    registry_target, checkout_target = os.readlink(registry_link), os.readlink(checkout_link)
    for dry_run in (False, True):
        with pytest.raises(RuntimeError, match="inside Toolkit's releases directory"):
            render_opencode_config(paths, dry_run=dry_run, force=True)
        with pytest.raises(RuntimeError, match="inside Toolkit's releases directory"):
            attach_profile(paths, src, "ui", dry_run=dry_run)
        with pytest.raises(RuntimeError, match="ownership drift"):
            install_toolkit(src, paths, dry_run=dry_run, force=True)
    with pytest.raises(RuntimeError, match="inside Toolkit's releases directory"):
        set_agent_model(paths, "default", "provider/replacement", force=True)
    with pytest.raises(RuntimeError, match="inside Toolkit's releases directory"):
        clear_agent_model(paths, "default", force=True)
    with pytest.raises(ValueError, match="outside Toolkit's releases directory"):
        resolve_manifest_path(paths)
    with pytest.raises(RuntimeError, match="ownership drift"):
        rollback_toolkit(paths, installed["backup_id"])
    with pytest.raises(RuntimeError, match="ownership drift"):
        uninstall_toolkit(paths, detach_all=True)

    assert [path.read_bytes() for path in private_files] == before
    assert os.readlink(paths.current_link) == str(external_release)
    assert os.readlink(registry_link) == registry_target
    assert os.readlink(checkout_link) == checkout_target
    assert user_config.read_bytes() == user_config_before


@pytest.mark.parametrize("symlinked_path", ["releases", "release"])
def test_install_refuses_symlinked_release_storage(tmp_path: Path, symlinked_path: str):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    target = paths.releases_dir if symlinked_path == "releases" else paths.current_link.resolve()
    external = tmp_path / "external"
    target.chmod(stat.S_IMODE(target.stat().st_mode) | stat.S_IWUSR)
    target.rename(external)
    target.symlink_to(external)
    state_before = paths.state_file.read_bytes()

    with pytest.raises(RuntimeError, match="symlink|Unexpected path"):
        install_toolkit(src, paths)
    assert os.readlink(target) == str(external)
    assert paths.state_file.read_bytes() == state_before


def test_namespaced_release_tag_uses_a_direct_release_path(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    subprocess.run(["git", "commit", "--allow-empty", "-qm", "Upgrade"], cwd=src, check=True)
    subprocess.run(["git", "tag", "releases/v0.2.0"], cwd=src, check=True)
    paths = ToolkitPaths.from_env(tmp_path / "home")

    installed = install_toolkit(src, paths, ref="releases/v0.2.0")
    assert Path(installed["release_dir"]).parent == paths.releases_dir
    assert run_doctor(paths, check_opencode_cli=False)["ok"]


def test_completed_rollback_refuses_a_replaced_backup_release(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    first_release = paths.current_link.resolve()
    subprocess.run(["git", "commit", "--allow-empty", "-qm", "Upgrade"], cwd=src, check=True)
    upgrade = install_toolkit(src, paths)
    state_before = paths.state_file.read_bytes()
    current_before = os.readlink(paths.current_link)
    external = tmp_path / "external"
    first_release.chmod(stat.S_IMODE(first_release.stat().st_mode) | stat.S_IWUSR)
    first_release.rename(external)
    first_release.symlink_to(external)

    with pytest.raises(RuntimeError, match="backup does not point to a Toolkit-owned release"):
        rollback_toolkit(paths, upgrade["backup_id"])
    assert os.readlink(first_release) == str(external)
    assert os.readlink(paths.current_link) == current_before
    assert paths.state_file.read_bytes() == state_before


@pytest.mark.parametrize("operation", ["rollback", "install", "preview"])
@pytest.mark.parametrize("destination", ["current", "opencode.json"])
@pytest.mark.parametrize("replacement_kind", ["directory", "symlink"])
def test_release_change_preserves_unexpected_replacements(
    tmp_path: Path, operation: str, destination: str, replacement_kind: str,
):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    initial = install_toolkit(src, paths)
    config = paths.opencode_config_dir / "opencode.json"
    state_before = paths.state_file.read_bytes()
    managed_before = json.loads(state_before)["managed_links"]
    current_before = os.readlink(paths.current_link)
    config_before = config.read_bytes()
    target = paths.current_link if destination == "current" else config
    target.unlink()
    replacement = target if replacement_kind == "directory" else tmp_path / "user-files"
    replacement.mkdir()
    user_file = replacement / "important.txt"
    user_file.write_text("Keep this file.\n", encoding="utf-8")
    if replacement_kind == "symlink":
        target.symlink_to(replacement)

    message = "ownership drift" if destination == "current" else "Unexpected replacement at the rendered config path"
    with pytest.raises(RuntimeError, match=message):
        if operation == "rollback":
            rollback_toolkit(paths, initial["backup_id"])
        else:
            install_toolkit(src, paths, dry_run=operation == "preview", force=True)

    assert user_file.read_text(encoding="utf-8") == "Keep this file.\n"
    if replacement_kind == "symlink":
        assert os.readlink(target) == str(replacement)
    else:
        assert target.is_dir() and not target.is_symlink()
    assert paths.state_file.read_bytes() == state_before
    assert {rel: os.readlink(paths.opencode_config_dir / rel) for rel in managed_before} == managed_before
    if destination == "current":
        assert config.read_bytes() == config_before
    else:
        assert os.readlink(paths.current_link) == current_before


@pytest.mark.parametrize("installation_enabled", [True, False])
def test_rollback_refuses_to_strand_a_checkout_skill_added_by_upgrade(
    tmp_path: Path, installation_enabled: bool,
):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    initial = install_toolkit(src, paths)
    if installation_enabled:
        set_installation_profile(paths, "ui", enabled=True)
    new_skill = src / "skills/profiles/ui/added-skill/SKILL.md"
    new_skill.parent.mkdir()
    new_skill.write_text("New checkout skill.\n", encoding="utf-8")
    subprocess.run(["git", "add", "--", str(new_skill)], cwd=src, check=True)
    subprocess.run(["git", "commit", "-qm", "Add profile skill"], cwd=src, check=True)
    upgrade = install_toolkit(src, paths)
    attach_profile(paths, src, "ui")
    link = src / ".opencode/skills/added-skill"
    before = paths.attachments_file.read_bytes(), paths.state_file.read_bytes()

    with pytest.raises(RuntimeError, match="cannot preserve checkout skill"):
        rollback_toolkit(paths, upgrade["backup_id"])
    with pytest.raises(RuntimeError, match="cannot preserve checkout skill"):
        install_toolkit(src, paths, ref="HEAD~1", dry_run=True)
    with pytest.raises(RuntimeError, match="cannot preserve checkout skill"):
        install_toolkit(src, paths, ref="HEAD~1")
    assert (link / "SKILL.md").is_file()
    assert (paths.attachments_file.read_bytes(), paths.state_file.read_bytes()) == before

    detach_profile(paths, src, profile="ui")
    rollback_toolkit(paths, upgrade["backup_id"])
    assert not link.is_symlink()
    assert paths.current_link.resolve().name == initial["release_id"]
    assert next(p for p in list_profiles(paths)["profiles"] if p["id"] == "ui")["installation_enabled"] is installation_enabled


def test_profile_install_preview_uses_requested_ref(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    set_installation_profile(paths, "ui", enabled=True)
    subprocess.run(["git", "rm", "-rq", "skills/profiles/ui"], cwd=src, check=True)
    subprocess.run(["git", "commit", "-qm", "Remove UI profile"], cwd=src, check=True)

    with pytest.raises(ValueError, match="Unknown skill profile 'ui'"):
        install_toolkit(src, paths, dry_run=True)
    before = paths.state_file.read_bytes()
    existing_releases = set(paths.releases_dir.iterdir())
    preview = install_toolkit(src, paths, ref="HEAD~1", dry_run=True)
    assert "skills/ui-clarity" not in preview["managed_links"]
    assert str(paths.profile_registry) in preview["rendered_preview"]["redacted_preview"]["skills"]
    assert paths.state_file.read_bytes() == before
    assert set(paths.releases_dir.iterdir()) == existing_releases


def test_rollback_to_pre_feature_config_requires_disabling_profiles(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    config = paths.opencode_config_dir / "opencode.json"
    old_config = json.loads(config.read_text(encoding="utf-8"))
    del old_config["skills"]
    config.write_text(json.dumps(old_config), encoding="utf-8")
    state = json.loads(paths.state_file.read_text(encoding="utf-8"))
    state["rendered_config"]["sha256"] = sha256_file(config)
    state.pop("opencode_config_dir")
    paths.state_file.write_text(json.dumps(state), encoding="utf-8")
    paths.profile_registry.rmdir()

    subprocess.run(["git", "commit", "--allow-empty", "-qm", "Upgrade"], cwd=src, check=True)
    upgrade = install_toolkit(src, paths)
    set_installation_profile(paths, "ui", enabled=True)
    before = paths.state_file.read_bytes()
    with pytest.raises(RuntimeError, match="cannot expose the selected profiles"):
        rollback_toolkit(paths)
    assert paths.state_file.read_bytes() == before
    assert paths.current_link.resolve().name == upgrade["release_id"]
    assert run_doctor(paths, check_opencode_cli=False)["info"]["installation_profile_skills"] == ["ui-clarity"]

    set_installation_profile(paths, "ui", enabled=False)
    rollback_toolkit(paths)
    assert json.loads(config.read_text(encoding="utf-8")) == old_config
    assert not any(profile["installation_enabled"] for profile in list_profiles(paths)["profiles"])


def test_doctor_checks_configured_local_skill_sources(tmp_path: Path):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    local_skill = paths.home / "local-skills/ui-clarity/SKILL.md"
    local_skill.parent.mkdir(parents=True)
    local_skill.write_text("Manually configured UI skill.\n", encoding="utf-8")
    remote = "https://example.invalid/catalog"
    paths.machine_overlay_file.parent.mkdir(parents=True)
    paths.machine_overlay_file.write_text(json.dumps({"skills": ["~/local-skills", remote]}), encoding="utf-8")
    install_toolkit(src, paths)

    project_skill = src / "custom-skills/sciencejournal-safety/SKILL.md"
    project_skill.parent.mkdir(parents=True)
    project_skill.write_text("Manually configured project skill.\n", encoding="utf-8")
    (src / "opencode.json").write_text('{"skills": ["custom-skills"]}\n', encoding="utf-8")
    report = run_doctor(paths, repo=src, check_opencode_cli=False)
    assert any(str(local_skill.parent) in issue for issue in report["issues"])
    assert any(str(project_skill.parent) in issue for issue in report["issues"])
    assert any("did not verify 1 configured HTTP skill source" in warning for warning in report["warnings"])

    set_installation_profile(paths, "ui", enabled=True)
    report = run_doctor(paths, repo=src, check_opencode_cli=False)
    assert any("Duplicate skill IDs discovered: ['ui-clarity']" in issue for issue in report["issues"])


def test_doctor_reports_shallow_absolute_skill_source_as_json(tmp_path: Path, monkeypatch, capsys):
    from lib.toolkit import doctor

    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    paths.machine_overlay_file.parent.mkdir(parents=True)
    paths.machine_overlay_file.write_text('{"skills": ["/skills"]}\n', encoding="utf-8")
    install_toolkit(src, paths)
    scan = doctor._scan_skill_source
    is_dir = Path.is_dir

    def scan_shallow(source, issues, *, depth=0):
        if source == Path("/skills"):
            yield "ui-clarity", source / "ui-clarity"
        else:
            yield from scan(source, issues, depth=depth)

    monkeypatch.setattr(Path, "is_dir", lambda path: path == Path("/skills") or is_dir(path))
    monkeypatch.setattr(doctor, "_scan_skill_source", scan_shallow)
    cli = runpy.run_path(str(REPO_ROOT / "bin/toolkit"))["main"]
    assert cli(["--home", str(paths.home), "doctor", "--skip-cli"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert any("leaked into an unmanaged skill path: /skills/ui-clarity" in issue for issue in report["issues"])


def test_live_doctor_preserves_xdg_root_with_symlinked_opencode_dir(tmp_path: Path, monkeypatch):
    from lib.toolkit import doctor

    src = _make_source_git_repo(tmp_path / "src")
    config_root = tmp_path / "xdg"
    config_root.mkdir()
    shared = tmp_path / "other" / "shared-config"
    shared.mkdir(parents=True)
    alias = config_root / "opencode"
    alias.symlink_to(shared)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_root))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    paths = ToolkitPaths.from_env()
    install_toolkit(src, paths)
    assert paths.opencode_config_dir == shared

    def run_opencode(args, *, env, **kwargs):
        runtime_dir = Path(env["XDG_CONFIG_HOME"]) / "opencode"
        if args[2] == "agents":
            result = [{"id": agent.stem} for agent in (runtime_dir / "agents").glob("*.md")]
        else:
            result = [{"type": "document", "path": str(runtime_dir / "opencode.json")}]
        return subprocess.CompletedProcess(args, 0, json.dumps(result), "")

    monkeypatch.setattr(doctor.subprocess, "run", run_opencode)
    result = run_doctor(paths)
    assert result["ok"], result["issues"]
    assert result["info"]["loaded_config_documents"] == [str(alias / "opencode.json")]


@pytest.mark.parametrize("lexical_link", [False, True])
def test_profiles_support_symlinked_data_directory(tmp_path: Path, monkeypatch, lexical_link: bool):
    src = _make_source_git_repo(tmp_path / "src")
    data = tmp_path / "data"
    data.mkdir()
    alias = tmp_path / "data-alias"
    alias.symlink_to(data)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(alias))
    paths = ToolkitPaths.from_env()
    installed = install_toolkit(src, paths)
    state = json.loads(paths.state_file.read_text(encoding="utf-8"))
    state["release_dir"] = str(paths.releases_dir / installed["release_id"])
    paths.state_file.write_text(json.dumps(state), encoding="utf-8")
    if lexical_link:
        paths.current_link.unlink()
        paths.current_link.symlink_to(state["release_dir"])

    render_opencode_config(paths)
    assert json.loads(paths.state_file.read_bytes())["release_dir"] == state["release_dir"]
    set_installation_profile(paths, "ui", enabled=True)
    subprocess.run(["git", "commit", "--allow-empty", "-qm", "Upgrade"], cwd=src, check=True)
    upgraded = install_toolkit(src, paths)
    assert run_doctor(paths, check_opencode_cli=False)["ok"]
    assert (paths.profile_registry / "ui").resolve().is_relative_to(upgraded["release_dir"])
    rollback_toolkit(paths, upgraded["backup_id"])
    assert paths.current_link.resolve() == Path(installed["release_dir"])
    assert run_doctor(paths, check_opencode_cli=False)["ok"]


def test_doctor_reports_unreadable_nested_skill_as_json(tmp_path: Path, monkeypatch, capsys):
    src = _make_source_git_repo(tmp_path / "src")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(src, paths)
    inaccessible = src / ".opencode/skills/group/inaccessible"
    inaccessible.mkdir(parents=True)
    iterdir = Path.iterdir

    def deny_one_directory(path):
        if path == inaccessible:
            raise PermissionError("simulated unreadable directory")
        return iterdir(path)

    monkeypatch.setattr(Path, "iterdir", deny_one_directory)
    cli = runpy.run_path(str(REPO_ROOT / "bin/toolkit"))["main"]
    assert cli(["--home", str(paths.home), "doctor", "--repo", str(src), "--skip-cli"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert not result["ok"]
    assert any(str(inaccessible) in issue for issue in result["issues"])
    assert "agent-maintainer" in result["info"]["effective_skills"]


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
    set_installation_profile(paths, "ui", enabled=True)

    # Commit v0.2.0 and inject failure on final state_file write -> must roll back current & opencode.json!
    (src_repo / "global" / "AGENTS.md").write_text("# v0.2.0\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=src_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "v0.2.0"], cwd=src_repo, check=True)
    subprocess.run(["git", "tag", "v0.2.0"], cwd=src_repo, check=True)

    import lib.toolkit.installer as inst_mod
    real_save = inst_mod._save_json_private

    def failing_save(path: Path, data: dict):
        if path == paths.state_file and data.get("release_id") != res1["release_id"]:
            raise OSError("simulated disk full during state publication")
        return real_save(path, data)

    monkeypatch.setattr(inst_mod, "_save_json_private", failing_save)
    with pytest.raises(OSError, match="simulated disk full"):
        install_toolkit(src_repo, paths, ref="v0.2.0")
    assert paths.current_link.resolve() == first_release
    assert json.loads(paths.state_file.read_text(encoding="utf-8"))["release_id"] == res1["release_id"]
    assert (paths.profile_registry / "ui").resolve() == first_release / "skills/profiles/ui"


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
    # Dry-run and real install both use the Git ref unless working-tree mode is requested.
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
    assert "agents/worktree-only.md" not in dry["managed_links"]
    assert any("opencode.jsonc" in w for w in dry["warnings"])
    worktree_preview = install_toolkit(src_repo, paths, dry_run=True, allow_working_tree=True)
    assert "agents/worktree-only.md" in worktree_preview["managed_links"]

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
            "integrity_ok": True, "integrity_errors": [],
            "grand_total_billed_usd": 0.0, "estimated_savings_usd": 0.0,
            "trials": [{"billed_usd": 0.0, "outcome": "pass"}, {"billed_usd": 0.0, "outcome": "fail"}],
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
            "integrity_ok": True, "integrity_errors": [],
            "trials": [{"billed_usd": 0.25, "outcome": "pass"}, {"outcome": "pass"}],
            "arms": {"treatment": {"total_billed_usd": 5.0, "scored": 2, "passes": 2}},
        }),
        encoding="utf-8",
    )
    for name in ("report-rejected", "report-unlinked"):
        directory = reports / name
        directory.mkdir(parents=True)
        (directory / "report.md").write_text(f"# {name}\n", encoding="utf-8")
    (root / "configs").mkdir()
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
    (report_rejected := reports / "report-rejected").mkdir(exist_ok=True)
    (report_rejected / "protocol.md").write_text("# protocol not a report file\n", encoding="utf-8")
    _commit_all(root, "initial evidence", "2026-11-30T00:00:00Z", init=True)
    with (report_zero / "report.md").open("a", encoding="utf-8") as handle:
        handle.write("\npost-publication clarification\n")
    _commit_all(root, "clarify zero report", "2026-12-02T00:00:00Z")
    return root


def _tiny_upkeep_root(root: Path, reports: dict[str, Any]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifests").mkdir()
    manifest = _fixture_qualification_manifest()
    for collection in ("skills", "agents", "mcp_servers"):
        for entry in manifest[collection]:
            entry["qualification"]["evidence"] = ["docs/SKILL_EVAL_LEDGER.md"]
    (root / "manifests" / "skill-decisions.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "SKILL_EVAL_LEDGER.md").write_text("# doc\n", encoding="utf-8")
    for name, summary in reports.items():
        directory = root / "benchmarks" / "reports" / name
        directory.mkdir(parents=True)
        (directory / "report.md").write_text("# report\n", encoding="utf-8")
        if summary is not None:
            (directory / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    _commit_all(root, "tiny evidence", init=True)
    return root


def test_benchmark_upkeep_inventory_accounting_decisions_and_dispositions(tmp_path: Path):
    from lib.toolkit.benchmark_upkeep import build_benchmark_upkeep_report, render_benchmark_upkeep_markdown

    root = _fixture_upkeep_repo(tmp_path / "inventory")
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
    assert report["totals"]["frequency"]["recorded_runs"] == 6
    assert report["totals"]["development_upkeep"]["active_agent_effort_recorded"] is False
    assert report["totals"]["decisions"]["reports_with_qualification_links"] == 4
    assert report["totals"]["decisions"]["reports_without_recorded_decision_link"] == 2

    by_id = {entry["id"]: entry for entry in report["reports"]}
    zero = by_id["report-zero"]
    assert zero["paths"] == {
        "report": "benchmarks/reports/report-zero/report.md",
        "summary": "benchmarks/reports/report-zero/summary.json",
    }
    assert zero["recorded_at"] == {
        "status": "known", "date": "2026-12-01", "source": "summary.timestamp"
    }
    assert zero["inference"]["status"] == "known"
    assert zero["inference"]["estimated_usd"] == 0.0
    assert zero["inference"]["trials"] == 2
    assert zero["estimated_savings"]["status"] == "known" and zero["estimated_savings"]["usd"] == 0.0
    assert zero["regressions_caught"]["status"] == "known"
    assert zero["regressions_caught"]["count"] == 0
    assert zero["disposition"]["action"] == "keep_evidence" and zero["disposition"]["advisory"] is True
    assert zero["development_upkeep"]["active_agent_effort"]["status"] == "unknown"
    assert zero["development_upkeep"]["recorded_changes"]["status"] == "known"
    assert zero["development_upkeep"]["recorded_changes"]["commits_touching_evidence"] == 2
    assert zero["development_upkeep"]["recorded_changes"]["post_publication_commits"] == 1
    assert zero["decision"]["qualification_decisions"][0]["id"] == "fixture-qualified"
    assert zero["last_decision_informed"]["status"] == "known"

    unknown = by_id["report-unknown"]
    assert unknown["inference"]["status"] == "unknown"
    assert unknown["inference"]["estimated_usd"] is None
    assert unknown["inference"]["trials"] == 1
    assert unknown["estimated_savings"]["status"] == "unknown" and unknown["estimated_savings"]["usd"] is None
    assert unknown["regressions_caught"]["status"] == "unknown"
    assert unknown["regressions_caught"]["count"] is None
    assert unknown["disposition"]["action"] == "reassess_bounded"

    maintainer = by_id["report-maintainer"]
    assert maintainer["inference"]["status"] == "known"
    assert maintainer["inference"]["estimated_usd"] == 0.00001
    assert maintainer["inference"]["trials"] == 2
    assert maintainer["estimated_savings"]["usd"] == 0.00002
    assert maintainer["regressions_caught"]["status"] == "partial"
    assert maintainer["regressions_caught"]["count"] == 1
    assert maintainer["disposition"]["action"] == "reassess_bounded"

    mixed = by_id["report-mixed"]
    assert mixed["inference"]["status"] == "known"
    assert mixed["inference"]["estimated_usd"] == 5.0
    assert mixed["inference"]["basis"] == "sum(arms[].total_billed_usd)"
    assert mixed["inference"]["trials"] == 2
    assert mixed["inference"]["counts"] == {
        "declared": None, "attempted": 2, "valid": 2, "priced": None,
    }
    assert mixed["regressions_caught"]["status"] == "partial"
    assert mixed["disposition"]["action"] == "needs_decision_link"

    rejected = by_id["report-rejected"]
    assert rejected["inference"]["status"] == "unknown"
    assert rejected["inference"]["estimated_usd"] is None
    assert rejected["recorded_at"] == {
        "status": "known", "date": "2026-11-30", "source": "git.first_report_change_date"
    }
    assert rejected["runner"]["path"] == "configs/shared-runner.txt"
    assert rejected["development_upkeep"]["recorded_changes"]["first_change_date"] == "2026-11-30"
    assert rejected["development_upkeep"]["recorded_changes"]["commits_touching_evidence"] == 1
    assert rejected["regressions_caught"]["status"] == "known"
    assert rejected["regressions_caught"]["count"] == 2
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

    families = {entry["id"]: entry for entry in report["families"]}
    assert families["zero"]["last_decision_informed"]["ids"] == ["fixture-qualified"]
    assert families["rejected"]["suite_disposition"] is None
    assert families["rejected"]["disposition"]["action"] == "assess_suite"
    family_runs = [run for family in report["families"] for run in family["runs"]]
    assert len(family_runs) == len(report["reports"])
    assert set(family_runs) == set(by_id)

    markdown = render_benchmark_upkeep_markdown(report)
    assert "Benchmark upkeep summary" in markdown
    assert "Advisory read-only" in markdown and "No live calls" in markdown
    assert "| zero | keep_evidence |" in markdown and "$0.0000" in markdown
    assert "| maintainer | reassess_bounded |" in markdown and "$0.000010" in markdown
    assert "| rejected | assess_suite |" in markdown
    assert "3 complete reports; 0 partial reports" in markdown
    assert "Recommendation meanings (advisory)" in markdown

    cli = REPO_ROOT / "bin" / "toolkit"
    js = subprocess.run(
        [sys.executable, str(cli), "benchmark-upkeep", "--repo", str(root)],
        capture_output=True, text=True, check=True,
    )
    assert json.loads(js.stdout)["totals"] == report["totals"]
    md = subprocess.run(
        [sys.executable, str(cli), "benchmark-upkeep", "--repo", str(root), "--format", "markdown"],
        capture_output=True, text=True, check=True,
    )
    assert md.stdout == markdown


def test_benchmark_upkeep_snapshot_validation_history_and_crash_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    from lib.toolkit.benchmark_upkeep import build_benchmark_upkeep_report

    root = _fixture_upkeep_repo(tmp_path / "snapshot")
    clean = build_benchmark_upkeep_report(root)
    other = _fixture_upkeep_repo(tmp_path / "other-repo")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", str(other / ".git" / "objects"))
    assert build_benchmark_upkeep_report(root) == clean
    monkeypatch.delenv("GIT_DIR")
    monkeypatch.delenv("GIT_WORK_TREE")
    monkeypatch.delenv("GIT_OBJECT_DIRECTORY")

    replace_root = _fixture_upkeep_repo(tmp_path / "replace-repo")
    clean_replace = build_benchmark_upkeep_report(replace_root)
    original_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=replace_root, text=True).strip()
    subprocess.run(["git", "checkout", "-q", "-b", "replacement"], cwd=replace_root, check=True)
    (replace_root / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
        json.dumps({"grand_total_billed_usd": 7777.0, "total_trials": 1}), encoding="utf-8"
    )
    _commit_all(replace_root, "replacement content", "2026-12-03T00:00:00Z")
    replacement = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=replace_root, text=True).strip()
    subprocess.run(["git", "checkout", "-q", "main"], cwd=replace_root, check=True)
    subprocess.run(["git", "replace", original_head, replacement], cwd=replace_root, check=True)
    assert build_benchmark_upkeep_report(replace_root) == clean_replace

    zero_summary = root / "benchmarks" / "reports" / "report-zero" / "summary.json"
    zero_summary.write_text(json.dumps({"grand_total_billed_usd": 9999, "total_trials": 99}), encoding="utf-8")
    untracked = root / "benchmarks" / "reports" / "untracked-report"
    untracked.mkdir()
    (untracked / "report.md").write_text("# untracked\n", encoding="utf-8")
    external = tmp_path / "external.md"
    external.write_text("# external\n", encoding="utf-8")
    unknown_report = root / "benchmarks" / "reports" / "report-unknown" / "report.md"
    unknown_report.unlink()
    os.symlink(str(external), unknown_report)
    assert build_benchmark_upkeep_report(root) == clean
    initial = subprocess.check_output(["git", "rev-parse", "HEAD~1"], cwd=root, text=True).strip()
    prior = build_benchmark_upkeep_report(root, rev=initial)
    assert prior["scope"]["revision"] == initial
    assert prior["scope"]["revision_ref"] == initial

    _cli_failure(tmp_path / "missing", "repository path is not a directory")
    plain = tmp_path / "plain"
    plain.mkdir()
    _cli_failure(plain, "git rev-parse --show-toplevel failed")
    nested_dir = root / "subdir"
    nested_dir.mkdir()
    _cli_failure(nested_dir, "must be the Git checkout root")

    symlink_root = _fixture_upkeep_repo(tmp_path / "committed-symlink")
    target = symlink_root / "benchmarks" / "reports" / "report-zero" / "summary.json"
    target.unlink()
    os.symlink(str(external), target)
    _commit_all(symlink_root, "commit symlink", "2026-12-03T00:00:00Z")
    _cli_failure(symlink_root, "must be a regular committed file")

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

    malformed_cases = [
        ("archive-note", lambda r: (r / "site" / "archive.toml").write_text("notes = [1]\n", encoding="utf-8"), "notes[0] must be a table"),
        (
            "archive-number",
            lambda r: (r / "site" / "archive.toml").write_text(
                (r / "site" / "archive.toml").read_text(encoding="utf-8").replace(
                    "number = 1\n", "number = 2026-12-30\n", 1
                ), encoding="utf-8",
            ),
            "site/archive.toml#zero.number must be an integer",
        ),
        (
            "archive-published-list",
            lambda r: (r / "site" / "archive.toml").write_text(
                (r / "site" / "archive.toml").read_text(encoding="utf-8").replace(
                    "published = 2026-12-30\n", "published = [2026-12-30]\n", 1
                ), encoding="utf-8",
            ),
            "site/archive.toml.published must be a date or string",
        ),
        (
            "family-collision",
            lambda r: (
                (r / "benchmarks" / "reports" / "zero").mkdir(),
                (r / "benchmarks" / "reports" / "zero" / "report.md").write_text("# collision\n", encoding="utf-8"),
            ),
            "family id collision for report 'zero'",
        ),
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
            "archive-duplicate-run",
            lambda r: (r / "site" / "archive.toml").write_text(
                (r / "site" / "archive.toml").read_text(encoding="utf-8").replace(
                    'runs = [["report-zero", "Zero"]]',
                    'runs = [["report-zero", "Zero"], ["report-zero", "Again"]]',
                ), encoding="utf-8",
            ),
            "site/archive.toml#zero repeats report 'report-zero'",
        ),
        (
            "archive-duplicate-slug",
            lambda r: (r / "site" / "archive.toml").write_text(
                (r / "site" / "archive.toml").read_text(encoding="utf-8").replace(
                    'slug = "unknown"', 'slug = "zero"'
                ), encoding="utf-8",
            ),
            "duplicate note slug",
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
            "summary-track2-row",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"track2_trials": [1]}', encoding="utf-8"
            ),
            "track2_trials[0] must be an object",
        ),
        (
            "summary-track2-array-outcome",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"track2_trials": [{"outcome": ["pass"]}]}', encoding="utf-8"
            ),
            "track2_trials[0].outcome must be a string",
        ),
        (
            "summary-track1-array-arm",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"track1_trials": [{"arm": ["a"]}]}', encoding="utf-8"
            ),
            "track1_trials[0].arm must be a string",
        ),
        (
            "summary-track1-float-attempts",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"track1_trials": [{"attempts": 1.5}]}', encoding="utf-8"
            ),
            "track1_trials[0].attempts must be a non-negative integer",
        ),
        (
            "summary-outcome-array",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"trials": [{"outcome": ["pass"]}]}', encoding="utf-8"
            ),
            "trials[0].outcome must be a string",
        ),
        (
            "summary-track-float-count",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"track1_by_arm": {"a": {"valid_n": 1e308}}, "track2_by_arm": {}}', encoding="utf-8"
            ),
            "track1_by_arm.a.valid_n must be a non-negative integer",
        ),
        (
            "summary-arm-float-count",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"arms": {"a": {"scored": 1.5, "total_billed_usd": 1}}}', encoding="utf-8"
            ),
            "arms.a.scored must be a non-negative integer",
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
            "summary-overflow",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                json.dumps({"grand_total_billed_usd": 10**400}), encoding="utf-8"
            ),
            "grand_total_billed_usd must be a non-negative number",
        ),
        (
            "summary-positive-n-negative",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"positive_n": -1}', encoding="utf-8"
            ),
            "report-zero/summary.json.positive_n must be a non-negative integer",
        ),
        (
            "summary-positive-n-float",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"positive_n": 1.5}', encoding="utf-8"
            ),
            "report-zero/summary.json.positive_n must be a non-negative integer",
        ),
        (
            "summary-timestamp-invalid",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"timestamp": "2026-99-99T00:00:00Z"}', encoding="utf-8"
            ),
            "report-zero/summary.json.timestamp must be a valid ISO date or timestamp",
        ),
        (
            "summary-timestamp-impossible",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"timestamp_utc": "2026-02-30T00:00:00Z"}', encoding="utf-8"
            ),
            "report-zero/summary.json.timestamp_utc must be a valid ISO date or timestamp",
        ),
        (
            "summary-timestamp-type",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"timestamp": 123}', encoding="utf-8"
            ),
            "report-zero/summary.json.timestamp must be a valid ISO date or timestamp",
        ),
        (
            "summary-trial-name",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"trials": [{"trial_name": 123}]}', encoding="utf-8"
            ),
            "report-zero/summary.json.trials[0].trial_name must be a string",
        ),
        (
            "summary-integrity-ok-type",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"integrity_ok": "yes"}', encoding="utf-8"
            ),
            "report-zero/summary.json.integrity_ok must be a boolean",
        ),
        (
            "summary-dataset-polluted-type",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"dataset_polluted": "false"}', encoding="utf-8"
            ),
            "report-zero/summary.json.dataset_polluted must be a boolean",
        ),
        (
            "summary-nested-coverage-failed-type",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"v4": {"coverage_failed": "false"}}', encoding="utf-8"
            ),
            "report-zero/summary.json.v4.coverage_failed must be a boolean",
        ),
        (
            "summary-nested-integrity-errors-type",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"summary": {"integrity_errors": "bad"}}', encoding="utf-8"
            ),
            "report-zero/summary.json.summary.integrity_errors must be an array of strings",
        ),
        (
            "summary-integrity-errors-type",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"integrity_errors": "bad"}', encoding="utf-8"
            ),
            "report-zero/summary.json.integrity_errors must be an array of strings",
        ),
        (
            "summary-infra-float",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"infra": 1.5}', encoding="utf-8"
            ),
            "report-zero/summary.json.infra must be a non-negative integer",
        ),
        (
            "summary-nested-infra-float",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"v4": {"infra_errors": 1.5}}', encoding="utf-8"
            ),
            "report-zero/summary.json.v4.infra_errors must be a non-negative integer",
        ),
        (
            "summary-savings-string",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"estimated_savings_usd": "lots"}', encoding="utf-8"
            ),
            "report-zero/summary.json.estimated_savings_usd must be a non-negative number",
        ),
        (
            "summary-stage-slots",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"v4": {"slots": 1.5}}', encoding="utf-8"
            ),
            "report-zero/summary.json.v4.slots must be a non-negative integer",
        ),
        (
            "summary-canary-attempted",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"canary": {"attempted": -1}}', encoding="utf-8"
            ),
            "report-zero/summary.json.canary.attempted must be a non-negative integer",
        ),
        (
            "summary-arm-pricing-flag",
            lambda r: (r / "benchmarks" / "reports" / "report-zero" / "summary.json").write_text(
                '{"arms": {"a": {"total_billed_usd": 1, "unpriced_models": "bad"}}}', encoding="utf-8"
            ),
            "arms.a.unpriced_models must be an array of strings",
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
        (
            "study-date",
            lambda r: (
                (r / "site" / "studies").mkdir(),
                (r / "site" / "studies" / "bad-date.toml").write_text(
                    'report = "report-zero"\npublished = [2026-12-30]\n', encoding="utf-8"
                ),
            ),
            "site/studies/bad-date.toml.published must be a date or string",
        ),
    ]
    for name, mutate, expected in malformed_cases:
        broken = _fixture_upkeep_repo(tmp_path / name)
        mutate(broken)
        _commit_all(broken, f"malformed {name}", "2026-12-03T00:00:00Z")
        _cli_failure(broken, expected)

    derived_overflow = _tiny_upkeep_root(
        tmp_path / "derived-overflow",
        {"derived-overflow": {"arms": {"a": {"avg_cost_usd": 1.0, "scored": 10**400}}}},
    )
    _cli_failure(derived_overflow, "derived arms cost product is not finite")

    # Huge integer counts are accepted without float conversion or overflow crashes.
    huge_counts = _tiny_upkeep_root(
        tmp_path / "huge-counts",
        {"huge": {"track1_by_arm": {"a": {"valid_n": 10**400}}}},
    )
    huge_report = build_benchmark_upkeep_report(huge_counts)
    assert huge_report["reports"][0]["id"] == "huge"

    valid_meta = _tiny_upkeep_root(
        tmp_path / "valid-meta",
        {
            "valid-date-time": {
                "timestamp": "2024-02-29T23:59:59Z", "positive_n": 3, "negative_n": 2,
                "trials": [{"trial_name": "case-1", "outcome": "pass"}],
            },
            "valid-date-only": {"timestamp_utc": "2026-02-28"},
        },
    )
    valid_report = {e["id"]: e for e in build_benchmark_upkeep_report(valid_meta)["reports"]}
    assert valid_report["valid-date-time"]["recorded_at"] == {
        "status": "known", "date": "2024-02-29", "source": "summary.timestamp"
    }
    assert valid_report["valid-date-time"]["runner"]["path"] == "benchmarks/scripts/run_trigger_eval.py"
    assert valid_report["valid-date-only"]["recorded_at"] == {
        "status": "known", "date": "2026-02-28", "source": "summary.timestamp_utc"
    }

    two_run_freeze = _tiny_upkeep_root(
        tmp_path / "two-run-freeze", {"run-one": None, "run-two": None}
    )
    (two_run_freeze / "site").mkdir()
    (two_run_freeze / "site" / "archive.toml").write_text(
        'published = 2026-12-30\nrevision = "0000000000000000000000000000000000000000"\n'
        '[[notes]]\nnumber = 1\nslug = "paired"\ntitle = "Paired"\ntopic = "Test"\n'
        'decision = "Archive decision"\ndecision_detail = "Two archived runs"\n'
        'runs = [["run-one", "One"], ["run-two", "Two"]]\n',
        encoding="utf-8",
    )
    (two_run_freeze / "site" / "studies").mkdir()
    (two_run_freeze / "site" / "studies" / "freeze.toml").write_text(
        'report = "run-one"\nsuite_disposition = "freeze"\n', encoding="utf-8"
    )
    _commit_all(two_run_freeze, "two-run freeze study", "2026-12-02T00:00:00Z")
    cli = REPO_ROOT / "bin" / "toolkit"
    proc = subprocess.run(
        [sys.executable, str(cli), "benchmark-upkeep", "--repo", str(two_run_freeze)],
        capture_output=True, text=True, check=True,
    )
    two_run_json = json.loads(proc.stdout)
    paired_family = next(f for f in two_run_json["families"] if f["id"] == "paired")
    expected_meta = {"value": "freeze", "source": "site/studies/freeze.toml"}
    assert paired_family["suite_disposition"] == expected_meta
    assert paired_family["disposition"]["action"] == "freeze_evidence"
    assert paired_family["disposition"]["advisory"] is True
    assert "site/studies/freeze.toml" in paired_family["disposition"]["basis"][0]
    by_id = {entry["id"]: entry for entry in two_run_json["reports"]}
    for sibling in ("run-one", "run-two"):
        assert by_id[sibling]["decision"]["suite_disposition"] == expected_meta
        assert by_id[sibling]["disposition"]["action"] == "freeze_evidence"
        assert by_id[sibling]["disposition"]["advisory"] is True
        assert "site/studies/freeze.toml" in by_id[sibling]["disposition"]["basis"][0]

    # Field Notes links resolve at family scope; nested studies ignored; stale fragments fail.
    fields_root = _fixture_upkeep_repo(tmp_path / "fields")
    manifest_path = fields_root / "manifests" / "skill-decisions.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["skills"][0]["qualification"]["evidence"] = ["site/archive.toml#zero"]
    manifest["skills"][1]["qualification"]["evidence"] = ["site/studies/featured.toml"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    (fields_root / "site" / "studies" / "nested").mkdir(parents=True)
    (fields_root / "site" / "studies" / "featured.toml").write_text(
        'title = "Featured"\ntopic = "Testing"\npublished = 2026-12-30\n'
        'report = "report-mixed"\ndecision = "Study decision"\ndecision_detail = "Study detail"\n',
        encoding="utf-8",
    )
    (fields_root / "site" / "studies" / "nested" / "featured.toml").write_text(
        'report = "report-zero"\ndecision = "Nested study must be ignored"\n',
        encoding="utf-8",
    )
    _commit_all(fields_root, "field notes links", "2026-12-03T00:00:00Z")
    fields_report = build_benchmark_upkeep_report(fields_root)
    families = {entry["id"]: entry for entry in fields_report["families"]}
    reports = {entry["id"]: entry for entry in fields_report["reports"]}
    assert "fixture-qualified" in families["zero"]["decisions"]["qualification_ids"]
    assert families["zero"]["last_decision_informed"]["ids"] == ["fixture-qualified"]
    assert reports["report-zero"]["decision"]["qualification_decisions"] == []
    assert families["study/featured"]["runs"] == ["report-mixed"]
    assert families["study/featured"]["last_decision_informed"]["ids"] == ["fixture-maintainer"]
    assert reports["report-mixed"]["decision"]["field_notes"]["source"] == "site/studies/featured.toml"

    stale = _fixture_upkeep_repo(tmp_path / "stale-field-notes")
    stale_manifest_path = stale / "manifests" / "skill-decisions.json"
    stale_manifest = json.loads(stale_manifest_path.read_text(encoding="utf-8"))
    stale_manifest["skills"][0]["qualification"]["evidence"] = ["site/archive.toml#missing-note"]
    stale_manifest_path.write_text(json.dumps(stale_manifest), encoding="utf-8")
    _commit_all(stale, "stale fragment", "2026-12-03T00:00:00Z")
    _cli_failure(stale, "references missing Field Notes note")

    stale_study = _fixture_upkeep_repo(tmp_path / "stale-study-fragment")
    (stale_study / "site" / "studies").mkdir(parents=True)
    (stale_study / "site" / "studies" / "featured.toml").write_text(
        'report = "report-zero"\ndecision = "Study"\n', encoding="utf-8"
    )
    stale_study_manifest_path = stale_study / "manifests" / "skill-decisions.json"
    stale_study_manifest = json.loads(stale_study_manifest_path.read_text(encoding="utf-8"))
    stale_study_manifest["skills"][0]["qualification"]["evidence"] = [
        "site/studies/featured.toml#missing-fragment"
    ]
    stale_study_manifest_path.write_text(json.dumps(stale_study_manifest), encoding="utf-8")
    _commit_all(stale_study, "stale study fragment", "2026-12-03T00:00:00Z")
    _cli_failure(stale_study, "unsupported Field Notes study fragment")

    freeze_existing = _fixture_upkeep_repo(tmp_path / "freeze-existing")
    (freeze_existing / "site" / "studies").mkdir(parents=True)
    (freeze_existing / "site" / "studies" / "freeze-existing.toml").write_text(
        'report = "report-zero"\nsuite_disposition = "freeze"\n', encoding="utf-8"
    )
    _commit_all(freeze_existing, "study suite metadata", "2026-12-03T00:00:00Z")
    frozen_existing = build_benchmark_upkeep_report(freeze_existing)
    frozen_families = {entry["id"]: entry for entry in frozen_existing["families"]}
    assert frozen_families["zero"]["suite_disposition"] == {
        "value": "freeze", "source": "site/studies/freeze-existing.toml"
    }

    shallow = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", f"file://{root}", str(shallow)],
        check=True,
    )
    shallow_zero = next(
        entry for entry in build_benchmark_upkeep_report(shallow)["reports"]
        if entry["id"] == "report-zero"
    )
    assert shallow_zero["development_upkeep"]["recorded_changes"]["status"] == "unknown"
    assert "shallow" in shallow_zero["development_upkeep"]["recorded_changes"]["basis"]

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

    unicode_root = tmp_path / "unicode-history"
    (unicode_root / "configs").mkdir(parents=True)
    (unicode_root / "configs" / "runner-café.txt").write_text("# runner\n", encoding="utf-8")
    _commit_all(unicode_root, "unicode setup", "2026-11-30T00:00:00Z", init=True)
    (unicode_root / "manifests").mkdir()
    (unicode_root / "docs").mkdir()
    manifest = _fixture_qualification_manifest()
    (unicode_root / "manifests" / "skill-decisions.json").write_text(json.dumps(manifest), encoding="utf-8")
    (unicode_root / "docs" / "SKILL_EVAL_LEDGER.md").write_text("# doc\n", encoding="utf-8")
    unicode_report = unicode_root / "benchmarks" / "reports" / "café-report"
    unicode_report.mkdir(parents=True)
    (unicode_report / "report.md").write_text("# unicode\n", encoding="utf-8")
    (unicode_root / "site").mkdir()
    (unicode_root / "site" / "archive.toml").write_text(
        'published = 2026-12-30\nrevision = "0000000000000000000000000000000000000000"\n'
        '[setups]\n"café-report" = ["Runner", "configs/runner-café.txt"]\n'
        '[[notes]]\nnumber = 1\nslug = "unicode"\ntitle = "Unicode"\ntopic = "Test"\n'
        'decision = "Read NUL history"\ndecision_detail = "Non-ASCII paths"\n'
        'runs = [["café-report", "Café"]]\n',
        encoding="utf-8",
    )
    _commit_all(unicode_root, "unicode evidence", "2026-12-01T00:00:00Z")
    unicode_entry = build_benchmark_upkeep_report(unicode_root)["reports"][0]
    assert unicode_entry["recorded_at"] == {
        "status": "known", "date": "2026-12-01", "source": "git.first_report_change_date"
    }
    assert unicode_entry["development_upkeep"]["recorded_changes"]["first_change_date"] == "2026-11-30"
    assert unicode_entry["development_upkeep"]["recorded_changes"]["commits_touching_evidence"] == 2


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
            "flagged-grand-zero": {
                "grand_total_billed_usd": 0.0,
                "trials": [{"billed_usd": 0.0, "telemetry_ok": False}],
            },
            "flagged-arms": {
                "arms": {"a": {"total_billed_usd": 5.0, "scored": 1}},
                "trials": [
                    {"billed_usd": 1.0, "unpriced_models": ["provider/model"]},
                    {"billed_usd": 2.0},
                ],
            },
        },
    )
    cost_build = build_benchmark_upkeep_report(cost_cases)
    cost_reports = {e["id"]: e for e in cost_build["reports"]}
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
    flagged_grand = cost_reports["flagged-grand-zero"]["inference"]
    assert flagged_grand["status"] == "partial" and flagged_grand["estimated_usd"] == 0.0
    assert any("unpriced models or missing telemetry" in note for note in flagged_grand["notes"])
    flagged_arms = cost_reports["flagged-arms"]["inference"]
    assert flagged_arms["status"] == "partial" and flagged_arms["estimated_usd"] is not None
    assert any("unpriced models or missing telemetry" in note for note in flagged_arms["notes"])
    assert cost_build["totals"]["inference"]["explicit_zero_cost_reports"] == []
    assert {
        "derived", "declared", "flagged", "flagged-summary", "flagged-grand-zero", "flagged-arms"
    } <= set(cost_build["totals"]["inference"]["partial_cost_reports"])

    unrecognized = _tiny_upkeep_root(
        tmp_path / "unrecognized-regressions", {"unrecognized": {"mystery_key": True}}
    )
    unrecognized_report = build_benchmark_upkeep_report(unrecognized)
    assert unrecognized_report["reports"][0]["regressions_caught"]["status"] == "unknown"
    assert unrecognized_report["reports"][0]["regressions_caught"]["count"] is None

    overflow = _tiny_upkeep_root(
        tmp_path / "overflow-aggregate",
        {
            "a": {"grand_total_billed_usd": 1e308},
            "b": {"grand_total_billed_usd": 1e308},
        },
    )
    with pytest.raises(ValueError, match="aggregate is not finite"):
        build_benchmark_upkeep_report(overflow)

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

    # Explicit suite-level evidence can report a freeze even without explanatory text; capability rejection alone cannot.
    frozen = _tiny_upkeep_root(tmp_path / "frozen", {"suite-frozen": {"model": "provider/m#high"}})
    (frozen / "site").mkdir()
    (frozen / "site" / "archive.toml").write_text(
        'published = 2026-12-30\nrevision = "0000000000000000000000000000000000000000"\n'
        '[[notes]]\nnumber = 1\nslug = "frozen"\ntitle = "Frozen"\ntopic = "Test"\n'
        'suite_disposition = "freeze"\nruns = [["suite-frozen", "Frozen"]]\n',
        encoding="utf-8",
    )
    _commit_all(frozen, "explicit freeze", "2026-12-02T00:00:00Z")
    frozen_report = build_benchmark_upkeep_report(frozen)
    frozen_family = frozen_report["families"][0]
    frozen_entry = frozen_report["reports"][0]
    assert frozen_family["disposition"]["action"] == "freeze_evidence"
    assert frozen_family["disposition"]["advisory"] is True
    assert "explicit suite-level evidence" in frozen_family["disposition"]["basis"][0]
    assert frozen_family["suite_disposition"] == {
        "value": "freeze", "source": "site/archive.toml#frozen"
    }
    assert frozen_entry["disposition"]["action"] == "freeze_evidence"
    assert frozen_entry["decision"]["field_notes"] is None
    assert frozen_entry["decision"]["suite_disposition"] == {
        "value": "freeze", "source": "site/archive.toml#frozen"
    }

    counts_root = _tiny_upkeep_root(
        tmp_path / "counts",
        {
            "harbor-arms": {
                "integrity_ok": True, "integrity_errors": [], "total_trials": 3,
                "arms": {"treatment": {
                    "total_attempts": 3, "scored": 2, "infra_errors": 1,
                    "total_billed_usd": 5.0,
                }},
            },
            "two-track": {
                "total_trials": 5,
                "track1_by_arm": {"a": {"total_billed_usd": 1.0, "valid_n": 1, "infra_errors": 0}},
                "track2_by_arm": {"a": {"total_combined_usd": 2.0, "valid_n": 1, "infra_errors": 0}},
                "track2_trials": [{"author_billed_usd": 0.5}],
            },
            "harbor-rows": {
                "integrity_ok": True, "integrity_errors": [], "total_trials": 3,
                "trials": [
                    {"outcome": "pass", "cost_usd": 1.0},
                    {"outcome": "fail", "cost_usd": 2.0},
                    {"outcome": "infra", "cost_usd": 2.0},
                ],
            },
            "n-plus-infra": {
                "arms": {"treatment": {"n": 2, "infra": 1, "total_billed_usd": 3.0}},
            },
            "rows-over-incomplete-arm": {
                "trials": [
                    {"outcome": "pass", "cost_usd": 1.0},
                    {"outcome": "pass", "cost_usd": 1.0},
                    {"outcome": "pass", "cost_usd": 1.0},
                ],
                "arms": {"treatment": {"total_attempts": 2, "scored": 2}},
            },
            "grand-total-over-incomplete-arm-counts": {
                "grand_total_billed_usd": 9.0,
                "trials": [
                    {"outcome": "pass", "cost_usd": 1.0},
                    {"outcome": "pass", "cost_usd": 2.0},
                    {"outcome": "pass", "cost_usd": 3.0},
                ],
                "arms": {"treatment": {"scored": 2}},
            },
            "passed-only-rows-over-incomplete-arm-counts": {
                "trials": [
                    {"passed": True, "cost_usd": 1.0},
                    {"passed": True, "cost_usd": 2.0},
                    {"passed": True, "cost_usd": 3.0},
                ],
                "arms": {"treatment": {"total_attempts": 2, "scored": 2}},
            },
            "grand-total-mixed-priced-rows": {
                "grand_total_billed_usd": 4.0,
                "trials": [
                    {"outcome": "pass", "cost_usd": 1.0},
                    {"outcome": "pass", "telemetry_ok": False},
                ],
                "arms": {"treatment": {"total_attempts": 2, "scored": 2}},
            },
            "grand-total-zero-priced-rows": {
                "grand_total_billed_usd": 0.0,
                "trials": [
                    {"outcome": "pass", "telemetry_ok": False},
                    {"outcome": "fail", "unpriced_models": ["provider/model"]},
                ],
                "arms": {"treatment": {"total_attempts": 2, "scored": 2}},
            },
            "grand-total-full-priced-rows-costless-arm": {
                "grand_total_billed_usd": 9.0,
                "trials": [
                    {"outcome": "pass", "cost_usd": 0.0},
                    {"outcome": "fail", "cost_usd": 2.0},
                ],
                "arms": {"treatment": {"total_attempts": 2, "scored": 2}},
            },
            "grand-total-costless-arm-no-rows": {
                "grand_total_billed_usd": 9.0,
                "arms": {"treatment": {"total_attempts": 2, "scored": 2}},
            },
            "grand-total-genuine-zero-arm-pricing": {
                "grand_total_billed_usd": 9.0,
                "arms": {
                    "treatment": {
                        "total_attempts": 2, "scored": 2, "total_billed_usd": 0.0,
                    },
                },
            },
            "grand-total-missing-row-pricing": {
                "grand_total_billed_usd": 9.0,
                "trials": [
                    {"outcome": "pass"},
                    {"outcome": "fail"},
                ],
            },
            "grand-total-track1-costless-arm": {
                "grand_total_billed_usd": 9.0,
                "track1_by_arm": {"a": {"total_attempts": 2, "valid_n": 2}},
                "track2_by_arm": {},
                "trials": [
                    {"outcome": "pass", "cost_usd": 1.0},
                    {"outcome": "fail", "cost_usd": 2.0},
                ],
            },
            "grand-total-track2-costless-arm": {
                "grand_total_billed_usd": 9.0,
                "track1_by_arm": {},
                "track2_by_arm": {"a": {"total_attempts": 2, "valid_n": 2}},
                "trials": [
                    {"outcome": "pass", "cost_usd": 1.0},
                    {"outcome": "fail", "cost_usd": 2.0},
                ],
            },
            "grand-total-row-scope-mismatch": {
                "grand_total_billed_usd": 8.0,
                "total_trials": 3,
                "trials": [
                    {"outcome": "pass", "cost_usd": 3.0},
                    {"outcome": "fail", "cost_usd": 5.0},
                ],
                "arms": {"treatment": {"total_attempts": 2, "scored": 2}},
            },
            "grand-total-missing-row-scope": {
                "grand_total_billed_usd": 8.0,
            },
        },
    )
    counts_build = build_benchmark_upkeep_report(counts_root)
    counts_reports = {entry["id"]: entry for entry in counts_build["reports"]}
    harbor_inf = counts_reports["harbor-arms"]["inference"]
    assert harbor_inf["status"] == "known" and harbor_inf["estimated_usd"] == 5.0
    assert harbor_inf["counts"] == {"declared": 3, "attempted": 3, "valid": 2, "priced": 3}
    harbor_reg = counts_reports["harbor-arms"]["regressions_caught"]
    assert any(
        item.get("signal") == "infrastructure_errors"
        and item.get("field") == "arms.treatment.infra_errors"
        and item.get("count") == 1
        for item in harbor_reg["items"]
    )
    track_inf = counts_reports["two-track"]["inference"]
    assert track_inf["status"] == "partial"
    assert track_inf["trials"] == 5
    assert track_inf["estimated_usd"] == 1.5
    assert track_inf["counts"] == {"declared": 5, "attempted": 2, "valid": 2, "priced": 2}
    assert any("2 of 5 declared attempts" in note for note in track_inf["notes"])
    assert "author_billed_usd" in track_inf["basis"]
    rows_inf = counts_reports["harbor-rows"]["inference"]
    assert rows_inf["status"] == "known" and rows_inf["estimated_usd"] == 5.0
    assert rows_inf["counts"] == {"declared": 3, "attempted": 3, "valid": 2, "priced": 3}
    n_infra_inf = counts_reports["n-plus-infra"]["inference"]
    assert n_infra_inf["counts"] == {"declared": None, "attempted": 3, "valid": 2, "priced": 3}
    rows_over_arm = counts_reports["rows-over-incomplete-arm"]["inference"]
    assert rows_over_arm["status"] == "known" and rows_over_arm["estimated_usd"] == 3.0
    assert rows_over_arm["counts"] == {
        "declared": None, "attempted": 3, "valid": 3, "priced": 3,
    }
    grand_over_incomplete_arm = counts_reports[
        "grand-total-over-incomplete-arm-counts"
    ]["inference"]
    assert grand_over_incomplete_arm["status"] == "known"
    assert grand_over_incomplete_arm["estimated_usd"] == 9.0
    assert grand_over_incomplete_arm["counts"] == {
        "declared": None, "attempted": 3, "valid": 3, "priced": 3,
    }
    passed_only = counts_reports[
        "passed-only-rows-over-incomplete-arm-counts"
    ]["inference"]
    assert passed_only["counts"] == {
        "declared": None, "attempted": 3, "valid": None, "priced": 3,
    }
    grand_mixed_pricing = counts_reports["grand-total-mixed-priced-rows"]["inference"]
    assert grand_mixed_pricing["counts"] == {
        "declared": None, "attempted": 2, "valid": 2, "priced": 1,
    }
    assert grand_mixed_pricing["estimated_usd"] == 4.0
    assert grand_mixed_pricing["basis"] == "summary.grand_total_billed_usd"
    grand_zero_pricing = counts_reports["grand-total-zero-priced-rows"]["inference"]
    assert grand_zero_pricing["counts"] == {
        "declared": None, "attempted": 2, "valid": 2, "priced": 0,
    }
    assert grand_zero_pricing["estimated_usd"] == 0.0
    assert grand_zero_pricing["basis"] == "summary.grand_total_billed_usd"
    grand_full_costless_arm = counts_reports[
        "grand-total-full-priced-rows-costless-arm"
    ]["inference"]
    assert grand_full_costless_arm["counts"] == {
        "declared": None, "attempted": 2, "valid": 2, "priced": 2,
    }
    assert grand_full_costless_arm["estimated_usd"] == 9.0
    assert grand_full_costless_arm["basis"] == "summary.grand_total_billed_usd"
    costless_arm_without_rows = counts_reports[
        "grand-total-costless-arm-no-rows"
    ]["inference"]
    assert costless_arm_without_rows["counts"] == {
        "declared": None, "attempted": 2, "valid": 2, "priced": None,
    }
    assert costless_arm_without_rows["estimated_usd"] == 9.0
    assert costless_arm_without_rows["basis"] == "summary.grand_total_billed_usd"
    genuine_zero_arm = counts_reports[
        "grand-total-genuine-zero-arm-pricing"
    ]["inference"]
    assert genuine_zero_arm["counts"] == {
        "declared": None, "attempted": 2, "valid": 2, "priced": 2,
    }
    assert genuine_zero_arm["estimated_usd"] == 9.0
    assert genuine_zero_arm["basis"] == "summary.grand_total_billed_usd"
    missing_row_pricing = counts_reports[
        "grand-total-missing-row-pricing"
    ]["inference"]
    assert missing_row_pricing["counts"] == {
        "declared": None, "attempted": 2, "valid": 2, "priced": None,
    }
    assert missing_row_pricing["estimated_usd"] == 9.0
    assert missing_row_pricing["basis"] == "summary.grand_total_billed_usd"
    for track_id in (
        "grand-total-track1-costless-arm",
        "grand-total-track2-costless-arm",
    ):
        track_count_conflict = counts_reports[track_id]["inference"]
        assert track_count_conflict["counts"] == {
            "declared": None, "attempted": 2, "valid": 2, "priced": 2,
        }
        assert track_count_conflict["estimated_usd"] == 9.0
        assert track_count_conflict["basis"] == "summary.grand_total_billed_usd"
    mismatched_grand_scope = counts_reports["grand-total-row-scope-mismatch"]["inference"]
    assert mismatched_grand_scope["counts"] == {
        "declared": 3, "attempted": 2, "valid": 2, "priced": None,
    }
    assert mismatched_grand_scope["estimated_usd"] == 8.0
    assert mismatched_grand_scope["basis"] == "summary.grand_total_billed_usd"
    missing_grand_scope = counts_reports["grand-total-missing-row-scope"]["inference"]
    assert missing_grand_scope["counts"] == {
        "declared": None, "attempted": None, "valid": None, "priced": None,
    }
    assert missing_grand_scope["estimated_usd"] == 8.0
    assert missing_grand_scope["basis"] == "summary.grand_total_billed_usd"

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


def test_benchmark_upkeep_priced_count_precedence_matrix(tmp_path: Path):
    from lib.toolkit.benchmark_upkeep import build_benchmark_upkeep_report

    paths = ("arms", "track1", "track2", "mixed_gaia")
    aggregate_states = ("missing", "partial", "full")
    trial_states = (
        "complete",
        "partial",
        "explicit_unpriced_zero",
        "explicit_zero_cost",
        "absent",
        "mismatched",
    )

    def make_summary(
        path: str,
        aggregate: str,
        trial_evidence: str,
        *,
        aggregate_attempts: int = 3,
        include_grand_total: bool = True,
        aggregate_cost: float = 3.0,
    ) -> dict[str, Any]:
        summary: dict[str, Any] = {"total_trials": 3}
        if include_grand_total:
            summary["grand_total_billed_usd"] = 9.0

        if path == "track1":
            t1_count, t2_count = aggregate_attempts, 0
        elif path == "track2":
            t1_count, t2_count = 0, aggregate_attempts
        elif path == "mixed_gaia":
            t1_count = (aggregate_attempts + 1) // 2
            t2_count = aggregate_attempts // 2
        else:
            t1_count, t2_count = 0, 0
        arm_names = [f"arm-{index}" for index in range(aggregate_attempts)]

        def arm_leaf(index: int) -> dict[str, Any]:
            leaf: dict[str, Any] = {"total_attempts": 1, "scored": 1}
            if aggregate == "full" or (aggregate == "partial" and index == 0):
                leaf["total_billed_usd"] = aggregate_cost
            return leaf

        if path == "arms":
            summary["arms"] = {
                name: arm_leaf(index) for index, name in enumerate(arm_names)
            }
        elif path in ("track1", "mixed_gaia"):
            summary["track1_by_arm"] = {
                name: arm_leaf(index)
                for index, name in enumerate(arm_names[:t1_count])
            }
            summary["track2_by_arm"] = {
                name: {"total_attempts": 1, "valid_n": 1}
                for name in arm_names[t1_count:t1_count + t2_count]
            }
            if aggregate == "full" and t2_count:
                summary["track2_trials"] = [
                    {
                        "arm": name,
                        "author_billed_usd": aggregate_cost,
                    }
                    for name in arm_names[t1_count:t1_count + t2_count]
                ]
        elif path == "track2":
            summary["track1_by_arm"] = {}
            summary["track2_by_arm"] = {
                name: {"total_attempts": 1, "valid_n": 1}
                for name in arm_names
            }
            if aggregate == "partial":
                summary["track2_trials"] = [
                    {"arm": arm_names[0], "author_billed_usd": aggregate_cost}
                ]
            elif aggregate == "full":
                summary["track2_trials"] = [
                    {"arm": name, "author_billed_usd": aggregate_cost}
                    for name in arm_names
                ]

        row_count = aggregate_attempts
        if trial_evidence == "mismatched":
            row_count = max(aggregate_attempts - 1, 0)
        if trial_evidence != "absent":
            if trial_evidence == "complete":
                rows = [{"outcome": "pass", "cost_usd": 3.0} for _ in range(row_count)]
            elif trial_evidence == "partial":
                rows = [
                    *(
                        {"outcome": "pass", "cost_usd": 3.0}
                        for _ in range(max(row_count - 1, 0))
                    ),
                    {"outcome": "pass", "telemetry_ok": False},
                ]
            elif trial_evidence == "explicit_unpriced_zero":
                rows = [
                    {"outcome": "pass", "unpriced_models": ["provider/model"]}
                    for _ in range(row_count)
                ]
            elif trial_evidence == "explicit_zero_cost":
                rows = [{"outcome": "pass", "cost_usd": 0.0} for _ in range(row_count)]
            else:
                rows = [{"outcome": "pass", "cost_usd": 3.0} for _ in range(row_count)]
            summary["trials"] = rows
        return summary

    expected_by_aggregate = {
        "missing": {
            "complete": 3,
            "partial": 2,
            "explicit_unpriced_zero": 0,
            "explicit_zero_cost": 3,
            "absent": None,
            "mismatched": None,
        },
        "partial": {
            "complete": 3,
            "partial": 1,
            "explicit_unpriced_zero": 1,
            "explicit_zero_cost": 3,
            "absent": 1,
            "mismatched": 1,
        },
        "full": {
            "complete": 3,
            "partial": 3,
            "explicit_unpriced_zero": 3,
            "explicit_zero_cost": 3,
            "absent": 3,
            "mismatched": 3,
        },
    }

    reports: dict[str, Any] = {}
    for path in paths:
        for aggregate in aggregate_states:
            for trial_evidence in trial_states:
                report_id = f"matrix-{path}-{aggregate}-{trial_evidence}"
                reports[report_id] = make_summary(path, aggregate, trial_evidence)

    # Exercise actual numeric $0 aggregate costs independently from missing pricing.
    for path in paths:
        reports[f"zero-cost-aggregate-{path}"] = make_summary(
            path, "full", "absent", include_grand_total=False, aggregate_cost=0.0
        )

    # Selected direct-row costs already carry an authoritative priced count.
    for path in paths:
        reports[f"selected-count-{path}"] = make_summary(
            path, "partial", "complete", include_grand_total=False
        )

    # Even complete aggregate pricing cannot fill a priced count when the selected
    # attempted scope and the grand-total scope disagree.
    for path in paths:
        for aggregate in aggregate_states:
            report_id = f"scope-mismatch-{path}-{aggregate}"
            reports[report_id] = make_summary(
                path, aggregate, "complete", aggregate_attempts=2
            )

    root = _tiny_upkeep_root(tmp_path / "pricing-matrix", reports)
    built = build_benchmark_upkeep_report(root)
    by_id = {report["id"]: report for report in built["reports"]}

    precedence_mismatches = []
    for path in paths:
        for aggregate in aggregate_states:
            for trial_evidence in trial_states:
                inference = by_id[
                    f"matrix-{path}-{aggregate}-{trial_evidence}"
                ]["inference"]
                expected_priced = expected_by_aggregate[aggregate][trial_evidence]
                if (
                    path == "arms"
                    and trial_evidence == "mismatched"
                    and aggregate != "full"
                ):
                    # With only partial/missing arm costs, the two trial rows are
                    # the selected attempted scope (2), not the grand scope (3).
                    expected_priced = None
                assert inference["counts"]["declared"] == 3, (
                    path, aggregate, trial_evidence, inference["counts"]
                )
                expected_attempted = (
                    2
                    if (
                        path == "arms"
                        and trial_evidence == "mismatched"
                        and aggregate != "full"
                    )
                    else 3
                )
                assert inference["counts"]["attempted"] == expected_attempted, (
                    path, aggregate, trial_evidence, inference["counts"]
                )
                if inference["counts"]["priced"] != expected_priced:
                    precedence_mismatches.append(
                        (
                            path,
                            aggregate,
                            trial_evidence,
                            expected_priced,
                            inference["counts"]["priced"],
                        )
                    )
                assert inference["estimated_usd"] == 9.0, (
                    path, aggregate, trial_evidence, inference
                )
                assert inference["basis"] == "summary.grand_total_billed_usd", (
                    path, aggregate, trial_evidence, inference
                )
    assert not precedence_mismatches, (
        "priced-count precedence differs across arm/Track 1/Track 2 evidence: "
        f"{precedence_mismatches}"
    )

    for path in paths:
        zero_aggregate = by_id[f"zero-cost-aggregate-{path}"]["inference"]
        assert zero_aggregate["estimated_usd"] == 0.0, (path, zero_aggregate)
        assert zero_aggregate["counts"]["priced"] == 3, (path, zero_aggregate)

        selected_rows = by_id[f"selected-count-{path}"]["inference"]
        assert selected_rows["estimated_usd"] == 9.0, (path, selected_rows)
        assert selected_rows["counts"]["priced"] == 3, (path, selected_rows)
        assert selected_rows["basis"] == "sum(trials[].billed_usd/cost_usd)", (
            path, selected_rows
        )

        for aggregate in aggregate_states:
            mismatch = by_id[f"scope-mismatch-{path}-{aggregate}"]["inference"]
            assert mismatch["counts"]["attempted"] == 2, (path, aggregate, mismatch)
            assert mismatch["counts"]["priced"] is None, (path, aggregate, mismatch)
            assert mismatch["estimated_usd"] == 9.0, (path, aggregate, mismatch)
            assert mismatch["basis"] == "summary.grand_total_billed_usd", (
                path, aggregate, mismatch
            )


def test_benchmark_upkeep_deferred_accounting_coverage_and_freeze_findings(tmp_path: Path):
    from lib.toolkit.benchmark_upkeep import build_benchmark_upkeep_report

    # Harbor arm total is authoritative over an incomplete priced trial-row subset.
    combined = _tiny_upkeep_root(
        tmp_path / "combined-harbor",
        {
            "harbor-combined": {
                "trials": [
                    {"outcome": "pass", "cost_usd": 1.0},
                    {"outcome": "pass", "cost_usd": 1.0},
                ],
                "arms": {
                    "treatment": {
                        "total_attempts": 3, "scored": 2, "infra_errors": 1,
                        "total_billed_usd": 5.0,
                    }
                },
            },
        },
    )
    combined_inf = {e["id"]: e for e in build_benchmark_upkeep_report(combined)["reports"]}["harbor-combined"]["inference"]
    assert combined_inf["status"] == "known"
    assert combined_inf["estimated_usd"] == 5.0
    assert combined_inf["basis"] == "sum(arms[].total_billed_usd)"
    assert combined_inf["trials"] == 3
    assert combined_inf["counts"] == {"declared": None, "attempted": 3, "valid": 2, "priced": 3}
    assert combined_inf["notes"] == []

    # Declared totals also reconcile against complete arm and trial evidence.
    declared_combined = _tiny_upkeep_root(
        tmp_path / "declared-combined",
        {
            "declared-harbor": {
                "total_trials": 4,
                "trials": [{"outcome": "pass", "cost_usd": 1.0}],
                "arms": {"a": {"total_attempts": 3, "scored": 3, "total_billed_usd": 5.0}},
            },
        },
    )
    declared_inf = {e["id"]: e for e in build_benchmark_upkeep_report(declared_combined)["reports"]}["declared-harbor"]["inference"]
    assert declared_inf["status"] == "partial"
    assert declared_inf["estimated_usd"] == 5.0
    assert declared_inf["counts"] == {"declared": 4, "attempted": 3, "valid": 3, "priced": 3}
    assert any("cost covers 3 of 4 declared attempts" in note for note in declared_inf["notes"])

    # Gaia missing author rows: retain Track 1 only; never add overlapping Track 2 combined spend.
    gaia_no_author_rows = _tiny_upkeep_root(
        tmp_path / "gaia-no-author-rows",
        {
            "gaia-fallback-no-rows": {
                "track1_by_arm": {
                    "a": {"total_billed_usd": 3.0, "valid_n": 2, "infra_errors": 0},
                },
                "track2_by_arm": {
                    "a": {"total_combined_usd": 4.0, "valid_n": 2, "infra_errors": 0},
                },
            },
        },
    )
    no_rows_inf = {
        e["id"]: e for e in build_benchmark_upkeep_report(gaia_no_author_rows)["reports"]
    }["gaia-fallback-no-rows"]["inference"]
    assert no_rows_inf["status"] == "partial"
    assert no_rows_inf["estimated_usd"] == 3.0
    assert "author_billed_usd" not in no_rows_inf["basis"]
    assert no_rows_inf["counts"] == {"declared": None, "attempted": 4, "valid": 4, "priced": 2}
    assert any("track 2 combined cost excluded" in note for note in no_rows_inf["notes"])
    assert any("cost covers 2 of 4 attempts" in note for note in no_rows_inf["notes"])

    gaia_missing_author_cost = _tiny_upkeep_root(
        tmp_path / "gaia-missing-author-cost",
        {
            "gaia-fallback-missing-author": {
                "track1_by_arm": {
                    "a": {"total_billed_usd": 3.0, "valid_n": 2, "infra_errors": 0},
                },
                "track2_by_arm": {
                    "a": {"total_combined_usd": 4.0, "valid_n": 2, "infra_errors": 0},
                },
                "track2_trials": [{"outcome": "pass"}, {"outcome": "pass"}],
            },
        },
    )
    missing_author_inf = {
        e["id"]: e for e in build_benchmark_upkeep_report(gaia_missing_author_cost)["reports"]
    }["gaia-fallback-missing-author"]["inference"]
    assert missing_author_inf["status"] == "partial"
    assert missing_author_inf["estimated_usd"] == 3.0
    assert any("lack usable author_billed_usd" in note for note in missing_author_inf["notes"])
    assert any("track 2 combined cost excluded" in note for note in missing_author_inf["notes"])

    gaia_missing_track1_arm_total = _tiny_upkeep_root(
        tmp_path / "gaia-missing-arm-total",
        {
            "gaia-fallback-arm-gap": {
                "track1_by_arm": {
                    "a": {"total_billed_usd": 3.0, "valid_n": 2, "infra_errors": 0},
                    "b": {"valid_n": 2, "infra_errors": 0},
                },
                "track2_by_arm": {
                    "a": {"total_combined_usd": 4.0, "valid_n": 2, "infra_errors": 0},
                },
                "track2_trials": [
                    {"author_billed_usd": 0.5}, {"author_billed_usd": 0.5},
                ],
            },
        },
    )
    gap_inf = {
        e["id"]: e for e in build_benchmark_upkeep_report(gaia_missing_track1_arm_total)["reports"]
    }["gaia-fallback-arm-gap"]["inference"]
    assert gap_inf["status"] == "partial"
    assert gap_inf["estimated_usd"] == 4.0
    assert "track1.total_billed_usd + track2_trials.author_billed_usd" in gap_inf["basis"]
    assert any("covers 1 of 2 arms" in note for note in gap_inf["notes"])
    assert gap_inf["counts"] == {"declared": None, "attempted": 6, "valid": 6, "priced": 4}

    gaia_track1_flags = _tiny_upkeep_root(
        tmp_path / "gaia-track1-flags",
        {
            "gaia-track1-flags": {
                "track1_by_arm": {
                    "a": {"total_billed_usd": 3.0, "valid_n": 2, "infra_errors": 0},
                },
                "track2_by_arm": {
                    "a": {"total_combined_usd": 4.0, "valid_n": 2, "infra_errors": 0},
                },
                "track1_trials": [
                    {"arm": "a", "telemetry_ok": False},
                    {"arm": "a", "unpriced_models": ["provider/model"]},
                ],
                "track2_trials": [
                    {"arm": "a", "author_billed_usd": 0.5},
                    {"arm": "a", "author_billed_usd": 0.5},
                ],
            },
            "track1-flags-without-track2-map": {
                "grand_total_billed_usd": 2.0,
                "track1_trials": [{"telemetry_ok": False}],
            },
            "track1-overlap-arm-row-flags": {
                "track1_by_arm": {
                    "a": {
                        "total_billed_usd": 3.0, "total_attempts": 1,
                        "telemetry_ok": False,
                    },
                    "b": {"total_billed_usd": 1.0, "total_attempts": 1},
                },
                "track2_by_arm": {},
                "track1_trials": [{"arm": "a", "telemetry_ok": False}],
            },
            "track1-flagged-row-without-arm-total": {
                "track1_by_arm": {
                    "a": {"total_billed_usd": 1.0, "total_attempts": 1},
                    "b": {"total_attempts": 1},
                },
                "track2_by_arm": {},
                "track1_trials": [{"arm": "b", "telemetry_ok": False}],
            },
            "track1-flagged-row-without-arm-id": {
                "track1_by_arm": {
                    "a": {"total_billed_usd": 1.0, "total_attempts": 1},
                },
                "track2_by_arm": {},
                "track1_trials": [{"telemetry_ok": False}],
            },
            "track1-row-flags-priced-arm": {
                "track1_by_arm": {
                    "a": {"total_billed_usd": 1.0, "total_attempts": 2},
                    "b": {"total_billed_usd": 2.0, "total_attempts": 1},
                },
                "track2_by_arm": {},
                "track1_trials": [
                    {"arm": "a", "attempts": 2, "telemetry_ok": False},
                ],
            },
            "track2-flagged-arm-author-row": {
                "track1_by_arm": {
                    "a": {"total_billed_usd": 1.0, "total_attempts": 1},
                },
                "track2_by_arm": {
                    "b": {
                        "total_combined_usd": 4.0, "total_attempts": 1,
                        "telemetry_ok": False,
                    },
                },
                "track2_trials": [{"arm": "b", "author_billed_usd": 0.5}],
            },
            "track2-flagged-arm-unmatched-author-row": {
                "track1_by_arm": {
                    "a": {"total_billed_usd": 1.0, "total_attempts": 1},
                },
                "track2_by_arm": {
                    "b": {"total_combined_usd": 4.0, "total_attempts": 1, "telemetry_ok": False},
                },
                "track2_trials": [{"author_billed_usd": 0.5}],
            },
        },
    )
    track1_flags_inf = {
        e["id"]: e for e in build_benchmark_upkeep_report(gaia_track1_flags)["reports"]
    }["gaia-track1-flags"]["inference"]
    assert track1_flags_inf["status"] == "partial"
    assert track1_flags_inf["estimated_usd"] == 4.0
    assert track1_flags_inf["counts"] == {
        "declared": None, "attempted": 4, "valid": 4, "priced": 2,
    }
    assert any("track 1 trial row(s)" in note for note in track1_flags_inf["notes"])
    single_track_inf = {
        e["id"]: e for e in build_benchmark_upkeep_report(gaia_track1_flags)["reports"]
    }["track1-flags-without-track2-map"]["inference"]
    assert single_track_inf["status"] == "partial"
    assert single_track_inf["estimated_usd"] == 2.0
    assert any("track 1 trial row(s)" in note for note in single_track_inf["notes"])
    gaia_by_arm = {
        e["id"]: e["inference"] for e in build_benchmark_upkeep_report(gaia_track1_flags)["reports"]
    }
    overlap_flags = gaia_by_arm["track1-overlap-arm-row-flags"]
    assert overlap_flags["status"] == "partial"
    assert overlap_flags["estimated_usd"] == 1.0
    assert overlap_flags["counts"]["attempted"] == 2
    assert overlap_flags["counts"]["priced"] == 1
    no_total_flag = gaia_by_arm["track1-flagged-row-without-arm-total"]
    assert no_total_flag["estimated_usd"] == 1.0
    assert no_total_flag["counts"]["attempted"] == 2
    assert no_total_flag["counts"]["priced"] == 1
    unmatched_track1_flag = gaia_by_arm["track1-flagged-row-without-arm-id"]
    assert unmatched_track1_flag["status"] == "partial"
    assert unmatched_track1_flag["counts"]["priced"] is None
    priced_arm_flag = gaia_by_arm["track1-row-flags-priced-arm"]
    assert priced_arm_flag["estimated_usd"] == 3.0
    assert priced_arm_flag["counts"]["attempted"] == 3
    assert priced_arm_flag["counts"]["priced"] == 1
    flagged_track2_arm = gaia_by_arm["track2-flagged-arm-author-row"]
    assert flagged_track2_arm["status"] == "partial"
    assert flagged_track2_arm["estimated_usd"] == 1.0
    assert flagged_track2_arm["counts"]["attempted"] == 2
    assert flagged_track2_arm["counts"]["priced"] == 1
    unmatched_track2_flag = gaia_by_arm["track2-flagged-arm-unmatched-author-row"]
    assert unmatched_track2_flag["status"] == "partial"
    assert unmatched_track2_flag["counts"]["priced"] is None

    # Regression coverage requires an inspected supported field; cost-only/mixed records are not known zero.
    coverage_root = _tiny_upkeep_root(
        tmp_path / "regression-coverage",
        {
            "cost-only-arms": {"arms": {"a": {"total_billed_usd": 1.0, "scored": 1}}},
            "mixed-arms": {
                "arms": {
                    "a": {"infra_errors": 0},
                    "b": {"total_billed_usd": 1.0, "scored": 1},
                },
            },
            "mixed-list": [{"outcome": "pass"}, {}],
            "failed-list": [{"outcome": "pass"}, {"passed": False}],
            "nested-qualified": {"summary": {"qualified": False}},
            "nested-integrity": {"v4": {"arms": {"a": {"integrity_ok": False}}}},
            "mixed-nested": {
                "summary": {"known": {"qualified": True}, "unknown": {"mystery": "value"}},
            },
            "timeout-list": [{"outcome": "timeout"}],
        },
    )
    coverage_reports = {e["id"]: e for e in build_benchmark_upkeep_report(coverage_root)["reports"]}
    cost_only = coverage_reports["cost-only-arms"]["regressions_caught"]
    assert cost_only["status"] == "unknown" and cost_only["count"] is None
    mixed_arms = coverage_reports["mixed-arms"]["regressions_caught"]
    assert mixed_arms["status"] == "partial" and mixed_arms["count"] == 0
    mixed_list = coverage_reports["mixed-list"]["regressions_caught"]
    assert mixed_list["status"] == "partial" and mixed_list["count"] == 0
    failed_list = coverage_reports["failed-list"]["regressions_caught"]
    assert failed_list["status"] == "known" and failed_list["count"] == 1
    assert any(item.get("signal") == "failed_rows" for item in failed_list["items"])
    nested_qualified = coverage_reports["nested-qualified"]["regressions_caught"]
    assert nested_qualified["status"] == "known" and nested_qualified["count"] == 1
    assert any(
        item.get("signal") == "qualification_gate_failed"
        and item.get("field") == "summary.qualified"
        for item in nested_qualified["items"]
    )
    nested_integrity = coverage_reports["nested-integrity"]["regressions_caught"]
    assert nested_integrity["status"] == "known" and nested_integrity["count"] == 1
    assert any(item.get("signal") == "integrity_failure" for item in nested_integrity["items"])
    mixed_nested = coverage_reports["mixed-nested"]["regressions_caught"]
    assert mixed_nested["status"] == "partial" and mixed_nested["count"] == 0
    timeout_list = coverage_reports["timeout-list"]["regressions_caught"]
    assert timeout_list["status"] == "known" and timeout_list["count"] == 1
    assert any(item.get("signal") == "failed_rows" for item in timeout_list["items"])

    # A family freeze from a study applies to every archived sibling and carries its source.
    sibling_freeze = _tiny_upkeep_root(
        tmp_path / "sibling-freeze", {"run-one": None, "run-two": None}
    )
    (sibling_freeze / "site").mkdir()
    (sibling_freeze / "site" / "archive.toml").write_text(
        'published = 2026-12-30\nrevision = "0000000000000000000000000000000000000000"\n'
        '[[notes]]\nnumber = 1\nslug = "pair"\ntitle = "Pair"\ntopic = "Test"\n'
        'decision = "Compare both runs"\ndecision_detail = "Two archived siblings"\n'
        'runs = [["run-one", "One"], ["run-two", "Two"]]\n',
        encoding="utf-8",
    )
    (sibling_freeze / "site" / "studies").mkdir()
    (sibling_freeze / "site" / "studies" / "freeze.toml").write_text(
        'report = "run-two"\nsuite_disposition = "freeze"\n', encoding="utf-8"
    )
    _commit_all(sibling_freeze, "sibling freeze", "2026-12-02T00:00:00Z")
    sibling_report = build_benchmark_upkeep_report(sibling_freeze)
    sibling_family = {e["id"]: e for e in sibling_report["families"]}["pair"]
    sibling_by_id = {e["id"]: e for e in sibling_report["reports"]}
    expected = {"value": "freeze", "source": "site/studies/freeze.toml"}
    assert sibling_family["suite_disposition"] == expected
    assert sibling_family["disposition"]["action"] == "freeze_evidence"
    for sibling in ("run-one", "run-two"):
        assert sibling_by_id[sibling]["decision"]["suite_disposition"] == expected
        assert sibling_by_id[sibling]["disposition"]["action"] == "freeze_evidence"
        assert "site/studies/freeze.toml" in sibling_by_id[sibling]["disposition"]["basis"][0]
    assert sibling_report["totals"]["family_dispositions"]["freeze_evidence"] == 1
    assert sibling_report["totals"]["report_dispositions"]["freeze_evidence"] == 2


def test_benchmark_upkeep_array_summaries_share_cost_and_validity_decoding(tmp_path: Path):
    from lib.toolkit.benchmark_upkeep import build_benchmark_upkeep_report

    root = _tiny_upkeep_root(
        tmp_path / "array-summary-accounting",
        {
            "outcome-rows": [
                {"outcome": "fail", "billed_usd": 1.25},
                {"outcome": "pass", "cost_usd": 0.75},
                {"outcome": "infra_error", "estimated_usd": 0.5},
            ],
            "passed-only-rows": [
                {"passed": True, "billed_usd": 1.0},
                {"passed": False, "cost_usd": 2.0},
            ],
            "unknown-outcome": [
                {"outcome": "pass", "billed_usd": 1.0},
                {"outcome": "unknown", "cost_usd": 2.0},
            ],
        },
    )
    reports = {
        entry["id"]: entry
        for entry in build_benchmark_upkeep_report(root)["reports"]
    }

    outcome = reports["outcome-rows"]["inference"]
    assert outcome["status"] == "known" and outcome["estimated_usd"] == 2.5
    assert outcome["counts"] == {"declared": None, "attempted": 3, "valid": 2, "priced": 3}
    assert reports["outcome-rows"]["regressions_caught"]["status"] == "known"
    outcome_regressions = reports["outcome-rows"]["regressions_caught"]
    assert outcome_regressions["count"] == 1
    assert next(
        item["count"] for item in outcome_regressions["items"]
        if item.get("signal") == "failed_rows"
    ) == 2

    passed_only = reports["passed-only-rows"]["inference"]
    assert passed_only["status"] == "known" and passed_only["estimated_usd"] == 3.0
    assert passed_only["counts"] == {
        "declared": None, "attempted": 2, "valid": None, "priced": 2,
    }
    assert reports["passed-only-rows"]["regressions_caught"]["status"] == "known"
    assert reports["passed-only-rows"]["regressions_caught"]["count"] == 1

    unknown = reports["unknown-outcome"]["regressions_caught"]
    assert unknown["status"] == "partial" and unknown["count"] == 0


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
    ui_signals = {(item.get("signal"), item.get("field")) for item in ui["regressions_caught"]["items"]}
    assert ("dataset_polluted", "v4.dataset_polluted") in ui_signals
    assert ("coverage_failed", "v4.sol.coverage_failed") in ui_signals
    assert any(item.get("signal") == "qualification_gate_failed" for item in ui["regressions_caught"]["items"])
    gaia_inf = reports["gaia-persona-review-eval"]["inference"]
    assert gaia_inf["status"] == "known"
    assert abs(gaia_inf["estimated_usd"] - 47.2028) < 1e-9
    assert "author_billed_usd" in gaia_inf["basis"]
    assert gaia_inf["trials"] == 312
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
    for family in report["families"]:
        if family["disposition"]["action"] == "freeze_evidence":
            assert family["suite_disposition"]["value"] == "freeze"
            assert family["suite_disposition"]["source"]
            assert family["decision"].get("suite_disposition") == "freeze"
    family_runs = [run for family in report["families"] for run in family["runs"]]
    assert len(family_runs) == len(report["reports"])
    assert set(family_runs) == set(reports)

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


def test_benchmark_upkeep_cli_is_lazy_imported_on_older_python(tmp_path: Path):
    blocker = tmp_path / "no-tomllib"
    blocker.mkdir()
    (blocker / "tomllib.py").write_text(
        'raise ModuleNotFoundError("No module named \'tomllib\'", name="tomllib")\n',
        encoding="utf-8",
    )
    env = dict(os.environ, PYTHONPATH=str(blocker))
    cli = REPO_ROOT / "bin" / "toolkit"
    version = subprocess.run(
        [sys.executable, str(cli), "--version"],
        capture_output=True, text=True, env=env,
    )
    assert version.returncode == 0
    assert version.stdout.startswith("toolkit ")
    upkeep = subprocess.run(
        [sys.executable, str(cli), "benchmark-upkeep", "--repo", str(REPO_ROOT)],
        capture_output=True, text=True, env=env,
    )
    assert upkeep.returncode == 2
    assert "requires Python 3.11 or newer" in upkeep.stderr
    assert "Traceback" not in upkeep.stderr
    assert not upkeep.stdout.strip()
