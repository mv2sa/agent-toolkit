"""Data-free pipe rehearsal. No generator, inputs, grader client, votes or case loader."""
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parent
SANDBOX = [
    "/usr/bin/bwrap", "--unshare-all", "--unshare-net", "--die-with-parent",
    "--new-session", "--clearenv", "--ro-bind", "/usr/lib", "/usr/lib",
    "--ro-bind", "/usr/lib64", "/usr/lib64", "--symlink", "usr/lib", "/lib",
    "--symlink", "usr/lib64", "/lib64", "--ro-bind", "/usr/bin/python3", "/python",
    "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/empty",
    "--chdir", "/empty", "--setenv", "HOME", "/tmp", "/python", "-I", "-B", "-S",
]

# Each sandbox receives only its ordered pipe operations, never the routing table.
# 0x01 is a synchronization pulse. EOF or a changed pulse stops the receiver.
STUB = r"""
import os, resource, stat, sys
if (os.listdir('.') or os.listdir('/tmp') or resource.getrlimit(resource.RLIMIT_CORE)!=(0,0)
    or any(os.path.exists(p) for p in ('/home','/var/tmp','/workspace','/root'))):
    sys.exit(10)
ops = [(s[0], int(s[1:])) for s in sys.argv[1:]]
fds = {fd for _,fd in ops}
visible = {i for i in range(3,256) if os.path.exists('/proc/self/fd/'+str(i))}
if visible != fds or any(not stat.S_ISFIFO(os.fstat(i).st_mode) for i in fds):
    sys.exit(11)
for op, fd in ops:
    if op in ('r','i'):
        if os.read(fd,2)!=b'\x01' or os.read(fd,1):
            sys.exit(12)
        if op == 'i':
            os._exit(15)  # Abrupt coordinator loss before any outgoing pulse.
    elif op in ('w','x'):
        os.write(fd, b'\x01' if op=='w' else b'\x00')
    elif op != 'd':
        sys.exit(13)
    os.close(fd)
if any(os.path.exists('/proc/self/fd/'+str(i)) for i in fds) or os.listdir('/tmp'):
    sys.exit(14)
"""


def check(ok):
    if not ok:
        raise RuntimeError("rehearsal failed")


def graph(third):
    # Predeclared branches only. No comparison or adjudication is simulated from data.
    roles = {
        "author": ["wrefs", "wcontrols", "wtraces"],
        "keeper": ["rrefs", "wcommitted", "rpredictions", "waggregate"],
        "controls": ["rcontrols", "wchecked"],
        "verifier": ["rtraces", "wreview"],
        "privacy": ["rreview", "wapproved"],
        "coordinator": ["rcommitted", "rchecked", "rapproved"],
    }
    for slot in ("ABC" if third else "AB"):
        roles[slot] = ["rdeck"+slot, "wreturn"+slot]
        roles["coordinator"] += ["wdeck"+slot, "rreturn"+slot]
    roles["coordinator"] += ["wpredictions", "raggregate"]
    return roles


def exercise(mode):
    roles = graph(mode == "third")
    read = sorted(op[1:] for ops in roles.values() for op in ops if op.startswith("r"))
    write = sorted(op[1:] for ops in roles.values() for op in ops if op.startswith("w"))
    check(read == write and len(read) == len(set(read)))
    check("rrefs" in roles["keeper"] and "rrefs" not in roles["coordinator"])
    pipes, children = {}, {}
    baseline = set(os.listdir("/proc/self/fd"))
    try:
        for name in read:
            pipes[name] = os.pipe2(os.O_CLOEXEC)
        for role, ops in roles.items():
            args, fds = [], []
            for op in ops:
                fd = pipes[op[1:]][int(op[0] == "w")]
                kind = op[0]
                if mode == "tamper" and op == "wapproved":
                    kind = "x"
                if mode == "missing" and op == "wcommitted":
                    kind = "d"
                if mode == "interrupt" and op == "rapproved":
                    kind = "i"
                args.append(kind + str(fd))
                fds.append(fd)
            children[role] = subprocess.Popen(
                [*SANDBOX, "-c", STUB, *args], cwd="/", env={}, pass_fds=fds,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while pipes:
            for fd in pipes.popitem()[1]:
                os.close(fd)
        deadline = time.monotonic() + 10
        codes = {role: p.wait(timeout=max(0, deadline-time.monotonic()))
                 for role, p in children.items()}
    finally:
        for pair in pipes.values():
            for fd in pair:
                os.close(fd)
        for p in children.values():
            if p.poll() is None:
                p.kill()
            p.wait()
        check(all(p.returncode is not None for p in children.values()))
        check(set(os.listdir("/proc/self/fd")) == baseline)
    if mode in ("normal", "third"):
        check(all(code == 0 for code in codes.values()))
    else:
        check(codes["coordinator"] == (15 if mode == "interrupt" else 12))
        check(codes["keeper"] == 12 and codes["A"] == codes["B"] == 12)
        check(all(codes[k] == 0 for k in ("author", "controls", "verifier", "privacy")))
    return len(children)


def inventory():
    return {p.relative_to(ROOT): hashlib.sha256(p.read_bytes()).digest()
            for p in ROOT.rglob("*") if p.is_file()}


def main():
    check(len(sys.argv) == 1 and sys.flags.isolated and sys.flags.dont_write_bytecode)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    before = inventory()
    count = sum(exercise(mode) for mode in ("normal", "third", "tamper", "missing", "interrupt"))
    check(before == inventory())
    print(json.dumps(dict(scope="empty-pipes-only", success_paths=2, expected_stops=3,
                          children_reaped=count, descriptors_restored=True,
                          source_inventory_unchanged=True, study_records=0, dispatches=0),
                     sort_keys=True))


if __name__ == "__main__":
    main()
