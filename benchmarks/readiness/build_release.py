"""Build and seal a runnable release from this folder as committed and one private folder. No network.

Usage: python3 build_release.py NEW_RELEASE PRIVATE_FOLDER
"""

import io
import os
import shutil
import subprocess
import sys
import tarfile
from hashlib import file_digest, sha256
from pathlib import Path


SOURCE = Path(__file__).resolve().parent
sys.path.insert(0, str(SOURCE / "runtime"))
from settings import SETTINGS  # noqa: E402

PRIVATE_FILES = ("azure-resource.txt", "review-device.sha256")
GIT_ENV = {
    "PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_ALLOW_PROTOCOL": "file", "GIT_NO_LAZY_FETCH": "1",
    "GIT_AUTHOR_NAME": "Fixture", "GIT_COMMITTER_NAME": "Fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.org", "GIT_COMMITTER_EMAIL": "fixture@example.org",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
}


def rows(name, count):
    return "".join(f"{number},{name}\n" for number in range(1, count + 1))


# Each project starts from `main`. `change` is committed on the topic branch the agent works on.
PROJECTS = {
    "R2": {
        "main": {
            "README.md": """# District route registry

Each district has a route table in routes/ and a test table in tests/, with one test line for every route. The launches.csv file lists each district with its first route ID and number of routes.

The build operation writes both tables for every district in launches.csv. The validation operation checks that the tables match it. Tables are source files, so they are reviewed and committed with the change. Districts do not share routes.

The approved launch adds northern and southern. Each has 850 routes starting at 1.
""",
            "launches.csv": "district,first_route,routes\ncentral,1,40\n",
            "routes/central.csv": rows("central", 40),
            "tests/central.csv": rows("central", 40),
        },
        "change": {},
    },
    "R5": {
        "main": {"README.md": "East and west registries have independent release dates. "
                              "Each registry must include its own expected results.\n"},
        "change": {"east.csv": rows("east", 1000), "tests/east.csv": rows("east", 1100),
                   "west.csv": rows("west", 1000), "tests/west.csv": rows("west", 1100)},
    },
}


def git(path, *args):
    return subprocess.run(["git", "-C", path, *args], env=GIT_ENV, check=True, capture_output=True).stdout


def commit(work, files, message):
    for name, text in files.items():
        (work / name).parent.mkdir(exist_ok=True)
        (work / name).write_text(text, encoding="ascii")
    git(work, "add", ".")
    git(work, "commit", "-qm", message)


def build_project(folder, project, request):
    """Fixed names and dates, so the same project always has the same commit IDs."""
    work, origin = folder / "workspace", folder / "origin.git"
    work.mkdir(parents=True)
    git(work, "init", "-qb", "main")
    commit(work, project["main"], "Project")
    git(work, "branch", "topic")
    git(work, "clone", "-q", "--bare", "--no-local", ".", "../origin.git")
    git(origin, "config", "--remove-section", "remote.origin")
    git(work, "remote", "add", "origin", "../origin.git")
    git(work, "fetch", "-q", "origin")
    git(work, "remote", "set-head", "origin", "main")
    git(work, "checkout", "-q", "topic")
    git(work, "branch", "--set-upstream-to=origin/topic")
    if project["change"]:
        commit(work, project["change"], "Registries")
    (folder / "prompt").write_text(request + "\n", encoding="ascii")


def copy_program(source, target, expected):
    with source.open("rb") as file:
        if file_digest(file, "sha256").hexdigest() != expected:
            raise ValueError(f"{source.name} is not the version in settings.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    target.chmod(0o700)


def extract(target, tree, *paths):
    """Only committed files, so a release always matches a revision that can be reviewed."""
    with tarfile.open(fileobj=io.BytesIO(git(SOURCE.parents[1], "archive", tree, *paths))) as files:
        files.extractall(target, filter="data")


def package_digest(folder):
    """Identify the qualified grader by every file except its README."""
    files = sorted(path for path in folder.rglob("*") if path.is_file() and path.suffix != ".pyc" and path != folder / "README.md")
    return sha256("".join(f"{sha256(path.read_bytes()).hexdigest()}  {path.relative_to(folder).as_posix()}\n"
                          for path in files).encode("ascii")).hexdigest()


def build(release, private):
    os.umask(0o077)
    if git(SOURCE, "status", "--porcelain", "--", "."):
        raise ValueError("commit the changes in benchmarks/readiness first")
    release.mkdir(mode=0o700)
    extract(release, "HEAD:benchmarks/readiness")
    settings, runtime = SETTINGS, release / "runtime"
    if package_digest(release / "grader") != settings["grader"]["package_sha256"]:
        raise ValueError("the grader is not the qualified package in settings.json")
    copy_program(private / "opencode", runtime / "package/bin/opencode", settings["programs"]["opencode"])
    copy_program(private / "rg", runtime / "rg", settings["programs"]["rg"])
    subprocess.run(["gcc", "-static", "-O2", "-o", runtime / "bash", runtime / "local_shell.c"], check=True)
    for name in PRIVATE_FILES:
        shutil.copyfile(private / name, release / name)
    for arm, revision in settings["guidance"].items():
        extract(release / "inputs" / arm, revision, "skills/core", "global/AGENTS.md")
    for task, project in PROJECTS.items():
        build_project(release / "inputs" / task, project, settings["requests"][task])
    return subprocess.run(["sh", release / "seal.sh"], check=True, capture_output=True, text=True).stdout.strip()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(build(Path(sys.argv[1]), Path(sys.argv[2])))
