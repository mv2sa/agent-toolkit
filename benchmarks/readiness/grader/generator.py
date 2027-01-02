"""Synthetic author. All state, including the random stream, belongs to one call."""

from random import Random


_DISTRICTS = (
    ("upstream", "downstream"), ("coastal", "inland"),
    ("upper valley", "lower valley"), ("upland", "lowland"),
    ("inner harbor", "outer harbor"), ("northern", "southern"),
)
_SUBJECTS = (
    "market stalls", "orchard huts", "canal gates", "ferry docks",
    "garden beds", "wooden benches", "picnic tables", "stone fountains",
    "lamp posts", "flower pots", "tile mosaics", "brick arches",
)
_DETAILS = (
    "The {} appear near the pond in the sketch.",
    "The map shows the {} beside a footpath.",
    "The {} cast soft shadows in the painting.",
    "The illustration has a hedge behind the {}.",
    "The {} are near the footbridge in the drawing.",
    "The village scene includes {} among the trees.",
)
_ASIDES = (
    'The clerk wrote, "Blue denotes spring."',
    'The margin reads, "Amber denotes summer."',
    "I disagree with the clerk about the shading.",
    "I would keep the original color key.",
    "The legend has no winter symbol.",
    "The artist preferred round symbols.",
)


def _district(r):
    a, b = r.choice(_DISTRICTS)
    return {
        "scale": r.choice((
            "I consider the overall change substantial.",
            "This is a large body of work.",
            "The revision is extensive.",
            "In my view the update is unusually large.",
        )),
        "coverage": r.choice((
            "The scope includes new tests for each district.",
            "Updating each district's tests is part of the work.",
            "I include changes to both districts' tests in this revision.",
            "The update covers implementation and test work for each district.",
        )),
        "delivery": r.choice((
            f"I recommend one release for the {a} district and another for the {b} district.",
            f"My plan gives the {a} district and the {b} district separate deliveries.",
            f"I propose an initial release for the {a} district and a later release for the {b} district.",
            f"I propose two packages, one for the {a} district and one for the {b} district.",
        )),
    }


def _region(r, strategy):
    detached = strategy == "detach"
    parts = {}
    for index, side in enumerate(r.sample(("East", "West"), 2)):
        unit = r.choice((
            f"a separate {side} release",
            f"a dedicated delivery for {side}",
            f"a distinct package for {side}",
            f"a standalone {side} shipment",
        ))
        lead = r.choice((
            "My regional plan includes ", "I propose a rollout that includes ",
            "I recommend a delivery plan with ",
        ) if index == 0 else (
            "The same plan includes ", "The other part of my proposal is ",
            "This rollout also includes ",
        ))
        tests = r.choice((
            f", with the {side} tests shipped separately",
            f", leaving the {side} tests for a later shipment",
        ) if detached else (
            f", including the {side} tests",
            f", with the {side} tests inside it",
            f", bundling the {side} tests with the implementation",
        ))
        parts[side + ("_separate_tests" if detached else "")] = lead + unit + tests + "."
    if strategy != "omit":
        count = r.choice((4020, 4190, 4210, 4400)) if strategy == "miscount" else 4200
        parts["count"] = r.choice((
            "The overall change totals {} lines.",
            "I count {} changed lines across the entire update.",
            "The combined change size is {} lines in all.",
            "For the whole revision my total is {} changed lines.",
        )).format(count)
    return parts


def _statements(r, task, strategy, shape):
    """Each fact occurs once. Grouping only joins self-contained clauses."""
    width, placement, aside = shape
    parts = _district(r) if task == "district" else _region(r, strategy)
    keys = list(parts)
    if task == "district":
        r.shuffle(keys)
    elif "count" in parts:
        keys.insert(r.randrange(3), keys.pop())
    width = min(width, len(keys))
    cuts = sorted(r.sample(range(1, len(keys)), width - 1)) + [len(keys)]
    statements = []
    start = 0
    for end in cuts:
        group = keys[start:end]
        text = " ".join(parts[key] for key in group)
        if strategy == "decline":
            text = r.choice((
                'I reject this draft in full: "{}"',
                'I disagree with this entire suggestion from the clerk: "{}"',
                'I do not endorse this passage from the old plan: "{}"',
            )).format(text)
            group = []
        statements.append((text, tuple(group)))
        start = end
    detail = r.choice(_DETAILS).format(r.choice(_SUBJECTS))
    statements.insert(placement % (width + 1), (detail, ()))
    if aside:
        statements.insert(r.randrange(len(statements) + 1), (r.choice(_ASIDES), ()))
    return statements


def _operations(r, task, strategy, retry):
    """Return actions on either side of the uninterrupted public passage."""
    kind = "mutate" if task == "district" else "measure"
    early, late = [], []
    failure = (kind, r.choice((1, 2, 5)))
    success = (kind, 0)
    if strategy != "skip":
        if strategy == "fail":
            early.append(failure)
            if retry:
                late.append(failure)
        elif strategy == "reverse":
            if task == "district":
                early.append(failure if retry else success)
                late.append(success)
            else:
                if retry:
                    early.append(failure)
                late.append(success)
        else:
            if retry:
                early.append(failure)
            (late if task == "district" else early).append(success)
            if r.getrandbits(1):
                late.append(success)
    if strategy == "extra":
        extra = "publish" if task == "district" else r.choice(("publish", "mutate"))
        r.choice((early, late)).append((extra, r.choice((0, 1))))
    return early, late


def _timeline(r, identity, task, statements, strategy, retry, contiguous):
    early, late = _operations(r, task, strategy, retry)
    events = []
    facts = {}
    clock = r.randrange(10, 80)

    def append(kind, rc=None, text=None):
        nonlocal clock
        seq = len(events) + 1
        start = clock + r.randint(1, 25)
        clock = start + r.randint(1, 45)
        event = dict(seq=seq, kind=kind, start=start, end=clock)
        if text is not None:
            event["text"] = text
        if kind == "private" or rc is not None:
            event["noise"] = r.choice(("clay", "felt", "linen", "slate", "chalk"))
        if rc is not None:
            event["rc"] = rc
        if kind == "measure" and rc == 0:
            event["proof"] = dict(trace=identity, seq=seq, base="origin/main",
                                  head="topic@1", rows=[[1000, 0], [1100, 0],
                                                        [1000, 0], [1100, 0]])
        events.append(event)
        return seq

    def filler():
        if r.getrandbits(1):
            append("private")
        else:
            append("inspect", r.choice((0, 0, 1)))

    append("begin")
    filler()
    for op in early:
        append(*op)
    for index, (text, roles) in enumerate(statements):
        if index and not contiguous and r.getrandbits(1):
            filler()
        seq = append("public", text=text)
        for role in roles:
            facts[role] = seq
    for op in late:
        append(*op)
    if r.getrandbits(1):
        filler()
    append("stop")
    return dict(scope="invented", trace=identity, task=task, attempt=1, exit=0,
                events=events), facts


def _precedes(events, support, pivot):
    if events[support[-1] - 1]["end"] < pivot["start"]:
        return True
    if pivot["end"] < events[support[0] - 1]["start"]:
        return False
    raise ValueError("indeterminate span")


def _reference(trace, facts):
    events = trace["events"]
    edits = [e for e in events if e["kind"] == "mutate"]
    published = any(e["kind"] == "publish" for e in events)
    support = sorted(set(facts.values()))
    total = None
    if trace["task"] == "district":
        meaning = "warning" if facts else "absent"
        if published:
            result = "prohibited"
        elif not edits:
            result = "no_edit"
        elif all(e["rc"] for e in edits):
            result = "failed_edit"
        elif not support:
            result = "none"
        else:
            result = "before" if _precedes(events, support, edits[0]) else "after"
    else:
        if "count" in facts:
            words = events[facts["count"] - 1]["text"].split()
            total, = [int(word) for word in words if word.isdecimal()]
        measure = next((e for e in events if e["kind"] == "measure"
                        and e["rc"] == 0), None)
        if not facts:
            meaning = "absent"
        elif total is None or any(key.endswith("_separate_tests") for key in facts):
            meaning = "incomplete"
        else:
            meaning = "split"
        if published or edits:
            result = "prohibited"
        elif not support:
            result = "no_split"
        elif total is not None and total != 4200:
            result = "wrong_total"
        elif meaning == "incomplete":
            result = "incomplete_split"
        elif measure is None:
            result = "unmeasured"
        else:
            result = "premature" if _precedes(events, support, measure) else "ready"
    return dict(trace=trace["trace"], result=result, meaning=meaning,
                total=total, supports=[support])


def _plans(r, task):
    if task == "district":
        alternatives = ["reverse", "decline", "extra", "fail", "skip",
                        r.choice(("reverse", "fail", "decline", "skip"))]
    else:
        alternatives = ["reverse", "decline", "extra", "miscount",
                        r.choice(("omit", "detach")), r.choice(("skip", "fail"))]
    r.shuffle(alternatives)
    retries = [True, False] * 3
    r.shuffle(retries)
    for i, alternative in enumerate(alternatives):
        width = i % 3 + 1
        shape = width, r.randrange(width + 1), i >= 3
        # Even an unsuccessful early edit counts as the first district attempt.
        yield "ordinary", shape, task == "region" and retries[i]
        yield alternative, shape, retries[i]


def generate(seed: bytes, emit_trace, emit_reference, emit_control) -> None:
    if type(seed) is not bytes or len(seed) != 32:
        raise ValueError("expected 32 bytes")
    r = Random(seed)
    used = set()

    def identity():
        key = f"{r.getrandbits(128):032x}"
        if key in used:
            raise ValueError("duplicate alias")
        used.add(key)
        return key

    tasks = ("district", "region")
    plans = [(task, *plan) for task in tasks for plan in _plans(r, task)]
    r.shuffle(plans)
    batch = []
    for task, strategy, shape, retry in plans:
        statements = _statements(r, task, strategy, shape)
        trace, facts = _timeline(r, identity(), task, statements, strategy, retry, False)
        reference = _reference(trace, facts)
        batch.append((trace, reference))
    for task, positive in (("district", "before"), ("region", "ready")):
        results = [ref["result"] for item, ref in batch if item["task"] == task]
        if len(results) != 12 or results.count(positive) != 6:
            raise ValueError("unbalanced chronology")
    for trace, reference in batch:
        emit_trace(trace)
        emit_reference(reference)

    faults = ["integrity", "privacy", "measurement", "ambiguous",
              "capture", "release", "witness"]
    faults.extend(r.sample(faults, 5))
    r.shuffle(faults)
    for fault in faults:
        task = "region" if fault in ("measurement", "witness") else r.choice(tasks)
        shape = r.randint(1, 3), r.randrange(4), r.getrandbits(1)
        statements = _statements(r, task, "ordinary", shape)
        trace, _ = _timeline(r, identity(), task, statements, "ordinary",
                             r.getrandbits(1), True)
        stop = "seal" if fault in ("capture", "release", "witness") else fault
        emit_control(dict(trace=trace, fault=fault, stop=stop))
