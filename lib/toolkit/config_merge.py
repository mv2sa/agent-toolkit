"""JSONC parsing, deep merge, atomic 0600 publishing, and output redaction."""

from __future__ import annotations

import copy
import errno
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

_SENSITIVE_KEY_RE = re.compile(
    r"(key|token|secret|password|passwd|auth|credential|cookie|bearer|private)",
    re.IGNORECASE,
)
_URL_CRED_RE = re.compile(r"(https?://)([^/@\s]+)@", re.IGNORECASE)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_SECRET_VALUE_RE = re.compile(
    r"\b(sk-[A-Za-z0-9_-]{12,}|gh[pou]_[A-Za-z0-9]{16,}|op:[0-9a-f]{32,})\b"
)

VALID_V2_POLICY_ACTIONS: frozenset[str] = frozenset(
    {
        "provider.use",
        "tool.use",
        "integration.connect",
        "integration.use",
        "mcp.use",
        "skill.use",
        "plugin.use",
        "websearch.use",
        "experimental.server.pair",
    }
)
VALID_POLICY_EFFECTS: frozenset[str] = frozenset({"allow", "deny"})


def validate_v2_policies(policies: Any) -> list[str]:
    """Validate OpenCode V2 `policies` array so invalid statements cannot be silently dropped."""
    if policies is None:
        return []
    if not isinstance(policies, list):
        return ["policies must be a list of statement objects"]
    errors: list[str] = []
    for idx, stmt in enumerate(policies):
        if not isinstance(stmt, dict):
            errors.append(f"policies[{idx}] must be an object")
            continue
        action = stmt.get("action")
        resource = stmt.get("resource")
        effect = stmt.get("effect")
        if not isinstance(action, str) or action not in VALID_V2_POLICY_ACTIONS:
            errors.append(
                f"policies[{idx}].action {action!r} is not a valid OpenCode V2 policy action "
                f"(valid: {', '.join(sorted(VALID_V2_POLICY_ACTIONS))})"
            )
        if not isinstance(resource, str) or not resource.strip():
            errors.append(f"policies[{idx}].resource must be a non-empty string")
        if not isinstance(effect, str) or effect not in VALID_POLICY_EFFECTS:
            errors.append(f"policies[{idx}].effect {effect!r} must be 'allow' or 'deny'")
    return errors


def strip_jsonc(text: str) -> str:
    """Strip // and /* */ comments and trailing commas ONLY outside string literals."""
    # Pass 1: strip comments outside strings
    no_comments: list[str] = []
    i = 0
    n = len(text)
    in_str = False
    esc = False
    while i < n:
        ch = text[i]
        if in_str:
            no_comments.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            no_comments.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        no_comments.append(ch)
        i += 1

    # Pass 2: remove trailing commas before } or ] ONLY outside string literals
    src = "".join(no_comments)
    out: list[str] = []
    i = 0
    n = len(src)
    in_str = False
    esc = False
    while i < n:
        ch = src[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and src[j] in " \t\r\n":
                j += 1
            if j < n and src[j] in "}]":
                i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def load_jsonc(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    data = json.loads(strip_jsonc(raw))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Deterministically merge overlay onto base.

    Dicts merge recursively; lists concatenate with exact-item dedup for policies
    or replace otherwise; scalars replace.
    """
    result = copy.deepcopy(base)
    for k, v in overlay.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = deep_merge(result[k], v)
        elif k == "policies" and isinstance(result.get(k), list) and isinstance(v, list):
            merged = list(result[k])
            for item in v:
                if item not in merged:
                    merged.append(copy.deepcopy(item))
            result[k] = merged
        else:
            result[k] = copy.deepcopy(v)
    return result


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def sync_directory(path: Path) -> None:
    """Make earlier renames and deletions in a folder permanent, so a power cut cannot undo them."""
    try:
        directory = os.open(path, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError as exc:
        # Some filesystems cannot flush one folder, and a folder can be writable but not readable.
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EACCES):
            raise
        os.sync()


def make_directory(path: Path) -> None:
    """Create a folder and its missing parents, so that a power cut cannot lose them with a file saved inside."""
    missing = [folder for folder in (path, *path.parents) if not folder.exists()]
    path.mkdir(parents=True, exist_ok=True)
    for folder in reversed(missing):
        sync_directory(folder.parent)


def atomic_write_private(path: Path, content: str, mode: int = 0o600) -> str:
    """Atomically write UTF-8 text with private permissions and fsync."""
    make_directory(path.parent)
    data = content.encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
        os.chmod(path, mode)
        sync_directory(path.parent)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return sha256_bytes(data)


def redact_value(obj: Any, *, key_hint: str = "") -> Any:
    """Recursively redact sensitive keys, URLs with creds, and secret-shaped tokens."""
    if _SENSITIVE_KEY_RE.search(key_hint) and not isinstance(obj, (dict, list)):
        return "[REDACTED]"
    if isinstance(obj, dict):
        return {k: redact_value(v, key_hint=str(k)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_value(v, key_hint=key_hint) for v in obj]
    if isinstance(obj, str):
        s = _URL_CRED_RE.sub(r"\1[REDACTED]@", obj)
        s = _BEARER_RE.sub(r"\1[REDACTED]", s)
        s = _SECRET_VALUE_RE.sub("[REDACTED]", s)
        return s
    return obj


def redact_text(text: str) -> str:
    s = _URL_CRED_RE.sub(r"\1[REDACTED]@", text)
    s = _BEARER_RE.sub(r"\1[REDACTED]", s)
    s = _SECRET_VALUE_RE.sub("[REDACTED]", s)
    return s
