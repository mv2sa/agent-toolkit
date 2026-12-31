"""Read-only benchmark upkeep inventory derived from committed Git evidence."""

from __future__ import annotations

import datetime
import json
import math
import os
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

from .qualifications import validate_qualification_manifest

UPKEEP_SCHEMA_VERSION = 1
DISPOSITIONS = (
    "keep_evidence",
    "reassess_bounded",
    "assess_suite",
    "freeze_evidence",
    "needs_decision_link",
)
_ACTIVE = {"qualified"}
_BOUNDED = {"experimental", "maintainer_exception"}
_RETIRED = {"rejected", "retired"}
_NEGATIVE_DECISIONS = {"rejected", "retired", "maintainer_exception"}
_COST_KEYS = ("total_billed_usd", "total_combined_usd", "estimated_usd")
_TRIAL_COSTS = ("billed_usd", "cost_usd", "estimated_usd")
_TRIAL_COUNTS = ("total_attempts", "total_trials", "scored", "valid_n", "n", "attempts")
_ROUTE_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:#[A-Za-z0-9_.-]+)?$")
_SIGNAL_FIELDS = {
    "qualified", "compact_qualifies", "improvement_threshold_met",
    "integrity_ok", "integrity_errors", "infra_errors",
    "grand_total_infra_errors", "infra", "goals_met", "arms", "trials",
    "track1_by_arm", "track2_by_arm", "summary", "overall_by_arm",
    "by_task_arm", "by_task_model_arm", "pass2_retry_handoff_trials",
    "positive_n", "negative_n", "model", "models", "canary", "heldout",
    "standing_token_overhead", "baseline", "counts",
}
_EFFORT_REASON = (
    "Active agent effort is not recorded in committed reports, manifests or git history; "
    "recorded commit counts are a change proxy, not minutes."
)
_SAVINGS_REASON = (
    "Committed reports record one-time study inference and no future rerun cadence or active "
    "upkeep effort, so estimated savings are unknown rather than zero."
)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        converted = float(value)
    except (OverflowError, ValueError):
        return None
    return converted if math.isfinite(converted) else None


def _sum_numbers(values: list[float], label: str) -> float:
    total = 0.0
    for value in values:
        total += value
        if not math.isfinite(total):
            raise ValueError(f"{label} aggregate is not finite")
    return total


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _date(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    day = value[:10]
    return day if day[4] == "-" and day[7] == "-" else None


def _date_field(value: Any, label: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime.date):
        return value.isoformat()
    raise ValueError(f"{label} must be a date or string")


def _is_zero(value: float) -> bool:
    return not value


def _safe_rel_path(path: Any) -> bool:
    if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path:
        return False
    return all(part not in {"", ".", ".."} for part in path.split("/"))


def _git_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update({
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "LC_ALL": "C",
    })
    return env


def _git_bytes(root: Path, args: list[str]) -> bytes:
    command = ["git", "--no-optional-locks", "--no-replace-objects", "-C", str(root), *args]
    try:
        proc = subprocess.run(command, capture_output=True, env=_git_env(), check=False)
    except OSError as exc:
        raise ValueError(f"could not run git: {exc}") from exc
    if proc.returncode != 0:
        error = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        detail = error[0] if error else f"exit status {proc.returncode}"
        raise ValueError(f"git {' '.join(args[:2])} failed: {detail}")
    return proc.stdout


def _git_text(root: Path, args: list[str]) -> str:
    return _git_bytes(root, args).decode("utf-8", "replace").strip()


def _git_optional(root: Path, args: list[str]) -> str | None:
    command = ["git", "--no-optional-locks", "--no-replace-objects", "-C", str(root), *args]
    try:
        proc = subprocess.run(command, capture_output=True, env=_git_env(), check=False)
    except OSError as exc:
        raise ValueError(f"could not run git: {exc}") from exc
    return proc.stdout.decode("utf-8", "replace").strip() if proc.returncode == 0 else None


class _Snapshot:
    """Committed evidence reader for one explicit local Git revision."""

    def __init__(self, root: Path, rev: str = "HEAD"):
        if not root.is_dir():
            raise ValueError(f"repository path is not a directory: {root}")
        self.root = root.resolve()
        toplevel = _git_text(self.root, ["rev-parse", "--show-toplevel"])
        if Path(toplevel).resolve() != self.root:
            raise ValueError(f"repository path must be the Git checkout root: {self.root}")
        self.commit = _git_text(self.root, ["rev-parse", "--verify", f"{rev}^{{commit}}"])
        self.rev = rev
        entries: dict[str, tuple[str, str, str]] = {}
        for chunk in _git_bytes(self.root, ["ls-tree", "-r", "-z", self.commit]).split(b"\0"):
            if not chunk:
                continue
            meta, sep, path_bytes = chunk.partition(b"\t")
            if not sep:
                raise ValueError("could not parse the committed Git tree")
            try:
                fields = meta.decode("ascii", "strict").split()
            except UnicodeDecodeError as exc:
                raise ValueError("could not parse the committed Git tree entry") from exc
            if len(fields) != 3:
                raise ValueError("could not parse the committed Git tree entry")
            try:
                path = path_bytes.decode("utf-8", "strict")
            except UnicodeDecodeError as exc:
                raise ValueError("committed Git path is not valid UTF-8") from exc
            entries[path] = (fields[0], fields[1], fields[2])
        self.entries = entries
        self._blobs: dict[str, bytes] = {}

    def has_path(self, path: str) -> bool:
        return path in self.entries

    def is_regular(self, path: str) -> bool:
        entry = self.entries.get(path)
        return bool(entry and entry[1] == "blob" and entry[0] in {"100644", "100755"})

    def require_regular(self, path: str, label: str) -> None:
        if not _safe_rel_path(path):
            raise ValueError(f"{label} has an invalid path: {path!r}")
        entry = self.entries.get(path)
        if entry is None:
            raise ValueError(f"{label} not found in committed revision {self.commit[:12]}: {path}")
        mode, kind, _ = entry
        if kind != "blob" or mode not in {"100644", "100755"}:
            raise ValueError(f"{label} must be a regular committed file, not a symlink or special entry: {path}")

    def read_bytes(self, path: str, label: str) -> bytes:
        self.require_regular(path, label)
        if path not in self._blobs:
            self._blobs[path] = _git_bytes(self.root, ["cat-file", "blob", self.entries[path][2]])
        return self._blobs[path]

    def read_text(self, path: str, label: str) -> str:
        data = self.read_bytes(path, label)
        try:
            return data.decode("utf-8", "strict")
        except UnicodeDecodeError as exc:
            raise ValueError(f"could not read {path}: not valid UTF-8") from exc

    def read_json(self, path: str, label: str) -> Any:
        try:
            return json.loads(self.read_text(path, label))
        except json.JSONDecodeError as exc:
            raise ValueError(f"could not read {path}: {exc}") from exc

    def read_toml(self, path: str, label: str) -> dict[str, Any]:
        try:
            data = tomllib.loads(self.read_text(path, label))
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"could not read {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"could not read {path}: expected a TOML table")
        return data

    def paths_under(self, prefix: str) -> list[str]:
        return sorted(path for path in self.entries if path.startswith(prefix))


def _report_ids(snapshot: _Snapshot) -> list[str]:
    prefix = "benchmarks/reports/"
    ids: set[str] = set()
    for path in snapshot.paths_under(prefix):
        parts = path[len(prefix):].split("/")
        if parts[-1] in {"report.md", "summary.json"}:
            snapshot.require_regular(path, "benchmark report evidence")
            ids.add("/".join(parts[:-1]))
        elif not snapshot.is_regular(path):
            raise ValueError(f"benchmark evidence must be a regular committed file: {path}")
    if not ids:
        raise ValueError("benchmark reports directory was not found in the committed revision: benchmarks/reports")
    return sorted(ids)


def _optional_str(record: dict[str, Any], key: str, label: str) -> str | None:
    value = record.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{label}.{key} must be a string")
    return value


def _load_decisions(
    snapshot: _Snapshot, report_ids: list[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, str]]:
    reports: dict[str, dict[str, Any]] = {}
    families: dict[str, dict[str, Any]] = {}
    family_refs: dict[str, str] = {}

    archive = "site/archive.toml"
    if snapshot.has_path(archive):
        edition = snapshot.read_toml(archive, "Field Notes archive")
        published = _date_field(edition.get("published"), "site/archive.toml.published")
        setups_raw = edition.get("setups", {})
        if not isinstance(setups_raw, dict):
            raise ValueError("site/archive.toml setups must be a table")
        setups: dict[str, dict[str, str]] = {}
        for run_id, setup in setups_raw.items():
            if not isinstance(run_id, str) or not isinstance(setup, list) or len(setup) != 2 or not all(
                isinstance(part, str) and part for part in setup
            ):
                raise ValueError(f"site/archive.toml setup for {run_id!r} must be [label, path]")
            snapshot.require_regular(setup[1], f"site/archive.toml setup for {run_id!r}")
            setups[run_id] = {"label": setup[0], "path": setup[1], "source": "site/archive.toml#setups"}
        notes = edition.get("notes")
        if not isinstance(notes, list):
            raise ValueError("site/archive.toml notes must be an array of tables")
        seen_slugs: set[str] = set()
        seen_runs: set[str] = set()
        for index, note in enumerate(notes):
            if not isinstance(note, dict):
                raise ValueError(f"site/archive.toml notes[{index}] must be a table")
            slug = note.get("slug")
            if not isinstance(slug, str) or not slug:
                raise ValueError(f"site/archive.toml notes[{index}].slug must be a non-empty string")
            if slug in seen_slugs:
                raise ValueError(f"site/archive.toml duplicate note slug: {slug!r}")
            seen_slugs.add(slug)
            label = f"site/archive.toml#{slug}"
            number = note.get("number")
            if number is not None and (isinstance(number, bool) or not isinstance(number, int)):
                raise ValueError(f"{label}.number must be an integer")
            suite_disposition = _optional_str(note, "suite_disposition", label)
            runs = note.get("runs")
            if not isinstance(runs, list) or not runs:
                raise ValueError(f"{label}.runs must be a non-empty array")
            run_ids: list[str] = []
            for row_index, row in enumerate(runs):
                if not isinstance(row, list) or len(row) != 2 or not all(isinstance(part, str) and part for part in row):
                    raise ValueError(f"{label}.runs[{row_index}] must be [report_id, label]")
                run_id = row[0]
                if run_id in seen_runs:
                    raise ValueError(f"{label} repeats report {run_id!r}")
                if run_id not in report_ids:
                    raise ValueError(f"site/archive.toml note {slug!r} references missing report {run_id!r}")
                seen_runs.add(run_id)
                run_ids.append(run_id)
            decision = {
                "text": _optional_str(note, "decision", label),
                "detail": _optional_str(note, "decision_detail", label),
                "source": label,
                "published": published,
                "suite_disposition": suite_disposition,
                "suite_disposition_source": label if suite_disposition else None,
            }
            families[slug] = {
                "id": slug,
                "title": _optional_str(note, "title", label),
                "topic": _optional_str(note, "topic", label),
                "order": number,
                "decision": decision,
                "runs": run_ids,
            }
            family_refs[label] = slug
            for run_id in run_ids:
                reports[run_id] = {
                    **decision,
                    "order": number,
                    "title": _optional_str(note, "title", label),
                    "topic": _optional_str(note, "topic", label),
                    "family": slug,
                    "scope": "family",
                }
                if run_id in setups:
                    reports[run_id]["setup"] = setups[run_id]

    study_paths: list[str] = []
    for path in snapshot.paths_under("site/studies/"):
        rest = path[len("site/studies/"):]
        if "/" not in rest and rest.endswith(".toml"):
            study_paths.append(path)
    for path in study_paths:
        snapshot.require_regular(path, "Field Notes study")
        study = snapshot.read_toml(path, "Field Notes study")
        report_id = study.get("report")
        if not isinstance(report_id, str) or report_id not in report_ids:
            raise ValueError(f"{path} references missing report {report_id!r}")
        suite_disposition = _optional_str(study, "suite_disposition", path)
        decision = {
            "text": _optional_str(study, "decision", path),
            "detail": _optional_str(study, "decision_detail", path),
            "source": path,
            "published": _date_field(study.get("published"), f"{path}.published"),
            "run_date": _date_field(study.get("run_date"), f"{path}.run_date"),
            "suite_disposition": suite_disposition,
            "suite_disposition_source": path if suite_disposition else None,
        }
        runner = _optional_str(study, "runner", path)
        setup = None
        if runner:
            runner_path = f"benchmarks/scripts/{runner}"
            snapshot.require_regular(runner_path, f"{path} runner")
            setup = {"label": "Evaluation runner", "path": runner_path, "source": path}
        if report_id in reports:
            family_id = reports[report_id]["family"]
            family_decision = families[family_id]["decision"]
            for key, value in decision.items():
                if key in {"text", "detail", "source", "published"} and not reports[report_id].get(key):
                    reports[report_id][key] = value
                if key in {"text", "detail", "source", "published"} and family_decision is not None and not family_decision.get(key):
                    family_decision[key] = value
            if suite_disposition is not None:
                existing = family_decision.get("suite_disposition") if family_decision is not None else None
                if existing is not None and existing != suite_disposition:
                    raise ValueError(
                        f"conflicting suite_disposition for family {family_id!r}: "
                        f"{existing!r} vs {suite_disposition!r}"
                    )
                if family_decision is not None:
                    family_decision["suite_disposition"] = suite_disposition
                    family_decision["suite_disposition_source"] = path
                reports[report_id]["suite_disposition"] = suite_disposition
                reports[report_id]["suite_disposition_source"] = path
            if setup:
                reports[report_id].setdefault("setup", setup)
        else:
            family_id = f"study/{Path(path).stem}"
            if family_id in families:
                raise ValueError(f"family id collision for study {path!r}: {family_id!r}")
            families[family_id] = {
                "id": family_id,
                "title": _optional_str(study, "title", path),
                "topic": _optional_str(study, "topic", path),
                "order": None,
                "decision": dict(decision),
                "runs": [report_id],
            }
            reports[report_id] = {**decision, "family": family_id, "scope": "study"}
            if setup:
                reports[report_id]["setup"] = setup
        family_refs[path] = family_id

    assigned = {run for family in families.values() for run in family["runs"]}
    for report_id in report_ids:
        if report_id in assigned:
            continue
        owner = next((fid for fid in families if report_id.startswith(fid + "/")), None)
        if owner:
            families[owner]["runs"].append(report_id)
            base = families[owner]["decision"] or {}
            reports[report_id] = {
                "text": base.get("text"), "detail": base.get("detail"),
                "source": base.get("source"), "published": base.get("published"),
                "suite_disposition": base.get("suite_disposition"),
                "suite_disposition_source": base.get("suite_disposition_source"),
                "family": owner, "scope": "family",
            }
        else:
            if report_id in families:
                raise ValueError(f"family id collision for report {report_id!r}")
            families[report_id] = {
                "id": report_id, "title": report_id, "topic": None, "order": None,
                "decision": None, "runs": [report_id],
            }
            reports[report_id] = {
                "text": None, "detail": None, "source": None, "published": None,
                "suite_disposition": None, "suite_disposition_source": None,
                "family": report_id, "scope": None,
            }
    for family in families.values():
        family["runs"] = sorted(dict.fromkeys(family["runs"]))
    return reports, families, family_refs


def _manifest_decision(entry: dict[str, Any], kind: str) -> dict[str, Any]:
    q = entry["qualification"]
    return {
        "id": entry["id"], "kind": kind, "state": q["state"],
        "qualified": q["qualified"], "evaluated_at": q["evaluated_at"],
        "decided_at": q["decided_at"],
    }


def _qualification_links(
    snapshot: _Snapshot, report_ids: list[str], families: dict[str, dict[str, Any]], family_refs: dict[str, str],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    manifest_path = "manifests/skill-decisions.json"
    raw = snapshot.read_json(manifest_path, "qualification manifest")
    try:
        manifest = validate_qualification_manifest(raw)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ValueError(f"invalid qualification manifest {manifest_path}: {exc}") from exc
    report_links: dict[str, list[dict[str, Any]]] = {rid: [] for rid in report_ids}
    family_links: dict[str, list[dict[str, Any]]] = {}
    for collection, kind in (("skills", "skill"), ("agents", "agent"), ("mcp_servers", "mcp_server")):
        for entry in manifest[collection]:
            record = _manifest_decision(entry, kind)
            for ref in entry["qualification"]["evidence"]:
                path, has_fragment, fragment = ref.partition("#")
                if "://" in path:
                    continue
                if not _safe_rel_path(path):
                    raise ValueError(
                        f"qualification {kind} {entry['id']!r} references invalid evidence path: {path}"
                    )
                if not snapshot.is_regular(path):
                    raise ValueError(
                        f"qualification {kind} {entry['id']!r} references missing evidence file: {path}"
                    )
                if path == "site/archive.toml":
                    ref_key = f"{path}#{fragment}"
                    if not has_fragment or ref_key not in family_refs:
                        raise ValueError(
                            f"qualification {kind} {entry['id']!r} references missing Field Notes note: {ref}"
                        )
                    family_id = family_refs[ref_key]
                    family_links.setdefault(family_id, []).append(record)
                elif path.startswith("site/studies/"):
                    if has_fragment:
                        raise ValueError(
                            f"qualification {kind} {entry['id']!r} references unsupported Field Notes study fragment: {ref}"
                        )
                    if path not in family_refs:
                        raise ValueError(
                            f"qualification {kind} {entry['id']!r} references missing Field Notes study: {ref}"
                        )
                    family_id = family_refs[path]
                    family_links.setdefault(family_id, []).append(record)
                elif path.startswith("benchmarks/reports/"):
                    parts = path.removeprefix("benchmarks/reports/").split("/")
                    report_id = "/".join(parts[:-1])
                    if len(parts) >= 2 and report_id in report_links and record not in report_links[report_id]:
                        report_links[report_id].append(record)
    for links in [*report_links.values(), *family_links.values()]:
        links.sort(key=lambda item: (item["decided_at"], item["kind"], item["id"], item["state"]))
    return report_links, family_links


def _validate_arm_object(value: dict[str, Any], label: str) -> None:
    if not value:
        return
    if any(key in value for key in (*_COST_KEYS, *_TRIAL_COUNTS, "avg_cost_usd", "passes", "pass_rate")):
        return
    if all(isinstance(child, dict) for child in value.values()):
        for name, child in value.items():
            _validate_arm_object(child, f"{label}.{name}")
        return
    raise ValueError(f"{label} must be an arm object or nested arm group")


def _validate_arms(arms: Any, label: str) -> None:
    if isinstance(arms, dict):
        value_types = {type(value) for value in arms.values()}
        if value_types <= {str}:
            return
        for name, value in arms.items():
            if not isinstance(value, dict):
                raise ValueError(f"{label}.{name} must be an object or all values must be label strings")
            _validate_arm_object(value, f"{label}.{name}")
    elif isinstance(arms, list):
        if all(isinstance(value, str) for value in arms):
            return
        for index, value in enumerate(arms):
            if not isinstance(value, dict):
                raise ValueError(f"{label}[{index}] must be an object or all values must be label strings")
            _validate_arm_object(value, f"{label}[{index}]")
    else:
        raise ValueError(f"{label} must be an object or array of objects")


def _validate_summary(summary: Any, report_id: str) -> None:
    label = f"benchmarks/reports/{report_id}/summary.json"
    if isinstance(summary, list):
        if not summary:
            raise ValueError(f"{label} must not be an empty array")
        for index, row in enumerate(summary):
            if not isinstance(row, dict):
                raise ValueError(f"{label}[{index}] must be an object")
        return
    if not isinstance(summary, dict):
        raise ValueError(f"{label} must be an object or array of objects")
    for key in ("trials", "pass2_retry_handoff_trials"):
        if key in summary:
            rows = summary[key]
            if not isinstance(rows, list):
                raise ValueError(f"{label}.{key} must be an array")
            for index, row in enumerate(rows):
                if not isinstance(row, dict):
                    raise ValueError(f"{label}.{key}[{index}] must be an object")
    if "arms" in summary:
        _validate_arms(summary["arms"], f"{label}.arms")
    for key in ("track1_by_arm", "track2_by_arm"):
        if key in summary:
            value = summary[key]
            if not isinstance(value, dict):
                raise ValueError(f"{label}.{key} must be an object")
            for name, arm in value.items():
                if not isinstance(arm, dict):
                    raise ValueError(f"{label}.{key}.{name} must be an object")
    if "counts" in summary:
        counts = summary["counts"]
        if not isinstance(counts, dict):
            raise ValueError(f"{label}.counts must be an object")
        for key, value in counts.items():
            if not isinstance(key, str) or _int(value) is None:
                raise ValueError(f"{label}.counts.{key} must be a non-negative integer")
    if "total_trials" in summary and _int(summary["total_trials"]) is None:
        raise ValueError(f"{label}.total_trials must be a non-negative integer")
    if "grand_total_billed_usd" in summary:
        value = summary["grand_total_billed_usd"]
        if value is not None and (_num(value) is None or _num(value) < 0):
            raise ValueError(f"{label}.grand_total_billed_usd must be a non-negative number")
    if "unpriced_trigger_attempts" in summary and not isinstance(summary["unpriced_trigger_attempts"], list):
        raise ValueError(f"{label}.unpriced_trigger_attempts must be an array")


def _arm_leaves(arms: Any) -> list[dict[str, Any]]:
    leaves: list[dict[str, Any]] = []
    if isinstance(arms, dict):
        if arms and all(isinstance(value, str) for value in arms.values()):
            return []
        for value in arms.values():
            if not isinstance(value, dict) or not value:
                leaves.append({})
                continue
            if any(key in value for key in _COST_KEYS + _TRIAL_COUNTS):
                leaves.append(value)
            else:
                nested = _arm_leaves(value)
                leaves.extend(nested if nested else [{}])
    elif isinstance(arms, list):
        if not all(isinstance(value, str) for value in arms):
            leaves.extend(value for value in arms)
    return leaves


def _arm_attempts(leaf: dict[str, Any]) -> int | None:
    for key in ("total_attempts", "total_trials", "attempts", "n", "valid_n"):
        value = _num(leaf.get(key))
        if value is not None:
            return int(value)
    return None


def _arm_valid(leaf: dict[str, Any]) -> int | None:
    for key in ("scored", "valid_n", "n", "total_trials"):
        value = _num(leaf.get(key))
        if value is not None:
            return int(value)
    return None


def _row_pricing_complete(row: dict[str, Any]) -> bool:
    if row.get("telemetry_ok") is False:
        return False
    unpriced = row.get("unpriced_models")
    return not (isinstance(unpriced, list) and unpriced)


def _trial_cost(row: dict[str, Any]) -> float | None:
    if not _row_pricing_complete(row):
        return None
    for key in _TRIAL_COSTS:
        value = _num(row.get(key))
        if value is not None:
            return value
    return None


def _models(summary: Any) -> list[str]:
    found: set[str] = set()

    def add(value: Any) -> None:
        if isinstance(value, str) and _ROUTE_RE.fullmatch(value):
            found.add(value)

    def walk(value: Any, context: str | None = None) -> None:
        if isinstance(value, dict):
            if context in {"by_model", "matched", "probes", "routes"}:
                for key, child in value.items():
                    add(key)
                    walk(child, None)
            elif context in {"models", "specialist_models"}:
                for key, child in value.items():
                    add(key)
                    add(child)
                    walk(child, None)
            elif context in {"model", "route", "root_model", "verified_model_routes"}:
                for key, child in value.items():
                    add(key)
                    add(child)
                    walk(child, context)
            else:
                for key, child in value.items():
                    if key in {
                        "by_model", "matched", "probes", "models", "specialist_models",
                        "verified_model_routes", "routes", "model", "route", "root_model",
                    }:
                        walk(child, key)
                    else:
                        walk(child, None)
        elif isinstance(value, list):
            for item in value:
                walk(item, context)
        elif context in {
            "models", "specialist_models", "verified_model_routes", "routes",
            "model", "route", "root_model",
        }:
            add(value)

    if isinstance(summary, (dict, list)):
        walk(summary)
    return sorted(found)


def _inference(summary: Any, has_summary: bool) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "unknown", "estimated_usd": None, "trials": None,
        "models": _models(summary) if has_summary else [], "basis": None, "notes": [],
        "counts": {"declared": None, "attempted": None, "valid": None, "priced": None},
    }
    if not has_summary:
        result["notes"].append("summary.json is missing; no machine-readable inference fields")
        return result

    choices: list[dict[str, Any]] = []
    notes: list[str] = []
    trials: int | None = None
    declared_total: int | None = None
    summary_flags: list[str] = []
    counts: dict[str, int | None] = {"declared": None, "attempted": None, "valid": None, "priced": None}

    def add_choice(amount: float, new_status: str, new_basis: str, extra: list[str] | None = None) -> None:
        choices.append({
            "status": new_status, "estimated_usd": float(amount), "basis": new_basis,
            "notes": list(extra or []),
        })

    def reconcile(choice: dict[str, Any], scope: int | None) -> None:
        if declared_total is None:
            return
        if scope is None:
            choice["notes"].append(f"attempt coverage is unknown against {declared_total} declared attempts")
            if choice["status"] == "known":
                choice["status"] = "partial"
        elif scope != declared_total:
            choice["notes"].append(f"cost covers {scope} of {declared_total} declared attempts")
            if choice["status"] == "known":
                choice["status"] = "partial"

    def degrade(choice: dict[str, Any], reason: str) -> None:
        choice["notes"].append(reason)
        if choice["status"] == "known":
            choice["status"] = "partial"

    if isinstance(summary, list):
        rows = summary
        trials = len(rows)
        values = [
            _num(row.get("estimated_usd")) if _row_pricing_complete(row) else None
            for row in rows
        ]
        flagged = sum(1 for row in rows if not _row_pricing_complete(row))
        if flagged:
            notes.append(f"{flagged} row(s) report unpriced models or missing telemetry")
        known = [value for value in values if value is not None]
        counts["attempted"] = len(rows)
        if all("passed" in row for row in rows):
            counts["valid"] = sum(1 for row in rows if row.get("passed") is True)
        counts["priced"] = len(known)
        if rows and len(known) == len(rows):
            add_choice(_sum_numbers(values, "rows.estimated_usd"), "known", "sum(rows.estimated_usd)")
        elif known:
            add_choice(_sum_numbers(known, "rows.estimated_usd"), "partial", "partial sum(rows.estimated_usd)", [
                f"{len(rows) - len(known)} rows have no usable estimated_usd"
            ])
    elif isinstance(summary, dict):
        summary_counts = summary.get("counts")
        if isinstance(summary_counts, dict):
            declared_total = sum(int(value) for value in summary_counts.values())
        total_trials = _int(summary.get("total_trials"))
        if total_trials is not None:
            declared_total = total_trials
        counts["declared"] = declared_total
        if declared_total is not None:
            trials = declared_total
        grand = _num(summary.get("grand_total_billed_usd"))
        if grand is not None:
            add_choice(grand, "known", "summary.grand_total_billed_usd")

        track1, track2 = summary.get("track1_by_arm"), summary.get("track2_by_arm")
        if isinstance(track1, dict) and isinstance(track2, dict):
            track1_values = [_num(arm.get("total_billed_usd")) for arm in track1.values()]
            track2_values = [_num(arm.get("total_combined_usd")) for arm in track2.values()]
            all_values = track1_values + track2_values
            known_values = [value for value in all_values if value is not None]
            track_arms = [arm for collection in (track1, track2) for arm in collection.values()]
            valid_counts = [_num(arm.get("valid_n")) for arm in track_arms]
            infra_counts = [_num(arm.get("infra_errors")) for arm in track_arms]
            valid_total = int(sum(valid_counts)) if valid_counts and all(v is not None for v in valid_counts) else None
            attempt_total = None
            if valid_counts and infra_counts and all(v is not None for v in valid_counts) and all(
                i is not None for i in infra_counts
            ):
                attempt_total = int(sum(valid_counts) + sum(infra_counts))
            track2_arm_list = list(track2.values())
            track2_valid = [_num(arm.get("valid_n")) for arm in track2_arm_list]
            track2_infra = [_num(arm.get("infra_errors")) for arm in track2_arm_list]
            track2_attempt_total = None
            if track2_valid and track2_infra and all(v is not None for v in track2_valid) and all(
                i is not None for i in track2_infra
            ):
                track2_attempt_total = int(sum(track2_valid) + sum(track2_infra))
            if counts["attempted"] is None and attempt_total is not None:
                counts["attempted"] = attempt_total
            if counts["valid"] is None and valid_total is not None:
                counts["valid"] = valid_total
            track2_trials = summary.get("track2_trials") if isinstance(summary.get("track2_trials"), list) else []
            if all_values and len(known_values) == len(all_values):
                if track2_trials:
                    author_values = [
                        _num(row.get("author_billed_usd")) if _row_pricing_complete(row) else None
                        for row in track2_trials
                    ]
                    flagged_trials = sum(1 for row in track2_trials if not _row_pricing_complete(row))
                    if flagged_trials:
                        summary_flags.append(
                            f"{flagged_trials} trial row(s) report unpriced models or missing telemetry"
                        )
                    author_known = [value for value in author_values if value is not None]
                    track1_total = _sum_numbers(
                        [value for value in track1_values if value is not None], "track1.total_billed_usd"
                    )
                    if len(author_known) == len(author_values):
                        total = _sum_numbers(
                            [track1_total, _sum_numbers(author_known, "track2.author_billed_usd")],
                            "track1 + track2 author cost",
                        )
                        add_choice(
                            total, "known",
                            "sum(track1.total_billed_usd + track2_trials.author_billed_usd)",
                        )
                        reconcile(choices[-1], attempt_total)
                        if track2_attempt_total is None:
                            degrade(choices[-1], "track 2 attempt coverage is unknown")
                        elif len(track2_trials) != track2_attempt_total:
                            degrade(
                                choices[-1],
                                f"track 2 author costs cover {len(track2_trials)} of "
                                f"{track2_attempt_total} attempts",
                            )
                        if counts["priced"] is None:
                            counts["priced"] = attempt_total
                    elif author_known:
                        total = _sum_numbers(
                            [track1_total, _sum_numbers(author_known, "track2.author_billed_usd")],
                            "track1 + track2 author cost",
                        )
                        add_choice(
                            total, "partial",
                            "partial sum(track1.total_billed_usd + track2_trials.author_billed_usd)",
                            [f"{len(author_values) - len(author_known)} track 2 trial rows lack author cost"],
                        )
                    else:
                        add_choice(
                            track1_total, "partial",
                            "partial sum(track1.total_billed_usd)",
                            ["track 2 incremental author spend is unavailable; no combined double counting"],
                        )
                else:
                    total = _sum_numbers(known_values, "track1/track2 totals")
                    add_choice(
                        total, "partial", "sum(track1.total_billed_usd + track2.total_combined_usd)",
                        ["Track 2 combined cost overlaps Track 1 reviewer spend; author-only breakdown unavailable"],
                    )
            elif known_values:
                add_choice(
                    _sum_numbers(known_values, "track1/track2 partial totals"), "partial",
                    "partial sum(track1/track2 totals)",
                )
            if trials is None and attempt_total is not None:
                trials = attempt_total

        rows: list[dict[str, Any]] = []
        for key in ("trials", "pass2_retry_handoff_trials"):
            if isinstance(summary.get(key), list):
                rows.extend(summary[key])
        if rows:
            flagged_rows = sum(1 for row in rows if not _row_pricing_complete(row))
            if flagged_rows:
                summary_flags.append(
                    f"{flagged_rows} trial row(s) report unpriced models or missing telemetry"
                )
            values = [_trial_cost(row) for row in rows]
            known = [value for value in values if value is not None]
            if counts["attempted"] is None:
                counts["attempted"] = len(rows)
            if counts["valid"] is None and all("outcome" in row for row in rows):
                counts["valid"] = sum(
                    1 for row in rows if row.get("outcome") not in {"infra", "infra_error"}
                )
            if counts["priced"] is None:
                counts["priced"] = len(known)
            if known:
                if len(known) == len(rows):
                    add_choice(_sum_numbers(known, "trials cost"), "known", "sum(trials[].billed_usd/cost_usd)")
                else:
                    add_choice(
                        _sum_numbers(known, "trials cost"), "partial",
                        "partial sum(trials[].billed_usd/cost_usd)",
                        [f"{len(rows) - len(known)} trial rows have no usable cost"],
                    )
                reconcile(choices[-1], len(rows))
            elif len(known) < len(rows):
                notes.append(f"{len(rows)} trial rows have no usable cost (unpriced or missing telemetry)")

        if trials is None:
            pos, neg = _num(summary.get("positive_n")), _num(summary.get("negative_n"))
            canary, heldout = summary.get("canary"), summary.get("heldout")
            if pos is not None and neg is not None:
                trials = int(pos + neg)
            elif isinstance(canary, dict) and isinstance(heldout, dict):
                ca, he = _num(canary.get("attempted")), _num(heldout.get("attempted"))
                if ca is not None and he is not None:
                    trials = int(ca + he)
            elif rows:
                trials = len(rows)

        leaves = _arm_leaves(summary.get("arms"))
        if leaves:
            values: list[float | None] = []
            used_key: str | None = None
            leaf_attempts: list[int | None] = []
            leaf_valid: list[int | None] = []
            for leaf in leaves:
                value = next((_num(leaf.get(key)) for key in _COST_KEYS if _num(leaf.get(key)) is not None), None)
                if value is not None and used_key is None:
                    used_key = next(key for key in _COST_KEYS if _num(leaf.get(key)) is not None)
                values.append(value)
                leaf_attempts.append(_arm_attempts(leaf))
                leaf_valid.append(_arm_valid(leaf))
            known = [value for value in values if value is not None]
            scope = (
                int(sum(leaf_attempts))
                if leaf_attempts and all(count is not None for count in leaf_attempts)
                else None
            )
            valid_scope = (
                int(sum(leaf_valid))
                if leaf_valid and all(count is not None for count in leaf_valid)
                else None
            )
            if counts["attempted"] is None and scope is not None:
                counts["attempted"] = scope
            if counts["valid"] is None and valid_scope is not None:
                counts["valid"] = valid_scope
            priced_attempts = None
            if scope is not None and all(attempt is not None for attempt in leaf_attempts):
                priced_attempts = sum(
                    int(attempt) for leaf, attempt, value in zip(leaves, leaf_attempts, values)
                    if attempt is not None and value is not None and _row_pricing_complete(leaf)
                )
                counts["priced"] = priced_attempts
            if values and len(known) == len(values):
                add_choice(_sum_numbers(known, "arms cost"), "known", f"sum(arms[].{used_key})")
                reconcile(choices[-1], scope)
            elif known:
                add_choice(
                    _sum_numbers(known, "arms cost"), "partial", f"partial sum(arms[].{used_key})",
                    [f"{len(values) - len(known)} arms have no total cost"],
                )
            else:
                derived: list[float] = []
                for leaf in leaves:
                    avg, count = _num(leaf.get("avg_cost_usd")), _num(leaf.get("scored"))
                    if avg is None or count is None:
                        derived = []
                        break
                    derived.append(avg * count)
                if derived:
                    add_choice(_sum_numbers(derived, "derived arms cost"), "partial",
                               "derived: sum(arms[].avg_cost_usd x scored)", [
                                   "derived from scored-only per-arm averages; all-attempt total is not recorded"
                               ])
            if trials is None and scope is not None:
                trials = scope
            elif trials is None and valid_scope is not None:
                trials = valid_scope
            if any(leaf.get("unpriced_models") or leaf.get("telemetry_ok") is False for leaf in leaves):
                summary_flags.append("one or more arms report unpriced models or missing telemetry")

        if trials is None:
            stage_counts: list[float | None] = []
            for key in ("light", "v2", "v3", "v4"):
                stage = summary.get(key)
                if isinstance(stage, dict):
                    stage_counts.append(_num(stage.get("slots")))
            if stage_counts and all(value is not None for value in stage_counts):
                trials = int(sum(stage_counts))
                notes.append("trials counted from recorded stage slots, which include invalid/timeout slots")

        integrity_errors = summary.get("integrity_errors")
        if isinstance(integrity_errors, list) and any(
            isinstance(item, str) and ("Unpriced model" in item or "Missing telemetry" in item)
            for item in integrity_errors
        ):
            summary_flags.append("integrity_errors report unpriced models or missing telemetry")
        unpriced = summary.get("unpriced_trigger_attempts")
        if isinstance(unpriced, list) and unpriced:
            summary_flags.append(f"{len(unpriced)} trigger attempt(s) are explicitly unpriced")
        if isinstance(summary.get("cost_basis"), str):
            notes.append(str(summary["cost_basis"]))
        if not choices and _num(summary.get("all_attempts_cost_per_pass_usd")) is not None:
            notes.append("cost per pass is recorded, but no total inference cost is recorded")

    for choice in choices:
        for flag in summary_flags:
            degrade(choice, flag)
    if summary_flags and not choices:
        notes.extend(summary_flags)
    complete = [choice for choice in choices if choice["status"] == "known"]
    chosen = complete[0] if complete else (choices[0] if choices else None)
    if chosen is not None:
        notes.extend(chosen["notes"])
        result.update({
            "status": chosen["status"], "estimated_usd": chosen["estimated_usd"],
            "basis": chosen["basis"],
        })
    result["trials"] = trials
    result["notes"] = notes
    result["counts"] = counts
    return result

def _savings(summary: Any) -> dict[str, Any]:
    if isinstance(summary, dict):
        for key in ("estimated_savings_usd", "savings_usd", "estimated_savings"):
            if key in summary:
                value = _num(summary[key])
                return {
                    "status": "known" if value is not None else "unknown",
                    "usd": float(value) if value is not None else None,
                    "basis": f"summary.{key}",
                    "reason": None if value is not None else "summary records the savings field as unknown or non-numeric",
                }
    return {"status": "unknown", "usd": None, "basis": None, "reason": _SAVINGS_REASON}


_DIRECT_SIGNAL_FIELDS = {
    "qualified", "compact_qualifies", "goals_met", "improvement_threshold_met",
    "integrity_ok", "integrity_errors", "grand_total_infra_errors",
    "infra_errors", "infra",
}
_CONTAINER_KEYS = {
    "arms", "track1_by_arm", "track2_by_arm", "overall_by_arm",
    "by_task_arm", "summary", "v4",
}
_SKIP_WALK_KEYS = {"trials", "track1_trials", "track2_trials", "pass2_retry_handoff_trials", "cases"}


def _walk_failure_fields(value: Any, path: str, items: list[dict[str, Any]]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else key
            if key == "dataset_polluted" and child is True:
                items.append({"kind": "summary_signal", "signal": "dataset_polluted", "field": child_path})
            elif key == "coverage_failed" and child is True:
                items.append({"kind": "summary_signal", "signal": "coverage_failed", "field": child_path})
            elif key in {"infra_errors", "infra"} and path:
                infra = _num(child)
                if infra is not None and infra > 0:
                    items.append({
                        "kind": "summary_signal", "signal": "infrastructure_errors",
                        "field": child_path, "count": int(infra),
                    })
            if isinstance(child, (dict, list)) and key not in _SKIP_WALK_KEYS:
                _walk_failure_fields(child, child_path, items)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            if isinstance(child, (dict, list)):
                _walk_failure_fields(child, f"{path}[{index}]", items)


def _encoded_summary_covered(summary: Any) -> bool:
    if isinstance(summary, list):
        return bool(summary) and all(isinstance(row, dict) for row in summary) and any(
            "passed" in row or "outcome" in row for row in summary
        )
    if not isinstance(summary, dict):
        return False
    if _DIRECT_SIGNAL_FIELDS & set(summary):
        return True
    for key in _CONTAINER_KEYS:
        value = summary.get(key)
        if isinstance(value, dict) and (
            key == "v4" or (
                key != "v4" and any(isinstance(child, dict) for child in value.values())
            )
        ):
            return True
        if isinstance(value, list) and any(isinstance(child, dict) for child in value):
            return True
    return False


def _regressions(summary: Any, has_summary: bool, linked: list[dict[str, Any]]) -> dict[str, Any]:
    items: list[dict[str, Any]] = [
        {
            "kind": "qualification_state", "id": d["id"], "record_kind": d["kind"],
            "state": d["state"], "date": d["decided_at"], "source": "manifests/skill-decisions.json",
        }
        for d in linked if d["state"] in _NEGATIVE_DECISIONS
    ]
    summary_known = False
    if has_summary:
        summary_known = _encoded_summary_covered(summary)
        if isinstance(summary, dict):
            for field in ("qualified", "compact_qualifies"):
                if summary.get(field) is False:
                    items.append({
                        "kind": "summary_signal", "signal": "qualification_gate_failed",
                        "field": field,
                    })
            if summary.get("goals_met") is False:
                items.append({"kind": "summary_signal", "signal": "goals_not_met"})
            if summary.get("improvement_threshold_met") is False:
                items.append({
                    "kind": "summary_signal", "signal": "improvement_threshold_not_met",
                })
            if summary.get("integrity_ok") is False or (
                isinstance(summary.get("integrity_errors"), list) and summary["integrity_errors"]
            ):
                items.append({"kind": "summary_signal", "signal": "integrity_failure"})
            for field in ("grand_total_infra_errors", "infra_errors", "infra"):
                value = _num(summary.get(field))
                if value is not None and value > 0:
                    items.append({
                        "kind": "summary_signal", "signal": "infrastructure_errors",
                        "field": field, "count": int(value),
                    })
                    break
            _walk_failure_fields(
                {key: value for key, value in summary.items() if key in _CONTAINER_KEYS},
                "", items,
            )
        elif isinstance(summary, list):
            failed_rows = sum(
                1 for row in summary
                if isinstance(row, dict) and (
                    row.get("passed") is False or row.get("outcome") in {"fail", "infra", "infra_error"}
                )
            )
            if failed_rows:
                items.append({
                    "kind": "summary_signal", "signal": "failed_rows",
                    "field": "[*]", "count": failed_rows,
                })
    unique = {json.dumps(item, sort_keys=True): item for item in items}
    ordered = sorted(unique.values(), key=lambda item: json.dumps(item, sort_keys=True))
    if has_summary and not summary_known:
        status = "partial" if ordered else "unknown"
        count = len(ordered) if ordered else None
    elif has_summary or linked:
        status = "known"
        count = len(ordered)
    else:
        status = "unknown"
        count = None
    return {
        "status": status, "count": count, "items": ordered,
        "basis": "structured negative qualification states and decoded summary failure flags, not a count of unique defects",
    }

def _recorded_at(summary: Any) -> dict[str, Any]:
    if isinstance(summary, dict):
        for key in ("timestamp_utc", "timestamp"):
            day = _date(summary.get(key))
            if day:
                return {"status": "known", "date": day, "source": f"summary.{key}"}
    return {"status": "unknown", "date": None, "source": None}


def _parse_git_time(value: str) -> datetime.datetime:
    parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=datetime.timezone.utc)


def _git_history(snapshot: _Snapshot) -> dict[str, Any]:
    if _git_text(snapshot.root, ["rev-parse", "--is-shallow-repository"]) == "true":
        return {"status": "incomplete", "commits": [], "reason": "shallow repository history is incomplete"}
    partial = _git_optional(snapshot.root, ["config", "--local", "--get", "extensions.partialClone"])
    promisor = _git_optional(snapshot.root, ["config", "--local", "--get-regexp", r"^remote\..*\.promisor$"])
    if partial or promisor:
        return {"status": "incomplete", "commits": [], "reason": "partial clone history is incomplete"}
    raw = _git_bytes(
        snapshot.root,
        [
            "log", snapshot.commit, "--first-parent", "--diff-merges=first-parent",
            "-z", "--format=%x01%H%x1f%cI", "--name-only",
        ],
    )
    commits: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for token in raw.split(b"\0"):
        if not token:
            continue
        if token.startswith(b"\x01"):
            try:
                header = token[1:].decode("utf-8", "strict")
            except UnicodeDecodeError as exc:
                raise ValueError("could not decode git log record header") from exc
            if "\x1f" not in header:
                raise ValueError("could not parse git log header")
            commit_hash, committed_at = header.split("\x1f", 1)
            try:
                committed_dt = _parse_git_time(committed_at)
            except ValueError as exc:
                raise ValueError(f"could not parse git commit timestamp: {committed_at!r}") from exc
            current = {
                "hash": commit_hash, "committed_at": committed_at,
                "committed_dt": committed_dt, "date": committed_dt.date().isoformat(),
                "paths": [],
            }
            commits.append(current)
            continue
        if current is None:
            raise ValueError("could not parse git log path output")
        path_token = token[1:] if token.startswith(b"\n") else token
        try:
            current["paths"].append(path_token.decode("utf-8", "strict"))
        except UnicodeDecodeError as exc:
            raise ValueError("could not decode git log path") from exc
    return {"status": "complete", "commits": commits, "reason": None}


def _changes(
    history: dict[str, Any], report_ids: list[str], runners: list[str],
) -> dict[str, Any]:
    empty = {
        "status": "unknown", "commits_touching_evidence": None, "post_publication_commits": None,
        "first_change_date": None, "last_change_date": None,
        "first_report_change_date": None, "last_report_change_date": None,
        "basis": (
            f"git history incomplete: {history['reason']}"
            if history["status"] != "complete"
            else "git history unavailable; no change proxy recorded"
        ),
    }
    if history["status"] != "complete":
        return empty
    report_files = {
        f"benchmarks/reports/{report_id}/{name}"
        for report_id in report_ids for name in ("report.md", "summary.json")
    }
    runners_set = {path for path in runners if _safe_rel_path(path)}
    report_commits = [
        commit for commit in history["commits"]
        if any(path in report_files for path in commit["paths"])
    ]
    touched = [
        commit for commit in history["commits"]
        if any(path in report_files for path in commit["paths"])
        or any(path in runners_set for path in commit["paths"])
    ]
    if not touched:
        return {**empty, "basis": "no git history matched the evidence paths"}
    dates = sorted(commit["date"] for commit in touched if commit["date"])
    report_dates = sorted(commit["date"] for commit in report_commits if commit["date"])
    first_report_at = min((commit["committed_dt"] for commit in report_commits), default=None)
    post = (
        sum(1 for commit in touched if commit["committed_dt"] > first_report_at)
        if first_report_at is not None else None
    )
    return {
        "status": "known", "commits_touching_evidence": len(touched), "post_publication_commits": post,
        "first_change_date": dates[0] if dates else None,
        "last_change_date": dates[-1] if dates else None,
        "first_report_change_date": report_dates[0] if report_dates else None,
        "last_report_change_date": report_dates[-1] if report_dates else None,
        "basis": "git commits touching committed report files and validated archived setup paths; proxy only",
    }


def _last_decision(linked: list[dict[str, Any]], notes: dict[str, Any] | None) -> dict[str, Any]:
    text = notes.get("text") if isinstance(notes, dict) else None
    if linked:
        latest_date = max(item["decided_at"] for item in linked)
        latest = [item for item in linked if item["decided_at"] == latest_date]
        return {
            "status": "known", "date": latest_date, "source": "manifests/skill-decisions.json",
            "states": sorted({item["state"] for item in latest}),
            "ids": sorted(item["id"] for item in latest), "text": text,
        }
    if text:
        return {
            "status": "text_only", "date": None, "source": notes.get("source"),
            "states": [], "ids": [], "text": text,
        }
    return {"status": "unknown", "date": None, "source": None, "states": [], "ids": [], "text": None}


def _disposition(
    states: set[str], has_decision: bool, *,
    explicit_suite_freeze: bool = False, freeze_source: str | None = None,
) -> dict[str, Any]:
    if explicit_suite_freeze:
        suffix = f" ({freeze_source})" if freeze_source else ""
        return {
            "action": "freeze_evidence", "advisory": True,
            "basis": [f"explicit suite-level evidence: suite_disposition=freeze{suffix}"],
        }
    active, bounded, retired = sorted(states & _ACTIVE), sorted(states & _BOUNDED), sorted(states & _RETIRED)
    if active:
        return {
            "action": "keep_evidence", "advisory": True,
            "basis": [f"qualified qualification state: {', '.join(active)}"],
        }
    if bounded:
        return {
            "action": "reassess_bounded", "advisory": True,
            "basis": [f"bounded qualification state: {', '.join(bounded)}"],
        }
    if retired:
        return {
            "action": "assess_suite", "advisory": True,
            "basis": [
                "capability rejection/retirement alone does not establish suite retirement; "
                "recommend explicit suite-level assessment"
            ],
        }
    if has_decision:
        return {
            "action": "keep_evidence", "advisory": True,
            "basis": ["a recorded Field Notes decision retains this evidence; recommendation is advisory"],
        }
    return {
        "action": "needs_decision_link", "advisory": True,
        "basis": ["no qualification or Field Notes decision links this report"],
    }


def _aggregate_inference(entries: list[dict[str, Any]], ids: list[str]) -> dict[str, Any]:
    known, partial, unknown, missing_trials, with_trials = [], [], [], [], []
    known_total, partial_total, any_known, any_partial, trials = 0.0, 0.0, False, False, 0
    for report_id, entry in zip(ids, entries):
        inf = entry["inference"]
        (known if inf["status"] == "known" else partial if inf["status"] == "partial" else unknown).append(report_id)
        if inf["estimated_usd"] is not None:
            if inf["status"] == "known":
                known_total = _sum_numbers([known_total, inf["estimated_usd"]], "known family inference")
                any_known = True
            elif inf["status"] == "partial":
                partial_total = _sum_numbers([partial_total, inf["estimated_usd"]], "partial family inference")
                any_partial = True
        if inf["trials"] is not None:
            trials += inf["trials"]
            with_trials.append(report_id)
        else:
            missing_trials.append(report_id)
    status = "known" if known and not partial and not unknown else "partial" if known or partial else "unknown"
    counts = {
        key: sum(entry["inference"]["counts"][key] for entry in entries)
        if entries and all(entry["inference"]["counts"].get(key) is not None for entry in entries)
        else None
        for key in ("declared", "attempted", "valid", "priced")
    }
    return {
        "status": status, "known_estimated_usd": known_total if any_known else None,
        "partial_recorded_usd": partial_total if any_partial else None,
        "counts": counts,
        "trials": trials if with_trials else None, "known_reports": known, "partial_reports": partial,
        "unknown_reports": unknown, "reports_without_trials": missing_trials,
        "reports_with_trials": with_trials,
        "basis": "sum of committed report inference totals where machine-readable; token-priced estimates are not invoices",
    }


def _report_entry(
    snapshot: _Snapshot, report_id: str, summary: Any, has_summary: bool,
    field_notes: dict[str, Any], linked: list[dict[str, Any]], history: dict[str, Any],
) -> dict[str, Any]:
    report_path = f"benchmarks/reports/{report_id}/report.md"
    summary_path = f"benchmarks/reports/{report_id}/summary.json"
    family_id = field_notes.get("family") or report_id
    recorded_at = _recorded_at(summary)
    setup = field_notes.get("setup")
    runner_path: str | None = None
    if isinstance(setup, dict) and isinstance(setup.get("path"), str):
        runner_path = setup["path"]
    elif isinstance(summary, dict) and _num(summary.get("positive_n")) is not None:
        runner_path = "benchmarks/scripts/run_trigger_eval.py"
    elif isinstance(summary, dict) and isinstance(summary.get("trials"), list) and any(
        isinstance(row, dict) and "trial_name" in row for row in summary["trials"]
    ):
        runner_path = "benchmarks/scripts/run_bench.py"
    changes = _changes(history, [report_id], [runner_path] if runner_path else [])
    if recorded_at["status"] == "unknown" and changes["first_report_change_date"]:
        recorded_at = {
            "status": "known", "date": changes["first_report_change_date"],
            "source": "git.first_report_change_date",
        }
    states = {item["state"] for item in linked}
    notes = (
        {
            "text": field_notes.get("text"), "detail": field_notes.get("detail"),
            "source": field_notes.get("source"), "published": field_notes.get("published"),
            "scope": field_notes.get("scope"),
        }
        if field_notes.get("text") else None
    )
    suite_disposition = field_notes.get("suite_disposition")
    suite_source = field_notes.get("suite_disposition_source")
    suite_evidence = (
        {"value": suite_disposition, "source": suite_source}
        if isinstance(suite_disposition, str) else None
    )
    return {
        "id": report_id,
        "family": family_id,
        "paths": {
            "report": report_path if snapshot.is_regular(report_path) else None,
            "summary": summary_path if has_summary else None,
        },
        "recorded_at": recorded_at,
        "runner": {
            "status": "known" if runner_path else "unknown", "path": runner_path,
            "source": setup.get("source") if isinstance(setup, dict) else (
                "derived from summary shape" if runner_path else None
            ),
        },
        "development_upkeep": {
            "active_agent_effort": {"status": "unknown", "minutes": None, "reason": _EFFORT_REASON},
            "recorded_changes": changes,
        },
        "inference": _inference(summary, has_summary),
        "decision": {
            "qualification_decisions": linked, "field_notes": notes,
            "suite_disposition": suite_evidence,
        },
        "last_decision_informed": _last_decision(linked, notes),
        "regressions_caught": _regressions(summary, has_summary, linked),
        "estimated_savings": _savings(summary),
        "disposition": _disposition(
            states, bool(field_notes.get("text")) or bool(suite_disposition),
            explicit_suite_freeze=suite_disposition == "freeze",
            freeze_source=suite_source,
        ),
    }


def _family_entry(
    family: dict[str, Any], members: list[dict[str, Any]], history: dict[str, Any],
    extra_linked: list[dict[str, Any]],
) -> dict[str, Any]:
    linked_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in [*extra_linked, *[
        decision for member in members for decision in member["decision"]["qualification_decisions"]
    ]]:
        linked_map[(item["kind"], item["id"], item["state"])] = item
    linked = sorted(linked_map.values(), key=lambda i: (i["decided_at"], i["kind"], i["id"], i["state"]))
    states = {item["state"] for item in linked}
    notes = family.get("decision")
    ids = [member["id"] for member in members]
    runner_paths = [member["runner"]["path"] for member in members if member["runner"]["path"]]
    changes = _changes(history, ids, runner_paths)
    dates = [member["recorded_at"]["date"] for member in members if member["recorded_at"]["date"]]
    frequency_status = "known" if len(dates) == len(members) else "partial" if dates else "unknown"
    reg_items: dict[str, dict[str, Any]] = {}
    regression_unknown = False
    regression_partial = False
    for member in members:
        reg = member["regressions_caught"]
        if reg["status"] == "unknown":
            regression_unknown = True
        elif reg["status"] == "partial":
            regression_partial = True
        for item in reg["items"]:
            entry = reg_items.setdefault(json.dumps(item, sort_keys=True), {**item, "reports": []})
            if member["id"] not in entry["reports"]:
                entry["reports"].append(member["id"])
    for record in linked:
        if record["state"] not in _NEGATIVE_DECISIONS:
            continue
        item = {
            "kind": "qualification_state", "id": record["id"],
            "record_kind": record["kind"], "state": record["state"],
            "date": record["decided_at"], "source": "manifests/skill-decisions.json",
        }
        key = json.dumps(item, sort_keys=True)
        if key not in reg_items:
            reg_items[key] = {**item, "scope": "family"}
    reg_list = sorted(reg_items.values(), key=lambda item: json.dumps(item, sort_keys=True))
    if regression_unknown and not reg_list:
        reg_status = "unknown"
    elif regression_unknown or regression_partial:
        reg_status = "partial"
    else:
        reg_status = "known"
    dated_costs = [
        member for member in members
        if member["recorded_at"]["date"] and member["inference"]["estimated_usd"] is not None
    ]
    latest_cost = None
    if dated_costs:
        latest_member = max(dated_costs, key=lambda member: (member["recorded_at"]["date"], member["id"]))
        latest_cost = {
            "report": latest_member["id"], "usd": latest_member["inference"]["estimated_usd"],
            "status": latest_member["inference"]["status"],
        }
    savings_known = [m for m in members if m["estimated_savings"]["status"] == "known"]
    savings_status = "unknown" if not savings_known else "known" if len(savings_known) == len(members) else "partial"
    suite_disposition = notes.get("suite_disposition") if isinstance(notes, dict) else None
    suite_source = notes.get("suite_disposition_source") if isinstance(notes, dict) else None
    suite_evidence = (
        {"value": suite_disposition, "source": suite_source}
        if isinstance(suite_disposition, str) else None
    )
    return {
        "id": family["id"],
        "title": family.get("title"),
        "topic": family.get("topic"),
        "order": family.get("order"),
        "decision": notes,
        "suite_disposition": suite_evidence,
        "runs": ids,
        "frequency": {
            "status": frequency_status, "recorded_runs": len(members),
            "first_recorded_at": min(dates) if dates else None,
            "last_recorded_at": max(dates) if dates else None,
            "basis": "committed report directories grouped by the Field Notes question; timestamps from summaries or git",
        },
        "development_upkeep": {
            "active_agent_effort": {"status": "unknown", "minutes": None, "reason": _EFFORT_REASON},
            "recorded_changes": changes,
        },
        "inference": _aggregate_inference(members, ids),
        "decisions": {
            "qualification_states": sorted(states),
            "qualification_ids": sorted({item["id"] for item in linked}),
            "field_notes_decision_recorded": bool(isinstance(notes, dict) and notes.get("text")),
        },
        "last_decision_informed": _last_decision(linked, notes),
        "regressions_caught": {
            "status": reg_status, "count": len(reg_list) if reg_status != "unknown" else None,
            "items": reg_list,
            "basis": "union of structured negative qualification states and decoded summary failure flags across runs",
        },
        "estimated_savings": {
            "status": savings_status,
            "usd": _sum_numbers(
                [m["estimated_savings"]["usd"] for m in savings_known], "family estimated savings"
            ) if savings_known else None,
            "known_reports": [m["id"] for m in savings_known],
            "unknown_reports": [m["id"] for m in members if m["estimated_savings"]["status"] != "known"],
            "latest_recorded_run_cost": latest_cost,
            "reason": _SAVINGS_REASON if savings_status != "known" else None,
        },
        "disposition": _disposition(
            states, bool(isinstance(notes, dict) and (notes.get("text") or suite_disposition)),
            explicit_suite_freeze=suite_disposition == "freeze",
            freeze_source=suite_source,
        ),
    }


def build_benchmark_upkeep_report(root: Path | None = None, *, rev: str = "HEAD") -> dict[str, Any]:
    """Derive a deterministic upkeep report from one committed Git revision."""
    repo_root = root or Path(__file__).resolve().parents[2]
    snapshot = _Snapshot(repo_root, rev)
    report_ids = _report_ids(snapshot)
    report_decisions, families, family_refs = _load_decisions(snapshot, report_ids)
    report_links, family_links = _qualification_links(snapshot, report_ids, families, family_refs)
    history = _git_history(snapshot)
    reports = []
    by_id: dict[str, dict[str, Any]] = {}
    for report_id in report_ids:
        summary_path = f"benchmarks/reports/{report_id}/summary.json"
        has_summary = snapshot.is_regular(summary_path)
        if snapshot.has_path(summary_path) and not has_summary:
            snapshot.require_regular(summary_path, "report summary")
        summary = snapshot.read_json(summary_path, "report summary") if has_summary else None
        if has_summary:
            _validate_summary(summary, report_id)
        entry = _report_entry(
            snapshot, report_id, summary, has_summary,
            report_decisions.get(report_id, {}), report_links.get(report_id, []), history,
        )
        reports.append(entry)
        by_id[report_id] = entry

    family_entries = []
    for family_id in sorted(families):
        family = families[family_id]
        members = [by_id[rid] for rid in family["runs"] if rid in by_id]
        if members:
            family_entries.append(_family_entry(
                family, members, history, family_links.get(family_id, []),
            ))

    report_dispositions = {name: sum(1 for e in reports if e["disposition"]["action"] == name) for name in DISPOSITIONS}
    family_dispositions = {name: sum(1 for e in family_entries if e["disposition"]["action"] == name) for name in DISPOSITIONS}
    known_cost = [
        e for e in reports
        if e["inference"]["status"] == "known" and e["inference"]["estimated_usd"] is not None
    ]
    partial_cost = [
        e for e in reports
        if e["inference"]["status"] == "partial" and e["inference"]["estimated_usd"] is not None
    ]
    unknown_cost = [
        e["id"] for e in reports
        if e["inference"]["status"] == "unknown" or e["inference"]["estimated_usd"] is None
    ]
    zeros = [e["id"] for e in known_cost if _is_zero(e["inference"]["estimated_usd"])]
    with_trials = [e for e in reports if e["inference"]["trials"] is not None]
    savings_known = [e for e in reports if e["estimated_savings"]["status"] == "known"]
    reg_unknown = [e["id"] for e in reports if e["regressions_caught"]["status"] == "unknown"]
    reg_partial = [e["id"] for e in reports if e["regressions_caught"]["status"] == "partial"]
    totals = {
        "reports": len(reports),
        "families": len(family_entries),
        "inference": {
            "reports_with_known_total": len(known_cost),
            "reports_with_partial_total": len(partial_cost),
            "reports_with_unknown_total": len(unknown_cost),
            "known_estimated_usd": _sum_numbers(
                [e["inference"]["estimated_usd"] for e in known_cost], "known inference"
            ) if known_cost else None,
            "partial_recorded_usd": _sum_numbers(
                [e["inference"]["estimated_usd"] for e in partial_cost], "partial inference"
            ) if partial_cost else None,
            "explicit_zero_cost_reports": zeros,
            "known_cost_reports": [e["id"] for e in known_cost],
            "partial_cost_reports": [e["id"] for e in partial_cost],
            "unknown_cost_reports": unknown_cost,
            "trials_where_recorded": sum(e["inference"]["trials"] for e in with_trials) if with_trials else None,
            "reports_with_trials": [e["id"] for e in with_trials],
            "reports_without_trials": [e["id"] for e in reports if e["inference"]["trials"] is None],
            "note": "recorded historical token-priced estimates or report-billed values, not provider invoices or a future forecast",
        },
        "frequency": {
            "recorded_runs": len(reports),
            "families_with_unknown_date": [e["id"] for e in family_entries if e["frequency"]["status"] == "unknown"],
        },
        "development_upkeep": {
            "active_agent_effort_recorded": False,
            "active_agent_effort_unknown_reason": _EFFORT_REASON,
            "git_history_status": history["status"],
            "git_history_reason": history["reason"],
            "families_with_git_change_proxy": sum(
                1 for e in family_entries if e["development_upkeep"]["recorded_changes"]["status"] == "known"
            ),
            "families_without_git_change_proxy": sum(
                1 for e in family_entries if e["development_upkeep"]["recorded_changes"]["status"] == "unknown"
            ),
        },
        "decisions": {
            "reports_with_qualification_links": sum(1 for e in reports if e["decision"]["qualification_decisions"]),
            "reports_with_field_notes_decision": sum(1 for e in reports if e["decision"]["field_notes"]),
            "reports_without_recorded_decision_link": sum(
                1 for e in reports if not e["decision"]["qualification_decisions"] and not e["decision"]["field_notes"]
            ),
        },
        "regressions_caught": {
            "status": "partial" if reg_unknown or reg_partial else "known",
            "structured_signal_items": sum(
                e["regressions_caught"]["count"] or 0
                for e in reports if e["regressions_caught"]["count"] is not None
            ),
            "reports_with_unknown_signals": reg_unknown,
            "reports_with_partial_signals": reg_partial,
        },
        "estimated_savings": {
            "known_reports": len(savings_known),
            "unknown_reports": len(reports) - len(savings_known),
            "recorded_usd": _sum_numbers(
                [e["estimated_savings"]["usd"] for e in savings_known], "estimated savings"
            ) if savings_known else None,
            "explicit_zero_savings_reports": [
                e["id"] for e in savings_known if _is_zero(e["estimated_savings"]["usd"])
            ],
        },
        "report_dispositions": report_dispositions,
        "family_dispositions": family_dispositions,
    }
    return {
        "schema_version": UPKEEP_SCHEMA_VERSION,
        "read_only": True,
        "scope": {
            "sources": [
                "committed benchmarks/reports at selected Git revision",
                "committed manifests/skill-decisions.json",
                "committed site/archive.toml and site/studies",
                "local Git history of selected revision (proxy only)",
            ],
            "revision": snapshot.commit,
            "revision_ref": snapshot.rev,
            "live_calls": "none",
            "manual_entry_required": False,
            "recommendations_advisory": True,
            "unknowns_are_null_not_zero": True,
        },
        "totals": totals,
        "families": family_entries,
        "reports": reports,
    }


def _fmt_usd(value: float | None) -> str:
    if value is None:
        return "unknown"
    if _is_zero(value):
        return "$0.0000"
    if abs(value) < 0.0001:
        return f"${value:.6f}"
    return f"${value:.4f}"


def _usd(family: dict[str, Any]) -> str:
    inference = family["inference"]
    known, partial = inference.get("known_estimated_usd"), inference.get("partial_recorded_usd")
    if known is None and partial is None:
        return "unknown"
    if known is None:
        base = f"{_fmt_usd(partial)} partial"
    elif partial is None:
        base = _fmt_usd(known)
    else:
        base = f"{_fmt_usd(known)} + {_fmt_usd(partial)} partial"
    if inference.get("status") == "partial":
        unknown_count = len(inference.get("unknown_reports", []))
        suffix: list[str] = []
        if partial is None and known is not None:
            suffix.append("partial")
        if unknown_count:
            suffix.append(f"{unknown_count} unknown report" + ("s" if unknown_count != 1 else ""))
        if not suffix and "partial" not in base:
            suffix.append("partial")
        if suffix:
            base += f" ({'; '.join(suffix)})"
    return base


def render_benchmark_upkeep_markdown(report: dict[str, Any]) -> str:
    totals, inference = report["totals"], report["totals"]["inference"]
    known_text = _fmt_usd(inference["known_estimated_usd"])
    partial_text = _fmt_usd(inference["partial_recorded_usd"])
    lines = [
        "# Benchmark upkeep summary",
        "",
        "Advisory read-only inventory derived from committed files and local Git history at one revision "
        f"(`{report['scope']['revision'][:12]}`). No live calls, filesystem evidence reads or manual ledger.",
        "",
        "## Totals",
        "",
        f"- Reports: {totals['reports']} across {totals['families']} Field Notes families.",
        f"- Recorded inference: {known_text} across {inference['reports_with_known_total']} complete reports; "
        f"{inference['reports_with_partial_total']} partial reports record {partial_text} subtotal; "
        f"{inference['reports_with_unknown_total']} reports are unknown; "
        f"{len(inference['explicit_zero_cost_reports'])} reports record an explicit zero.",
        f"- Active agent effort: unknown ({totals['development_upkeep']['active_agent_effort_unknown_reason']})",
        f"- Recorded git change proxy: {totals['development_upkeep']['families_with_git_change_proxy']} families; "
        f"{totals['development_upkeep']['families_without_git_change_proxy']} unknown; "
        f"history status: {totals['development_upkeep']['git_history_status']}.",
        f"- Decisions linked: {totals['decisions']['reports_with_qualification_links']} reports have qualification links; "
        f"{totals['decisions']['reports_without_recorded_decision_link']} have no structured decision link.",
        f"- Estimated savings: {totals['estimated_savings']['known_reports']} reports recorded; "
        f"{totals['estimated_savings']['unknown_reports']} unknown (not zero).",
        "- Family recommendations (advisory): " + ", ".join(
            f"{name}={count}" for name, count in totals["family_dispositions"].items()
        ),
        "",
        "## Families",
        "",
        "| Family | Recommendation | Runs | Recorded inference | Last decision | Regressions caught | Git change proxy | Estimated savings |",
        "| --- | --- | ---: | ---: | --- | --- | --- | --- |",
    ]
    for family in report["families"]:
        last = family["last_decision_informed"]
        last_text = (
            f"{last['date']} ({', '.join(last['states'])})" if last["status"] == "known"
            else "text only (date unknown)" if last["status"] == "text_only" else "unknown"
        )
        changes = family["development_upkeep"]["recorded_changes"]
        change_text = (
            f"{changes['commits_touching_evidence']} commits, {changes['post_publication_commits']} post-publication"
            if changes["status"] == "known" else "unknown"
        )
        savings = family["estimated_savings"]
        savings_text = _fmt_usd(savings["usd"]) + (
            " (partial)" if savings["status"] == "partial" else ""
        ) if savings["usd"] is not None else "unknown"
        regressions = family["regressions_caught"]
        if regressions["status"] == "unknown":
            regression_text = "unknown"
        elif regressions["status"] == "partial":
            count_text = str(regressions["count"]) if regressions["count"] is not None else "unknown"
            regression_text = f"{count_text} partial"
        else:
            regression_text = str(regressions["count"])
        lines.append(
            "| " + " | ".join([
                family["id"], family["disposition"]["action"], str(family["frequency"]["recorded_runs"]),
                _usd(family), last_text, regression_text, change_text, savings_text,
            ]) + " |"
        )
    lines.extend([
        "",
        "## Recommendation meanings (advisory)",
        "",
        "- `keep_evidence`: qualified or curated Field Notes evidence; keep as an evidence reference; not a spending authorization.",
        "- `reassess_bounded`: linked to an experimental or maintainer-exception decision; honor its reassessment conditions.",
        "- `assess_suite`: capability rejection/retirement alone does not establish suite retirement; assess the suite explicitly before changing rerun planning.",
        "- `freeze_evidence`: only when explicit suite-level evidence records `suite_disposition=freeze`; retain reports and runner evidence, and do not schedule further paid runs without new evidence.",
        "- `needs_decision_link`: no structured decision link; review before more benchmark spend.",
        "",
        "Unknown values are `null`/`unknown`, not zeros. Recorded inference totals are historical token-priced estimates or report-billed values, not provider invoices.",
        "",
    ])
    return "\n".join(lines)
