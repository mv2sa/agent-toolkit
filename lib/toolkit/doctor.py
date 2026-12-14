"""Toolkit doctor: drift detection, release integrity, skill isolation & redacted runtime checks."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

from .config_merge import redact_text, sha256_file, validate_v2_policies
from .installer import ToolkitPaths, _load_json, find_attachment_key

LEGACY_OMOS_AGENTS: frozenset[str] = frozenset(
    {"orchestrator", "fixer", "oracle", "designer", "observer", "council"}
)


def discover_effective_skills(paths: ToolkitPaths, repo: Path | None = None) -> dict[str, list[str]]:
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

    seen_dirs: set[Path] = set()
    for sroot in search_dirs:
        if not sroot.is_dir():
            continue
        r = sroot.resolve()
        if r in seen_dirs:
            continue
        seen_dirs.add(r)
        for child in sorted(sroot.iterdir()):
            if child.is_dir() and (child / "SKILL.md").is_file():
                found[child.name].append(str(child))
    return dict(found)


def run_doctor(
    paths: ToolkitPaths,
    *,
    repo: Path | None = None,
    check_opencode_cli: bool = True,
) -> dict[str, Any]:
    issues: list[str] = []
    warnings: list[str] = []
    info: dict[str, Any] = {}

    state = _load_json(paths.state_file, {})
    if not state:
        issues.append("Toolkit is not installed (missing state.json).")
        return {"ok": False, "issues": issues, "warnings": warnings, "info": info}

    release_dir = Path(state["release_dir"])
    info["release_id"] = state.get("release_id")

    # 1. Verify current symlink points to immutable release (not a mutable git checkout)
    if not paths.current_link.is_symlink():
        issues.append("Missing current release symlink.")
    else:
        resolved = paths.current_link.resolve()
        if resolved != release_dir:
            issues.append(f"current symlink points to {resolved}, expected {release_dir}")
        if (resolved / ".git").exists():
            issues.append("current release points into a mutable git checkout instead of an immutable release.")
        if resolved.is_dir() and (resolved.stat().st_mode & 0o222):
            issues.append(f"Release directory is writable (expected read-only): {resolved}")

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
    cfg_path = Path(rcfg.get("path") or (paths.opencode_config_dir / "opencode.json"))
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
        except Exception as exc:
            issues.append(f"Rendered config is not valid JSON: {redact_text(str(exc))}")
        else:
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

    # 4b. Legacy OMOS migration hygiene (plugins, configs, CLI/TUI pins)
    for omos_cfg_name in ("oh-my-opencode-slim.jsonc", "oh-my-opencode-slim.json"):
        p_omos = paths.opencode_config_dir / omos_cfg_name
        if p_omos.exists() or p_omos.is_symlink():
            warnings.append(f"Legacy OMOS config still present: {p_omos}")
    plugins_dir = paths.opencode_config_dir / "plugins"
    if plugins_dir.is_dir():
        for pf in sorted(plugins_dir.iterdir()):
            low = pf.name.lower()
            if "oh-my-opencode-slim" in low or "omos" in low:
                warnings.append(f"Legacy OMOS plugin still present: {pf}")
    for pin_name in ("cli.json", "tui.json"):
        pin_file = paths.opencode_config_dir / pin_name
        if pin_file.is_file():
            try:
                raw_pin = pin_file.read_text(encoding="utf-8", errors="replace").lower()
            except OSError:
                raw_pin = ""
            if "oh-my-opencode-slim" in raw_pin or "opencode-patches" in raw_pin:
                warnings.append(f"Legacy OMOS plugin reference still present in {pin_file}")

    # 5. Verify skill isolation & duplicate skill IDs
    effective_skills = discover_effective_skills(paths, repo=repo)
    info["effective_skills"] = sorted(effective_skills.keys())
    dupes = {k: v for k, v in effective_skills.items() if len(v) > 1}
    if dupes:
        issues.append(f"Duplicate skill IDs discovered: {sorted(dupes.keys())}")

    # Domain skills must NEVER appear globally or in unrelated repos
    domain_skill_names: set[str] = set()
    profiles_dir = release_dir / "skills" / "profiles"
    if profiles_dir.is_dir():
        for prof in profiles_dir.iterdir():
            if prof.is_dir():
                for sdir in prof.iterdir():
                    if sdir.is_dir() and (sdir / "SKILL.md").is_file():
                        domain_skill_names.add(sdir.name)

    global_skills_dir = paths.opencode_config_dir / "skills"
    if global_skills_dir.is_dir():
        for child in global_skills_dir.iterdir():
            if child.name in domain_skill_names:
                issues.append(f"Domain-profile skill leaked into global skills dir: {child.name}")

    attachments = _load_json(paths.attachments_file, {})
    if repo is not None:
        att_key = find_attachment_key(attachments, repo)
        attached_profiles = set((attachments.get(att_key) or {}).get("profiles") or []) if att_key else set()
        allowed_domain: set[str] = set()
        for prof in attached_profiles:
            pdir = profiles_dir / prof
            if pdir.is_dir():
                allowed_domain.update(p.name for p in pdir.iterdir() if p.is_dir())
        leaked = (set(effective_skills.keys()) & domain_skill_names) - allowed_domain
        if leaked:
            issues.append(f"Domain skill(s) leaked into repo {repo}: {sorted(leaked)}")

    # 6. Optional live OpenCode CLI agent & config verification (redacted)
    if check_opencode_cli:
        env = os.environ.copy()
        env["XDG_CONFIG_HOME"] = str(paths.opencode_config_dir.parent)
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
                leftover_omos = sorted(LEGACY_OMOS_AGENTS & set(visible))
                if leftover_omos:
                    warnings.append(
                        f"Legacy OMOS agent(s) still active: {', '.join(leftover_omos)}"
                    )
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
