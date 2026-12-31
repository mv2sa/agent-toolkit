"""Toolkit doctor: drift detection, release integrity, skill isolation & redacted runtime checks."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .config_merge import load_jsonc, redact_text, sha256_file, validate_v2_policies
from .installer import (
    ToolkitPaths,
    _checked_installation,
    _enabled_profiles,
    _installation_profile_skills,
    _load_json,
    find_attachment_key,
)


def _scan_skill_source(
    root: Path, issues: list[str], *, depth: int = 0,
) -> Iterator[tuple[str, Path]]:
    try:
        if depth and (root / "SKILL.md").is_file():
            yield root.name, root
            return
        if depth == 6:
            return
        children = sorted(root.iterdir())
    except OSError as exc:
        issues.append(f"Could not scan skill directory {root}: {redact_text(str(exc))}")
        return
    for child in children:
        if child.name.startswith(".") or child.name == "node_modules":
            continue
        try:
            if not depth and child.suffix == ".md" and child.name != "SKILL.md" and child.is_file():
                yield child.stem, child
            elif child.is_dir():
                yield from _scan_skill_source(child, issues, depth=depth + 1)
        except OSError as exc:
            issues.append(f"Could not inspect skill path {child}: {redact_text(str(exc))}")


def discover_effective_skills(
    paths: ToolkitPaths, repo: Path | None = None, *, issues: list[str] | None = None,
    config_sources: tuple[Path, ...] = (),
) -> dict[str, list[str]]:
    """Discover effective skill IDs across global, compatibility, and ancestor repo paths."""
    found: dict[str, list[str]] = defaultdict(list)
    search_dirs: list[Path] = [
        paths.opencode_config_dir / "skills",
        paths.home / ".claude" / "skills",
        paths.home / ".agents" / "skills",
    ]
    if repo is not None:
        cur = repo.resolve()
        ancestors = [cur, *cur.parents]
        for anc in reversed(ancestors):
            search_dirs.append(anc / ".opencode" / "skills")
            search_dirs.append(anc / ".claude" / "skills")
            search_dirs.append(anc / ".agents" / "skills")
    search_dirs.extend(config_sources)

    seen_dirs: set[Path] = set()
    diagnostics = [] if issues is None else issues
    for sroot in search_dirs:
        try:
            if not sroot.is_dir():
                continue
            r = sroot.resolve()
        except (OSError, RuntimeError) as exc:
            diagnostics.append(f"Could not inspect skill source {sroot}: {redact_text(str(exc))}")
            continue
        if r in seen_dirs:
            continue
        seen_dirs.add(r)
        for skill_id, source in _scan_skill_source(sroot, diagnostics):
            found[skill_id].append(str(source))
    return dict(found)


def _local_skill_sources(
    paths: ToolkitPaths, repo: Path | None, global_sources: list[str], warnings: list[str],
) -> tuple[Path, ...]:
    workdir = repo.resolve() if repo is not None else Path.cwd()
    sources = list(global_sources)
    if repo is not None:
        for ancestor in [workdir, *workdir.parents]:
            for directory in (ancestor, ancestor / ".opencode"):
                for name in ("opencode.json", "opencode.jsonc"):
                    config = directory / name
                    try:
                        if config.is_file():
                            project_sources = load_jsonc(config).get("skills")
                            if isinstance(project_sources, list):
                                sources.extend(item for item in project_sources if isinstance(item, str))
                    except (OSError, ValueError) as exc:
                        warnings.append(f"Could not inspect local skill sources in {config}: {redact_text(str(exc))}")
    local = []
    remote = 0
    for source in sources:
        if source.lower().startswith(("http://", "https://")):
            remote += 1
        elif source.startswith("~/"):
            local.append(paths.home / source[2:])
        else:
            local.append(workdir / source)
    if remote:
        warnings.append(f"Doctor did not verify {remote} configured HTTP skill source(s) offline.")
    return tuple(local)


def _is_valid_profile_id(profile: Any) -> bool:
    """Match attach_profile's basename-only profile ID validation (no traversal, NULs, surrogates, or >255B)."""
    if not isinstance(profile, str) or not profile:
        return False
    try:
        encoded = profile.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return (
        len(encoded) <= 255
        and "/" not in profile
        and "\\" not in profile
        and "\x00" not in profile
        and profile not in (".", "..")
    )


def _is_valid_attachment_key(repo_key: Any) -> bool:
    if not isinstance(repo_key, str) or not repo_key or "\x00" in repo_key:
        return False
    try:
        os.fsencode(repo_key)
    except UnicodeEncodeError:
        return False
    return Path(repo_key).is_absolute()


def _validate_attached_rel_path(check_root: Path, rel_posix: str) -> str | None:
    """Validate that an attached managed path stays inside check_root without symlinked parents."""
    if "\x00" in rel_posix:
        return f"unsafe relative path {rel_posix!r}"
    try:
        os.fsencode(rel_posix)
    except UnicodeEncodeError:
        return f"unsafe relative path {rel_posix!r}"
    rel = Path(rel_posix)
    if not rel.parts or rel.is_absolute() or ".." in rel.parts:
        return f"unsafe relative path {rel_posix!r}"
    try:
        cur = check_root
        for part in rel.parts[:-1]:
            cur = cur / part
            if cur.is_symlink():
                return f"symlinked parent directory {cur}"
        parent = (check_root / rel).parent
        if parent.exists() and not parent.resolve().is_relative_to(check_root.resolve()):
            return f"parent escapes repository boundary: {parent.resolve()}"
    except OSError as exc:
        return f"could not inspect parent directory for {rel_posix}: {exc}"
    return None


def _check_repo_attachments(
    attachments: Any,
    issues: list[str],
    *,
    repo: Path | None,
    att_key: str | None,
) -> None:
    """Verify recorded repo attachments and managed skill symlinks without modifying any state."""
    if not isinstance(attachments, dict):
        issues.append("attachments.json is malformed (expected a JSON object).")
        return

    for repo_key, rec in sorted(attachments.items()):
        if not _is_valid_attachment_key(repo_key):
            issues.append(f"Malformed attachment key in attachments.json: {repo_key!r}")
            continue
        if not isinstance(rec, dict):
            issues.append(f"Malformed attachment record for {repo_key} in attachments.json.")
            continue
        raw_profiles = rec.get("profiles")
        if not isinstance(raw_profiles, list) or not all(_is_valid_profile_id(p) for p in raw_profiles):
            issues.append(f"Malformed profiles list for attached repo {repo_key}.")
        recorded_profiles = (
            {p for p in raw_profiles if _is_valid_profile_id(p)}
            if isinstance(raw_profiles, list)
            else set()
        )

        # Preserve bind-mount alias handling: when --repo matches repo_key via (st_dev, st_ino),
        # inspect the live caller-supplied repo path rather than the aliased path string.
        try:
            check_root = repo.resolve() if (repo is not None and repo_key == att_key) else Path(repo_key)
            root_exists = check_root.exists()
            root_is_dir = root_exists and check_root.is_dir()
        except OSError as exc:
            issues.append(f"Could not inspect attached repo {repo_key}: {exc}")
            continue
        if not root_exists:
            issues.append(f"Attached repo path is missing (moved or deleted): {repo_key}")
            continue
        if not root_is_dir:
            issues.append(f"Attached repo path is not a directory: {repo_key}")
            continue

        managed_paths = rec.get("managed_paths")
        if not isinstance(managed_paths, dict):
            issues.append(f"Malformed managed_paths for attached repo {repo_key}.")
            continue

        for rel_posix, meta in sorted(managed_paths.items()):
            if not isinstance(rel_posix, str) or not isinstance(meta, dict):
                issues.append(
                    f"Malformed managed path entry in attached repo {repo_key}: {rel_posix!r}"
                )
                continue
            entry_profile = meta.get("profile")
            if not _is_valid_profile_id(entry_profile):
                issues.append(
                    f"Missing or invalid profile metadata in attachments.json for {repo_key}:{rel_posix}"
                )
            elif entry_profile not in recorded_profiles:
                issues.append(
                    f"Managed path profile {entry_profile!r} is not in recorded profiles "
                    f"for {repo_key}:{rel_posix}"
                )
            expected_target = meta.get("target")
            if not isinstance(expected_target, str) or not expected_target:
                issues.append(
                    f"Missing expected symlink target in attachments.json for {repo_key}:{rel_posix}"
                )
                continue

            path_err = _validate_attached_rel_path(check_root, rel_posix)
            if path_err is not None:
                issues.append(f"Invalid attached skill path in {repo_key} ({rel_posix}): {path_err}")
                continue

            link = check_root / rel_posix
            try:
                is_link = link.is_symlink()
                if not is_link:
                    if os.path.lexists(link):
                        issues.append(
                            f"Attached skill path was replaced (expected symlink) in {repo_key}: "
                            f"{rel_posix} ({link})"
                        )
                    else:
                        issues.append(
                            f"Missing attached skill symlink in {repo_key}: {rel_posix} ({link})"
                        )
                    continue

                actual = os.readlink(link)
                target_exists = link.exists()
            except OSError as exc:
                issues.append(
                    f"Could not inspect attached skill symlink in {repo_key}: {rel_posix} ({exc})"
                )
                continue

            if actual != expected_target:
                issues.append(
                    f"Attached skill symlink target drift in {repo_key} on {rel_posix}: "
                    f"{actual} != {expected_target}"
                )
            if not target_exists:
                issues.append(
                    f"Broken attached skill symlink in {repo_key}: {rel_posix} ({link} -> {actual})"
                )


def _check_installation_profiles(
    paths: ToolkitPaths, release_dir: Path, configured: bool, issues: list[str]
) -> dict[str, tuple[Path, Path]]:
    try:
        profiles = _enabled_profiles(paths)
        if configured and not paths.profile_registry.is_dir():
            raise RuntimeError("Configured installation profile directory is missing.")
        if profiles and not configured:
            raise RuntimeError("Enabled profiles are missing from OpenCode's configured skill sources.")
        skills = _installation_profile_skills(release_dir, profiles)
    except (OSError, ValueError, RuntimeError) as exc:
        issues.append(f"Invalid installation profiles: {redact_text(str(exc))}")
        return {}
    return {name: (paths.profile_registry / target.parent.name / name, target) for name, target in skills.items()}


def _attached_profile_target(link: Path, attachments: dict[str, Any]) -> Path | None:
    if link.parent.name != "skills" or link.parent.parent.name != ".opencode":
        return None
    rel = f".opencode/skills/{link.name}"
    check_root = link.parent.parent.parent
    key = find_attachment_key(attachments, check_root)
    rec = attachments.get(key)
    recorded = rec.get("managed_paths") if isinstance(rec, dict) else None
    meta = recorded.get(rel) if isinstance(recorded, dict) else None
    if not isinstance(meta, dict) or _validate_attached_rel_path(check_root, rel) is not None:
        return None
    target = meta.get("target")
    try:
        if isinstance(target, str) and link.is_symlink() and os.readlink(link) == target:
            return link.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    return None


def _is_managed_profile_overlap(
    sources: list[str], installed: tuple[Path, Path], attached_sources: dict[str, Path]
) -> bool:
    global_link, target = installed
    if str(global_link) not in sources:
        return False
    return all(source == str(global_link) or attached_sources.get(source) == target for source in sources)


def run_doctor(
    paths: ToolkitPaths,
    *,
    repo: Path | None = None,
    check_opencode_cli: bool = True,
) -> dict[str, Any]:
    issues: list[str] = []
    warnings: list[str] = []
    info: dict[str, Any] = {}

    # 1. Verify current symlink points to immutable release (not a mutable git checkout)
    try:
        state, release_dir = _checked_installation(paths)
    except (OSError, RuntimeError, ValueError) as exc:
        issues.append(redact_text(str(exc)))
        return {"ok": False, "issues": issues, "warnings": warnings, "info": info}
    info["release_id"] = state.get("release_id")
    if (release_dir / ".git").exists():
        issues.append("current release points into a mutable git checkout instead of an immutable release.")
    if release_dir.stat().st_mode & 0o222:
        issues.append(f"Release directory is writable (expected read-only): {release_dir}")

    # 2. Verify release SHA-256 manifest
    manifest_file = release_dir / "release-manifest.json"
    if not manifest_file.is_file():
        issues.append(f"Missing release-manifest.json in {release_dir}")
    else:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        for rel_file, expected_sha in (manifest.get("files") or {}).items():
            fp = release_dir / rel_file
            if not fp.is_file():
                issues.append(f"Missing file in release: {rel_file}")
            elif sha256_file(fp) != expected_sha:
                issues.append(f"Checksum drift in immutable release file: {rel_file}")

    # 3. Verify managed symlinks
    for rel_key, expected_target in (state.get("managed_links") or {}).items():
        link = paths.opencode_config_dir / rel_key
        if not link.is_symlink():
            issues.append(f"Managed path is not a symlink: {link}")
            continue
        actual = os.readlink(link)
        if actual != expected_target:
            issues.append(f"Managed symlink target drift on {rel_key}: {actual} != {expected_target}")
        if not link.exists():
            issues.append(f"Broken managed symlink: {link}")

    # 4. Verify rendered opencode.json permissions (0600), hash, policy schema, and no shadowing configs
    rcfg = state.get("rendered_config") or {}
    cfg_path = paths.opencode_config_dir / "opencode.json"
    profile_source = False
    global_skill_sources: list[str] = []
    if not cfg_path.is_file():
        issues.append(f"Rendered config missing: {cfg_path}")
    else:
        mode = stat.S_IMODE(cfg_path.stat().st_mode)
        if mode != 0o600:
            issues.append(f"Rendered config permissions are {oct(mode)}, expected 0o600: {cfg_path}")
        if rcfg.get("sha256") and sha256_file(cfg_path) != rcfg["sha256"]:
            issues.append(f"Rendered config drifted from state.json hash: {cfg_path}")
        try:
            rendered_obj = json.loads(cfg_path.read_text(encoding="utf-8"))
            if not isinstance(rendered_obj, dict):
                raise ValueError("expected a JSON object")
        except Exception as exc:
            issues.append(f"Rendered config is not valid JSON: {redact_text(str(exc))}")
        else:
            sources = rendered_obj.get("skills")
            if isinstance(sources, list):
                global_skill_sources = [source for source in sources if isinstance(source, str)]
                profile_source = str(paths.profile_registry) in global_skill_sources
            for perr in validate_v2_policies(rendered_obj.get("policies")):
                issues.append(f"Invalid OpenCode V2 policy in {cfg_path.name}: {perr}")

    jsonc_shadow = paths.opencode_config_dir / "opencode.jsonc"
    if jsonc_shadow.exists() or jsonc_shadow.is_symlink():
        issues.append(
            f"Sibling {jsonc_shadow} coexists with toolkit-rendered {cfg_path} and can shadow or "
            "conflict with it; migrate local settings to machine.local.jsonc and remove opencode.jsonc."
        )
    legacy_cfg = paths.opencode_config_dir / "config.json"
    if legacy_cfg.exists() or legacy_cfg.is_symlink():
        warnings.append(f"Legacy {legacy_cfg} exists in OpenCode config dir; remove if unused.")

    # 5. Verify skill isolation & duplicate skill IDs
    installation_skills = _check_installation_profiles(paths, release_dir, profile_source, issues)
    local_sources = _local_skill_sources(paths, repo, global_skill_sources, warnings)
    effective_skills = discover_effective_skills(
        paths, repo=repo, issues=issues, config_sources=tuple(
            source for source in local_sources if source != paths.profile_registry or installation_skills
        )
    )
    info["effective_skills"] = sorted(effective_skills.keys())
    info["installation_profile_skills"] = sorted(installation_skills)

    # Domain skills must be intentionally enabled or attached to the checkout.
    domain_skill_names: set[str] = set()
    profiles_dir = release_dir / "skills" / "profiles"
    if profiles_dir.is_dir():
        for prof in profiles_dir.iterdir():
            if prof.is_dir():
                for sdir in prof.iterdir():
                    if sdir.is_dir() and (sdir / "SKILL.md").is_file():
                        domain_skill_names.add(sdir.name)

    global_skills_dir = paths.opencode_config_dir / "skills"
    for name in sorted(domain_skill_names):
        link = global_skills_dir / name
        try:
            if link.is_symlink() or link.exists():
                issues.append(f"Domain-profile skill leaked into global skills dir: {name}")
        except OSError as exc:
            issues.append(f"Could not inspect skill path {link}: {redact_text(str(exc))}")

    try:
        attachments = _load_json(paths.attachments_file, {})
    except Exception as exc:
        issues.append(f"attachments.json is not valid JSON: {redact_text(str(exc))}")
        attachments = {}
    safe_attachments = {
        k: v for k, v in attachments.items() if _is_valid_attachment_key(k)
    } if isinstance(attachments, dict) else {}
    attached_sources = {}
    for key in domain_skill_names & effective_skills.keys():
        for source in effective_skills[key]:
            target = _attached_profile_target(Path(source), safe_attachments)
            if target is not None:
                attached_sources[source] = target
    dupes = sorted(
        key for key, sources in effective_skills.items() if len(sources) > 1 and not (
            key in installation_skills
            and _is_managed_profile_overlap(sources, installation_skills[key], attached_sources)
        )
    )
    if dupes:
        issues.append(f"Duplicate skill IDs discovered: {dupes}")

    for skill in sorted(domain_skill_names & effective_skills.keys()):
        for source in effective_skills[skill]:
            global_direct = global_skills_dir / skill
            installed = installation_skills.get(skill)
            if (
                Path(source) != global_direct
                and source not in attached_sources
                and (installed is None or Path(source) != installed[0])
            ):
                issues.append(f"Domain-profile skill leaked into an unmanaged skill path: {source}")

    att_key = find_attachment_key(safe_attachments, repo) if repo is not None else None
    _check_repo_attachments(attachments, issues, repo=repo, att_key=att_key)

    # 6. Optional live OpenCode CLI agent & config verification (redacted)
    if check_opencode_cli:
        env = os.environ.copy()
        env["XDG_CONFIG_HOME"] = str(paths.xdg_config_home or paths.opencode_config_dir.parent)
        proc = subprocess.run(
            ["opencode", "debug", "agents", "--standalone"],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(repo) if repo else None,
        )
        if proc.returncode != 0:
            warnings.append(
                f"opencode debug agents returned {proc.returncode}: {redact_text(proc.stderr[:240])}"
            )
        else:
            try:
                agents = json.loads(proc.stdout)
                visible = sorted(str(a.get("id")) for a in agents if not a.get("hidden"))
                info["discovered_agents"] = visible
                expected_agents = {
                    p.stem
                    for p in (release_dir / "agents").glob("*.md")
                }
                missing = sorted(expected_agents - set(visible))
                if missing:
                    issues.append(f"OpenCode did not register expected agent(s): {missing}")
            except Exception as exc:
                warnings.append(f"Could not parse opencode debug agents output: {redact_text(str(exc))}")

        cfg_proc = subprocess.run(
            ["opencode", "debug", "config", "--standalone"],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(repo) if repo else None,
        )
        if cfg_proc.returncode != 0:
            warnings.append(
                f"opencode debug config returned {cfg_proc.returncode}: {redact_text(cfg_proc.stderr[:240])}"
            )
        else:
            try:
                docs = json.loads(cfg_proc.stdout)
                loaded_docs = [
                    str(d.get("path"))
                    for d in docs
                    if d.get("type") == "document" and d.get("path")
                ]
                info["loaded_config_documents"] = loaded_docs
                expected_resolved = str(cfg_path.resolve())
                if not any(
                    Path(p).resolve() == Path(expected_resolved)
                    for p in loaded_docs
                    if Path(p).exists()
                ):
                    issues.append(
                        f"OpenCode did not load toolkit-rendered config {cfg_path} (loaded: {loaded_docs})"
                    )
            except Exception as exc:
                warnings.append(
                    f"Could not parse opencode debug config output: {redact_text(str(exc))}"
                )

    return {"ok": not issues, "issues": issues, "warnings": warnings, "info": info}
