"""Structured qualification metadata for shipped and rejected capabilities."""

from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path
from typing import Any

from .installer import ToolkitPaths, _release_path, _require_completed_install

QUALIFICATION_SCHEMA_VERSION = 1
SUPPORTED_MANIFEST_SCHEMA_VERSION = 2
QUALIFICATION_STATES = (
    "qualified",
    "experimental",
    "maintainer_exception",
    "rejected",
    "retired",
)
QUALIFICATION_KINDS = ("skill", "agent", "mcp_server")
_KIND_COLLECTIONS = (
    ("skills", "skill"),
    ("agents", "agent"),
    ("mcp_servers", "mcp_server"),
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REPO_ROOT = Path(__file__).resolve().parents[2]
_LEGACY_STATUS_COMPATIBILITY = {
    "keep": {"qualified", "experimental", "maintainer_exception"},
    "rejected": {"rejected"},
    "rejected_default": {"rejected"},
    "consolidated": {"retired"},
    "retired": {"retired"},
    "experimental": {"experimental"},
}


def _require_nonempty_string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _require_string_list(value: Any, label: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list of strings")
    if not value and not allow_empty:
        raise ValueError(f"{label} must not be empty")
    out: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{label}[{index}] must be a non-empty string")
        out.append(item)
    return out


def _require_iso_date(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ISO_DATE_RE.fullmatch(value):
        raise ValueError(f"{label} must be an ISO date (YYYY-MM-DD)")
    try:
        datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} is not a valid ISO date: {value!r}") from exc
    return value


def validate_qualification_manifest(data: Any) -> dict[str, Any]:
    """Validate structured qualification metadata and fail closed on malformed records."""
    if not isinstance(data, dict):
        raise ValueError("qualification manifest must be a JSON object")
    schema_version = data.get("schema_version")
    if schema_version != SUPPORTED_MANIFEST_SCHEMA_VERSION:
        raise ValueError(
            f"unsupported qualification manifest schema_version {schema_version!r}; "
            f"expected {SUPPORTED_MANIFEST_SCHEMA_VERSION}"
        )
    _require_iso_date(data.get("updated_at"), "updated_at")

    state_definitions = data.get("qualification_states")
    if not isinstance(state_definitions, dict):
        raise ValueError("qualification_states must be an object")
    if set(state_definitions) != set(QUALIFICATION_STATES):
        raise ValueError(
            "qualification_states must define exactly: " + ", ".join(QUALIFICATION_STATES)
        )
    for state in QUALIFICATION_STATES:
        _require_nonempty_string(state_definitions[state], f"qualification_states.{state}")

    seen_ids: set[str] = set()
    for collection, kind in _KIND_COLLECTIONS:
        entries = data.get(collection)
        if not isinstance(entries, list):
            raise ValueError(f"{collection} must be a list")
        for index, entry in enumerate(entries):
            prefix = f"{collection}[{index}]"
            if not isinstance(entry, dict):
                raise ValueError(f"{prefix} must be an object")
            entry_id = _require_nonempty_string(entry.get("id"), f"{prefix}.id")
            if entry_id in seen_ids:
                raise ValueError(f"duplicate qualification id: {entry_id!r}")
            seen_ids.add(entry_id)
            q = entry.get("qualification")
            if not isinstance(q, dict):
                raise ValueError(f"{prefix}.qualification must be an object for {entry_id!r}")

            state = q.get("state")
            if not isinstance(state, str) or state not in QUALIFICATION_STATES:
                raise ValueError(
                    f"{prefix}.qualification.state for {entry_id!r} must be one of: "
                    + ", ".join(QUALIFICATION_STATES)
                )
            qualified = q.get("qualified")
            if not isinstance(qualified, bool):
                raise ValueError(f"{prefix}.qualification.qualified for {entry_id!r} must be a boolean")
            if qualified != (state == "qualified"):
                raise ValueError(
                    f"{prefix}.qualification for {entry_id!r} has inconsistent state {state!r} "
                    f"and qualified={qualified!r}"
                )
            legacy_status = entry.get("status")
            if not isinstance(legacy_status, str) or legacy_status not in _LEGACY_STATUS_COMPATIBILITY:
                raise ValueError(
                    f"{prefix}.status for {entry_id!r} must be one of: "
                    + ", ".join(sorted(_LEGACY_STATUS_COMPATIBILITY))
                )
            if state not in _LEGACY_STATUS_COMPATIBILITY[legacy_status]:
                raise ValueError(
                    f"{prefix} for {entry_id!r} has incompatible legacy status "
                    f"{legacy_status!r} and qualification state {state!r}"
                )
            evaluated_at = _require_iso_date(
                q.get("evaluated_at"), f"{prefix}.qualification.evaluated_at"
            )
            decided_at = _require_iso_date(q.get("decided_at"), f"{prefix}.qualification.decided_at")
            if decided_at < evaluated_at:
                raise ValueError(
                    f"{prefix}.qualification for {entry_id!r} has decided_at {decided_at} "
                    f"earlier than evaluated_at {evaluated_at}"
                )
            rejected_at = entry.get("rejected_at")
            if state == "rejected":
                if rejected_at is None:
                    raise ValueError(
                        f"{prefix} for rejected {entry_id!r} must retain its rejected_at date"
                    )
                rejected_at = _require_iso_date(rejected_at, f"{prefix}.rejected_at")
                if decided_at != rejected_at:
                    raise ValueError(
                        f"{prefix}.qualification.decided_at for {entry_id!r} ({decided_at}) "
                        f"must match rejected_at ({rejected_at})"
                    )
            elif rejected_at is not None:
                raise ValueError(
                    f"{prefix} for non-rejected {entry_id!r} must not set rejected_at"
                )
            if "replaced_by" in entry:
                _require_nonempty_string(entry["replaced_by"], f"{prefix}.replaced_by")
            _require_string_list(q.get("models"), f"{prefix}.qualification.models", allow_empty=True)
            _require_string_list(q.get("evidence"), f"{prefix}.qualification.evidence")
            _require_string_list(q.get("limits"), f"{prefix}.qualification.limits")
            _require_string_list(
                q.get("reassessment_conditions"),
                f"{prefix}.qualification.reassessment_conditions",
            )
    return data


def _repo_manifest_path() -> Path:
    manifest = _REPO_ROOT / "manifests" / "skill-decisions.json"
    if not manifest.is_file():
        raise ValueError("qualification manifest manifests/skill-decisions.json was not found")
    return manifest


def resolve_manifest_path(paths: ToolkitPaths | None = None) -> tuple[Path, str | None]:
    """Resolve the active release manifest when installed, else the repository manifest."""
    if paths is None:
        return _repo_manifest_path(), None

    state_path = paths.state_file
    current_link = paths.current_link
    state_present = state_path.exists() or state_path.is_symlink()
    link_present = current_link.exists() or current_link.is_symlink()
    if not state_present and not link_present:
        return _repo_manifest_path(), None
    if not state_present:
        raise ValueError(
            "active toolkit release state is missing (state.json); run `toolkit install` "
            "or remove the broken release link"
        )
    if state_path.is_symlink() or not state_path.is_file():
        raise ValueError("active toolkit state.json is not a regular file")
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read active toolkit state: {exc}") from exc
    if not isinstance(state, dict):
        raise ValueError("active toolkit state.json must be a JSON object")
    try:
        _require_completed_install(state)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
    release_id = state.get("release_id")
    if not isinstance(release_id, str) or not release_id.strip():
        raise ValueError("active toolkit state.json is missing release_id")
    if not link_present:
        raise ValueError("active toolkit release link is missing; run `toolkit install`")
    if not current_link.is_symlink():
        raise ValueError("active toolkit release link is not a symlink")
    target = os.readlink(current_link)
    target_name = Path(target).name
    release_dir = _release_path(paths, target_name, target)
    if release_dir is None or not release_dir.is_dir():
        raise ValueError("active toolkit release link is broken or outside Toolkit's releases directory")
    if target_name != release_id:
        raise ValueError(
            f"active toolkit release directory {target_name!r} does not match state release_id {release_id!r}"
        )
    if "release_dir" in state and _release_path(paths, release_id, state["release_dir"]) != release_dir:
        raise ValueError("active toolkit release does not match state release_dir")

    release_manifest_path = release_dir / "release-manifest.json"
    if not release_manifest_path.is_file():
        raise ValueError(f"active toolkit release manifest is missing for release {release_id!r}")
    try:
        release_manifest = json.loads(release_manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read active toolkit release manifest: {exc}") from exc
    if not isinstance(release_manifest, dict) or release_manifest.get("release_id") != release_id:
        raise ValueError(
            f"active toolkit state release_id {release_id!r} does not match release-manifest.json"
        )

    manifest = release_dir / "manifests" / "skill-decisions.json"
    if not manifest.is_file():
        raise ValueError(f"qualification manifest is missing from active release {release_id!r}")
    return manifest, release_id


def load_qualification_manifest(manifest_path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"could not read qualification manifest: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"qualification manifest is not valid JSON: {exc}") from exc
    return validate_qualification_manifest(raw)


def _normalize_entry(entry: dict[str, Any], kind: str) -> dict[str, Any]:
    q = entry["qualification"]
    out: dict[str, Any] = {
        "id": entry["id"],
        "kind": kind,
        "state": q["state"],
        "qualified": q["qualified"],
        "evaluated_at": q["evaluated_at"],
        "decided_at": q["decided_at"],
        "models": list(q["models"]),
        "evidence": list(q["evidence"]),
        "limits": list(q["limits"]),
        "reassessment_conditions": list(q["reassessment_conditions"]),
    }
    for optional in ("scope", "local_path", "invocation", "replaced_by", "rationale"):
        if optional in entry:
            out[optional] = entry[optional]
    return out


def _collect_entries(
    manifest: dict[str, Any],
    *,
    state: str | None = None,
    kind: str | None = None,
) -> list[dict[str, Any]]:
    if state is not None and state not in QUALIFICATION_STATES:
        raise ValueError(
            f"unknown qualification state {state!r}; expected one of: "
            + ", ".join(QUALIFICATION_STATES)
        )
    if kind is not None and kind not in QUALIFICATION_KINDS:
        raise ValueError(
            f"unknown qualification kind {kind!r}; expected one of: "
            + ", ".join(QUALIFICATION_KINDS)
        )
    entries: list[dict[str, Any]] = []
    for collection, entry_kind in _KIND_COLLECTIONS:
        if kind is not None and entry_kind != kind:
            continue
        for entry in manifest[collection]:
            q = entry["qualification"]
            if state is not None and q["state"] != state:
                continue
            entries.append(_normalize_entry(entry, entry_kind))
    return entries


def list_qualifications(
    paths: ToolkitPaths | None = None,
    *,
    manifest_path: Path | None = None,
    state: str | None = None,
    kind: str | None = None,
) -> dict[str, Any]:
    """Return the versioned qualification listing, optionally filtered by state or kind."""
    if manifest_path is None:
        resolved_path, release_id = resolve_manifest_path(paths)
    else:
        resolved_path, release_id = manifest_path, None
    manifest = load_qualification_manifest(resolved_path)
    entries = _collect_entries(manifest, state=state, kind=kind)
    counts = {name: 0 for name in QUALIFICATION_STATES}
    for entry in entries:
        counts[entry["state"]] += 1
    return {
        "schema_version": QUALIFICATION_SCHEMA_VERSION,
        "manifest_schema_version": manifest["schema_version"],
        "updated_at": manifest["updated_at"],
        "release_id": release_id,
        "source": "manifests/skill-decisions.json",
        "states": list(QUALIFICATION_STATES),
        "state_definitions": dict(manifest["qualification_states"]),
        "filters": {"state": state, "kind": kind},
        "total": len(entries),
        "counts": counts,
        "entries": entries,
    }


def show_qualification(
    identifier: str,
    paths: ToolkitPaths | None = None,
    *,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Return one normalized qualification entry by capability ID."""
    if not isinstance(identifier, str) or not identifier.strip():
        raise ValueError("qualification id must be a non-empty string")
    if manifest_path is None:
        resolved_path, release_id = resolve_manifest_path(paths)
    else:
        resolved_path, release_id = manifest_path, None
    manifest = load_qualification_manifest(resolved_path)
    entries = _collect_entries(manifest)
    for entry in entries:
        if entry["id"] == identifier:
            return {
                "schema_version": QUALIFICATION_SCHEMA_VERSION,
                "manifest_schema_version": manifest["schema_version"],
                "release_id": release_id,
                "entry": entry,
            }
    raise ValueError(f"unknown qualification id: {identifier!r}")
