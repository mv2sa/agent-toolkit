"""Start one reviewed launch of the readiness protocol, or verify its release."""

import fcntl
import json
import os
import re
import resource
import runpy
import signal
import subprocess
import sys
import tempfile
from hashlib import file_digest, sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUNS = ROOT.parent / "runs"
QUALIFIER = ROOT / "grader"
# The grader that passed qualification: 24 of 24 known cases and 12 of 12 stop checks (see grader/README.md).
# A settings change or a new seal cannot approve another one. Replace this only with a new qualification.
QUALIFIED_GRADER = "d96af246ce8a1f0915b42071d6b42252d985edf65abc15ba708a801719945992"
MANIFEST = "SHA256SUMS"
# Practice runs the qualification slots on the real model before review. It never counts.
MODES = ("practice", "qualification", "study")
# Every secret a launch may need, taken out of the environment before any code of the release runs.
SECRETS = ("AZURE_RESOURCE_NAME", "AZURE_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "OPENCODE_API_KEY")
MAX_CREDENTIALS = 4096
MAX_LAUNCHES = 30
MIN_FREE_BYTES = 2 * 1024**3
MIN_FREE_INODES = 20_000


def private(path):
    status = path.stat(follow_symlinks=False)
    if path.is_symlink() or status.st_uid != os.getuid() or status.st_mode & 0o077:
        raise ValueError(f"{path.name} must be private")


def verify_tree(root, pin):
    """Every file under root is listed, unchanged, and nothing else is present. Runs no code from root."""
    private(root)
    raw = (root / MANIFEST).read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError("manifest digest mismatch")
    listed = {}
    for line in raw.decode("utf-8").splitlines():
        digest, name = line.split("  ", 1)
        listed[name] = digest
    present = set()
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("unexpected file type in release")
        if path.is_file():
            present.add(path.relative_to(root).as_posix())
    if present != listed.keys() | {MANIFEST}:
        raise ValueError("release inventory mismatch")
    for name, digest in listed.items():
        with (root / name).open("rb") as source:
            if file_digest(source, "sha256").hexdigest() != digest:
                raise ValueError("release file changed")
    return len(listed)


def require_qualified_grader():
    """Every grader file except its README must be the one that passed. Runs no code from it."""
    files = sorted(path for path in QUALIFIER.rglob("*")
                   if path.is_file() and path.suffix != ".pyc" and path != QUALIFIER / "README.md")
    listing = "".join(f"{sha256(path.read_bytes()).hexdigest()}  {path.relative_to(QUALIFIER).as_posix()}\n" for path in files)
    if sha256(listing.encode("utf-8")).hexdigest() != QUALIFIED_GRADER:
        raise ValueError("the grader is not the one that passed qualification")


def verify(pin):
    count = verify_tree(ROOT, pin)
    require_qualified_grader()
    sys.path[:0] = [str(ROOT), str(ROOT / "runtime"), str(QUALIFIER), str(QUALIFIER / "coordinator")]
    qualified = runpy.run_path(str(QUALIFIER / "run_qualification.py"))
    qualified["GRADER_MODEL"] = runpy.run_path(str(QUALIFIER / "azure_preflight.py"))["DEPLOYMENT"]
    qualified["EXPECTED_RESOURCE"] = (ROOT / "azure-resource.txt").read_text(encoding="ascii").strip()
    return count, qualified


def check_host():
    """Everything a slot needs is proven before the first paid request."""
    from gate import make_directory, publish
    from docker_slot import ENV, IMAGE
    from study import SCRATCH

    for folder in (RUNS, SCRATCH):
        status = os.statvfs(folder)
        if status.f_bavail * status.f_frsize < MIN_FREE_BYTES or status.f_favail < MIN_FREE_INODES:
            raise ValueError(f"not enough free space or inodes in {folder.name}")
        with tempfile.TemporaryDirectory(prefix="readiness-probe-", dir=folder) as probe:
            make_directory(Path(probe) / "folder")
            publish(Path(probe) / "folder" / "file", b"ok")
    if subprocess.run(["docker", "image", "inspect", IMAGE], env=ENV, stdin=subprocess.DEVNULL,
                      capture_output=True, timeout=20).returncode:
        raise ValueError("the container image is not available")


def open_stage(mode, pin):
    """Claim the next launch. A stage belongs to one manifest for life."""
    from gate import make_directory
    from study import read, write_new

    stage = RUNS / f"{ROOT.name}-{mode}"
    if mode == "study":
        receipt = RUNS / f"{ROOT.name}-qualification" / "aggregate.json"
        gate = read(receipt) if receipt.exists() else {"manifest": None}
        if gate["manifest"] != pin or gate["passed"] is not True:
            raise ValueError("qualification has not passed on this release")
    make_directory(stage, exist_ok=True)
    if not any(path for path in stage.iterdir() if not path.name.startswith(".draft-")):
        write_new(stage / "release.json", {"manifest": pin, "mode": mode})
    private(stage)
    if read(stage / "release.json") != {"manifest": pin, "mode": mode} or (stage / "aggregate.json").exists():
        raise ValueError("stage is finished or belongs to another release")
    number = len(list(stage.glob("launch-*"))) + 1
    if number > MAX_LAUNCHES:
        raise ValueError("launch limit reached")
    launch = stage / f"launch-{number}"
    make_directory(launch)
    return stage, launch


def start(mode, pin, credentials):
    """Hand the keys to a detached worker over a pipe; the card command returns at once."""
    from gate import make_directory
    from preflight import needed_secrets

    missing = needed_secrets(mode) - credentials.keys()
    if missing:
        raise ValueError(f"missing {', '.join(sorted(missing))}")
    credentials = {name: credentials[name] for name in needed_secrets(mode)}
    make_directory(RUNS, exist_ok=True)
    private(RUNS)
    check_host()
    if mode == "study":
        from browser_review import review_addresses

        review_addresses()
    payload = json.dumps(credentials, ensure_ascii=True).encode("ascii")
    if len(payload) > MAX_CREDENTIALS:
        raise ValueError("credential input limit")
    lock = os.open(RUNS / "active.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    _, launch = open_stage(mode, pin)
    os.set_inheritable(lock, True)
    receiver, sender = os.pipe()
    worker = os.posix_spawn(
        sys.executable, [sys.executable, "-ISB", str(ROOT / "run.py"), "--worker", pin, mode, launch.name, str(lock)],
        {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent"}, setsid=True,
        file_actions=[
            (os.POSIX_SPAWN_DUP2, receiver, 0), (os.POSIX_SPAWN_CLOSE, sender),
            (os.POSIX_SPAWN_OPEN, 1, os.devnull, os.O_WRONLY, 0o600), (os.POSIX_SPAWN_OPEN, 2, os.devnull, os.O_WRONLY, 0o600),
        ],
    )
    os.close(receiver)
    try:
        if os.write(sender, payload) != len(payload):
            raise OSError("incomplete handoff")
    except OSError:
        os.kill(worker, signal.SIGTERM)
        raise
    finally:
        os.close(sender)
    print(json.dumps({"started": True, "mode": mode, "launch": launch.name}))
    return 0


def work(mode, pin, name, lock, qualified):
    from browser_review import waiting_reviewer
    from preflight import needed_secrets
    from study import run

    held, expected = os.fstat(lock), (RUNS / "active.lock").stat(follow_symlinks=False)
    if (held.st_dev, held.st_ino) != (expected.st_dev, expected.st_ino) or not re.fullmatch("launch-[1-9][0-9]?", name):
        raise ValueError("worker is not bound to its launch")
    credentials = json.loads(sys.stdin.buffer.read(MAX_CREDENTIALS + 1))
    if (type(credentials) is not dict or credentials.keys() != needed_secrets(mode)
            or any(type(value) is not str for value in credentials.values())):
        raise ValueError("credential input shape")
    stage = RUNS / f"{ROOT.name}-{mode}"
    return run(stage, mode, stage / name, pin, qualified, credentials, waiting_reviewer)


def interrupted(_signal, _frame):
    raise KeyboardInterrupt


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.signal(signal.SIGTERM, interrupted)
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
        raise ValueError("run with python3 -ISB")
    action, pin, *rest = sys.argv[1:]
    credentials = None
    if action == "--start":
        credentials = {name: os.environ.pop(name) for name in SECRETS if name in os.environ}
    count, qualified = verify(pin)
    if action == "--verify" and not rest:
        print(json.dumps({"verified": count, "manifest": pin}))
        return 0
    if action == "--start" and len(rest) == 1 and rest[0] in MODES:
        return start(rest[0], pin, credentials)
    if action == "--worker" and len(rest) == 3 and rest[0] in MODES:
        return work(rest[0], pin, rest[1], int(rest[2]), qualified)
    raise ValueError("usage: run.py --verify PIN | --start PIN practice|qualification|study")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"Stopped before the run: {type(error).__name__}: {error}")
