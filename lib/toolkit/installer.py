"""Immutable release staging, symlink management, config rendering, repo attachment & rollback."""

from __future__ import annotations

import contextlib
import datetime
try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterator

from .config_merge import (
    atomic_write_private,
    deep_merge,
    load_jsonc,
    make_directory,
    redact_value,
    sha256_bytes,
    sha256_file,
    sync_directory,
    validate_v2_policies,
)

EXCLUDE_BEGIN = "# BEGIN agent-toolkit managed"
EXCLUDE_END = "# END agent-toolkit managed"
MANAGED_TOP_ITEMS = ("global", "agents", "commands", "skills", "configs", "manifests", "prompts")


@dataclass(frozen=True)
class ToolkitPaths:
    home: Path
    opencode_config_dir: Path
    toolkit_config_dir: Path
    toolkit_data_dir: Path
    xdg_config_home: Path | None = None

    @classmethod
    def from_env(cls, home: Path | None = None) -> "ToolkitPaths":
        h = (home or Path.home()).resolve()
        xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (h / ".config"))
        xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (h / ".local" / "share"))
        if home is not None:
            xdg_cfg = h / ".config"
            xdg_data = h / ".local" / "share"
        return cls(
            home=h,
            opencode_config_dir=(xdg_cfg / "opencode").resolve(),
            toolkit_config_dir=xdg_cfg / "agent-toolkit",
            toolkit_data_dir=xdg_data / "agent-toolkit",
            xdg_config_home=xdg_cfg.absolute(),
        )

    @property
    def releases_dir(self) -> Path:
        return self.toolkit_data_dir / "releases"

    @property
    def current_link(self) -> Path:
        return self.toolkit_data_dir.resolve() / "current"

    @property
    def backups_dir(self) -> Path:
        return self.toolkit_data_dir / "backups"

    @property
    def state_file(self) -> Path:
        return self.toolkit_data_dir / "state.json"

    @property
    def attachments_file(self) -> Path:
        return self.toolkit_data_dir / "attachments.json"

    @property
    def profile_registry(self) -> Path:
        return self.toolkit_data_dir.resolve() / "profile-skills"

    @property
    def machine_overlay_file(self) -> Path:
        return self.toolkit_config_dir / "machine.local.jsonc"


def _ensure_private_dir(path: Path) -> None:
    make_directory(path)
    os.chmod(path, 0o700)


_LOCK_GUARD = threading.Lock()
_LOCK_GATES: dict[Path, threading.RLock] = {}
_LOCK_FDS: dict[Path, int] = {}


@contextlib.contextmanager
def _config_write_lock(paths: ToolkitPaths) -> Iterator[None]:
    """Serialize installation, configuration, and attachment writers across processes and threads."""
    _ensure_private_dir(paths.toolkit_data_dir)
    lock_path = (paths.toolkit_data_dir / ".config.lock").resolve()
    with _LOCK_GUARD:
        gate = _LOCK_GATES.setdefault(lock_path, threading.RLock())
    with gate:
        if lock_path in _LOCK_FDS:
            yield
            return
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            os.fchmod(fd, 0o600)
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
            _LOCK_FDS[lock_path] = fd
            try:
                yield
            finally:
                del _LOCK_FDS[lock_path]
        finally:
            os.close(fd)


def _make_readonly_tree(root: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        dp = Path(dirpath)
        for fn in filenames:
            p = dp / fn
            if not p.is_symlink():
                mode = p.stat().st_mode
                os.chmod(p, mode & ~0o222)
        mode = dp.stat().st_mode
        os.chmod(dp, mode & ~0o222)


def _make_writable_tree(root: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(root, topdown=True):
        dp = Path(dirpath)
        os.chmod(dp, dp.stat().st_mode | 0o700)
        for fn in filenames:
            p = dp / fn
            if not p.is_symlink():
                os.chmod(p, p.stat().st_mode | 0o600)


def _load_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _save_json_private(path: Path, data: Any) -> None:
    """Save a record. Changes made before it reach the disk first, so a power cut never leaves a record of lost work."""
    _ensure_private_dir(path.parent)
    os.sync()
    atomic_write_private(path, json.dumps(data, indent=2, sort_keys=True) + "\n", mode=0o600)


def _remove_state(paths: ToolkitPaths) -> None:
    if os.path.lexists(paths.state_file):
        os.sync()
        paths.state_file.unlink()
        sync_directory(paths.state_file.parent)


def _atomic_symlink(target: Path, link_path: Path) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_link = link_path.parent / f".{link_path.name}.tmp.{os.getpid()}"
    if tmp_link.exists() or tmp_link.is_symlink():
        tmp_link.unlink()
    os.symlink(str(target), str(tmp_link))
    os.replace(tmp_link, link_path)


def _release_manifest(release_dir: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    for p in sorted(release_dir.rglob("*")):
        if p.is_file() and not p.is_symlink() and p.name != "release-manifest.json":
            manifest[p.relative_to(release_dir).as_posix()] = sha256_file(p)
    return manifest


def stage_immutable_release(
    source_repo: Path,
    paths: ToolkitPaths,
    *,
    ref: str = "HEAD",
    allow_working_tree: bool = False,
) -> tuple[str, Path]:
    """Materialize an immutable release snapshot outside the mutable repo checkout."""
    source_repo = source_repo.resolve()
    releases_dir = paths.toolkit_data_dir.resolve() / "releases"
    if releases_dir.is_symlink():
        raise RuntimeError(f"Toolkit releases directory must not be a symlink: {releases_dir}")
    _ensure_private_dir(releases_dir)

    git_dir = source_repo / ".git"
    if not allow_working_tree and git_dir.exists():
        sha = subprocess.check_output(
            ["git", "-C", str(source_repo), "rev-parse", "--verify", f"{ref}^{{commit}}"],
            text=True,
        ).strip()
        short = sha[:12]
        tag_proc = subprocess.run(
            ["git", "-C", str(source_repo), "describe", "--tags", "--exact-match", sha],
            capture_output=True,
            text=True,
        )
        label = tag_proc.stdout.strip() if tag_proc.returncode == 0 else short
        release_id = f"{label}-{short}" if label != short and "/" not in label else short
        dest = releases_dir / release_id
        if os.path.lexists(dest):
            if dest.is_symlink() or not dest.is_dir():
                raise RuntimeError(f"Unexpected path in Toolkit releases directory: {dest}")
            return release_id, dest

        with tempfile.TemporaryDirectory(prefix=".stage-", dir=str(paths.releases_dir)) as td:
            stage = Path(td) / "tree"
            stage.mkdir()
            present_items = [
                item
                for item in MANAGED_TOP_ITEMS
                if item
                in set(
                    subprocess.check_output(
                        ["git", "-C", str(source_repo), "ls-tree", "--name-only", sha],
                        text=True,
                    ).splitlines()
                )
            ]
            if not present_items:
                raise RuntimeError(f"No managed toolkit directories found at commit {sha}")
            tar_bytes = subprocess.check_output(
                ["git", "-C", str(source_repo), "archive", "--format=tar", sha, *present_items]
            )
            with tempfile.NamedTemporaryFile(suffix=".tar") as tf:
                tf.write(tar_bytes)
                tf.flush()
                with tarfile.open(tf.name, "r") as archive:
                    archive.extractall(stage, filter="data")
            manifest = {
                "release_id": release_id,
                "commit_sha": sha,
                "ref": ref,
                "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "files": _release_manifest(stage),
            }
            (stage / "release-manifest.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            # Later installs reuse this folder as it is, so it must never appear with unfinished files.
            os.sync()
            os.replace(stage, dest)
            _make_readonly_tree(dest)
        return release_id, dest

    # Fallback for non-git or explicit working-tree staging (used in tests)
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S")
    release_id = f"worktree-{ts}"
    dest = releases_dir / release_id
    if os.path.lexists(dest):
        raise RuntimeError(f"Working-tree release path is already occupied: {dest}")
    with tempfile.TemporaryDirectory(prefix=".stage-", dir=str(paths.releases_dir)) as td:
        stage = Path(td) / "tree"
        stage.mkdir()
        for item in MANAGED_TOP_ITEMS:
            src = source_repo / item
            if src.exists():
                shutil.copytree(src, stage / item, symlinks=False)
        manifest = {
            "release_id": release_id,
            "commit_sha": None,
            "ref": "working-tree",
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "files": _release_manifest(stage),
        }
        (stage / "release-manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        os.sync()
        os.replace(stage, dest)
        _make_readonly_tree(dest)
    return release_id, dest


def _tree_checksums(root: Path) -> tuple[dict[str, str], dict[str, str]]:
    tree_files: dict[str, str] = {}
    tree_symlinks: dict[str, str] = {}
    for parent, dirs, files in os.walk(root, followlinks=False):
        for name in sorted(dirs) + sorted(files):
            path = Path(parent) / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                tree_symlinks[rel] = os.readlink(path)
            elif path.is_file():
                tree_files[rel] = sha256_file(path)
    return tree_files, tree_symlinks


def _tree_directories(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir() and not p.is_symlink())


def _tree_modes(root: Path) -> dict[str, int]:
    """Return the permissions of the folder and everything in it, which also shows empty folders."""
    return {
        p.relative_to(root).as_posix(): stat.S_IMODE(p.stat().st_mode)
        for p in (root, *root.rglob("*")) if not p.is_symlink()
    }


def _snapshot_target(target: Path, backup_root: Path, rel_key: str) -> dict[str, Any]:
    """Snapshot a single path safely: record symlink targets without traversing them."""
    if target.is_symlink():
        return {
            "path": str(target),
            "rel_key": rel_key,
            "kind": "symlink",
            "link_target": os.readlink(target),
        }
    if target.is_file():
        dst = backup_root / "files" / rel_key
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, dst)
        return {
            "path": str(target),
            "rel_key": rel_key,
            "kind": "file",
            "mode": stat.S_IMODE(dst.stat().st_mode),
            "sha256": sha256_file(dst),
        }
    if target.is_dir():
        dst = backup_root / "files" / rel_key
        dst.parent.mkdir(parents=True, exist_ok=True)
        # Preserve nested symlinks rather than traversing arbitrary link targets
        shutil.copytree(target, dst, symlinks=True)
        tree_files, tree_symlinks = _tree_checksums(dst)
        return {
            "path": str(target),
            "rel_key": rel_key,
            "kind": "dir",
            "tree_files": tree_files,
            "tree_symlinks": tree_symlinks,
            "tree_modes": _tree_modes(dst),
        }
    return {"path": str(target), "rel_key": rel_key, "kind": "absent"}


def _profile_directories(release_dir: Path) -> dict[str, Path]:
    root = release_dir / "skills" / "profiles"
    if root.resolve() != root:
        raise RuntimeError(f"Unsafe profile directory in release: {root}")
    if not root.is_dir():
        return {}
    return {p.name: p for p in sorted(root.iterdir()) if not p.is_symlink() and p.is_dir()}


def _profile_skill_dirs(release_dir: Path, profile: str) -> list[Path]:
    profiles = _profile_directories(release_dir)
    directory = profiles.get(profile)
    if directory is None:
        raise ValueError(f"Unknown skill profile {profile!r} (available: {', '.join(profiles) or 'none'})")
    skills = []
    for skill in sorted(directory.iterdir()):
        spec = skill / "SKILL.md"
        if spec.is_file():
            if skill.is_symlink() or spec.is_symlink():
                raise RuntimeError(f"Unsafe skill path in release: {spec}")
            skills.append(skill)
    return skills


def _reject_experimental_profile_links(state: dict[str, Any]) -> None:
    if "enabled_profiles" in state or "pending_enabled_profiles" in state:
        raise RuntimeError(
            "This installation uses experimental public profile links. Disable those profiles "
            "with the Toolkit revision that enabled them before installing this revision."
        )


def _check_config_root(paths: ToolkitPaths, state: dict[str, Any]) -> None:
    recorded = state.get("opencode_config_dir")
    if recorded is not None and recorded != str(paths.opencode_config_dir.resolve()):
        raise RuntimeError("Toolkit state belongs to a different OpenCode config directory.")


def _require_completed_install(state: dict[str, Any]) -> None:
    if state.get("pending_install_backup"):
        raise RuntimeError("An upgrade was interrupted. Run `toolkit rollback` or retry `toolkit install`.")
    if state.get("pending_rollback_backup"):
        raise RuntimeError("A rollback was interrupted. Run `toolkit rollback` to finish it.")


def _has_unfinished_change(state: dict[str, Any]) -> bool:
    return bool(state.get("pending_install_backup") or state.get("pending_rollback_backup"))


def _profile_registry_target(paths: ToolkitPaths, profile: str) -> Path:
    return paths.current_link / "skills" / "profiles" / profile


def _enabled_profiles(paths: ToolkitPaths) -> list[str]:
    root = paths.profile_registry
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise RuntimeError("Toolkit's private profile registry must be a directory, not a symlink.")
    if not root.exists():
        return []
    enabled = []
    for link in sorted(root.iterdir()):
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", link.name)
            or not link.is_symlink()
            or os.readlink(link) != str(_profile_registry_target(paths, link.name))
        ):
            raise RuntimeError(f"Unowned or drifted entry in the private profile registry: {link.name}")
        enabled.append(link.name)
    return enabled


def _installation_profile_skills(release_dir: Path, profiles: list[str]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for profile in profiles:
        skills = _profile_skill_dirs(release_dir, profile)
        if not skills:
            raise ValueError(f"Skill profile {profile!r} has no skills in this release.")
        for child in skills[0].parent.iterdir():
            if child.name.startswith(".") or child.name == "node_modules":
                continue
            if child not in skills and (child.is_symlink() or child.is_dir()):
                raise RuntimeError(f"Unexpected skill path in installation profile {profile!r}: {child.name}")
        for skill in skills:
            if skill.name in found or (release_dir / "skills" / "core" / skill.name / "SKILL.md").is_file():
                raise RuntimeError(f"Installation profile conflicts with another managed skill: {skill.name}")
            found[skill.name] = skill
    return found


def _planned_managed_links(release_dir: Path, paths: ToolkitPaths) -> dict[str, Path]:
    """Map relative target paths under ~/.config/opencode/ to paths under current/."""
    cur = paths.current_link
    links: dict[str, Path] = {}
    if (release_dir / "global" / "AGENTS.md").is_file():
        links["AGENTS.md"] = cur / "global" / "AGENTS.md"
    agents_src = release_dir / "agents"
    if agents_src.is_dir():
        for f in sorted(agents_src.glob("*.md")):
            links[f"agents/{f.name}"] = cur / "agents" / f.name
    cmds_src = release_dir / "commands"
    if cmds_src.is_dir():
        for f in sorted(cmds_src.glob("*.md")):
            links[f"commands/{f.name}"] = cur / "commands" / f.name
    core_skills = release_dir / "skills" / "core"
    if core_skills.is_dir():
        for sdir in sorted(p for p in core_skills.iterdir() if p.is_dir() and (p / "SKILL.md").is_file()):
            links[f"skills/{sdir.name}"] = cur / "skills" / "core" / sdir.name
    return links


def _check_owned_link(root: Path, rel: str, expected: str | None) -> Path:
    _assert_safe_parent(root, rel)
    link = root / rel
    if os.path.lexists(link) and (not link.is_symlink() or os.readlink(link) != expected):
        raise RuntimeError(f"Managed link has ownership drift; leaving it untouched: {link}")
    return link


def _check_owned_links(root: Path, expected: dict[str, str]) -> None:
    for rel, target in sorted(expected.items()):
        _check_owned_link(root, rel, target)


def _remove_owned_link(root: Path, rel: str, expected: str | None) -> bool:
    link = _check_owned_link(root, rel, expected)
    if not link.is_symlink():
        return False
    link.unlink()
    return True


def _release_path(paths: ToolkitPaths, release_id: object, target: object) -> Path | None:
    """Recognize only the configured and physical paths of a Toolkit release."""
    if not isinstance(release_id, str) or Path(release_id).name != release_id or release_id in ("", ".", ".."):
        return None
    releases = paths.toolkit_data_dir.resolve() / "releases"
    release = releases / release_id
    if target not in (str(release), str(paths.releases_dir.absolute() / release_id)):
        return None
    if releases.is_symlink() or release.is_symlink():
        return None
    return release


def _check_current_release_link(paths: ToolkitPaths, state: dict[str, Any]) -> None:
    link = paths.current_link
    if not os.path.lexists(link):
        return
    if link.is_symlink():
        release_id = state.get("release_id")
        release = _release_path(paths, release_id, os.readlink(link))
        if release is not None and _release_path(paths, release_id, state.get("release_dir")) == release:
            return
    raise RuntimeError(f"Current release link has ownership drift; leaving it untouched: {link}")


def _check_rendered_config_destination(dest: Path) -> None:
    if os.path.lexists(dest) and (dest.is_symlink() or not dest.is_file()):
        raise RuntimeError(f"Unexpected replacement at the rendered config path; leaving it untouched: {dest}")


def render_opencode_config(
    paths: ToolkitPaths,
    *,
    release_dir: Path | None = None,
    dry_run: bool = False,
    force: bool = False,
    write_state: bool = True,
) -> dict[str, Any]:
    """Deterministically merge base.jsonc + machine.local.jsonc -> atomic 0600 opencode.json."""
    if dry_run:
        return _render_opencode_config_unlocked(
            paths, release_dir=release_dir, dry_run=True, force=force, write_state=write_state
        )
    with _config_write_lock(paths):
        return _render_opencode_config_unlocked(
            paths, release_dir=release_dir, dry_run=False, force=force, write_state=write_state
        )


def _render_opencode_config_unlocked(
    paths: ToolkitPaths,
    *,
    release_dir: Path | None = None,
    dry_run: bool = False,
    force: bool = False,
    write_state: bool = True,
) -> dict[str, Any]:
    if dry_run and release_dir is not None:
        rel = release_dir
        state = _load_json(paths.state_file, {})
        _check_current_release_link(paths, state)
    else:
        state, rel = _checked_installation(paths)
        if release_dir is not None and release_dir != rel:
            raise RuntimeError("Render must use the active Toolkit release.")
    merged, overlay = _prepare_render(paths, rel, state, force=force)
    dest = paths.opencode_config_dir / "opencode.json"
    if dry_run:
        return {
            "dest": str(dest),
            "overlay_used": overlay,
            "redacted_preview": redact_value(merged),
            "dry_run": True,
        }
    info = _publish_render(paths, _render_text(merged), overlay)
    if write_state:
        state["rendered_config"] = {"path": info["dest"], "sha256": info["sha256"], "overlay": overlay}
        _save_json_private(paths.state_file, state)
    return info


def _render_text(merged: dict[str, Any]) -> str:
    return json.dumps(merged, indent=2) + "\n"


def _prepare_render(
    paths: ToolkitPaths, rel: Path, state: dict[str, Any], *, force: bool,
) -> tuple[dict[str, Any], str | None]:
    _reject_experimental_profile_links(state)
    _check_config_root(paths, state)
    _require_completed_install(state)

    base_cfg = load_jsonc(rel / "configs" / "base.jsonc")
    overlay_path = paths.machine_overlay_file
    overlay = str(overlay_path) if overlay_path.is_file() else None
    overlay_cfg = load_jsonc(overlay_path) if overlay else {}
    merged = deep_merge(base_cfg, overlay_cfg)
    skills = merged.get("skills", [])
    if not isinstance(skills, list) or not all(isinstance(item, str) for item in skills):
        raise ValueError("OpenCode skills must be an array of source paths or URLs.")
    registry = str(paths.profile_registry)
    if registry not in skills:
        merged["skills"] = [registry, *skills]
    dest = paths.opencode_config_dir / "opencode.json"

    rendered_config = state.get("rendered_config") or {}
    if rendered_config:
        _check_rendered_config_destination(dest)
    prev_hash = rendered_config.get("sha256")
    if (
        not force
        and prev_hash
        and dest.is_file()
        and not dest.is_symlink()
        # An interrupted render can leave the new config in place before its hash is recorded.
        and sha256_file(dest) not in (prev_hash, sha256_bytes(_render_text(merged).encode("utf-8")))
    ):
        raise RuntimeError(
            f"{dest} has local drift since last toolkit render; run `toolkit doctor` or pass --force."
        )
    return merged, overlay


def _publish_render(paths: ToolkitPaths, rendered_text: str, overlay: str | None) -> dict[str, Any]:
    dest = paths.opencode_config_dir / "opencode.json"
    _enabled_profiles(paths)
    _ensure_private_dir(paths.profile_registry)
    new_hash = atomic_write_private(dest, rendered_text, mode=0o600)
    return {
        "dest": str(dest),
        "sha256": new_hash,
        "mode": "0600",
        "overlay_used": overlay,
    }


def _shadowing_config_warnings(paths: ToolkitPaths) -> list[str]:
    warnings: list[str] = []
    jsonc_path = paths.opencode_config_dir / "opencode.jsonc"
    if jsonc_path.exists() or jsonc_path.is_symlink():
        warnings.append(
            f"Sibling {jsonc_path} exists alongside toolkit-rendered opencode.json and can shadow or "
            "conflict with it; migrate local settings into machine.local.jsonc and remove opencode.jsonc."
        )
    legacy_cfg = paths.opencode_config_dir / "config.json"
    if legacy_cfg.exists() or legacy_cfg.is_symlink():
        warnings.append(
            f"Legacy {legacy_cfg} exists in OpenCode config dir; remove it if unused."
        )
    return warnings


def repo_stat_identity(repo: Path) -> tuple[int, int] | None:
    """Return (st_dev, st_ino) for an existing directory so bind-mount aliases match."""
    try:
        st = repo.resolve().stat()
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def find_attachment_key(attachments: dict[str, Any], repo: Path) -> str | None:
    """Resolve an attachments.json key matching `repo` by canonical path or (st_dev, st_ino)."""
    resolved_str = str(repo.resolve())
    if resolved_str in attachments:
        return resolved_str
    target_id = repo_stat_identity(repo)
    if target_id is None:
        return None
    for key in sorted(attachments.keys()):
        if repo_stat_identity(Path(key)) == target_id:
            return key
    return None


def install_toolkit(
    source_repo: Path,
    paths: ToolkitPaths,
    *,
    ref: str = "HEAD",
    dry_run: bool = False,
    force: bool = False,
    allow_working_tree: bool = False,
    extra_backup_paths: list[Path] | None = None,
) -> dict[str, Any]:
    """Install immutable release snapshot + journaled managed links + atomic 0600 opencode.json."""
    warnings = _shadowing_config_warnings(paths)
    if dry_run:
        # Preflight overlay parsing and config drift without mutating host state
        state = _load_json(paths.state_file, {})
        _reject_experimental_profile_links(state)
        _check_config_root(paths, state)
        _require_completed_install(state)
        _check_current_release_link(paths, state)
        profiles = _enabled_profiles(paths)
        with tempfile.TemporaryDirectory(prefix="toolkit-preview-") as scratch:
            try:
                _, preview_dir = stage_immutable_release(
                    source_repo, replace(paths, toolkit_data_dir=Path(scratch)),
                    ref=ref, allow_working_tree=allow_working_tree,
                )
                _installation_profile_skills(preview_dir, profiles)
                base_links = _planned_managed_links(preview_dir, paths)
                for rel in base_links:
                    _assert_safe_parent(paths.opencode_config_dir, rel)
                _check_owned_links(paths.opencode_config_dir, state.get("managed_links") or {})
                _validate_checkout_release(paths, preview_dir)
                render_preview = render_opencode_config(paths, release_dir=preview_dir, dry_run=True, force=force)
            finally:
                _make_writable_tree(Path(scratch))
        for perr in validate_v2_policies((render_preview.get("redacted_preview") or {}).get("policies")):
            warnings.append(f"Invalid OpenCode V2 policy: {perr}")
        return {
            "dry_run": True,
            "source": str(source_repo.resolve()),
            "ref": ref,
            "managed_links": sorted(base_links.keys()),
            "rendered_config": str(paths.opencode_config_dir / "opencode.json"),
            "rendered_preview": render_preview,
            "warnings": warnings,
        }

    release_id, release_dir = stage_immutable_release(
        source_repo, paths, ref=ref, allow_working_tree=allow_working_tree
    )

    with _config_write_lock(paths):
        prev_state = _load_json(paths.state_file, {})
        _reject_experimental_profile_links(prev_state)
        _check_config_root(paths, prev_state)
        if _has_unfinished_change(prev_state):
            _rollback_toolkit_unlocked(paths)
            prev_state = _load_json(paths.state_file, {})
        _check_current_release_link(paths, prev_state)

        # Preflight overlay parsing and config drift BEFORE creating backups or mutating live symlinks!
        merged, overlay = _prepare_render(paths, release_dir, prev_state, force=force)
        rendered_text = _render_text(merged)
        for perr in validate_v2_policies((redact_value(merged) or {}).get("policies")):
            warnings.append(f"Invalid OpenCode V2 policy: {perr}")

        profiles = _enabled_profiles(paths)
        _installation_profile_skills(release_dir, profiles)
        planned = _planned_managed_links(release_dir, paths)
        for rel in planned:
            _assert_safe_parent(paths.opencode_config_dir, rel)
        prev_links: dict[str, str] = prev_state.get("managed_links") or {}
        _check_owned_links(paths.opencode_config_dir, prev_links)
        _validate_checkout_release(paths, release_dir)

        # Create private external backup BEFORE mutating anything
        _ensure_private_dir(paths.backups_dir)
        backup_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_root = paths.backups_dir / backup_id
        while backup_root.exists():
            backup_id += "x"
            backup_root = paths.backups_dir / backup_id
        _ensure_private_dir(backup_root)

        entries: list[dict[str, Any]] = []
        # Snapshot previous current pointer + opencode.json + all planned/previous managed paths
        entries.append(_snapshot_target(paths.current_link, backup_root, "__toolkit__/current"))
        entries.append(
            _snapshot_target(paths.opencode_config_dir / "opencode.json", backup_root, "opencode.json")
        )
        all_rel_keys = sorted(set(planned.keys()) | set(prev_links.keys()))
        for rel_key in all_rel_keys:
            entries.append(
                _snapshot_target(paths.opencode_config_dir / rel_key, backup_root, rel_key)
            )
        for idx, extra in enumerate(extra_backup_paths or []):
            entries.append(_snapshot_target(extra, backup_root, f"__extra__/{idx}/{extra.name}"))

        applied = {rel: {"kind": "symlink", "link_target": str(target)} for rel, target in planned.items()}
        applied["__toolkit__/current"] = {"kind": "symlink", "link_target": str(release_dir)}
        applied["opencode.json"] = {"kind": "file", "mode": 0o600, "sha256": sha256_bytes(rendered_text.encode("utf-8"))}
        for entry in entries:
            rel = entry["rel_key"]
            if rel in prev_links and rel not in planned and entry["kind"] == "symlink":
                applied[rel] = {"kind": "absent"}
        before = {entry["rel_key"]: entry for entry in entries}
        directory_replacements = [before[rel] for rel in planned if before[rel]["kind"] == "dir"]

        backup_manifest = {
            "backup_id": backup_id,
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "previous_release_id": prev_state.get("release_id"),
            "previous_state": prev_state,
            "opencode_config_dir": str(paths.opencode_config_dir.resolve()),
            "applied": applied,
            "entries": entries,
        }
        _save_json_private(backup_root / "backup-manifest.json", backup_manifest)

        # Publish the recovery point before any live mutation, including a first installation.
        pending_state = dict(
            prev_state, pending_install_backup=backup_id, opencode_config_dir=str(paths.opencode_config_dir.resolve())
        )
        _save_json_private(paths.state_file, pending_state)
        try:
            # Switch current pointer atomically
            _check_current_release_link(paths, prev_state)
            _require_snapshot_match(before["__toolkit__/current"])
            _atomic_symlink(release_dir, paths.current_link)

            # Remove previously managed links no longer in the new release
            for old_rel in sorted(set(prev_links.keys()) - set(planned.keys())):
                if old_rel in applied:
                    _require_snapshot_match(before[old_rel])
                    _remove_owned_link(paths.opencode_config_dir, old_rel, prev_links[old_rel])

            # Apply new managed symlinks
            paths.opencode_config_dir.mkdir(parents=True, exist_ok=True)
            for rel_key, link_target in planned.items():
                dest = paths.opencode_config_dir / rel_key
                _assert_safe_parent(paths.opencode_config_dir, rel_key)
                _require_snapshot_match(before[rel_key])
                if rel_key in prev_links:
                    _check_owned_link(paths.opencode_config_dir, rel_key, prev_links[rel_key])
                if before[rel_key]["kind"] == "dir":
                    staged = _staged_install_directory(before[rel_key], backup_root)
                    staged.parent.mkdir(mode=0o700)
                    dest.rename(staged)
                if before[rel_key]["kind"] in ("absent", "dir"):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.symlink_to(link_target)
                else:
                    _atomic_symlink(link_target, dest)

            # Render opencode.json atomically with 0600 (defer state write to final transaction step)
            _require_snapshot_match(before["opencode.json"])
            render_info = _publish_render(paths, rendered_text, overlay)

            new_state = {
                "schema_version": 1,
                "release_id": release_id,
                "release_dir": str(release_dir),
                "opencode_config_dir": str(paths.opencode_config_dir.resolve()),
                "installed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "last_backup_id": backup_id,
                "managed_links": {k: str(v) for k, v in planned.items()},
                "rendered_config": {
                    "path": render_info["dest"],
                    "sha256": render_info["sha256"],
                    "overlay": render_info["overlay_used"],
                },
            }
            _save_json_private(paths.state_file, new_state)
        except BaseException:
            # Restore backup cleanly if any mid-install mutation or final state publication fails
            try:
                if not _has_unfinished_change(_load_json(paths.state_file, {})):
                    # The final save can fail after replacing the recovery record, which restoring still needs.
                    _save_json_private(paths.state_file, pending_state)
                # A link may already target the new release while state still describes the old one.
                _validate_backup_entries(backup_manifest, backup_root)
                _validate_rollback_destinations(paths, backup_manifest)
                _restore_install_backup(paths, backup_manifest, backup_root, recovering=True)
            except Exception:
                pass
            raise

        for entry in directory_replacements:
            staged = _staged_install_directory(entry, backup_root)
            try:
                if not staged.parent.is_symlink() and _matches_snapshot(staged, entry):
                    shutil.rmtree(staged)
                    staged.parent.rmdir()
                else:
                    warnings.append(f"Retained an installation staging directory: {staged.parent}")
            except OSError:
                warnings.append(f"Could not clean up installation staging directory: {staged.parent}")

        return {
            "release_id": release_id,
            "release_dir": str(release_dir),
            "backup_id": backup_id,
            "managed_links": sorted(planned.keys()),
            "rendered_config": render_info,
            "warnings": warnings,
        }


def _remove_directory(target: Path) -> None:
    """Move a directory aside before deleting it, so an interruption never leaves part of it in place."""
    trash = Path(tempfile.mkdtemp(prefix=".restore-old-", dir=str(target.parent)))
    os.replace(target, trash / "tree")
    shutil.rmtree(trash)


def _restore_entry(entry: dict[str, Any], backup_root: Path, *, recovering: bool = False) -> None:
    target = Path(entry["path"])
    kind = entry["kind"]
    replace_directory = not recovering and entry["rel_key"].startswith("__extra__/")
    is_directory = not target.is_symlink() and target.is_dir()
    if is_directory and not replace_directory:
        raise RuntimeError(f"Rollback will not overwrite an unexpected directory: {target}")

    if kind == "absent":
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif is_directory:
            _remove_directory(target)
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    if kind == "symlink":
        if is_directory:
            _remove_directory(target)
        _atomic_symlink(Path(entry["link_target"]), target)
    elif kind == "file":
        src = backup_root / "files" / entry["rel_key"]
        if is_directory:
            _remove_directory(target)
        fd, tmp_name = tempfile.mkstemp(prefix=".restore-", dir=str(target.parent))
        os.close(fd)
        try:
            shutil.copy2(src, tmp_name)
            if "mode" in entry:
                os.chmod(tmp_name, int(entry["mode"]))
            # A half-written file would look like a later edit and block the next recovery.
            os.sync()
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    elif kind == "dir":
        src = backup_root / "files" / entry["rel_key"]
        # Stage the full directory copy beside target BEFORE touching live path
        stage = Path(tempfile.mkdtemp(prefix=".restore-dir-", dir=str(target.parent))) / "tree"
        try:
            shutil.copytree(src, stage, symlinks=True)
            os.sync()
            if target.is_symlink() or target.is_file():
                target.unlink()
            elif is_directory:
                _remove_directory(target)
            os.replace(stage, target)
        finally:
            shutil.rmtree(stage.parent, ignore_errors=True)


def _validate_backup_entries(manifest: dict[str, Any], backup_root: Path) -> None:
    """Verify every backed-up file, symlink, and full directory tree BEFORE mutating live files."""
    for entry in manifest.get("entries") or []:
        kind = entry.get("kind")
        if kind == "file":
            src = backup_root / "files" / entry["rel_key"]
            if not src.is_file():
                raise RuntimeError(f"Corrupted backup: missing backed-up file {src}")
            expected = entry.get("sha256")
            if expected and sha256_file(src) != expected:
                raise RuntimeError(f"Corrupted backup: checksum mismatch for {src}")
        elif kind == "dir":
            src = backup_root / "files" / entry["rel_key"]
            if not src.is_dir():
                raise RuntimeError(f"Corrupted backup: missing backed-up dir {src}")
            expected_files = entry.get("tree_files")
            expected_links = entry.get("tree_symlinks")
            if expected_files is None or expected_links is None:
                raise RuntimeError(f"Corrupted backup: missing recursive tree checksums for {src}")
            actual_files, actual_links = _tree_checksums(src)
            if actual_files != expected_files:
                raise RuntimeError(f"Corrupted backup: directory file tree mismatch for {src}")
            if actual_links != expected_links:
                raise RuntimeError(f"Corrupted backup: directory symlink tree mismatch for {src}")
        elif kind == "symlink":
            if not entry.get("link_target"):
                raise RuntimeError(f"Corrupted backup: missing link_target for {entry.get('path')}")


def _matches_snapshot(path: Path, snapshot: dict[str, Any]) -> bool:
    kind = snapshot["kind"]
    if kind == "absent":
        return not os.path.lexists(path)
    if path.is_symlink():
        return kind == "symlink" and os.readlink(path) == snapshot["link_target"]
    if kind == "file" and path.is_file():
        return stat.S_IMODE(path.stat().st_mode) == snapshot["mode"] and sha256_file(path) == snapshot["sha256"]
    if kind == "dir" and path.is_dir():
        # Older backups list only the folders, or not even those, so they cannot show every change.
        return _tree_checksums(path) == (snapshot["tree_files"], snapshot["tree_symlinks"]) and (
            _tree_modes(path) == snapshot["tree_modes"] if "tree_modes" in snapshot
            else "tree_dirs" not in snapshot or _tree_directories(path) == snapshot["tree_dirs"]
        )
    return False


def _require_snapshot_match(entry: dict[str, Any], expected: dict[str, Any] | None = None) -> None:
    if not _matches_snapshot(Path(entry["path"]), entry if expected is None else expected):
        raise RuntimeError(f"Toolkit will not overwrite a path changed outside the install: {entry['path']}")


def _staged_install_directory(entry: dict[str, Any], backup_root: Path) -> Path:
    target = Path(entry["path"])
    token = sha256_bytes(entry["rel_key"].encode("utf-8"))[:16]
    return target.parent / f".toolkit-{backup_root.name}-{token}" / "original"


def rollback_toolkit(paths: ToolkitPaths, backup_id: str | None = None) -> dict[str, Any]:
    """Restore managed paths and symlinks faithfully from a verified private backup."""
    with _config_write_lock(paths):
        return _rollback_toolkit_unlocked(paths, backup_id)


def _rollback_toolkit_unlocked(paths: ToolkitPaths, backup_id: str | None = None) -> dict[str, Any]:
    state = _load_json(paths.state_file, {})
    _reject_experimental_profile_links(state)
    _check_config_root(paths, state)
    pending = state.get("pending_install_backup")
    resuming = state.get("pending_rollback_backup")
    for kind, unfinished in (("upgrade", pending), ("rollback", resuming)):
        if unfinished is not None and (
            not isinstance(unfinished, str) or not re.fullmatch(r"\d{8}T\d{6}Zx*", unfinished)
        ):
            raise RuntimeError(f"Invalid interrupted-{kind} backup ID in Toolkit state.")
        if unfinished and backup_id and backup_id != unfinished:
            raise RuntimeError(f"An earlier {kind} was interrupted. Run `toolkit rollback` without a backup ID first.")
    bid = backup_id or pending or resuming or state.get("last_backup_id")
    if not bid:
        # An install that stops while copying its backup leaves a directory without a manifest.
        backups = sorted(p.parent.name for p in paths.backups_dir.glob("*/backup-manifest.json"))
        if not backups:
            raise FileNotFoundError("No toolkit backups available for rollback.")
        bid = backups[-1]

    backup_root = paths.backups_dir / bid
    manifest_path = backup_root / "backup-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Backup manifest missing: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("profile_paths"):
        raise RuntimeError("This backup contains experimental public profile links. Use its Toolkit revision to restore it.")
    _reject_experimental_profile_links(manifest.get("previous_state") or {})
    # Validate ENTIRE backup integrity before deleting/modifying any live target
    _validate_backup_entries(manifest, backup_root)
    _validate_rollback_destinations(paths, manifest)

    if not pending:
        managed = state.get("managed_links") or {}
        started_from = state.get("pending_rollback_started_from") or {}
        already_restored = _restored_before_interruption(manifest, started_from) if resuming else set()
        managed = {rel: target for rel, target in managed.items() if rel not in already_restored}
        if "__toolkit__/current" not in already_restored:
            _check_current_release_link(paths, state)
        release = _backup_release(paths, manifest)
        _validate_profile_rollback(paths, manifest, backup_root, release)
        _validate_checkout_release(paths, release)
        _check_owned_links(paths.opencode_config_dir, managed)
        # A deliberate rollback may remove links managed by a later completed install.
        snap_paths = {e["path"] for e in manifest["entries"]}
        manifest["entries"] = _completed_rollback_entries(manifest, managed)
        if not resuming:
            _save_json_private(paths.state_file, dict(
                state, pending_rollback_backup=bid,
                pending_rollback_started_from={e["rel_key"]: _describe_path(Path(e["path"])) for e in manifest["entries"]},
            ))
        for rel, target in managed.items():
            if str(paths.opencode_config_dir / rel) not in snap_paths:
                _remove_owned_link(paths.opencode_config_dir, rel, target)
    restored = _restore_install_backup(paths, manifest, backup_root, recovering=bool(pending))
    return {"rolled_back_to": bid, "restored_entries": restored}


def _validate_rollback_destinations(paths: ToolkitPaths, manifest: dict[str, Any]) -> None:
    config_dir = paths.opencode_config_dir.resolve()
    if manifest.get("opencode_config_dir", str(config_dir)) != str(config_dir):
        raise RuntimeError("Rollback backup belongs to a different OpenCode config directory.")
    seen = set()
    for entry in manifest["entries"]:
        rel = entry["rel_key"]
        if rel.startswith("__extra__/"):
            continue
        if rel in seen:
            raise RuntimeError(f"Duplicate managed path in rollback backup: {rel}")
        seen.add(rel)
        if rel == "__toolkit__/current":
            target = paths.current_link
        else:
            if not Path(rel).parts or Path(rel).is_absolute() or ".." in Path(rel).parts:
                raise RuntimeError(f"Invalid managed path in rollback backup: {rel}")
            _assert_safe_parent(config_dir, rel)
            target = config_dir / rel
        archived = Path(entry["path"])
        if archived.parent.resolve() / archived.name != target:
            raise RuntimeError("Rollback backup belongs to a different OpenCode config directory or installation.")
        entry["path"] = str(target)
    if not {"opencode.json", "__toolkit__/current"} <= seen:
        raise RuntimeError("Rollback backup is missing the OpenCode config or current release snapshot.")


def _backup_release(paths: ToolkitPaths, manifest: dict[str, Any]) -> Path | None:
    current = next(entry for entry in manifest["entries"] if entry["rel_key"] == "__toolkit__/current")
    if current["kind"] == "absent":
        return None
    previous_state = manifest.get("previous_state") or {}
    release_id = previous_state.get("release_id")
    release = _release_path(paths, release_id, current.get("link_target"))
    recorded = _release_path(paths, release_id, previous_state.get("release_dir"))
    if current["kind"] != "symlink" or release is None or release != recorded or not release.is_dir():
        raise RuntimeError("Rollback backup does not point to a Toolkit-owned release.")
    return release


def _validate_profile_rollback(
    paths: ToolkitPaths, manifest: dict[str, Any], backup_root: Path, release: Path | None,
) -> None:
    profiles = _enabled_profiles(paths)
    if not profiles:
        return
    message = "This backup cannot expose the selected profiles. Disable those profiles before rolling back."
    config = next(entry for entry in manifest["entries"] if entry["rel_key"] == "opencode.json")
    if release is None or config["kind"] != "file":
        raise RuntimeError(message)
    sources = load_jsonc(backup_root / "files" / "opencode.json").get("skills")
    if not isinstance(sources, list) or str(paths.profile_registry) not in sources:
        raise RuntimeError(message)
    try:
        _installation_profile_skills(release, profiles)
    except (RuntimeError, ValueError) as exc:
        raise RuntimeError(message) from exc


def _validate_checkout_release(paths: ToolkitPaths, release: Path | None) -> None:
    """Refuse a release change that would leave still-owned checkout skills dangling."""
    attachments = _load_json(paths.attachments_file, {})
    profiles = _profile_directories(release) if release is not None else {}
    for repo_key, record in sorted(attachments.items()):
        repo = Path(repo_key)
        if not repo.is_absolute() or not repo.is_dir():
            continue
        for rel, meta in sorted((record.get("managed_paths") or {}).items()):
            _assert_safe_parent(repo, rel)
            link = repo / rel
            if not link.is_symlink() or os.readlink(link) != meta.get("target"):
                continue
            profile = meta.get("profile")
            if isinstance(profile, str) and profile in profiles:
                skill = profiles[profile] / link.name
                spec = skill / "SKILL.md"
                if not skill.is_symlink() and not spec.is_symlink() and spec.is_file():
                    continue
            raise RuntimeError(
                f"The target release cannot preserve checkout skill {link}. "
                "Use `toolkit detach --profile <id> <checkout>` before changing releases."
            )


def _describe_path(path: Path) -> dict[str, Any]:
    """Describe a path without copying it, in the form `_matches_snapshot` compares."""
    if path.is_symlink():
        return {"kind": "symlink", "link_target": os.readlink(path)}
    if path.is_file():
        return {"kind": "file", "mode": stat.S_IMODE(path.stat().st_mode), "sha256": sha256_file(path)}
    if path.is_dir():
        tree_files, tree_symlinks = _tree_checksums(path)
        return {
            "kind": "dir", "tree_files": tree_files, "tree_symlinks": tree_symlinks, "tree_modes": _tree_modes(path),
        }
    return {"kind": "absent"}


def _restored_before_interruption(manifest: dict[str, Any], started_from: dict[str, Any]) -> set[str]:
    """Return paths an interrupted rollback already restored; refuse any that someone else changed since."""
    restored = set()
    for entry in manifest["entries"]:
        rel, target = entry["rel_key"], Path(entry["path"])
        if _matches_snapshot(target, entry):
            restored.add(rel)
        # A missing path has no content to lose, and moving a changed file aside is how to continue.
        elif os.path.lexists(target) and not _matches_snapshot(target, started_from.get(rel) or {"kind": "absent"}):
            raise RuntimeError(
                f"{target} changed after the rollback was interrupted. "
                "Move it aside, then run `toolkit rollback` again."
            )
    return restored


def _completed_rollback_entries(manifest: dict[str, Any], managed: dict[str, str]) -> list[dict[str, Any]]:
    entries = []
    for entry in manifest["entries"]:
        rel = entry["rel_key"]
        target = Path(entry["path"])
        if rel != "__toolkit__/current" and not rel.startswith("__extra__/"):
            if _matches_snapshot(target, entry):
                continue
            if rel == "opencode.json":
                _check_rendered_config_destination(target)
            elif os.path.lexists(target) and rel not in managed:
                raise RuntimeError(f"Rollback will not overwrite an unowned path: {target}")
        entries.append(entry)
    return entries


def _restore_install_backup(
    paths: ToolkitPaths, manifest: dict[str, Any], backup_root: Path, *, recovering: bool,
) -> int:
    entries = manifest["entries"]
    staged_directories: dict[str, Path] = {}
    if recovering:
        # Matching the journaled link text does not establish ownership of its release directory.
        _backup_release(paths, manifest)
        applied = manifest.get("applied")
        if not isinstance(applied, dict):
            raise RuntimeError("The interrupted install has no verified record of its intended changes.")
        changed = []
        for entry in entries:
            rel = entry["rel_key"]
            expected = applied.get(rel)
            if expected is None:
                continue
            target = Path(entry["path"])
            if entry["kind"] == "dir" and expected["kind"] == "symlink":
                staged = _staged_install_directory(entry, backup_root)
                if os.path.lexists(staged):
                    if staged.parent.is_symlink() or not _matches_snapshot(staged, entry):
                        raise RuntimeError(f"Original directory in recovery staging has changed: {staged}")
                    if os.path.lexists(target):
                        _require_snapshot_match(entry, expected)
                    staged_directories[rel] = staged
                    changed.append(entry)
                    continue
            if not _matches_snapshot(target, entry):
                _require_snapshot_match(entry, expected)
                changed.append(entry)
        entries = changed
    for entry in entries:
        if recovering:
            rel = entry["rel_key"]
            expected = applied[rel]
            if rel in staged_directories:
                staged = staged_directories[rel]
                target = Path(entry["path"])
                if staged.parent.is_symlink() or not _matches_snapshot(staged, entry):
                    raise RuntimeError(f"Original directory in recovery staging has changed: {staged}")
                if os.path.lexists(target):
                    _require_snapshot_match(entry, expected)
                    target.unlink()
                staged.rename(target)
                with contextlib.suppress(OSError):
                    staged.parent.rmdir()
                continue
            _require_snapshot_match(entry, expected)
            if expected["kind"] == "absent":
                # The install only removes stale managed symlinks. Never clobber a newly
                # created destination when restoring one.
                Path(entry["path"]).symlink_to(entry["link_target"])
                continue
        elif entry["rel_key"] == "opencode.json":
            _check_rendered_config_destination(Path(entry["path"]))
        _restore_entry(entry, backup_root, recovering=recovering)
    prev_state = manifest.get("previous_state") or {}
    if prev_state:
        _save_json_private(paths.state_file, prev_state)
    else:
        _remove_state(paths)
    return len(entries)


def uninstall_toolkit(paths: ToolkitPaths, *, detach_all: bool = False) -> dict[str, Any]:
    """Remove ONLY toolkit-managed symlinks and state; preserve unrelated user files."""
    with _config_write_lock(paths):
        return _uninstall_toolkit_unlocked(paths, detach_all=detach_all)


def _uninstall_toolkit_unlocked(paths: ToolkitPaths, *, detach_all: bool = False) -> dict[str, Any]:
    state = _load_json(paths.state_file, {})
    _reject_experimental_profile_links(state)
    _check_config_root(paths, state)
    if _has_unfinished_change(state):
        _rollback_toolkit_unlocked(paths)
        state = _load_json(paths.state_file, {})
    profiles = _enabled_profiles(paths)
    managed = state.get("managed_links") or {}
    _check_owned_links(paths.opencode_config_dir, managed)
    _check_current_release_link(paths, state)
    detached: dict[str, list[str]] = {}
    if detach_all:
        attachments = _load_json(paths.attachments_file, {})
        for repo_key in sorted(list(attachments.keys())):
            repo_path = Path(repo_key)
            if repo_path.is_dir():
                det = detach_profile(paths, repo_path)
                detached[repo_key] = det["removed"]
            else:
                # Prune stale journal entry whose directory no longer exists
                cur_att = _load_json(paths.attachments_file, {})
                if cur_att.pop(repo_key, None) is not None:
                    _save_json_private(paths.attachments_file, cur_att)
                detached[repo_key] = []

    removed: list[str] = []
    for profile in profiles:
        _remove_owned_link(
            paths.profile_registry.parent, f"profile-skills/{profile}", str(_profile_registry_target(paths, profile))
        )
    for rel, target in sorted(managed.items()):
        if _remove_owned_link(paths.opencode_config_dir, rel, target):
            removed.append(rel)
    _check_current_release_link(paths, state)
    paths.current_link.unlink(missing_ok=True)
    _remove_state(paths)

    remaining_attachments = sorted(_load_json(paths.attachments_file, {}).keys())
    return {
        "removed_links": removed,
        "detached_repos": detached,
        "remaining_attachments": remaining_attachments,
        "note": (
            "Rendered opencode.json was left in place; run `toolkit rollback` to restore a prior "
            "pre-install config, or pass `--detach-all` before uninstalling to detach repo profiles."
        ),
    }


def _git_is_tracked(repo: Path, rel_posix: str) -> bool:
    if not (repo / ".git").exists():
        return False
    proc = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "--error-unmatch", rel_posix],
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0


def _resolve_git_exclude_file(repo: Path) -> Path | None:
    """Resolve Git's info/exclude path for both regular checkouts and Git worktrees."""
    dot_git = repo / ".git"
    if not dot_git.exists():
        return None
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--git-path", "info/exclude"],
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0:
        raw = proc.stdout.strip()
        if raw:
            p = Path(raw)
            if not p.is_absolute():
                p = repo / p
            return p.resolve()
    if dot_git.is_dir():
        return (dot_git / "info" / "exclude").resolve()
    return None


def _update_git_exclude(
    repo: Path,
    managed_rel_paths: list[str],
    attachments: dict[str, Any] | None = None,
) -> None:
    exclude_file = _resolve_git_exclude_file(repo)
    if exclude_file is None:
        return
    exclude_file.parent.mkdir(parents=True, exist_ok=True)

    # When multiple worktrees share a common gitdir info/exclude, preserve the union of managed paths.
    combined: set[str] = set(managed_rel_paths)
    excl_parent_id = repo_stat_identity(exclude_file.parent)
    if attachments:
        for other_key, meta in attachments.items():
            other_repo = Path(other_key)
            if not other_repo.is_dir():
                continue
            other_excl = _resolve_git_exclude_file(other_repo)
            if other_excl is None:
                continue
            same_excl = other_excl == exclude_file or (
                excl_parent_id is not None
                and other_excl.name == exclude_file.name
                and repo_stat_identity(other_excl.parent) == excl_parent_id
            )
            if same_excl:
                combined.update((meta.get("managed_paths") or {}).keys())

    existing = exclude_file.read_text(encoding="utf-8") if exclude_file.is_file() else ""
    lines = existing.splitlines()
    kept: list[str] = []
    skip = False
    for line in lines:
        if line.strip() == EXCLUDE_BEGIN:
            skip = True
            continue
        if line.strip() == EXCLUDE_END:
            skip = False
            continue
        if not skip:
            kept.append(line)
    if combined:
        if kept and kept[-1].strip():
            kept.append("")
        kept.append(EXCLUDE_BEGIN)
        kept.extend(sorted(combined))
        kept.append(EXCLUDE_END)
    atomic_write_private(
        exclude_file.resolve(), "\n".join(kept).rstrip("\n") + ("\n" if kept else ""),
        mode=stat.S_IMODE(exclude_file.stat().st_mode) if exclude_file.is_file() else 0o644,
    )


def _assert_safe_parent(root: Path, rel_posix: str) -> None:
    """Reject any symlinked parent component or path escaping the target directory."""
    cur = root
    relative = Path(rel_posix)
    if not relative.parts or relative.is_absolute() or ".." in relative.parts:
        raise RuntimeError(f"Invalid managed path: {rel_posix}")
    for part in relative.parts[:-1]:
        cur = cur / part
        if cur.is_symlink():
            raise RuntimeError(f"Refusing to traverse symlinked parent directory: {cur}")
    resolved_parent = (root / rel_posix).parent.resolve()
    if not resolved_parent.is_relative_to(root.resolve()):
        raise RuntimeError(f"Target parent escapes directory boundary: {resolved_parent}")


def attach_profile(
    paths: ToolkitPaths, repo: Path, profile: str, *, dry_run: bool = False
) -> dict[str, Any]:
    """Journaled, collision-safe per-repo skill profile attachment."""
    if dry_run:
        return _attach_profile_unlocked(paths, repo, profile, dry_run=True)
    with _config_write_lock(paths):
        return _attach_profile_unlocked(paths, repo, profile, dry_run=False)


def _attach_profile_unlocked(
    paths: ToolkitPaths, repo: Path, profile: str, *, dry_run: bool
) -> dict[str, Any]:
    repo = repo.resolve()
    if not repo.is_dir():
        raise FileNotFoundError(f"Repository directory does not exist: {repo}")
    _, release_dir = _checked_installation(paths)
    skill_dirs = _profile_skill_dirs(release_dir, profile)
    attachments = _load_json(paths.attachments_file, {})
    repo_key = find_attachment_key(attachments, repo) or str(repo)
    repo_rec = attachments.get(repo_key) or {"profiles": [], "managed_paths": {}}
    owned_paths = repo_rec.get("managed_paths") or {}

    # Reject any symlinked parent escape or collision with git-tracked / unowned destinations
    planned: dict[str, Path] = {}
    for sdir in skill_dirs:
        rel_posix = f".opencode/skills/{sdir.name}"
        _assert_safe_parent(repo, rel_posix)
        dest = repo / rel_posix
        if _git_is_tracked(repo, rel_posix):
            raise RuntimeError(f"Refusing to overwrite git-tracked path: {dest}")
        if rel_posix in owned_paths:
            _check_owned_link(repo, rel_posix, owned_paths[rel_posix]["target"])
        elif os.path.lexists(dest):
            raise RuntimeError(f"Refusing to overwrite unowned existing path: {dest}")
        planned[rel_posix] = paths.current_link / "skills" / "profiles" / profile / sdir.name

    # An interrupted attach can leave other links recorded but missing. They are recreated below if that is possible.
    missing = {rel: rec for rel, rec in owned_paths.items() if rel not in planned and not os.path.lexists(repo / rel)}
    for rel_posix, record in missing.items():
        if _git_is_tracked(repo, rel_posix):
            raise RuntimeError(f"Refusing to overwrite git-tracked path: {repo / rel_posix}")
        if not Path(record["target"]).exists():
            raise RuntimeError(
                f"{repo / rel_posix} is attached but missing, and the installed release no longer has that skill. "
                f"Run `toolkit detach --profile {record['profile']} {repo}` first."
            )

    if dry_run:
        return {"dry_run": True, "repo": repo_key, "profile": profile, "planned": sorted(planned.keys())}

    for rel_posix, target in planned.items():
        if rel_posix in owned_paths and owned_paths[rel_posix]["target"] != str(target):
            _remove_owned_link(repo, rel_posix, owned_paths[rel_posix]["target"])

    # Journal links before creating them, so an interrupted attach can be retried or detached.
    profiles = sorted(set(repo_rec.get("profiles") or []) | {profile})
    managed = {**owned_paths, **{rel: {"profile": profile, "target": str(t)} for rel, t in planned.items()}}
    attachments[repo_key] = {"profiles": profiles, "managed_paths": managed}
    _save_json_private(paths.attachments_file, attachments)
    _update_git_exclude(repo, list(managed.keys()), attachments=attachments)

    for rel_posix in [*planned, *missing]:
        target = managed[rel_posix]["target"]
        dest = _check_owned_link(repo, rel_posix, target)
        if not dest.is_symlink():
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.symlink_to(target)
    return {"repo": repo_key, "profile": profile, "attached": sorted(planned.keys())}


def detach_profile(
    paths: ToolkitPaths, repo: Path, *, profile: str | None = None
) -> dict[str, Any]:
    """Reversibly detach journaled profile skills from a repository."""
    with _config_write_lock(paths):
        return _detach_profile_unlocked(paths, repo, profile=profile)


def _detach_profile_unlocked(
    paths: ToolkitPaths, repo: Path, *, profile: str | None
) -> dict[str, Any]:
    repo = repo.resolve()
    attachments = _load_json(paths.attachments_file, {})
    repo_key = find_attachment_key(attachments, repo)
    if not repo_key:
        return {"repo": str(repo), "removed": []}
    repo_rec = attachments[repo_key]

    managed: dict[str, dict[str, str]] = dict(repo_rec.get("managed_paths") or {})
    removed = {rel: meta["target"] for rel, meta in managed.items() if profile is None or meta.get("profile") == profile}
    _check_owned_links(repo, removed)
    for rel, target in sorted(removed.items()):
        _remove_owned_link(repo, rel, target)
    remaining = {rel: meta for rel, meta in managed.items() if rel not in removed}

    if remaining:
        rem_profiles = sorted({m["profile"] for m in remaining.values()})
        attachments[repo_key] = {"profiles": rem_profiles, "managed_paths": remaining}
    else:
        attachments.pop(repo_key, None)

    # Journal last, so an interrupted detach can be retried.
    _update_git_exclude(repo, list(remaining.keys()), attachments=attachments)
    _save_json_private(paths.attachments_file, attachments)
    return {"repo": repo_key, "removed": sorted(removed)}


MODEL_SCHEMA_VERSION = 1
_VALID_MODEL_REF_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}/[A-Za-z0-9.~_:@/+-]{1,160}(?:#[A-Za-z0-9._-]{1,64})?$"
)
_OVERLAY_HEADER = (
    "// Machine-local OpenCode V2 overlay (0600, outside Git).\n"
    "// Managed via `toolkit model` or edited directly; run `toolkit render` after manual edits.\n"
)


def _validate_model_ref(model: str) -> str:
    if not isinstance(model, str) or model != model.strip() or not _VALID_MODEL_REF_RE.fullmatch(model):
        raise ValueError(
            f"Invalid model reference {model!r}; expected 'provider/model' or 'provider/model#variant'."
        )
    if "//" in model or ".." in model:
        raise ValueError(f"Invalid model reference {model!r}; '..' and '//' are not permitted.")
    return model


def _parse_frontmatter_summary(md_path: Path) -> dict[str, str]:
    text = md_path.read_text(encoding="utf-8")
    meta = {"description": "", "mode": "subagent"}
    if not text.startswith("---"):
        return meta
    parts = text.split("---", 2)
    if len(parts) < 3:
        return meta
    for raw_line in parts[1].splitlines():
        if raw_line.startswith((" ", "\t")) or ":" not in raw_line:
            continue
        key, val = raw_line.split(":", 1)
        key = key.strip()
        if key in ("description", "mode"):
            meta[key] = val.strip().strip('"').strip("'")
    return meta


def _checked_installation(paths: ToolkitPaths) -> tuple[dict[str, Any], Path]:
    """Resolve the active release from the install, using state only to verify it."""
    if paths.state_file.is_symlink():
        raise RuntimeError("Toolkit state.json must not be a symlink.")
    state = _load_json(paths.state_file, {})
    if not state:
        raise RuntimeError("Toolkit is not installed (missing state.json). Run `toolkit install` first.")
    if not isinstance(state, dict):
        raise ValueError("Toolkit state.json must contain a JSON object.")
    _reject_experimental_profile_links(state)
    _require_completed_install(state)
    if not paths.current_link.is_symlink():
        raise RuntimeError("Missing current release symlink.")
    target = os.readlink(paths.current_link)
    release_dir = _release_path(paths, Path(target).name, target)
    if release_dir is None or not release_dir.is_dir():
        raise RuntimeError("Current release must point to a directory inside Toolkit's releases directory.")
    if _release_path(paths, state.get("release_id"), state.get("release_dir")) != release_dir:
        raise RuntimeError("Current release does not match the release recorded in state.json.")
    _check_config_root(paths, state)
    return state, release_dir


def list_profiles(paths: ToolkitPaths) -> dict[str, Any]:
    """List profile descriptions and local scopes without changing the installation."""
    _, release_dir = _checked_installation(paths)
    enabled = set(_enabled_profiles(paths))
    available = _profile_directories(release_dir)
    attachments = _load_json(paths.attachments_file, {})
    if not isinstance(attachments, dict) or any(
        not isinstance(rec, dict) or not isinstance(rec.get("profiles"), list)
        for rec in attachments.values()
    ):
        raise ValueError("Invalid checkout profile records in attachments.json.")
    return {
        "profiles": [
            {
                "id": profile,
                "available": profile in available,
                "installation_enabled": profile in enabled,
                "attached_checkouts": [
                    repo for repo, info in sorted(attachments.items())
                    if profile in (info.get("profiles") or [])
                ],
                "skills": [
                    {
                        "id": skill.name,
                        "description": _parse_frontmatter_summary(skill / "SKILL.md")["description"],
                    }
                    for skill in (_profile_skill_dirs(release_dir, profile) if profile in available else [])
                ],
            }
            for profile in sorted(available.keys() | enabled)
        ],
        "enable": "toolkit profile enable PROFILE",
        "disable": "toolkit profile disable PROFILE",
        "checkout_only": "toolkit attach --profile PROFILE CHECKOUT",
    }


def set_installation_profile(paths: ToolkitPaths, profile: str, *, enabled: bool) -> dict[str, Any]:
    """Enable or disable an installation profile without touching config or checkout links."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", profile):
        raise ValueError(f"Invalid profile ID: {profile!r}")
    with _config_write_lock(paths):
        _, release_dir = _checked_installation(paths)
        profiles = set(_enabled_profiles(paths))
        link = paths.profile_registry / profile
        if enabled:
            config = paths.opencode_config_dir / "opencode.json"
            sources = load_jsonc(config).get("skills") if config.is_file() else None
            if not isinstance(sources, list) or str(paths.profile_registry) not in sources:
                raise RuntimeError("OpenCode's profile source is missing. Run `toolkit render` first.")
            _installation_profile_skills(release_dir, sorted(profiles | {profile}))
            if profile not in profiles:
                _ensure_private_dir(paths.profile_registry)
                link.symlink_to(_profile_registry_target(paths, profile))
        elif profile in profiles:
            link.unlink()
        else:
            _profile_skill_dirs(release_dir, profile)
    return {
        "profile": profile,
        "scope": "installation",
        "enabled": enabled,
        "undo": f"toolkit profile {'disable' if enabled else 'enable'} {profile}",
    }


def list_agent_models(paths: ToolkitPaths) -> dict[str, Any]:
    """Return versioned model-routing state for default model and all active release agents."""
    state, release_dir = _checked_installation(paths)
    base_cfg = load_jsonc(release_dir / "configs" / "base.jsonc")
    overlay_path = paths.machine_overlay_file
    overlay_cfg = load_jsonc(overlay_path) if overlay_path.is_file() else {}
    merged = deep_merge(base_cfg, overlay_cfg)

    merged_agents = merged.get("agents") if isinstance(merged.get("agents"), dict) else {}
    default_model = merged.get("model") if isinstance(merged.get("model"), str) else None

    agents_out: list[dict[str, Any]] = []
    agents_dir = release_dir / "agents"
    if agents_dir.is_dir():
        for md_path in sorted(agents_dir.glob("*.md")):
            agent_id = md_path.stem
            summary = _parse_frontmatter_summary(md_path)
            entry = merged_agents.get(agent_id)
            agent_model = entry.get("model") if isinstance(entry, dict) and isinstance(entry.get("model"), str) else None
            agents_out.append(
                {
                    "id": agent_id,
                    "description": summary["description"],
                    "mode": summary["mode"],
                    "model": agent_model,
                    "inherits": agent_model is None,
                }
            )

    return {
        "schema_version": MODEL_SCHEMA_VERSION,
        "release_id": state.get("release_id"),
        "overlay_path": str(overlay_path),
        "default_model": default_model,
        "agents": agents_out,
    }


def _restore_private_bytes(path: Path, existed: bool, data: bytes | None, mode: int = 0o600) -> None:
    if existed and data is not None:
        atomic_write_private(path, data.decode("utf-8"), mode=mode)
    elif path.is_file() and not path.is_symlink():
        path.unlink()


def _mutate_overlay_model(
    paths: ToolkitPaths,
    target: str,
    model: str | None,
    *,
    force: bool = False,
) -> dict[str, Any]:
    if model is not None:
        _validate_model_ref(model)

    with _config_write_lock(paths):
        _, release_dir = _checked_installation(paths)
        agents_dir = release_dir / "agents"
        valid_agents = sorted(p.stem for p in agents_dir.glob("*.md")) if agents_dir.is_dir() else []
        if target != "default" and target not in valid_agents:
            choices = ", ".join(["default", *valid_agents])
            raise ValueError(f"Unknown model target {target!r} (valid targets: {choices}).")

        overlay_path = paths.machine_overlay_file
        if overlay_path.is_symlink():
            raise RuntimeError(f"Refusing to mutate symlinked overlay file: {overlay_path}")

        # Preflight config drift BEFORE mutating machine.local.jsonc
        render_opencode_config(paths, release_dir=release_dir, dry_run=True, force=force)

        had_overlay = overlay_path.is_file()
        prev_overlay_bytes = overlay_path.read_bytes() if had_overlay else None
        rendered_cfg_path = paths.opencode_config_dir / "opencode.json"
        had_rendered = rendered_cfg_path.is_file() and not rendered_cfg_path.is_symlink()
        prev_rendered_bytes = rendered_cfg_path.read_bytes() if had_rendered else None
        prev_rendered_mode = stat.S_IMODE(rendered_cfg_path.stat().st_mode) if had_rendered else 0o600
        had_state = paths.state_file.is_file() and not paths.state_file.is_symlink()
        prev_state_bytes = paths.state_file.read_bytes() if had_state else None

        overlay_cfg = load_jsonc(overlay_path) if had_overlay else {}

        if target == "default":
            if model is None:
                overlay_cfg.pop("model", None)
            else:
                overlay_cfg["model"] = model
        else:
            agents_map = overlay_cfg.get("agents")
            if agents_map is None:
                agents_map = {}
            elif not isinstance(agents_map, dict):
                raise ValueError(f"Expected 'agents' in {overlay_path} to be a JSON object.")
            else:
                agents_map = dict(agents_map)

            if model is None:
                entry = agents_map.get(target)
                if isinstance(entry, dict):
                    entry = dict(entry)
                    entry.pop("model", None)
                    if entry:
                        agents_map[target] = entry
                    else:
                        agents_map.pop(target, None)
                if agents_map:
                    overlay_cfg["agents"] = agents_map
                else:
                    overlay_cfg.pop("agents", None)
            else:
                entry = agents_map.get(target)
                if entry is None:
                    entry = {}
                elif not isinstance(entry, dict):
                    raise ValueError(f"Expected 'agents.{target}' in {overlay_path} to be a JSON object.")
                else:
                    entry = dict(entry)
                entry["model"] = model
                agents_map[target] = entry
                overlay_cfg["agents"] = agents_map

        _ensure_private_dir(paths.toolkit_config_dir)
        serialized = _OVERLAY_HEADER + json.dumps(overlay_cfg, indent=2) + "\n"
        atomic_write_private(overlay_path, serialized, mode=0o600)
        try:
            render_info = render_opencode_config(paths, release_dir=release_dir, force=force)
        except BaseException:
            # Roll back overlay, rendered opencode.json, and state.json atomically as one unit.
            _restore_private_bytes(overlay_path, had_overlay, prev_overlay_bytes, mode=0o600)
            _restore_private_bytes(rendered_cfg_path, had_rendered, prev_rendered_bytes, mode=prev_rendered_mode)
            _restore_private_bytes(paths.state_file, had_state, prev_state_bytes, mode=0o600)
            raise

        result = list_agent_models(paths)
        result["changed"] = {"target": target, "model": model}
        result["rendered_config"] = render_info
        return result


def set_agent_model(
    paths: ToolkitPaths,
    target: str,
    model: str,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Set default or specialist model in machine.local.jsonc and render opencode.json atomically."""
    return _mutate_overlay_model(paths, target, model, force=force)


def clear_agent_model(
    paths: ToolkitPaths,
    target: str,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Clear default or specialist model override (returning to session inheritance) and re-render."""
    return _mutate_overlay_model(paths, target, None, force=force)
