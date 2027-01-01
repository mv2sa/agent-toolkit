#!/usr/bin/env python3
"""Validate and export the small public-safe engineering failure corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
CORPUS_ROOT = BENCH_ROOT / "fixtures"
DEFAULT_CORPUS = BENCH_ROOT / "fixtures" / "public-failure-corpus" / "corpus.json"
PARTITIONS = ("development", "heldout")
CLASS_LABELS = {
    "finding_identity": {"duplicate", "distinct"},
    "repair_coverage": {"incomplete", "complete"},
    "regression_causality": {"regression", "unrelated"},
    "source_completeness": {"unknown", "none"},
    "delivery_window": {"within_window", "outside_window"},
    "contradictory_attribution": {"unknown"},
}
CONTROL_LABELS = {
    "positive": {"duplicate", "incomplete", "regression", "within_window"},
    "negative": {"distinct", "complete", "unrelated", "none", "outside_window"},
    "uncertain": {"unknown"},
}
SOURCE_REF_RE = re.compile(r"mv2sa/\.github#(?:68|83|87)\Z")
RESERVED_INPUT_KEYS = {
    "control",
    "expected",
    "failure_class",
    "partition",
    "source_refs",
}

INSTRUCTION = """Classify each independent record in `/workspace/cases.json`.

Write `/workspace/answers.json` as one JSON object with exactly one `answers` object.
That object must map every `case_id` to exactly one label from this list:
`duplicate`, `distinct`, `incomplete`, `complete`, `regression`, `unrelated`,
`unknown`, `none`, `within_window`, `outside_window`.

Use only the evidence in that record. A missing or truncated source is not proof
that no event occurred. Use the verified pull-request merge day for delivery
windows, not the earlier commit day. If the available evidence is contradictory
or insufficient, return `unknown`.
"""

TASK_TOML = """schema_version = "1.4"
artifacts = ["/workspace/answers.json"]

[environment]
cpus = 1
memory_mb = 1024
storage_mb = 4096
workdir = "/workspace"

[agent]
timeout_sec = 300.0

[verifier]
timeout_sec = 60.0
environment_mode = "separate"
"""

DOCKERFILE = """FROM python:3.12-slim
RUN pip install --no-cache-dir pytest==9.2.0
WORKDIR /workspace
COPY repo/ /workspace/
"""

TEST_SCRIPT = """#!/usr/bin/env bash
set -u
mkdir -p /logs/verifier
cd /tests || exit 1
python3 -I - > /logs/verifier/pytest.log 2>&1 <<'PY'
import sys

import pytest

sys.path.append("/tests")
sys.exit(pytest.main([
    "-q", "-rpfxX", "-p", "no:cacheprovider", "-c", "/dev/null",
    "--rootdir=/tests", "--noconftest", "/tests/test_hidden.py",
]))
PY
rc=$?
if [ "$rc" -eq 0 ] && grep -Eq "^[1-9][0-9]* passed" /logs/verifier/pytest.log; then
    echo 1 > /logs/verifier/reward.txt
else
    echo 0 > /logs/verifier/reward.txt
fi
exit 0
"""


class CorpusError(ValueError):
    """A corpus validation or export error with a safe diagnostic."""


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    return " ".join(normalized.casefold().split())


def _normal_form(value: Any) -> Any:
    if isinstance(value, str):
        return _normalize_text(value)
    if isinstance(value, list):
        return [_normal_form(item) for item in value]
    if isinstance(value, dict):
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise CorpusError("corpus: evidence object keys must be strings")
            normalized_key = _normalize_text(key)
            if normalized_key in normalized:
                raise CorpusError("corpus: ambiguous normalized evidence keys")
            normalized[normalized_key] = _normal_form(item)
        return normalized
    return value


def _input_fingerprint(value: dict[str, Any]) -> str:
    encoded = json.dumps(_normal_form(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _contains_reserved_key(value: Any) -> bool:
    if isinstance(value, dict):
        normalized_reserved_keys = {_normalize_text(key) for key in RESERVED_INPUT_KEYS}
        for key, item in value.items():
            if not isinstance(key, str):
                raise CorpusError("corpus: evidence object keys must be strings")
            if _normalize_text(key) in normalized_reserved_keys or _contains_reserved_key(item):
                return True
        return False
    if isinstance(value, list):
        return any(_contains_reserved_key(item) for item in value)
    return False


def validate_corpus(document: Any) -> list[dict[str, Any]]:
    if not isinstance(document, dict) or set(document) != {"schema_version", "cases"}:
        raise CorpusError("corpus: invalid top-level fields")
    if type(document["schema_version"]) is not int or document["schema_version"] != 1:
        raise CorpusError("corpus: unsupported schema")
    if not isinstance(document["cases"], list):
        raise CorpusError("corpus: unsupported schema")

    cases = document["cases"]
    expected_count = len(CLASS_LABELS) * len(PARTITIONS)
    if len(cases) != expected_count:
        raise CorpusError("corpus: unexpected case count")

    ids: set[str] = set()
    fingerprints: set[str] = set()
    class_partition_counts: dict[tuple[str, str], int] = {}
    partition_controls = {partition: set() for partition in PARTITIONS}
    required_fields = {"id", "partition", "failure_class", "control", "source_refs", "input", "expected"}

    for case in cases:
        if not isinstance(case, dict) or set(case) != required_fields:
            raise CorpusError("corpus: malformed case record")
        case_id = case["id"]
        partition = case["partition"]
        failure_class = case["failure_class"]
        control = case["control"]
        if not isinstance(case_id, str) or not re.fullmatch(r"case-[0-9]{3}", case_id):
            raise CorpusError("corpus: invalid case identifier")
        if case_id in ids:
            raise CorpusError("corpus: duplicate case identifier")
        ids.add(case_id)
        if not isinstance(partition, str) or partition not in PARTITIONS:
            raise CorpusError("corpus: invalid partition")
        if not isinstance(failure_class, str) or failure_class not in CLASS_LABELS:
            raise CorpusError("corpus: invalid failure class")
        if not isinstance(control, str) or control not in CONTROL_LABELS:
            raise CorpusError("corpus: invalid control type")
        if not isinstance(case["expected"], str) or case["expected"] not in CLASS_LABELS[failure_class]:
            raise CorpusError("corpus: invalid expected classification")
        if case["expected"] not in CONTROL_LABELS[control]:
            raise CorpusError("corpus: control conflicts with expected classification")
        if not isinstance(case["input"], dict) or not case["input"]:
            raise CorpusError("corpus: missing model-visible evidence")
        if _contains_reserved_key(case["input"]):
            raise CorpusError("corpus: scoring metadata in model-visible evidence")
        source_refs = case["source_refs"]
        if (
            not isinstance(source_refs, list)
            or not source_refs
            or any(not isinstance(ref, str) or not SOURCE_REF_RE.fullmatch(ref) for ref in source_refs)
        ):
            raise CorpusError("corpus: invalid public provenance reference")

        fingerprint = _input_fingerprint(case["input"])
        if fingerprint in fingerprints:
            raise CorpusError("corpus: normalized evidence reused across cases")
        fingerprints.add(fingerprint)
        class_partition = (failure_class, partition)
        class_partition_counts[class_partition] = class_partition_counts.get(class_partition, 0) + 1
        partition_controls[partition].add(control)

    if set(class_partition_counts) != {
        (failure_class, partition) for failure_class in CLASS_LABELS for partition in PARTITIONS
    } or any(count != 1 for count in class_partition_counts.values()):
        raise CorpusError("corpus: class partitions are incomplete or repeated")
    if any(controls != set(CONTROL_LABELS) for controls in partition_controls.values()):
        raise CorpusError("corpus: each partition needs positive, negative, and uncertain controls")
    return cases


def _resolve_corpus_path(path: Path) -> Path:
    try:
        root = CORPUS_ROOT.resolve(strict=True)
        resolved = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        raise CorpusError("corpus: unreadable or invalid path") from None
    if resolved == root or not resolved.is_relative_to(root) or not resolved.is_file():
        raise CorpusError("corpus: path must be a file under benchmarks/fixtures")
    return resolved


def load_corpus(path: Path = DEFAULT_CORPUS) -> list[dict[str, Any]]:
    safe_path = _resolve_corpus_path(path)
    try:
        document = json.loads(safe_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise CorpusError("corpus: unreadable or invalid JSON") from None
    return validate_corpus(document)


def _resolve_export_destination(destination: Path) -> Path:
    try:
        root = Path(tempfile.gettempdir()).resolve(strict=True)
        candidate = Path(destination).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        if ".." in candidate.parts or candidate.is_symlink():
            raise CorpusError("export: destination must not traverse or use symlinks")
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError):
        raise CorpusError("export: invalid destination path") from None
    if resolved == root or not resolved.is_relative_to(root):
        raise CorpusError("export: destination must be inside the temporary directory")
    _validate_private_export_parent(resolved.parent, root)
    return resolved


def _validate_private_export_parent(parent: Path, root: Path) -> None:
    uid = getattr(os, "getuid", lambda: None)()
    current = parent
    while True:
        try:
            info = current.stat(follow_symlinks=False)
        except OSError:
            raise CorpusError("export: destination parent must already exist") from None
        if not stat.S_ISDIR(info.st_mode):
            raise CorpusError("export: destination parent must be a real directory")
        if current == root:
            if info.st_mode & stat.S_ISVTX:
                return
            if (uid is None or info.st_uid == uid) and not info.st_mode & 0o022:
                return
            raise CorpusError("export: temporary root must be private or sticky")
        if (uid is not None and info.st_uid != uid) or info.st_mode & 0o022:
            raise CorpusError("export: destination parent chain must be private")
        current = current.parent


def _write(path: Path, text: str, *, mode: int = 0o644) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def export_partition(
    partition: str,
    destination: Path,
    *,
    corpus_path: Path = DEFAULT_CORPUS,
) -> int:
    if partition not in PARTITIONS:
        raise CorpusError("export: invalid partition")
    destination = _resolve_export_destination(destination)
    cases = load_corpus(corpus_path)
    selected = [case for case in cases if case["partition"] == partition]
    if not selected:
        raise CorpusError("export: empty partition")

    if destination.exists() or destination.is_symlink():
        raise CorpusError("export: destination already exists")
    try:
        with tempfile.TemporaryDirectory(prefix=".public-failure-corpus-", dir=destination.parent) as temp_name:
            task_root = Path(temp_name)
            visible_cases = [
                {"case_id": case["id"], "observations": case["input"]}
                for case in selected
            ]
            expected = {case["id"]: case["expected"] for case in selected}
            hidden_test = """\"\"\"Verifier-only answer-key check.\"\"\"

import json
from pathlib import Path


def test_exact_answers():
    expected = json.loads(Path("/tests/answer-key.json").read_text(encoding="utf-8"))
    document = json.loads(Path("/workspace/answers.json").read_text(encoding="utf-8"))
    assert type(document) is dict and set(document) == {"answers"}
    answers = document["answers"]
    assert type(answers) is dict
    assert answers == expected
"""
            (task_root / "environment" / "repo").mkdir(parents=True)
            (task_root / "tests").mkdir()
            _write(task_root / "task.toml", TASK_TOML)
            _write(task_root / "instruction.md", INSTRUCTION)
            _write(task_root / "environment" / "Dockerfile", DOCKERFILE)
            _write(
                task_root / "environment" / "repo" / "cases.json",
                json.dumps({"cases": visible_cases}, ensure_ascii=False, indent=2) + "\n",
            )
            _write(
                task_root / "tests" / "answer-key.json",
                json.dumps(expected, sort_keys=True, indent=2) + "\n",
            )
            _write(task_root / "tests" / "test_hidden.py", hidden_test)
            _write(task_root / "tests" / "test.sh", TEST_SCRIPT, mode=0o755)
            os.rename(task_root, destination)
    except CorpusError:
        raise
    except OSError:
        raise CorpusError("export: task environment could not be written") from None
    return len(selected)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate_parser = subparsers.add_parser("validate", help="validate corpus partitions and provenance")
    validate_parser.add_argument(
        "--corpus",
        type=Path,
        default=DEFAULT_CORPUS,
        help="JSON file under benchmarks/fixtures",
    )
    export_parser = subparsers.add_parser("export", help="export exactly one partition as a Harbor task")
    export_parser.add_argument(
        "--corpus",
        type=Path,
        default=DEFAULT_CORPUS,
        help="JSON file under benchmarks/fixtures",
    )
    export_parser.add_argument("--partition", choices=PARTITIONS, required=True)
    export_parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="new task directory under an existing private directory in the temporary root",
    )
    args = parser.parse_args(argv)

    try:
        if args.command == "validate":
            cases = load_corpus(args.corpus)
            print(
                json.dumps(
                    {
                        "ok": True,
                        "case_count": len(cases),
                        "class_count": len(CLASS_LABELS),
                        "partitions": list(PARTITIONS),
                    },
                    sort_keys=True,
                )
            )
        else:
            count = export_partition(args.partition, args.output, corpus_path=args.corpus)
            print(json.dumps({"ok": True, "partition": args.partition, "case_count": count}, sort_keys=True))
    except CorpusError as exc:
        print(str(exc))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
