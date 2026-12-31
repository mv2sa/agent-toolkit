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
_VALID_OUTCOMES = {"pass", "fail", "timeout", "infra", "infra_error"}
_INVALID_OUTCOMES = {"infra", "infra_error"}
_ARM_COUNT_FIELDS = (
    "total_attempts", "total_trials", "scored", "valid_n", "n", "attempts",
    "infra_errors", "passes", "infra",
)
_ARM_MONEY_FIELDS = (
    "total_billed_usd", "total_combined_usd", "estimated_usd", "avg_cost_usd",
)
_ARM_LEAF_KEYS = set(_ARM_COUNT_FIELDS) | set(_ARM_MONEY_FIELDS) | {"passes", "pass_rate"}
_TRIAL_MONEY_FIELDS = (
    "billed_usd", "cost_usd", "estimated_usd", "author_billed_usd",
    "reviewer_billed_usd", "combined_billed_usd",
)
_ROUTE_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:#[A-Za-z0-9_.-]+)?$")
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


def _is_zero(value: float) -> bool:
    return not value


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _parse_iso_timestamp(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a valid ISO date or timestamp")
    raw = value.strip()
    iso = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        if "T" in iso or " " in iso:
            parsed = datetime.datetime.fromisoformat(iso)
            return parsed.date().isoformat()
        parsed_date = datetime.date.fromisoformat(iso)
        return parsed_date.isoformat()
    except ValueError as exc:
        raise ValueError(f"{label} must be a valid ISO date or timestamp") from exc


def _date_field(value: Any, label: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime.date):
        return value.isoformat()
    raise ValueError(f"{label} must be a date or string")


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
        decision = family.get("decision")
        if isinstance(decision, dict) and isinstance(decision.get("suite_disposition"), str):
            for run_id in family["runs"]:
                if run_id in reports:
                    reports[run_id]["suite_disposition"] = decision["suite_disposition"]
                    reports[run_id]["suite_disposition_source"] = decision.get("suite_disposition_source")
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
    from .qualifications import validate_qualification_manifest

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


def _validate_optional_money(value: Any, label: str) -> None:
    if value is None:
        return
    if _num(value) is None or _num(value) < 0:
        raise ValueError(f"{label} must be a non-negative number")


def _validate_pricing_flags(record: dict[str, Any], label: str) -> None:
    if "telemetry_ok" in record and not isinstance(record["telemetry_ok"], bool):
        raise ValueError(f"{label}.telemetry_ok must be a boolean")
    if "unpriced_models" in record:
        unpriced = record["unpriced_models"]
        if not isinstance(unpriced, list) or not all(isinstance(item, str) and item for item in unpriced):
            raise ValueError(f"{label}.unpriced_models must be an array of strings")


def _validate_arm_numeric_fields(arm: dict[str, Any], label: str) -> None:
    for key in _ARM_COUNT_FIELDS:
        if key in arm and _int(arm[key]) is None:
            raise ValueError(f"{label}.{key} must be a non-negative integer")
    for key in _ARM_MONEY_FIELDS:
        if key in arm:
            _validate_optional_money(arm[key], f"{label}.{key}")
    _validate_pricing_flags(arm, label)


def _validate_arm_object(value: dict[str, Any], label: str) -> None:
    if not value:
        return
    if any(key in value for key in _ARM_LEAF_KEYS):
        _validate_arm_numeric_fields(value, label)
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


def _validate_trial_rows(rows: Any, label: str) -> None:
    if not isinstance(rows, list):
        raise ValueError(f"{label} must be an array")
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"{label}[{index}] must be an object")
        row_label = f"{label}[{index}]"
        if "outcome" in row and not isinstance(row["outcome"], str):
            raise ValueError(f"{row_label}.outcome must be a string")
        if "trial_name" in row and not isinstance(row["trial_name"], str):
            raise ValueError(f"{row_label}.trial_name must be a string")
        if "arm" in row and not isinstance(row["arm"], str):
            raise ValueError(f"{row_label}.arm must be a string")
        if "attempts" in row and _int(row["attempts"]) is None:
            raise ValueError(f"{row_label}.attempts must be a non-negative integer")
        if "passed" in row and not isinstance(row["passed"], bool):
            raise ValueError(f"{row_label}.passed must be a boolean")
        _validate_pricing_flags(row, row_label)
        for key in _TRIAL_MONEY_FIELDS:
            if key in row:
                _validate_optional_money(row[key], f"{row_label}.{key}")


def _validate_summary(summary: Any, report_id: str) -> None:
    label = f"benchmarks/reports/{report_id}/summary.json"
    if isinstance(summary, list):
        if not summary:
            raise ValueError(f"{label} must not be an empty array")
        _validate_trial_rows(summary, label)
        return
    if not isinstance(summary, dict):
        raise ValueError(f"{label} must be an object or array of objects")
    _validate_nested_failure_fields(summary, label)
    for key in ("trials", "pass2_retry_handoff_trials", "track1_trials", "track2_trials"):
        if key in summary:
            _validate_trial_rows(summary[key], f"{label}.{key}")
    if "arms" in summary:
        _validate_arms(summary["arms"], f"{label}.arms")
    for key in ("track1_by_arm", "track2_by_arm", "overall_by_arm"):
        if key in summary:
            value = summary[key]
            if not isinstance(value, dict):
                raise ValueError(f"{label}.{key} must be an object")
            for name, arm in value.items():
                if not isinstance(arm, dict):
                    raise ValueError(f"{label}.{key}.{name} must be an object")
                _validate_arm_numeric_fields(arm, f"{label}.{key}.{name}")
    if "counts" in summary:
        counts = summary["counts"]
        if not isinstance(counts, dict):
            raise ValueError(f"{label}.counts must be an object")
        for key, value in counts.items():
            if not isinstance(key, str) or _int(value) is None:
                raise ValueError(f"{label}.counts.{key} must be a non-negative integer")
    for key in (
        "total_trials", "total_attempts", "scored", "positive_n", "negative_n",
        "infra_errors", "infra", "grand_total_infra_errors",
    ):
        if key in summary and _int(summary[key]) is None:
            raise ValueError(f"{label}.{key} must be a non-negative integer")
    for key in ("timestamp", "timestamp_utc"):
        if key in summary:
            _parse_iso_timestamp(summary[key], f"{label}.{key}")
    for key in (
        "integrity_ok", "qualified", "compact_qualifies", "goals_met",
        "improvement_threshold_met", "dataset_polluted", "coverage_failed",
    ):
        if key in summary and not isinstance(summary[key], bool):
            raise ValueError(f"{label}.{key} must be a boolean")
    if "integrity_errors" in summary:
        errors = summary["integrity_errors"]
        if not isinstance(errors, list) or not all(isinstance(item, str) for item in errors):
            raise ValueError(f"{label}.integrity_errors must be an array of strings")
    if "grand_total_billed_usd" in summary:
        _validate_optional_money(summary["grand_total_billed_usd"], f"{label}.grand_total_billed_usd")
    for key in ("estimated_savings_usd", "savings_usd", "estimated_savings"):
        if key in summary:
            _validate_optional_money(summary[key], f"{label}.{key}")
    if "unpriced_trigger_attempts" in summary:
        attempts = summary["unpriced_trigger_attempts"]
        if not isinstance(attempts, list):
            raise ValueError(f"{label}.unpriced_trigger_attempts must be an array")
        for index, attempt in enumerate(attempts):
            if not isinstance(attempt, dict):
                raise ValueError(f"{label}.unpriced_trigger_attempts[{index}] must be an object")
    for key in ("light", "v2", "v3", "v4"):
        if key in summary and isinstance(summary[key], dict) and "slots" in summary[key]:
            if _int(summary[key]["slots"]) is None:
                raise ValueError(f"{label}.{key}.slots must be a non-negative integer")
    for key in ("canary", "heldout"):
        if key in summary and isinstance(summary[key], dict) and "attempted" in summary[key]:
            if _int(summary[key]["attempted"]) is None:
                raise ValueError(f"{label}.{key}.attempted must be a non-negative integer")



def _arm_leaves(arms: Any) -> list[dict[str, Any]]:
    leaves: list[dict[str, Any]] = []
    if isinstance(arms, dict):
        if not arms or all(isinstance(value, str) for value in arms.values()):
            return []
        for value in arms.values():
            if not isinstance(value, dict):
                continue
            if not value:
                leaves.append({})
                continue
            if any(key in value for key in _ARM_LEAF_KEYS):
                leaves.append(value)
            else:
                nested = _arm_leaves(value)
                leaves.extend(nested if nested else [{}])
    elif isinstance(arms, list):
        if not all(isinstance(value, str) for value in arms):
            leaves.extend(value for value in arms if isinstance(value, dict))
    return leaves


def _arm_attempts(leaf: dict[str, Any]) -> int | None:
    for key in ("total_attempts", "total_trials", "attempts"):
        value = _int(leaf.get(key))
        if value is not None:
            return value
    infra = _int(leaf.get("infra_errors"))
    if infra is None:
        infra = _int(leaf.get("infra"))
    for key in ("n", "valid_n"):
        value = _int(leaf.get(key))
        if value is not None:
            return value + infra if infra is not None else value
    return None


def _arm_valid(leaf: dict[str, Any]) -> int | None:
    for key in ("scored", "valid_n", "n", "total_trials"):
        value = _int(leaf.get(key))
        if value is not None:
            return value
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


def _trial_rows_valid(rows: list[dict[str, Any]]) -> int | None:
    outcomes = [row.get("outcome") for row in rows]
    if not outcomes or not all(outcome in _VALID_OUTCOMES for outcome in outcomes):
        return None
    return sum(1 for outcome in outcomes if outcome not in _INVALID_OUTCOMES)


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

    if isinstance(summary, list):
        rows = summary
        values = [
            _trial_cost(row)
            for row in rows
        ]
        known = [value for value in values if value is not None]
        flagged = sum(1 for row in rows if not _row_pricing_complete(row))
        notes: list[str] = []
        if flagged:
            notes.append(f"{flagged} row(s) report unpriced models or missing telemetry")
        counts = result["counts"]
        counts["attempted"] = len(rows)
        counts["priced"] = len(known)
        counts["valid"] = _trial_rows_valid(rows)
        if rows and len(known) == len(rows):
            result.update({
                "status": "known",
                "estimated_usd": _sum_numbers(known, "rows cost"),
                "basis": "sum(rows[].billed_usd/cost_usd/estimated_usd)",
            })
        elif known:
            result.update({
                "status": "partial",
                "estimated_usd": _sum_numbers(known, "rows cost"),
                "basis": "partial sum(rows[].billed_usd/cost_usd/estimated_usd)",
            })
            notes.append(f"{len(rows) - len(known)} rows have no usable cost")
        result["trials"] = len(rows)
        result["notes"] = notes
        return result

    if not isinstance(summary, dict):
        return result

    notes = []
    summary_flags: list[str] = []
    choices: list[dict[str, Any]] = []

    def add_choice(
        amount: float, status: str, basis: str, *,
        scope: int | None = None, priced: int | None = None,
        valid: int | None = None, attempted: int | None = None,
        extra: list[str] | None = None,
    ) -> None:
        choices.append({
            "status": status, "estimated_usd": float(amount), "basis": basis,
            "notes": list(extra or []), "scope": scope, "priced": priced,
            "valid": valid, "attempted": attempted,
        })

    def degrade(choice: dict[str, Any], reason: str) -> None:
        choice["notes"].append(reason)
        if choice["status"] == "known":
            choice["status"] = "partial"

    summary_counts = summary.get("counts")
    declared: int | None = None
    if isinstance(summary_counts, dict):
        declared = sum(value for value in (_int(item) for item in summary_counts.values()) if value is not None)
    total_trials = _int(summary.get("total_trials"))
    if total_trials is not None:
        declared = total_trials
    else:
        total_attempts = _int(summary.get("total_attempts"))
        if total_attempts is not None:
            declared = total_attempts
    counts = result["counts"]
    counts["declared"] = declared

    rows: list[dict[str, Any]] = []
    for key in ("trials", "pass2_retry_handoff_trials"):
        if isinstance(summary.get(key), list):
            rows.extend(summary[key])
    rows_scope = len(rows) if rows else None
    rows_flagged = sum(1 for row in rows if not _row_pricing_complete(row))
    if rows_flagged:
        summary_flags.append(
            f"{rows_flagged} trial row(s) report unpriced models or missing telemetry"
        )
    row_costs = [_trial_cost(row) for row in rows]
    row_known = [value for value in row_costs if value is not None]
    if row_known:
        row_priced_count: int | None = len(row_known)
    elif rows and all(not _row_pricing_complete(row) for row in rows):
        row_priced_count = 0
    else:
        row_priced_count = None
    rows_valid: int | None = None
    if rows:
        rows_valid = _trial_rows_valid(rows)

    arms_leaves = _arm_leaves(summary.get("arms"))
    arm_attempts = [_arm_attempts(leaf) for leaf in arms_leaves]
    arm_scope = sum(arm_attempts) if arms_leaves and all(x is not None for x in arm_attempts) else None
    arm_valids = [_arm_valid(leaf) for leaf in arms_leaves]
    arm_valid_scope = sum(arm_valids) if arms_leaves and all(x is not None for x in arm_valids) else None
    arm_costs: list[float | None] = []
    used_arm_key: str | None = None
    for leaf in arms_leaves:
        value = None
        for key in _COST_KEYS:
            candidate = _num(leaf.get(key))
            if candidate is not None:
                value = candidate
                if used_arm_key is None:
                    used_arm_key = key
                break
        arm_costs.append(value)
    arm_known = [value for value in arm_costs if value is not None]
    arm_priced: int | None = None
    if (
        arms_leaves
        and arm_known
        and all(attempt is not None for attempt in arm_attempts)
    ):
        arm_priced = sum(
            attempt for leaf, attempt, value in zip(arms_leaves, arm_attempts, arm_costs)
            if attempt is not None and value is not None and _row_pricing_complete(leaf)
        )
    if any(
        leaf.get("unpriced_models") or leaf.get("telemetry_ok") is False
        for leaf in arms_leaves
    ):
        summary_flags.append("one or more arms report unpriced models or missing telemetry")

    track1 = summary.get("track1_by_arm")
    track2 = summary.get("track2_by_arm")
    has_tracks = isinstance(track1, dict) and isinstance(track2, dict)
    track1_scope: int | None = None
    track2_scope: int | None = None
    track_total_attempts: int | None = None
    track_valid_total: int | None = None
    t1_arms: list[dict[str, Any]] = []
    track1_trials_rows = (
        summary.get("track1_trials") if isinstance(summary.get("track1_trials"), list) else []
    )
    track1_flagged = sum(
        1 for row in track1_trials_rows if not _row_pricing_complete(row)
    )
    if track1_flagged:
        summary_flags.append(
            f"{track1_flagged} track 1 trial row(s) report unpriced models or missing telemetry"
        )
    track2_trials_rows = (
        summary.get("track2_trials") if isinstance(summary.get("track2_trials"), list) else []
    )
    track2_flagged = sum(
        1 for row in track2_trials_rows if not _row_pricing_complete(row)
    )
    if track2_flagged:
        summary_flags.append(
            f"{track2_flagged} track 2 trial row(s) report unpriced models or missing telemetry"
        )
    if has_tracks:
        t1_arm_items = [
            (name, arm) for name, arm in track1.items() if isinstance(arm, dict)
        ]
        t2_arm_items = [
            (name, arm) for name, arm in track2.items() if isinstance(arm, dict)
        ]
        t1_arms = [arm for _, arm in t1_arm_items]
        t2_arms = [arm for _, arm in t2_arm_items]
        t1_attempts = [_arm_attempts(arm) for arm in t1_arms]
        t2_attempts = [_arm_attempts(arm) for arm in t2_arms]
        track1_scope = (
            sum(t1_attempts) if t1_arms and all(x is not None for x in t1_attempts)
            else (0 if not t1_arms else None)
        )
        track2_scope = (
            sum(t2_attempts) if t2_arms and all(x is not None for x in t2_attempts)
            else (0 if not t2_arms else None)
        )
        if track1_scope is not None and track2_scope is not None:
            track_total_attempts = track1_scope + track2_scope
        t1_valids = [_arm_valid(arm) for arm in t1_arms]
        t2_valids = [_arm_valid(arm) for arm in t2_arms]
        if all(x is not None for x in t1_valids) and all(x is not None for x in t2_valids) and (t1_arms or t2_arms):
            track_valid_total = sum(x for x in [*t1_valids, *t2_valids] if x is not None)
        if any(
            arm.get("unpriced_models") or arm.get("telemetry_ok") is False
            for arm in [*t1_arms, *t2_arms]
        ):
            summary_flags.append("one or more track arms report unpriced models or missing telemetry")

    arm_totals_complete = bool(arms_leaves) and all(
        cost is not None and _row_pricing_complete(leaf)
        for leaf, cost in zip(arms_leaves, arm_costs)
    )
    if declared is not None:
        denominator, denom_label = declared, "declared attempts"
    elif arm_totals_complete:
        denominator, denom_label = arm_scope, "attempts"
    elif has_tracks:
        denominator, denom_label = track_total_attempts, "attempts"
    elif rows_scope is not None:
        denominator, denom_label = rows_scope, "attempts"
    elif arm_scope is not None:
        denominator, denom_label = arm_scope, "attempts"
    else:
        denominator, denom_label = None, "attempts"

    def reconcile(choice: dict[str, Any]) -> None:
        if denominator is None:
            return
        scope = choice.get("scope")
        if scope is None:
            choice["notes"].append(
                f"attempt coverage is unknown against {denominator} {denom_label}"
            )
            if choice["status"] == "known":
                choice["status"] = "partial"
        elif scope != denominator:
            choice["notes"].append(f"cost covers {scope} of {denominator} {denom_label}")
            if choice["status"] == "known":
                choice["status"] = "partial"

    track_priced_total: int | None = None
    observed_attempts = (
        arm_scope if arm_totals_complete else
        track_total_attempts if has_tracks and track_total_attempts is not None else
        rows_scope if rows_scope is not None else
        arm_scope
    )
    grand = _num(summary.get("grand_total_billed_usd"))
    if grand is not None:
        add_choice(
            grand, "known", "summary.grand_total_billed_usd",
            scope=denominator if denominator is not None else None,
            attempted=observed_attempts,
        )

    if has_tracks:
        t1_costs: list[float | None] = []
        t1_priced_covered = 0
        t1_attempt_unknown = False
        track1_flagged_by_arm: dict[str, int] = {}
        track1_unmatched_flagged = 0
        for row in track1_trials_rows:
            if _row_pricing_complete(row):
                continue
            arm_name = row.get("arm")
            if isinstance(arm_name, str) and arm_name in track1:
                row_attempts = _int(row.get("attempts"))
                track1_flagged_by_arm[arm_name] = (
                    track1_flagged_by_arm.get(arm_name, 0)
                    + (row_attempts if row_attempts is not None else 1)
                )
            else:
                track1_unmatched_flagged += 1
        for arm_name, arm in t1_arm_items:
            cost = _num(arm.get("total_billed_usd")) if _row_pricing_complete(arm) else None
            t1_costs.append(cost)
            if cost is not None:
                attempts = _arm_attempts(arm)
                if attempts is None:
                    t1_attempt_unknown = True
                else:
                    flagged_rows = track1_flagged_by_arm.get(arm_name, 0)
                    t1_priced_covered += max(attempts - flagged_rows, 0)
        t1_known = [cost for cost in t1_costs if cost is not None]
        t1_complete = (
            bool(t1_arms) and len(t1_known) == len(t1_arms)
            and track1_scope is not None
            and all(
                _row_pricing_complete(arm) and _num(arm.get("total_billed_usd")) is not None
                for arm in t1_arms
            )
            and track1_flagged == 0
        )
        if t1_attempt_unknown:
            t1_covered: int | None = None
        elif not t1_arms:
            t1_covered = 0
        elif track1_unmatched_flagged and t1_priced_covered:
            t1_covered = None
        else:
            t1_covered = t1_priced_covered if any(cost is not None for cost in t1_costs) else 0
        track2_flagged_arms = {
            name for name, arm in t2_arm_items if not _row_pricing_complete(arm)
        }
        track2_unmatched_priced_row = False
        author_values: list[float | None] = []
        for row in track2_trials_rows:
            value = _num(row.get("author_billed_usd")) if _row_pricing_complete(row) else None
            arm_name = row.get("arm")
            if value is not None and track2_flagged_arms:
                if not isinstance(arm_name, str) or arm_name not in track2:
                    track2_unmatched_priced_row = True
                    value = None
                elif arm_name in track2_flagged_arms:
                    value = None
            author_values.append(value)
        author_known = [value for value in author_values if value is not None]
        author_complete = (
            bool(track2_trials_rows)
            and track2_scope is not None
            and len(track2_trials_rows) == track2_scope
            and len(author_known) == len(track2_trials_rows)
        ) or (not track2_trials_rows and track2_scope == 0)
        t2_covered = (
            None if track2_unmatched_priced_row else
            len(author_known) if track2_scope is not None or author_known else 0
        )
        if (
            (t1_known or author_known)
            and t1_covered is not None
            and t2_covered is not None
        ):
            track_priced_total = min(t1_covered + t2_covered, track_total_attempts) if track_total_attempts is not None else t1_covered + t2_covered
        if t1_known or author_known:
            complete = t1_complete and author_complete
            if t1_known and author_known:
                amount = _sum_numbers([*t1_known, *author_known], "track1 + track2 author cost")
                basis = (
                    "sum(track1.total_billed_usd + track2_trials.author_billed_usd)"
                    if complete else
                    "partial sum(track1.total_billed_usd + track2_trials.author_billed_usd)"
                )
            elif t1_known:
                amount = _sum_numbers(t1_known, "track1.total_billed_usd")
                basis = "partial sum(track1.total_billed_usd)"
            else:
                amount = _sum_numbers(author_known, "track2.author_billed_usd")
                basis = "partial sum(track2_trials.author_billed_usd)"
            extra: list[str] = []
            if not track2_trials_rows and track2_scope != 0:
                extra.append(
                    "track 2 incremental author spend is unavailable; "
                    "track 2 combined cost excluded to avoid double counting"
                )
            elif not author_complete:
                missing_author = len(track2_trials_rows) - len(author_known)
                if missing_author:
                    extra.append(
                        f"{missing_author} track 2 trial row(s) lack usable author_billed_usd"
                    )
                if track2_scope is None:
                    extra.append("track 2 attempt coverage is unknown")
                elif len(track2_trials_rows) != track2_scope:
                    extra.append(
                        f"track 2 author costs cover {len(author_known)} of {track2_scope} attempts"
                    )
                extra.append("track 2 combined cost excluded to avoid double counting")
            if not t1_complete:
                priced_t1_arms = sum(1 for cost in t1_costs if cost is not None)
                if t1_arms:
                    extra.append(
                        f"track 1 total_billed_usd covers {priced_t1_arms} of {len(t1_arms)} arms"
                    )
                else:
                    extra.append("track 1 total_billed_usd is unavailable")
            if t1_covered is None:
                extra.append(
                    "track 1 priced attempt coverage is unknown because row pricing flags "
                    "cannot be matched to arm attempts"
                )
            if track2_unmatched_priced_row:
                extra.append(
                    "track 2 author priced coverage is unknown because priced rows lack a "
                    "matching arm while a track arm reports missing telemetry"
                )
            coverage = (
                t1_covered + t2_covered
                if t1_covered is not None and t2_covered is not None else None
            )
            add_choice(
                amount, "known" if complete else "partial", basis,
                scope=coverage, priced=coverage, attempted=track_total_attempts,
                valid=track_valid_total, extra=extra,
            )

    if rows and row_known:
        complete_rows = len(row_known) == len(rows)
        extra = (
            [] if complete_rows
            else [f"{len(rows) - len(row_known)} trial rows have no usable cost"]
        )
        add_choice(
            _sum_numbers(row_known, "trials cost"),
            "known" if complete_rows else "partial",
            "sum(trials[].billed_usd/cost_usd)"
            if complete_rows else "partial sum(trials[].billed_usd/cost_usd)",
            scope=rows_scope, priced=len(row_known), valid=rows_valid,
            attempted=rows_scope, extra=extra,
        )
    elif rows:
        notes.append(f"{len(rows)} trial rows have no usable cost (unpriced or missing telemetry)")

    if arms_leaves:
        if arm_costs and len(arm_known) == len(arm_costs):
            add_choice(
                _sum_numbers(arm_known, "arms cost"),
                "known",
                f"sum(arms[].{used_arm_key})",
                scope=arm_scope, priced=arm_priced, valid=arm_valid_scope,
                attempted=arm_scope,
            )
        elif arm_known:
            add_choice(
                _sum_numbers(arm_known, "arms cost"),
                "partial",
                f"partial sum(arms[].{used_arm_key})",
                scope=arm_scope, priced=arm_priced, valid=arm_valid_scope,
                attempted=arm_scope,
                extra=[f"{len(arm_costs) - len(arm_known)} arms have no total cost"],
            )
        else:
            derived: list[float] = []
            for leaf in arms_leaves:
                avg = _num(leaf.get("avg_cost_usd"))
                count = _int(leaf.get("scored"))
                if avg is None or count is None:
                    derived = []
                    break
                try:
                    value = avg * count
                except OverflowError as exc:
                    raise ValueError("derived arms cost product is not finite") from exc
                if not math.isfinite(value):
                    raise ValueError("derived arms cost product is not finite")
                derived.append(value)
            if derived:
                add_choice(
                    _sum_numbers(derived, "derived arms cost"),
                    "partial",
                    "derived: sum(arms[].avg_cost_usd x scored)",
                    attempted=arm_scope,
                    extra=[
                        "derived from scored-only per-arm averages; all-attempt total is not recorded"
                    ],
                )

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
        reconcile(choice)
    if summary_flags and not choices:
        notes.extend(summary_flags)

    complete = [choice for choice in choices if choice["status"] == "known"]
    if complete:
        chosen = complete[0]
    elif choices:
        chosen = max(
            choices,
            key=lambda choice: choice.get("scope") if choice.get("scope") is not None else -1,
        )
    else:
        chosen = None
    if chosen is not None:
        notes.extend(chosen["notes"])
        result.update({
            "status": chosen["status"], "estimated_usd": chosen["estimated_usd"],
            "basis": chosen["basis"],
        })

    if chosen is not None and chosen.get("attempted") is not None:
        attempted: int | None = chosen["attempted"]
    elif arm_scope is not None:
        attempted: int | None = arm_scope
    elif has_tracks and track_total_attempts is not None:
        attempted = track_total_attempts
    elif rows:
        attempted = len(rows)
    else:
        attempted = None
    counts["attempted"] = attempted

    if chosen is not None and chosen.get("valid") is not None:
        counts["valid"] = chosen["valid"]
    else:
        for value, scope in (
            (rows_valid, rows_scope),
            (arm_valid_scope, arm_scope),
            (track_valid_total, track_total_attempts),
        ):
            if value is not None and scope is not None and scope == attempted:
                counts["valid"] = value
                break
    if (
        counts["valid"] is not None
        and attempted is not None
        and counts["valid"] > attempted
    ):
        notes.append("valid count exceeds selected attempted evidence; validity is unknown")
        counts["valid"] = None

    priced: int | None = None
    if chosen is not None and chosen.get("priced") is not None:
        priced = chosen["priced"]
    else:
        grand_total_selected = (
            chosen is not None
            and chosen.get("basis") == "summary.grand_total_billed_usd"
        )
        if grand_total_selected:
            grand_scope = chosen.get("scope")
            for value, scope in (
                (arm_priced, arm_scope),
                (track_priced_total, track_total_attempts),
            ):
                if (
                    value is not None
                    and scope is not None
                    and scope == attempted
                    and scope == grand_scope
                ):
                    priced = value
                    break
            if (
                priced is None
                and row_priced_count is not None
                and rows_scope is not None
                and rows_scope == attempted
                and rows_scope == grand_scope
            ):
                priced = row_priced_count
        else:
            complete_row_pricing = rows and len(row_known) == len(rows)
            for value, scope in (
                (len(rows) if complete_row_pricing else None, rows_scope),
                (arm_priced, arm_scope),
                (track_priced_total, track_total_attempts),
            ):
                if value is not None and scope is not None and scope == attempted:
                    priced = value
                    break
    if priced is not None and attempted is not None:
        priced = min(priced, attempted)
    counts["priced"] = priced

    if declared is not None:
        trials: int | None = declared
    elif chosen is not None and chosen.get("attempted") is not None:
        trials = chosen["attempted"]
    elif has_tracks and track_total_attempts is not None:
        trials = track_total_attempts
    elif arm_scope is not None:
        trials = arm_scope
    else:
        pos, neg = _int(summary.get("positive_n")), _int(summary.get("negative_n"))
        if pos is not None and neg is not None:
            trials = pos + neg
        elif isinstance(summary.get("canary"), dict) and isinstance(summary.get("heldout"), dict):
            ca = _int(summary["canary"].get("attempted"))
            he = _int(summary["heldout"].get("attempted"))
            trials = ca + he if ca is not None and he is not None else None
        else:
            trials = None
        if trials is None and rows:
            trials = len(rows)
        if trials is None:
            stage_counts = []
            for key in ("light", "v2", "v3", "v4"):
                stage = summary.get(key)
                if isinstance(stage, dict):
                    stage_counts.append(_int(stage.get("slots")))
            if stage_counts and all(value is not None for value in stage_counts):
                trials = sum(value for value in stage_counts if value is not None)
                notes.append(
                    "trials counted from recorded stage slots, which include invalid/timeout slots"
                )
        if trials is None and arm_valid_scope is not None:
            trials = arm_valid_scope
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


_FAILURE_BOOL_FIELDS = (
    "qualified", "compact_qualifies", "goals_met", "improvement_threshold_met",
    "integrity_ok", "dataset_polluted", "coverage_failed",
)
_FAILURE_COUNT_FIELDS = ("grand_total_infra_errors", "infra_errors", "infra")
_CONTAINER_KEYS = {
    "arms", "track1_by_arm", "track2_by_arm", "overall_by_arm",
    "by_task_arm", "by_task_model_arm", "summary", "v4",
}
_ARM_CONTAINER_KEYS = {
    "arms", "track1_by_arm", "track2_by_arm", "overall_by_arm",
    "by_task_arm", "by_task_model_arm",
}
_SKIP_WALK_KEYS = {"trials", "track1_trials", "track2_trials", "pass2_retry_handoff_trials", "cases"}


def _validate_nested_failure_fields(value: Any, path: str) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if key in _FAILURE_BOOL_FIELDS and not isinstance(child, bool):
                raise ValueError(f"{child_path} must be a boolean")
            if key == "integrity_errors" and (
                not isinstance(child, list)
                or not all(isinstance(item, str) for item in child)
            ):
                raise ValueError(f"{child_path} must be an array of strings")
            if key in _FAILURE_COUNT_FIELDS and _int(child) is None:
                raise ValueError(f"{child_path} must be a non-negative integer")
            if (
                isinstance(child, (dict, list))
                and key not in _SKIP_WALK_KEYS
                and key != "integrity_errors"
            ):
                _validate_nested_failure_fields(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            if isinstance(child, (dict, list)):
                _validate_nested_failure_fields(child, f"{path}[{index}]")


def _walk_failure_fields(value: Any, path: str, items: list[dict[str, Any]]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else key
            if key in {"qualified", "compact_qualifies"} and child is False:
                items.append({
                    "kind": "summary_signal", "signal": "qualification_gate_failed",
                    "field": child_path,
                })
            elif key == "goals_met" and child is False:
                items.append({
                    "kind": "summary_signal", "signal": "goals_not_met", "field": child_path,
                })
            elif key == "improvement_threshold_met" and child is False:
                items.append({
                    "kind": "summary_signal",
                    "signal": "improvement_threshold_not_met", "field": child_path,
                })
            elif key == "integrity_ok" and child is False:
                items.append({
                    "kind": "summary_signal", "signal": "integrity_failure", "field": child_path,
                })
            elif key == "integrity_errors" and isinstance(child, list) and child:
                items.append({
                    "kind": "summary_signal", "signal": "integrity_failure", "field": child_path,
                })
            elif key == "dataset_polluted" and child is True:
                items.append({"kind": "summary_signal", "signal": "dataset_polluted", "field": child_path})
            elif key == "coverage_failed" and child is True:
                items.append({"kind": "summary_signal", "signal": "coverage_failed", "field": child_path})
            elif key in _FAILURE_COUNT_FIELDS:
                infra = _int(child)
                if infra is not None and infra > 0:
                    items.append({
                        "kind": "summary_signal", "signal": "infrastructure_errors",
                        "field": child_path, "count": infra,
                    })
            if isinstance(child, (dict, list)) and key not in _SKIP_WALK_KEYS:
                _walk_failure_fields(child, child_path, items)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            if isinstance(child, (dict, list)):
                _walk_failure_fields(child, f"{path}[{index}]", items)


def _has_inspected_failure_fields(record: dict[str, Any]) -> bool:
    for key in _FAILURE_BOOL_FIELDS:
        if key in record and isinstance(record[key], bool):
            return True
    if "integrity_errors" in record and isinstance(record["integrity_errors"], list):
        return True
    for key in _FAILURE_COUNT_FIELDS:
        if key in record and _int(record[key]) is not None:
            return True
    return False


def _failure_records(value: Any, *, record: bool = False) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        if not value:
            return [{}] if record else []
        if not record and all(isinstance(child, str) for child in value.values()):
            return []
        own_fields = any(
            key in _FAILURE_BOOL_FIELDS
            or key in _FAILURE_COUNT_FIELDS
            or key == "integrity_errors"
            for key in value
        )
        records: list[dict[str, Any]] = [value] if own_fields or (record and not any(
            isinstance(child, (dict, list)) and key not in _SKIP_WALK_KEYS
            for key, child in value.items()
        )) else []
        for key, child in value.items():
            if key in _SKIP_WALK_KEYS or not isinstance(child, (dict, list)):
                continue
            nested = _failure_records(child, record=True)
            if nested:
                records.extend(nested)
        if not records and record:
            records.append(value)
        return records
    if isinstance(value, list):
        if not record and all(isinstance(child, str) for child in value):
            return []
        records: list[dict[str, Any]] = []
        for child in value:
            nested = _failure_records(child, record=True)
            records.extend(nested)
        return records
    return []


def _arm_container_coverage(container: Any, *, record: bool = False) -> str:
    records = _failure_records(container, record=record)
    if not records:
        return "neutral"
    inspected = sum(1 for record in records if _has_inspected_failure_fields(record))
    if inspected == 0:
        return "uninspected"
    if inspected == len(records):
        return "known"
    return "partial"


def _decode_summary_regressions(summary: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    items: list[dict[str, Any]] = []
    direct_inspected = _has_inspected_failure_fields(summary)
    _walk_failure_fields(summary, "", items)

    states: list[str] = []
    if direct_inspected:
        states.append("known")
    for key in sorted(_CONTAINER_KEYS):
        if key not in summary:
            continue
        value = summary[key]
        state = _arm_container_coverage(value, record=key not in _ARM_CONTAINER_KEYS)
        if state != "neutral":
            states.append(state)
    if not states or not (
        "known" in states or "partial" in states
    ):
        coverage = "unknown"
    elif "partial" in states or "uninspected" in states:
        coverage = "partial"
    else:
        coverage = "known"
    return coverage, items


def _decode_list_regressions(summary: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    items: list[dict[str, Any]] = []
    recognized = 0
    failed = 0
    for row in summary:
        has_field = (
            isinstance(row.get("passed"), bool)
            or row.get("outcome") in _VALID_OUTCOMES
        )
        if has_field:
            recognized += 1
        if row.get("passed") is False or row.get("outcome") in {
            "fail", "timeout", "infra", "infra_error",
        }:
            failed += 1
    if failed:
        items.append({
            "kind": "summary_signal", "signal": "failed_rows",
            "field": "[*]", "count": failed,
        })
    if recognized == 0:
        coverage = "unknown"
    elif recognized == len(summary):
        coverage = "known"
    else:
        coverage = "partial"
    return coverage, items


def _regressions(summary: Any, has_summary: bool, linked: list[dict[str, Any]]) -> dict[str, Any]:
    items: list[dict[str, Any]] = [
        {
            "kind": "qualification_state", "id": d["id"], "record_kind": d["kind"],
            "state": d["state"], "date": d["decided_at"], "source": "manifests/skill-decisions.json",
        }
        for d in linked if d["state"] in _NEGATIVE_DECISIONS
    ]
    coverage = "unknown"
    if has_summary:
        if isinstance(summary, list):
            coverage, decoded = _decode_list_regressions(summary)
        elif isinstance(summary, dict):
            coverage, decoded = _decode_summary_regressions(summary)
        else:
            decoded = []
        items.extend(decoded)
    unique = {json.dumps(item, sort_keys=True): item for item in items}
    ordered = sorted(unique.values(), key=lambda item: json.dumps(item, sort_keys=True))
    if has_summary:
        if coverage == "known":
            status, count = "known", len(ordered)
        elif coverage == "partial":
            status, count = "partial", len(ordered)
        elif ordered:
            status, count = "partial", len(ordered)
        else:
            status, count = "unknown", None
    elif linked:
        status, count = "known", len(ordered)
    else:
        status, count = "unknown", None
    return {
        "status": status, "count": count, "items": ordered,
        "basis": "structured negative qualification states and decoded summary failure flags, not a count of unique defects",
    }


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
    known: list[str] = []
    partial: list[str] = []
    unknown: list[str] = []
    missing_trials: list[str] = []
    with_trials: list[str] = []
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


def _recorded_at(summary: Any) -> dict[str, Any]:
    if isinstance(summary, dict):
        for key in ("timestamp_utc", "timestamp"):
            if key in summary:
                day = _parse_iso_timestamp(summary[key], f"summary.{key}")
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


def _changes(history: dict[str, Any], report_ids: list[str], runners: list[str]) -> dict[str, Any]:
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
    elif isinstance(summary, dict) and _int(summary.get("positive_n")) is not None:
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
                "committed site/archive.toml and top-level site/studies/*.toml",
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
