"""Strictly read-only PR model & review provenance collector, validator, renderer & private ledger.

Never opens opencode.db read-write, never runs PRAGMA wal_checkpoint, and never selects
credentials, user prompts, assistant text, tool arguments, or raw provider error bodies.
Public PR outputs exclude session IDs, local filesystem paths, secrets, and exact spend;
optional exact token/cost metrics are written only to a private 0600 local JSONL ledger.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import sqlite3
import subprocess
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any

from .config_merge import deep_merge, load_jsonc
from .installer import ToolkitPaths, _config_write_lock
from . import __version__ as TOOLKIT_VERSION
from .provenance_adapters import (
    EXTERNAL_TELEMETRY_ADAPTERS,
    EXTERNAL_UUID_RE,
    LEGACY_SESSION_ID_RE,
    PATH_RE,
    SECRET_RE,
    SESSION_ID_RE,
    T3CODE_SUBAGENT_SEARCH_RE,
    AntigravityTranscriptAdapter,
    CodexRolloutAdapter,
    ExternalTelemetryAdapter,
    _check_spec_privacy as _check_cli_spec_privacy,
    collect_external_telemetry,
    merge_collected_telemetry,
    parse_external_session_spec,
)
from .telemetry import default_opencode_db

PROVENANCE_SCHEMA_VERSION = 1
PROV_MAX_BYTES = 32768
PROV_MAX_REVISIONS = 50
PROVENANCE_CONTEXT_MARKER = "pr-provenance-context:v1"
PROVENANCE_CONTEXT_MAX_BYTES = 16384

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
CONTEXT_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+/-]{0,79}$")
CONTEXT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
CONTEXT_RUNTIME_NAMES = frozenset({"opencode", "codex", "antigravity"})
PROVIDER_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}$")
EFFORT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")
HEADING_LINE_RE = re.compile(r"^#{2,6}[ \t]+[^\r\n]{0,120}\bprovenance\b", re.IGNORECASE)

AUTHORSHIP_MODES = frozenset({"ai_assisted", "manual_only", "unknown"})
TELEMETRY_STATUSES = frozenset({"auto_collected", "partial", "manual_declared", "missing"})
MISSING_REASONS = frozenset(
    {"no_local_db", "external_client", "multi_machine", "pre_tooling_session", "telemetry_unavailable"}
)
CHANGE_KINDS = frozenset({"initial", "fix_round", "feature_update", "base_sync", "docs_only", "manual_edit"})
DEV_ROLES = frozenset(
    {
        "primary_author",
        "fix_round",
        "architect_escalation",
        "recon_explorer",
        "visual_artist",
        "test_author",
        "docs_author",
        "human_manual",
        "other",
    }
)
ACTOR_TYPES = frozenset({"ai", "human", "hybrid", "unknown"})
ATTEMPT_OUTCOMES = frozenset({"succeeded", "failed", "aborted", "unknown"})
FAILURE_CATEGORIES = frozenset(
    {
        "quota",
        "rate-limit",
        "http-429",
        "auth",
        "model-route",
        "model-not-found",
        "context-limit",
        "timeout",
        "provider-timeout",
        "transport",
        "provider-internal",
        "invalid-request",
        "invalid-output",
        "unsupported-operation",
        "content-filter",
        "malformed-output",
        "aborted",
        "unknown",
    }
)
REVIEW_MODES = frozenset(
    {
        "none",
        "self_review",
        "independent_subagent",
        "independent_fresh_session",
        "independent_human_local",
        "mixed",
        "unknown",
    }
)
MANUAL_REVIEW_MODES = frozenset({"none", "self_review", "independent_human_local", "unknown"})
REVIEW_STRATEGIES = frozenset(
    {
        "none",
        "single_pass_code",
        "single_pass_security",
        "dual_code_and_security",
        "bounded_2pass",
        "sibling_sweep",
        "custom",
        "unknown",
    }
)
REVIEW_ROLES = frozenset({"code_reviewer", "security_reviewer", "self_review", "architect", "human", "other"})
INDEPENDENCE_VALUES = frozenset(
    {"independent_subagent", "independent_fresh_session", "self_same_session", "independent_human", "unknown"}
)
REVIEW_SCOPES = frozenset({"full_diff", "delta_only", "trust_boundary", "targeted_files", "unknown"})
COVERAGE_VALUES = frozenset({"LGTM", "COMPLETE", "INCOMPLETE", "unconfirmed", "skipped"})

_ERROR_TYPE_TO_CATEGORY: dict[str, str] = {
    "provider.quota": "quota",
    "provider.free-limit": "quota",
    "provider.budget-limit": "quota",
    "provider.model-budget-limit": "quota",
    "provider.go-limit": "quota",
    "provider.chatgpt-limit": "quota",
    "provider.chatgpt-workspace-limit": "quota",
    "provider.rate-limit": "rate-limit",
    "provider.auth": "auth",
    "provider.no-route": "model-route",
    "provider.transport": "transport",
    "provider.internal": "provider-internal",
    "provider.timeout": "provider-timeout",
    "provider.invalid-request": "invalid-request",
    "provider.invalid-output": "invalid-output",
    "provider.unsupported-operation": "unsupported-operation",
    "provider.content-filter": "content-filter",
    "aborted": "aborted",
}

_AGENT_TO_DEV_ROLE: dict[str, str] = {
    "build": "primary_author",
    "plan": "primary_author",
    "architect": "architect_escalation",
    "explorer": "recon_explorer",
    "artist": "visual_artist",
}

_REVIEW_AGENT_TO_ROLE: dict[str, str] = {
    "reviewer": "code_reviewer",
    "security-reviewer": "security_reviewer",
}


def round_coarse_1k(value: int | None) -> int | None:
    """Round a non-negative token count to a coarse 1,000-token multiple (0 stays 0, >0 >= 1000)."""
    if value is None:
        return None
    n = int(value)
    if n <= 0:
        return 0
    return max(1000, ((n + 500) // 1000) * 1000)


def make_coarse_tokens(totals: dict[str, int] | None) -> dict[str, Any] | None:
    if not totals:
        return None
    return {
        "granularity": "1k",
        "input": round_coarse_1k(totals.get("input", 0)),
        "cache_read": round_coarse_1k(totals.get("cache_read", 0)),
        "cache_write": round_coarse_1k(totals.get("cache_write", 0)),
        "output": round_coarse_1k(totals.get("output", 0)),
        "reasoning": round_coarse_1k(totals.get("reasoning", 0)),
    }


def parse_model_ref(raw: str | dict[str, Any] | None) -> dict[str, str] | None:
    """Parse 'provider/model#effort' or OpenCode model object into a validated ModelRef."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        prov = str(raw.get("providerID") or raw.get("provider") or "").strip()
        mid = str(raw.get("id") or raw.get("modelID") or raw.get("model") or "").strip()
        eff = str(raw.get("variant") or raw.get("effort") or "").strip()
        if "/" in mid and not prov:
            prov, mid = mid.split("/", 1)
        if "#" in mid and not eff:
            mid, eff = mid.split("#", 1)
    else:
        s = str(raw).strip()
        if not s:
            return None
        if "/" in s:
            prov, rest = s.split("/", 1)
        else:
            prov, rest = "unknown", s
        if "#" in rest:
            mid, eff = rest.split("#", 1)
        else:
            mid, eff = rest, "unknown"
    prov = prov.lower() if prov else "unknown"
    eff = eff.lower() if eff else "unknown"
    mid = mid or "unknown"
    if not PROVIDER_RE.fullmatch(prov):
        prov = "unknown"
    if not MODEL_RE.fullmatch(mid):
        mid = "unknown"
    if not EFFORT_RE.fullmatch(eff):
        eff = "unknown"
    return {"provider": prov, "model": mid, "effort": eff}


def format_model_ref(ref: dict[str, str] | None) -> str:
    if not ref:
        return "unknown"
    base = f"{ref['provider']}/{ref['model']}"
    if ref.get("effort") and ref["effort"] != "unknown":
        return f"{base}#{ref['effort']}"
    return base


_INDEPENDENT_REVIEW_KINDS = frozenset({"independent_subagent", "independent_fresh_session", "independent_human"})
_UPSTREAM_REVIEW_LABELS: dict[str, str] = {
    "code_reviewer": "code",
    "security_reviewer": "security",
    "architect": "architect",
    "self_review": "self-review",
    "human": "human",
    "other": "review",
}


def _parse_strict_model_ref(raw: str, *, label: str) -> dict[str, str]:
    """Strictly parse 'provider/model[#effort]' for explicit CLI declarations (fail closed)."""
    s = str(raw or "").strip()
    if not s:
        raise ValueError(f"{label} model reference must be non-empty")
    _check_cli_spec_privacy(s, label)
    if "/" not in s:
        raise ValueError(f"{label} must use provider/model[#effort], got {raw!r}")
    prov_raw, rest = s.split("/", 1)
    if "#" in rest:
        mid_raw, eff_raw = rest.split("#", 1)
        if not eff_raw.strip():
            raise ValueError(f"{label} has empty effort after '#': {raw!r}")
        eff = eff_raw.strip().lower()
    else:
        mid_raw = rest
        eff = "unknown"
    prov = prov_raw.strip().lower()
    mid = mid_raw.strip()
    if not PROVIDER_RE.fullmatch(prov):
        raise ValueError(f"{label} has invalid provider {prov_raw!r}")
    if not MODEL_RE.fullmatch(mid):
        raise ValueError(f"{label} has invalid model {mid_raw!r}")
    if not EFFORT_RE.fullmatch(eff):
        raise ValueError(f"{label} has invalid effort {eff!r}")
    _check_cli_spec_privacy(f"{prov}/{mid}#{eff}", label)
    return {"provider": prov, "model": mid, "effort": eff}


def parse_dev_declaration(spec: str, *, default_role: str) -> tuple[str, str, dict[str, str] | None]:
    """Parse --dev '[role=]provider/model[#effort]|human' into (role, actor_type, model_ref)."""
    raw = str(spec or "").strip()
    if not raw:
        raise ValueError("--dev declaration must be non-empty")
    _check_cli_spec_privacy(raw, "--dev")
    if "=" in raw:
        role_raw, target_raw = raw.split("=", 1)
        role = role_raw.strip()
        target = target_raw.strip()
        if not _in_enum(role, DEV_ROLES):
            raise ValueError(f"Unsupported --dev role {role!r}; allowed: {', '.join(sorted(DEV_ROLES))}")
    else:
        role = default_role
        target = raw
    if target.lower() == "human":
        return role, "human", None
    mref = _parse_strict_model_ref(target, label=f"--dev ({role})")
    return role, "ai", mref


def _build_declared_dev_entries(specs: list[str], *, default_role: str) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], list[dict[str, str]]] = {}
    order: list[tuple[str, str]] = []
    for spec in specs:
        role, actor_type, mref = parse_dev_declaration(spec, default_role=default_role)
        key = (role, actor_type)
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        if mref is not None:
            grouped[key].append(mref)

    if len(order) > 20:
        raise ValueError("At most 20 development role entries are allowed")

    entries: list[dict[str, Any]] = []
    for role, actor_type in order:
        if actor_type == "human":
            entries.append(
                {
                    "role": role,
                    "actor_type": "human",
                    "configured": None,
                    "attempts": [],
                    "succeeded": [],
                }
            )
            continue
        models = grouped[(role, actor_type)]
        if len(models) > 20:
            raise ValueError(f"At most 20 attempts are allowed for --dev role {role!r}")
        attempts = [{**m, "outcome": "succeeded", "failure_category": None} for m in models]
        succeeded: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()
        for m in models:
            mk = (m["provider"], m["model"], m["effort"])
            if mk not in seen:
                seen.add(mk)
                succeeded.append(m)
        if len(succeeded) > 10:
            raise ValueError(f"At most 10 distinct succeeded models are allowed for --dev role {role!r}")
        entries.append(
            {
                "role": role,
                "actor_type": "ai",
                "configured": None,
                "attempts": attempts,
                "succeeded": succeeded,
            }
        )
    return entries


def parse_review_pass_declaration(
    spec: str,
    *,
    pass_num: int,
    default_scope: str,
    default_coverage: str,
    head_sha: str,
    blocking_findings: int | None,
) -> dict[str, Any]:
    """Parse --review-pass 'role[:independence[:scope[:coverage]]]=provider/model[#effort]|human|none'."""
    raw = str(spec or "").strip()
    _check_cli_spec_privacy(raw, "--review-pass")
    if not raw or "=" not in raw:
        raise ValueError(
            f"--review-pass must use 'role[:independence[:scope[:coverage]]]=provider/model[#effort]|human|none', got {spec!r}"
        )
    meta_raw, target_raw = raw.split("=", 1)
    parts = [p.strip() for p in meta_raw.split(":")]
    if not (1 <= len(parts) <= 4) or not parts[0]:
        raise ValueError(f"--review-pass header must have 1 to 4 colon-separated fields, got {meta_raw!r}")

    role = parts[0]
    if not _in_enum(role, REVIEW_ROLES):
        raise ValueError(f"Unsupported --review-pass role {role!r}; allowed: {', '.join(sorted(REVIEW_ROLES))}")

    target = target_raw.strip()
    target_lower = target.lower()
    if not target:
        raise ValueError(f"--review-pass target after '=' must be non-empty in {spec!r}")

    if len(parts) >= 2 and parts[1]:
        indep = parts[1]
    elif role == "self_review":
        indep = "self_same_session"
    elif role == "human" or target_lower == "human":
        indep = "independent_human"
    else:
        indep = "independent_subagent"
    if not _in_enum(indep, INDEPENDENCE_VALUES):
        raise ValueError(
            f"Unsupported --review-pass independence {indep!r}; allowed: {', '.join(sorted(INDEPENDENCE_VALUES))}"
        )
    if role == "human" and indep != "independent_human":
        raise ValueError("--review-pass with role 'human' requires independence 'independent_human'")
    if role == "self_review" and indep != "self_same_session":
        raise ValueError("--review-pass with role 'self_review' requires independence 'self_same_session'")

    if len(parts) >= 3 and parts[2]:
        scope = parts[2]
    elif role == "security_reviewer" and default_scope == "full_diff":
        scope = "trust_boundary"
    else:
        scope = default_scope
    if not _in_enum(scope, REVIEW_SCOPES):
        raise ValueError(f"Unsupported --review-pass scope {scope!r}; allowed: {', '.join(sorted(REVIEW_SCOPES))}")

    coverage = parts[3] if (len(parts) >= 4 and parts[3]) else default_coverage
    if not _in_enum(coverage, COVERAGE_VALUES):
        raise ValueError(
            f"Unsupported --review-pass coverage {coverage!r}; allowed: {', '.join(sorted(COVERAGE_VALUES))}"
        )

    if target_lower == "human":
        if indep != "independent_human":
            raise ValueError("--review-pass '=human' requires independence 'independent_human'")
        attempts: list[dict[str, Any]] = []
        succeeded: dict[str, str] | None = None
    elif target_lower == "none":
        if indep == "independent_human":
            raise ValueError("--review-pass with independence 'independent_human' must use '=human', not '=none'")
        attempts = []
        succeeded = None
    else:
        if indep == "independent_human":
            raise ValueError("--review-pass with independence 'independent_human' cannot specify an AI model; use '=human'")
        mref = _parse_strict_model_ref(target, label=f"--review-pass ({role})")
        attempts = [{**mref, "outcome": "succeeded", "failure_category": None}]
        succeeded = mref

    return {
        "pass": pass_num,
        "role": role,
        "independence": indep,
        "scope": scope,
        "head_sha": head_sha,
        "configured": None,
        "attempts": attempts,
        "succeeded": succeeded,
        "coverage": coverage,
        "blocking_findings": blocking_findings,
    }


def canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_digest12(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()[:12]


def strip_fenced_code_blocks(text: str) -> str:
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    kept: list[str] = []
    fence_char = ""
    fence_len = 0
    for line in lines:
        if not fence_char:
            m = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
            if m:
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                continue
            if re.match(r"^ {0,3}>", line):
                continue
            kept.append(line)
        else:
            if re.match(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$", line):
                fence_char = ""
                fence_len = 0
    return "\n".join(kept)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _in_enum(v: Any, allowed: frozenset[str]) -> bool:
    return isinstance(v, str) and v in allowed


def _is_valid_iso_utc(ts: Any) -> bool:
    if not isinstance(ts, str) or not ISO_UTC_RE.fullmatch(ts):
        return False
    try:
        dt = datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return False
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") == ts


def _parse_iso_utc_ms(ts: str) -> int:
    if not _is_valid_iso_utc(ts):
        raise ValueError(f"Expected valid ISO-8601 UTC timestamp (YYYY-MM-DDTHH:MM:SSZ), got {ts!r}")
    dt = datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    return int(dt.timestamp() * 1000)


def _check_exact_keys(obj: Any, required: tuple[str, ...], label: str, errors: list[str]) -> bool:
    if not isinstance(obj, dict):
        errors.append(f"{label} must be a JSON object")
        return False
    req_set = set(required)
    missing = [k for k in required if k not in obj]
    extra = [k for k in obj if k not in req_set]
    if missing:
        errors.append(f"{label} missing keys: {', '.join(missing)}")
    if extra:
        errors.append(f"{label} has unknown keys")
    return not missing and not extra


def _validate_model_ref(ref: Any, label: str, errors: list[str]) -> bool:
    if not _check_exact_keys(ref, ("provider", "model", "effort"), label, errors):
        return False
    ok = True
    if not isinstance(ref["provider"], str) or not PROVIDER_RE.fullmatch(ref["provider"]):
        errors.append(f"{label}.provider invalid")
        ok = False
    if not isinstance(ref["model"], str) or not MODEL_RE.fullmatch(ref["model"]):
        errors.append(f"{label}.model invalid")
        ok = False
    if not isinstance(ref["effort"], str) or not EFFORT_RE.fullmatch(ref["effort"]):
        errors.append(f"{label}.effort invalid")
        ok = False
    return ok


def _validate_attempt_ref(att: Any, label: str, errors: list[str]) -> bool:
    if not _check_exact_keys(att, ("provider", "model", "effort", "outcome", "failure_category"), label, errors):
        return False
    ok = True
    if not isinstance(att["provider"], str) or not PROVIDER_RE.fullmatch(att["provider"]):
        errors.append(f"{label}.provider invalid")
        ok = False
    if not isinstance(att["model"], str) or not MODEL_RE.fullmatch(att["model"]):
        errors.append(f"{label}.model invalid")
        ok = False
    if not isinstance(att["effort"], str) or not EFFORT_RE.fullmatch(att["effort"]):
        errors.append(f"{label}.effort invalid")
        ok = False
    if not isinstance(att["outcome"], str) or att["outcome"] not in ATTEMPT_OUTCOMES:
        errors.append(f"{label}.outcome invalid")
        ok = False
    if att["outcome"] == "succeeded":
        if att["failure_category"] is not None:
            errors.append(f"{label}.failure_category must be null when outcome is succeeded")
            ok = False
    elif att["failure_category"] is not None and (
        not isinstance(att["failure_category"], str) or att["failure_category"] not in FAILURE_CATEGORIES
    ):
        errors.append(f"{label}.failure_category invalid")
        ok = False
    return ok


def _validate_coarse_tokens(tok: Any, label: str, errors: list[str]) -> bool:
    if tok is None:
        return True
    if not _check_exact_keys(tok, ("granularity", "input", "cache_read", "cache_write", "output", "reasoning"), label, errors):
        return False
    ok = True
    if tok["granularity"] != "1k":
        errors.append(f'{label}.granularity must be "1k"')
        ok = False
    for field in ("input", "cache_read", "cache_write", "output", "reasoning"):
        v = tok[field]
        if v is None:
            continue
        if not _is_int(v) or v < 0 or v % 1000 != 0:
            errors.append(f"{label}.{field} must be null or a non-negative multiple of 1000")
            ok = False
    return ok


def _matches_succeeded_attempt(ref: dict[str, str], attempts: list[dict[str, Any]]) -> bool:
    if ref["provider"] == "unknown" and ref["model"] == "unknown":
        return True
    return any(
        isinstance(a, dict)
        and a.get("outcome") == "succeeded"
        and a.get("provider") == ref["provider"]
        and a.get("model") == ref["model"]
        and a.get("effort") == ref["effort"]
        for a in attempts
    )


def _extract_blocks_and_visible(unfenced: str) -> tuple[list[str], list[str], str, bool, bool]:
    """Extract both versioned blocks while skipping inline code spans (zero ReDoS)."""
    blocks: list[str] = []
    context_blocks: list[str] = []
    visible_parts: list[str] = []
    unterminated = False
    context_unterminated = False
    idx = 0
    n = len(unfenced)
    while idx < n:
        open_idx = unfenced.find("<!--", idx)
        tick_idx = unfenced.find("`", idx)
        if tick_idx >= 0 and (open_idx < 0 or tick_idx < open_idx):
            end_ticks = tick_idx
            while end_ticks < n and unfenced[end_ticks] == "`":
                end_ticks += 1
            delim = unfenced[tick_idx:end_ticks]
            close_tick = unfenced.find(delim, end_ticks)
            if close_tick >= 0:
                visible_parts.append(unfenced[idx : close_tick + len(delim)])
                idx = close_tick + len(delim)
                continue
            visible_parts.append(unfenced[idx:end_ticks])
            idx = end_ticks
            continue
        if open_idx < 0:
            visible_parts.append(unfenced[idx:])
            break
        visible_parts.append(unfenced[idx:open_idx])
        close_idx = unfenced.find("-->", open_idx + 4)
        if close_idx < 0:
            tail = unfenced[open_idx + 4 :]
            if re.match(r"^\s*pr-provenance:v1(?:\s|$)", tail):
                unterminated = True
            if re.match(rf"^\s*{re.escape(PROVENANCE_CONTEXT_MARKER)}(?:\s|$)", tail):
                context_unterminated = True
            if not context_unterminated:
                visible_parts.append(unfenced[open_idx:])
            break
        inner = unfenced[open_idx + 4 : close_idx]
        m = re.match(r"^\s*pr-provenance:v1\s+([\s\S]*)$", inner)
        if m:
            blocks.append(m.group(1))
        context_match = re.match(
            rf"^\s*{re.escape(PROVENANCE_CONTEXT_MARKER)}\s+([\s\S]*)$", inner
        )
        if context_match:
            context_blocks.append(context_match.group(1))
        idx = close_idx + 3
    return blocks, context_blocks, " ".join(visible_parts), unterminated, context_unterminated


def _scan_decoded_privacy(value: Any, errors: list[str]) -> None:
    """Recursively scan decoded JSON keys and string values so JSON escapes cannot bypass privacy guards."""
    stack: list[Any] = [value]
    found_secret = False
    found_path = False
    found_sid = False
    while stack:
        cur = stack.pop()
        if isinstance(cur, str):
            if not found_secret and SECRET_RE.search(cur):
                found_secret = True
            if not found_path and PATH_RE.search(cur):
                found_path = True
            if not found_sid and SESSION_ID_RE.search(cur):
                found_sid = True
        elif isinstance(cur, list):
            stack.extend(cur)
        elif isinstance(cur, dict):
            for k, v in cur.items():
                stack.append(k)
                stack.append(v)
    if found_secret:
        errors.append("pr-provenance:v1 payload contains secret-like token")
    if found_path:
        errors.append("pr-provenance:v1 payload contains local filesystem path")
    if found_sid:
        errors.append("pr-provenance:v1 payload contains raw session/message ID")


def _context_has_privacy_leak(value: Any) -> bool:
    """Scan context keys and values without recursing into attacker-controlled structures."""
    stack: list[Any] = [value]
    visited: set[int] = set()
    while stack:
        cur = stack.pop()
        if isinstance(cur, str):
            if SECRET_RE.search(cur) or PATH_RE.search(cur) or SESSION_ID_RE.search(cur):
                return True
        elif isinstance(cur, (list, dict)):
            identity = id(cur)
            if identity in visited:
                continue
            visited.add(identity)
            if isinstance(cur, list):
                stack.extend(cur)
            else:
                for key, item in cur.items():
                    stack.append(key)
                    stack.append(item)
    return False


def validate_provenance_context(
    payload: Any,
    *,
    expected_head_sha: str | None = None,
    expected_recorded_at: str | None = None,
    expected_revision_records: dict[str, str] | None = None,
) -> list[str]:
    """Validate the optional context extension independently of the strict v1 core."""
    errors: list[str] = []
    if _context_has_privacy_leak(payload):
        return ["context contains secret-like data, a local path, or a raw session/message ID"]
    if not _check_exact_keys(payload, ("schema_version", "trust", "current", "revisions"), "context", errors):
        return errors
    if not _is_int(payload["schema_version"]) or payload["schema_version"] != 1:
        errors.append("context.schema_version must be 1")
    if payload["trust"] != "author_claimed":
        errors.append('context.trust must be "author_claimed"')

    def validate_snapshot(snapshot: Any, label: str) -> None:
        if not _check_exact_keys(
            snapshot,
            ("head_sha", "recorded_at", "toolkit", "runtimes", "specialists", "skills", "policies"),
            label,
            errors,
        ):
            return
        head = snapshot["head_sha"]
        recorded_at = snapshot["recorded_at"]
        if not isinstance(head, str) or not SHA_RE.fullmatch(head):
            errors.append(f"{label}.head_sha must be a 40-character lowercase SHA")
        if not _is_valid_iso_utc(recorded_at):
            errors.append(f"{label}.recorded_at must be an ISO-8601 UTC timestamp")

        toolkit = snapshot["toolkit"]
        if _check_exact_keys(toolkit, ("version", "commit_sha"), f"{label}.toolkit", errors):
            if not isinstance(toolkit["version"], str) or not CONTEXT_VERSION_RE.fullmatch(toolkit["version"]):
                errors.append(f"{label}.toolkit.version is invalid")
            commit_sha = toolkit["commit_sha"]
            if commit_sha is not None and (not isinstance(commit_sha, str) or not SHA_RE.fullmatch(commit_sha)):
                errors.append(f"{label}.toolkit.commit_sha must be null or a 40-character lowercase SHA")

        runtimes = snapshot["runtimes"]
        if runtimes is not None:
            if not isinstance(runtimes, list) or len(runtimes) > 16:
                errors.append(f"{label}.runtimes must be null or an array of at most 16 entries")
            else:
                seen_runtime_names: set[str] = set()
                for idx, runtime in enumerate(runtimes):
                    item_label = f"{label}.runtimes[{idx}]"
                    if not _check_exact_keys(runtime, ("name", "version"), item_label, errors):
                        continue
                    runtime_name = runtime["name"]
                    if not isinstance(runtime_name, str):
                        errors.append(f"{item_label}.name is invalid")
                    elif runtime_name not in CONTEXT_RUNTIME_NAMES:
                        errors.append(f"{item_label}.name is unsupported")
                    version = runtime["version"]
                    if version is not None and (
                        not isinstance(version, str) or not CONTEXT_VERSION_RE.fullmatch(version)
                    ):
                        errors.append(f"{item_label}.version is invalid")
                    if isinstance(runtime_name, str) and runtime_name in seen_runtime_names:
                        errors.append(f"{item_label}.name is duplicated")
                    elif isinstance(runtime_name, str) and runtime_name in CONTEXT_RUNTIME_NAMES:
                        seen_runtime_names.add(runtime_name)

        for field, cap in (("specialists", 64), ("skills", 128), ("policies", 32)):
            entries = snapshot[field]
            if entries is None:
                continue
            if not isinstance(entries, list) or len(entries) > cap:
                errors.append(f"{label}.{field} must be null or an array of at most {cap} entries")
                continue
            seen_ids: set[str] = set()
            for idx, entry in enumerate(entries):
                item_label = f"{label}.{field}[{idx}]"
                if not _check_exact_keys(entry, ("id", "version"), item_label, errors):
                    continue
                item_id, version = entry["id"], entry["version"]
                if not isinstance(item_id, str) or not CONTEXT_ID_RE.fullmatch(item_id):
                    errors.append(f"{item_label}.id is invalid")
                elif item_id in seen_ids:
                    errors.append(f"{item_label}.id is duplicated")
                else:
                    seen_ids.add(item_id)
                if not isinstance(version, str) or not CONTEXT_VERSION_RE.fullmatch(version):
                    errors.append(f"{item_label}.version is invalid")

    current = payload["current"]
    validate_snapshot(current, "context.current")
    current_head = current.get("head_sha") if isinstance(current, dict) else None
    current_recorded_at = current.get("recorded_at") if isinstance(current, dict) else None
    if expected_head_sha and current_head != expected_head_sha:
        errors.append("context.current.head_sha does not match the PR head")
    if expected_recorded_at and current_recorded_at != expected_recorded_at:
        errors.append("context.current.recorded_at does not match pr-provenance:v1")

    revisions = payload["revisions"]
    if not isinstance(revisions, list) or len(revisions) > 64:
        errors.append("context.revisions must be an array of at most 64 entries")
    else:
        seen_revisions: set[tuple[str, str]] = set()
        seen_heads: set[str] = set()
        for idx, revision in enumerate(revisions):
            validate_snapshot(revision, f"context.revisions[{idx}]")
            if not isinstance(revision, dict):
                continue
            revision_head = revision.get("head_sha")
            revision_recorded_at = revision.get("recorded_at")
            if isinstance(revision_head, str) and isinstance(revision_recorded_at, str):
                identity = (revision_head, revision_recorded_at)
                if identity in seen_revisions:
                    errors.append(f"context.revisions[{idx}] duplicates an earlier snapshot")
                seen_revisions.add(identity)
            if isinstance(revision_head, str):
                if revision_head in seen_heads:
                    errors.append(f"context.revisions[{idx}].head_sha is duplicated")
                seen_heads.add(revision_head)
            if revision_head == current_head and revision_recorded_at == current_recorded_at:
                errors.append(f"context.revisions[{idx}] duplicates the current snapshot")
            if expected_revision_records is not None and isinstance(revision_head, str):
                expected_at = expected_revision_records.get(revision_head)
                if expected_at is None:
                    errors.append(f"context.revisions[{idx}] is not present in pr-provenance:v1 revisions")
                elif revision_recorded_at != expected_at:
                    errors.append(f"context.revisions[{idx}].recorded_at does not match pr-provenance:v1")
    return errors


def extract_provenance_payload(body: str) -> dict[str, Any] | None:
    """Return parsed pr-provenance:v1 payload from an un-fenced block, or None if absent/invalid."""
    unfenced = strip_fenced_code_blocks(body)
    blocks, _, _, unterminated, _ = _extract_blocks_and_visible(unfenced)
    if unterminated or len(blocks) != 1:
        return None
    raw_inner = blocks[0]
    if len(raw_inner.encode("utf-8")) > PROV_MAX_BYTES:
        return None
    try:
        data = json.loads(raw_inner.strip())
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def validate_pr_provenance_body(
    body: str,
    *,
    expected_head_sha: str | None = None,
    expected_base_ref: str | None = None,
    expected_merge_base_sha: str | None = None,
) -> dict[str, Any]:
    """Validate strict v1 core and optional context independently of one another."""
    errors: list[str] = []
    unfenced = strip_fenced_code_blocks(body)
    blocks, context_blocks, visible, unterminated, context_unterminated = _extract_blocks_and_visible(unfenced)
    if unterminated:
        return {
            "ok": False,
            "present": True,
            "errors": ["unterminated <!-- pr-provenance:v1 comment (missing closing -->)"],
            "digest": None,
            "payload": None,
        }
    if not blocks:
        return {
            "ok": False,
            "present": False,
            "errors": ["missing <!-- pr-provenance:v1 ... --> block"],
            "digest": None,
            "payload": None,
        }
    if len(blocks) > 1:
        return {
            "ok": False,
            "present": True,
            "errors": ["multiple un-fenced pr-provenance:v1 blocks found"],
            "digest": None,
            "payload": None,
        }
    raw_inner = blocks[0]
    if len(raw_inner.encode("utf-8")) > PROV_MAX_BYTES:
        return {
            "ok": False,
            "present": True,
            "errors": [f"pr-provenance:v1 payload exceeds {PROV_MAX_BYTES} bytes"],
            "digest": None,
            "payload": None,
        }
    raw_json = raw_inner.strip()
    if SECRET_RE.search(raw_json):
        return {
            "ok": False,
            "present": True,
            "errors": ["pr-provenance:v1 payload contains secret-like token"],
            "digest": None,
            "payload": None,
        }
    if PATH_RE.search(raw_json):
        return {
            "ok": False,
            "present": True,
            "errors": ["pr-provenance:v1 payload contains local filesystem path"],
            "digest": None,
            "payload": None,
        }
    if SESSION_ID_RE.search(raw_json):
        return {
            "ok": False,
            "present": True,
            "errors": ["pr-provenance:v1 payload contains raw session/message ID"],
            "digest": None,
            "payload": None,
        }

    try:
        payload = json.loads(raw_json)
    except Exception as exc:
        return {
            "ok": False,
            "present": True,
            "errors": [f"invalid JSON in pr-provenance:v1: {exc}"],
            "digest": None,
            "payload": None,
        }

    decoded_privacy_errors: list[str] = []
    _scan_decoded_privacy(payload, decoded_privacy_errors)
    if decoded_privacy_errors:
        return {
            "ok": False,
            "present": True,
            "errors": decoded_privacy_errors,
            "digest": None,
            "payload": None,
        }

    if not _check_exact_keys(
        payload,
        ("schema_version", "trust", "authorship_mode", "telemetry_status", "missing_reason", "current", "revisions"),
        "provenance",
        errors,
    ):
        return {"ok": False, "present": True, "errors": errors, "digest": None, "payload": None}

    if not _is_int(payload["schema_version"]) or payload["schema_version"] != PROVENANCE_SCHEMA_VERSION:
        errors.append("schema_version must be 1")
    if payload["trust"] != "author_claimed":
        errors.append('trust must be "author_claimed"')
    if not _in_enum(payload["authorship_mode"], AUTHORSHIP_MODES):
        errors.append("authorship_mode invalid")
    if not _in_enum(payload["telemetry_status"], TELEMETRY_STATUSES):
        errors.append("telemetry_status invalid")

    if isinstance(payload["telemetry_status"], str) and payload["telemetry_status"] in ("missing", "partial"):
        if not _in_enum(payload["missing_reason"], MISSING_REASONS):
            errors.append("missing_reason must be a valid enum when telemetry_status is missing or partial")
    elif payload["missing_reason"] is not None:
        errors.append("missing_reason must be null unless telemetry_status is missing or partial")

    cur = payload["current"]
    if _check_exact_keys(
        cur,
        (
            "head_sha",
            "base_ref",
            "merge_base_sha",
            "observed_base_sha",
            "change_kind",
            "recorded_at",
            "development",
            "internal_review",
            "coarse_tokens",
        ),
        "current",
        errors,
    ):
        if not isinstance(cur["head_sha"], str) or not SHA_RE.fullmatch(cur["head_sha"]):
            errors.append("current.head_sha must be a 40-char lowercase hex SHA")
        if not isinstance(cur["base_ref"], str) or not (1 <= (len(cur["base_ref"].encode("utf-16-le")) // 2) <= 128):
            errors.append("current.base_ref invalid")
        if not isinstance(cur["merge_base_sha"], str) or not SHA_RE.fullmatch(cur["merge_base_sha"]):
            errors.append("current.merge_base_sha must be a 40-char lowercase hex SHA")
        if cur["observed_base_sha"] is not None and (
            not isinstance(cur["observed_base_sha"], str) or not SHA_RE.fullmatch(cur["observed_base_sha"])
        ):
            errors.append("current.observed_base_sha must be null or 40-char lowercase hex SHA")
        if not _in_enum(cur["change_kind"], CHANGE_KINDS):
            errors.append("current.change_kind invalid")
        if not _is_valid_iso_utc(cur["recorded_at"]):
            errors.append("current.recorded_at must be a valid ISO-8601 UTC timestamp (YYYY-MM-DDTHH:MM:SSZ)")

        if expected_head_sha and cur["head_sha"] != expected_head_sha:
            errors.append(
                f"stale head_sha (recorded {str(cur['head_sha'])[:7]} != PR HEAD {expected_head_sha[:7]})"
            )
        if expected_base_ref and cur["base_ref"] != expected_base_ref:
            errors.append(f"base_ref mismatch (recorded {cur['base_ref']} != PR base {expected_base_ref})")
        if expected_merge_base_sha and cur["merge_base_sha"] != expected_merge_base_sha:
            errors.append(
                f"merge_base_sha mismatch (recorded {str(cur['merge_base_sha'])[:7]} != {expected_merge_base_sha[:7]})"
            )

        dev = cur["development"]
        if not isinstance(dev, list) or len(dev) > 20:
            errors.append("current.development must be an array of at most 20 items")
        else:
            observed_ai_attempt = False
            for idx, entry in enumerate(dev):
                label = f"current.development[{idx}]"
                if not _check_exact_keys(entry, ("role", "actor_type", "configured", "attempts", "succeeded"), label, errors):
                    continue
                if not _in_enum(entry["role"], DEV_ROLES):
                    errors.append(f"{label}.role invalid")
                if not _in_enum(entry["actor_type"], ACTOR_TYPES):
                    errors.append(f"{label}.actor_type invalid")
                if payload["authorship_mode"] == "manual_only" and entry["actor_type"] != "human":
                    errors.append(f'{label}.actor_type must be "human" for manual_only PRs')
                if entry["configured"] is not None:
                    _validate_model_ref(entry["configured"], f"{label}.configured", errors)
                if not isinstance(entry["attempts"], list) or len(entry["attempts"]) > 20:
                    errors.append(f"{label}.attempts must be an array of at most 20 items")
                else:
                    for a_idx, att in enumerate(entry["attempts"]):
                        _validate_attempt_ref(att, f"{label}.attempts[{a_idx}]", errors)
                if not isinstance(entry["succeeded"], list) or len(entry["succeeded"]) > 10:
                    errors.append(f"{label}.succeeded must be an array of at most 10 items")
                else:
                    for s_idx, s_ref in enumerate(entry["succeeded"]):
                        if _validate_model_ref(s_ref, f"{label}.succeeded[{s_idx}]", errors) and isinstance(
                            entry["attempts"], list
                        ):
                            if not _matches_succeeded_attempt(s_ref, entry["attempts"]):
                                errors.append(f"{label}.succeeded[{s_idx}] has no matching succeeded attempt")
                if entry["actor_type"] == "human":
                    if (
                        entry["configured"] is not None
                        or (isinstance(entry["attempts"], list) and len(entry["attempts"]) > 0)
                        or (isinstance(entry["succeeded"], list) and len(entry["succeeded"]) > 0)
                    ):
                        errors.append(f"{label} human entries must not carry AI model configured/attempts/succeeded")
                elif isinstance(entry["attempts"], list) and len(entry["attempts"]) > 0:
                    observed_ai_attempt = True
            if payload["authorship_mode"] == "ai_assisted":
                if len(dev) == 0:
                    errors.append("current.development must be non-empty when authorship_mode is ai_assisted")
                elif payload["telemetry_status"] == "auto_collected" and not observed_ai_attempt:
                    errors.append("auto_collected ai_assisted PR must record at least one observed model attempt")

        ir = cur["internal_review"]
        if _check_exact_keys(ir, ("mode", "strategy", "passes"), "current.internal_review", errors):
            if not _in_enum(ir["mode"], REVIEW_MODES):
                errors.append("current.internal_review.mode invalid")
            if not _in_enum(ir["strategy"], REVIEW_STRATEGIES):
                errors.append("current.internal_review.strategy invalid")
            if payload["authorship_mode"] == "manual_only" and not _in_enum(ir["mode"], MANUAL_REVIEW_MODES):
                errors.append("manual_only PR cannot declare AI internal_review mode")
            passes = ir["passes"]
            if not isinstance(passes, list) or len(passes) > 12:
                errors.append("current.internal_review.passes must be an array of at most 12 items")
            else:
                if ir["mode"] == "none":
                    if len(passes) != 0:
                        errors.append("current.internal_review.passes must be empty when mode is none")
                    if ir["strategy"] != "none":
                        errors.append("current.internal_review.strategy must be none when mode is none")
                elif isinstance(ir["mode"], str) and ir["mode"] != "unknown" and len(passes) == 0:
                    errors.append(f"current.internal_review.passes must be non-empty when mode is {ir['mode']}")
                mode_expected_indep = {
                    "self_review": "self_same_session",
                    "independent_subagent": "independent_subagent",
                    "independent_fresh_session": "independent_fresh_session",
                    "independent_human_local": "independent_human",
                }
                exp_indep = mode_expected_indep.get(ir["mode"]) if isinstance(ir["mode"], str) else None
                for idx, p in enumerate(passes):
                    label = f"current.internal_review.passes[{idx}]"
                    if not _check_exact_keys(
                        p,
                        (
                            "pass",
                            "role",
                            "independence",
                            "scope",
                            "head_sha",
                            "configured",
                            "attempts",
                            "succeeded",
                            "coverage",
                            "blocking_findings",
                        ),
                        label,
                        errors,
                    ):
                        continue
                    if not _is_int(p["pass"]) or not (1 <= p["pass"] <= 12):
                        errors.append(f"{label}.pass must be integer 1..12")
                    if not _in_enum(p["role"], REVIEW_ROLES):
                        errors.append(f"{label}.role invalid")
                    if not _in_enum(p["independence"], INDEPENDENCE_VALUES):
                        errors.append(f"{label}.independence invalid")
                    if exp_indep and p["independence"] != exp_indep:
                        errors.append(f"{label}.independence must be {exp_indep} for mode {ir['mode']}")
                    if not _in_enum(p["scope"], REVIEW_SCOPES):
                        errors.append(f"{label}.scope invalid")
                    if not isinstance(p["head_sha"], str) or not SHA_RE.fullmatch(p["head_sha"]):
                        errors.append(f"{label}.head_sha must be a 40-char lowercase hex SHA")
                    if p["configured"] is not None:
                        _validate_model_ref(p["configured"], f"{label}.configured", errors)
                    if not isinstance(p["attempts"], list) or len(p["attempts"]) > 20:
                        errors.append(f"{label}.attempts must be an array of at most 20 items")
                    else:
                        for a_idx, att in enumerate(p["attempts"]):
                            _validate_attempt_ref(att, f"{label}.attempts[{a_idx}]", errors)
                    if p["succeeded"] is not None:
                        if _validate_model_ref(p["succeeded"], f"{label}.succeeded", errors) and isinstance(
                            p["attempts"], list
                        ):
                            if not _matches_succeeded_attempt(p["succeeded"], p["attempts"]):
                                errors.append(f"{label}.succeeded has no matching succeeded attempt")
                    if p["independence"] == "independent_human":
                        if (
                            p["configured"] is not None
                            or (isinstance(p["attempts"], list) and len(p["attempts"]) > 0)
                            or p["succeeded"] is not None
                        ):
                            errors.append(f"{label} independent_human pass must not carry AI model configured/attempts/succeeded")
                    if not _in_enum(p["coverage"], COVERAGE_VALUES):
                        errors.append(f"{label}.coverage invalid")
                    if p["blocking_findings"] is not None and (
                        not _is_int(p["blocking_findings"]) or p["blocking_findings"] < 0
                    ):
                        errors.append(f"{label}.blocking_findings must be null or a non-negative integer")

        _validate_coarse_tokens(cur["coarse_tokens"], "current.coarse_tokens", errors)

    revisions = payload["revisions"]
    if not isinstance(revisions, list) or len(revisions) > PROV_MAX_REVISIONS:
        errors.append(f"revisions must be an array of at most {PROV_MAX_REVISIONS} entries")
    else:
        seen_heads: set[str] = set()
        if isinstance(cur, dict) and isinstance(cur.get("head_sha"), str):
            seen_heads.add(cur["head_sha"])
        for idx, rev in enumerate(revisions):
            label = f"revisions[{idx}]"
            if not _check_exact_keys(
                rev,
                (
                    "head_sha",
                    "merge_base_sha",
                    "change_kind",
                    "recorded_at",
                    "dev_succeeded",
                    "internal_review_mode",
                    "internal_review_succeeded",
                    "coarse_tokens",
                ),
                label,
                errors,
            ):
                continue
            if not isinstance(rev["head_sha"], str) or not SHA_RE.fullmatch(rev["head_sha"]):
                errors.append(f"{label}.head_sha must be a 40-char lowercase hex SHA")
            elif rev["head_sha"] in seen_heads:
                errors.append(f"{label}.head_sha duplicates current or an earlier revision")
            else:
                seen_heads.add(rev["head_sha"])
            if not isinstance(rev["merge_base_sha"], str) or not SHA_RE.fullmatch(rev["merge_base_sha"]):
                errors.append(f"{label}.merge_base_sha must be a 40-char lowercase hex SHA")
            if not _in_enum(rev["change_kind"], CHANGE_KINDS):
                errors.append(f"{label}.change_kind invalid")
            if not _is_valid_iso_utc(rev["recorded_at"]):
                errors.append(f"{label}.recorded_at must be a valid ISO-8601 UTC timestamp")
            if not isinstance(rev["dev_succeeded"], list) or len(rev["dev_succeeded"]) > 10:
                errors.append(f"{label}.dev_succeeded must be an array of at most 10 items")
            else:
                for d_idx, d in enumerate(rev["dev_succeeded"]):
                    d_label = f"{label}.dev_succeeded[{d_idx}]"
                    if _check_exact_keys(d, ("role", "provider", "model", "effort"), d_label, errors):
                        if not _in_enum(d["role"], DEV_ROLES):
                            errors.append(f"{d_label}.role invalid")
                        if not isinstance(d["provider"], str) or not PROVIDER_RE.fullmatch(d["provider"]):
                            errors.append(f"{d_label}.provider invalid")
                        if not isinstance(d["model"], str) or not MODEL_RE.fullmatch(d["model"]):
                            errors.append(f"{d_label}.model invalid")
                        if not isinstance(d["effort"], str) or not EFFORT_RE.fullmatch(d["effort"]):
                            errors.append(f"{d_label}.effort invalid")
            if not _in_enum(rev["internal_review_mode"], REVIEW_MODES):
                errors.append(f"{label}.internal_review_mode invalid")
            if not isinstance(rev["internal_review_succeeded"], list) or len(rev["internal_review_succeeded"]) > 10:
                errors.append(f"{label}.internal_review_succeeded must be an array of at most 10 items")
            else:
                for r_idx, r in enumerate(rev["internal_review_succeeded"]):
                    r_label = f"{label}.internal_review_succeeded[{r_idx}]"
                    if _check_exact_keys(
                        r, ("role", "independence", "provider", "model", "effort", "coverage"), r_label, errors
                    ):
                        if not _in_enum(r["role"], REVIEW_ROLES):
                            errors.append(f"{r_label}.role invalid")
                        if not _in_enum(r["independence"], INDEPENDENCE_VALUES):
                            errors.append(f"{r_label}.independence invalid")
                        if not isinstance(r["provider"], str) or not PROVIDER_RE.fullmatch(r["provider"]):
                            errors.append(f"{r_label}.provider invalid")
                        if not isinstance(r["model"], str) or not MODEL_RE.fullmatch(r["model"]):
                            errors.append(f"{r_label}.model invalid")
                        if not isinstance(r["effort"], str) or not EFFORT_RE.fullmatch(r["effort"]):
                            errors.append(f"{r_label}.effort invalid")
                        if not _in_enum(r["coverage"], COVERAGE_VALUES):
                            errors.append(f"{r_label}.coverage invalid")
            _validate_coarse_tokens(rev["coarse_tokens"], f"{label}.coarse_tokens", errors)

    if not any(HEADING_LINE_RE.match(line) for line in visible.split("\n")):
        errors.append("missing visible '## Provenance' heading")
    if isinstance(cur, dict) and isinstance(cur.get("head_sha"), str) and SHA_RE.fullmatch(cur["head_sha"]):
        short_sha = cur["head_sha"][:7]
        if short_sha not in visible.lower():
            errors.append(f"visible Provenance summary must reference current HEAD {short_sha}")

    context_errors: list[str] = []
    context_payload: dict[str, Any] | None = None
    context_digest: str | None = None
    context_present = context_unterminated or bool(context_blocks)
    if context_unterminated:
        context_errors.append(f"unterminated {PROVENANCE_CONTEXT_MARKER} block")
    elif len(context_blocks) > 1:
        context_errors.append(f"multiple un-fenced {PROVENANCE_CONTEXT_MARKER} blocks found")
    elif len(context_blocks) == 1:
        raw_context = context_blocks[0]
        # Match hosted intake's byte count, including the newline before the closing marker.
        if len(raw_context.encode("utf-8")) > PROVENANCE_CONTEXT_MAX_BYTES:
            context_errors.append(f"{PROVENANCE_CONTEXT_MARKER} payload exceeds {PROVENANCE_CONTEXT_MAX_BYTES} bytes")
        context_json = raw_context.strip()
        if not context_errors and (
            SECRET_RE.search(context_json)
            or PATH_RE.search(context_json)
            or SESSION_ID_RE.search(context_json)
        ):
            context_errors.append(f"{PROVENANCE_CONTEXT_MARKER} payload contains sensitive local data")
        elif not context_errors:
            try:
                parsed_context = json.loads(context_json)
            except (TypeError, ValueError, RecursionError):
                context_errors.append(f"invalid JSON in {PROVENANCE_CONTEXT_MARKER}")
            else:
                if _context_has_privacy_leak(parsed_context):
                    context_errors.append(f"{PROVENANCE_CONTEXT_MARKER} payload contains sensitive local data")
                else:
                    core_revisions = payload.get("revisions")
                    revision_records = {
                        rev["head_sha"]: rev["recorded_at"]
                        for rev in (core_revisions if isinstance(core_revisions, list) else [])
                        if isinstance(rev, dict)
                        and isinstance(rev.get("head_sha"), str)
                        and isinstance(rev.get("recorded_at"), str)
                    }
                    try:
                        context_errors.extend(
                            validate_provenance_context(
                                parsed_context,
                                expected_head_sha=cur.get("head_sha") if isinstance(cur, dict) else None,
                                expected_recorded_at=cur.get("recorded_at") if isinstance(cur, dict) else None,
                                expected_revision_records=revision_records,
                            )
                        )
                        if not context_errors:
                            context_payload = parsed_context
                            context_digest = compute_digest12(parsed_context)
                    except (TypeError, ValueError, RecursionError):
                        context_errors.append(f"invalid structure in {PROVENANCE_CONTEXT_MARKER}")

    if errors:
        return {
            "ok": False,
            "present": True,
            "errors": errors,
            "contextErrors": context_errors,
            "contextStatus": "invalid" if context_errors or context_present else "absent",
            "digest": None,
            "payload": None,
            "context": None,
            "contextDigest": None,
        }
    return {
        "ok": True,
        "present": True,
        "errors": [],
        "contextErrors": context_errors,
        "contextStatus": "invalid" if context_errors else ("present" if context_present else "absent"),
        "digest": compute_digest12(payload),
        "payload": payload,
        "context": context_payload,
        "contextDigest": context_digest,
    }


def _build_provenance_context(
    payload: dict[str, Any],
    *,
    telemetry_sources: list[str] | None = None,
    prior_body: str | None = None,
) -> dict[str, Any]:
    """Build the optional author-claimed version context without altering the v1 payload."""
    runtimes_seen = {
        source
        for source in (telemetry_sources or [])
        if isinstance(source, str) and source in CONTEXT_RUNTIME_NAMES
    }
    runtimes = (
        [{"name": name, "version": None} for name in sorted(runtimes_seen)]
        if runtimes_seen
        else None
    )
    current = {
        "head_sha": payload["current"]["head_sha"],
        "recorded_at": payload["current"]["recorded_at"],
        # Establishing a clean source commit with Git status can execute write-capable filters.
        "toolkit": {"version": TOOLKIT_VERSION, "commit_sha": None},
        "runtimes": runtimes,
        # Telemetry records agent IDs, not the definition hash loaded by that session.
        "specialists": None,
        # Active skill and policy versions are not inferred from files merely being installed.
        "skills": None,
        "policies": None,
    }

    revisions: list[dict[str, Any]] = []
    if prior_body:
        previous = validate_pr_provenance_body(prior_body)
        if previous.get("ok") and previous.get("contextStatus") == "present":
            previous_context = previous["context"]
            new_revision_times = {
                revision["head_sha"]: revision["recorded_at"]
                for revision in payload.get("revisions", [])
                if isinstance(revision, dict)
                and isinstance(revision.get("head_sha"), str)
                and isinstance(revision.get("recorded_at"), str)
            }
            previous_snapshots = list(previous_context.get("revisions") or [])
            previous_current = previous_context.get("current")
            if (
                isinstance(previous_current, dict)
                and previous_current.get("head_sha") != current["head_sha"]
            ):
                previous_snapshots.append(previous_current)
            seen_heads: set[str] = set()
            for snapshot in previous_snapshots:
                if not isinstance(snapshot, dict):
                    continue
                head = snapshot.get("head_sha")
                if (
                    not isinstance(head, str)
                    or head == current["head_sha"]
                    or head in seen_heads
                    or new_revision_times.get(head) != snapshot.get("recorded_at")
                ):
                    continue
                revisions.append(snapshot)
                seen_heads.add(head)

    context = {
        "schema_version": 1,
        "trust": "author_claimed",
        "current": current,
        "revisions": revisions[-64:],
    }
    # The rendered block adds one newline before its closing marker, which hosted intake counts.
    while context["revisions"] and len(
        json.dumps(context, indent=2, ensure_ascii=False).encode("utf-8")
    ) + 1 > PROVENANCE_CONTEXT_MAX_BYTES:
        context["revisions"].pop(0)
    context_errors = validate_provenance_context(
        context,
        expected_head_sha=payload["current"]["head_sha"],
        expected_recorded_at=payload["current"]["recorded_at"],
        expected_revision_records={
            revision["head_sha"]: revision["recorded_at"]
            for revision in payload.get("revisions", [])
            if isinstance(revision, dict)
            and isinstance(revision.get("head_sha"), str)
            and isinstance(revision.get("recorded_at"), str)
        },
    )
    if context_errors:
        # Unknown optional context must never invalidate or obstruct a valid v1 core witness.
        return {
            "schema_version": 1,
            "trust": "author_claimed",
            "current": {
                "head_sha": payload["current"]["head_sha"],
                "recorded_at": payload["current"]["recorded_at"],
                "toolkit": {"version": TOOLKIT_VERSION, "commit_sha": None},
                "runtimes": None,
                "specialists": None,
                "skills": None,
                "policies": None,
            },
            "revisions": [],
        }
    return context


def _classify_error_category(err_type: Any, err_status: Any) -> str:
    if isinstance(err_type, str) and err_type in _ERROR_TYPE_TO_CATEGORY:
        return _ERROR_TYPE_TO_CATEGORY[err_type]
    status = err_status if _is_int(err_status) and 400 <= err_status <= 599 else None
    if status == 402:
        return "quota"
    if status in (401, 403):
        return "auth"
    if status == 429:
        return "http-429"
    return "unknown"


def _load_configured_models(paths: ToolkitPaths | None) -> tuple[dict[str, str] | None, dict[str, dict[str, str]]]:
    """Read configured default and per-agent models read-only; never mutates or infers usage."""
    if paths is None:
        return None, {}
    merged: dict[str, Any] = {}
    opencode_cfg = paths.opencode_config_dir / "opencode.json"
    if opencode_cfg.is_file():
        try:
            merged = load_jsonc(opencode_cfg)
        except Exception:
            merged = {}
    if paths.machine_overlay_file.is_file():
        try:
            merged = deep_merge(merged, load_jsonc(paths.machine_overlay_file))
        except Exception:
            pass
    default_ref = parse_model_ref(merged.get("model")) if isinstance(merged.get("model"), str) else None
    by_agent: dict[str, dict[str, str]] = {}
    agents_map = merged.get("agents")
    if isinstance(agents_map, dict):
        for agent_id, cfg in agents_map.items():
            if isinstance(cfg, dict) and isinstance(cfg.get("model"), str):
                ref = parse_model_ref(cfg["model"])
                if ref:
                    by_agent[str(agent_id)] = ref
    return default_ref, by_agent


def _git_output(repo: Path, args: list[str]) -> str | None:
    res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)
    if res.returncode != 0:
        return None
    out = res.stdout.strip()
    return out or None


def _git_remotes(repo: Path) -> set[str]:
    raw = _git_output(repo, ["remote"])
    return {line.strip() for line in (raw or "").splitlines() if line.strip()}


def resolve_git_shas(
    repo: Path,
    *,
    base_ref: str | None = None,
    base_branch_name: str | None = None,
    head_rev: str = "HEAD",
) -> dict[str, str | None]:
    repo = repo.resolve()
    head_sha = _git_output(repo, ["rev-parse", f"{head_rev}^{{commit}}"])
    if not head_sha or not SHA_RE.fullmatch(head_sha):
        raise ValueError(f"Unable to resolve git commit SHA for {head_rev!r} in {repo}")

    remotes = _git_remotes(repo)
    resolved_base_input = base_ref
    if not resolved_base_input:
        sym = _git_output(repo, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
        if sym and sym.startswith("origin/"):
            resolved_base_input = sym[len("origin/") :]
        else:
            for candidate in ("main", "master"):
                if _git_output(repo, ["rev-parse", "--verify", f"refs/heads/{candidate}"]) or _git_output(
                    repo, ["rev-parse", "--verify", f"refs/remotes/origin/{candidate}"]
                ):
                    resolved_base_input = candidate
                    break
    if not resolved_base_input:
        raise ValueError("Unable to infer base branch; pass --base <ref> explicitly")

    # Separate the git revision used for commit resolution from the PR target branch name serialized
    # into current.base_ref (e.g. --base upstream/main resolves refs/remotes/upstream/main -> base_ref "main").
    lookup_candidates: list[str] = []
    serialized_base_ref = base_branch_name
    if resolved_base_input.startswith("refs/remotes/"):
        rest = resolved_base_input[len("refs/remotes/") :]
        lookup_candidates.append(resolved_base_input)
        if not serialized_base_ref:
            serialized_base_ref = rest.split("/", 1)[1] if "/" in rest else rest
    elif resolved_base_input.startswith("refs/heads/"):
        lookup_candidates.append(resolved_base_input)
        if not serialized_base_ref:
            serialized_base_ref = resolved_base_input[len("refs/heads/") :]
    elif "/" in resolved_base_input and resolved_base_input.split("/", 1)[0] in remotes:
        remote_name, branch_part = resolved_base_input.split("/", 1)
        lookup_candidates.extend([f"refs/remotes/{remote_name}/{branch_part}", resolved_base_input])
        if not serialized_base_ref:
            serialized_base_ref = branch_part
    else:
        lookup_candidates.extend(
            [f"refs/remotes/origin/{resolved_base_input}", f"refs/heads/{resolved_base_input}", resolved_base_input]
        )
        if not serialized_base_ref:
            serialized_base_ref = resolved_base_input

    base_tip: str | None = None
    for ref_cand in lookup_candidates:
        sha = _git_output(repo, ["rev-parse", f"{ref_cand}^{{commit}}"])
        if sha and SHA_RE.fullmatch(sha):
            base_tip = sha
            break
    if not base_tip:
        raise ValueError(f"Unable to resolve base commit for {resolved_base_input!r}")

    merge_base = _git_output(repo, ["merge-base", base_tip, head_sha])
    if not merge_base or not SHA_RE.fullmatch(merge_base):
        raise ValueError(f"Unable to resolve merge-base between {resolved_base_input!r} and {head_rev!r}")

    return {
        "head_sha": head_sha,
        "base_ref": serialized_base_ref,
        "merge_base_sha": merge_base,
        "observed_base_sha": base_tip,
    }


def _resolve_pr_commits(repo: Path, merge_base_sha: str, head_sha: str) -> list[tuple[str, int]]:
    """Return ordered (sha, commit_time_ms) tuples for commits in merge_base..head."""
    raw = _git_output(repo, ["log", "--reverse", "--format=%H %ct", f"{merge_base_sha}..{head_sha}"])
    if not raw:
        return []
    commits: list[tuple[str, int]] = []
    for line in raw.splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and SHA_RE.fullmatch(parts[0]) and parts[1].isdigit():
            commits.append((parts[0], int(parts[1]) * 1000))
    return commits


def _hash_msg_id(msg_id: str) -> str:
    return hashlib.sha256(msg_id.encode("utf-8")).hexdigest()[:16]


def _local_ancestor(repo: Path, candidate: str, cutoff: str) -> bool:
    try:
        check = subprocess.run(
            ["git", "--no-replace-objects", "-C", str(repo), "merge-base", "--is-ancestor", candidate, cutoff],
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, capture_output=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return check.returncode == 0


def _load_local_watermark(
    paths: ToolkitPaths | None,
    repo: Path,
    boundary: dict[str, Any],
    *,
    current_head: str,
    chain_head_shas: list[str],
) -> tuple[int | None, set[str], set[str]]:
    """Recover exact boundaries and replay exclusions from the matching private PR ledger."""
    if paths is None:
        return None, set(), set()
    ledger = default_local_ledger_path(paths)
    if not ledger.is_file() or ledger.is_symlink():
        return None, set(), set()
    entries = []
    matches = set()
    anchor_chain = {boundary["head_sha"]}
    keys = ("head_sha", "merge_base_sha", "recorded_at")
    recorded_cutoff = _parse_iso_utc_ms(boundary["recorded_at"])
    try:
        for line in ledger.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            prov = row.get("provenance") if isinstance(row, dict) else None
            cur = prov.get("current") if isinstance(prov, dict) else None
            lm = row.get("local_metrics") if isinstance(row, dict) else None
            if not (isinstance(cur, dict) and isinstance(lm, dict) and _is_int(lm.get("watermark_done_ms"))):
                continue
            scope = (row.get("pr_ref"), row.get("scope"))
            if not isinstance(scope[0], str) or not scope[0] or scope[1] not in ("owned", "upstream_local"):
                continue
            head = cur.get("head_sha")
            if not isinstance(head, str) or not SHA_RE.fullmatch(head):
                continue
            if 0 < lm["watermark_done_ms"] <= recorded_cutoff and all(cur.get(key) == boundary.get(key) for key in keys):
                matches.add((scope, lm["watermark_done_ms"]))
                archived = prov.get("revisions")
                if isinstance(archived, list):
                    anchor_chain.update(
                        rev["head_sha"] for rev in archived
                        if isinstance(rev, dict) and isinstance(rev.get("head_sha"), str)
                    )
            entries.append((scope, head, lm["watermark_done_ms"], lm.get("included_msg_hashes")))
    except Exception:
        return None, set(), set()
    if len(matches) != 1:
        return None, set(), set()
    scope, watermark = matches.pop()
    equal_time_hashes: dict[str, set[str]] = defaultdict(set)
    for entry_scope, head, completed, hashes in entries:
        if entry_scope == scope and head != current_head and completed == watermark and isinstance(hashes, list):
            equal_time_hashes[head].update(h for h in hashes if isinstance(h, str))
    seen = set()
    for head, hashes in equal_time_hashes.items():
        if hashes and (head in anchor_chain or _local_ancestor(repo, head, boundary["head_sha"])):
            seen.update(hashes)
    # A rewritten prior HEAD may not be recoverable from Git or the private
    # boundary row. Retain its link if it contributes distinct exclusions.
    # Prefer broader coverage so a superset can replace smaller links even
    # when it precedes them in the public history.
    candidates = ((head, equal_time_hashes[head] - seen) for head in reversed(chain_head_shas) if head in equal_time_hashes)
    possible_links: dict[str, set[str]] = {}
    covered = set()
    for head, hashes in sorted(candidates, key=lambda pair: len(pair[1]), reverse=True):
        if hashes - covered:
            possible_links[head] = hashes
            covered.update(hashes)
    coverage = Counter(value for hashes in possible_links.values() for value in hashes)
    replay_links = set()
    for head, hashes in possible_links.items():
        if all(coverage[value] > 1 for value in hashes):
            coverage.subtract(hashes)
        else:
            replay_links.add(head)
    seen.update(coverage)
    return watermark, seen, replay_links


def _collect_sessions_readonly(
    db_path: Path,
    root_session_ids: list[str],
    *,
    since_ms: int | None = None,
) -> dict[str, Any]:
    """Read strictly structural model/attempt/token/cost rows for root sessions + child subagents."""
    if not db_path.is_file():
        return {"found": False, "reason": "no_local_db", "missing_roots": list(root_session_ids)}

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        all_rows = [
            dict(r)
            for r in conn.execute("SELECT id, parent_id, agent, model, time_created FROM session_v2").fetchall()
        ]
        by_id = {r["id"]: r for r in all_rows}
        children_of: dict[str, list[str]] = defaultdict(list)
        for r in all_rows:
            if r["parent_id"]:
                children_of[r["parent_id"]].append(r["id"])

        deduped_roots: list[str] = []
        for sid in root_session_ids:
            if sid not in deduped_roots:
                deduped_roots.append(sid)

        missing_roots = [sid for sid in deduped_roots if sid not in by_id]
        present_roots = [sid for sid in deduped_roots if sid in by_id]

        selected_ids: list[str] = []
        seen: set[str] = set()
        root_of: dict[str, str] = {}
        roots_of: dict[str, list[str]] = defaultdict(list)
        for root_sid in present_roots:
            visited: set[str] = set()
            queue: list[str] = [root_sid]
            while queue:
                sid = queue.pop(0)
                if sid in visited:
                    continue
                visited.add(sid)
                if sid not in seen:
                    seen.add(sid)
                    selected_ids.append(sid)
                    root_of[sid] = root_sid
                roots_of[sid].append(root_sid)
                for child in sorted(children_of.get(sid, []), key=lambda cid: by_id[cid].get("time_created") or 0):
                    if child not in visited:
                        queue.append(child)

        if not selected_ids:
            return {"found": False, "reason": "telemetry_unavailable", "missing_roots": missing_roots}

        placeholders = ",".join("?" for _ in selected_ids)
        params: list[Any] = list(selected_ids)
        # Filter by completion timestamp (falling back to creation time) so turns that were in flight
        # during an earlier collection and completed afterward are captured exactly once.
        since_clause = ""
        if since_ms is not None:
            since_clause = (
                " AND COALESCE("
                "CASE WHEN json_type(data, '$.time.completed') IN ('integer','real') "
                "THEN CAST(json_extract(data, '$.time.completed') AS INTEGER) ELSE NULL END, "
                "time_created) > ?"
            )
            params.append(since_ms)

        # Project strictly scalar/structural fields in SQL; NEVER retrieve prompts, assistant content, or raw error text.
        msg_query = f"""
            SELECT
                id,
                session_id,
                time_created,
                COALESCE(json_extract(data, '$.agent'), json_extract(data, '$.agentID')) AS agent,
                COALESCE(json_extract(data, '$.model.providerID'), json_extract(data, '$.providerID')) AS provider_id,
                COALESCE(
                    json_extract(data, '$.model.id'),
                    json_extract(data, '$.model.modelID'),
                    json_extract(data, '$.modelID'),
                    CASE WHEN json_type(data, '$.model') = 'text' THEN json_extract(data, '$.model') ELSE NULL END
                ) AS model_id,
                json_extract(data, '$.model.variant') AS variant,
                json_extract(data, '$.finish') AS finish,
                json_extract(data, '$.error.type') AS error_type,
                json_extract(data, '$.error.status') AS error_status,
                json_extract(data, '$.time.completed') AS time_completed,
                COALESCE(json_extract(data, '$.tokens.input'), 0) AS tok_in,
                COALESCE(json_extract(data, '$.tokens.output'), 0) AS tok_out,
                COALESCE(json_extract(data, '$.tokens.reasoning'), 0) AS tok_reas,
                COALESCE(json_extract(data, '$.tokens.cache.read'), json_extract(data, '$.tokens.cacheRead'), 0) AS tok_cread,
                COALESCE(json_extract(data, '$.tokens.cache.write'), json_extract(data, '$.tokens.cacheWrite'), 0) AS tok_cwrite,
                COALESCE(json_extract(data, '$.cost'), 0.0) AS cost_usd
            FROM session_message
            WHERE type = 'assistant'
              AND session_id IN ({placeholders})
              {since_clause}
              AND json_valid(data)
              AND json_type(data) = 'object'
            ORDER BY time_created ASC, id ASC
        """
        rows = [dict(r) for r in conn.execute(msg_query, params).fetchall()]

        # Identify every selected session that EVER participated in development (across its full history)
        # so switching a dev session's agent to reviewer is classified as self_same_session, never fresh!
        dev_hist_query = f"""
            SELECT DISTINCT session_id, COALESCE(json_extract(data, '$.agent'), json_extract(data, '$.agentID')) AS agent
            FROM session_message
            WHERE type = 'assistant'
              AND session_id IN ({placeholders})
              AND json_valid(data)
              AND json_type(data) = 'object'
        """
        dev_sessions: set[str] = set()
        for drow in conn.execute(dev_hist_query, selected_ids).fetchall():
            dsid = drow["session_id"]
            dagent = str(drow["agent"] or (by_id.get(dsid) or {}).get("agent") or "unknown").strip() or "unknown"
            if dagent not in _REVIEW_AGENT_TO_ROLE:
                dev_sessions.add(dsid)

        # Read strictly timestamps/IDs of user-turn boundaries (NEVER `data`) to segment continued review passes.
        user_turns_query = f"""
            SELECT session_id, time_created, id
            FROM session_message
            WHERE type = 'user'
              AND session_id IN ({placeholders})
            ORDER BY time_created ASC, id ASC
        """
        user_turns_by_session: dict[str, list[tuple[int, str]]] = defaultdict(list)
        for urow in conn.execute(user_turns_query, selected_ids).fetchall():
            user_turns_by_session[urow["session_id"]].append((int(urow["time_created"] or 0), str(urow["id"] or "")))

        # Identify any terminal turns completing in the ambiguous 1-second boundary (since_ms - 1000, since_ms]
        # so un-watermarked second-resolution prior cutoffs explicitly report partial telemetry rather than lossless.
        ambiguous_boundary = False
        if since_ms is not None:
            ambig_query = f"""
                SELECT 1
                FROM session_message
                WHERE type = 'assistant'
                  AND session_id IN ({placeholders})
                  AND json_valid(data)
                  AND json_type(data) = 'object'
                  AND (
                    json_extract(data, '$.time.completed') IS NOT NULL
                    OR json_extract(data, '$.finish') IS NOT NULL
                    OR json_extract(data, '$.error.type') IS NOT NULL
                  )
                  AND COALESCE(
                    CASE WHEN json_type(data, '$.time.completed') IN ('integer','real')
                    THEN CAST(json_extract(data, '$.time.completed') AS INTEGER) ELSE NULL END,
                    time_created
                  ) > ?
                  AND COALESCE(
                    CASE WHEN json_type(data, '$.time.completed') IN ('integer','real')
                    THEN CAST(json_extract(data, '$.time.completed') AS INTEGER) ELSE NULL END,
                    time_created
                  ) <= ?
                LIMIT 1
            """
            ambiguous_boundary = (
                conn.execute(ambig_query, [*selected_ids, since_ms - 1000, since_ms]).fetchone() is not None
            )

        return {
            "found": True,
            "root_ids": present_roots,
            "missing_roots": missing_roots,
            "root_of": root_of,
            "roots_of": dict(roots_of),
            "dev_sessions": dev_sessions,
            "ambiguous_boundary": ambiguous_boundary,
            "sessions": {sid: by_id[sid] for sid in selected_ids},
            "messages": rows,
            "user_turns_by_session": dict(user_turns_by_session),
        }
    except sqlite3.Error:
        return {"found": False, "reason": "telemetry_unavailable", "missing_roots": list(root_session_ids)}
    finally:
        if conn is not None:
            conn.close()


def _collapse_consecutive_attempts(
    attempts: list[dict[str, Any]], *, max_items: int = 20
) -> tuple[list[dict[str, Any]], bool]:
    """Collapse only consecutive identical outcomes so chronological A->B->A ordering is preserved."""
    collapsed: list[dict[str, Any]] = []
    last_key: tuple[str, str, str, str, str | None] | None = None
    for att in attempts:
        key = (att["provider"], att["model"], att["effort"], att["outcome"], att["failure_category"])
        if key == last_key:
            continue
        last_key = key
        collapsed.append(att)
    if len(collapsed) > max_items:
        retained = collapsed[-max_items:]
        if not any(attempt["outcome"] == "succeeded" for attempt in retained):
            earlier = next((a for a in reversed(collapsed[:-max_items]) if a["outcome"] == "succeeded"), None)
            if earlier is not None:
                retained[0] = earlier
        return retained, True
    return collapsed, False


def _is_archived_ai_review(entry: Any) -> bool:
    return isinstance(entry, dict) and entry.get("independence") != "independent_human"


def _prior_revision_has_ai(revision: dict[str, Any]) -> bool:
    return bool(revision.get("dev_succeeded")) or _prior_revision_ai_review_exists([revision])


def _drop_optional_revision(revisions: list[dict[str, Any]], replay_links: set[str]) -> bool:
    """Drop the oldest optional summary, preserving the cutoff and any sole AI witness."""
    ai_count = sum(_prior_revision_has_ai(revision) for revision in revisions)
    for index, revision in enumerate(revisions[:-1]):
        if revision["head_sha"] not in replay_links and (ai_count != 1 or not _prior_revision_has_ai(revision)):
            revisions.pop(index)
            return True
    return False


def _compact_protected_history(revisions: list[dict[str, Any]], replay_links: set[str]) -> list[dict[str, Any]]:
    """Preserve cutoff/replay links and the smallest genuine AI-use witness."""
    required = replay_links | {revisions[-1]["head_sha"]}
    slim = [{**rev, "dev_succeeded": [], "internal_review_succeeded": [], "coarse_tokens": None} for rev in revisions]
    candidates = []
    for index in reversed(range(len(revisions))):
        revision, summary = revisions[index], slim[index]
        leading = [item for item in slim[:index] if item["head_sha"] in required]
        trailing = [item for item in slim[index + 1:] if item["head_sha"] in required]
        candidates.extend([*leading, {**summary, "dev_succeeded": [ref]}, *trailing] for ref in revision["dev_succeeded"])
        candidates.extend(
            [*leading, {**summary, "internal_review_succeeded": [ref]}, *trailing]
            for ref in revision["internal_review_succeeded"]
            if _is_archived_ai_review(ref)
        )
    options = candidates or [[item for item in slim if item["head_sha"] in required]]
    selected = min(
        (item for item in options if len(item) <= PROV_MAX_REVISIONS),
        key=_compact_size,
        default=None,
    )
    if selected is None:
        raise ValueError("Provenance exceeds the v1 revision limit with required evidence retained")
    return selected


def _bounded_revision_summary(summary: dict[str, Any]) -> dict[str, Any]:
    reviews = summary["internal_review_succeeded"]
    retained = reviews[:10]
    if not any(_is_archived_ai_review(ref) for ref in retained):
        later_ai = next((ref for ref in reviews[10:] if _is_archived_ai_review(ref)), None)
        if later_ai is not None:
            retained[-1] = later_ai
    return {**summary, "dev_succeeded": summary["dev_succeeded"][:10], "internal_review_succeeded": retained}


def _archive_prior_revision(prior_payload: dict[str, Any] | None, new_head_sha: str) -> list[dict[str, Any]]:
    if not isinstance(prior_payload, dict):
        return []
    revs: list[dict[str, Any]] = []
    seen: set[str] = {new_head_sha}
    for old_rev in prior_payload.get("revisions") or []:
        if isinstance(old_rev, dict) and isinstance(old_rev.get("head_sha"), str):
            h = old_rev["head_sha"]
            if SHA_RE.fullmatch(h) and h not in seen:
                seen.add(h)
                revs.append(old_rev)
    prior_cur = prior_payload.get("current")
    if isinstance(prior_cur, dict) and isinstance(prior_cur.get("head_sha"), str):
        ph = prior_cur["head_sha"]
        if SHA_RE.fullmatch(ph) and ph not in seen:
            dev_succeeded: list[dict[str, str]] = []
            for d in prior_cur.get("development") or []:
                if not isinstance(d, dict):
                    continue
                role = d.get("role")
                for s in d.get("succeeded") or []:
                    if isinstance(s, dict) and _in_enum(role, DEV_ROLES):
                        dev_succeeded.append(
                            {
                                "role": role,
                                "provider": str(s.get("provider") or "unknown"),
                                "model": str(s.get("model") or "unknown"),
                                "effort": str(s.get("effort") or "unknown"),
                            }
                        )
            ir = prior_cur.get("internal_review") if isinstance(prior_cur.get("internal_review"), dict) else {}
            ir_mode = str(ir.get("mode") or "unknown")
            if ir_mode not in REVIEW_MODES:
                ir_mode = "unknown"
            # Archive ONLY review passes whose head_sha actually matches the archived revision ph.
            ir_succeeded: list[dict[str, str]] = []
            for p in ir.get("passes") or []:
                if not isinstance(p, dict) or p.get("head_sha") != ph:
                    continue
                s = p.get("succeeded")
                indep = str(p.get("independence") or "unknown")
                if isinstance(s, dict):
                    ir_succeeded.append(
                        {
                            "role": str(p.get("role") or "other"),
                            "independence": indep,
                            "provider": str(s.get("provider") or "unknown"),
                            "model": str(s.get("model") or "unknown"),
                            "effort": str(s.get("effort") or "unknown"),
                            "coverage": str(p.get("coverage") or "unconfirmed"),
                        }
                    )
                elif indep == "independent_human":
                    ir_succeeded.append(
                        {
                            "role": str(p.get("role") or "human"),
                            "independence": "independent_human",
                            "provider": "unknown",
                            "model": "unknown",
                            "effort": "unknown",
                            "coverage": str(p.get("coverage") or "unconfirmed"),
                        }
                    )
            revs.append(
                {
                    "head_sha": ph,
                    "merge_base_sha": str(prior_cur.get("merge_base_sha") or ph),
                    "change_kind": str(prior_cur.get("change_kind") or "initial"),
                    "recorded_at": str(prior_cur.get("recorded_at") or "1970-01-01T00:00:00Z"),
                    "dev_succeeded": dev_succeeded,
                    "internal_review_mode": ir_mode if ir_succeeded or ir_mode == "none" else "unknown",
                    "internal_review_succeeded": ir_succeeded,
                    "coarse_tokens": prior_cur.get("coarse_tokens"),
                }
            )
    return revs


def _load_validated_prior_payload(prior_body: str | None) -> dict[str, Any] | None:
    """Validate prior_body strictly; return None only when no provenance block is present."""
    if not prior_body:
        return None
    vres = validate_pr_provenance_body(prior_body)
    if not vres["present"]:
        return None
    if not vres["ok"] or not isinstance(vres["payload"], dict):
        raise ValueError(f"Invalid prior provenance block in --prior-body: {'; '.join(vres['errors'])}")
    return vres["payload"]


def _infer_pass_head_sha(
    *,
    explicit_review_head: str | None,
    head_sha: str,
    pass_start_ms: int,
    pass_end_ms: int,
    pr_commits: list[tuple[str, int]],
) -> str:
    """Resolve the reviewed commit SHA without guessing across ambiguous multi-commit boundaries."""
    if explicit_review_head:
        return explicit_review_head
    if len(pr_commits) <= 1:
        return head_sha
    head_commit_ms = pr_commits[-1][1]
    if pass_start_ms >= head_commit_ms and pass_end_ms >= head_commit_ms:
        return head_sha
    raise ValueError(
        "Ambiguous review pass SHA across multiple commits in this PR window; "
        "pass --review-head <sha> or --since <ISO-UTC> to attribute the reviewed snapshot explicitly."
    )


def _build_self_review_pass(
    *,
    pass_num: int,
    head_sha: str,
    scope: str,
    coverage: str,
    blocking_findings: int | None,
) -> dict[str, Any]:
    """Explicit author self-review declaration (never fabricates model attempt telemetry)."""
    return {
        "pass": pass_num,
        "role": "self_review",
        "independence": "self_same_session",
        "scope": scope,
        "head_sha": head_sha,
        "configured": None,
        "attempts": [],
        "succeeded": None,
        "coverage": coverage,
        "blocking_findings": blocking_findings,
    }


def _infer_review_mode_and_strategy(
    passes: list[dict[str, Any]],
    *,
    override_mode: str | None,
    override_strategy: str | None,
    default_when_empty: tuple[str, str] = ("none", "none"),
) -> tuple[str, str, list[dict[str, Any]]]:
    if not passes:
        mode = override_mode or default_when_empty[0]
        strategy = override_strategy or (default_when_empty[1] if mode != "none" else "none")
        if mode == "none":
            strategy = "none"
        return mode, strategy, []

    indeps = {p["independence"] for p in passes}
    if len(indeps) > 1:
        inferred_mode = "mixed"
    else:
        only_indep = next(iter(indeps))
        inferred_mode = {
            "self_same_session": "self_review",
            "independent_subagent": "independent_subagent",
            "independent_fresh_session": "independent_fresh_session",
            "independent_human": "independent_human_local",
        }.get(only_indep, "unknown")

    indep_passes = [p for p in passes if p["independence"] in ("independent_subagent", "independent_fresh_session")]
    roles_seen = {p["role"] for p in indep_passes}
    if len(indep_passes) >= 2 and len(roles_seen) == 1:
        inferred_strategy = "bounded_2pass"
    elif {"code_reviewer", "security_reviewer"}.issubset(roles_seen):
        inferred_strategy = "dual_code_and_security"
    elif "security_reviewer" in roles_seen:
        inferred_strategy = "single_pass_security"
    elif "code_reviewer" in roles_seen:
        inferred_strategy = "single_pass_code"
    else:
        inferred_strategy = "custom"

    final_mode = override_mode or inferred_mode
    final_strategy = override_strategy or inferred_strategy
    if final_mode == "none":
        return "none", "none", []
    return final_mode, final_strategy, passes


def _compact_size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _render_core_json(payload: dict[str, Any]) -> str:
    pretty = json.dumps(payload, indent=2, ensure_ascii=False).replace("-->", "--\\u003e")
    if len(pretty.encode("utf-8")) + 1 <= PROV_MAX_BYTES:
        return pretty
    return canonical_json(payload).replace("-->", "--\\u003e")


def _core_fits(payload: dict[str, Any]) -> bool:
    return (
        len(payload["revisions"]) <= PROV_MAX_REVISIONS
        and len(_render_core_json(payload).encode("utf-8")) + 1 <= PROV_MAX_BYTES
    )


def _compact_automatic_group(group: dict[str, Any]) -> dict[str, Any]:
    attempts = group["attempts"]
    ref_fields = ("provider", "model", "effort")
    successes = [attempt for attempt in attempts if attempt["outcome"] == "succeeded"]
    succeeded = group["succeeded"]
    if "pass" in group and succeeded is not None:
        successes = [a for a in successes if all(a[key] == succeeded[key] for key in ref_fields)]
    attempt = min(successes or attempts, key=_compact_size, default=None)
    if "pass" not in group and successes:
        succeeded = [{key: attempt[key] for key in ref_fields}]
    return {**group, "configured": None, "attempts": [attempt] if attempt is not None else [], "succeeded": succeeded}


def _review_witnesses(
    automatic: list[dict[str, Any]],
    declared: list[dict[str, Any]],
    *,
    review_mode: str | None,
    review_strategy: str | None,
    self_reviewed: bool,
) -> tuple[dict[str, Any], ...]:
    need_mode = review_mode not in (None, "none", "unknown") and not declared
    need_self = self_reviewed and not any(p["independence"] == "self_same_session" for p in declared)
    need_success = any(p["succeeded"] is not None for p in automatic)
    # One pass can satisfy both requirements, so compare singles before
    # keeping separate success and self-review witnesses.
    choices = (
        group for count in range(3) for group in combinations(automatic, count)
        if (not need_mode or group)
        and (not need_self or any(p["independence"] == "self_same_session" for p in group))
        and (not need_success or any(p["succeeded"] is not None for p in group))
    )
    def projected_size(group: tuple[dict[str, Any], ...]) -> int:
        compact = [_compact_automatic_group(p) for p in group] + declared
        passes = [{**p, "pass": number} for number, p in enumerate(compact, 1)]
        mode, strategy, passes = _infer_review_mode_and_strategy(
            passes, override_mode=review_mode, override_strategy=review_strategy, default_when_empty=("unknown", "unknown")
        )
        return _compact_size({"mode": mode, "strategy": strategy, "passes": passes})

    return min(choices, key=projected_size, default=())


def _fit_collected_core(
    payload: dict[str, Any],
    *,
    auto_development: int,
    auto_reviews: int,
    review_mode: str | None,
    review_strategy: str | None,
    self_reviewed: bool,
    replay_links: set[str] | None = None,
) -> None:
    """Fit the wire limit without moving the cutoff or dropping current declarations."""
    revisions = payload["revisions"]
    prior_summaries = revisions.copy()
    replay_links = replay_links or set()
    revisions[:] = [_bounded_revision_summary(summary) for summary in revisions]
    while len(revisions) > PROV_MAX_REVISIONS:
        if not _drop_optional_revision(revisions, replay_links):
            raise ValueError("Provenance exceeds the v1 revision limit with required replay checkpoints retained")
    if _core_fits(payload):
        return
    if payload["telemetry_status"] == "auto_collected":
        payload["telemetry_status"] = "partial"
        payload["missing_reason"] = "telemetry_unavailable"
    while _drop_optional_revision(revisions, replay_links):
        if _core_fits(payload):
            return
    if prior_summaries:
        revisions[:] = _compact_protected_history(prior_summaries, replay_links)
        if _core_fits(payload):
            return

    current = payload["current"]
    dev = current["development"]
    review = current["internal_review"]
    passes = review["passes"]
    auto_dev, declared_dev = dev[:auto_development], dev[auto_development:]
    auto_passes, declared_passes = passes[:auto_reviews], passes[auto_reviews:]
    successful_dev = [group for group in auto_dev if any(a["outcome"] == "succeeded" for a in group["attempts"])]
    dev_options = successful_dev or ([] if declared_dev else auto_dev)
    dev_witness = min(dev_options, key=lambda group: _compact_size(_compact_automatic_group(group)), default=None)
    review_witnesses = _review_witnesses(
        auto_passes, declared_passes, review_mode=review_mode, review_strategy=review_strategy, self_reviewed=self_reviewed
    )

    def renumber_review() -> None:
        for number, review_pass in enumerate(passes, 1):
            review_pass["pass"] = number
        review["mode"], review["strategy"], _ = _infer_review_mode_and_strategy(
            passes, override_mode=review_mode, override_strategy=review_strategy, default_when_empty=("unknown", "unknown")
        )

    removable = [(dev, item) for item in auto_dev if item is not dev_witness]
    removable.extend((passes, item) for item in auto_passes if item not in review_witnesses)
    for group, item in sorted(removable, key=lambda pair: bool(pair[1]["succeeded"])):
        group.remove(item)
        if group is passes:
            renumber_review()
        if _core_fits(payload):
            return
    dev[:] = ([_compact_automatic_group(dev_witness)] if dev_witness else []) + declared_dev
    passes[:] = [_compact_automatic_group(item) for item in review_witnesses] + declared_passes
    renumber_review()
    if not _core_fits(payload):
        raise ValueError("Provenance exceeds the v1 byte budget with required evidence retained")


def collect_pr_provenance(
    *,
    repo: Path = Path("."),
    base_ref: str | None = None,
    base_branch_name: str | None = None,
    head_rev: str = "HEAD",
    session_ids: list[str] | None = None,
    db_path: Path | None = None,
    paths: ToolkitPaths | None = None,
    manual_only: bool = False,
    missing_telemetry: str | None = None,
    change_kind: str | None = None,
    review_mode: str | None = None,
    review_strategy: str | None = None,
    review_scope: str = "full_diff",
    review_coverage: str = "unconfirmed",
    blocking_findings: int | None = None,
    self_reviewed: bool = False,
    prior_body: str | None = None,
    since_iso: str | None = None,
    review_head_rev: str | None = None,
    dev_declarations: list[str] | None = None,
    review_pass_declarations: list[str] | None = None,
    external_sessions: list[str] | None = None,
    external_stores: dict[str, Path] | None = None,
    external_adapters: dict[str, ExternalTelemetryAdapter] | None = None,
) -> dict[str, Any]:
    """Collect a validated pr-provenance:v1 record plus private local-only metrics."""
    shas = resolve_git_shas(repo, base_ref=base_ref, base_branch_name=base_branch_name, head_rev=head_rev)
    now_dt = datetime.datetime.now(datetime.timezone.utc)
    now_ms = int(now_dt.timestamp() * 1000)
    now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _finish(result: dict[str, Any], *, auto_development: int = 0, auto_reviews: int = 0) -> dict[str, Any]:
        payload = result["payload"]
        _fit_collected_core(
            payload, auto_development=auto_development, auto_reviews=auto_reviews,
            review_mode=review_mode, review_strategy=review_strategy, self_reviewed=self_reviewed,
            replay_links=replay_links,
        )
        result["digest"] = compute_digest12(payload)
        telemetry_sources = result.get("local_metrics", {}).get("telemetry_sources")
        context = _build_provenance_context(
            payload,
            telemetry_sources=telemetry_sources if isinstance(telemetry_sources, list) else None,
            prior_body=prior_body,
        )
        result["context"] = context
        result["context_digest"] = compute_digest12(context)
        return result

    prior_payload = _load_validated_prior_payload(prior_body)
    revisions = _archive_prior_revision(prior_payload, shas["head_sha"])
    resolved_change_kind = change_kind or ("fix_round" if revisions else "initial")
    if not _in_enum(resolved_change_kind, CHANGE_KINDS):
        raise ValueError(f"Unsupported change_kind: {resolved_change_kind!r}")
    if not _in_enum(review_scope, REVIEW_SCOPES):
        raise ValueError(f"Unsupported review_scope: {review_scope!r}")
    if not _in_enum(review_coverage, COVERAGE_VALUES):
        raise ValueError(f"Unsupported review_coverage: {review_coverage!r}")
    if review_mode is not None and not _in_enum(review_mode, REVIEW_MODES):
        raise ValueError(f"Unsupported review_mode: {review_mode!r}")
    if review_strategy is not None and not _in_enum(review_strategy, REVIEW_STRATEGIES):
        raise ValueError(f"Unsupported review_strategy: {review_strategy!r}")

    explicit_review_head: str | None = None
    if review_head_rev:
        rsha = _git_output(repo.resolve(), ["rev-parse", f"{review_head_rev}^{{commit}}"])
        if not rsha or not SHA_RE.fullmatch(rsha):
            raise ValueError(f"Unable to resolve --review-head commit SHA for {review_head_rev!r}")
        explicit_review_head = rsha

    raw_dev_specs = list(dev_declarations or [])
    raw_rev_specs = list(review_pass_declarations or [])
    raw_session_specs = list(session_ids or [])
    if any(not str(s or "").strip() for s in raw_session_specs):
        raise ValueError("--session ID must be non-empty")
    explicit_sessions = [str(s).strip() for s in raw_session_specs]
    explicit_external = [
        parse_external_session_spec(s, adapters=external_adapters) for s in (external_sessions or [])
    ]

    if manual_only and explicit_external:
        raise ValueError("--manual-only cannot be combined with --external-session")
    if missing_telemetry is not None and explicit_external:
        raise ValueError("--missing-telemetry cannot be combined with --external-session")
    if manual_only and raw_dev_specs:
        raise ValueError("--manual-only cannot be combined with --dev")
    if manual_only and missing_telemetry is not None:
        raise ValueError("--manual-only cannot be combined with --missing-telemetry")
    if manual_only and explicit_sessions:
        raise ValueError("--manual-only cannot be combined with --session")
    if missing_telemetry is not None and explicit_sessions:
        raise ValueError("--missing-telemetry cannot be combined with --session")

    default_dev_role = "fix_round" if resolved_change_kind == "fix_round" else "primary_author"
    declared_dev_entries = (
        _build_declared_dev_entries(raw_dev_specs, default_role=default_dev_role) if raw_dev_specs else []
    )
    declared_review_passes = [
        parse_review_pass_declaration(
            spec,
            pass_num=idx + 1,
            default_scope=review_scope,
            default_coverage=review_coverage,
            head_sha=explicit_review_head or shas["head_sha"],
            blocking_findings=blocking_findings,
        )
        for idx, spec in enumerate(raw_rev_specs)
    ]
    if len(declared_review_passes) + (1 if self_reviewed else 0) > 12:
        raise ValueError("At most 12 internal_review passes are allowed")
    if review_mode == "none" and (declared_review_passes or self_reviewed):
        raise ValueError("--review-mode none cannot be combined with --review-pass or --self-reviewed")

    _mode_expected_indep = {
        "self_review": "self_same_session",
        "independent_subagent": "independent_subagent",
        "independent_fresh_session": "independent_fresh_session",
        "independent_human_local": "independent_human",
    }
    if review_mode in _mode_expected_indep:
        exp_indep = _mode_expected_indep[review_mode]
        for dp in declared_review_passes:
            if dp["independence"] != exp_indep:
                raise ValueError(
                    f"--review-mode {review_mode!r} conflicts with --review-pass independence {dp['independence']!r}"
                )
        if self_reviewed and exp_indep != "self_same_session":
            raise ValueError(f"--review-mode {review_mode!r} cannot be combined with --self-reviewed")

    # Bound current-revision telemetry by completion timestamp:
    # 1. Explicit --since wins.
    # 2. Otherwise use exact private local-ledger millisecond watermark & hashed message IDs for the
    #    previous revision when present (captures same-second & previously in-flight turns exactly once).
    # 3. Otherwise fall back to the previous revision's whole-second recorded_at (which is ceil-rounded
    #    above prior included completion times, so exact `> since_ms` avoids dropping later same-second turns).
    since_ms: int | None = None
    excluded_msg_hashes: set[str] = set()
    replay_links: set[str] = set()
    used_coarse_prior_cutoff = False
    if since_iso is not None:
        since_ms = _parse_iso_utc_ms(since_iso)
    elif prior_payload is not None:
        prior_cur = prior_payload["current"]
        # The newest archived revision is kept even when the wire history is compacted.
        boundary_rev = prior_cur if prior_cur["head_sha"] != shas["head_sha"] else (revisions[-1] if revisions else None)
        if boundary_rev is not None:
            prior_chain_shas = [
                str(r.get("head_sha"))
                for r in revisions
                if isinstance(r, dict) and isinstance(r.get("head_sha"), str)
            ]
            wm_ms, wm_hashes, replay_links = _load_local_watermark(
                paths, repo.resolve(), boundary_rev, current_head=shas["head_sha"], chain_head_shas=prior_chain_shas
            )
            if wm_ms is not None:
                since_ms = wm_ms
                excluded_msg_hashes = wm_hashes
            else:
                since_ms = _parse_iso_utc_ms(boundary_rev["recorded_at"])
                used_coarse_prior_cutoff = True

    exact_tokens: dict[str, int] = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "reasoning": 0}
    exact_cost_usd: float = 0.0

    if manual_only:
        if review_mode is not None and not _in_enum(review_mode, MANUAL_REVIEW_MODES):
            raise ValueError(f"--manual-only cannot declare AI --review-mode {review_mode!r}")
        ir_passes: list[dict[str, Any]] = []
        for dp in declared_review_passes:
            if dp["independence"] not in ("independent_human", "self_same_session") or dp["succeeded"] is not None or dp["attempts"]:
                raise ValueError("--manual-only cannot declare AI --review-pass entries")
            ir_passes.append({**dp, "pass": len(ir_passes) + 1})
        target_mode = review_mode or ("self_review" if self_reviewed else ("none" if not ir_passes else None))
        if (self_reviewed or target_mode == "self_review") and not any(p["independence"] == "self_same_session" for p in ir_passes):
            ir_passes.append(
                _build_self_review_pass(
                    pass_num=len(ir_passes) + 1,
                    head_sha=explicit_review_head or shas["head_sha"],
                    scope=review_scope,
                    coverage=review_coverage,
                    blocking_findings=blocking_findings,
                )
            )
        if target_mode == "independent_human_local" and not any(p["independence"] == "independent_human" for p in ir_passes):
            ir_passes.append(
                {
                    "pass": len(ir_passes) + 1,
                    "role": "human",
                    "independence": "independent_human",
                    "scope": review_scope,
                    "head_sha": explicit_review_head or shas["head_sha"],
                    "configured": None,
                    "attempts": [],
                    "succeeded": None,
                    "coverage": review_coverage,
                    "blocking_findings": blocking_findings,
                }
            )
        if len(ir_passes) > 12:
            raise ValueError("At most 12 internal_review passes are allowed")
        ir_mode, ir_strategy, ir_passes = _infer_review_mode_and_strategy(
            ir_passes,
            override_mode=review_mode,
            override_strategy=review_strategy,
            default_when_empty=("none", "none"),
        )
        if not _in_enum(ir_mode, MANUAL_REVIEW_MODES):
            raise ValueError(
                f"manual_only PRs do not support internal_review mode {ir_mode!r} in pr-provenance:v1; "
                "declare either independent human review or self-review"
            )
        payload: dict[str, Any] = {
            "schema_version": PROVENANCE_SCHEMA_VERSION,
            "trust": "author_claimed",
            "authorship_mode": "manual_only",
            "telemetry_status": "manual_declared",
            "missing_reason": None,
            "current": {
                "head_sha": shas["head_sha"],
                "base_ref": shas["base_ref"],
                "merge_base_sha": shas["merge_base_sha"],
                "observed_base_sha": shas["observed_base_sha"],
                "change_kind": resolved_change_kind,
                "recorded_at": now_iso,
                "development": [
                    {
                        "role": "human_manual",
                        "actor_type": "human",
                        "configured": None,
                        "attempts": [],
                        "succeeded": [],
                    }
                ],
                "internal_review": {"mode": ir_mode, "strategy": ir_strategy, "passes": ir_passes},
                "coarse_tokens": None,
            },
            "revisions": revisions,
        }
        return _finish({
            "payload": payload,
            "local_metrics": {"exact_tokens": None, "exact_cost_usd": None},
        })

    def _build_declared_result(*, status: str, reason: str | None) -> dict[str, Any]:
        if status in ("missing", "partial"):
            if not _in_enum(reason, MISSING_REASONS):
                raise ValueError(f"Unsupported missing_telemetry reason: {reason!r}")
        elif reason is not None:
            raise ValueError("missing_reason must be null for manual_declared provenance")

        dev_entries = (
            list(declared_dev_entries)
            if declared_dev_entries
            else [
                {
                    "role": default_dev_role,
                    "actor_type": "ai",
                    "configured": None,
                    "attempts": [],
                    "succeeded": [{"provider": "unknown", "model": "unknown", "effort": "unknown"}],
                }
            ]
        )
        ir_passes_d: list[dict[str, Any]] = [{**p, "pass": idx + 1} for idx, p in enumerate(declared_review_passes)]
        if self_reviewed and not any(p["independence"] == "self_same_session" for p in ir_passes_d):
            ir_passes_d.append(
                _build_self_review_pass(
                    pass_num=len(ir_passes_d) + 1,
                    head_sha=explicit_review_head or shas["head_sha"],
                    scope=review_scope,
                    coverage=review_coverage,
                    blocking_findings=blocking_findings,
                )
            )
        default_empty = (
            ("none", "none")
            if (status == "manual_declared" and (declared_dev_entries or declared_review_passes))
            else ("unknown", "unknown")
        )
        ir_mode_d, ir_strategy_d, ir_passes_d = _infer_review_mode_and_strategy(
            ir_passes_d,
            override_mode=review_mode,
            override_strategy=review_strategy,
            default_when_empty=default_empty,
        )
        all_human_dev = bool(declared_dev_entries) and all(d["actor_type"] == "human" for d in declared_dev_entries)
        has_ai_rev = any(
            p["independence"] not in ("independent_human", "self_same_session") or p["succeeded"] is not None
            for p in ir_passes_d
        )
        if all_human_dev and not has_ai_rev:
            if not _in_enum(ir_mode_d, MANUAL_REVIEW_MODES):
                raise ValueError(
                    f"human-only PRs do not support internal_review mode {ir_mode_d!r} in pr-provenance:v1; "
                    "declare either independent human review or self-review"
                )
            authorship = "manual_only"
        else:
            authorship = "ai_assisted"
        decl_payload = {
            "schema_version": PROVENANCE_SCHEMA_VERSION,
            "trust": "author_claimed",
            "authorship_mode": authorship,
            "telemetry_status": status,
            "missing_reason": reason,
            "current": {
                "head_sha": shas["head_sha"],
                "base_ref": shas["base_ref"],
                "merge_base_sha": shas["merge_base_sha"],
                "observed_base_sha": shas["observed_base_sha"],
                "change_kind": resolved_change_kind,
                "recorded_at": now_iso,
                "development": dev_entries,
                "internal_review": {
                    "mode": ir_mode_d,
                    "strategy": ir_strategy_d,
                    "passes": ir_passes_d,
                },
                "coarse_tokens": None,
            },
            "revisions": revisions,
        }
        return _finish({
            "payload": decl_payload,
            "local_metrics": {"exact_tokens": None, "exact_cost_usd": None},
        })

    def _build_missing_result(reason: str) -> dict[str, Any]:
        if declared_dev_entries or declared_review_passes:
            return _build_declared_result(status="partial", reason=reason)
        return _build_declared_result(status="missing", reason=reason)

    if missing_telemetry is not None:
        return _build_missing_result(missing_telemetry)

    # Standalone external-client declaration when --dev is supplied without any explicit session.
    if declared_dev_entries and not explicit_sessions and not explicit_external:
        return _build_declared_result(status="manual_declared", reason=None)

    def _has_terminal_row(part: dict[str, Any] | None) -> bool:
        if not part or not part.get("found"):
            return False
        for row in part.get("messages") or []:
            if _hash_msg_id(str(row.get("id") or "")) in excluded_msg_hashes:
                continue
            if (
                row.get("error_type") is not None
                or row.get("finish") is not None
                or row.get("time_completed") is not None
            ):
                return True
        return False

    # Auto-collect strictly read-only from OpenCode V2 SQLite and pluggable external-client adapters.
    auto_env = not explicit_sessions and not explicit_external
    roots = list(explicit_sessions)
    if auto_env and os.environ.get("OPENCODE_SESSION_ID"):
        roots = [os.environ["OPENCODE_SESSION_ID"].strip()]

    parts: list[dict[str, Any]] = []
    oc_part: dict[str, Any] | None = None
    if roots:
        target_db = db_path or default_opencode_db()
        oc_part = _collect_sessions_readonly(target_db, roots, since_ms=since_ms)
    opencode_has_rows = _has_terminal_row(oc_part)
    ext_parts = collect_external_telemetry(
        explicit_external,
        parse_ref=parse_model_ref,
        env=os.environ if auto_env else None,
        stores=external_stores,
        since_ms=since_ms,
        inclusive_since=bool(excluded_msg_hashes),
        adapters=external_adapters,
    )
    ext_has_rows = any(_has_terminal_row(p) for p in ext_parts)
    if oc_part is not None and not (auto_env and not opencode_has_rows and ext_has_rows):
        parts.append(oc_part)
    parts.extend(ext_parts)
    collected = merge_collected_telemetry(parts) if parts else {"found": False, "reason": "telemetry_unavailable"}
    if not collected.get("found") or not collected.get("messages"):
        reason = collected.get("reason") or "telemetry_unavailable"
        if not _in_enum(reason, MISSING_REASONS):
            reason = "telemetry_unavailable"
        return _build_missing_result(reason)

    default_cfg_model, agent_cfg_models = _load_configured_models(paths)
    sessions_map: dict[str, dict[str, Any]] = collected["sessions"]
    dev_sessions: set[str] = collected.get("dev_sessions") or set()
    root_of: dict[str, str] = collected["root_of"]
    roots_of: dict[str, list[str]] = collected.get("roots_of") or {}
    present_roots: list[str] = collected["root_ids"]
    missing_roots: list[str] = collected.get("missing_roots") or []
    user_turns_by_session: dict[str, list[tuple[int, str]]] = collected.get("user_turns_by_session") or {}
    root_ids_set = set(present_roots)

    dev_attempts_by_role: dict[str, list[dict[str, Any]]] = defaultdict(list)
    dev_agent_by_role: dict[str, str] = {}
    dev_has_external_by_role: dict[str, bool] = defaultdict(bool)
    dev_has_opencode_by_role: dict[str, bool] = defaultdict(bool)
    contributing_sources: set[str] = set()
    all_rows_have_tokens = not bool(collected.get("incomplete_tokens"))
    dev_message_times_ms: list[int] = []
    # Segment reviewer sessions by user-turn boundaries so continued subagent passes stay distinct.
    review_pass_buckets: dict[tuple[str, int], dict[str, Any]] = {}
    review_bucket_order: list[tuple[str, int]] = []
    roots_with_terminal_rows: set[str] = set()
    terminal_row_count = 0
    max_included_done_ms = 0
    included_msg_hashes: list[str] = []

    for row in collected["messages"]:
        msg_hash = _hash_msg_id(str(row["id"] or ""))
        if msg_hash in excluded_msg_hashes:
            continue
        err_type = row["error_type"]
        err_status = row["error_status"]
        finish = row["finish"]
        if err_type == "aborted" or finish == "aborted":
            outcome = "aborted"
            fcat: str | None = "aborted"
        elif err_type is not None or finish == "error":
            outcome = "failed"
            fcat = row.get("failure_category") or _classify_error_category(err_type, err_status)
        elif row["time_completed"] is not None or finish is not None:
            outcome = "succeeded"
            fcat = None
        else:
            # Skip unfinished/streaming in-flight turn (even with partial output tokens).
            continue

        terminal_row_count += 1
        included_msg_hashes.append(msg_hash)
        tc_val = row["time_completed"]
        done_ms = int(tc_val) if isinstance(tc_val, (int, float)) and not isinstance(tc_val, bool) else int(row["time_created"] or 0)
        if done_ms > max_included_done_ms:
            max_included_done_ms = done_ms

        sid = row["session_id"]
        if sid in roots_of:
            roots_with_terminal_rows.update(roots_of[sid])
        elif sid in root_of:
            roots_with_terminal_rows.add(root_of[sid])
        if sid in root_ids_set:
            roots_with_terminal_rows.add(sid)
        sess = sessions_map.get(sid) or {}
        is_external = bool(row.get("external"))
        contributing_sources.add(str(row.get("external")) if is_external else "opencode")
        message_agent = row.get("agent")
        agent = str(message_agent or sess.get("agent") or "unknown").strip() or "unknown"

        m_ref = parse_model_ref(
            {
                "providerID": row["provider_id"],
                "id": row["model_id"],
                "variant": row["variant"],
            }
        ) or {"provider": "unknown", "model": "unknown", "effort": "unknown"}

        if row.get("has_tokens") is False:
            all_rows_have_tokens = False

        exact_tokens["input"] += int(row["tok_in"] or 0)
        exact_tokens["output"] += int(row["tok_out"] or 0)
        exact_tokens["reasoning"] += int(row["tok_reas"] or 0)
        exact_tokens["cache_read"] += int(row["tok_cread"] or 0)
        exact_tokens["cache_write"] += int(row["tok_cwrite"] or 0)
        try:
            exact_cost_usd += float(row["cost_usd"] or 0.0)
        except (TypeError, ValueError):
            pass

        attempt_obj = {
            "provider": m_ref["provider"],
            "model": m_ref["model"],
            "effort": m_ref["effort"],
            "outcome": outcome,
            "failure_category": fcat,
        }
        msg_time_ms = int(row["time_created"] or 0)

        if agent in _REVIEW_AGENT_TO_ROLE:
            # Classify strictly from structural session lineage (independent of which sessions were passed):
            # dev-history session => self_same_session; any child session (parent_id set) => independent_subagent;
            # standalone top-level reviewer session (parent_id is None) => independent_fresh_session.
            parent_sid = sess.get("parent_id")
            if sid in dev_sessions:
                independence = "self_same_session"
                rev_role = "self_review"
            elif parent_sid:
                independence = "independent_subagent"
                rev_role = _REVIEW_AGENT_TO_ROLE[agent]
            else:
                independence = "independent_fresh_session"
                rev_role = _REVIEW_AGENT_TO_ROLE[agent]

            turns = user_turns_by_session.get(sid) or []
            seg_idx = 0
            seg_user_ms: int | None = None
            for t_ms, _ in turns:
                if t_ms <= msg_time_ms:
                    seg_idx += 1
                    seg_user_ms = t_ms
            pass_start_candidate = min(seg_user_ms, msg_time_ms) if seg_user_ms is not None else msg_time_ms
            bkey = (sid, seg_idx)
            if bkey not in review_pass_buckets:
                review_pass_buckets[bkey] = {
                    "agent": agent,
                    "external": is_external,
                    "role": rev_role,
                    "independence": independence,
                    "attempts": [],
                    "first_ms": pass_start_candidate,
                    "last_ms": max(msg_time_ms, done_ms),
                }
                review_bucket_order.append(bkey)
            review_pass_buckets[bkey]["attempts"].append(attempt_obj)
            if pass_start_candidate < review_pass_buckets[bkey]["first_ms"]:
                review_pass_buckets[bkey]["first_ms"] = pass_start_candidate
            if max(msg_time_ms, done_ms) > review_pass_buckets[bkey]["last_ms"]:
                review_pass_buckets[bkey]["last_ms"] = max(msg_time_ms, done_ms)
        else:
            dev_message_times_ms.append(msg_time_ms)
            role = sess.get("dev_role") or _AGENT_TO_DEV_ROLE.get(
                agent, "primary_author" if (sid in root_ids_set and not sess.get("parent_id")) else "other"
            )
            if resolved_change_kind == "fix_round" and role == "primary_author":
                role = "fix_round"
            dev_attempts_by_role[role].append(attempt_obj)
            if is_external:
                dev_has_external_by_role[role] = True
            else:
                dev_has_opencode_by_role[role] = True
                dev_agent_by_role.setdefault(role, agent)

    # Determine missing/partial telemetry AFTER filtering in-flight and out-of-window turns.
    if terminal_row_count == 0:
        return _build_missing_result("telemetry_unavailable")

    empty_roots = [sid for sid in present_roots if sid not in roots_with_terminal_rows]
    has_incomplete_roots = bool(missing_roots or empty_roots)

    truncated_telemetry = bool(collected.get("truncated"))
    development_entries: list[dict[str, Any]] = []
    for role, raw_attempts in dev_attempts_by_role.items():
        collapsed, att_trunc = _collapse_consecutive_attempts(raw_attempts, max_items=20)
        if att_trunc:
            truncated_telemetry = True
        succeeded_refs: list[dict[str, str]] = []
        seen_s: set[tuple[str, str, str]] = set()
        for a in collapsed:
            if a["outcome"] == "succeeded":
                k = (a["provider"], a["model"], a["effort"])
                if k not in seen_s:
                    seen_s.add(k)
                    succeeded_refs.append({"provider": a["provider"], "model": a["model"], "effort": a["effort"]})
        if len(succeeded_refs) > 10:
            succeeded_refs = succeeded_refs[-10:]
            truncated_telemetry = True
        agent_key = dev_agent_by_role.get(role, "")
        cfg_ref = (
            None
            if (dev_has_external_by_role.get(role) or not dev_has_opencode_by_role.get(role))
            else (agent_cfg_models.get(agent_key) or (default_cfg_model if agent_key in ("build", "plan") else None))
        )
        development_entries.append(
            {
                "role": role,
                "actor_type": "ai",
                "configured": cfg_ref,
                "attempts": collapsed,
                "succeeded": succeeded_refs,
            }
        )

    observed_dev_telemetry = bool(development_entries)
    if declared_dev_entries:
        development_entries.extend(declared_dev_entries)
    if len(development_entries) > 20:
        development_entries = development_entries[-20:]
        truncated_telemetry = True
    if not development_entries:
        # Only reviewer session(s) had telemetry in this window -> mark partial, never fabricate dev attempts.
        development_entries.append(
            {
                "role": "primary_author",
                "actor_type": "ai",
                "configured": None if (contributing_sources - {"opencode"}) else default_cfg_model,
                "attempts": [],
                "succeeded": [{"provider": "unknown", "model": "unknown", "effort": "unknown"}],
            }
        )

    pr_commits = _resolve_pr_commits(repo.resolve(), shas["merge_base_sha"], shas["head_sha"])
    # Reserve slots for explicit --review-pass and --self-reviewed declarations and retain newest auto passes on overflow.
    has_declared_self_review = any(dp["independence"] == "self_same_session" for dp in declared_review_passes)
    reserved_pass_slots = len(declared_review_passes) + (1 if (self_reviewed and not has_declared_self_review) else 0)
    max_indep_passes = max(0, 12 - reserved_pass_slots)
    if len(review_bucket_order) > max_indep_passes:
        selected_review_keys = review_bucket_order[-max_indep_passes:] if max_indep_passes > 0 else []
        successful_keys = {
            key for key in review_bucket_order
            if any(attempt["outcome"] == "succeeded" for attempt in review_pass_buckets[key]["attempts"])
        }
        if selected_review_keys and successful_keys and not successful_keys.intersection(selected_review_keys):
            earlier = next(key for key in reversed(review_bucket_order) if key in successful_keys)
            selected_review_keys[0] = earlier
        truncated_telemetry = True
    else:
        selected_review_keys = review_bucket_order

    review_passes: list[dict[str, Any]] = []
    for bkey in selected_review_keys:
        rs = review_pass_buckets[bkey]
        # Compute the winning reviewer from the original ordered attempts BEFORE collapsing.
        succ_att = next((a for a in reversed(rs["attempts"]) if a["outcome"] == "succeeded"), None)
        succ = (
            {"provider": succ_att["provider"], "model": succ_att["model"], "effort": succ_att["effort"]}
            if succ_att is not None
            else None
        )
        collapsed, att_trunc = _collapse_consecutive_attempts(rs["attempts"], max_items=20)
        if att_trunc:
            truncated_telemetry = True
            if succ is not None and not _matches_succeeded_attempt(succ, collapsed) and succ_att is not None:
                collapsed = [succ_att, *collapsed[-(20 - 1) :]]
        cfg_ref = None if rs.get("external") else (agent_cfg_models.get(rs["agent"]) or default_cfg_model)
        pass_head_sha = _infer_pass_head_sha(
            explicit_review_head=explicit_review_head,
            head_sha=shas["head_sha"],
            pass_start_ms=rs["first_ms"],
            pass_end_ms=rs["last_ms"],
            pr_commits=pr_commits,
        )
        review_passes.append(
            {
                "pass": len(review_passes) + 1,
                "role": rs["role"],
                "independence": rs["independence"],
                "scope": "trust_boundary" if rs["role"] == "security_reviewer" and review_scope == "full_diff" else review_scope,
                "head_sha": pass_head_sha,
                "configured": cfg_ref,
                "attempts": collapsed,
                "succeeded": succ,
                "coverage": review_coverage,
                "blocking_findings": blocking_findings,
            }
        )

    auto_review_count = len(review_passes)
    for dp in declared_review_passes:
        review_passes.append({**dp, "pass": len(review_passes) + 1})

    if self_reviewed and not any(p["independence"] == "self_same_session" for p in review_passes):
        review_passes.append(
            _build_self_review_pass(
                pass_num=len(review_passes) + 1,
                head_sha=explicit_review_head or shas["head_sha"],
                scope=review_scope,
                coverage=review_coverage,
                blocking_findings=blocking_findings,
            )
        )

    final_mode, final_strategy, review_passes = _infer_review_mode_and_strategy(
        review_passes,
        override_mode=review_mode,
        override_strategy=review_strategy,
        default_when_empty=("none", "none"),
    )

    coarse_boundary_ambiguous = used_coarse_prior_cutoff and bool(collected.get("ambiguous_boundary"))
    has_manual_supplement = bool(declared_dev_entries or declared_review_passes)
    is_partial = has_incomplete_roots or not observed_dev_telemetry or truncated_telemetry or coarse_boundary_ambiguous or has_manual_supplement
    telemetry_status = "partial" if is_partial else "auto_collected"
    missing_reason = (
        ("external_client" if has_manual_supplement and not (has_incomplete_roots or not observed_dev_telemetry or truncated_telemetry or coarse_boundary_ambiguous) else "telemetry_unavailable")
        if is_partial
        else None
    )

    # Ceil-round recorded_at above max included completion time so exact `> since_ms` boundaries
    # never double-count turns included in this revision without dropping later same-second turns.
    recorded_sec = max(now_ms // 1000, (max_included_done_ms + 999) // 1000)
    recorded_at_iso = datetime.datetime.fromtimestamp(recorded_sec, tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    payload = {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "trust": "author_claimed",
        "authorship_mode": "ai_assisted",
        "telemetry_status": telemetry_status,
        "missing_reason": missing_reason,
        "current": {
            "head_sha": shas["head_sha"],
            "base_ref": shas["base_ref"],
            "merge_base_sha": shas["merge_base_sha"],
            "observed_base_sha": shas["observed_base_sha"],
            "change_kind": resolved_change_kind,
            "recorded_at": recorded_at_iso,
            "development": development_entries[:20],
            "internal_review": {
                "mode": final_mode,
                "strategy": final_strategy,
                "passes": review_passes,
            },
            "coarse_tokens": make_coarse_tokens(exact_tokens) if all_rows_have_tokens else None,
        },
        "revisions": revisions,
    }

    recorded_msg_hashes = (
        list(dict.fromkeys([*included_msg_hashes, *sorted(excluded_msg_hashes)]))
        if (since_ms is not None and max_included_done_ms == since_ms and excluded_msg_hashes)
        else included_msg_hashes
    )

    return _finish({
        "payload": payload,
        "local_metrics": {
            "exact_tokens": exact_tokens if all_rows_have_tokens else None,
            "exact_cost_usd": None if (contributing_sources - {"opencode"}) else round(exact_cost_usd, 6),
            "watermark_done_ms": max_included_done_ms,
            "included_msg_hashes": recorded_msg_hashes,
            "telemetry_sources": sorted(contributing_sources),
        },
    }, auto_development=len(development_entries) - len(declared_dev_entries), auto_reviews=auto_review_count)


def _latest_prior_independent_review(revisions: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]] | None:
    """Return (head_sha, independent_review_entries) from the latest prior revision with an independent review."""
    for rev in reversed(revisions):
        if not isinstance(rev, dict):
            continue
        indep_entries = [
            r
            for r in (rev.get("internal_review_succeeded") or [])
            if isinstance(r, dict) and r.get("independence") in _INDEPENDENT_REVIEW_KINDS
        ]
        if indep_entries:
            return str(rev.get("head_sha") or ""), indep_entries
        if rev.get("internal_review_mode") == "independent_human_local":
            return str(rev.get("head_sha") or ""), [
                {
                    "role": "human",
                    "independence": "independent_human",
                    "provider": "unknown",
                    "model": "unknown",
                    "effort": "unknown",
                    "coverage": "unconfirmed",
                }
            ]
    return None


def _prior_revision_ai_review_exists(revisions: list[dict[str, Any]]) -> bool:
    for rev in revisions:
        if not isinstance(rev, dict):
            continue
        if any(_is_archived_ai_review(ref) for ref in rev.get("internal_review_succeeded") or []):
            return True
    return False


def _collect_prior_dev_tokens(revisions: list[dict[str, Any]], *, exclude: set[str] | None = None) -> list[str]:
    tokens: list[str] = []
    seen = set(exclude or ())
    for rev in revisions:
        if not isinstance(rev, dict):
            continue
        for d in rev.get("dev_succeeded") or []:
            if isinstance(d, dict):
                tok = f"`{format_model_ref(d)}`"
                if tok not in seen:
                    seen.add(tok)
                    tokens.append(tok)
    return tokens


def render_pr_provenance_markdown(
    payload: dict[str, Any],
    *,
    context_payload: dict[str, Any] | None = None,
) -> str:
    """Render the strict v1 witness and, when supplied, its separate optional context block."""
    cur = payload["current"]
    short_head = cur["head_sha"][:7]
    short_mb = cur["merge_base_sha"][:7]

    dev_parts: list[str] = []
    for d in cur["development"]:
        if d["actor_type"] == "human":
            dev_parts.append(f"`{d['role']}`: human")
            continue
        succ = ", ".join(f"`{format_model_ref(s)}`" for s in d["succeeded"]) or "`none`"
        attempts_list = d["attempts"]
        last_succ_idx = max((i for i, a in enumerate(attempts_list) if a["outcome"] == "succeeded"), default=-1)
        preceding_failed = [
            f"`{format_model_ref(a)}` [`{a['failure_category'] or a['outcome']}`]"
            for i, a in enumerate(attempts_list)
            if i < last_succ_idx and a["outcome"] in ("failed", "aborted")
        ]
        trailing_failed = [
            f"`{format_model_ref(a)}` [`{a['failure_category'] or a['outcome']}`]"
            for i, a in enumerate(attempts_list)
            if i > last_succ_idx and a["outcome"] in ("failed", "aborted")
        ]
        notes: list[str] = []
        if preceding_failed:
            notes.append(f"fallback after {', '.join(preceding_failed)}")
        if trailing_failed:
            notes.append(f"failed attempts: {', '.join(trailing_failed)}")
        detail = f"{succ} ({'; '.join(notes)})" if notes else succ
        dev_parts.append(f"`{d['role']}`: {detail}")
    dev_line = "; ".join(dev_parts) if dev_parts else "none"

    ir = cur["internal_review"]
    if ir["mode"] == "none":
        ir_line = "`none`"
    elif not ir["passes"]:
        ir_line = f"`{ir['mode']}` (`{ir['strategy']}`)"
    else:
        pass_parts = []
        for p in ir["passes"]:
            m_str = format_model_ref(p["succeeded"]) if p["succeeded"] else ("human" if p["independence"] == "independent_human" else "none")
            pass_parts.append(f"P{p['pass']} `{p['role']}` `{m_str}` (`{p['scope']}`, `{p['coverage']}`, @`{p['head_sha'][:7]}`)")
        ir_line = f"`{ir['mode']}` (`{ir['strategy']}`) — " + "; ".join(pass_parts)

    lines = [
        "## Provenance",
        "",
        f"- **Authorship / telemetry:** `{payload['authorship_mode']}` (`{payload['telemetry_status']}`)"
        + (f" [`{payload['missing_reason']}`]" if payload.get("missing_reason") else "")
        + f" — HEAD `{short_head}` (base `{cur['base_ref']}`, merge-base `{short_mb}`)",
        f"- **Development:** {dev_line}",
        f"- **Internal review:** {ir_line}",
    ]
    ct = cur.get("coarse_tokens")
    if isinstance(ct, dict):
        tok_line = (
            f"in `{ct['input']}` / cache-read `{ct['cache_read']}` / "
            f"out `{ct['output']}` / reasoning `{ct['reasoning']}` (`{ct['granularity']}` rounded)"
        )
        lines.append(f"- **Coarse tokens:** {tok_line}")

    revs = payload.get("revisions") or []
    if revs:
        rev_heads = ", ".join(f"`{r['head_sha'][:7]}`" for r in revs[-5:])
        prior_suffix = ""
        if ir["mode"] in ("self_review", "none", "unknown"):
            latest_indep = _latest_prior_independent_review(revs)
            if latest_indep is not None:
                indep_sha, indep_entries = latest_indep
                indep_parts: list[str] = []
                for entry in indep_entries:
                    m_str = "human" if entry["independence"] == "independent_human" else format_model_ref(entry)
                    indep_parts.append(f"`{entry['role']}` `{m_str}` (`{entry['coverage']}`)")
                prior_suffix = f"; latest independent review @`{indep_sha[:7]}`: " + "; ".join(indep_parts)
        lines.append(f"- **Prior revisions:** {len(revs)} ({rev_heads}{prior_suffix})")

    json_text = _render_core_json(payload)
    lines.extend(["", "<!-- pr-provenance:v1", json_text, "-->"])
    if context_payload is not None:
        context_text = json.dumps(context_payload, indent=2, ensure_ascii=False).replace("-->", "--\\u003e")
        lines.extend(["", f"<!-- {PROVENANCE_CONTEXT_MARKER}", context_text, "-->"])
    return "\n".join(lines) + "\n"


def render_upstream_models_markdown(payload: dict[str, Any]) -> str:
    """Render Profile B compact '## Models used' bullets for upstream PRs (no hidden JSON)."""
    cur = payload["current"]
    revs = payload.get("revisions") or []
    head_short = cur["head_sha"][:7]

    if payload["authorship_mode"] == "manual_only":
        prior_dev_tokens = _collect_prior_dev_tokens(revs)
        if prior_dev_tokens:
            dev_line = f"manual only at HEAD `{head_short}` (earlier revisions: {', '.join(prior_dev_tokens)})"
        elif _prior_revision_ai_review_exists(revs):
            dev_line = f"manual only at HEAD `{head_short}` (earlier revisions used AI review)"
        else:
            dev_line = "manual only (no AI models)"
    else:
        dev_tokens: list[str] = []
        seen_dev: set[str] = set()
        for d in cur["development"]:
            if d["actor_type"] == "human":
                if "human" not in seen_dev:
                    seen_dev.add("human")
                    dev_tokens.append("human")
                continue
            for s in d["succeeded"]:
                tok = f"`{format_model_ref(s)}`"
                if tok not in seen_dev:
                    seen_dev.add(tok)
                    dev_tokens.append(tok)
        prior_dev_tokens = _collect_prior_dev_tokens(revs, exclude=seen_dev)
        if dev_tokens == ["human"] and prior_dev_tokens:
            dev_line = f"human at HEAD `{head_short}` (earlier revisions: {', '.join(prior_dev_tokens)})"
        elif dev_tokens:
            dev_line = ", ".join(dev_tokens)
            if prior_dev_tokens:
                dev_line += f" (earlier revisions: {', '.join(prior_dev_tokens)})"
        elif prior_dev_tokens:
            dev_line = f"`unknown` at HEAD `{head_short}` (earlier revisions: {', '.join(prior_dev_tokens)})"
        else:
            dev_line = "`unknown`"

    ir = cur["internal_review"]
    rev_tokens: list[str] = []
    seen_rev: set[str] = set()
    for p in ir["passes"]:
        label = _UPSTREAM_REVIEW_LABELS.get(p["role"], p["role"])
        p_sha = str(p.get("head_sha") or "")[:7]
        sha_note = f", @`{p_sha}`" if p_sha and p_sha != head_short else ""
        if p["succeeded"]:
            entry = f"`{format_model_ref(p['succeeded'])}` ({label}{sha_note})"
        elif p["independence"] == "independent_human":
            entry = f"human (@`{p_sha}`)" if sha_note else "human"
        elif p["role"] == "self_review":
            entry = f"self-review (@`{p_sha}`)" if sha_note else "self-review"
        else:
            entry = f"`none` ({label}{sha_note})"
        if entry not in seen_rev:
            seen_rev.add(entry)
            rev_tokens.append(entry)

    if rev_tokens:
        ir_line = ", ".join(rev_tokens)
    elif ir["mode"] == "none":
        ir_line = "none"
    else:
        ir_line = ir["mode"]

    if ir["mode"] in ("none", "self_review", "unknown"):
        prior_indep_tokens: list[str] = []
        seen_prior_indep: set[str] = set()
        latest_indep = _latest_prior_independent_review(revs)
        if latest_indep is not None:
            _, indep_entries = latest_indep
            for entry in indep_entries:
                label = _UPSTREAM_REVIEW_LABELS.get(entry["role"], entry["role"])
                tok = "human" if entry["independence"] == "independent_human" else f"`{format_model_ref(entry)}` ({label})"
                if tok not in seen_prior_indep:
                    seen_prior_indep.add(tok)
                    prior_indep_tokens.append(tok)
        prior_other_ai_tokens: list[str] = []
        seen_prior_other: set[str] = set(seen_rev)
        for rev in revs:
            if not isinstance(rev, dict):
                continue
            for entry in rev.get("internal_review_succeeded") or []:
                if not isinstance(entry, dict):
                    continue
                indep_kind = entry.get("independence")
                if indep_kind == "independent_human":
                    continue
                label = _UPSTREAM_REVIEW_LABELS.get(entry.get("role", "other"), str(entry.get("role", "other")))
                tok = f"`{format_model_ref(entry)}` ({label})"
                if indep_kind in _INDEPENDENT_REVIEW_KINDS:
                    if tok not in seen_prior_indep:
                        seen_prior_indep.add(tok)
                        prior_indep_tokens.append(tok)
                elif tok not in seen_prior_other and tok not in seen_prior_indep:
                    seen_prior_other.add(tok)
                    prior_other_ai_tokens.append(tok)
        notes: list[str] = []
        if prior_indep_tokens:
            notes.append(f"prior independent review: {', '.join(prior_indep_tokens)}")
        if prior_other_ai_tokens:
            notes.append(f"earlier revisions: {', '.join(prior_other_ai_tokens)}")
        if notes:
            ir_line = f"{ir_line} ({'; '.join(notes)})"
    else:
        prior_ai_rev_tokens: list[str] = []
        seen_prior_ai = set(seen_rev)
        for rev in revs:
            if not isinstance(rev, dict):
                continue
            for entry in rev.get("internal_review_succeeded") or []:
                if _is_archived_ai_review(entry):
                    label = _UPSTREAM_REVIEW_LABELS.get(entry.get("role", "other"), str(entry.get("role", "other")))
                    tok = f"`{format_model_ref(entry)}` ({label})"
                    if tok not in seen_prior_ai:
                        seen_prior_ai.add(tok)
                        prior_ai_rev_tokens.append(tok)
        if prior_ai_rev_tokens:
            ir_line = f"{ir_line} (earlier revisions: {', '.join(prior_ai_rev_tokens)})"

    return "\n".join(
        [
            "## Models used",
            "",
            f"- **Development:** {dev_line}",
            f"- **Internal review:** {ir_line}",
            "",
        ]
    )


def render_plain_disclosure(payload: dict[str, Any]) -> str:
    """Concise human-only summary for upstream repositories that request AI disclosure."""
    cur = payload["current"]
    head_short = cur["head_sha"][:7]
    if payload["authorship_mode"] == "manual_only":
        revs = payload.get("revisions") or []
        prior_ai = any(_prior_revision_has_ai(revision) for revision in revs if isinstance(revision, dict))
        if prior_ai:
            return f"Authorship: manual only at HEAD {head_short}; earlier revisions used AI models (see Provenance revisions)."
        return f"Authorship: manual only (no AI models used; HEAD {head_short})."
    dev_models = sorted({format_model_ref(s) for d in cur["development"] for s in d["succeeded"]})
    ir = cur["internal_review"]
    rev_entries: list[str] = []
    for p in ir["passes"]:
        p_sha = str(p.get("head_sha") or "")[:7]
        m = format_model_ref(p["succeeded"]) if p.get("succeeded") else p["role"]
        label = f"{m}@{p_sha}" if p_sha and p_sha != head_short else m
        if label not in rev_entries:
            rev_entries.append(label)
    return (
        f"AI-assisted development ({', '.join(dev_models) or 'unknown'}) at HEAD {head_short}; "
        f"local review: {ir['mode']}"
        + (f" ({', '.join(rev_entries)})" if rev_entries else "")
        + "."
    )


def default_local_ledger_path(paths: ToolkitPaths) -> Path:
    return paths.toolkit_data_dir / "pr-provenance.jsonl"


def append_local_provenance_ledger(
    paths: ToolkitPaths,
    *,
    payload: dict[str, Any],
    pr_ref: str,
    scope: str = "owned",
    local_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append a provenance record + private local metrics to 0600 pr-provenance.jsonl (refuses symlinks)."""
    if scope not in ("owned", "upstream_local"):
        raise ValueError(f"Unsupported ledger scope: {scope!r}")
    if not pr_ref or len(pr_ref) > 200:
        raise ValueError("pr_ref must be a non-empty identifier such as 'owner/repo#123'")

    data_dir = paths.toolkit_data_dir
    if data_dir.is_symlink():
        raise RuntimeError(f"Refusing to write ledger under symlinked directory: {data_dir}")

    entry = {
        "recorded_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pr_ref": pr_ref,
        "scope": scope,
        "digest": compute_digest12(payload),
        "provenance": payload,
        "local_metrics": local_metrics or {"exact_tokens": None, "exact_cost_usd": None},
    }
    line = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"

    with _config_write_lock(paths):
        ledger_path = default_local_ledger_path(paths)
        if ledger_path.is_symlink():
            raise RuntimeError(f"Refusing to append to symlinked ledger file: {ledger_path}")
        flags = os.O_CREAT | os.O_APPEND | os.O_WRONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(str(ledger_path), flags, 0o600)
        try:
            os.fchmod(fd, 0o600)
            orig_size = os.fstat(fd).st_size
            raw_bytes = line.encode("utf-8")
            written = 0
            try:
                while written < len(raw_bytes):
                    n = os.write(fd, raw_bytes[written:])
                    if n <= 0:
                        raise OSError("Short write appending to provenance ledger")
                    written += n
            except BaseException:
                os.ftruncate(fd, orig_size)
                raise
        finally:
            os.close(fd)

    return {
        "ok": True,
        "ledger_path": str(ledger_path),
        "pr_ref": pr_ref,
        "scope": scope,
        "digest": entry["digest"],
    }
