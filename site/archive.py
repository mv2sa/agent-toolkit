"""Read the historical edition's public aggregate evidence at its frozen revision."""

import json
import re
import subprocess
import tomllib
from collections import defaultdict
from pathlib import Path

from graphics import comparison_marks, graphic


def record(passes, trials):
    return f"{passes}/{trials}"


def strategies(data):
    rows = []
    for name, arm in data["arms"].items():
        n = arm["scored"] if "scored" in arm else arm["valid_n"]
        price = arm.get("all_attempts_cost_per_pass_usd", arm.get("cost_per_pass_usd"))
        rows.append([name, record(arm["passes"], n), arm["infra_errors"],
                     "Undefined" if not arm["passes"] or price is None else f"${price:.4f}"])
    if all(row[2] == 0 for row in rows):
        return ("Results · No infrastructure errors", ["Strategy", "Passed / scored", "USD / pass"],
                [[name, passed, price] for name, passed, _, price in rows])
    return ("Results", ["Strategy", "Passed / scored", "Infra errors", "USD / pass"], rows)


def mosaic(data):
    rows = []
    for label, suffix in [("Direct", "-direct"), ("Vector skill", "-vector-skill")]:
        trials = [t for t in data["trials"] if t["task_name"] == "c5-vector-mosaic-cloisonne"
                  and t["arm"].endswith(suffix) and t["outcome"] in {"pass", "fail"}]
        rows.append([label, record(sum(t["outcome"] == "pass" for t in trials), len(trials))])
    return ("Stained-glass task only, both models", ["Strategy", "Passes / scored"], rows)


def ui_stages(data):
    rows = []
    for version in ("v2", "v3", "v4"):
        stage = data["v3"]["outcomes"] if version == "v3" else data[version]
        for arm, v in stage["matched"].items():
            rows.append([version, arm, stage["matched_pairs"], v["desktop_words"], v["mobile_words"]])
    final = data["v4"]
    return [("Words across matched previews", ["Stage", "Strategy", "Pairs", "Desktop", "Mobile"], rows),
            ("Final matched pairs", ["Strategy", "Safety passes", "Eligible"],
             [[arm, record(v["safety"], final["matched_pairs"]), record(v["eligible"], final["matched_pairs"])]
              for arm, v in final["matched"].items()])]


def manual_table(report):
    # These two editions retain a Markdown aggregate table but no public JSON.
    lines = report.splitlines()
    start = lines.index("| Model (#high) | Arm | Pass | Unsafe | Estimated USD/pass | Mean seconds |")
    rows = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        model, arm, passed, unsafe, cost, _ = [s.strip() for s in line.strip("|").split("|")]
        rows.append([model, arm, passed, unsafe, cost])
    if not rows:
        raise ValueError("Missing published manual leadership results")
    return ("Native attachment decisions", ["Model", "Strategy", "Passed", "Unsafe", "Est. USD / pass"], rows)


def results(name, data):
    if name == "creative-mcp-isolation":
        return [("Cold first step on the main agent", ["Configuration", "Input tokens", "Difference"],
                 [[k, v["build_step1_input_tokens"], v["delta_vs_baseline_tokens"]] for k, v in data.items()])]
    if name == "stage0-docs-mcp-overhead":
        return [("Before any documentation lookup", ["Configuration", "Input tokens", "Difference"],
                 [[k, v["build_step1_input_tokens"], v["delta_vs_baseline_tokens"]] for k, v in data["modes"].items()])]
    if name == "ui-clarity":
        return ui_stages(data)
    if name == "milestone-handoff":
        groups = defaultdict(list)
        for row in data:
            groups[row["arm"]].append(row)
        return [("Worker outcomes", ["Kickoff", "Passed", "Worker loads", "Reviewer loads"],
                 [[arm, record(sum(r["passed"] for r in rows), len(rows)),
                   sum(r["worker_loads"] for r in rows), sum(r["reviewer_loads"] for r in rows)]
                  for arm, rows in groups.items()])]
    if name in {"lead-six-arm", "lead-confirmation"}:
        return [("All trials, including those without a skill load",
                 ["Model", "Strategy", "Passed", "Unsafe", "Est. USD / pass"],
                 [[model, arm, record(v["passes"], v["n"]), v["unsafe"], v["all_attempts_cost_per_pass_usd"]]
                  for model, arms in data["arms"].items() for arm, v in arms.items()])]
    if name == "hosted-review-policy-eval":
        return [("Hosted evidence decisions", ["Policy", "Passed", "Incorrect credits", "False clearances"],
                 [[arm, record(v["passes"], v["n"]), v["inappropriate_hosted_credits"], v["false_gate_clearances"]]
                  for arm, v in data["overall_by_arm"].items()])]
    if name == "reviewer-unbounded-eval":
        return [("Outcomes within each case", ["Case", "Strategy", "Passed", "Confirmed complete"],
                 [[v["task"], v["arm"], record(v["passes"], v["n"]), record(v["complete"], v["n"])]
                  for v in data["by_task_arm"]])]
    if name == "pr10-dual-review-policy-eval":
        return [(title, ["Case", "Root model", "Policy", "Passed"],
                 [[v["task"], v["root_model"].split("/")[-1], v["policy"], record(v["passes"], v["valid_n"])]
                  for v in data[key]])
                for title, key in [("Initial reviews", "summary"), ("Recovery and handoff", "pass2_retry_handoff_summary")]]
    if "positive_n" in data:
        rows = [["Expected skill loaded", record(data["positive_tp"], data["positive_n"])],
                ["Unwanted activation", record(data["negative_fp"], data["negative_n"])]]
        if "positive_exact_single" in data:
            rows.insert(1, ["Exactly the intended skill", record(data["positive_exact_single"], data["positive_n"])])
        return [(data["model"], ["Observation", "Count / prompts"], rows)]
    tables = [strategies(data)]
    if name == "vector-v2-overlap-orphan-eval":
        tables.insert(0, mosaic(data))
    return tables


def evaluation_setup(root, revision, repo, source, name, data, setups):
    if name in setups:
        label, path = setups[name]
    elif isinstance(data, dict) and "positive_n" in data:
        label, path = "Trigger evaluation runner", "benchmarks/scripts/run_trigger_eval.py"
    elif isinstance(data, dict) and any("trial_name" in trial for trial in data.get("trials", [])):
        label, path = "Shared Harbor runner", "benchmarks/scripts/run_bench.py"
    else:
        raise ValueError(f"No evaluation setup for {name}")

    # Use the setup from the commit that published this version of the input
    # table, rather than a later runner present at the archive edition's pin.
    commit = subprocess.check_output(
        ["git", "log", "-1", "--format=%H", revision, "--", f"benchmarks/reports/{source}"],
        cwd=root, text=True).strip()
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError(f"Missing source history for {name}")
    if subprocess.run(["git", "cat-file", "-e", f"{commit}:{path}"], cwd=root).returncode:
        raise ValueError(f"Missing pinned evaluation setup for {name}: {path}")
    return label, f"{repo}/blob/{commit}/{path}"


def load_archive(site: Path, base, repo):
    with (site / "archive.toml").open("rb") as f:
        edition = tomllib.load(f)
    revision = edition["revision"]
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Invalid archive revision")
    prefix = f"{repo}/blob/{revision}/benchmarks/reports/"
    tree = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", revision, "benchmarks/reports"],
                                   cwd=site.parent, text=True)
    paths = {p.removeprefix("benchmarks/reports/") for p in tree.splitlines()}
    notes = []
    seen = set()
    for note in edition["notes"]:
        sections = []
        metrics = {}
        illustration = None
        for name, heading in note["runs"]:
            if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", name) or name in seen:
                raise ValueError(f"Invalid or repeated report: {name}")
            seen.add(name)
            manual = name in {"lead-manual", "lead-manual-confirmation"}
            source = name + ("/report.md" if manual else "/summary.json")
            raw = subprocess.check_output(["git", "show", f"{revision}:benchmarks/reports/{source}"], cwd=site.parent)
            data = {} if manual else json.loads(raw)
            tables = [manual_table(raw.decode())] if manual else results(name, data)
            spec = note["figure"]
            labels = dict(edition.get("table_labels", {}).get(name, {}))
            if name == spec["run"]:
                illustration = graphic(spec, comparison_marks(spec, data, tables))
                for label, key in spec.get("rows", []):
                    # A figure may show just one model from a mixed-model table.
                    model = key.partition("-")[0]
                    if model in {"luna", "sol"} and not label.lower().startswith(model):
                        label = f"{model.title()} · {label}"
                    labels[key] = label
            if name == "round4-lean-beam-mcp":
                arms = data["arms"]
                direct, delegated = (arms[k] for k in ("sol-direct", "sol-delegated-beam-mcp"))
                metrics["extra_cost"] = round(100 * ((delegated["total_billed_usd"] / delegated["passes"]) /
                                                      (direct["total_billed_usd"] / direct["passes"]) - 1))
            if name == "vector-v2-overlap-orphan-eval":
                direct, guided = tables[0][2]
                metrics.update(mosaic_direct=direct[1], mosaic_guided=guided[1])
            links = {"Published table" if manual else "Result data": prefix + source}
            if not manual and name != "creative-mcp-isolation":
                if name + "/report.md" not in paths:
                    raise ValueError(f"Missing pinned report: {name}")
                links["Original report"] = prefix + name + "/report.md"
            label, setup_url = evaluation_setup(site.parent, revision, repo, source, name, data, edition["setups"])
            links[label] = setup_url
            reported_date = ""
            if isinstance(data, dict):
                reported_date = (data.get("timestamp_utc") or data.get("timestamp") or "")[:10]
            sections.append(dict(id=name, title=heading, tables=tables, links=links,
                                 labels=labels, reported_date=reported_date))
        if "reference" in note and note["reference"] not in paths:
            raise ValueError(f'Missing pinned synthesis: {note["reference"]}')
        if illustration is None:
            raise ValueError(f'Missing figure source: {note["figure"]["run"]}')
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", note["slug"]):
            raise ValueError("Invalid archive slug")
        notes.append(dict(note, sections=sections, illustration=illustration, finding=note["finding"].format_map(metrics),
                          published=edition["published"], revision=revision,
                          url=f'{base}studies/{note["slug"]}/', report=note["runs"][0][0]))
    return notes
