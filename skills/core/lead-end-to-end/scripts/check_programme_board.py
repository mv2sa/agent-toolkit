#!/usr/bin/env python3
"""Read-only consistency checks on a caller-supplied snapshot. No live authority."""

import argparse
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path, PurePosixPath


STATES = {"implemented", "verified", "reviewed", "ci", "merged", "deployed", "accepted"}
HOSTED = {"initial_review", "cap_exhausted", "independent", "full_delta",
          "expertise", "threads_clear", "unblocked", "no_stricter_gate"}


def require(condition):
    if not condition:
        raise ValueError("invalid snapshot")


def label(s):
    require(isinstance(s, str) and s and s == s.strip())
    return s


def names(items):
    require(isinstance(items, list))
    require(len({label(i) for i in items}) == len(items))
    return items


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def audit(board):
    require(isinstance(board, dict) and set(board) == {"milestones", "max_concurrent", "deferrals", "lessons"})
    limit = board["max_concurrent"]
    require(type(limit) is int and limit > 0)
    for key in ("milestones", "deferrals", "lessons"):
        require(isinstance(board[key], list) and all(isinstance(x, dict) for x in board[key]))
    rows = unique([(label(m["id"]), m) for m in board["milestones"]])
    require(rows)
    errors = []
    reservations = []
    for key, row in rows.items():
        require(set(row) <= {"id", "candidate", "writer", "needs", "evidence", "owner",
                             "repository", "worktree", "paths", "leases", "hosted"})
        repo = label(row["repository"]) if "repository" in row else None
        candidate = label(row["candidate"])
        writer = row["writer"]
        require(writer in {"active", "ready", "uncertain", "stopped"})
        receipts = row["evidence"]
        require(isinstance(receipts, dict) and receipts.keys() <= STATES)
        if any(label(v) != candidate for v in receipts.values()):
            errors.append(f"{key}: stale receipt")
        if "hosted" in row:
            h = row["hosted"]
            require(isinstance(h, dict) and set(h) == HOSTED | {"revision"})
            if (h["revision"] != candidate or not all(h[k] is True for k in HOSTED)
                    or not {"reviewed", "ci"} <= receipts.keys()):
                errors.append(f"{key}: invalid hosted credit")
        require(isinstance(row["needs"], dict))
        for dep, states in row["needs"].items():
            require(dep in rows and names(states) and set(states) <= STATES)
            if writer in {"active", "ready"}:
                target = rows[dep]
                require(isinstance(target["evidence"], dict))
                if target["writer"] == "uncertain" or any(
                        target["evidence"].get(s) != target["candidate"] for s in states):
                    errors.append(f"{key}: unmet dependency {dep}")
        if writer == "stopped":
            continue
        owner, tree = label(row["owner"]), label(row["worktree"])
        leases = set(names(row["leases"]))
        paths = []
        for raw in names(row["paths"]):
            path = PurePosixPath(raw)
            require(path.parts and not path.is_absolute() and ".." not in path.parts
                    and "\\" not in raw and raw == str(path))
            paths.append(path)
        require(paths)
        for other, other_repo, who, wt, held, owned in reservations:
            # Unknown repository identity cannot establish disjoint path ownership.
            compare_paths = repo is None or other_repo is None or repo == other_repo
            overlap = compare_paths and any(
                p.is_relative_to(q) or q.is_relative_to(p) for p in paths for q in owned)
            if owner == who or tree == wt or leases & held or overlap:
                errors.append(f"{key}: ownership conflict with {other}")
        reservations.append((key, repo, owner, tree, leases, paths))
    if len(reservations) > limit:
        errors.append("concurrency exceeded")
    try:
        TopologicalSorter({k: m["needs"] for k, m in rows.items()}).prepare()
    except CycleError:
        errors.append("dependency cycle")
    names([d["follow_up_id"] for d in board["deferrals"]])
    for d in board["deferrals"]:
        require(set(d) == {"kind", "reversible", "follow_up_id", "reason", "undo", "owner", "revisit"})
        for field in ("reason", "undo", "owner", "revisit"):
            label(d[field])
        if d["kind"] != "optional" or d["reversible"] is not True:
            errors.append("invalid deferral")
    for lesson in board["lessons"]:
        for field in ("evidence", "impact", "next"):
            label(lesson[field])
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    path = parser.parse_args().snapshot
    try:
        require(path.is_file() and not path.is_symlink())
        with path.open("rb") as stream:
            raw = stream.read(131073)
        require(len(raw) <= 131072)
        errors = audit(json.loads(raw, object_pairs_hook=unique))
    except (ValueError, TypeError, KeyError, RecursionError, OSError):
        print('{"consistent":false,"errors":["invalid snapshot"]}')
        return 2
    print(json.dumps({"consistent": not errors, "errors": errors}))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
