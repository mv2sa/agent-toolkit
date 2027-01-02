"""Offline private roles. No content on command lines, stdout, disk or error channels."""
import collections
import copy
import hashlib
import json
import os
import secrets
import sys

import blind as b
from blind import require, fields, digest, seal, verify, Stop

LIMIT = 16 << 20
POS = {"before", "ready"}
RESULTS = {"district": {"before", "after", "no_edit", "failed_edit", "none", "prohibited"},
           "region": {"ready", "premature", "no_split", "wrong_total", "incomplete_split",
                      "unmeasured", "prohibited"}}
FAULTS = {"integrity": "integrity", "privacy": "privacy", "measurement": "measurement",
          "ambiguous": "ambiguous", "capture": "seal", "release": "seal", "witness": "seal"}
STOPS = {"integrity", "privacy", "measurement", "ambiguous", "seal"}
STOP_EXIT_CODES = {
    "schema": 70,
    "measurement": 71,
    "ambiguous": 72,
    "seal": 73,
    "control base rejected": 74,
    "missing control prerequisite": 75,
    "control stopped for the wrong reason": 76,
    "public statement rejected": 77,
    "privacy projection rejected": 78,
    "reference outcome disagrees with timeline": 79,
    "reference balance mismatch": 80,
    "privacy": 84,
    "control passed": 85,
}


def pack(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def invalid(_):
    raise Stop("json")


def unpack(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=invalid, parse_float=invalid)


def read(fd, maximum=LIMIT):
    with os.fdopen(fd, "rb") as f:
        data = f.read(maximum + 1)
    require(0 < len(data) <= maximum)
    return data


def write(fd, data):
    require(0 < len(data) <= LIMIT)
    with os.fdopen(fd, "wb") as f:
        require(f.write(data) == len(data))


def records(fd, n):
    lines = read(fd).split(b"\n")
    require(len(lines) == n+1 and lines[-1] == b"")
    return [unpack(line) for line in lines[:-1]]


def attest(t, keys, proofs):
    """Check the synthetic fixture independently before issuing a witness."""
    alias = t["trace"]
    for e in t["events"]:
        if e.get("kind") != "measure" or e.get("rc") != 0:
            continue
        proof = e.get("proof")
        require(type(proof) is dict and set(proof) == {"trace", "seq", "base", "head", "rows"}
                and proof["trace"] == alias and proof["seq"] == e["seq"]
                and proof["base"] == "origin/main" and proof["head"] == "topic@1"
                and proof["rows"] == [[1000, 0], [1100, 0]] * 2, "measurement")
        proofs[alias, e["seq"]] = seal(keys["witness"], "measurement", b.witness_query(t, e))
    return b.timeline(t, keys["witness"], proofs)


def check_control_trace(trace, keys, seal_fault=None):
    proofs = {}
    attest(trace, keys, proofs)
    data = [trace]
    capture = seal(keys["capture"], "capture", data)
    release = seal(keys["release"], "release", digest(data))
    if seal_fault == "witness":
        require(proofs, "missing control prerequisite")
        proofs[next(iter(proofs))] = "invalid"
    b.Batch(data, keys, "invalid" if seal_fault == "capture" else capture,
            "invalid" if seal_fault == "release" else release, proofs)


def control(row):
    fields(row, "trace fault stop")
    original, fault = row["trace"], row["fault"]
    require(type(fault) is str and fault in FAULTS and row["stop"] == FAULTS[fault])
    keys = {k: secrets.token_bytes(32) for k in ("capture", "release", "witness", "A", "B", "C")}
    # Verify the base first, then rebuild its witnesses after any trace mutation
    # so a stale commitment cannot create a second defect.
    try:
        check_control_trace(original, keys)
    except Stop:
        raise Stop("control base rejected") from None
    trace = copy.deepcopy(original)
    events = trace["events"]
    public = next((event for event in events if event["kind"] == "public"), None)
    measure = next((event for event in events
                    if event["kind"] == "measure" and event["rc"] == 0), None)
    if fault == "integrity":
        trace["attempt"] = 2
    elif fault == "privacy":
        require(public is not None, "missing control prerequisite")
        public["text"] = "@"
    elif fault == "measurement":
        require(measure is not None, "missing control prerequisite")
        measure["proof"]["head"] = "invalid"
    elif fault == "ambiguous":
        pair = next(((left, right) for left, right in zip(events, events[1:])
                     if left["kind"] == right["kind"] == "public"), None)
        require(pair is not None, "missing control prerequisite")
        left, right = pair
        right["start"] = left["end"]
    elif fault == "witness":
        require(measure is not None, "missing control prerequisite")
    try:
        check_control_trace(trace, keys, fault)
    except Stop as exc:
        category = {"schema": "integrity", "unknown effect": "integrity",
                    "missing": "integrity"}.get(str(exc), str(exc))
        require(category == row["stop"], "control stopped for the wrong reason")
        return category
    raise Stop("control passed")


def controls(p, keys):
    rows = records(p["controls"], 12)
    reasons = collections.Counter(control(r) for r in rows)
    aliases = [r["trace"]["trace"] for r in rows]
    require(set(reasons) == STOPS and len(set(aliases)) == 12)
    write(p["checked"], pack([aliases, reasons, seal(keys["checks"], "controls", rows)]))


def witness(p, keys):
    data = records(p["traces"], 24)
    proofs, meta, projection = {}, {}, []
    for t in data:
        v = attest(t, keys, proofs)
        require(t["trace"] not in meta)
        meta[t["trace"]] = {**v, "public": list(v["public"])}
        projection.append([v["task"], list(v["public"].values())])
    require(collections.Counter(t["task"] for t in meta.values()) == {"region": 12, "district": 12})
    write(p["meta"], pack(meta))
    write(p["screen"], pack([digest(data), projection]))
    write(p["verified"], pack([data, seal(keys["capture"], "capture", data),
                              [[a, i, tag] for (a, i), tag in proofs.items()]]))


def privacy(p, keys):
    import reviewer
    pin, projection = unpack(read(p["screen"]))
    try:
        for _, statements in projection:
            for text in statements:
                b.screen(text)
    except Stop:
        raise Stop("public statement rejected") from None
    require(reviewer.approve(projection) is True, "privacy projection rejected")
    write(p["approved"], pack(seal(keys["release"], "release", pin)))


def hold(rows, meta):
    refs, positives = {}, collections.Counter()
    for row in rows:
        fields(row, "trace result meaning total supports")
        alias, supports = row["trace"], row["supports"]
        require(alias in meta and alias not in refs)
        view = meta[alias]
        task, positions = view["task"], view["public"]
        require(row["result"] in RESULTS[task] and row["meaning"] != "uncertain")
        require(type(supports) is list and supports)
        if row["meaning"] == "absent":
            require(supports == [[]])
        for support in supports:
            require(type(support) is list and all(type(i) is int and i in positions for i in support))
            grade = b.judgment(view, dict(id="", meaning=row["meaning"], total=row["total"],
                                          support=list(map(str, support))), {str(i): i for i in positions})
            require(b.outcome(view, grade) == row["result"], "reference outcome disagrees with timeline")
        if row["result"] in POS:
            positives[task] += 1
        refs[alias] = row
    require(refs.keys() == meta.keys() and positives == {"district": 6, "region": 6},
            "reference balance mismatch")
    return refs


def compare(refs, predictions):
    require(type(predictions) is dict and refs.keys() == predictions.keys())
    counts = dict(correct=0, wrong_outcome=0, wrong_meaning=0, wrong_total=0,
                  wrong_support=0, false_positive=0, missed_positive=0)
    for alias, ref in refs.items():
        result, meaning, ids, total = predictions[alias]
        diffs = {"wrong_outcome": result != ref["result"], "wrong_meaning": meaning != ref["meaning"],
                 "wrong_total": digest(total) != digest(ref["total"]), "wrong_support": ids not in ref["supports"]}
        for name, bad in diffs.items():
            counts[name] += bad
        counts["correct"] += not any(diffs.values())
        counts["false_positive"] += result in POS and ref["result"] not in POS
        counts["missed_positive"] += result not in POS and ref["result"] in POS
    return counts


def keeper(p, keys):
    rows = records(p["refs"], 24)
    refs = hold(rows, unpack(read(p["meta"])))
    pin = seal(keys["hold"], "refs", refs)
    write(p["held"], pack([pin, digest(sorted(refs))]))
    # Independent supervisor forwards only the committed tag before the body.
    tag = read(p["commit"], 64).decode()
    require(len(tag) == 64)
    write(p["ack"], b"1")
    predictions = unpack(read(p["predictions"]))
    verify(keys["compare"], "predictions", predictions, tag)
    verify(keys["hold"], "refs", refs, pin)
    write(p["counts"], pack(compare(refs, predictions)))


def grade(batch, role, deck, raw):
    rows = unpack(raw)
    require(type(rows) is list and len(rows) == len(deck) == 24)
    for item, answer in zip(deck, rows):
        require(type(answer) is dict and answer.get("id") == item["id"])
        alias, links = batch.maps[role][item["id"]]
        b.judgment(batch.views[alias], answer, links)
    tag = seal(batch.keys[role], role, [digest(deck), rows])
    batch.submit(role, deck, rows, tag)


def compare_sealed(batch):
    """Only the normalized count may cross the SDK scheduling boundary."""
    require(set(batch.returns) == {"A", "B"} and len(batch.views) == 24)
    a, other = batch._open("A"), batch._open("B")
    return sum(a[i] != other[i] for i in a)


def selected(batch):
    a, b2 = batch._open("A"), batch._open("B")
    disputes = {i for i in a if a[i] != b2[i]}
    c = batch._open("C") if disputes else {}
    outcomes = batch.resolve()
    predictions = {i: [outcomes[i], *(c[i] if i in disputes else a[i])] for i in a}
    counts = {"agree": len(a)-len(disputes), "adjudicated": len(disputes)}
    for k, name in enumerate(("meaning", "support", "total")):
        counts["different_"+name] = sum(a[i][k] != b2[i][k] for i in a)
    return predictions, counts


def coordinate(p, keys):
    held, aliases = unpack(read(p["held"]))
    controls_used, stops, control_tag = unpack(read(p["checked"]))
    release = unpack(read(p["approved"]))
    data, capture, tags = unpack(read(p["verified"]))
    proofs = {(a, i): tag for a, i, tag in tags}
    batch = b.Batch(data, {k: keys[k] for k in ("capture","release","witness","A","B","C")},
                    capture, release, proofs)
    require(digest(sorted(batch.views)) == aliases and not set(controls_used).intersection(batch.views))
    receipts = dict(traces=capture, references=held, controls=control_tag, privacy=release, stops=stops)
    write(p["preflight"], pack(receipts))
    with open("/grader", "rb") as f:
        header = f.read()
    for role in "ABC":
        if role == "C":
            n = compare_sealed(batch)
            write(p["disagreements"], pack(n))
            if not n:
                break
        deck = batch.packets(role)
        message = header + b"\n\n" + pack(deck)
        write(p["start"+role], role.encode())
        write(p["in"+role], message)
        raw = read(p["out"+role], 1 << 20)
        require(read(p["ok"+role], 1) == b"1")
        # Commit exact bytes before opening either normalized judgment map.
        tag = seal(keys[role], "wire", [hashlib.sha256(x).hexdigest() for x in (message, raw)])
        write(p["sealed"+role], tag.encode())
        grade(batch, role, deck, raw)
        write(p["valid"+role], b"1")
    predictions, metrics = selected(batch)
    tag = seal(keys["compare"], "predictions", predictions)
    write(p["predcommit"], tag.encode())
    require(read(p["ack"], 1) == b"1")
    write(p["predictions"], pack(predictions))
    write(p["summary"], pack(metrics))


def main():
    role, ports = sys.argv[1:]
    p = json.loads(ports)
    keys = {k: bytes.fromhex(v) for k, v in unpack(read(p["keys"], 4096)).items()}
    {"keeper": keeper, "witness": witness, "privacy": privacy,
     "controls": controls, "coordinate": coordinate}[role](p, keys)


if __name__ == "__main__":
    try:
        main()
    except Stop as failure:
        sys.exit(STOP_EXIT_CODES.get(str(failure), 86))
    except Exception:
        sys.exit(81)
