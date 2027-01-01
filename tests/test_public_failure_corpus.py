"""Offline integrity and export-boundary checks for public failure fixtures."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest
from harbor.models.task.config import TaskOS
from harbor.trial.artifact_handler import ArtifactHandler

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "benchmarks" / "scripts"))

import public_failure_corpus as corpus_module  # noqa: E402
from public_failure_corpus import (  # noqa: E402
    CLASS_LABELS,
    CorpusError,
    DEFAULT_CORPUS,
    export_partition,
    load_corpus,
    validate_corpus,
)


def test_corpus_has_disjoint_classified_partitions_and_controls():
    cases = load_corpus()

    assert len(cases) == 12
    assert len({case["failure_class"] for case in cases}) == 6
    assert {case["failure_class"] for case in cases} == set(CLASS_LABELS)
    assert {case["partition"] for case in cases} == {"development", "heldout"}
    for partition in ("development", "heldout"):
        selected = [case for case in cases if case["partition"] == partition]
        assert len(selected) == 6
        assert {case["control"] for case in selected} == {"positive", "negative", "uncertain"}
        assert len({case["id"] for case in selected}) == 6


@pytest.mark.parametrize("partition", ["development", "heldout"])
def test_export_contains_one_partition_but_not_scoring_metadata(tmp_path: Path, partition: str):
    destination = tmp_path / partition
    assert export_partition(partition, destination) == 6
    assert destination.stat().st_mode & 0o777 == 0o700
    visible = json.loads((destination / "environment/repo/cases.json").read_text(encoding="utf-8"))
    source_cases = load_corpus()
    expected_cases = [case for case in source_cases if case["partition"] == partition]

    expected_visible = [
        {"case_id": case["id"], "observations": case["input"]}
        for case in expected_cases
    ]
    assert visible == {"cases": expected_visible}
    exported_text = (destination / "environment/repo/cases.json").read_text(encoding="utf-8")
    expected_key = {
        case["id"]: case["expected"]
        for case in expected_cases
    }
    answer_key = json.loads((destination / "tests/answer-key.json").read_text(encoding="utf-8"))
    assert answer_key == expected_key
    assert not (destination / "environment/repo/answer-key.json").exists()
    for case in expected_cases:
        for ref in case["source_refs"]:
            assert ref not in exported_text
    dockerfile = (destination / "environment/Dockerfile").read_text(encoding="utf-8")
    copy_lines = [line for line in dockerfile.splitlines() if line.startswith("COPY ")]
    assert copy_lines == ["COPY repo/ /workspace/"]
    task = tomllib.loads((destination / "task.toml").read_text(encoding="utf-8"))
    assert task["verifier"]["environment_mode"] == "separate"
    assert task["artifacts"] == ["/workspace/answers.json"]
    assert not (destination / "environment/repo/test_hidden.py").exists()
    assert (destination / "tests/test_hidden.py").is_file()
    assert (destination / "tests/test.sh").stat().st_mode & 0o111
    assert "python3 -I" in (destination / "tests/test.sh").read_text(encoding="utf-8")


def test_exported_partitions_do_not_share_case_ids_or_inputs(tmp_path: Path):
    development = tmp_path / "development"
    heldout = tmp_path / "heldout"
    export_partition("development", development)
    export_partition("heldout", heldout)

    dev_cases = json.loads((development / "environment/repo/cases.json").read_text(encoding="utf-8"))["cases"]
    heldout_cases = json.loads((heldout / "environment/repo/cases.json").read_text(encoding="utf-8"))["cases"]
    assert {item["case_id"] for item in dev_cases}.isdisjoint({item["case_id"] for item in heldout_cases})
    assert {json.dumps(item["observations"], sort_keys=True) for item in dev_cases}.isdisjoint(
        {json.dumps(item["observations"], sort_keys=True) for item in heldout_cases}
    )


def test_normalized_duplicate_input_is_rejected_across_partitions():
    document = json.loads(DEFAULT_CORPUS.read_text(encoding="utf-8"))
    heldout = next(case for case in document["cases"] if case["partition"] == "heldout")
    development = next(case for case in document["cases"] if case["partition"] == "development")

    def change_case_and_spacing(value):
        if isinstance(value, str):
            return f" \t{value.swapcase()}\n "
        if isinstance(value, list):
            return [change_case_and_spacing(item) for item in value]
        if isinstance(value, dict):
            return {key: change_case_and_spacing(item) for key, item in value.items()}
        return value

    heldout["input"] = change_case_and_spacing(development["input"])

    with pytest.raises(CorpusError, match="normalized evidence reused"):
        validate_corpus(document)


def test_normalized_duplicate_dictionary_keys_are_rejected_across_partitions():
    document = json.loads(DEFAULT_CORPUS.read_text(encoding="utf-8"))
    heldout = next(case for case in document["cases"] if case["partition"] == "heldout")
    development = next(case for case in document["cases"] if case["partition"] == "development")

    def change_key_case(value):
        if isinstance(value, dict):
            return {key.swapcase(): change_key_case(item) for key, item in value.items()}
        if isinstance(value, list):
            return [change_key_case(item) for item in value]
        return value

    heldout["input"] = change_key_case(development["input"])

    with pytest.raises(CorpusError, match="normalized evidence reused"):
        validate_corpus(document)


def test_json_corpus_decoder_rejects_duplicate_object_keys():
    with pytest.raises(CorpusError, match="duplicate JSON object key"):
        corpus_module._parse_corpus_json('{"schema_version":1,"schema_version":1}')


def test_ambiguous_normalized_dictionary_keys_are_rejected():
    document = json.loads(DEFAULT_CORPUS.read_text(encoding="utf-8"))
    document["cases"][0]["input"]["marker"] = "first"
    document["cases"][0]["input"]["MARKER"] = "second"

    with pytest.raises(CorpusError, match="ambiguous normalized evidence keys"):
        validate_corpus(document)


def test_reserved_model_visible_key_is_rejected_case_insensitively():
    document = json.loads(DEFAULT_CORPUS.read_text(encoding="utf-8"))
    document["cases"][0]["input"]["Expected"] = "duplicate"

    with pytest.raises(CorpusError, match="scoring metadata"):
        validate_corpus(document)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda doc: doc["cases"][0].update(expected="unknown"), "invalid expected classification"),
        (lambda doc: doc["cases"][0]["input"].update(expected="duplicate"), "scoring metadata"),
        (lambda doc: doc["cases"][0].update(source_refs=["private/path"]), "invalid public provenance"),
        (lambda doc: doc["cases"].pop(), "unexpected case count"),
    ],
)
def test_invalid_corpus_fails_closed(mutate, message: str):
    document = json.loads(DEFAULT_CORPUS.read_text(encoding="utf-8"))
    mutate(document)

    with pytest.raises(CorpusError, match=message):
        validate_corpus(document)


def test_export_refuses_existing_destination(tmp_path: Path):
    destination = tmp_path / "already-there"
    destination.mkdir()

    with pytest.raises(CorpusError, match="destination already exists"):
        export_partition("development", destination)


def test_load_corpus_rejects_paths_outside_fixture_root(tmp_path: Path):
    external_corpus = tmp_path / "corpus.json"
    external_corpus.write_text(DEFAULT_CORPUS.read_text(encoding="utf-8"), encoding="utf-8")

    with pytest.raises(CorpusError, match="under benchmarks/fixtures"):
        load_corpus(external_corpus)


def test_export_rejects_destination_escape_from_temp_root(tmp_path: Path, monkeypatch):
    temp_root = tmp_path / "temporary"
    temp_root.mkdir()
    temp_root.chmod(0o700)
    monkeypatch.setattr(corpus_module.tempfile, "gettempdir", lambda: str(temp_root))
    outside = tmp_path / "outside"
    outside.mkdir()

    with pytest.raises(CorpusError, match="inside the temporary directory"):
        export_partition("development", outside / "task")
    with pytest.raises(CorpusError, match="must not traverse"):
        export_partition("development", temp_root / ".." / "escaped")
    (temp_root / "linked-outside").symlink_to(outside, target_is_directory=True)
    with pytest.raises(CorpusError, match="inside the temporary directory"):
        export_partition("development", temp_root / "linked-outside" / "task")
    shared_parent = temp_root / "shared"
    shared_parent.mkdir(mode=0o770)
    shared_parent.chmod(0o770)
    with pytest.raises(CorpusError, match="parent chain must be private"):
        export_partition("development", shared_parent / "task")
    private_parent = temp_root / "private"
    private_parent.mkdir(mode=0o700)
    assert export_partition("development", private_parent / "task") == 6
    assert not (outside / "task").exists()
    assert not (tmp_path / "escaped").exists()


def test_export_rejects_foreign_owned_sticky_temp_root():
    foreign_sticky_root = SimpleNamespace(
        st_mode=stat.S_IFDIR | stat.S_ISVTX | 0o777,
        st_uid=os.geteuid() + 1,
    )

    with pytest.raises(CorpusError, match="owner is not trusted"):
        corpus_module._validate_trusted_directory(foreign_sticky_root, "temporary root", os.geteuid())


def test_export_rejects_replaceable_ancestor_above_temp_root(tmp_path: Path, monkeypatch):
    unsafe_ancestor = tmp_path / "unsafe-ancestor"
    unsafe_ancestor.mkdir(mode=0o770)
    unsafe_ancestor.chmod(0o770)
    temp_root = unsafe_ancestor / "temporary"
    temp_root.mkdir(mode=0o700)
    private_parent = temp_root / "private"
    private_parent.mkdir(mode=0o700)
    monkeypatch.setattr(corpus_module.tempfile, "gettempdir", lambda: str(temp_root))

    with pytest.raises(CorpusError, match="writable by another user"):
        export_partition("development", private_parent / "task")


def test_export_parent_replacement_before_staging_fails_and_cleans_pinned_tree(
    tmp_path: Path, monkeypatch
):
    temp_root = tmp_path / "temporary"
    temp_root.mkdir(mode=0o700)
    parent = temp_root / "private"
    parent.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    moved_parent = temp_root / "private-moved"
    monkeypatch.setattr(corpus_module.tempfile, "gettempdir", lambda: str(temp_root))
    original_create = corpus_module._create_staging_directory

    def replace_then_create(parent_fd: int):
        parent.rename(moved_parent)
        parent.symlink_to(outside, target_is_directory=True)
        return original_create(parent_fd)

    monkeypatch.setattr(corpus_module, "_create_staging_directory", replace_then_create)
    with pytest.raises(CorpusError, match="parent changed during export"):
        export_partition("development", parent / "task")

    assert list(outside.iterdir()) == []
    assert list(moved_parent.iterdir()) == []


def test_export_parent_replacement_during_publication_preserves_competing_directory(
    tmp_path: Path, monkeypatch
):
    temp_root = tmp_path / "temporary"
    temp_root.mkdir(mode=0o700)
    parent = temp_root / "private"
    parent.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    moved_parent = temp_root / "private-moved"
    monkeypatch.setattr(corpus_module.tempfile, "gettempdir", lambda: str(temp_root))
    original_publish = corpus_module._rename_directory_no_replace

    def replace_then_publish(parent_fd: int, stage_name: str, destination_name: str):
        parent.rename(moved_parent)
        parent.symlink_to(outside, target_is_directory=True)
        original_publish(parent_fd, stage_name, destination_name)
        published = moved_parent / destination_name
        shutil.rmtree(published)
        competitor = moved_parent / destination_name
        competitor.mkdir(mode=0o700)
        (competitor / "sentinel.txt").write_text("keep me", encoding="utf-8")

    monkeypatch.setattr(corpus_module, "_rename_directory_no_replace", replace_then_publish)
    with pytest.raises(CorpusError, match="parent changed during export"):
        export_partition("development", parent / "task")

    assert list(outside.iterdir()) == []
    assert sorted(path.name for path in moved_parent.iterdir()) == ["task"]
    assert (moved_parent / "task/sentinel.txt").read_text(encoding="utf-8") == "keep me"


def test_export_cleans_pinned_staging_after_parent_swap_during_write_failure(
    tmp_path: Path, monkeypatch
):
    temp_root = tmp_path / "temporary"
    temp_root.mkdir(mode=0o700)
    parent = temp_root / "private"
    parent.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    moved_parent = temp_root / "private-moved"
    monkeypatch.setattr(corpus_module.tempfile, "gettempdir", lambda: str(temp_root))
    original_write = corpus_module._write_at
    replaced = False

    def replace_then_fail(parent_fd: int, name: str, text: str, *, mode: int = 0o644):
        nonlocal replaced
        if not replaced:
            replaced = True
            parent.rename(moved_parent)
            parent.symlink_to(outside, target_is_directory=True)
            raise OSError("injected write failure")
        return original_write(parent_fd, name, text, mode=mode)

    monkeypatch.setattr(corpus_module, "_write_at", replace_then_fail)
    with pytest.raises(CorpusError, match="could not be written"):
        export_partition("development", parent / "task")

    assert list(outside.iterdir()) == []
    assert list(moved_parent.iterdir()) == []


def test_export_preserves_destination_created_before_atomic_publication(
    tmp_path: Path, monkeypatch
):
    temp_root = tmp_path / "temporary"
    temp_root.mkdir(mode=0o700)
    parent = temp_root / "private"
    parent.mkdir(mode=0o700)
    monkeypatch.setattr(corpus_module.tempfile, "gettempdir", lambda: str(temp_root))
    original_publish = corpus_module._rename_directory_no_replace
    competitor_identity: tuple[int, int] | None = None

    def create_competitor_then_publish(parent_fd: int, stage_name: str, destination_name: str):
        nonlocal competitor_identity
        os.mkdir(destination_name, mode=0o700, dir_fd=parent_fd)
        info = os.stat(destination_name, dir_fd=parent_fd, follow_symlinks=False)
        competitor_identity = (info.st_dev, info.st_ino)
        return original_publish(parent_fd, stage_name, destination_name)

    monkeypatch.setattr(corpus_module, "_rename_directory_no_replace", create_competitor_then_publish)
    with pytest.raises(CorpusError, match="destination already exists"):
        export_partition("development", parent / "task")

    info = (parent / "task").stat(follow_symlinks=False)
    assert competitor_identity == (info.st_dev, info.st_ino)
    assert list((parent / "task").iterdir()) == []
    assert sorted(path.name for path in parent.iterdir()) == ["task"]


def test_delivery_window_cases_distinguish_commit_and_merge_times():
    cases = {case["id"]: case for case in load_corpus()}
    development = cases["case-009"]
    heldout = cases["case-010"]

    development_commit_day = development["input"]["follow_up"]["commit_day"]
    development_merge_day = development["input"]["follow_up"]["pull_request_merge_day"]
    development_window = development["input"]["window_days"]
    assert 0 <= development_commit_day <= development_merge_day <= development_window
    target = datetime.fromisoformat(
        heldout["input"]["target_merge_at"].replace("Z", "+00:00")
    )
    commit = datetime.fromisoformat(
        heldout["input"]["follow_up"]["commit_at"].replace("Z", "+00:00")
    )
    merge = datetime.fromisoformat(
        heldout["input"]["follow_up"]["pull_request_merge_at"].replace("Z", "+00:00")
    )
    window = timedelta(days=heldout["input"]["window_days"])
    assert timedelta(0) <= commit - target <= window
    assert target <= commit < merge
    assert merge - target > window


def test_generated_verifier_rewards_valid_answers_and_rejects_duplicate_keys(tmp_path: Path):
    task_root = tmp_path / "task"
    export_partition("development", task_root)
    tests_dir = tmp_path / "tests"
    workspace_dir = tmp_path / "workspace"
    logs_dir = tmp_path / "logs" / "verifier"
    bin_dir = tmp_path / "bin"
    tests_dir.mkdir()
    workspace_dir.mkdir()
    bin_dir.mkdir()

    answer_key = json.loads(
        (task_root / "tests/answer-key.json").read_text(encoding="utf-8")
    )
    (tests_dir / "answer-key.json").write_text(
        json.dumps(answer_key), encoding="utf-8"
    )
    hidden_test = (task_root / "tests/test_hidden.py").read_text(encoding="utf-8")
    hidden_test = hidden_test.replace(
        'Path("/tests/answer-key.json")',
        f"Path({str(tests_dir / 'answer-key.json')!r})",
    )
    hidden_test = hidden_test.replace(
        'Path("/workspace/answers.json")',
        f"Path({str(workspace_dir / 'answers.json')!r})",
    )
    (tests_dir / "test_hidden.py").write_text(hidden_test, encoding="utf-8")

    test_script = (task_root / "tests/test.sh").read_text(encoding="utf-8")
    test_script = test_script.replace("/logs/verifier", str(logs_dir))
    test_script = test_script.replace("/tests", str(tests_dir))
    runner = tmp_path / "run-test.sh"
    runner.write_text(test_script, encoding="utf-8")
    python_wrapper = bin_dir / "python3"
    python_wrapper.write_text(
        '#!/bin/sh\nexec "$PYTHON_EXECUTABLE" "$@"\n',
        encoding="utf-8",
    )
    python_wrapper.chmod(0o755)
    environment = os.environ.copy()
    environment["PYTHON_EXECUTABLE"] = sys.executable
    environment["PATH"] = f"{bin_dir}{os.pathsep}{environment['PATH']}"

    def reward_for(answer_text: str) -> str:
        (workspace_dir / "answers.json").write_text(answer_text, encoding="utf-8")
        result = subprocess.run(
            ["bash", str(runner)],
            check=False,
            capture_output=True,
            text=True,
            env=environment,
        )
        assert result.returncode == 0
        return (logs_dir / "reward.txt").read_text(encoding="utf-8").strip()

    assert reward_for(json.dumps({"answers": answer_key})) == "1"
    first_case, correct_answer = next(iter(answer_key.items()))
    duplicate_pairs = [
        f"{json.dumps(first_case)}:{json.dumps('wrong')}",
        f"{json.dumps(first_case)}:{json.dumps(correct_answer)}",
        *(
            f"{json.dumps(case_id)}:{json.dumps(answer)}"
            for case_id, answer in list(answer_key.items())[1:]
        ),
    ]
    duplicate_answer = '{"answers":{' + ",".join(duplicate_pairs) + "}}"
    assert reward_for(duplicate_answer) == "0"


def test_uncertain_attribution_case_contains_complete_conflicting_evidence():
    case = next(case for case in load_corpus() if case["id"] == "case-012")

    assert case["expected"] == "unknown"
    assert case["input"]["source_status"] == "complete"
    assert len(case["input"]["evidence"]) == 2
    assert "before change-h" in case["input"]["evidence"][0]
    assert "attributes that same failure" in case["input"]["evidence"][1]


def test_declared_answer_artifact_reaches_separate_verifier(tmp_path: Path):
    task_root = tmp_path / "task"
    export_partition("development", task_root)
    task = tomllib.loads((task_root / "task.toml").read_text(encoding="utf-8"))
    agent_root = tmp_path / "agent"
    verifier_root = tmp_path / "verifier"
    answer_path = agent_root / "workspace" / "answers.json"
    answer_path.parent.mkdir(parents=True)
    answer_path.write_text('{"answers":{"case-001":"distinct"}}\n', encoding="utf-8")

    class FakeEnvironment:
        os = TaskOS.LINUX

        def __init__(self, root: Path):
            self.root = root

        def is_path_mounted(self, source: str, target: Path) -> bool:
            return False

        async def service_is_dir(self, source: str, *, service=None, user=None) -> bool:
            return (self.root / source.lstrip("/")).is_dir()

        async def service_download_file(self, *, source_path: str, target_path: Path, service=None):
            shutil.copyfile(self.root / source_path.lstrip("/"), target_path)

        async def service_download_dir(self, *, source_dir: str, target_dir: Path, service=None):
            shutil.copytree(self.root / source_dir.lstrip("/"), target_dir, dirs_exist_ok=True)

        async def ensure_dirs(self, paths: list[str], *, chmod: bool = False):
            for path in paths:
                (self.root / path.lstrip("/")).mkdir(parents=True, exist_ok=True)

        async def upload_file(self, *, source_path: Path, target_path: str):
            target = self.root / target_path.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_path, target)

    handler = ArtifactHandler(
        artifacts=task["artifacts"],
        logger=logging.getLogger("public-failure-corpus-test"),
    )
    collected = tmp_path / "collected-artifacts"

    async def transfer():
        await handler.download_artifacts(
            FakeEnvironment(agent_root),
            collected,
            source_artifacts_dir=PurePosixPath("/logs/artifacts"),
        )
        await handler.upload_artifacts(
            FakeEnvironment(verifier_root),
            collected,
            source_artifacts_dir=PurePosixPath("/logs/artifacts"),
            target_artifacts_dir=PurePosixPath("/logs/artifacts"),
        )

    asyncio.run(transfer())
    assert (verifier_root / "workspace" / "answers.json").read_text(encoding="utf-8") == (
        '{"answers":{"case-001":"distinct"}}\n'
    )
