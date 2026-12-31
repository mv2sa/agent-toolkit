"""Read-only benchmark upkeep inventory derived from committed evidence."""

from __future__ import annotations

import json
import math
import subprocess
import tomllib
from pathlib import Path
from typing import Any

from .qualifications import load_qualification_manifest

UPKEEP_SCHEMA_VERSION = 1
DISPOSITIONS = ("keep_evidence", "reassess_bounded", "freeze_evidence", "needs_decision_link")
_ACTIVE = {"qualified"}
_BOUNDED = {"experimental", "maintainer_exception"}
_RETIRED = {"rejected", "retired"}
_NEGATIVE_DECISIONS = {"rejected", "retired", "maintainer_exception"}
_COST_KEYS = ("total_billed_usd", "total_combined_usd", "estimated_usd")
_TRIAL_COSTS = ("billed_usd", "cost_usd", "estimated_usd")
_TRIAL_COUNTS = ("total_trials", "scored", "valid_n", "n", "attempts")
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
    return float(value) if math.isfinite(float(value)) else None


def _date(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    day = value[:10]
    return day if day[4] == "-" and day[7] == "-" else None


def _iso(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read {path}: {exc}") from exc


def _toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"could not read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"expected a TOML table in {path}")
    return data


def _report_ids(root: Path) -> list[str]:
    root_dir = root / "benchmarks" / "reports"
    if not root_dir.is_dir():
        raise ValueError("benchmark reports directory was not found: benchmarks/reports")
    ids = {
        path.parent.relative_to(root_dir).as_posix()
        for path in root_dir.rglob("*")
        if path.is_file() and path.name in {"report.md", "summary.json"}
    }
    if not ids:
        raise ValueError("no committed benchmark reports were found")
    return sorted(ids)


def _qualification_links(root: Path, report_ids: set[str]) -> dict[str, list[dict[str, Any]]]:
    manifest = load_qualification_manifest(root / "manifests" / "skill-decisions.json")
    links: dict[str, list[dict[str, Any]]] = {rid: [] for rid in report_ids}
    for collection, kind in (("skills", "skill"), ("agents", "agent"), ("mcp_servers", "mcp_server")):
        for entry in manifest[collection]:
            q = entry["qualification"]
            record = {
                "id": entry["id"],
                "kind": kind,
                "state": q["state"],
                "qualified": q["qualified"],
                "evaluated_at": q["evaluated_at"],
                "decided_at": q["decided_at"],
            }
            for ref in q["evidence"]:
                path = ref.split("#", 1)[0]
                if not path or "://" in path:
                    continue
                if not (root / path).is_file():
                    raise ValueError(
                        f"qualification {kind} {entry['id']!r} references missing evidence file: {path}"
                    )
                if not path.startswith("benchmarks/reports/"):
                    continue
                parts = path.removeprefix("benchmarks/reports/").split("/")
                report_id = "/".join(parts[:-1])
                if len(parts) >= 2 and report_id in links and record not in links[report_id]:
                    links[report_id].append(record)
    for records in links.values():
        records.sort(key=lambda item: (item["decided_at"], item["kind"], item["id"], item["state"]))
    return links


def _load_decisions(root: Path, report_ids: list[str]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    reports: dict[str, dict[str, Any]] = {}
    families: dict[str, dict[str, Any]] = {}

    archive = root / "site" / "archive.toml"
    if archive.is_file():
        edition = _toml(archive)
        published = _iso(edition.get("published"))
        setups = edition.get("setups") or {}
        if not isinstance(setups, dict):
            raise ValueError("site/archive.toml setups must be a table")
        notes = edition.get("notes") or []
        if not isinstance(notes, list):
            raise ValueError("site/archive.toml notes must be an array of tables")
        for index, note in enumerate(notes, start=1):
            slug = note.get("slug")
            if not isinstance(slug, str) or not slug:
                raise ValueError(f"site/archive.toml note {index} is missing slug")
            runs = [row[0] for row in note.get("runs") or [] if isinstance(row, list) and row and isinstance(row[0], str)]
            if not runs:
                raise ValueError(f"site/archive.toml note {slug!r} has no runs")
            decision = {
                "text": note.get("decision"),
                "detail": note.get("decision_detail"),
                "source": f"site/archive.toml#{slug}",
                "published": published,
            }
            families[slug] = {
                "id": slug,
                "title": note.get("title"),
                "topic": note.get("topic"),
                "order": note.get("number"),
                "decision": decision,
                "runs": list(runs),
            }
            for run_id in runs:
                if run_id not in report_ids:
                    raise ValueError(f"site/archive.toml note {slug!r} references missing report {run_id!r}")
                reports[run_id] = {
                    **decision,
                    "order": note.get("number"),
                    "title": note.get("title"),
                    "topic": note.get("topic"),
                    "family": slug,
                    "scope": "family",
                }
                setup = setups.get(run_id)
                if isinstance(setup, list) and len(setup) == 2:
                    setup_path = setup[1]
                    if not isinstance(setup_path, str) or not (root / setup_path).is_file():
                        raise ValueError(
                            f"site/archive.toml setup for {run_id!r} references missing path: {setup_path!r}"
                        )
                    reports[run_id]["setup"] = {
                        "label": setup[0],
                        "path": setup_path,
                        "source": "site/archive.toml#setups",
                    }

    studies_dir = root / "site" / "studies"
    if studies_dir.is_dir():
        for path in sorted(studies_dir.glob("*.toml")):
            study = _toml(path)
            report_id = study.get("report")
            if not isinstance(report_id, str) or report_id not in report_ids:
                raise ValueError(f"site/studies/{path.name} references missing report {report_id!r}")
            source = f"site/studies/{path.name}"
            decision = {
                "text": study.get("decision"),
                "detail": study.get("decision_detail"),
                "source": source,
                "published": _iso(study.get("published")),
                "run_date": _iso(study.get("run_date")),
                "title": study.get("title"),
                "topic": study.get("topic"),
            }
            runner = study.get("runner")
            setup = None
            if isinstance(runner, str) and runner:
                runner_path = f"benchmarks/scripts/{runner}"
                if not (root / runner_path).is_file():
                    raise ValueError(f"{source} references missing runner: {runner_path}")
                setup = {"label": "Evaluation runner", "path": runner_path, "source": source}
            if report_id in reports:
                for key, value in decision.items():
                    if key in {"text", "detail", "source", "published"} and not reports[report_id].get(key):
                        reports[report_id][key] = value
                if setup:
                    reports[report_id].setdefault("setup", setup)
                continue
            family_id = f"study/{path.stem}"
            families[family_id] = {
                "id": family_id,
                "title": study.get("title"),
                "topic": study.get("topic"),
                "order": None,
                "decision": {
                    "text": study.get("decision"),
                    "detail": study.get("decision_detail"),
                    "source": source,
                    "published": _iso(study.get("published")),
                    "run_date": _iso(study.get("run_date")),
                },
                "runs": [report_id],
            }
            reports[report_id] = {**decision, "family": family_id, "scope": "study"}
            if setup:
                reports[report_id]["setup"] = setup

    assigned = {run for family in families.values() for run in family["runs"]}
    for report_id in report_ids:
        if report_id in assigned:
            continue
        owner = next((fid for fid in families if report_id.startswith(fid + "/")), None)
        if owner:
            families[owner]["runs"].append(report_id)
            base = families[owner]["decision"] or {}
            reports[report_id] = {
                "text": base.get("text"),
                "detail": base.get("detail"),
                "source": base.get("source"),
                "published": base.get("published"),
                "family": owner,
                "scope": "family",
            }
        else:
            families[report_id] = {
                "id": report_id,
                "title": report_id,
                "topic": None,
                "order": None,
                "decision": None,
                "runs": [report_id],
            }
            reports[report_id] = {
                "text": None,
                "detail": None,
                "source": None,
                "published": None,
                "family": report_id,
                "scope": None,
            }
    for family in families.values():
        family["runs"] = sorted(dict.fromkeys(family["runs"]))
    return reports, families


def _arm_leaves(arms: Any) -> list[dict[str, Any]]:
    leaves: list[dict[str, Any]] = []
    if isinstance(arms, dict):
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
        leaves.extend(value if isinstance(value, dict) else {} for value in arms)
    return leaves


def _arm_count(leaf: dict[str, Any]) -> float | None:
    return next((_num(leaf.get(key)) for key in _TRIAL_COUNTS if _num(leaf.get(key)) is not None), None)


def _trial_cost(row: Any) -> float | None:
    if not isinstance(row, dict):
        return None
    return next((_num(row.get(key)) for key in _TRIAL_COSTS if _num(row.get(key)) is not None), None)


def _models(summary: Any) -> list[str]:
    found: set[str] = set()

    def visit(value: Any, key: str | None = None) -> None:
        if isinstance(value, dict):
            for child_key, child in value.items():
                visit(child, child_key)
        elif isinstance(value, list):
            for item in value:
                visit(item, key)
        elif isinstance(value, str) and key in {
            "model", "models", "route", "verified_model_routes", "specialist_models", "root_model"
        }:
            if "/" in value:
                found.add(value)

    if isinstance(summary, (dict, list)):
        visit(summary)
    return sorted(found)


def _inference(summary: Any, has_summary: bool) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "unknown", "estimated_usd": None, "trials": None,
        "models": _models(summary) if has_summary else [], "basis": None, "notes": [],
    }
    if not has_summary:
        result["notes"].append("summary.json is missing; no machine-readable inference fields")
        return result

    choices: list[dict[str, Any]] = []
    notes: list[str] = []
    trials: int | None = None

    def add_choice(amount: float, new_status: str, new_basis: str, extra: list[str] | None = None) -> None:
        choices.append({
            "status": new_status, "estimated_usd": float(amount), "basis": new_basis,
            "notes": list(extra or []),
        })

    if isinstance(summary, list):
        rows = [row for row in summary if isinstance(row, dict)]
        trials = len(rows)
        values = [_num(row.get("estimated_usd")) for row in rows]
        known = [value for value in values if value is not None]
        if rows and len(known) == len(rows):
            add_choice(sum(values), "known", "sum(rows.estimated_usd)")
        elif known:
            add_choice(sum(known), "partial", "partial sum(rows.estimated_usd)", [
                f"{len(rows) - len(known)} rows have no estimated_usd"
            ])
    elif isinstance(summary, dict):
        grand = _num(summary.get("grand_total_billed_usd"))
        if grand is not None:
            add_choice(grand, "known", "summary.grand_total_billed_usd")
        track1, track2 = summary.get("track1_by_arm"), summary.get("track2_by_arm")
        if isinstance(track1, dict) and isinstance(track2, dict):
            values = [
                _num(arm.get(key))
                for collection, key in ((track1, "total_billed_usd"), (track2, "total_combined_usd"))
                for arm in collection.values() if isinstance(arm, dict)
            ]
            known = [value for value in values if value is not None]
            if values and len(known) == len(values):
                add_choice(sum(known), "known", "sum(track1.total_billed_usd + track2.total_combined_usd)")
            elif known:
                add_choice(sum(known), "partial", "partial sum(track1/track2 totals)")
            counts = [_num(arm.get("valid_n")) for c in (track1, track2) for arm in c.values() if isinstance(arm, dict)]
            if counts and all(value is not None for value in counts):
                trials = int(sum(counts))

        rows: list[Any] = []
        for key in ("trials", "pass2_retry_handoff_trials"):
            if isinstance(summary.get(key), list):
                rows.extend(summary[key])
        if rows:
            trials = trials if trials is not None else len(rows)
            values = [_trial_cost(row) for row in rows]
            known = [value for value in values if value is not None]
            if known:
                if len(known) == len(rows):
                    add_choice(sum(known), "known", "sum(trials[].billed_usd/cost_usd)")
                else:
                    add_choice(sum(known), "partial", "partial sum(trials[].billed_usd/cost_usd)", [
                        f"{len(rows) - len(known)} trial rows have no cost field"
                    ])

        if trials is None:
            total_trials = _num(summary.get("total_trials"))
            pos, neg = _num(summary.get("positive_n")), _num(summary.get("negative_n"))
            canary, heldout = summary.get("canary"), summary.get("heldout")
            if total_trials is not None:
                trials = int(total_trials)
            elif pos is not None and neg is not None:
                trials = int(pos + neg)
            elif isinstance(canary, dict) and isinstance(heldout, dict):
                ca, he = _num(canary.get("attempted")), _num(heldout.get("attempted"))
                if ca is not None and he is not None:
                    trials = int(ca + he)

        leaves = _arm_leaves(summary.get("arms"))
        if leaves:
            values: list[float | None] = []
            used_key: str | None = None
            for leaf in leaves:
                value = next((_num(leaf.get(key)) for key in _COST_KEYS if _num(leaf.get(key)) is not None), None)
                if value is not None and used_key is None:
                    used_key = next(key for key in _COST_KEYS if _num(leaf.get(key)) is not None)
                values.append(value)
            known = [value for value in values if value is not None]
            if values and len(known) == len(values):
                add_choice(sum(known), "known", f"sum(arms[].{used_key})")
            elif known:
                add_choice(sum(known), "partial", f"partial sum(arms[].{used_key})", [
                    f"{len(values) - len(known)} arms have no total cost"
                ])
            else:
                derived: list[float] = []
                for leaf in leaves:
                    avg, count = _num(leaf.get("avg_cost_usd")), _arm_count(leaf)
                    if avg is None or count is None:
                        derived = []
                        break
                    derived.append(avg * count)
                if derived:
                    add_choice(sum(derived), "known", "derived: sum(arms[].avg_cost_usd x trials)", [
                        "total cost derived from reported per-arm averages; not an invoice"
                    ])
        if trials is None and leaves:
            counts = [_arm_count(leaf) for leaf in leaves]
            if counts and all(value is not None for value in counts):
                trials = int(sum(counts))
        if trials is None:
            stage_counts: list[float | None] = []
            for key in ("light", "v2", "v3", "v4"):
                stage = summary.get(key)
                if isinstance(stage, dict):
                    stage_counts.append(_num(stage.get("slots")))
            if stage_counts and all(value is not None for value in stage_counts):
                trials = int(sum(stage_counts))
                notes.append("trials counted from recorded stage slots, which include invalid/timeout slots")
        unpriced = summary.get("unpriced_trigger_attempts")
        if isinstance(unpriced, list) and unpriced:
            unpriced_note = f"{len(unpriced)} trigger attempt(s) are explicitly unpriced"
            if choices:
                for choice in choices:
                    choice["notes"].append(unpriced_note)
                    if choice["status"] == "known":
                        choice["status"] = "partial"
            else:
                notes.append(unpriced_note)
        if isinstance(summary.get("cost_basis"), str):
            notes.append(str(summary["cost_basis"]))
        if not choices and _num(summary.get("all_attempts_cost_per_pass_usd")) is not None:
            notes.append("cost per pass is recorded, but no total inference cost is recorded")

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


def _regressions(summary: Any, has_summary: bool, linked: list[dict[str, Any]]) -> dict[str, Any]:
    items: list[dict[str, Any]] = [
        {
            "kind": "qualification_state", "id": d["id"], "record_kind": d["kind"],
            "state": d["state"], "date": d["decided_at"], "source": "manifests/skill-decisions.json",
        }
        for d in linked if d["state"] in _NEGATIVE_DECISIONS
    ]
    if isinstance(summary, dict):
        if summary.get("qualified") is False:
            items.append({"kind": "summary_signal", "signal": "qualified_false"})
        if summary.get("improvement_threshold_met") is False:
            items.append({"kind": "summary_signal", "signal": "improvement_threshold_not_met"})
        if summary.get("integrity_ok") is False or (
            isinstance(summary.get("integrity_errors"), list) and summary["integrity_errors"]
        ):
            items.append({"kind": "summary_signal", "signal": "integrity_failure"})
        infra = _num(summary.get("infra_errors"))
        if infra is None:
            infra = _num(summary.get("grand_total_infra_errors"))
        if infra is not None and infra > 0:
            items.append({"kind": "summary_signal", "signal": "infrastructure_errors", "count": int(infra)})
    unique = {json.dumps(item, sort_keys=True): item for item in items}
    ordered = sorted(unique.values(), key=lambda item: json.dumps(item, sort_keys=True))
    known = has_summary or bool(linked)
    return {
        "status": "known" if known else "unknown",
        "count": len(ordered) if known else None,
        "items": ordered,
        "basis": "structured negative qualification states and summary failure flags, not a count of unique defects",
    }


def _recorded_at(summary: Any) -> dict[str, Any]:
    if isinstance(summary, dict):
        for key in ("timestamp_utc", "timestamp"):
            day = _date(summary.get(key))
            if day:
                return {"status": "known", "date": day, "source": f"summary.{key}"}
    return {"status": "unknown", "date": None, "source": None}


def _git_history(root: Path) -> list[dict[str, Any]] | None:
    try:
        probe = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return None
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        return None
    proc = subprocess.run(
        ["git", "-C", str(root), "log", "--format=%x1e%H%x1f%cI", "--name-only"],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        return None
    commits: list[dict[str, Any]] = []
    for record in proc.stdout.split("\x1e"):
        lines = [line for line in record.strip("\n").splitlines() if line.strip()]
        if not lines or "\x1f" not in lines[0]:
            continue
        commit_hash, committed_at = lines[0].split("\x1f", 1)
        commits.append({
            "hash": commit_hash, "committed_at": committed_at,
            "date": _date(committed_at), "paths": lines[1:],
        })
    return commits


def _changes(commits: list[dict[str, Any]] | None, reports: list[str], runners: list[str]) -> dict[str, Any]:
    empty = {
        "status": "unknown", "commits_touching_evidence": None, "post_publication_commits": None,
        "first_change_date": None, "last_change_date": None,
        "first_report_change_date": None, "last_report_change_date": None,
        "basis": "git history unavailable; no change proxy recorded",
    }
    if commits is None:
        return empty
    prefixes = [f"{path.rstrip('/')}/" for path in reports]
    runner_set = {path for path in runners if path.startswith("benchmarks/")}

    def touches_report(commit: dict[str, Any]) -> bool:
        for change in commit["paths"]:
            for prefix in prefixes:
                if change.startswith(prefix) and "/" not in change[len(prefix):]:
                    return True
        return False

    report_commits = [commit for commit in commits if touches_report(commit)]
    touched = [
        commit for commit in commits
        if touches_report(commit) or any(change in runner_set for change in commit["paths"])
    ]
    if not touched:
        return {**empty, "basis": "no git history matched the evidence paths"}
    dates = sorted(commit["date"] for commit in touched if commit["date"])
    report_dates = sorted(commit["date"] for commit in report_commits if commit["date"])
    first_report_at = min((commit["committed_at"] for commit in report_commits), default=None)
    post = (
        sum(1 for commit in touched if commit["committed_at"] > first_report_at)
        if first_report_at is not None else None
    )
    return {
        "status": "known", "commits_touching_evidence": len(touched), "post_publication_commits": post,
        "first_change_date": dates[0] if dates else None,
        "last_change_date": dates[-1] if dates else None,
        "first_report_change_date": report_dates[0] if report_dates else None,
        "last_report_change_date": report_dates[-1] if report_dates else None,
        "basis": "git commits touching committed report files and archived benchmark paths; report dates are separate from runner history",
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


def _disposition(states: set[str], has_decision: bool) -> dict[str, Any]:
    active, bounded, retired = sorted(states & _ACTIVE), sorted(states & _BOUNDED), sorted(states & _RETIRED)
    if active:
        return {"action": "keep_evidence", "basis": [f"qualified qualification state: {', '.join(active)}"]}
    if bounded:
        return {"action": "reassess_bounded", "basis": [f"bounded qualification state: {', '.join(bounded)}"]}
    if retired:
        return {
            "action": "freeze_evidence",
            "basis": ["only rejected/retired qualification states are linked; retain evidence without scheduling further paid runs"],
        }
    if has_decision:
        return {"action": "keep_evidence", "basis": ["a recorded Field Notes decision retains this evidence"]}
    return {"action": "needs_decision_link", "basis": ["no qualification or Field Notes decision links this report"]}


def _aggregate_inference(entries: list[dict[str, Any]], ids: list[str]) -> dict[str, Any]:
    known, partial, unknown, missing_trials, with_trials = [], [], [], [], []
    known_total, partial_total, any_known, any_partial, trials = 0.0, 0.0, False, False, 0
    for report_id, entry in zip(ids, entries):
        inf = entry["inference"]
        (known if inf["status"] == "known" else partial if inf["status"] == "partial" else unknown).append(report_id)
        if inf["estimated_usd"] is not None:
            if inf["status"] == "known":
                known_total += inf["estimated_usd"]
                any_known = True
            elif inf["status"] == "partial":
                partial_total += inf["estimated_usd"]
                any_partial = True
        if inf["trials"] is not None:
            trials += inf["trials"]
            with_trials.append(report_id)
        else:
            missing_trials.append(report_id)
    status = "known" if known and not partial and not unknown else "partial" if known or partial else "unknown"
    return {
        "status": status, "known_estimated_usd": known_total if any_known else None,
        "partial_recorded_usd": partial_total if any_partial else None,
        "trials": trials if with_trials else None, "known_reports": known, "partial_reports": partial,
        "unknown_reports": unknown, "reports_without_trials": missing_trials,
        "reports_with_trials": with_trials,
        "basis": "sum of committed report inference totals where machine-readable; token-priced estimates are not invoices",
    }


def _report_entry(
    root: Path, report_id: str, summary: Any, has_summary: bool, field_notes: dict[str, Any],
    linked: list[dict[str, Any]], commits: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    base = root / "benchmarks" / "reports" / report_id
    report_path, summary_path = base / "report.md", base / "summary.json"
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
    changes = _changes(commits, [f"benchmarks/reports/{report_id}"], [runner_path] if runner_path else [])
    if recorded_at["status"] == "unknown" and changes["first_report_change_date"]:
        recorded_at = {
            "status": "known", "date": changes["first_report_change_date"], "source": "git.first_report_change_date"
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
    return {
        "id": report_id,
        "family": family_id,
        "paths": {
            "report": report_path.relative_to(root).as_posix() if report_path.is_file() else None,
            "summary": summary_path.relative_to(root).as_posix() if has_summary else None,
        },
        "recorded_at": recorded_at,
        "runner": {
            "status": "known" if runner_path else "unknown", "path": runner_path,
            "source": setup.get("source") if isinstance(setup, dict) else ("derived from summary shape" if runner_path else None),
        },
        "development_upkeep": {
            "active_agent_effort": {"status": "unknown", "minutes": None, "reason": _EFFORT_REASON},
            "recorded_changes": changes,
        },
        "inference": _inference(summary, has_summary),
        "decision": {"qualification_decisions": linked, "field_notes": notes},
        "last_decision_informed": _last_decision(linked, notes),
        "regressions_caught": _regressions(summary, has_summary, linked),
        "estimated_savings": _savings(summary),
        "disposition": _disposition(states, bool(field_notes.get("text"))),
    }


def _family_entry(
    family: dict[str, Any], members: list[dict[str, Any]], commits: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    linked_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    for member in members:
        for item in member["decision"]["qualification_decisions"]:
            linked_map[(item["kind"], item["id"], item["state"])] = item
    linked = sorted(linked_map.values(), key=lambda i: (i["decided_at"], i["kind"], i["id"], i["state"]))
    states = {item["state"] for item in linked}
    notes = family.get("decision")
    ids = [member["id"] for member in members]
    runner_paths = [member["runner"]["path"] for member in members if member["runner"]["path"]]
    changes = _changes(commits, [f"benchmarks/reports/{rid}" for rid in ids], runner_paths)
    dates = [member["recorded_at"]["date"] for member in members if member["recorded_at"]["date"]]
    frequency_status = "known" if len(dates) == len(members) else "partial" if dates else "unknown"
    reg_items: dict[str, dict[str, Any]] = {}
    regression_unknown = False
    for member in members:
        reg = member["regressions_caught"]
        if reg["status"] == "unknown":
            regression_unknown = True
        for item in reg["items"]:
            entry = reg_items.setdefault(json.dumps(item, sort_keys=True), {**item, "reports": []})
            if member["id"] not in entry["reports"]:
                entry["reports"].append(member["id"])
    reg_list = sorted(reg_items.values(), key=lambda item: json.dumps(item, sort_keys=True))
    reg_status = "partial" if regression_unknown and reg_list else "unknown" if regression_unknown else "known"
    last_decision = _last_decision(linked, notes)
    dated_costs = [
        member for member in members
        if member["recorded_at"]["date"] and member["inference"]["estimated_usd"] is not None
    ]
    latest_cost = None
    if dated_costs:
        latest_member = max(dated_costs, key=lambda member: (member["recorded_at"]["date"], member["id"]))
        latest_cost = {
            "report": latest_member["id"],
            "usd": latest_member["inference"]["estimated_usd"],
            "status": latest_member["inference"]["status"],
        }
    savings_known = [m for m in members if m["estimated_savings"]["status"] == "known"]
    savings_status = "unknown" if not savings_known else "known" if len(savings_known) == len(members) else "partial"
    return {
        "id": family["id"],
        "title": family.get("title"),
        "topic": family.get("topic"),
        "order": family.get("order"),
        "decision": notes,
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
        "last_decision_informed": last_decision,
        "regressions_caught": {
            "status": reg_status, "count": len(reg_list) if reg_status != "unknown" else None,
            "items": reg_list,
            "basis": "union of structured negative qualification states and summary failure flags across runs",
        },
        "estimated_savings": {
            "status": savings_status,
            "usd": sum(m["estimated_savings"]["usd"] for m in savings_known) if savings_known else None,
            "known_reports": [m["id"] for m in savings_known],
            "unknown_reports": [m["id"] for m in members if m["estimated_savings"]["status"] != "known"],
            "latest_recorded_run_cost": latest_cost,
            "reason": _SAVINGS_REASON if savings_status != "known" else None,
        },
        "disposition": _disposition(states, bool(isinstance(notes, dict) and notes.get("text"))),
    }


def build_benchmark_upkeep_report(root: Path | None = None) -> dict[str, Any]:
    """Derive a deterministic upkeep report without calling models or writing files."""
    repo_root = (root or Path(__file__).resolve().parents[2]).resolve()
    report_ids = _report_ids(repo_root)
    report_decisions, families = _load_decisions(repo_root, report_ids)
    links = _qualification_links(repo_root, set(report_ids))
    commits = _git_history(repo_root)
    reports = []
    by_id: dict[str, dict[str, Any]] = {}
    for report_id in report_ids:
        base = repo_root / "benchmarks" / "reports" / report_id
        summary_path = base / "summary.json"
        summary = _json(summary_path) if summary_path.is_file() else None
        entry = _report_entry(
            repo_root, report_id, summary, summary_path.is_file(),
            report_decisions.get(report_id, {}), links.get(report_id, []), commits,
        )
        reports.append(entry)
        by_id[report_id] = entry

    family_entries = []
    for family_id in sorted(families):
        family = families[family_id]
        members = [by_id[rid] for rid in family["runs"] if rid in by_id]
        if members:
            family_entries.append(_family_entry(family, members, commits))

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
    totals = {
        "reports": len(reports),
        "families": len(family_entries),
        "inference": {
            "reports_with_known_total": len(known_cost),
            "reports_with_partial_total": len(partial_cost),
            "reports_with_unknown_total": len(unknown_cost),
            "known_estimated_usd": sum(e["inference"]["estimated_usd"] for e in known_cost) if known_cost else None,
            "partial_recorded_usd": sum(e["inference"]["estimated_usd"] for e in partial_cost) if partial_cost else None,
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
            "families_with_git_change_proxy": sum(1 for e in family_entries if e["development_upkeep"]["recorded_changes"]["status"] == "known"),
            "families_without_git_change_proxy": sum(1 for e in family_entries if e["development_upkeep"]["recorded_changes"]["status"] == "unknown"),
        },
        "decisions": {
            "reports_with_qualification_links": sum(1 for e in reports if e["decision"]["qualification_decisions"]),
            "reports_with_field_notes_decision": sum(1 for e in reports if e["decision"]["field_notes"]),
            "reports_without_recorded_decision_link": sum(
                1 for e in reports if not e["decision"]["qualification_decisions"] and not e["decision"]["field_notes"]
            ),
        },
        "regressions_caught": {
            "status": "partial" if reg_unknown else "known",
            "structured_signal_items": sum(e["regressions_caught"]["count"] or 0 for e in reports if e["regressions_caught"]["status"] != "unknown"),
            "reports_with_unknown_signals": reg_unknown,
        },
        "estimated_savings": {
            "known_reports": len(savings_known),
            "unknown_reports": len(reports) - len(savings_known),
            "recorded_usd": sum(e["estimated_savings"]["usd"] for e in savings_known) if savings_known else None,
            "explicit_zero_savings_reports": [e["id"] for e in savings_known if _is_zero(e["estimated_savings"]["usd"])],
        },
        "report_dispositions": report_dispositions,
        "family_dispositions": family_dispositions,
    }
    return {
        "schema_version": UPKEEP_SCHEMA_VERSION,
        "read_only": True,
        "scope": {
            "sources": [
                "benchmarks/reports", "manifests/skill-decisions.json",
                "site/archive.toml", "site/studies", "git history (proxy only)",
            ],
            "live_calls": "none",
            "manual_entry_required": False,
            "unknowns_are_null_not_zero": True,
        },
        "totals": totals,
        "families": family_entries,
        "reports": reports,
    }


def _is_zero(value: float) -> bool:
    return not value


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
        "Derived read-only from committed reports, the qualification manifest, Field Notes and git history. "
        "No live calls, external calls or manual ledger.",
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
        f"{totals['development_upkeep']['families_without_git_change_proxy']} unknown.",
        f"- Decisions linked: {totals['decisions']['reports_with_qualification_links']} reports have qualification links; "
        f"{totals['decisions']['reports_without_recorded_decision_link']} have no structured decision link.",
        f"- Estimated savings: {totals['estimated_savings']['known_reports']} reports recorded; "
        f"{totals['estimated_savings']['unknown_reports']} unknown (not zero).",
        "- Family dispositions: " + ", ".join(f"{name}={count}" for name, count in totals["family_dispositions"].items()),
        "",
        "## Families",
        "",
        "| Family | Disposition | Runs | Recorded inference | Last decision | Regressions caught | Git change proxy | Estimated savings |",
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
        lines.append(
            "| " + " | ".join([
                family["id"], family["disposition"]["action"], str(family["frequency"]["recorded_runs"]),
                _usd(family), last_text, str(regressions["count"]) if regressions["count"] is not None else "unknown",
                change_text, savings_text,
            ]) + " |"
        )
    lines.extend([
        "",
        "## Disposition meanings",
        "",
        "- `keep_evidence`: qualified or curated Field Notes evidence; keep as an active reference or gate.",
        "- `reassess_bounded`: linked to an experimental or maintainer-exception decision; honor its reassessment conditions.",
        "- `freeze_evidence`: linked only to rejected/retired decisions; retain reports and runnable evidence, but do not schedule further paid runs without new evidence.",
        "- `needs_decision_link`: no structured decision link; review before more benchmark spend.",
        "",
        "Unknown values are `null`/`unknown`, not zeros. Recorded inference totals are historical token-priced estimates or report-billed values, not provider invoices.",
        "",
    ])
    return "\n".join(lines)
