"""Networkless supervisor. No CLI, account bridge, SDK launcher or file-backed study state."""
import hashlib
import os
from pathlib import Path
import secrets
import select
import signal
import subprocess
import sys
import time
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "candidate"))
from rehearse import SANDBOX
from roles import digest, pack, unpack, seal, require, fields, STOPS, STOP_EXIT_CODES

GRADER = "8bf70334a9cebffe0f1ec364e756ccaffec0d5d175dd8f0d30122e7c1271bf8f"
SCORER = "eb480506fbd9e2a11be9d39be84e8a67c1fe9a3e459fc99d2688d6af85942f7f"
CHANNELS = {
    "author": "traces refs controls",
    "witness": "meta screen verified",
    "privacy": "approved",
    "controls": "checked",
    "keeper": "held ack counts",
    "coordinate": ("preflight startA startB startC sealedA sealedB sealedC validA validB validC "
                   "disagreements inA inB inC predcommit predictions summary"),
}
INPUTS = {
    "witness": "traces", "controls": "controls", "privacy": "screen",
    "keeper": "refs meta commit predictions",
    "coordinate": "held checked approved verified outA outB outC okA okB okC ack",
}
KEYS = {"keeper": "hold compare", "controls": "checks", "privacy": "release",
        "witness": "capture witness", "coordinate": "capture witness release A B C compare"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory():
    return {str(f.relative_to(ROOT)): sha(f.read_bytes()) if f.is_file() else None
            for f in ROOT.rglob("*")}


def count(raw):
    n = unpack(raw)
    require(type(n) is int and 0 <= n <= 24)
    return n


def tag(raw):
    require(type(raw) is str and len(raw) == 64 and bytes.fromhex(raw).hex() == raw)
    return raw


def verify_static(source):
    frozen = ("GRADER.txt", "INTERFACE.md", "PILOT.md", "RUBRIC.md", "RUNTIME.txt",
              "candidate/CONTRACT.md", "candidate/PROTOCOL.md", "candidate/blind.py", "rehearse.py")
    manifest = "".join(f"{source[name]}  {name}\n" for name in frozen)
    require(sha(manifest.encode()) == "bff27f51a77568e4b000f4c20c940b5bc3e2273a23f0d8feae5404e7c44ce525")


STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)


@contextmanager
def stop_handlers(desk):
    # A Python exception during Popen or waitpid can lose the child handle or
    # its status. Only set a flag. Caught dispositions reset on exec, unlike
    # SIG_IGN, and workers must not inherit a blocked cancellation mask.
    def request_stop(signum, frame):
        desk.stopping = True

    require(signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL)
    previous = {}
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    try:
        for sig in STOP_SIGNALS:
            previous[sig] = signal.signal(sig, request_stop)
        signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        for sig, handler in previous.items():
            signal.signal(sig, handler)


class Supervisor:
    def __init__(self, timeout):
        self.until = time.monotonic()+timeout
        self.fds, self.children, self.claims = set(), {}, []
        self.stopping = False
        self.launches = 0
        self.reaped = set()
        self.ports = {role: {} for role in CHANNELS}
        self.progress = {"phase": "preflight"}
        self.preflight_step = "setup"

    def preflight_diagnostics(self):
        """Snapshot allowlisted exit labels before cleanup can kill a dependent role."""
        role_failures = {}
        labels = {code: label for label, code in STOP_EXIT_CODES.items()}
        labels.update({81: "worker runtime failed", 86: "worker validation failed"})
        # EOF on the release pipe can arrive just before the keeper or coordinator
        # exits. Give only those two a short shared window to publish their status.
        settle_until = min(self.until, time.monotonic() + 0.15)
        for role in CHANNELS:
            child = self.children.get(role)
            status = child.poll() if child is not None else None
            if (child is not None and status is None and not self.stopping
                    and self.preflight_step == "await release receipt" and role in ("keeper", "coordinate")):
                left = settle_until - time.monotonic()
                if left > 0:
                    try:
                        status = child.wait(timeout=left)
                    except subprocess.TimeoutExpired:
                        pass
            if status in (None, 0):
                continue
            if role == "author":
                label = "author sink rejected" if status == 82 else "author process failed"
            else:
                label = labels.get(status, "worker process failed")
            role_failures[role] = label
        return {"step": self.preflight_step, "role_failures": role_failures,
                "interrupted": self.stopping, "deadline_elapsed": time.monotonic() >= self.until}

    def pipe(self):
        pair = os.pipe2(os.O_CLOEXEC)
        self.fds.update(pair)
        return pair

    def close(self, fd):
        self.fds.remove(fd)
        os.close(fd)

    def send(self, fd, data):
        self.check_stop()
        require(len(data) <= 4096 and os.write(fd, data) == len(data))
        self.close(fd)

    def check_stop(self):
        if self.stopping:
            raise InterruptedError

    def remaining(self):
        self.check_stop()
        left = self.until-time.monotonic()
        require(left > 0)
        # A non-raising signal handler allows Python to restart blocking calls.
        return min(left, 0.1)

    def receive(self, name):
        fd = self.rx[name]
        result = bytearray()
        while True:
            if not select.select([fd], [], [], self.remaining())[0]:
                continue
            self.check_stop()
            data = os.read(fd, 4097)
            if not data:
                self.close(fd)
                require(result)
                return bytes(result)
            result.extend(data)
            require(len(result) <= 4096)

    def connect(self):
        self.rx, self.tx = {}, {}
        for role, names in CHANNELS.items():
            for name in names.split():
                self.rx[name], self.ports[role][name] = self.pipe()
        for role, names in INPUTS.items():
            for name in names.split():
                if name not in self.rx:
                    self.rx[name], self.tx[name] = self.pipe()
                self.ports[role][name] = self.rx.pop(name)

    def spawn(self, role, files, args, ports, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL):
        require(role not in self.children)
        extra, passed = [], list(ports.values())
        for name, data in files.items():
            fd = os.memfd_create("module", os.MFD_CLOEXEC)
            self.fds.add(fd)
            passed.append(fd)
            require(os.write(fd, data) == len(data))
            os.lseek(fd, 0, 0)
            extra += ["--ro-bind-data", str(fd), "/"+name]
        script = ("import sys,runpy,resource;resource.setrlimit(resource.RLIMIT_CORE,(0,0));"
                  "sys.path.insert(0,'/');runpy.run_path('/main.py',run_name='__main__')")
        cmd = [*SANDBOX[:-4], *extra, *SANDBOX[-4:], "-c", script, *args]
        self.check_stop()
        self.launches += 1
        self.children[role] = subprocess.Popen(cmd, stdin=stdin, stdout=stdout, stderr=subprocess.DEVNULL,
                                                cwd="/", env={}, pass_fds=passed)
        self.check_stop()
        for fd in passed:
            self.close(fd)
        for fd in (stdin, stdout):
            if fd >= 0:
                self.close(fd)

    def wait(self, role):
        while True:
            try:
                require(self.children[role].wait(timeout=self.remaining()) == 0)
                self.check_stop()
                return
            except subprocess.TimeoutExpired:
                continue

    def worker(self, role, program):
        require(self.receive("start"+role) == role.encode())
        self.check_stop()
        self.progress["phase"] = role
        self.claims.append(role)
        self.spawn(role, {"main.py": program}, [], {}, self.rx["in"+role], self.tx["out"+role])
        self.wait(role)
        self.send(self.tx["ok"+role], b"1")
        self.progress["receipts"][role] = tag(self.receive("sealed"+role).decode())
        require(self.receive("valid"+role) == b"1")

    def execute(self, modules):
        self.preflight_step = "connect"
        self.connect()
        keys = {name: secrets.token_hex(32) for names in KEYS.values() for name in names.split()}
        common = {"main.py": (ROOT/"roles.py").read_bytes(),
                  "blind.py": (ROOT/"candidate/blind.py").read_bytes()}
        require(sha(common["blind.py"]) == SCORER)
        grader = (ROOT/"GRADER.txt").read_bytes()
        require(sha(grader) == GRADER and not grader.endswith(b"\n"))
        for role, names in KEYS.items():
            self.preflight_step = "launch " + role
            ports = self.ports[role]
            ports["keys"], sender = self.pipe()
            files = common.copy()
            if role == "privacy":
                files["reviewer.py"] = modules["privacy"]
            if role == "coordinate":
                files["grader"] = grader
            self.spawn(role, files, [role, pack(ports).decode()], ports)
            self.send(sender, pack({name: keys[name] for name in names.split()}))
        ports = self.ports["author"]
        self.preflight_step = "launch author"
        self.spawn("author", {"main.py": (ROOT/"author_pipe.py").read_bytes(),
                              "generator.py": modules["generator"]}, [pack(ports).decode()], ports)
        for role in ("author", "controls", "witness", "privacy"):
            self.preflight_step = "wait " + role
            self.wait(role)
        self.preflight_step = "await release receipt"
        receipts = unpack(self.receive("preflight"))
        fields(receipts, "traces references controls privacy stops")
        require(set(receipts["stops"]) == STOPS and sum(receipts["stops"].values()) == 12)
        require(all(type(n) is int and 1 <= n <= 12 for n in receipts["stops"].values()))
        for name, value in receipts.items():
            if name != "stops":
                tag(value)
        self.progress["receipts"] = receipts
        for role in "AB":
            self.worker(role, modules[role])
        disagreements = count(self.receive("disagreements"))
        self.progress["disagreements"] = disagreements
        if disagreements:
            self.worker("C", modules["C"])
        self.progress["phase"] = "selection"
        prediction_tag = tag(self.receive("predcommit").decode())
        self.progress.update(phase="comparison", predictions=prediction_tag)
        self.send(self.tx["commit"], prediction_tag.encode())
        counts = unpack(self.receive("counts"))
        agreement = unpack(self.receive("summary"))
        self.wait("coordinate")
        self.wait("keeper")
        require(agreement["adjudicated"] == disagreements)
        fields(counts, "correct wrong_outcome wrong_meaning wrong_total wrong_support false_positive missed_positive")
        fields(agreement, "agree adjudicated different_meaning different_support different_total")
        require(all(type(n) is int and 0 <= n <= 24 for group in (counts, agreement) for n in group.values()))
        self.progress.update(phase="complete", counts=counts, agreement=agreement)

    def cleanup(self):
        clean = True
        for fd in list(self.fds):
            try:
                self.close(fd)
            except OSError:
                clean = False
        for child in self.children.values():
            try:
                if child.poll() is None:
                    child.kill()
            except OSError:
                clean = False
        for role, child in self.children.items():
            try:
                status = child.wait(timeout=5)
                if type(status) is not int or status != child.returncode:
                    clean = False
                    continue
                # A cached returncode alone is insufficient. The exact PID
                # must no longer be a running or waitable child of this process.
                try:
                    os.waitpid(child.pid, os.WNOHANG)
                except ChildProcessError:
                    self.reaped.add(role)
                else:
                    clean = False
            except (OSError, subprocess.TimeoutExpired):
                clean = False
        return clean and not self.fds and self.launches == len(self.children) == len(self.reaped)


def run(modules, pins, receipt_key, timeout=30):
    """Single offline run with separately pinned Python modules and a caller-held receipt key."""
    require(sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site)
    require(type(receipt_key) is bytes and len(receipt_key) == 32)
    require(type(timeout) is int and 0 < timeout <= 300)
    modules = dict(modules)
    fields(modules, "generator privacy A B C")
    require(all(type(x) is bytes and 0 < len(x) <= 1 << 20 for x in modules.values()))
    actual = {k: sha(v) for k, v in modules.items()}
    require(actual == pins)
    source, fds = inventory(), set(os.listdir("/proc/self/fd"))
    verify_static(source)
    desk = Supervisor(timeout)
    result = dict(scope="offline", nonce=secrets.token_hex(16), modules=actual,
                  source=digest(source), disposition="stop")
    with stop_handlers(desk):
        try:
            desk.execute(modules)
            result["disposition"] = "matched" if desk.progress["counts"]["correct"] == 24 else "mismatch"
        except (Exception, KeyboardInterrupt):
            if desk.progress["phase"] == "preflight":
                result["preflight"] = desk.preflight_diagnostics()
        finally:
            clean = desk.cleanup()
            try:
                clean = clean and set(os.listdir("/proc/self/fd")) == fds and inventory() == source
            except OSError:
                clean = False
    result.update(**desk.progress, cleanup=clean, attempts=len(desk.claims),
                  launches=desk.launches, reaped=len(desk.reaped))
    if not clean or desk.stopping:
        result["disposition"] = "stop"
    return result, seal(receipt_key, "offline-receipt", result)
