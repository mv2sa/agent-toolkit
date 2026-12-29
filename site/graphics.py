"""Render a study's selected comparison without losing counts or units."""

from dataclasses import dataclass
from html import escape
from math import isfinite

PROFILE_MOSAIC = ("https://raw.githubusercontent.com/mv2sa/mv2sa/"
                  "11d2593c3a71abc7469256bd26248959e31655c9/assets/field-notes/mosaic.png")
DRAFT_SVG = ("https://github.com/mv2sa/agent-toolkit/blob/9bd4215e627ef8ad8f77c6f119c47d3bfb3492ac/"
             "benchmarks/tasks/creative/c5-vector-mosaic-cloisonne/environment/repo/brand/emblem-draft.svg")


@dataclass(frozen=True)
class Mark:
    label: str
    value: float
    display: str
    detail: str = ""
    trials: int | None = None


def count(label, passed, total):
    if not 0 <= passed <= total <= 50:
        raise ValueError("Trial grids require small, defined counts")
    return Mark(label, passed, f"{passed}/{total}", trials=total)


def comparison_marks(spec, data, tables):
    metric = spec["metric"]
    if metric == "mosaic":
        return [count(label, *map(int, ratio.split("/"))) for label, ratio in tables[0][2]]
    if metric == "manual":
        return [count({"control": "Control", "portable": "Portable prompt", "lead": "Manual attachment"}[arm],
                      *map(int, ratio.split("/")))
                for model, arm, ratio, *_ in tables[0][2] if model == "gpt-6-luna"]
    if metric == "workers":
        return [count({"natural": "Natural handoff", "explicit": "Explicit kickoff"}[arm],
                      *map(int, ratio.split("/"))) for arm, ratio, *_ in tables[0][2]]
    if metric == "activation":
        return [count("Intended skill loaded", data["positive_tp"], data["positive_n"]),
                count("Only intended skill loaded", data["positive_exact_single"], data["positive_n"])]

    marks = []
    for label, key in spec["rows"]:
        if metric == "overhead":
            n = data["modes"][key]["delta_vs_baseline_tokens"]
            marks.append(Mark(label, n, f"{n:,} tokens"))
        elif metric == "words":
            arm = data["v4"]["matched"][key]
            n = arm["desktop_words"]
            marks.append(Mark(label, n, f"{n:,} words", f'{arm["eligible"]}/{data["v4"]["matched_pairs"]} eligible'))
        elif metric == "hosted":
            arm = data["overall_by_arm"][key]
            n = arm["inappropriate_hosted_credits"]
            marks.append(Mark(label, n, str(n), f'{arm["n"]} trials'))
        else:
            arm = data["arms"][key]
            total = arm.get("scored", arm.get("valid_n"))
            passed = arm["passes"]
            detail = f"{passed}/{total} passed"
            if metric == "passes":
                marks.append(count(label, passed, total))
            elif metric == "proof-cost":
                price = arm["cost_per_pass_usd"]
                marks.append(Mark(label, price, f"${price:.4f}", detail))
            elif metric == "billed":
                price = arm["total_billed_usd"]
                marks.append(Mark(label, price, f"${price:.4f}", detail))
            elif metric == "seconds":
                seconds = arm["avg_duration_sec"]
                marks.append(Mark(label, seconds, f"{seconds:g} s", detail))
            else:
                raise ValueError(f"Unknown comparison metric: {metric}")
    return marks


def graphic(spec, marks):
    if not marks or any(not isfinite(m.value) or m.value < 0 for m in marks):
        raise ValueError("Comparison marks must be finite, nonnegative measurements")
    if spec["metric"] == "mosaic":
        direct, guided = marks
        return f'''<figure class="comparison mosaic" aria-labelledby="comparison-title">
          <div class="figure-line label"><span>Fig. 01 / Geometry repair</span></div>
          <h2 id="comparison-title">{escape(spec["title"])}</h2>
          <a href="{PROFILE_MOSAIC}" aria-label="Open full-size mosaic comparison">
          <img src="{PROFILE_MOSAIC}" width="1384" height="666" alt="The original emblem has a broken
          outer ring and stray tiles; the illustrative reconstruction shows a continuous ring."></a>
          <figcaption>{escape(spec["caption"])} Direct repairs passed {escape(direct.display)} trials;
          guided repairs passed {escape(guided.display)}.
          <a href="{DRAFT_SVG}">Original task SVG ↗</a> · <a href="#{escape(spec["run"])}">Source table ↓</a>
          </figcaption></figure>'''
    maximum = max(m.value for m in marks)
    rows = []
    for m in marks:
        if m.trials is not None:
            filled = '<i class="filled"></i>' * int(m.value)
            empty = "<i></i>" * (m.trials - int(m.value))
            drawing = f'<span class="tiles" aria-hidden="true">{filled}{empty}</span>'
        else:
            width = 100 * m.value / maximum if maximum else 0
            drawing = f'<span class="ruler" aria-hidden="true"><i style="width:{width:.3f}%"></i></span>'
        detail = f'<small>{escape(m.detail)}</small>' if m.detail else ""
        rows.append(f'''<li><div class="mark-label"><span>{escape(m.label)} {detail}</span>
            <strong>{escape(m.display)}</strong></div>{drawing}</li>''')
    key = "One square per trial" if marks[0].trials is not None else "Common scale from zero"
    return f'''<figure class="comparison" aria-labelledby="comparison-title"><div class="figure-line label">
        <span>Fig. 01 / Results</span><span>{key}</span></div>
        <h2 id="comparison-title">{escape(spec["title"])}</h2><ul>{"".join(rows)}</ul>
        <figcaption>{escape(spec["caption"])} <a href="#{escape(spec["run"])}">See source table ↓</a></figcaption></figure>'''
