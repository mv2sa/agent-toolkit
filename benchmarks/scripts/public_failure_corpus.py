#!/usr/bin/env python3
"""Validate and export the small public-safe engineering failure corpus."""

from __future__ import annotations

import argparse
import ctypes
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import sys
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


class _DuplicateJsonKeyError(ValueError):
    """Raised when JSON input repeats an object member."""


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJsonKeyError("duplicate JSON object key")
        result[key] = value
    return result


def _parse_corpus_json(text: str) -> Any:
    try:
        return json.loads(text, object_pairs_hook=_unique_json_object)
    except _DuplicateJsonKeyError:
        raise CorpusError("corpus: duplicate JSON object key") from None
    except json.JSONDecodeError:
        raise CorpusError("corpus: unreadable or invalid JSON") from None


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
        text = safe_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise CorpusError("corpus: unreadable or invalid JSON") from None
    document = _parse_corpus_json(text)
    return validate_corpus(document)


def _directory_open_flags() -> int:
    if (
        sys.platform != "linux"
        or not hasattr(os, "O_DIRECTORY")
        or not hasattr(os, "O_NOFOLLOW")
        or os.open not in os.supports_dir_fd
    ):
        raise CorpusError("export: safe descriptor-relative publication is unavailable")
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


def _validate_trusted_directory(info: os.stat_result, label: str, uid: int) -> None:
    if not stat.S_ISDIR(info.st_mode):
        raise CorpusError(f"export: {label} must be a real directory")
    if info.st_uid not in {0, uid}:
        raise CorpusError(f"export: {label} owner is not trusted")
    writable = info.st_mode & 0o022
    root_sticky = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
    if writable and not root_sticky:
        raise CorpusError(f"export: {label} is writable by another user")


def _validate_private_directory(
    info: os.stat_result, *, is_destination_parent: bool, uid: int
) -> None:
    if not stat.S_ISDIR(info.st_mode):
        raise CorpusError("export: destination parent chain must contain real directories")
    if info.st_uid != uid or info.st_mode & 0o022:
        raise CorpusError("export: destination parent chain must be private")
    if is_destination_parent and info.st_mode & 0o077:
        raise CorpusError("export: destination parent must be private to the current user")


def _open_directory_chain(root: Path, parent: Path) -> int:
    root_components = root.parts[1:]
    try:
        relative_components = parent.relative_to(root).parts
    except ValueError:
        raise CorpusError("export: destination must be inside the temporary directory") from None
    if not root_components or not relative_components:
        raise CorpusError("export: destination needs a private parent below the temporary root")

    flags = _directory_open_flags()
    uid = os.geteuid()
    current_fd = os.open("/", flags)
    try:
        _validate_trusted_directory(os.fstat(current_fd), "filesystem root", uid)
        for index, component in enumerate(root_components):
            next_fd = os.open(component, flags, dir_fd=current_fd)
            try:
                label = "temporary root" if index == len(root_components) - 1 else "temporary root ancestor"
                _validate_trusted_directory(os.fstat(next_fd), label, uid)
            except BaseException:
                os.close(next_fd)
                raise
            os.close(current_fd)
            current_fd = next_fd
        for index, component in enumerate(relative_components):
            next_fd = os.open(component, flags, dir_fd=current_fd)
            try:
                _validate_private_directory(
                    os.fstat(next_fd),
                    is_destination_parent=index == len(relative_components) - 1,
                    uid=uid,
                )
            except BaseException:
                os.close(next_fd)
                raise
            os.close(current_fd)
            current_fd = next_fd
        result_fd = current_fd
        current_fd = -1
        return result_fd
    finally:
        if current_fd >= 0:
            os.close(current_fd)


def _open_export_parent(destination: Path) -> tuple[int, str, Path, Path]:
    try:
        root = Path(os.path.abspath(tempfile.gettempdir()))
        candidate = Path(destination).expanduser()
        if ".." in candidate.parts:
            raise CorpusError("export: destination must not traverse parent directories")
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = Path(os.path.abspath(candidate))
    except CorpusError:
        raise
    except (OSError, RuntimeError, ValueError):
        raise CorpusError("export: invalid destination path") from None
    if candidate == root or not candidate.is_relative_to(root):
        raise CorpusError("export: destination must be inside the temporary directory")
    parent = candidate.parent
    try:
        parent_fd = _open_directory_chain(root, parent)
    except CorpusError:
        raise
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise CorpusError(
                "export: destination must be inside the temporary directory and not use symlinks"
            ) from None
        raise CorpusError("export: destination parent must exist and be safely accessible") from None
    return parent_fd, candidate.name, root, parent


def _assert_parent_still_pinned(root: Path, parent: Path, parent_fd: int) -> None:
    try:
        current_fd = _open_directory_chain(root, parent)
    except (CorpusError, OSError):
        raise CorpusError("export: destination parent changed during export") from None
    try:
        expected = os.fstat(parent_fd)
        current = os.fstat(current_fd)
        if (current.st_dev, current.st_ino) != (expected.st_dev, expected.st_ino):
            raise CorpusError("export: destination parent changed during export")
    finally:
        os.close(current_fd)


def _create_staging_directory(parent_fd: int) -> tuple[str, int]:
    flags = _directory_open_flags()
    for _ in range(10):
        name = f".public-failure-corpus-{secrets.token_hex(12)}"
        try:
            os.mkdir(name, 0o700, dir_fd=parent_fd)
        except FileExistsError:
            continue
        try:
            stage_fd = os.open(name, flags, dir_fd=parent_fd)
            os.fchmod(stage_fd, 0o700)
            return name, stage_fd
        except BaseException:
            try:
                os.rmdir(name, dir_fd=parent_fd)
            except OSError:
                pass
            raise
    raise CorpusError("export: could not allocate a unique staging directory")


def _mkdir_at(parent_fd: int, name: str, mode: int = 0o755) -> int:
    os.mkdir(name, mode, dir_fd=parent_fd)
    try:
        directory_fd = os.open(name, _directory_open_flags(), dir_fd=parent_fd)
        os.fchmod(directory_fd, mode)
        return directory_fd
    except BaseException:
        try:
            os.rmdir(name, dir_fd=parent_fd)
        except OSError:
            pass
        raise


def _write_at(parent_fd: int, name: str, text: str, *, mode: int = 0o644) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    file_fd = os.open(name, flags, mode, dir_fd=parent_fd)
    with os.fdopen(file_fd, "w", encoding="utf-8") as output:
        output.write(text)
        output.flush()
        os.fchmod(output.fileno(), mode)


def _rename_directory_no_replace(parent_fd: int, stage_name: str, destination_name: str) -> None:
    try:
        renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
    except (AttributeError, OSError):
        raise CorpusError("export: atomic no-replace publication is unavailable") from None
    renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    renameat2.restype = ctypes.c_int
    result = renameat2(
        parent_fd,
        os.fsencode(stage_name),
        parent_fd,
        os.fsencode(destination_name),
        1,
    )
    if result == 0:
        return
    error = ctypes.get_errno()
    if error == errno.EEXIST:
        raise FileExistsError(errno.EEXIST, "destination already exists")
    if error in {errno.ENOSYS, errno.EINVAL, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP)}:
        raise CorpusError("export: atomic no-replace publication is unavailable") from None
    raise OSError(error, os.strerror(error))


def _remove_tree_at(parent_fd: int, name: str) -> None:
    if not shutil.rmtree.avoids_symlink_attacks:
        raise CorpusError("export: safe staging cleanup is unavailable")
    try:
        shutil.rmtree(name, dir_fd=parent_fd)
    except FileNotFoundError:
        pass


def export_partition(
    partition: str,
    destination: Path,
    *,
    corpus_path: Path = DEFAULT_CORPUS,
) -> int:
    if partition not in PARTITIONS:
        raise CorpusError("export: invalid partition")
    parent_fd, destination_name, root, parent = _open_export_parent(destination)
    stage_name: str | None = None
    stage_fd: int | None = None
    try:
        cases = load_corpus(corpus_path)
        selected = [case for case in cases if case["partition"] == partition]
        if not selected:
            raise CorpusError("export: empty partition")

        _assert_parent_still_pinned(root, parent, parent_fd)
        stage_name, stage_fd = _create_staging_directory(parent_fd)
        visible_cases = [
            {"case_id": case["id"], "observations": case["input"]}
            for case in selected
        ]
        expected = {case["id"]: case["expected"] for case in selected}
        hidden_test = """\"\"\"Verifier-only answer-key check.\"\"\"

import json
from pathlib import Path


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def test_exact_answers():
    expected = json.loads(
        Path("/tests/answer-key.json").read_text(encoding="utf-8"),
        object_pairs_hook=_unique_object,
    )
    document = json.loads(
        Path("/workspace/answers.json").read_text(encoding="utf-8"),
        object_pairs_hook=_unique_object,
    )
    assert type(document) is dict and set(document) == {"answers"}
    answers = document["answers"]
    assert type(answers) is dict
    assert answers == expected
"""
        environment_fd = _mkdir_at(stage_fd, "environment")
        try:
            repo_fd = _mkdir_at(environment_fd, "repo")
            try:
                _write_at(
                    repo_fd,
                    "cases.json",
                    json.dumps({"cases": visible_cases}, ensure_ascii=False, indent=2) + "\n",
                )
            finally:
                os.close(repo_fd)
            _write_at(environment_fd, "Dockerfile", DOCKERFILE)
        finally:
            os.close(environment_fd)

        tests_fd = _mkdir_at(stage_fd, "tests")
        try:
            _write_at(tests_fd, "answer-key.json", json.dumps(expected, sort_keys=True, indent=2) + "\n")
            _write_at(tests_fd, "test_hidden.py", hidden_test)
            _write_at(tests_fd, "test.sh", TEST_SCRIPT, mode=0o755)
        finally:
            os.close(tests_fd)
        _write_at(stage_fd, "task.toml", TASK_TOML)
        _write_at(stage_fd, "instruction.md", INSTRUCTION)
        # The published task remains under a private parent, so it needs no
        # group or world access; keep the outer mode at its staging default.
        os.fchmod(stage_fd, 0o700)
        _assert_parent_still_pinned(root, parent, parent_fd)
        _rename_directory_no_replace(parent_fd, stage_name, destination_name)
        stage_name = None
        # Publication relinquishes our staging name. Never remove the
        # destination by name after this point: another operation may have
        # replaced it, so a failed post-publication check must preserve it.
        _assert_parent_still_pinned(root, parent, parent_fd)
        return len(selected)
    except FileExistsError:
        if stage_fd is not None:
            os.close(stage_fd)
            stage_fd = None
        if stage_name is not None:
            _remove_tree_at(parent_fd, stage_name)
            stage_name = None
        raise CorpusError("export: destination already exists") from None
    except CorpusError:
        if stage_fd is not None:
            os.close(stage_fd)
            stage_fd = None
        if stage_name is not None:
            _remove_tree_at(parent_fd, stage_name)
            stage_name = None
        raise
    except OSError:
        if stage_fd is not None:
            os.close(stage_fd)
            stage_fd = None
        if stage_name is not None:
            _remove_tree_at(parent_fd, stage_name)
            stage_name = None
        raise CorpusError("export: task environment could not be written") from None
    finally:
        if stage_fd is not None:
            os.close(stage_fd)
        os.close(parent_fd)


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
