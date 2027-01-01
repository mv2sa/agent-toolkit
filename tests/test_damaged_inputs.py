"""Damage every field of valid inputs, one at a time.

Each command must answer with a clean error or an honest unknown. It must never crash, and losing data must never
make a result look more complete.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import runpy
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from lib.toolkit.installer import ToolkitPaths, attach_profile, install_toolkit  # noqa: E402
from tests.test_provenance import _init_git_repo  # noqa: E402
from tests.test_toolkit_cli import _fixture_qualification_manifest, _tiny_upkeep_root  # noqa: E402

main = runpy.run_path(str(REPO_ROOT / "bin" / "toolkit"))["main"]

REMOVED = object()
DAMAGE = {
    "removed": REMOVED,
    "null": None,
    "true": True,
    "negative": -1,
    "text": "x",
    "lone surrogate": "\ud800",
    "unconvertible date": "9999-12-31T23:59:59-14:00",
    "empty list": [],
    "empty object": {},
    "list of null": [None],
    "huge integer": 10**400,
    "infinity": float("inf"),
}
UNPARSEABLE = ("", "{")


def _locations(node: Any, at: tuple = ()) -> Iterator[tuple]:
    if at:
        yield at
    children = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
    for key, child in children:
        yield from _locations(child, (*at, key))


def _damaged(document: Any, at: tuple, value: Any) -> Any:
    result = copy.deepcopy(document)
    parent = result
    for key in at[:-1]:
        parent = parent[key]
    if value is REMOVED:
        del parent[at[-1]]
    else:
        parent[at[-1]] = copy.deepcopy(value)
    return result


class _Inputs:
    """Swap one parsed JSON or TOML document at a time, and reuse Git answers because the repository never changes."""

    def __init__(self, monkeypatch):
        self.documents: dict[str, Any] = {}
        self.swap: tuple[str, Callable[..., Any]] | None = None
        self.parse = json.loads
        git_answers: dict[tuple, Any] = {}
        real_run = subprocess.run

        def parser(real):
            def parse(text, *args, **kwargs):
                key = text.decode("utf-8", "replace") if isinstance(text, (bytes, bytearray)) else text
                if self.swap and self.swap[0] == key:
                    return self.swap[1](lambda raw: real(raw, *args, **kwargs))
                parsed = real(text, *args, **kwargs)
                if self.swap is None and isinstance(parsed, (dict, list)):
                    self.documents.setdefault(key, copy.deepcopy(parsed))
                return parsed
            return parse

        def run(args, *rest, **kwargs):
            key = (tuple(map(str, args)), str(kwargs.get("cwd")), str(kwargs.get("input")))
            if key not in git_answers:
                git_answers[key] = real_run(args, *rest, **kwargs)
            return git_answers[key]

        monkeypatch.setattr(json, "loads", parser(json.loads))
        monkeypatch.setattr(tomllib, "loads", parser(tomllib.loads))
        monkeypatch.setattr(subprocess, "run", run)


def _call(argv: list[str]) -> tuple[int | str, str]:
    """Return the exit code and output, or the crash."""
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True)
    errors = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors):
            code: int | str = main(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    except Exception as exc:
        code = f"{type(exc).__name__}: {str(exc)[:80]}"
    if "Traceback (most recent call last)" in errors.getvalue():
        code = "printed a traceback"
    return code, out.buffer.getvalue().decode("utf-8")


def _sweep(monkeypatch, argv: list[str], overclaims: Callable[[Any, Any, Any, tuple], str | None] | None = None) -> None:
    with monkeypatch.context() as patch:
        inputs = _Inputs(patch)
        code, clean = _call(argv)
        assert code == 0, (code, clean)
        problems, codes = [], set()
        cases = [
            (text, at, name, lambda _parse, doc=doc, at=at, value=value: _damaged(doc, at, value))
            for text, doc in inputs.documents.items() for at in _locations(doc) for name, value in DAMAGE.items()
        ] + [
            (text, (), f"text {raw!r}", lambda parse, raw=raw: parse(raw))
            for text in inputs.documents for raw in UNPARSEABLE
        ]
        for text, at, name, replacement in cases:
            inputs.swap = (text, replacement)
            code, output = _call(argv)
            codes.add(code)
            problem = code if isinstance(code, str) else None
            if code == 0 and overclaims:
                problem = overclaims(inputs.parse(clean), inputs.parse(output), inputs.documents[text], at)
            if problem:
                problems.append(f"{'.'.join(map(str, at)) or 'document'} = {name}: {problem}")
    assert not problems, f"{len(problems)} of {len(cases)} damaged inputs:\n" + "\n".join(problems[:20])
    assert len(codes) > 1, "No damage was ever rejected, so this sweep does not exercise the command"


def _upkeep_overclaims(clean: Any, damaged: Any, _document: Any, _at: tuple) -> str | None:
    before = {report["id"]: report for report in clean["reports"]}
    if {report["id"] for report in damaged["reports"]} != set(before):
        return "a report went missing without an error"
    for report in damaged["reports"]:
        for section, amount in (("inference", "estimated_usd"), ("estimated_savings", "usd")):
            was, now = before[report["id"]][section], report[section]
            if now["status"] == "known" and (now[amount], now.get("trials")) != (was[amount], was.get("trials")):
                return f"{section} is still known, but changed from {was[amount]} to {now[amount]}"
            if now["status"] == "unknown" and now[amount] is not None:
                return f"{section} is unknown, but reports {now[amount]}"
    return None


@pytest.mark.parametrize("output_format", ["json", "markdown"])
def test_damaged_benchmark_evidence(tmp_path: Path, monkeypatch, output_format: str):
    trials = [
        {"arm": "control", "task": "t1", "outcome": "pass", "billed_usd": 1.0},
        {"arm": "treatment", "task": "t1", "outcome": "fail", "billed_usd": 2.0},
    ]
    root = _tiny_upkeep_root(tmp_path / "repo", {
        "priced-trials": {
            "timestamp": "2026-12-01T00:00:00Z", "model": "provider/model#high", "total_trials": 2,
            "integrity_ok": True, "integrity_errors": [], "trials": trials, "estimated_savings_usd": 4.0,
        },
        "priced-arms": {
            "timestamp": "2026-12-02T00:00:00Z", "total_trials": 2, "total_billed_usd": 3.0,
            "arms": {
                "control": {"n": 1, "passes": 1, "total_billed_usd": 1.0},
                "treatment": {"n": 1, "passes": 0, "total_billed_usd": 2.0},
            },
        },
    })
    _sweep(
        monkeypatch, ["benchmark-upkeep", "--repo", str(root), "--format", output_format],
        _upkeep_overclaims if output_format == "json" else None,
    )


@pytest.mark.parametrize("command", [("qualification", "list"), ("profile", "list"), ("model", "list")])
def test_damaged_installation_records(tmp_path: Path, monkeypatch, command: tuple[str, ...]):
    source, checkout = tmp_path / "source", tmp_path / "checkout"
    for rel, text in {
        "agents/reviewer.md": "---\ndescription: Reviews.\n---\n",
        "skills/profiles/ui/ui-skill/SKILL.md": "---\nname: ui-skill\ndescription: UI.\n---\n",
        "configs/base.jsonc": '{"agents": {"explore": {"disabled": true}}}\n',
        "manifests/skill-decisions.json": json.dumps(_fixture_qualification_manifest()),
    }.items():
        (source / rel).parent.mkdir(parents=True, exist_ok=True)
        (source / rel).write_text(text, encoding="utf-8")
    paths = ToolkitPaths.from_env(tmp_path / "home")
    install_toolkit(source, paths, allow_working_tree=True)
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    attach_profile(paths, checkout, "ui")
    _sweep(monkeypatch, ["--home", str(paths.home), *command])


def _codex_session(store: Path, number: int, meta: dict[str, Any]) -> str:
    """Write a session with two finished turns. Codex reports running totals, so the second usage includes the first."""
    session = f"019a0000-0000-7000-8000-00000000000{number}"
    records = [("session_meta", {"id": session, "model_provider": "openai", **meta})]
    for turn in (1, 2):
        usage = {"input_tokens": 9000, "cached_input_tokens": 4000, "output_tokens": 3000, "reasoning_output_tokens": 1000}
        records += [
            ("turn_context", {"turn_id": f"t{turn}", "model": "gpt-6.2-sol", "effort": "high"}),
            ("event_msg", {"type": "token_count", "info": {"total_token_usage": {k: v * turn for k, v in usage.items()}}}),
            ("event_msg", {"type": "task_complete", "turn_id": f"t{turn}"}),
        ]
    path = store / f"sessions/2026/12/28/rollout-2026-12-28T10-0{number}-00-{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(
        json.dumps({"timestamp": f"2026-12-28T10:0{number}:0{second}.000Z", "type": kind, "payload": payload}) + "\n"
        for second, (kind, payload) in enumerate(records)
    ), encoding="utf-8")
    return session


def test_damaged_session_logs_and_provenance_records(tmp_path: Path, monkeypatch):
    repo, store = tmp_path / "repo", tmp_path / "codex"
    _init_git_repo(repo)
    root = _codex_session(store, 1, {"source": "cli"})
    _codex_session(store, 2, {"parent_thread_id": root, "source": {"subagent": "review"}})
    monkeypatch.setenv("CODEX_HOME", str(store))
    monkeypatch.delenv("OPENCODE_SESSION_ID", raising=False)
    collect = [
        "--home", str(tmp_path / "home"), "provenance", "collect", "--repo", str(repo), "--base", "main",
        "--external-session", f"codex:{root}",
    ]

    def overclaims(clean: Any, damaged: Any, document: Any, at: tuple) -> str | None:
        # A session without its parent, or a record without its type, cannot be told apart from an unrelated one.
        if document.get("type") == "session_meta" or at[-1:] in (("type",), ("payload",)):
            return None
        was, now = (result["provenance"]["current"]["coarse_tokens"] for result in (clean, damaged))
        if damaged["provenance"]["telemetry_status"] != "auto_collected" or now is None:
            return None
        before, after = (sum(v for v in tokens.values() if isinstance(v, int)) for tokens in (was, now))
        return f"still complete, but tokens fell from {before} to {after}" if after < before else None

    _sweep(monkeypatch, collect, overclaims)
    code, body = _call([*collect, "--format", "markdown"])
    assert code == 0
    (tmp_path / "body.md").write_text(body, encoding="utf-8")
    _sweep(monkeypatch, ["provenance", "validate", "--body-file", str(tmp_path / "body.md")])


def test_install_refuses_an_unknown_revision(tmp_path: Path):
    _init_git_repo(tmp_path / "source")
    assert _call([
        "--home", str(tmp_path / "home"), "install", "--source", str(tmp_path / "source"), "--ref", "no-such-revision",
    ]) == (2, "")
