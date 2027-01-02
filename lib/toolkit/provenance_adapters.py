"""Pluggable, strictly read-only external-client telemetry adapters for `pr-provenance:v1`.

Contract:
- Never write to, lock, migrate, checkpoint, or create files in any client store.
- Refuse symlinks across the store root, intermediate directories, and target files.
- Skip content-bearing JSONL record types before `json.loads()` and immediately project only
  whitelisted structural scalars (model/provider/effort, turn outcomes, timestamps, token counts,
  session lineage, agent role labels); never retain prompts, assistant text, thinking, tool args,
  credentials, local paths, or raw session IDs.
- Return rows compatible with `provenance._collect_sessions_readonly` so attribution logic is shared.
"""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

EXTERNAL_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
LEGACY_SESSION_ID_RE = re.compile(r"(?<![A-Za-z0-9])(?:ses|msg)_[A-Za-z0-9]{8,}(?![A-Za-z0-9])")
T3CODE_SUBAGENT_SEARCH_RE = re.compile(
    r"(?<![A-Za-z0-9])thread:(?:subagent:[0-9a-f]{8,64}|delegated-task:[A-Za-z0-9._:%-]{6,200})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
SESSION_ID_RE = re.compile(
    r"(?:(?<![A-Za-z0-9])(?:ses|msg)_[A-Za-z0-9]{8,}(?![A-Za-z0-9])|"
    r"(?<![A-Za-z0-9])thread:(?:subagent:[0-9a-f]{8,64}|delegated-task:[A-Za-z0-9._:%-]{6,200})(?![A-Za-z0-9])|"
    r"(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f]))",
    re.IGNORECASE,
)
SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"AKIA[0-9A-Z]{16}|op:[0-9a-f]{32,}|-----BEGIN [A-Z ]+ PRIVATE KEY-----)"
)
PATH_RE = re.compile(r"(?:/home/|/Users/|[A-Za-z]:[/\\])")
_DRIVE_PATH_RE = re.compile(r"^[A-Za-z]:[/\\]")
_EFFORT_SUFFIX_RE = re.compile(r"^(?P<model>.+?)-(?P<effort>minimal|low|medium|high|xhigh|max)$")

_EXTERNAL_MAX_FILE_BYTES = 512 * 1024 * 1024
_EXTERNAL_MAX_SQLITE_SNAPSHOT_BYTES = 256 * 1024 * 1024
_EXTERNAL_MAX_LINE_BYTES = 8 * 1024 * 1024
_EXTERNAL_MAX_SCAN_FILES = 5000
_EXTERNAL_MAX_SCAN_ENTRIES = 20000
_EXTERNAL_MAX_LINEAGE_DEPTH = 8
_EXTERNAL_MAX_LINEAGE_NODES = 256
_EXTERNAL_MAX_SQLITE_VM_STEPS = 5_000_000
_EXTERNAL_SQLITE_VM_STRIDE = 10_000
_EXTERNAL_HEAD_BYTES = 256

_REVIEW_AGENT_LABELS = frozenset({"reviewer", "security-reviewer"})
_REVIEW_ROLE_TO_AGENT_LABEL = {"code_reviewer": "reviewer", "security_reviewer": "security-reviewer"}
_EXTERNAL_SPEC_ROLES = frozenset(
    {
        "primary_author",
        "fix_round",
        "architect_escalation",
        "recon_explorer",
        "visual_artist",
        "test_author",
        "docs_author",
        "other",
        "code_reviewer",
        "security_reviewer",
    }
)
_CODEX_ERROR_INFO_TO_CATEGORY: dict[str, str] = {
    "context_window_exceeded": "context-limit",
    "usage_limit_exceeded": "quota",
    "quota_exceeded": "quota",
    "rate_limit_exceeded": "rate-limit",
    "server_overloaded": "provider-internal",
    "internal_server_error": "provider-internal",
    "unauthorized": "auth",
    "bad_request": "invalid-request",
    "http_connection_failed": "transport",
    "response_stream_connection_failed": "transport",
    "response_stream_disconnected": "transport",
    "response_too_many_failed_attempts": "transport",
    "model_not_found": "model-not-found",
}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _hash_id(raw_id: str) -> str:
    return hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:16]


def _check_spec_privacy(raw: str, label: str, *, allow_uuid: bool = False) -> None:
    text = str(raw or "")
    for cand in (text, text.lower()):
        if SECRET_RE.search(cand):
            raise ValueError(f"{label} contains secret-like token")
        if PATH_RE.search(cand):
            raise ValueError(f"{label} contains local filesystem path")
        if allow_uuid:
            if LEGACY_SESSION_ID_RE.search(cand) or T3CODE_SUBAGENT_SEARCH_RE.search(cand):
                raise ValueError(f"{label} contains raw session/message ID")
        elif SESSION_ID_RE.search(cand):
            raise ValueError(f"{label} contains raw session/message ID")


def _contains_sensitive_scalar(text: Any) -> bool:
    if not isinstance(text, str) or not text:
        return False
    stripped = text.strip()
    if stripped.startswith(("/", "\\")) or ".." in stripped or _DRIVE_PATH_RE.match(stripped):
        return True
    for cand in (stripped, stripped.lower()):
        if SECRET_RE.search(cand) or PATH_RE.search(cand) or SESSION_ID_RE.search(cand):
            return True
    return False


def sanitize_external_model_ref(
    provider: Any,
    model: Any,
    effort: Any,
    *,
    parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
) -> dict[str, str]:
    """Normalize client-reported model metadata; secrets, paths (incl. absolute POSIX), and raw IDs become 'unknown'."""
    raw_prov = "" if (not isinstance(provider, str) or _contains_sensitive_scalar(provider)) else provider.strip()
    raw_model = "" if (not isinstance(model, str) or _contains_sensitive_scalar(model)) else model.strip()
    raw_eff = "" if (not isinstance(effort, str) or _contains_sensitive_scalar(effort)) else effort.strip()
    ref = parse_ref({"providerID": raw_prov, "id": raw_model, "variant": raw_eff}) or {
        "provider": "unknown",
        "model": "unknown",
        "effort": "unknown",
    }
    for key in ("provider", "model", "effort"):
        if _contains_sensitive_scalar(ref[key]):
            ref[key] = "unknown"
    return ref


def classify_external_agent_name(name: Any) -> str | None:
    if not isinstance(name, str) or not name.strip():
        return None
    base = name.strip().rsplit("/", 1)[-1].lower()
    tokens = {t for t in re.split(r"[^a-z0-9]+", base) if t}
    if tokens & {"review", "reviewer", "reviewing"}:
        return "security-reviewer" if tokens & {"security", "sec", "appsec"} else "reviewer"
    if tokens & {"research", "researcher", "explorer", "explore", "recon"}:
        return "explorer"
    if "architect" in tokens:
        return "architect"
    return None


def parse_external_ts_ms(value: Any) -> int | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return int(dt.timestamp() * 1000)


def reject_symlink_chain(path: Path, store_root: Path) -> Path | None:
    """Verify neither store_root nor any segment under store_root is a symlink and resolve within store_root."""
    try:
        if store_root.is_symlink():
            return None
        rel = path.relative_to(store_root)
    except (OSError, ValueError):
        return None
    cur = store_root
    for part in rel.parts:
        cur = cur / part
        try:
            if cur.is_symlink():
                return None
        except OSError:
            return None
    try:
        root_real = store_root.resolve(strict=True)
        real = path.resolve(strict=True)
        real.relative_to(root_real)
    except (OSError, RuntimeError, ValueError):
        return None
    return real


def open_external_store_file(path: Path, store_root: Path) -> Any | None:
    """Open a regular file under store_root strictly read-only (refuses symlinks, escapes, and oversize files)."""
    real = reject_symlink_chain(path, store_root)
    if real is None:
        return None
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    try:
        fd = os.open(str(real), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > _EXTERNAL_MAX_FILE_BYTES:
            os.close(fd)
            return None
        return os.fdopen(fd, "rb")
    except OSError:
        os.close(fd)
        return None


def iter_external_jsonl(
    fh: Any,
    *,
    skip_head_re: re.Pattern[bytes] | None = None,
    stats: dict[str, bool] | None = None,
) -> Any:
    """Stream JSONL objects with bounded line reads; content-bearing line types are skipped before json.loads()."""
    with fh:
        while True:
            raw = fh.readline(_EXTERNAL_MAX_LINE_BYTES + 1)
            if not raw:
                break
            if len(raw) > _EXTERNAL_MAX_LINE_BYTES:
                skipped = bool(skip_head_re is not None and skip_head_re.search(raw[:_EXTERNAL_HEAD_BYTES]))
                while raw and not raw.endswith(b"\n"):
                    raw = fh.readline(65536)
                if not skipped and stats is not None:
                    stats["truncated"] = True
                continue
            if skip_head_re is not None and skip_head_re.search(raw[:_EXTERNAL_HEAD_BYTES]):
                continue
            try:
                obj = json.loads(raw)
            except (ValueError, UnicodeDecodeError):
                if stats is not None:
                    stats["truncated"] = True
                    stats["decode_error"] = True
                continue
            if isinstance(obj, dict):
                yield obj


def _copy_store_file_to_private(src_path: Path, store_root: Path, dst_path: Path, max_bytes: int) -> bool:
    fh = open_external_store_file(src_path, store_root)
    if fh is None:
        return False
    fd = os.open(str(dst_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_CLOEXEC", 0), 0o600)
    total = 0
    try:
        with fh, os.fdopen(fd, "wb") as out:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    return False
                out.write(chunk)
        return True
    except OSError:
        return False


def _regular_file_sig(path: Path) -> tuple[bool, tuple[int, int, int, int] | None]:
    """Return (ok, (dev, ino, size, mtime_ns)|None). Fails closed on symlinks, special files, or OSError."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return True, None
    except OSError:
        return False, None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return False, None
    return True, (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def _sqlite_store_sig(path: Path) -> tuple[bool, tuple[Any, Any, Any]]:
    """Return (ok, (db_sig, wal_sig, jrn_sig)) for consistent read-only SQLite verification."""
    ok_db, db_sig = _regular_file_sig(path)
    ok_wal, wal_sig = _regular_file_sig(path.with_name(path.name + "-wal"))
    ok_jrn, jrn_sig = _regular_file_sig(path.with_name(path.name + "-journal"))
    return (ok_db and ok_wal and ok_jrn), (db_sig, wal_sig, jrn_sig)


@contextlib.contextmanager
def open_readonly_sqlite(path: Path, store_root: Path) -> Any:
    """Open a SQLite file under store_root with strictly zero writes or checkpoints against the client store."""
    real = reject_symlink_chain(path, store_root)
    if real is None or not real.is_file():
        yield None
        return
    wal_path = path.with_name(path.name + "-wal")
    journal_path = path.with_name(path.name + "-journal")
    wal_nonempty = False
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        ok, sig = _regular_file_sig(sidecar)
        if not ok:
            yield None
            return
        if suffix == "-journal" and sig is not None and sig[2] > 0:
            # Active/hot rollback journal: immutable=1 could read un-rolled-back pages; fail closed.
            yield None
            return
        if suffix == "-wal" and sig is not None and sig[2] > 0:
            wal_nonempty = True

    snap_dir: Path | None = None
    conn: sqlite3.Connection | None = None
    try:
        if wal_nonempty:
            root_real = store_root.resolve(strict=True)
            # Inspect env temp dirs + /tmp without calling tempfile.gettempdir() (which writes a probe file).
            tmp_base: str | None = None
            for cand_raw in (os.environ.get("TMPDIR"), os.environ.get("TEMP"), os.environ.get("TMP"), "/tmp", "/var/tmp"):
                if not cand_raw:
                    continue
                cand = Path(cand_raw)
                if not cand.is_dir():
                    continue
                try:
                    cand.resolve(strict=True).relative_to(root_real)
                    continue  # inside client store -> refuse
                except (OSError, RuntimeError):
                    continue
                except ValueError:
                    tmp_base = str(cand.resolve())
                    break
            if tmp_base is None:
                yield None
                return
            snap_dir = Path(tempfile.mkdtemp(prefix="toolkit-ro-sqlite-", dir=tmp_base))
            os.chmod(snap_dir, 0o700)
            snap_db = snap_dir / "snap.sqlite"
            snap_wal = snap_dir / "snap.sqlite-wal"
            snap_ok = False
            for _attempt in range(3):
                for tmp_f in (snap_db, snap_wal):
                    try:
                        tmp_f.unlink()
                    except FileNotFoundError:
                        pass
                ok_db, before_db = _regular_file_sig(path)
                ok_wal, before_wal = _regular_file_sig(wal_path)
                ok_jrn, before_jrn = _regular_file_sig(journal_path)
                if not (ok_db and ok_wal and ok_jrn) or before_db is None:
                    break
                if before_jrn is not None and before_jrn[2] > 0:
                    break
                if before_db[2] > _EXTERNAL_MAX_SQLITE_SNAPSHOT_BYTES or (
                    before_wal is not None and before_wal[2] > _EXTERNAL_MAX_SQLITE_SNAPSHOT_BYTES
                ):
                    break
                if not _copy_store_file_to_private(path, store_root, snap_db, _EXTERNAL_MAX_SQLITE_SNAPSHOT_BYTES):
                    continue
                if before_wal is not None and before_wal[2] > 0:
                    if not _copy_store_file_to_private(
                        wal_path, store_root, snap_wal, _EXTERNAL_MAX_SQLITE_SNAPSHOT_BYTES
                    ):
                        continue
                ok_db2, after_db = _regular_file_sig(path)
                ok_wal2, after_wal = _regular_file_sig(wal_path)
                ok_jrn2, after_jrn = _regular_file_sig(journal_path)
                if (
                    ok_db2
                    and ok_wal2
                    and ok_jrn2
                    and after_db == before_db
                    and after_wal == before_wal
                    and after_jrn == before_jrn
                ):
                    snap_ok = True
                    break
            if not snap_ok:
                yield None
                return
            uri = f"{snap_db.as_uri()}?mode=ro"
        else:
            uri = f"{real.as_uri()}?mode=ro&immutable=1"
        conn = sqlite3.connect(uri, uri=True)
        conn.execute("PRAGMA query_only = ON")
        max_ticks = max(1, _EXTERNAL_MAX_SQLITE_VM_STEPS // _EXTERNAL_SQLITE_VM_STRIDE)
        ticks = [0]

        def _vm_budget() -> int:
            ticks[0] += 1
            return 1 if ticks[0] > max_ticks else 0

        conn.set_progress_handler(_vm_budget, _EXTERNAL_SQLITE_VM_STRIDE)
        yield conn
    except (OSError, sqlite3.Error):
        if conn is not None:
            conn.close()
            conn = None
        yield None
    finally:
        if conn is not None:
            conn.close()
        if snap_dir is not None:
            shutil.rmtree(snap_dir, ignore_errors=True)


def make_external_row(
    *,
    client: str,
    session_key: str,
    turn_key: str,
    agent: str,
    ref: dict[str, str],
    outcome: str,
    failure_category: str | None,
    created_ms: int,
    done_ms: int,
    tokens: dict[str, int | None] | None,
) -> dict[str, Any]:
    finish = {"succeeded": "stop", "aborted": "aborted", "failed": "error"}.get(outcome)
    tok = tokens or {}
    return {
        "id": f"{client}:{session_key}:{turn_key}",
        "session_id": session_key,
        "time_created": created_ms,
        "agent": agent,
        "provider_id": ref["provider"],
        "model_id": ref["model"],
        "variant": ref["effort"],
        "finish": finish,
        "error_type": "external.failed" if outcome == "failed" else None,
        "error_status": None,
        "failure_category": failure_category,
        "time_completed": done_ms,
        "tok_in": tok.get("input", 0),
        "tok_out": tok.get("output", 0),
        "tok_reas": tok.get("reasoning", 0),
        "tok_cread": tok.get("cache_read", 0),
        "tok_cwrite": tok.get("cache_write", 0),
        "has_tokens": tokens is not None,
        "cost_usd": None,
        "external": client,
    }


def _row_done_ms(row: dict[str, Any]) -> int:
    tc = row.get("time_completed")
    if isinstance(tc, (int, float)) and not isinstance(tc, bool):
        return int(tc)
    return int(row.get("time_created") or 0)


class ExternalTelemetryAdapter:
    """Pluggable strictly read-only adapter contract for one external coding client's local store."""

    client: str = ""
    env_vars: tuple[str, ...] = ()

    def default_store(self, env: Any) -> Path:  # pragma: no cover - interface
        raise NotImplementedError

    def validate_session_id(self, sid: str) -> bool:
        return bool(EXTERNAL_UUID_RE.fullmatch(sid))

    def env_roots(self, env: Any) -> list[str]:
        for var in self.env_vars:
            val = str(env.get(var) or "").strip().lower()
            if self.validate_session_id(val):
                return [val]
        return []

    def collect_raw(
        self,
        store: Path,
        roots: list[tuple[str, str | None]],
        *,
        walk_to_root: bool,
        parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
    ) -> dict[str, Any]:  # pragma: no cover - interface
        raise NotImplementedError

    def key(self, sid: str) -> str:
        return f"{self.client}:{sid}"


class CodexRolloutAdapter(ExternalTelemetryAdapter):
    """Read-only adapter for Codex CLI / app-server JSONL rollouts ($CODEX_HOME/sessions/**/rollout-*.jsonl)."""

    client = "codex"
    env_vars = ("CODEX_THREAD_ID",)
    _NAME_RE = re.compile(
        r"^rollout-(\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2})-"
        r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$"
    )
    _SKIP_RE = re.compile(
        rb'"type"\s*:\s*"(?:response_item|compacted|item_completed|agent_message|user_message|'
        rb'agent_reasoning|exec_command|world_state)'
    )
    _META_SKIP_RE = re.compile(
        rb'"type"\s*:\s*"(?:response_item|compacted|item_completed|agent_message|user_message|'
        rb'agent_reasoning|exec_command|world_state|event_msg|turn_context)'
    )
    _USAGE_FIELDS = (
        "input_tokens",
        "cached_input_tokens",
        "cache_write_input_tokens",
        "output_tokens",
        "reasoning_output_tokens",
    )

    def default_store(self, env: Any) -> Path:
        return Path(env.get("CODEX_HOME") or (Path.home() / ".codex"))

    def _index(self, store: Path) -> tuple[dict[str, tuple[str, Path]], bool]:
        idx: dict[str, tuple[str, Path]] = {}
        scanned_files = 0
        scanned_entries = 0
        scan_truncated = False
        stack: list[Path] = []
        for sub in ("archived_sessions", "sessions"):
            base = store / sub
            if base.is_symlink():
                scan_truncated = True
            elif base.is_dir():
                stack.append(base)
        while stack:
            cur_dir = stack.pop()
            subdirs: list[Path] = []
            try:
                with os.scandir(cur_dir) as it:
                    for entry in it:
                        scanned_entries += 1
                        if scanned_entries > _EXTERNAL_MAX_SCAN_ENTRIES:
                            return idx, True
                        try:
                            if entry.is_symlink():
                                scan_truncated = True
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                subdirs.append(Path(entry.path))
                                continue
                        except OSError:
                            scan_truncated = True
                            continue
                        m = self._NAME_RE.fullmatch(entry.name)
                        if not m:
                            continue
                        idx.setdefault(m.group(2), (m.group(1), Path(entry.path)))
                        scanned_files += 1
                        if scanned_files >= _EXTERNAL_MAX_SCAN_FILES:
                            return idx, True
            except OSError:
                scan_truncated = True
                continue
            for d in sorted(subdirs):
                stack.append(d)
        return idx, scan_truncated

    def _read_meta(self, path: Path, store: Path) -> dict[str, Any] | None:
        fh = open_external_store_file(path, store)
        if fh is None:
            return None
        seen = 0
        for rec in iter_external_jsonl(fh, skip_head_re=self._META_SKIP_RE):
            seen += 1
            if rec.get("type") == "session_meta" and isinstance(rec.get("payload"), dict):
                return self._meta_from_payload(rec["payload"], rec.get("timestamp"))
            if seen >= 8:
                break
        return None

    @staticmethod
    def _meta_from_payload(p: dict[str, Any], ts: Any) -> dict[str, Any]:
        parent: Any = None
        role_name: Any = None
        path_name: Any = None
        builtin_review = False
        internal = False
        src = p.get("source")
        if isinstance(src, dict):
            sub = src.get("subagent")
            if isinstance(sub, dict):
                spawn = sub.get("thread_spawn")
                if isinstance(spawn, dict):
                    parent = spawn.get("parent_thread_id")
                    role_name = spawn.get("agent_role")
                    path_name = spawn.get("agent_path")
            elif sub == "review":
                builtin_review = True
            elif sub == "compact":
                internal = True
        parent = parent or p.get("parent_thread_id")
        role_name = role_name or p.get("agent_role")
        path_name = path_name or p.get("agent_path")
        parent_id = parent.strip().lower() if isinstance(parent, str) else None
        if parent_id is not None and not EXTERNAL_UUID_RE.fullmatch(parent_id):
            parent_id = None
        label = "reviewer" if builtin_review else None
        if label is None and isinstance(role_name, str) and role_name.strip().lower() not in ("default", "worker"):
            label = classify_external_agent_name(role_name)
        if label is None:
            label = classify_external_agent_name(path_name)
        return {
            "parent_id": parent_id,
            "label": label,
            "provider": p.get("model_provider") if isinstance(p.get("model_provider"), str) else None,
            "time_created": parse_external_ts_ms(p.get("timestamp")) or parse_external_ts_ms(ts) or 0,
            "internal": internal,
        }

    def _walk_up(self, sid: str, idx: dict[str, tuple[str, Path]], store: Path) -> tuple[str, str | None, bool]:
        cur = sid
        visited = {cur}
        for _ in range(_EXTERNAL_MAX_LINEAGE_DEPTH):
            if cur not in idx:
                break
            meta = self._read_meta(idx[cur][1], store)
            parent = meta.get("parent_id") if meta else None
            if not parent or parent in visited:
                return cur, None, False
            if parent not in idx:
                return cur, parent, False
            visited.add(parent)
            cur = parent
        if cur in idx:
            meta = self._read_meta(idx[cur][1], store)
            parent = meta.get("parent_id") if meta else None
            if parent and parent not in visited:
                return cur, (parent if parent not in idx else None), True
        return cur, None, False

    @classmethod
    def _usage_vector(cls, usage: Any) -> dict[str, int] | None:
        if not isinstance(usage, dict):
            return None
        # Both input_tokens and output_tokens are required to establish an exact cumulative baseline;
        # any supplied field that is null, negative, or non-integer invalidates the vector.
        if "input_tokens" not in usage or "output_tokens" not in usage:
            return None
        vec: dict[str, int] = {}
        for field in cls._USAGE_FIELDS:
            if field in usage:
                val = usage[field]
                if not _is_int(val) or val < 0:
                    return None
                vec[field] = int(val)
            else:
                vec[field] = 0
        return vec

    @staticmethod
    def _error_category(p: dict[str, Any]) -> str:
        info = p.get("codex_error_info")
        name: Any = info
        if isinstance(info, dict) and len(info) == 1:
            name = next(iter(info))
        if isinstance(name, str):
            return _CODEX_ERROR_INFO_TO_CATEGORY.get(name.strip().lower(), "unknown")
        return "unknown"

    def _parse_rollout(
        self,
        path: Path,
        store: Path,
        key: str,
        meta: dict[str, Any],
        agent: str,
        parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
    ) -> tuple[list[dict[str, Any]], list[tuple[int, str]], bool] | None:
        fh = open_external_store_file(path, store)
        if fh is None:
            return None
        turns: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        current: str | None = None
        last_total: dict[str, int] | None = None
        baseline_uncertain = False
        last_model: Any = None
        last_effort: Any = None
        provider = meta.get("provider")
        valid_records = 0
        scan_stats: dict[str, bool] = {"truncated": False, "decode_error": False}

        def ensure(tid: str, ts_ms: int | None) -> dict[str, Any]:
            if tid not in turns:
                turns[tid] = {
                    "start": ts_ms,
                    "done": None,
                    "outcome": None,
                    "fcat": None,
                    "errors": [],
                    "model": last_model,
                    "effort": last_effort,
                    "has_tokens": False,
                    "token_corrupt": False,
                    "tokens": {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "reasoning": 0},
                }
                order.append(tid)
            elif turns[tid]["start"] is None:
                turns[tid]["start"] = ts_ms
            return turns[tid]

        for rec in iter_external_jsonl(fh, skip_head_re=self._SKIP_RE, stats=scan_stats):
            valid_records += 1
            if scan_stats["truncated"] or scan_stats["decode_error"]:
                baseline_uncertain = True
            rtype = rec.get("type")
            p = rec.get("payload")
            if not isinstance(p, dict):
                continue
            ts_ms = parse_external_ts_ms(rec.get("timestamp"))
            if rtype == "turn_context":
                tid_raw = p.get("turn_id")
                tid = tid_raw if isinstance(tid_raw, str) and tid_raw else (current or f"turn-{len(order)}")
                if current is not None and tid != current and current in turns:
                    prev_t = turns[current]
                    if prev_t["outcome"] is not None and not prev_t["has_tokens"] and not prev_t["token_corrupt"]:
                        baseline_uncertain = True
                model = p.get("model") if isinstance(p.get("model"), str) else None
                effort = p.get("effort") if isinstance(p.get("effort"), str) else None
                if effort is None:
                    collab = p.get("collaboration_mode")
                    settings = collab.get("settings") if isinstance(collab, dict) else None
                    re_val = settings.get("reasoning_effort") if isinstance(settings, dict) else None
                    effort = re_val if isinstance(re_val, str) else None
                last_model, last_effort = model, effort
                t = ensure(tid, ts_ms)
                t["model"], t["effort"] = model, effort
                current = tid
                continue
            if rtype != "event_msg":
                continue
            etype = p.get("type")
            tid_raw = p.get("turn_id")
            tid_opt = tid_raw if isinstance(tid_raw, str) and tid_raw else None
            if etype == "task_started":
                tid = tid_opt or f"turn-{len(order)}"
                if current is not None and tid != current and current in turns:
                    prev_t = turns[current]
                    if prev_t["outcome"] is not None and not prev_t["has_tokens"] and not prev_t["token_corrupt"]:
                        baseline_uncertain = True
                ensure(tid, ts_ms)
                current = tid
            elif etype == "task_complete":
                tid = tid_opt or current
                if tid is None:
                    continue
                t = ensure(tid, ts_ms)
                if t["outcome"] != "aborted":
                    t["outcome"] = "succeeded"
                    t["fcat"] = None
                t["done"] = ts_ms
                if not t["has_tokens"] and not t["token_corrupt"]:
                    baseline_uncertain = True
            elif etype == "turn_aborted":
                tid = tid_opt or current
                if tid is None:
                    continue
                t = ensure(tid, ts_ms)
                t["outcome"] = "aborted"
                t["fcat"] = "aborted"
                t["done"] = ts_ms
                if not t["has_tokens"] and not t["token_corrupt"]:
                    baseline_uncertain = True
            elif etype == "error":
                tid = tid_opt or current
                if tid is None:
                    continue
                t = ensure(tid, ts_ms)
                fcat = self._error_category(p)
                if ts_ms is not None:
                    err_tok = dict(t["tokens"]) if t["has_tokens"] else None
                    t["errors"].append((ts_ms, fcat, err_tok))
                    t["tokens"] = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "reasoning": 0}
                if t["outcome"] is None:
                    t["outcome"] = "failed"
                    t["fcat"] = fcat
                if t["done"] is None:
                    t["done"] = ts_ms
            elif etype == "token_count":
                info = p.get("info")
                if info is None:
                    continue
                if not isinstance(info, dict):
                    baseline_uncertain = True
                    if current is not None and current in turns:
                        turns[current]["token_corrupt"] = True
                    continue
                total = self._usage_vector(info.get("total_token_usage"))
                if total is None:
                    baseline_uncertain = True
                    if current is not None and current in turns:
                        turns[current]["token_corrupt"] = True
                    continue
                prev = last_total or {k: 0 for k in total}
                includes_reas = info.get("last_usage_includes_reasoning", True) is not False
                # Validate absolute and delta consistency BEFORE clearing baseline_uncertain so consecutive corrupt
                # readings can never overwrite last_total or clear taint prematurely.
                if total["cached_input_tokens"] > total["input_tokens"] or (
                    includes_reas and total["reasoning_output_tokens"] > total["output_tokens"]
                ):
                    baseline_uncertain = True
                    if current is not None and current in turns:
                        turns[current]["token_corrupt"] = True
                    continue
                if last_total is not None and any(total[k] < prev.get(k, 0) for k in total):
                    last_total = total
                    baseline_uncertain = True
                    if current is not None and current in turns:
                        turns[current]["token_corrupt"] = True
                    continue
                delta = {k: total[k] - prev.get(k, 0) for k in total}
                if delta["cached_input_tokens"] > delta["input_tokens"] or (
                    includes_reas and delta["reasoning_output_tokens"] > delta["output_tokens"]
                ):
                    baseline_uncertain = True
                    if current is not None and current in turns:
                        turns[current]["token_corrupt"] = True
                    continue
                if baseline_uncertain:
                    last_total = total
                    baseline_uncertain = False
                    if current is not None and current in turns:
                        turns[current]["token_corrupt"] = True
                    continue
                last_total = total
                if current is not None and current in turns:
                    turns[current]["has_tokens"] = True
                    tok = turns[current]["tokens"]
                    tok["input"] += delta["input_tokens"] - delta["cached_input_tokens"]
                    tok["cache_read"] += delta["cached_input_tokens"]
                    tok["cache_write"] += delta["cache_write_input_tokens"]
                    tok["output"] += (
                        delta["output_tokens"] - delta["reasoning_output_tokens"]
                        if includes_reas
                        else delta["output_tokens"]
                    )
                    tok["reasoning"] += delta["reasoning_output_tokens"]

        if valid_records == 0:
            return None
        rows: list[dict[str, Any]] = []
        user_turns: list[tuple[int, str]] = []
        zero_tokens = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "reasoning": 0}
        # A finished turn without a readable time cannot be placed in the revision window, so the totals are incomplete.
        if any(t["outcome"] is not None and t["done"] is None for t in turns.values()):
            scan_stats["truncated"] = True
        scan_damaged = scan_stats["truncated"] or scan_stats["decode_error"]
        for tid in order:
            t = turns[tid]
            start_ms = t["start"] if t["start"] is not None else t["done"]
            if start_ms is not None:
                user_turns.append((start_ms, _hash_id(f"{key}:{tid}")))
            if t["outcome"] is None or t["done"] is None:
                continue
            ref = sanitize_external_model_ref(provider, t["model"], t["effort"], parse_ref=parse_ref)
            # Never fabricate zero tokens for terminal turns lacking observed usage (or when non-skipped JSONL records were dropped/damaged).
            if scan_damaged or t["token_corrupt"]:
                turn_tokens: dict[str, int] | None = None
            elif t["has_tokens"]:
                turn_tokens = t["tokens"]
            else:
                turn_tokens = None
            if t["outcome"] == "failed":
                # Keep error event IDs stable and distinct from a later recovery completion (`:done`),
                # attributing only observed tokens consumed before each error so recovery never double-counts.
                err_items = t["errors"] or [(t["done"], t["fcat"] or "unknown", turn_tokens)]
                for eidx, (err_ms, err_cat, err_tok) in enumerate(err_items):
                    row_tok = None if (scan_damaged or t["token_corrupt"]) else err_tok
                    rows.append(
                        make_external_row(
                            client=self.client,
                            session_key=key,
                            turn_key=f"{tid}:err{eidx}",
                            agent=agent,
                            ref=ref,
                            outcome="failed",
                            failure_category=err_cat,
                            created_ms=start_ms if start_ms is not None else err_ms,
                            done_ms=err_ms,
                            tokens=row_tok,
                        )
                    )
                continue
            if t["errors"]:
                for eidx, (err_ms, err_cat, err_tok) in enumerate(t["errors"]):
                    if scan_damaged or t["token_corrupt"]:
                        row_tok = None
                    elif err_tok is not None:
                        row_tok = err_tok
                    elif turn_tokens is not None:
                        row_tok = zero_tokens
                    else:
                        row_tok = None
                    rows.append(
                        make_external_row(
                            client=self.client,
                            session_key=key,
                            turn_key=f"{tid}:err{eidx}",
                            agent=agent,
                            ref=ref,
                            outcome="failed",
                            failure_category=err_cat,
                            created_ms=start_ms if start_ms is not None else err_ms,
                            done_ms=err_ms,
                            tokens=row_tok,
                        )
                    )
            rows.append(
                make_external_row(
                    client=self.client,
                    session_key=key,
                    turn_key=f"{tid}:done",
                    agent=agent,
                    ref=ref,
                    outcome=t["outcome"],
                    failure_category=t["fcat"],
                    created_ms=start_ms if start_ms is not None else t["done"],
                    done_ms=t["done"],
                    tokens=turn_tokens,
                )
            )
        return rows, user_turns, scan_stats["truncated"]

    def collect_raw(
        self,
        store: Path,
        roots: list[tuple[str, str | None]],
        *,
        walk_to_root: bool,
        parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
    ) -> dict[str, Any]:
        root_keys = [self.key(sid) for sid, _ in roots]
        if store.is_symlink():
            return {"found": False, "reason": "telemetry_unavailable", "missing_roots": root_keys}
        if not store.is_dir():
            return {"found": False, "reason": "no_local_db", "missing_roots": root_keys}
        idx, scan_truncated = self._index(store)
        resolved: list[tuple[str, str | None]] = []
        missing_parents: list[str] = []
        for sid, role in roots:
            if walk_to_root:
                rid, missing_parent, depth_truncated = self._walk_up(sid, idx, store)
                if missing_parent:
                    missing_parents.append(self.key(missing_parent))
                if depth_truncated:
                    scan_truncated = True
            else:
                rid = sid
            if all(rid != r for r, _ in resolved):
                resolved.append((rid, role))
        present = [(sid, role) for sid, role in resolved if sid in idx]
        missing = [self.key(sid) for sid, _ in resolved if sid not in idx] + missing_parents
        if not present:
            return {"found": False, "reason": "telemetry_unavailable", "missing_roots": missing}

        min_ts = min(idx[sid][0] for sid, _ in present)
        present_ids = {sid for sid, _ in present}
        metas: dict[str, dict[str, Any]] = {}
        for sid, (ts, fpath) in idx.items():
            if ts >= min_ts or sid in present_ids:
                meta = self._read_meta(fpath, store)
                if meta is not None:
                    metas[sid] = meta
                else:
                    scan_truncated = True
        children_of: dict[str, list[str]] = defaultdict(list)
        for sid, meta in metas.items():
            if meta.get("parent_id") and not meta.get("internal"):
                children_of[meta["parent_id"]].append(sid)

        role_of = {sid: role for sid, role in present}
        sessions: dict[str, dict[str, Any]] = {}
        rows: list[dict[str, Any]] = []
        user_turns: dict[str, list[tuple[int, str]]] = {}
        out_roots: list[str] = []
        incomplete_tokens = False
        queue = [sid for sid, _ in present]
        seen: set[str] = set()
        while queue:
            sid = queue.pop(0)
            if sid in seen:
                continue
            seen.add(sid)
            key = self.key(sid)
            meta = metas.get(sid)
            if meta is None:
                missing.append(key)
                continue
            is_root = sid in present_ids
            explicit_role = role_of.get(sid)
            if explicit_role in _REVIEW_ROLE_TO_AGENT_LABEL:
                agent = _REVIEW_ROLE_TO_AGENT_LABEL[explicit_role]
            elif explicit_role is not None:
                agent = self.client
            else:
                agent = meta.get("label") or (self.client if is_root else f"{self.client}-subagent")
            parsed = self._parse_rollout(idx[sid][1], store, key, meta, agent, parse_ref)
            if parsed is None:
                missing.append(key)
                continue
            sess: dict[str, Any] = {
                "id": key,
                "parent_id": self.key(meta["parent_id"]) if meta.get("parent_id") else None,
                "agent": agent,
                "time_created": meta.get("time_created") or 0,
                "external": self.client,
            }
            if explicit_role and explicit_role not in _REVIEW_ROLE_TO_AGENT_LABEL:
                sess["dev_role"] = explicit_role
            sessions[key] = sess
            if is_root:
                out_roots.append(key)
            rows.extend(parsed[0])
            user_turns[key] = parsed[1]
            if parsed[2]:
                scan_truncated = True
                incomplete_tokens = True
            for child in sorted(children_of.get(sid, []), key=lambda c: metas[c].get("time_created") or 0):
                if child not in seen:
                    queue.append(child)
        if not sessions:
            return {"found": False, "reason": "telemetry_unavailable", "missing_roots": missing}
        return {
            "found": True,
            "reason": None,
            "roots": out_roots,
            "missing_roots": missing,
            "truncated": scan_truncated,
            "incomplete_tokens": incomplete_tokens,
            "sessions": sessions,
            "rows": rows,
            "user_turns": user_turns,
        }


class AntigravityTranscriptAdapter(ExternalTelemetryAdapter):
    """Read-only adapter for Antigravity transcripts (<app-data>/brain/<uuid>/.system_generated/logs/transcript.jsonl)."""

    client = "antigravity"
    env_vars = ("ANTIGRAVITY_ROOT_CONVERSATION_ID", "ANTIGRAVITY_CONVERSATION_ID")
    # Match only a clearly top-level "type" key (preceded solely by simple scalar metadata keys) so nested
    # fields like tool_calls[].type="GENERIC" or string literals never trigger a false pre-parse skip.
    _SKIP_RE = re.compile(
        rb'^\s*\{(?:\s*"(?:step_index|created_at|timestamp|status|id)"\s*:\s*(?:"[^"\\]*"|\d+|true|false|null)\s*,)*'
        rb'\s*"type"\s*:\s*"(?:GENERIC|SYSTEM_MESSAGE|CHECKPOINT)"'
    )
    _STATUS_TO_OUTCOME = {
        "DONE": "succeeded",
        "COMPLETED": "succeeded",
        "ERROR": "failed",
        "FAILED": "failed",
        "CANCELED": "aborted",
        "CANCELLED": "aborted",
        "ABORTED": "aborted",
        "INTERRUPTED": "aborted",
    }
    _TOKEN_FIELDS = (
        ("input_tokens", "input"),
        ("cache_read_tokens", "cache_read"),
        ("output_tokens", "output"),
        ("thinking_tokens", "reasoning"),
    )

    def default_store(self, env: Any) -> Path:
        return Path(env.get("ANTIGRAVITY_APP_DATA_DIR") or (Path.home() / ".gemini" / "antigravity"))

    def env_roots(self, env: Any) -> list[str]:
        """Collect all distinct valid Antigravity env IDs; lineage walk-up deduplicates child into root when linked."""
        out: list[str] = []
        for var in self.env_vars:
            val = str(env.get(var) or "").strip().lower()
            if val and self.validate_session_id(val) and val not in out:
                out.append(val)
        return out

    def _transcript(self, store: Path, sid: str) -> Path:
        return store / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl"

    def _lineage(
        self, store: Path, seed_ids: list[str], *, walk_to_root: bool
    ) -> tuple[dict[str, tuple[str | None, str | None]], bool]:
        """Read bounded lineage for seed conversations only (never scans full table or titles/previews)."""
        db_path = store / "conversation_summaries.db"
        db_present = db_path.is_symlink() or db_path.exists()
        for _attempt in range(2):
            ok_before, sig_before = _sqlite_store_sig(db_path)
            if not ok_before:
                return {}, db_present
            with open_readonly_sqlite(db_path, store) as conn:
                if conn is None:
                    return {}, db_present
                out: dict[str, tuple[str | None, str | None]] = {}
                truncated = False
                try:
                    def _fetch_one(cid: str) -> tuple[str | None, str | None] | None:
                        row = conn.execute(
                            "SELECT parent_conversation_id, agent_name FROM conversation_summaries "
                            "WHERE conversation_id = ? LIMIT 1",
                            (cid,),
                        ).fetchone()
                        if row is None:
                            return None
                        par_s = str(row[0] or "").strip().lower()
                        return (
                            par_s if EXTERNAL_UUID_RE.fullmatch(par_s) else None,
                            row[1] if isinstance(row[1], str) else None,
                        )

                    roots_for_bfs: list[str] = []
                    for sid in seed_ids:
                        cur = sid
                        visited = {cur}
                        for hop in range(_EXTERNAL_MAX_LINEAGE_DEPTH + 1):
                            if cur not in out:
                                info = _fetch_one(cur)
                                if info is None:
                                    break
                                out[cur] = info
                            parent = out[cur][0]
                            if not walk_to_root or not parent or parent in visited:
                                break
                            if hop >= _EXTERNAL_MAX_LINEAGE_DEPTH:
                                truncated = True
                                break
                            visited.add(parent)
                            cur = parent
                        if cur not in roots_for_bfs:
                            roots_for_bfs.append(cur)
                    if len(set(seed_ids)) > _EXTERNAL_MAX_LINEAGE_NODES or len(out) > _EXTERNAL_MAX_LINEAGE_NODES:
                        truncated = True

                    frontier: list[tuple[str, int]] = [(cid, 0) for cid in roots_for_bfs]
                    seen_parents: set[str] = set()
                    while frontier:
                        depth = frontier[0][1]
                        batch: list[str] = []
                        while frontier and frontier[0][1] == depth and len(batch) < 64:
                            cid, _ = frontier.pop(0)
                            if cid not in seen_parents:
                                seen_parents.add(cid)
                                batch.append(cid)
                        if not batch:
                            continue
                        remaining = max(0, _EXTERNAL_MAX_LINEAGE_NODES - len(out))
                        placeholders = ",".join("?" for _ in batch)
                        # Fetch enough rows to discover both preloaded nodes and potential overflow past remaining.
                        fetch_limit = len(out) + remaining + 1
                        rows = conn.execute(
                            f"SELECT conversation_id, parent_conversation_id, agent_name FROM conversation_summaries "
                            f"WHERE parent_conversation_id IN ({placeholders}) LIMIT ?",
                            [*batch, fetch_limit],
                        ).fetchall()
                        if len(rows) >= fetch_limit:
                            truncated = True
                        for cid, parent, agent_name in rows:
                            cid_s = str(cid or "").strip().lower()
                            if not EXTERNAL_UUID_RE.fullmatch(cid_s):
                                continue
                            if depth >= _EXTERNAL_MAX_LINEAGE_DEPTH:
                                truncated = True
                                continue
                            if cid_s not in out:
                                if len(out) >= _EXTERNAL_MAX_LINEAGE_NODES:
                                    truncated = True
                                    continue
                                par_s = str(parent or "").strip().lower()
                                out[cid_s] = (
                                    par_s if EXTERNAL_UUID_RE.fullmatch(par_s) else None,
                                    agent_name if isinstance(agent_name, str) else None,
                                )
                            if cid_s not in seen_parents:
                                frontier.append((cid_s, depth + 1))
                except sqlite3.Error:
                    return {}, True
            ok_after, sig_after = _sqlite_store_sig(db_path)
            if not ok_after or sig_after != sig_before:
                # Store or WAL changed during read (including WAL truncation before immutable=1 open); retry or fail closed.
                continue
            return out, truncated
        return {}, True

    @classmethod
    def _extract_tokens(cls, rec: dict[str, Any]) -> tuple[dict[str, int] | None, bool]:
        """Return (tokens_dict|None, is_corrupt). Requires both input_tokens and output_tokens when any counter is supplied."""
        present = False
        tok = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "reasoning": 0}
        for raw_key, dest_key in cls._TOKEN_FIELDS:
            if raw_key in rec:
                val = rec[raw_key]
                if not _is_int(val) or val < 0:
                    return None, True
                tok[dest_key] = int(val)
                present = True
        if not present:
            return None, False
        if "input_tokens" not in rec or "output_tokens" not in rec:
            return None, True
        return tok, False

    def _parse_transcript(
        self,
        path: Path,
        store: Path,
        key: str,
        agent: str,
        parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
    ) -> tuple[list[dict[str, Any]], list[tuple[int, str]], int | None, bool] | None:
        fh = open_external_store_file(path, store)
        if fh is None:
            return None
        rows: list[dict[str, Any]] = []
        corrupt_flags: list[bool] = []
        user_turns: list[tuple[int, str]] = []
        first_ms: int | None = None
        valid = 0
        scan_stats: dict[str, bool] = {"truncated": False, "decode_error": False}
        for rec in iter_external_jsonl(fh, skip_head_re=self._SKIP_RE, stats=scan_stats):
            valid += 1
            rtype = rec.get("type")
            ts_ms = parse_external_ts_ms(rec.get("created_at"))
            step = rec.get("step_index")
            step_key = str(step) if _is_int(step) else f"r{valid}"
            if ts_ms is not None and (first_ms is None or ts_ms < first_ms):
                first_ms = ts_ms
            if rtype == "USER_INPUT":
                if ts_ms is not None:
                    user_turns.append((ts_ms, _hash_id(f"{key}:{step_key}")))
                continue
            if rtype != "PLANNER_RESPONSE":
                continue
            outcome = self._STATUS_TO_OUTCOME.get(str(rec.get("status") or "").upper())
            if outcome is None:
                continue
            if ts_ms is None:
                scan_stats["truncated"] = True
                continue
            raw_model = rec.get("model") if isinstance(rec.get("model"), str) else ""
            stripped = raw_model.strip()
            if _contains_sensitive_scalar(stripped):
                ref = {"provider": "unknown", "model": "unknown", "effort": "unknown"}
            elif "/" in stripped or "#" in stripped:
                prov = "" if "/" in stripped else "antigravity"
                ref = sanitize_external_model_ref(prov, stripped, "", parse_ref=parse_ref)
            else:
                m = _EFFORT_SUFFIX_RE.fullmatch(stripped)
                model, effort = (m.group("model"), m.group("effort")) if m else (stripped, "")
                ref = sanitize_external_model_ref("antigravity", model, effort, parse_ref=parse_ref)
            tokens, tok_corrupt = self._extract_tokens(rec)
            rows.append(
                make_external_row(
                    client=self.client,
                    session_key=key,
                    turn_key=step_key,
                    agent=agent,
                    ref=ref,
                    outcome=outcome,
                    failure_category="aborted" if outcome == "aborted" else ("unknown" if outcome == "failed" else None),
                    created_ms=ts_ms,
                    done_ms=ts_ms,
                    tokens=tokens,
                )
            )
            corrupt_flags.append(tok_corrupt)
        if valid == 0:
            return None
        # Any truncated/malformed JSONL line may have omitted token-bearing responses -> suppress exact/coarse totals.
        if scan_stats["truncated"] or scan_stats["decode_error"]:
            for r in rows:
                r["has_tokens"] = False
        elif any(r.get("has_tokens") for r in rows):
            for r, is_corrupt in zip(rows, corrupt_flags):
                if not is_corrupt and not r.get("has_tokens") and r.get("finish") in ("error", "aborted"):
                    r["has_tokens"] = True
        return rows, user_turns, first_ms, scan_stats["truncated"]

    def collect_raw(
        self,
        store: Path,
        roots: list[tuple[str, str | None]],
        *,
        walk_to_root: bool,
        parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
    ) -> dict[str, Any]:
        root_keys = [self.key(sid) for sid, _ in roots]
        if store.is_symlink() or (store / "brain").is_symlink():
            return {"found": False, "reason": "telemetry_unavailable", "missing_roots": root_keys, "incomplete_tokens": True}
        if not (store / "brain").is_dir():
            return {"found": False, "reason": "no_local_db", "missing_roots": root_keys, "incomplete_tokens": True}
        lineage, truncated = self._lineage(store, [sid for sid, _ in roots], walk_to_root=walk_to_root)
        resolved: list[tuple[str, str | None]] = []
        missing_parents: list[str] = []
        for sid, role in roots:
            rid = sid
            if walk_to_root:
                visited = {rid}
                for _ in range(_EXTERNAL_MAX_LINEAGE_DEPTH):
                    parent = lineage.get(rid, (None, None))[0]
                    if not parent or parent in visited:
                        break
                    if reject_symlink_chain(self._transcript(store, parent), store) is None:
                        missing_parents.append(self.key(parent))
                        break
                    visited.add(parent)
                    rid = parent
            if all(rid != r for r, _ in resolved):
                resolved.append((rid, role))
        children_of: dict[str, list[str]] = defaultdict(list)
        for cid, (parent, _) in lineage.items():
            if parent:
                children_of[parent].append(cid)

        present_ids = {sid for sid, _ in resolved}
        role_of = {sid: role for sid, role in resolved}
        sessions: dict[str, dict[str, Any]] = {}
        rows: list[dict[str, Any]] = []
        user_turns: dict[str, list[tuple[int, str]]] = {}
        out_roots: list[str] = []
        missing: list[str] = list(missing_parents)
        incomplete_tokens = bool(missing_parents or truncated)
        queue = [sid for sid, _ in resolved]
        seen: set[str] = set()
        while queue:
            sid = queue.pop(0)
            if sid in seen:
                continue
            seen.add(sid)
            key = self.key(sid)
            is_root = sid in present_ids
            explicit_role = role_of.get(sid)
            if explicit_role in _REVIEW_ROLE_TO_AGENT_LABEL:
                agent = _REVIEW_ROLE_TO_AGENT_LABEL[explicit_role]
            elif explicit_role is not None:
                agent = self.client
            else:
                label = classify_external_agent_name(lineage.get(sid, (None, None))[1])
                agent = label or (self.client if is_root else f"{self.client}-subagent")
            try:
                parsed = self._parse_transcript(self._transcript(store, sid), store, key, agent, parse_ref)
            except OSError:
                parsed = None
            if parsed is None:
                missing.append(key)
                incomplete_tokens = True
                # Keep traversing descendants so readable children survive an unreadable parent (marked partial).
                for child in sorted(children_of.get(sid, [])):
                    if child not in seen:
                        present_ids.add(child)
                        queue.append(child)
                continue
            parent = lineage.get(sid, (None, None))[0]
            sess: dict[str, Any] = {
                "id": key,
                "parent_id": self.key(parent) if parent else None,
                "agent": agent,
                "time_created": parsed[2] or 0,
                "external": self.client,
            }
            if explicit_role and explicit_role not in _REVIEW_ROLE_TO_AGENT_LABEL:
                sess["dev_role"] = explicit_role
            sessions[key] = sess
            if is_root:
                out_roots.append(key)
            rows.extend(parsed[0])
            user_turns[key] = parsed[1]
            if parsed[3]:
                truncated = True
                incomplete_tokens = True
            for child in sorted(children_of.get(sid, [])):
                if child not in seen:
                    queue.append(child)
        if not sessions:
            return {
                "found": False,
                "reason": "telemetry_unavailable",
                "missing_roots": missing or root_keys,
                "incomplete_tokens": True,
            }
        return {
            "found": True,
            "reason": None,
            "roots": out_roots,
            "missing_roots": missing,
            "truncated": truncated,
            "incomplete_tokens": incomplete_tokens,
            "sessions": sessions,
            "rows": rows,
            "user_turns": user_turns,
        }


EXTERNAL_TELEMETRY_ADAPTERS: dict[str, ExternalTelemetryAdapter] = {
    adapter.client: adapter for adapter in (CodexRolloutAdapter(), AntigravityTranscriptAdapter())
}


def parse_external_session_spec(
    spec: str,
    *,
    adapters: dict[str, ExternalTelemetryAdapter] | None = None,
) -> tuple[str, str, str | None]:
    """Parse --external-session '[role=]client:session-id' into (client, session_id, role|None)."""
    registry = EXTERNAL_TELEMETRY_ADAPTERS if adapters is None else adapters
    raw = str(spec or "").strip()
    if not raw:
        raise ValueError("--external-session must be non-empty")
    _check_spec_privacy(raw, "--external-session", allow_uuid=True)
    role: str | None = None
    target = raw
    if "=" in raw:
        role_raw, target = raw.split("=", 1)
        role = role_raw.strip()
        target = target.strip()
        if role not in _EXTERNAL_SPEC_ROLES:
            raise ValueError(
                f"Unsupported --external-session role {role!r}; allowed: {', '.join(sorted(_EXTERNAL_SPEC_ROLES))}"
            )
    if ":" not in target:
        raise ValueError("--external-session must use '[role=]client:session-id' (e.g. codex:<uuid>)")
    client_raw, sid_raw = target.split(":", 1)
    client = client_raw.strip().lower()
    sid = sid_raw.strip().lower()
    adapter = registry.get(client)
    if adapter is None:
        raise ValueError(
            f"Unsupported --external-session client {client!r}; allowed: {', '.join(sorted(registry))}"
        )
    if not adapter.validate_session_id(sid):
        raise ValueError(f"--external-session {client} ID must be a valid session/conversation identifier")
    return client, sid, role


def finalize_external_collection(
    raw: dict[str, Any], *, since_ms: int | None, inclusive_since: bool = False
) -> dict[str, Any]:
    """Convert adapter output into the `_collect_sessions_readonly` shape (window-filtered)."""
    if not raw.get("found"):
        missing_roots = list(raw.get("missing_roots") or [])
        return {
            "found": False,
            "reason": raw.get("reason") or "telemetry_unavailable",
            "missing_roots": missing_roots,
            "incomplete_tokens": bool(raw.get("incomplete_tokens")) or bool(missing_roots),
        }
    sessions: dict[str, dict[str, Any]] = raw["sessions"]
    children_of: dict[str, list[str]] = defaultdict(list)
    for key, sess in sessions.items():
        if sess.get("parent_id") in sessions:
            children_of[sess["parent_id"]].append(key)
    root_of: dict[str, str] = {}
    roots_of: dict[str, list[str]] = defaultdict(list)
    for root in raw["roots"]:
        visited: set[str] = set()
        stack = [root]
        while stack:
            cur = stack.pop(0)
            if cur in visited:
                continue
            visited.add(cur)
            root_of.setdefault(cur, root)
            roots_of[cur].append(root)
            stack.extend(children_of.get(cur, []))
    all_rows = [r for r in raw["rows"] if r["session_id"] in root_of]
    dev_sessions = {r["session_id"] for r in all_rows if r["agent"] not in _REVIEW_AGENT_LABELS}
    if since_ms is None:
        rows = all_rows
    elif inclusive_since:
        rows = [r for r in all_rows if _row_done_ms(r) >= since_ms]
    else:
        rows = [r for r in all_rows if _row_done_ms(r) > since_ms]
    ambiguous = since_ms is not None and any(since_ms - 1000 < _row_done_ms(r) <= since_ms for r in all_rows)
    # Timsort is stable: keying without row id preserves within-session emission order (e.g. error before same-ms recovery).
    rows.sort(key=lambda r: (int(r["time_created"] or 0), _row_done_ms(r), str(r["session_id"] or "")))
    return {
        "found": True,
        "root_ids": list(raw["roots"]),
        "missing_roots": list(raw.get("missing_roots") or []),
        "root_of": root_of,
        "roots_of": dict(roots_of),
        "dev_sessions": dev_sessions,
        "ambiguous_boundary": ambiguous,
        "truncated": bool(raw.get("truncated")),
        "incomplete_tokens": bool(raw.get("incomplete_tokens")),
        "sessions": {k: v for k, v in sessions.items() if k in root_of},
        "messages": rows,
        "user_turns_by_session": {k: sorted(v) for k, v in (raw.get("user_turns") or {}).items() if k in root_of},
    }


def collect_external_telemetry(
    specs: list[tuple[str, str, str | None]],
    *,
    parse_ref: Callable[[dict[str, Any]], dict[str, str] | None],
    env: Any | None = None,
    stores: dict[str, Path] | None = None,
    since_ms: int | None = None,
    inclusive_since: bool = False,
    adapters: dict[str, ExternalTelemetryAdapter] | None = None,
) -> list[dict[str, Any]]:
    """Run each external adapter strictly read-only for explicit specs (+ env-discovered roots when env given)."""
    registry = EXTERNAL_TELEMETRY_ADAPTERS if adapters is None else adapters
    by_client: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
    env_discovered: set[str] = set()
    for client, sid, role in specs:
        if client not in registry:
            raise ValueError(f"Unsupported external telemetry client {client!r}")
        if all(sid != s for s, _ in by_client[client]):
            by_client[client].append((sid, role))
    if env is not None:
        for client, adapter in registry.items():
            for sid in adapter.env_roots(env):
                if all(sid != s for s, _ in by_client[client]):
                    by_client[client].append((sid, None))
                    env_discovered.add(client)
    results: list[dict[str, Any]] = []
    for client in sorted(by_client):
        roots = by_client[client]
        if not roots:
            continue
        adapter = registry[client]
        store = (stores or {}).get(client) or adapter.default_store(env if env is not None else os.environ)
        try:
            raw = adapter.collect_raw(
                Path(store), roots, walk_to_root=client in env_discovered, parse_ref=parse_ref
            )
        except (OSError, ValueError, sqlite3.Error, RecursionError, MemoryError):
            raw = {
                "found": False,
                "reason": "telemetry_unavailable",
                "missing_roots": [adapter.key(s) for s, _ in roots],
                "incomplete_tokens": True,
            }
        results.append(finalize_external_collection(raw, since_ms=since_ms, inclusive_since=inclusive_since))
    return results


def merge_collected_telemetry(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge OpenCode + external collection results; not-found parts contribute missing roots only."""
    found_parts = [p for p in parts if p.get("found")]
    missing: list[str] = []
    for p in parts:
        missing.extend(p.get("missing_roots") or [])
    if not found_parts:
        reason = next((p.get("reason") for p in parts if p.get("reason")), None) or "telemetry_unavailable"
        return {"found": False, "reason": reason, "missing_roots": missing}
    merged: dict[str, Any] = {
        "found": True,
        "root_ids": [],
        "missing_roots": missing,
        "root_of": {},
        "roots_of": {},
        "dev_sessions": set(),
        "ambiguous_boundary": False,
        "truncated": False,
        "incomplete_tokens": any(bool(p.get("incomplete_tokens")) for p in parts),
        "sessions": {},
        "messages": [],
        "user_turns_by_session": {},
    }
    for p in found_parts:
        merged["root_ids"].extend(p.get("root_ids") or [])
        merged["root_of"].update(p.get("root_of") or {})
        for sid, rlist in (p.get("roots_of") or {}).items():
            existing = merged["roots_of"].setdefault(sid, [])
            for r in rlist:
                if r not in existing:
                    existing.append(r)
        merged["dev_sessions"].update(p.get("dev_sessions") or set())
        merged["ambiguous_boundary"] = merged["ambiguous_boundary"] or bool(p.get("ambiguous_boundary"))
        merged["truncated"] = merged["truncated"] or bool(p.get("truncated"))
        merged["incomplete_tokens"] = merged["incomplete_tokens"] or bool(p.get("incomplete_tokens"))
        merged["sessions"].update(p.get("sessions") or {})
        merged["messages"].extend(p.get("messages") or [])
        merged["user_turns_by_session"].update(p.get("user_turns_by_session") or {})
    merged["messages"].sort(key=lambda r: (int(r.get("time_created") or 0), _row_done_ms(r), str(r.get("session_id") or "")))
    return merged
