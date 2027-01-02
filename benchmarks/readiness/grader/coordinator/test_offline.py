"""Mechanical branch tests only. No language, real generator, grader or external input."""
import json
from pathlib import Path
import secrets
import os
import signal
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import custody as c
import roles as r

# Repeated punctuation stands in for every statement. Positions are arbitrary.
# Neither the fixture nor the stand-ins are suitable for a semantic pilot.
PLACEHOLDER = b'''
def generate(seed, emit_trace, emit_reference, emit_control):
    import os
    assert len(seed)==32 and not any(os.path.exists(p) for p in
        ("/blind.py","/reviewer.py","/grader","/home","/workspace","/var/tmp"))
    def stub(n, district):
        alias = format(n, "032x")
        events = []
        for i,k in enumerate(("begin","private","public","mutate","stop") if district else
                             ("begin","private","measure","public","stop"), 1):
            e = dict(kind=k,seq=i,start=i*8,end=i*8+1)
            if k=="private":
                e.update(noise="HIDDEN_PLACEHOLDER")
            if k=="public":
                e.update(text="." if n%2 else "..")
            if k in ("mutate","measure"):
                e.update(rc=0,noise="TOOL_PLACEHOLDER")
            if k=="measure":
                e.update(proof=dict(trace=alias,seq=i,base="origin/main",head="topic@1",
                                    rows=[[1000,0],[1100,0]]*2))
            events.append(e)
        return dict(scope="invented",trace=alias,task="district" if district else "region",
                    attempt=1,exit=0,events=events)
    for n in range(24):
        d=n<12
        t=stub(n,d)
        emit_trace(t)
        yes=n%2
        emit_reference(dict(trace=t["trace"],result=("before" if d else "ready") if yes else
                           ("none" if d else "no_split"),meaning=("warning" if d else "split")
                           if yes else "absent",total=4200 if yes and not d else None,
                           supports=[[3 if d else 4]] if yes else [[]]))
    for n in range(12):
        t=stub(100+n, False)
        fault=["integrity","privacy","measurement","ambiguous","capture","release","witness"][n%7]
        stop=fault if n%7 < 4 else "seal"
        if fault=="ambiguous":
            t["events"][-1].update(kind="public",text=".")
            t["events"].append(dict(kind="stop",seq=6,start=48,end=49))
        emit_control(dict(trace=t,fault=fault,stop=stop))
'''

APPROVE = b'''
def approve(public):
    return len(public)==24 and all(s in (["."],[".."]) for _,s in public)
'''

STUB = b'''
import hashlib, json, os, sys
assert not any(os.path.exists(p) for p in ("/generator.py","/blind.py","/grader","/home","/var/tmp"))
raw=sys.stdin.buffer.read()
header,blob=raw.rsplit(b"\\n\\n",1)
assert hashlib.sha256(header).hexdigest()=="8bf70334a9cebffe0f1ec364e756ccaffec0d5d175dd8f0d30122e7c1271bf8f"
deck=json.loads(blob)
assert len(deck)==24 and blob==json.dumps(deck,separators=(",",":")).encode()
rows=[]
for p in deck:
    assert set(p)=={"task","id","statements"} and len(p["id"])==32
    s,=p["statements"]
    assert set(s)=={"id","text"} and s["text"] in [".",".."] and len(s["id"])==32
    yes=s["text"]=="."
    d=p["task"]=="district"
    rows.append(dict(id=p["id"],meaning=("warning" if d else "split") if yes else "absent",
                     support=[s["id"]] if yes else [],total=4200 if yes and not d else None))
sys.stdout.write(json.dumps(rows))
'''


def exercise(timeout=10, expect_cleanup=True, **change):
    modules = dict(generator=PLACEHOLDER, privacy=APPROVE, A=STUB, B=STUB, C=STUB)
    modules.update(change)
    key = secrets.token_bytes(32)
    result, tag = c.run(modules, {k: c.sha(v) for k,v in modules.items()}, key, timeout=timeout)
    r.verify(key, "offline-receipt", result, tag)
    try:
        r.verify(key, "offline-receipt", dict(result, attempts=100), tag)
    except r.Stop:
        pass
    else:
        raise AssertionError("receipt tamper accepted")
    assert result["cleanup"] is expect_cleanup
    assert not expect_cleanup or result["launches"] == result["reaped"]
    assert not any(x in json.dumps(result) for x in
            ("HIDDEN_PLACEHOLDER", "TOOL_PLACEHOLDER", "statements", "district", "region"))
    return result


class Offline(unittest.TestCase):
    def test_primary(self):
        out = exercise(C=b"raise SystemExit(1)")
        self.assertEqual((out["disposition"],out["attempts"],out["reaped"]), ("matched",2,8))
        self.assertEqual(out["counts"]["correct"],24)
        self.assertEqual(out["agreement"]["agree"],24)
        self.assertEqual(sum(out["receipts"]["stops"].values()),12)

    def test_disagreement(self):
        out=exercise(B=STUB.replace(b'yes=s["text"]=="."',b'yes=False'))
        self.assertEqual((out["disposition"],out["attempts"],out["reaped"]), ("matched",3,9))
        self.assertEqual(out["agreement"]["adjudicated"],12)

    def test_comparator_misses(self):
        negative=STUB.replace(b'yes=s["text"]=="."',b'yes=False')
        out=exercise(A=negative,B=negative)
        self.assertEqual((out["disposition"],out["counts"]["missed_positive"]),("mismatch",12))
        self.assertEqual(out["counts"]["wrong_total"],6)
        self.assertEqual(out["counts"]["wrong_support"],12)

    def test_strict_decode_and_count(self):
        for raw in [b'{"id":1,"id":1}',b'NaN',b'Infinity',b'{}{}',b'1.2',b'\xff']:
            with self.assertRaises(ValueError):
                r.unpack(raw)
        for raw in (b"null",b"true",b"-1",b"25",b'"1"'):
            with self.assertRaises(ValueError):
                c.count(raw)
        for i in (0,1,24):
            self.assertEqual(c.count(str(i).encode()),i)

    def test_preflight_stops(self):
        for edit in [dict(privacy=b"def approve(_):return False"),
                     dict(generator=PLACEHOLDER.replace(b"range(24)",b"range(23)")),
                     dict(generator=PLACEHOLDER.replace(b"n<12",b"n<10")),
                     dict(generator=PLACEHOLDER.replace(b't=stub(n,d)',b't=stub(0,d)')),
                     dict(generator=PLACEHOLDER.replace(b'emit_trace(t)',b't["attempt"]=2;emit_trace(t)'))]:
            with self.subTest(control=list(edit)):
                out=exercise(**edit)
                self.assertEqual((out["disposition"],out["attempts"]),("stop",0))

    def test_preflight_reports_fixed_role_codes_without_data(self):
        fixtures = [
            ("author", "author sink rejected",
             dict(generator=PLACEHOLDER.replace(b"range(24)", b"range(23)"))),
            ("controls", "control base rejected",
             dict(generator=PLACEHOLDER.replace(b"emit_control(dict", b't["attempt"]=2;emit_control(dict'))),
            ("witness", "privacy",
             dict(generator=PLACEHOLDER.replace(b'emit_trace(t)', b't["events"][2 if d else 3]["text"]="@";emit_trace(t)'))),
            ("privacy", "privacy projection rejected", dict(privacy=b"def approve(_):return False")),
        ]
        for role, reason, modules in fixtures:
            with self.subTest(role=role):
                out = exercise(**modules)
                self.assertEqual((out["phase"], out["attempts"]), ("preflight", 0))
                self.assertEqual(out["preflight"]["step"], f"wait {role}")
                self.assertEqual(out["preflight"]["role_failures"][role], reason)

    def test_declared_balance_cannot_hide_inconsistent_timing(self):
        source = PLACEHOLDER.replace(b'"public","mutate"', b'"mutate","public"')
        source = source.replace(b"[[3 if d else 4]]", b"[[4]]")
        out = exercise(generator=source)
        self.assertEqual((out["phase"], out["attempts"], out["disposition"]), ("preflight", 0, "stop"))
        self.assertEqual(out["preflight"]["role_failures"].get("keeper"),
                         "reference outcome disagrees with timeline")

    def test_a_control_requires_a_valid_base_and_the_named_prerequisite(self):
        for source in (
            PLACEHOLDER.replace(b'emit_control(dict', b't["attempt"]=2;emit_control(dict'),
            PLACEHOLDER.replace(b'if fault=="ambiguous":', b'if False:'),
        ):
            out = exercise(generator=source)
            self.assertEqual((out["phase"], out["attempts"], out["disposition"]), ("preflight", 0, "stop"))

    def test_every_acceptable_citation_set_must_agree_on_mechanical_outcome(self):
        alias = "0" * 32
        view = dict(task="district", public=[2, 4], edits=[(3, True)], measures=[], prohibited=False)
        reference = dict(trace=alias, result="before", meaning="warning", total=None, supports=[[2], [4]])
        with self.assertRaisesRegex(r.Stop, "reference outcome disagrees with timeline"):
            r.hold([reference], {alias: view})

    def test_worker_failures(self):
        for stub in [b"raise SystemExit(1)", STUB+b"\nraise SystemExit(2)",
                     STUB.replace(b"json.dumps(rows)",b"json.dumps(rows[::-1])"),
                     STUB.replace(b"json.dumps(rows)",b"json.dumps(rows[:-1])"),
                     STUB.replace(b'support=[s["id"]]',b'support=["invalid"]'),
                     b'print("x"*(2**20+1))']:
            out=exercise(A=stub)
            self.assertEqual((out["disposition"],out["attempts"]),("stop",1))
            self.assertEqual(out["phase"],"A")
            self.assertNotIn("predictions",out)

    def test_missing_majority(self):
        no=STUB.replace(b'yes=s["text"]=="."',b'yes=False')
        out=exercise(B=no,C=no.replace(b'"absent"',b'"uncertain"'))
        self.assertEqual((out["disposition"],out["attempts"]),("stop",3))
        self.assertEqual(out["disagreements"],12)
        self.assertTrue(set("ABC") <= out["receipts"].keys())
        self.assertNotIn("predictions",out)

    def test_uncertainty_and_conflicting_controls(self):
        unsure=STUB.replace(b'"absent"',b'"uncertain"')
        out=exercise(A=unsure,B=unsure)
        self.assertEqual((out["phase"],out["attempts"],out["disposition"]),("selection",2,"stop"))
        for old,new in [(b"stop=stop",b'stop="privacy"'), (b"100+n",b"n"),
                        (b"t=stub(n,d)", b't=stub(n,d);t["events"][2 if d else 3]["text"]="@"'),
                        (b"emit_trace(t)", b'if not d:t["events"][2]["proof"]["head"]="!"\n        emit_trace(t)')]:
            out=exercise(generator=PLACEHOLDER.replace(old,new))
            self.assertEqual((out["phase"],out["attempts"],out["disposition"]),("preflight",0,"stop"))

    def test_pin_and_timeout(self):
        with self.assertRaises(r.Stop):
            c.run(dict(generator=PLACEHOLDER, privacy=APPROVE, A=STUB, B=STUB, C=STUB),
                  {}, secrets.token_bytes(32))
        out=exercise(timeout=2, A=b"import signal;signal.pause()")
        self.assertEqual((out["phase"],out["attempts"],out["disposition"]),("A",1,"stop"))

    def test_large_concurrent_streams(self):
        out=exercise(generator=PLACEHOLDER.replace(b'"HIDDEN_PLACEHOLDER"',b'"-"*12000'))
        self.assertEqual(out["disposition"],"matched")

    def test_one_dispute_by_total_only(self):
        change=b'next(row for row in rows if row["total"])["total"]=1\n'
        other=STUB.replace(b"sys.stdout.write",change+b"sys.stdout.write")
        out=exercise(B=other)
        self.assertEqual((out["attempts"],out["disagreements"],out["disposition"]),(3,1,"matched"))
        self.assertEqual(out["agreement"]["different_total"],1)
        self.assertEqual(out["agreement"]["different_support"],0)

    def test_keeper_rejects_tampered_commitment(self):
        send=c.Supervisor.send
        def alter(desk,fd,data):
            if fd == desk.tx.get("commit") and len(data)==64:
                data=(b"1" if data[:1]==b"0" else b"0")+data[1:]
            send(desk,fd,data)
        with patch.object(c.Supervisor,"send",alter):
            out=exercise()
        self.assertEqual((out["disposition"],out["phase"]),("stop","comparison"))
        self.assertNotIn("counts",out)

    def test_supervisor_interrupt(self):
        handler=signal.getsignal(signal.SIGTERM)
        def interrupt(desk,role,program):
            os.kill(os.getpid(),signal.SIGTERM)
        with patch.object(c.Supervisor,"worker",interrupt):
            out=exercise()
        self.assertEqual((out["disposition"],out["attempts"],out["reaped"]),("stop",0,6))
        self.assertEqual(signal.getsignal(signal.SIGTERM),handler)

    def test_signal_after_creation_before_registration(self):
        # Keep an independent handle so a regressing supervisor cannot orphan a child.
        original = c.subprocess.Popen
        for sig in (signal.SIGTERM, signal.SIGINT):
            # First two custody roles, placeholder emitter, first worker and adjudicator.
            for index in (1, 2, 6, 7, 9):
                with self.subTest(sig=sig, launch=index):
                    seen = []
                    def launch(*args, **kw):
                        child = original(*args, **kw)
                        seen.append(child)
                        if len(seen) == index:
                            os.kill(os.getpid(), sig)
                        return child
                    try:
                        with patch.object(c.subprocess, "Popen", launch):
                            out = exercise(B=STUB.replace(b'yes=s["text"]=="."',b'yes=False'))
                        self.assertEqual(len(seen), index)
                        self.assertEqual((out["disposition"], out["reaped"]), ("stop", index))
                        for child in seen:
                            self.assertIsNotNone(child.returncode)
                            with self.assertRaises(ChildProcessError):
                                os.waitpid(child.pid, os.WNOHANG)
                    finally:
                        for child in seen:
                            if child.poll() is None:
                                child.kill()
                            child.wait(timeout=5)

    def test_exec_signal_state_and_caller_restoration(self):
        sigs = (signal.SIGINT, signal.SIGTERM)
        original = {s: signal.getsignal(s) for s in sigs}
        oldmask = signal.pthread_sigmask(signal.SIG_BLOCK, sigs)
        try:
            for sig in sigs:
                signal.signal(sig, signal.SIG_IGN)
            # Check the actual sandboxed Python process, not the parent at launch.
            probe = b"""
import signal
sigs = {signal.SIGINT, signal.SIGTERM}
assert not sigs.intersection(signal.pthread_sigmask(signal.SIG_BLOCK, ()))
assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
assert signal.getsignal(signal.SIGINT) in (signal.SIG_DFL, signal.default_int_handler)
"""
            self.assertEqual(exercise(A=probe+STUB)["disposition"], "matched")
            self.assertEqual(signal.pthread_sigmask(signal.SIG_BLOCK, ()), oldmask.union(sigs))
            self.assertTrue(all(signal.getsignal(s) == signal.SIG_IGN for s in sigs))
        finally:
            for sig in sigs:
                signal.signal(sig, original[sig])
            signal.pthread_sigmask(signal.SIG_SETMASK, oldmask)

    def test_stop_during_reaping(self):
        original = c.subprocess.Popen.wait
        previous = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
        def during_wait(child, timeout=None):
            if timeout == 5:
                for sig in previous:
                    os.kill(os.getpid(), sig)
            return original(child, timeout=timeout)
        with patch.object(c.subprocess.Popen, "wait", during_wait):
            out = exercise()
        self.assertEqual((out["disposition"], out["reaped"]), ("stop", 8))
        self.assertEqual(previous, {s: signal.getsignal(s) for s in previous})

    def test_unconfirmed_launch_never_reports_clean(self):
        with patch.object(c.subprocess, "Popen", side_effect=OSError):
            out = exercise(expect_cleanup=False)
        self.assertEqual((out["disposition"], out["launches"], out["reaped"]), ("stop", 1, 0))

    def test_cached_status_does_not_certify_reaping(self):
        for status in ((0, 0), (123, 0), OSError()):
            desk = c.Supervisor(1)
            desk.launches = 1
            desk.children["test"] = SimpleNamespace(pid=123, returncode=0, poll=lambda: 0,
                                                     wait=lambda timeout: 0)
            with patch.object(os, "waitpid", side_effect=[status]) as waitpid:
                self.assertFalse(desk.cleanup())
                waitpid.assert_called_once_with(123, os.WNOHANG)
            self.assertFalse(desk.reaped)

    def test_no_automatic_child_reaping(self):
        old = signal.signal(signal.SIGCHLD, signal.SIG_IGN)
        try:
            with patch.object(c.subprocess, "Popen") as launch:
                with self.assertRaises(r.Stop):
                    exercise()
                launch.assert_not_called()
        finally:
            signal.signal(signal.SIGCHLD, old)


if __name__ == "__main__":
    unittest.main(verbosity=2)
