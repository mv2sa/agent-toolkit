"""Offline integrity and export-boundary checks for public failure fixtures."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "benchmarks" / "scripts"))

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
    task_toml = (destination / "task.toml").read_text(encoding="utf-8")
    assert 'environment_mode = "separate"' in task_toml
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
