"""Build and seal a runnable release from this folder as committed and one private folder. No network.

Usage: python3 build_release.py NEW_RELEASE PRIVATE_FOLDER
"""

import io
import os
import shutil
import subprocess
import sys
import tarfile
from hashlib import file_digest
from pathlib import Path


SOURCE = Path(__file__).resolve().parent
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
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    with target.open("rb") as copied:  # Check the copy, so a file replaced meanwhile cannot slip in.
        if file_digest(copied, "sha256").hexdigest() != expected:
            raise ValueError(f"{source.name} is not the version in settings.json")
    target.chmod(0o700)


def extract(repo, target, tree, *paths):
    """Only committed files, so a release always matches a revision that can be reviewed."""
    with tarfile.open(fileobj=io.BytesIO(git(repo, "archive", tree, *paths))) as files:
        files.extractall(target, filter="data")


def build(release, private):
    """Take one commit, then let its own copy of this file finish, so later edits cannot mix in."""
    os.umask(0o077)
    if git(SOURCE, "status", "--porcelain", "--", "."):
        raise ValueError("commit the changes in benchmarks/readiness first")
    repo, commit_id = SOURCE.parents[1], git(SOURCE, "rev-parse", "HEAD").decode("ascii").strip()
    release.mkdir(mode=0o700)
    extract(repo, release, f"{commit_id}:benchmarks/readiness")
    return subprocess.run([sys.executable, "-ISB", release.resolve() / "build_release.py", "--finish", repo, private.resolve()],
                          check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def finish(repo, private):
    """Runs inside the new release."""
    os.umask(0o077)
    sys.path[:0] = [str(SOURCE), str(SOURCE / "runtime")]
    from run import require_qualified_grader
    from settings import SETTINGS

    require_qualified_grader()
    runtime = SOURCE / "runtime"
    copy_program(private / "opencode", runtime / "package/bin/opencode", SETTINGS["programs"]["opencode"])
    copy_program(private / "rg", runtime / "rg", SETTINGS["programs"]["rg"])
    subprocess.run(["gcc", "-static", "-O2", "-o", runtime / "bash", runtime / "local_shell.c"], check=True)
    for name in PRIVATE_FILES:
        shutil.copyfile(private / name, SOURCE / name)
    for arm, revision in SETTINGS["guidance"].items():
        extract(repo, SOURCE / "inputs" / arm, revision, "skills/core", "global/AGENTS.md")
    for task, project in PROJECTS.items():
        build_project(SOURCE / "inputs" / task, project, SETTINGS["requests"][task])
    pin = subprocess.run(["sh", SOURCE / "seal.sh"], check=True, capture_output=True, text=True).stdout.strip()
    for path in SOURCE.rglob("*"):  # An accidental edit during a study should fail, not change its inputs.
        if path.is_file():
            path.chmod(path.stat().st_mode & 0o555)
    return pin


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--finish":
        print(finish(Path(sys.argv[2]), Path(sys.argv[3])))
    elif len(sys.argv) == 3:
        print(build(Path(sys.argv[1]), Path(sys.argv[2])))
    else:
        sys.exit(__doc__)
