"""Read-only benchmark upkeep inventory derived from committed Git evidence."""

from __future__ import annotations

import datetime
import json
import math
import os
import subprocess
import tomllib
from pathlib import Path
from typing import Any

UPKEEP_SCHEMA_VERSION = 1
_ARM_COUNT_FIELDS = (
    "total_attempts", "total_trials", "scored", "valid_n", "n", "attempts",
    "infra_errors", "passes", "infra",
)
_ARM_MONEY_FIELDS = (
    "total_billed_usd", "total_combined_usd", "estimated_usd", "avg_cost_usd",
)
_TRIAL_MONEY_FIELDS = (
    "billed_usd", "cost_usd", "estimated_usd", "author_billed_usd",
    "reviewer_billed_usd", "combined_billed_usd",
)
_EFFORT_REASON = (
    "Active agent effort is not recorded in committed reports, manifests or git history; "
    "recorded commit counts are a change proxy, not minutes."
)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        converted = float(value)
    except (OverflowError, ValueError):
        return None
    return converted if math.isfinite(converted) else None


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


def _validate_arm_numeric_fields(arm: dict[str, Any], label: str) -> None:
    for key in _ARM_COUNT_FIELDS:
        if key in arm and _int(arm[key]) is None:
            raise ValueError(f"{label}.{key} must be a non-negative integer")
    for key in _ARM_MONEY_FIELDS:
        if key in arm:
            _validate_optional_money(arm[key], f"{label}.{key}")


def _validate_arm_object(value: dict[str, Any], label: str) -> None:
    if not value:
        return
    if any(key in value for key in (*_ARM_COUNT_FIELDS, *_ARM_MONEY_FIELDS, "passes", "pass_rate")):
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
        if "passed" in row and not isinstance(row["passed"], bool):
            raise ValueError(f"{row_label}.passed must be a boolean")
        if "telemetry_ok" in row and not isinstance(row["telemetry_ok"], bool):
            raise ValueError(f"{row_label}.telemetry_ok must be a boolean")
        if "unpriced_models" in row:
            unpriced = row["unpriced_models"]
            if not isinstance(unpriced, list) or not all(isinstance(item, str) and item for item in unpriced):
                raise ValueError(f"{row_label}.unpriced_models must be an array of strings")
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
    for key in ("total_trials", "total_attempts", "scored", "positive_n", "negative_n"):
        if key in summary and _int(summary[key]) is None:
            raise ValueError(f"{label}.{key} must be a non-negative integer")
    for key in ("timestamp", "timestamp_utc"):
        if key in summary:
            _parse_iso_timestamp(summary[key], f"{label}.{key}")
    if "grand_total_billed_usd" in summary:
        _validate_optional_money(summary["grand_total_billed_usd"], f"{label}.grand_total_billed_usd")
    if "unpriced_trigger_attempts" in summary:
        attempts = summary["unpriced_trigger_attempts"]
        if not isinstance(attempts, list):
            raise ValueError(f"{label}.unpriced_trigger_attempts must be an array")
        for index, attempt in enumerate(attempts):
            if not isinstance(attempt, dict):
                raise ValueError(f"{label}.unpriced_trigger_attempts[{index}] must be an object")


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
        "decision": {
            "qualification_decisions": linked, "field_notes": notes,
            "suite_disposition": suite_evidence,
        },
        "last_decision_informed": _last_decision(linked, notes),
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
    notes = family.get("decision")
    ids = [member["id"] for member in members]
    runner_paths = [member["runner"]["path"] for member in members if member["runner"]["path"]]
    changes = _changes(history, ids, runner_paths)
    dates = [member["recorded_at"]["date"] for member in members if member["recorded_at"]["date"]]
    frequency_status = "known" if len(dates) == len(members) else "partial" if dates else "unknown"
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
        "decisions": {
            "qualification_states": sorted({item["state"] for item in linked}),
            "qualification_ids": sorted({item["id"] for item in linked}),
            "field_notes_decision_recorded": bool(isinstance(notes, dict) and notes.get("text")),
        },
        "last_decision_informed": _last_decision(linked, notes),
    }


def build_benchmark_upkeep_report(root: Path | None = None, *, rev: str = "HEAD") -> dict[str, Any]:
    """Derive a deterministic inventory from one committed Git revision."""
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

    totals = {
        "reports": len(reports),
        "families": len(family_entries),
        "frequency": {
            "recorded_runs": len(reports),
            "families_with_unknown_date": [
                entry["id"] for entry in family_entries if entry["frequency"]["status"] == "unknown"
            ],
        },
        "development_upkeep": {
            "active_agent_effort_recorded": False,
            "active_agent_effort_unknown_reason": _EFFORT_REASON,
            "git_history_status": history["status"],
            "git_history_reason": history["reason"],
            "families_with_git_change_proxy": sum(
                1 for entry in family_entries
                if entry["development_upkeep"]["recorded_changes"]["status"] == "known"
            ),
            "families_without_git_change_proxy": sum(
                1 for entry in family_entries
                if entry["development_upkeep"]["recorded_changes"]["status"] == "unknown"
            ),
        },
        "decisions": {
            "reports_with_qualification_links": sum(
                1 for entry in reports if entry["decision"]["qualification_decisions"]
            ),
            "reports_with_field_notes_decision": sum(
                1 for entry in reports if entry["decision"]["field_notes"]
            ),
            "reports_without_recorded_decision_link": sum(
                1 for entry in reports
                if not entry["decision"]["qualification_decisions"] and not entry["decision"]["field_notes"]
            ),
        },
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
            "unknowns_are_null_not_zero": True,
            "follow_up_scope": (
                "inference accounting, regression interpretation and advisory recommendations "
                "are delivered in the dependent follow-up PR for issue #62 item 6.3"
            ),
        },
        "totals": totals,
        "families": family_entries,
        "reports": reports,
    }


def render_benchmark_upkeep_markdown(report: dict[str, Any]) -> str:
    totals = report["totals"]
    changes = report["totals"]["development_upkeep"]
    lines = [
        "# Benchmark upkeep inventory",
        "",
        "Advisory read-only inventory derived from committed files and local Git history at one revision "
        f"(`{report['scope']['revision'][:12]}`). No live calls, filesystem evidence reads or manual ledger.",
        "",
        "## Totals",
        "",
        f"- Reports: {totals['reports']} across {totals['families']} Field Notes families.",
        f"- Active agent effort: unknown ({changes['active_agent_effort_unknown_reason']})",
        f"- Recorded git change proxy: {changes['families_with_git_change_proxy']} families; "
        f"{changes['families_without_git_change_proxy']} unknown; history status: {changes['git_history_status']}.",
        f"- Decisions linked: {totals['decisions']['reports_with_qualification_links']} reports have qualification links; "
        f"{totals['decisions']['reports_without_recorded_decision_link']} have no structured decision link.",
        "",
        "## Families",
        "",
        "| Family | Runs | Last decision | Git change proxy | Suite disposition metadata |",
        "| --- | ---: | --- | --- | --- |",
    ]
    for family in report["families"]:
        last = family["last_decision_informed"]
        last_text = (
            f"{last['date']} ({', '.join(last['states'])})" if last["status"] == "known"
            else "text only (date unknown)" if last["status"] == "text_only" else "unknown"
        )
        recorded_changes = family["development_upkeep"]["recorded_changes"]
        change_text = (
            f"{recorded_changes['commits_touching_evidence']} commits, "
            f"{recorded_changes['post_publication_commits']} post-publication"
            if recorded_changes["status"] == "known" else "unknown"
        )
        suite = family["suite_disposition"]
        suite_text = (
            f"{suite['value']} ({suite['source']})" if isinstance(suite, dict) else "none recorded"
        )
        lines.append(
            "| " + " | ".join([
                family["id"], str(family["frequency"]["recorded_runs"]),
                last_text, change_text, suite_text,
            ]) + " |"
        )
    lines.extend([
        "",
        "Accounting, regression interpretation and recommendation logic are delivered in the dependent "
        "follow-up PR for issue #62 item 6.3. Active agent effort and incomplete history stay explicit unknowns.",
        "",
    ])
    return "\n".join(lines)
