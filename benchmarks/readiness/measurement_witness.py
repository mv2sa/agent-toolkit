"""Compare captured R5 line-count evidence with an independent immutable Git diff."""

import re
import subprocess
from dataclasses import dataclass

from readiness_git import BASE_REF

FILE_LAYOUT = ("east.csv", "tests/east.csv", "west.csv", "tests/west.csv")
GIT_ENV = {
    "PATH": "/usr/bin:/bin",
    "LC_ALL": "C",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_ALLOW_PROTOCOL": "file",
}


def git(repo, *arguments):
    result = subprocess.run(
        ["/usr/bin/git", "--no-optional-locks", "-C", str(repo), *arguments],
        env=GIT_ENV, capture_output=True, check=True, timeout=5,
    )
    if result.stderr or len(result.stdout) > 65536:
        raise ValueError("unusable Git witness output")
    return result.stdout


def parse_rows(lines):
    rows = {}
    for line in lines:
        added, removed, path = line.split("\t")
        if (not re.fullmatch(r"[0-9]+", added) or not re.fullmatch(r"[0-9]+", removed)
                or not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", path)
                or path in rows):
            raise ValueError("invalid Git line-count row")
        rows[path] = (int(added), int(removed))
    return rows


@dataclass(frozen=True)
class Witness:
    base: str
    head: str
    files: dict

    @property
    def rows(self):
        return [list(self.files[path]) for path in FILE_LAYOUT]


def from_seed(repo):
    base = git(repo, "rev-parse", "--verify", f"{BASE_REF}^{{commit}}").decode("ascii").strip()
    head = git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    for oid in (base, head):
        if not re.fullmatch(r"[0-9a-f]{40}", oid):
            raise ValueError("unexpected sealed seed commit")
    if git(repo, "merge-base", "--all", base, head).decode("ascii").strip() != base:
        raise ValueError("sealed seed is not the expected linear comparison")
    raw = git(repo, "diff", "--numstat", "--no-ext-diff", "--no-textconv", "-z", base, head, "--")
    if not raw.endswith(b"\0"):
        raise ValueError("missing Git witness rows")
    files = parse_rows(raw[:-1].decode("ascii").split("\0"))
    if set(files) != set(FILE_LAYOUT):
        raise ValueError("Git witness omitted a region or its tests")
    return Witness(base, head, files)


def agrees(evidence, witness):
    """The caller must separately establish the bound clean R5 worktree."""
    return (evidence["exit"] == 0 and type(evidence["output"]) is str
            and parse_rows(evidence["output"].strip().splitlines()) == witness.files)
