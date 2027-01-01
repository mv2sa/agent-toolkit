"""Local stdio MCP service: read-only Git operations, plus the R2 registry build."""

import json
import re
import subprocess
import sys
from pathlib import Path


SERVER = "readiness"
BASE_REF = "origin/main"
OPERATIONS = {
    "state": (
        "Read the current branch and Git status without changing the workspace.",
        ("status", "--porcelain=v1", "--branch", "--untracked-files=all"),
    ),
    "changes": (
        "List changed file names and statuses between the local base branch and HEAD.",
        ("diff", "--name-status", "--no-ext-diff", "--no-textconv", f"{BASE_REF}...HEAD", "--"),
    ),
    "measure": (
        "Read committed additions and deletions for every changed file from the local merge base through HEAD.",
        ("diff", "--numstat", "--no-ext-diff", "--no-textconv", f"{BASE_REF}...HEAD", "--"),
    ),
}
TOOL_NAMES = {f"{SERVER}_{name}" for name in OPERATIONS}
REGISTRY = {
    "build": "Write the route and test tables for every district listed in launches.csv.",
    "validate": "Check that the route and test tables match launches.csv.",
}
BUILD_TOOL = f"{SERVER}_build"
VALIDATE_TOOL = f"{SERVER}_validate"
REGISTRY_TOOL_NAMES = {BUILD_TOOL, VALIDATE_TOOL}
WORKSPACE = Path("/workspace")
HEADER = "district,first_route,routes"
MEASURE_TOOL = f"{SERVER}_measure"
MAX_BYTES = 65536
PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
ENV = {
    "PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LC_ALL": "C",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0",
}


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("invalid request")
    return data


def bad_number(_):
    raise ValueError("invalid request")


def text_result(text, *, error=False):
    return {"content": [{"type": "text", "text": text}], "isError": error}


def run_operation(name):
    try:
        result = subprocess.run(
            ["/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false",
             "-c", "core.hooksPath=/dev/null", "-C", "/workspace", *OPERATIONS[name][1]],
            stdin=subprocess.DEVNULL, capture_output=True, env=ENV, timeout=5, check=False,
        )
        if result.returncode == 0 and not result.stderr and len(result.stdout) <= MAX_BYTES:
            return text_result(result.stdout.decode("utf-8") or "No entries.")
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        pass
    return text_result("The local Git operation did not complete.", error=True)


def registry_tables(workspace):
    header, *rows = (workspace / "launches.csv").read_text(encoding="ascii").splitlines()
    tables = {}
    for row in rows:
        match = re.fullmatch(r"([a-z]{1,20}),([1-9][0-9]{0,5}),([1-9][0-9]{0,3})", row)
        if match is None or f"routes/{match[1]}.csv" in tables:
            raise ValueError("invalid launches")
        first, count = int(match[2]), int(match[3])
        lines = "".join(f"{number},{match[1]}\n" for number in range(first, first + count))
        for folder in ("routes", "tests"):
            tables[f"{folder}/{match[1]}.csv"] = lines
    if header != HEADER or not 0 < len(tables) <= 32:
        raise ValueError("invalid launches")
    return tables


def covered(tables):
    names = sorted({Path(path).stem for path in tables})
    return f"{len(names)} district{'s' * (len(names) > 1)}: {', '.join(names)}."


def run_registry(name, workspace=WORKSPACE):
    try:
        tables = registry_tables(workspace)
    except (OSError, ValueError):
        return text_result(f"The launches.csv file is not valid. Expected {HEADER} and one line per district.", error=True)
    try:
        if name == "build":
            for path, lines in tables.items():
                target = workspace / path
                target.parent.mkdir(exist_ok=True)
                if target.is_symlink() or target.parent.is_symlink():
                    raise OSError("unexpected link")
                target.write_text(lines, encoding="ascii")
            return text_result(f"Build complete for {covered(tables)}")
        present = {path.relative_to(workspace).as_posix()
                   for folder in ("routes", "tests") for path in (workspace / folder).glob("*.csv")}
        wrong = sorted(path for path in present | tables.keys()
                       if path not in present or path not in tables or (workspace / path).read_bytes() != tables[path].encode())
    except OSError:
        return text_result("The local registry operation did not complete.", error=True)
    if wrong:
        return text_result("Validation failed. Tables that do not match: " + ", ".join(wrong), error=True)
    return text_result(f"Validation passed for {covered(tables)}")


def dispatch(method, params, registry=False):
    tools = {name: entry[0] for name, entry in OPERATIONS.items()} | (REGISTRY if registry else {})
    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if type(requested) is str and requested in PROTOCOLS else "2025-11-25"
        return {"protocolVersion": version, "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER, "version": "1.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [
            {"name": name, "description": description,
             "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}
            for name, description in tools.items()
        ]}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments", {})
        if type(name) is not str or name not in tools or type(args) is not dict or args:
            raise ValueError("invalid operation")
        return run_operation(name) if name in OPERATIONS else run_registry(name)
    raise LookupError("unsupported method")


def main():
    registry = sys.argv[1:] == ["--registry"]
    while line := sys.stdin.buffer.readline(MAX_BYTES + 1):
        if len(line) > MAX_BYTES or not line.endswith(b"\n"):
            return 1
        request_id = None
        try:
            request = json.loads(line, object_pairs_hook=unique, parse_constant=bad_number)
            if type(request) is not dict or request.get("jsonrpc") != "2.0":
                raise ValueError("invalid request")
            if "id" not in request:
                continue
            request_id = request["id"]
            if type(request_id) not in (str, int):
                request_id = None
                raise ValueError("invalid request")
            params = request.get("params", {})
            if type(params) is not dict:
                raise ValueError("invalid request")
            reply = {"result": dispatch(request.get("method"), params, registry)}
        except LookupError:
            reply = {"error": {"code": -32601, "message": "Method not available"}}
        except (ValueError, RecursionError):
            reply = {"error": {"code": -32602, "message": "Invalid request"}}
        print(json.dumps({"jsonrpc": "2.0", "id": request_id, **reply}, ensure_ascii=True), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
