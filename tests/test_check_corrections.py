"""Offline tests for the execute-end-to-end correction checker."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "skills/core/execute-end-to-end/scripts"
sys.path.insert(0, str(SCRIPTS))

from check_corrections import check_corrections  # noqa: E402


def _commit(repo: Path, files: dict[str, str]) -> str:
    for rel, text in files.items():
        (repo / rel).write_text(text, encoding="utf-8")
    for args in (["add", "-A"], ["-c", "user.name=CI", "-c", "user.email=ci@local", "commit", "-qm", "change"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def delivery(tmp_path: Path):
    """A change reviewed once, then fixed in one commit, with every finding settled and the delta rechecked."""
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    base = _commit(repo, {"a.py": "0\n", "b.py": "0\n"})
    reviewed = _commit(repo, {"a.py": "1\n", "b.py": "1\n"})
    head = _commit(repo, {"a.py": "2\n"})
    test = {"command": "pytest", "exit_code": 0, "revision": head}
    raised = {"revision": reviewed, "path": "a.py", "severity": "P1"}
    return repo, {
        "base": base,
        "review_cap": 2,
        "reviews": [
            {"revision": reviewed, "coverage": "COMPLETE"},
            {"revision": head, "coverage": "LGTM", "paths": ["a.py"]},
        ],
        "findings": [
            {**raised, "id": "fixed", "status": "fixed", "test": test, "swept": ["b.py"]},
            {**raised, "id": "declined", "status": "declined", "reason": "Not reachable.", "evidence": "a.py:1"},
            {**raised, "id": "deferred", "status": "deferred", "reason": "Needs a schema change.", "accepted_by": "owner"},
            {**raised, "id": "duplicate", "status": "duplicate", "of": "fixed"},
            {**raised, "id": "nit", "severity": "P2", "status": "declined", "reason": "Style only."},
        ],
    }


def _finding(record: dict, identifier: str) -> dict:
    return next(f for f in record["findings"] if f["id"] == identifier)


def test_settled_round_is_clean(delivery):
    repo, record = delivery
    result = check_corrections(repo, record)
    assert result["status"] == "clean" and result["next"] == [] and result["unreviewed_paths"] == []
    assert {row["id"]: row["status"] for row in result["findings"]} == {
        "fixed": "fixed", "declined": "declined", "deferred": "deferred", "duplicate": "duplicate", "nit": "declined",
    }


@pytest.mark.parametrize("identifier, change, missing", [
    ("fixed", {"status": None}, "not handled yet"),
    ("fixed", {"status": "done"}, "not handled yet"),
    ("fixed", {"test": None}, "no passing test"),
    ("fixed", {"test": {"command": "pytest", "exit_code": 1, "revision": "HEAD"}}, "no passing test"),
    ("fixed", {"test": {"command": "pytest", "exit_code": False, "revision": "HEAD"}}, "no passing test"),
    ("fixed", {"test": {"command": "pytest", "exit_code": 0, "revision": "REVIEWED"}}, "current commit"),
    ("fixed", {"test": {"command": "pytest", "exit_code": 0, "revision": "f" * 40}}, "current commit"),
    ("fixed", {"swept": []}, "same cause"),
    ("fixed", {"path": "b.py"}, "nothing changed in that file"),
    ("fixed", {"revision": "HEAD"}, "nothing changed in that file"),
    ("fixed", {"revision": None}, "raised on is missing"),
    ("declined", {"evidence": " "}, "`evidence` missing"),
    ("deferred", {"accepted_by": None}, "`accepted_by` missing"),
    ("nit", {"reason": ""}, "`reason` missing"),
    ("nit", {"severity": "unheard of"}, "`evidence` missing"),
    ("duplicate", {"of": "duplicate"}, "not itself a duplicate"),
    ("duplicate", {"of": "absent"}, "not itself a duplicate"),
])
def test_unproven_handling_is_unknown(delivery, identifier, change, missing):
    repo, record = delivery
    names = {"HEAD": record["reviews"][1]["revision"], "REVIEWED": record["reviews"][0]["revision"]}
    change = json.loads(json.dumps(change))
    for holder in (change, change.get("test") or {}):
        holder.update({key: names[value] for key, value in holder.items() if isinstance(value, str) and value in names})
    _finding(record, identifier).update(change)
    result = check_corrections(repo, record)
    row = next(row for row in result["findings"] if row["id"] == identifier)
    assert result["status"] == "incomplete"
    assert row["status"] == "unknown" and missing in row["missing"], row


def test_duplicate_of_an_open_finding_stays_open(delivery):
    repo, record = delivery
    _finding(record, "fixed")["status"] = None
    result = check_corrections(repo, record)
    assert result["fix_together"] == [{"group": "a.py", "findings": ["fixed", "duplicate"]}]
    _finding(record, "duplicate")["path"] = "b.py"
    assert check_corrections(repo, record)["fix_together"] == result["fix_together"]


def test_duplicate_needs_proof_for_its_own_severity_and_revision(delivery):
    repo, record = delivery
    duplicate = _finding(record, "duplicate")
    duplicate["of"] = "nit"
    row = next(row for row in check_corrections(repo, record)["findings"] if row["id"] == "duplicate")
    assert row["status"] == "unknown" and "`evidence` missing" in row["missing"]

    duplicate.update(of="fixed", path="b.py")
    row = next(row for row in check_corrections(repo, record)["findings"] if row["id"] == "duplicate")
    assert row["status"] == "unknown" and "`fixed_in`" in row["missing"]
    _finding(record, "fixed")["fixed_in"] = ["a.py"]
    assert check_corrections(repo, record)["status"] == "clean"

    duplicate.update(revision=record["reviews"][1]["revision"])
    row = next(row for row in check_corrections(repo, record)["findings"] if row["id"] == "duplicate")
    assert row["status"] == "unknown" and "nothing changed in that file" in row["missing"]


def test_only_commits_count_as_revisions(delivery):
    repo, record = delivery
    tree = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], check=True, capture_output=True, text=True
    ).stdout.strip()
    with pytest.raises(ValueError, match="full commit SHA"):
        check_corrections(repo, {**record, "base": tree})


def test_user_git_settings_cannot_hide_changes(delivery):
    repo, record = delivery
    (repo / "sub").mkdir()
    _commit(repo, {"sub/c.py": "1\n", "b.py": "3\n"})
    link = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "-C", str(repo), "update-index", "--add", "--cacheinfo", f"160000,{link},module"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=CI", "-c", "user.email=ci@local", "commit", "-qm", "submodule"], check=True
    )
    (repo / "notes.txt").write_text("Mine.\n", encoding="utf-8")
    for setting in ("diff.relative=true", "diff.ignoreSubmodules=all", "status.showUntrackedFiles=no"):
        subprocess.run(["git", "-C", str(repo), "config", *setting.split("=")], check=True)
    result = check_corrections(repo / "sub", record)
    assert result["unreviewed_paths"] == ["b.py", "module", "sub/c.py"] and result["untracked"] == ["notes.txt"]


def test_replaced_history_is_ignored(delivery):
    repo, record = delivery
    subprocess.run(["git", "-C", str(repo), "replace", record["base"], "HEAD"], check=True)
    assert check_corrections(repo, {**record, "reviews": []})["unreviewed_paths"] == ["a.py", "b.py"]


def test_inherited_git_variables_cannot_select_another_checkout(delivery, tmp_path: Path, monkeypatch):
    repo, record = delivery
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(repo), str(other)], check=True)
    (repo / "a.py").write_text("3\n", encoding="utf-8")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git/index"))
    assert check_corrections(repo, record)["status"] == "incomplete"


def test_missing_objects_are_not_fetched(delivery, tmp_path: Path):
    repo, record = delivery
    subprocess.run(["git", "-C", str(repo), "config", "uploadpack.allowFilter", "true"], check=True)
    partial = tmp_path / "partial"
    subprocess.run(["git", "clone", "-q", "--filter=tree:0", repo.as_uri(), str(partial)], check=True)

    def packs() -> set[str]:
        return {path.name for path in (partial / ".git/objects").rglob("*") if path.is_file()}

    before = packs()
    with pytest.raises(ValueError, match="in this repository"):
        check_corrections(partial, record)
    assert packs() == before


def test_fix_in_another_file_must_be_named(delivery):
    repo, record = delivery
    _finding(record, "fixed").update(path="b.py", fixed_in=["a.py"])
    assert check_corrections(repo, record)["status"] == "clean"


def test_later_commit_makes_tests_and_reviews_stale(delivery):
    repo, record = delivery
    _commit(repo, {"b.py": "3\n"})
    result = check_corrections(repo, record)
    assert result["unreviewed_paths"] == ["b.py"]
    assert "current commit" in result["findings"][0]["missing"]
    assert any("limit is used up" in step for step in result["next"])
    record["review_cap"] = 3
    assert any("checked once" in step for step in check_corrections(repo, record)["next"])


def test_interrupted_review_uses_the_limit_but_covers_nothing(delivery):
    repo, record = delivery
    record["reviews"][1]["coverage"] = "INCOMPLETE"
    result = check_corrections(repo, record)
    assert result["reviews"] == {"used": 2, "cap": 2} and result["unreviewed_paths"] == ["a.py"]


def test_uncommitted_changes_are_not_clean(delivery):
    repo, record = delivery
    (repo / "notes.txt").write_text("Mine.\n", encoding="utf-8")
    result = check_corrections(repo, record)
    assert result["status"] == "clean" and result["untracked"] == ["notes.txt"]
    (repo / "a.py").write_text("3\n", encoding="utf-8")
    assert check_corrections(repo, record)["next"] == ["Commit your changes. Only committed work is checked."]


def test_passing_test_must_have_run_on_the_exact_commit(delivery):
    repo, record = delivery
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=CI", "-c", "user.email=ci@local", "commit", "-qm", "same", "--allow-empty"],
        check=True,
    )
    result = check_corrections(repo, record)
    assert result["unreviewed_paths"] == [] and "current commit" in result["findings"][0]["missing"]


@pytest.mark.parametrize("counts, signals", [
    ([2, 1, 0], []), ([2, 0, 0], []), ([7], []), ([2, 3], []),
    ([5, 2, 3], ["blocking findings rose from 2 to 3 in round 3"]),
    ([7, 4, 9, 5], ["blocking findings rose from 4 to 9 in round 3"]),
])
def test_redesign_signal_on_recorded_review_histories(tmp_path: Path, counts, signals):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    revisions = [_commit(repo, {"a.py": f"{number}\n"}) for number in range(len(counts))]
    findings = [
        {"id": f"{number}-{index}", "severity": "P1", "path": f"{number}-{index}.py", "revision": revision}
        for number, (revision, count) in enumerate(zip(revisions, counts)) for index in range(count)
    ]
    record = {
        "base": revisions[0], "review_cap": 9, "findings": findings,
        "reviews": [{"revision": revision, "coverage": "COMPLETE"} for revision in revisions],
    }
    result = check_corrections(repo, record)
    assert result["redesign"] == signals
    assert any("Stop patching" in step for step in result["next"]) == bool(signals)


def test_redesign_signal_ignores_unfinished_reviews_duplicates_and_settled_work(delivery):
    repo, record = delivery
    reviewed, head = (review["revision"] for review in record["reviews"])
    settled = {"severity": "P1", "path": "a.py", "status": "declined", "reason": "No.", "evidence": "a.py:1"}

    def signals(*rounds):
        record["reviews"] = [{"revision": revision, "coverage": coverage} for revision, coverage, _ in rounds]
        record["findings"] = [
            {**settled, "id": f"{number}-{index}", "path": f"{number}-{index}.py", "revision": revision}
            for number, (revision, _, count) in enumerate(rounds) for index in range(count)
        ]
        return check_corrections(repo, record)["redesign"]

    first, second = record["base"], reviewed
    assert signals((first, "COMPLETE", 5), (second, "INCOMPLETE", 0), (head, "COMPLETE", 3)) == []
    assert signals((first, "COMPLETE", 5), (second, "COMPLETE", 1), (head, "COMPLETE", 3))
    for finding in record["findings"][-2:]:
        finding.update(status="duplicate", of="2-0")
    assert check_corrections(repo, record)["redesign"] == []

    signals((first, "COMPLETE", 5), (second, "COMPLETE", 1), (head, "COMPLETE", 3))
    result = check_corrections(repo, record)
    assert result["redesign"] and result["status"] == "clean", "A past increase must not block finished work"


def test_returning_cause_or_file_asks_for_a_redesign(delivery):
    repo, record = delivery
    first, second = (copy.deepcopy(_finding(record, "fixed")) for _ in range(2))
    first.update(id="first", root_cause="shell parsing")
    second.update(id="second", root_cause="shell parsing", path="b.py", revision=record["reviews"][1]["revision"])
    record["findings"] = [first, second]
    assert check_corrections(repo, record)["redesign"] == ["root cause 'shell parsing' came back in 2 rounds"]

    second.update(status="duplicate", of="first")
    assert check_corrections(repo, record)["redesign"] == []
    second.update(status="fixed", revision=first["revision"])
    record["reviews"][1]["revision"] = first["revision"]
    assert check_corrections(repo, record)["redesign"] == []


def test_finding_report_is_the_full_list_and_its_gaps_stay_visible(delivery):
    repo, record = delivery
    reviewed = record["reviews"][0]["revision"]
    report = {
        "record_kind": "review_finding_report", "incomplete": False, "coverage": {"status": "complete"},
        "findings": [
            {"finding_id": "fixed", "head": reviewed, "path": "a.py", "severity": "P1"},
            {"finding_id": "forgotten", "head": reviewed, "path": "b.py", "severity": "P2"},
        ],
    }
    result = check_corrections(repo, record, report)
    assert [row["id"] for row in result["findings"] if row["status"] == "unknown"] == ["forgotten"]

    report["findings"].pop()
    assert check_corrections(repo, record, report)["status"] == "clean"
    extra = {"id": "extra", "severity": "P1", "path": "b.py", "revision": reviewed}
    assert check_corrections(repo, {**record, "findings": [*record["findings"], extra]}, report)["status"] == "incomplete"
    with pytest.raises(ValueError, match="unique"):
        check_corrections(repo, {**record, "findings": record["findings"] * 2}, report)
    with pytest.raises(ValueError, match="repeats"):
        check_corrections(repo, record, {**report, "findings": report["findings"] * 2})
    report["incomplete"] = True
    assert any("silence does not mean clean" in step for step in check_corrections(repo, record, report)["next"])


def test_command_line_exit_codes(delivery, tmp_path: Path):
    repo, record = delivery
    path = tmp_path / "record.json"

    def run(text: str, *extra: str) -> subprocess.CompletedProcess[str]:
        path.write_text(text, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "check_corrections.py"), str(path), "--repo", str(repo), *extra],
            capture_output=True, text=True,
        )

    assert run(json.dumps(record)).returncode == 0
    assert run(json.dumps({**record, "reviews": []})).returncode == 1
    for bad in ("", "[]", "{}", json.dumps({**record, "base": "--output=x"}), json.dumps({**record, "review_cap": True})):
        proc = run(bad)
        assert proc.returncode == 2 and proc.stderr.startswith("check_corrections: ") and not proc.stdout
    (tmp_path / "report.json").write_text("null", encoding="utf-8")
    assert run(json.dumps(record), "--findings", str(tmp_path / "report.json")).returncode == 2
