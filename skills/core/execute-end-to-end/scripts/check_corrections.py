#!/usr/bin/env python3
"""Check whether one round of review corrections is complete (read-only, offline).

Run it before fixing to see which findings belong together, and again after committing to see what is still open.
A finding counts as settled only with evidence for the current commit. Anything else is `unknown`, never clean.

Record (JSON):
  base, review_cap
  reviews:  [{revision, coverage: COMPLETE|LGTM|INCOMPLETE, paths?}]   every started review, oldest first
  findings: [{id, severity, path, revision, root_cause?, status?, ...evidence}]
Evidence by status:
  fixed      test: {command, exit_code, revision}, swept: [files checked for the same cause], fixed_in?: [paths]
  declined   reason, and evidence unless the severity is P2, medium or low
  deferred   reason, and accepted_by unless the severity is P2, medium or low
  duplicate  of: <finding id>

`--findings` also reads a `review_finding_report` from mv2sa/.github `scripts/review-findings.py`. The record then says
how each reported finding was handled, and may add findings the report does not have.

Only committed work is checked. `untracked` lists other files, which may belong to this change or to someone else.

Exit codes: 0 clean, 1 incomplete, 2 unusable input.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from check_delivery_state import _json_safe, _parse_porcelain_z, _run_git

SHA_RE = re.compile(r"[0-9a-f]{40}")
NOTE_SEVERITIES = {"p2", "medium", "low"}


def _git(repo: Path, *args: str) -> str:
    proc, error = _run_git(repo, list(args))
    if proc is None or proc.returncode != 0:
        detail = error or (proc.stderr.decode("utf-8", "replace").strip() if proc else "")
        raise ValueError(f"git {args[0]} failed: {detail}")
    return proc.stdout.decode("utf-8", "surrogateescape")


class _Changes:
    """Paths that differ between a recorded revision and the current commit."""

    def __init__(self, repo: Path):
        self.repo = repo
        self.head = _git(repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
        self._known: dict[str, set[str] | None] = {}

    def since(self, revision: Any) -> set[str] | None:
        """Return None when the revision is unusable, so callers cannot mistake it for 'no changes'."""
        if not isinstance(revision, str) or not SHA_RE.fullmatch(revision):
            return None
        if revision not in self._known:
            try:
                commit = _git(self.repo, "rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}").strip()
                # Unlike `git diff`, `diff-tree` always covers the whole repository, whatever the user's settings are.
                names = _git(
                    self.repo, "diff-tree", "-r", "--no-renames", "--ignore-submodules=none", "--name-only", "-z",
                    revision, self.head, "--",
                )
                self._known[revision] = {name for name in names.split("\0") if name} if commit == revision else None
            except ValueError:
                self._known[revision] = None
        return self._known[revision]


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _paths(value: Any) -> set[str]:
    return {item for item in value if _text(item)} if isinstance(value, list) else set()


def _blocking(finding: dict[str, Any]) -> bool:
    severity = finding.get("severity")
    return not (isinstance(severity, str) and severity.lower() in NOTE_SEVERITIES)


def _fixed(finding: dict[str, Any], changes: _Changes) -> str | None:
    """Return why a claimed fix is not proven, or None."""
    changed = changes.since(finding.get("revision"))
    if changed is None:
        return "the revision it was raised on is missing or not in this repository"
    if not changed & (_paths(finding.get("fixed_in")) or _paths([finding.get("path")])):
        return "nothing changed in that file since it was raised; list the files that fixed it in `fixed_in`"
    test = finding.get("test") if isinstance(finding.get("test"), dict) else {}
    if not _text(test.get("command")) or type(test.get("exit_code")) is not int or test["exit_code"] != 0:
        return "no passing test is recorded"
    if test.get("revision") != changes.head:
        return "the recorded test did not run on the current commit"
    if not _paths(finding.get("swept")):
        return "no files are listed as checked for the same cause"
    return None


def _settle(finding: dict[str, Any], by_id: dict[str, dict[str, Any]], changes: _Changes) -> tuple[str, str | None]:
    """Return the status the evidence supports, and what is missing when that is `unknown`."""
    claimed = finding.get("status")
    if claimed == "fixed":
        problem = _fixed(finding, changes)
    elif claimed in ("declined", "deferred"):
        extra = {"declined": "evidence", "deferred": "accepted_by"}[claimed]
        needed = ["reason", extra] if _blocking(finding) else ["reason"]
        absent = [field for field in needed if not _text(finding.get(field))]
        problem = f"`{'` and `'.join(absent)}` missing" if absent else None
    elif claimed == "duplicate":
        original = _original(finding, by_id)
        if original is finding:
            problem = "`of` must name a finding that is not itself a duplicate"
        else:
            # What settles the original must also hold for this finding's own severity, file and revision.
            severity = finding.get("severity") if _blocking(finding) else original.get("severity")
            proof = {**original, "severity": severity, "path": finding.get("path"), "revision": finding.get("revision")}
            _, missing = _settle(proof, by_id, changes)
            problem = f"the original, {original['id']}, does not settle it: {missing}" if missing else None
    else:
        problem = "not handled yet"
    return ("unknown", problem) if problem else (claimed, None)


def _original(finding: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Return the finding that a valid duplicate points to, or the finding itself."""
    target = by_id.get(finding["of"]) if finding.get("status") == "duplicate" and _text(finding.get("of")) else None
    return finding if target is None or target.get("status") == "duplicate" else target


def _redesign_signals(
    reviews: list[dict[str, Any]], findings: list[dict[str, Any]], by_id: dict[str, dict[str, Any]]
) -> list[str]:
    """Spot corrections that are not converging, while there is still time to change the approach."""
    # Two reviews of the same revision are one round, because nothing was corrected in between.
    finished = {}
    for review in reviews:
        if _text(review.get("revision")):
            done = review.get("coverage") in ("COMPLETE", "LGTM")
            finished[review["revision"]] = finished.get(review["revision"], False) or done
    # A valid duplicate is not another finding.
    distinct = [f for f in findings if _original(f, by_id) is f]
    rounds = [[f for f in distinct if f.get("revision") == revision] for revision in finished]
    # An unfinished review reports too few findings.
    blocking = [
        sum(map(_blocking, found)) for found, done in zip(rounds, finished.values()) if done
    ]
    signals = [
        f"blocking findings rose from {before} to {after} in round {number}"
        for number, (before, after) in enumerate(zip(blocking[1:], blocking[2:]), start=3) if after > before
    ]
    for field, needed in (("root_cause", 2), ("path", 3)):
        names = {_text(f.get(field)) for f in findings} - {None}
        for name in sorted(names):
            seen = sum(any(_text(f.get(field)) == name for f in found) for found in rounds)
            if seen >= needed:
                signals.append(f"{field.replace('_', ' ')} {name!r} came back in {seen} rounds")
    return signals


def _merge_report(report: Any, handled: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """Take reported facts from a 3.2 report, and the handling and any extra findings from the record."""
    if not isinstance(report, dict) or report.get("record_kind") != "review_finding_report":
        raise ValueError("--findings must be a review_finding_report")
    if not isinstance(report.get("findings"), list) or not all(isinstance(f, dict) for f in report["findings"]):
        raise ValueError("the finding report has no usable findings list")
    by_id = {f["id"]: f for f in handled}
    merged = []
    for found in report["findings"]:
        identifier = _text(found.get("finding_id"))
        if identifier is None:
            raise ValueError("a reported finding has no finding_id")
        facts = {
            "id": identifier, "severity": found.get("severity"), "path": found.get("path"), "revision": found.get("head"),
        }
        merged.append({**by_id.pop(identifier, {}), **facts})
    complete = report.get("incomplete") is False and isinstance(report.get("coverage"), dict) and (
        report["coverage"].get("status") == "complete"
    )
    return merged + list(by_id.values()), complete


def check_corrections(repo: Path, record: Any, report: Any = None) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise ValueError("the record must be a JSON object")
    reviews, findings, cap = record.get("reviews"), record.get("findings"), record.get("review_cap")
    if not isinstance(reviews, list) or not all(isinstance(r, dict) for r in reviews):
        raise ValueError("`reviews` must be a list of objects")
    if not isinstance(findings, list) or not all(isinstance(f, dict) and _text(f.get("id")) for f in findings):
        raise ValueError("`findings` must be a list of objects with an `id`")
    if type(cap) is not int or cap < 1:
        raise ValueError("`review_cap` must be a positive whole number")
    if len({finding["id"] for finding in findings}) != len(findings):
        raise ValueError("finding ids must be unique")
    source_complete = True
    if report is not None:
        findings, source_complete = _merge_report(report, findings)
    by_id = {finding["id"]: finding for finding in findings}
    if len(by_id) != len(findings):
        raise ValueError("the finding report repeats a finding_id")

    changes = _Changes(repo)
    candidate = changes.since(record.get("base"))
    if candidate is None:
        raise ValueError("`base` must be a full commit SHA in this repository")
    uncovered = set(candidate)
    for review in reviews:
        changed = changes.since(review.get("revision"))
        if review.get("coverage") in ("COMPLETE", "LGTM") and changed is not None:
            scope = _paths(review["paths"]) if "paths" in review else candidate
            uncovered -= scope - changed

    rows, open_groups = [], {}
    for finding in findings:
        status, missing = _settle(finding, by_id, changes)
        rows.append({"id": finding["id"], "status": status, "blocking": _blocking(finding), "missing": missing})
        if status == "unknown":
            original = _original(finding, by_id)
            group = _text(original.get("root_cause")) or _text(original.get("path")) or "unknown location"
            open_groups.setdefault(group, []).append(finding["id"])

    redesign = _redesign_signals(reviews, findings, by_id)
    exhausted = len(reviews) >= cap
    steps = []
    if redesign and (open_groups or uncovered):
        steps.append("Stop patching single findings. Find the shared cause and change the approach first.")
    if open_groups:
        steps.append("Settle every open finding in one change. Findings listed together share a cause or a file.")
    uncommitted, untracked = _parse_porcelain_z(_git(
        repo, "status", "--porcelain", "-z", "--untracked-files=normal", "--ignore-submodules=none"
    ).encode("utf-8", "surrogateescape"))
    if uncommitted:
        steps.append("Commit your changes. Only committed work is checked.")
    if not source_complete:
        steps.append("Get the missing review output. The finding list is incomplete, so silence does not mean clean.")
    if uncovered:
        steps.append(
            "Do not start another local review; the limit is used up. Report the unreviewed paths as INCOMPLETE, "
            "or let an eligible hosted review cover them."
            if exhausted else "After all fixes are in, have the unreviewed paths checked once."
        )
    return {
        "status": "incomplete" if steps else "clean",
        "head": changes.head,
        "findings": rows,
        "fix_together": [{"group": group, "findings": ids} for group, ids in open_groups.items()],
        "unreviewed_paths": sorted(uncovered),
        "untracked": sorted(map(_json_safe, untracked)),
        "reviews": {"used": len(reviews), "cap": cap},
        "redesign": redesign,
        "next": steps,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("record", type=Path)
    parser.add_argument("--findings", type=Path, help="review_finding_report JSON")
    parser.add_argument("--repo", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        record = json.loads(args.record.read_text(encoding="utf-8"))
        report = json.loads(args.findings.read_text(encoding="utf-8")) or {} if args.findings else None
        result = check_corrections(args.repo, record, report)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"check_corrections: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "clean" else 1


if __name__ == "__main__":
    sys.exit(main())
