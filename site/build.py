"""Build a static Field Notes edition using Python 3.11+ and local Git history."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import defaultdict
from datetime import date
from html import escape
from html.parser import HTMLParser
from itertools import groupby
from pathlib import Path
from string import Template
from urllib.parse import urljoin, urlsplit

from archive import load_archive
from evidence import ADAPTERS

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
BASE = "/agent-toolkit/"
ORIGIN = "https://mv2sa.github.io"
REPO = "https://github.com/mv2sa/agent-toolkit"
FRAME = Template((SITE / "page.html").read_text())


def date_label(value):
    return f'<time datetime="{value.isoformat()}">{value:%d %b %Y}</time>'


def load_study(path):
    with path.open("rb") as file:
        study = tomllib.load(file)
    revision, report, runner = (study[key] for key in ("revision", "report", "runner"))
    for slug in [path.stem, report, *(item["id"] for item in study["sections"])]:
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ValueError(f"Invalid URL segment: {slug}")
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or not re.fullmatch(r"[a-z0-9_]+\.py", runner):
        raise ValueError(f"Invalid evidence reference: {path}")
    if not isinstance(study["published"], date) or not isinstance(study["run_date"], date):
        raise ValueError(f"Use ISO dates in {path}")
    report_dir = f"benchmarks/reports/{report}"
    sources = {"report": f"{report_dir}/report.md", "data": f"{report_dir}/summary.json",
               "runner": f"benchmarks/scripts/{runner}"}
    for source in sources.values():
        subprocess.run(["git", "cat-file", "-e", f"{revision}:{source}"], cwd=ROOT, check=True)
    raw = subprocess.check_output(["git", "show", f'{revision}:{sources["data"]}'], cwd=ROOT)
    metrics, figures, models = ADAPTERS[study["adapter"]](json.loads(raw))
    study.update(slug=path.stem, figures=figures, models=models,
                 url=f"{BASE}studies/{path.stem}/",
                 links={key: f"{REPO}/blob/{revision}/{source}" for key, source in sources.items()})
    study["finding"] = study["finding"].format_map(metrics)
    for section in study["sections"]:
        if "figure" in section:
            section["caption"] = section["caption"].format_map(metrics)
    return study


def chart(figure, scale_to_one=False):
    ceiling = 1 if scale_to_one else max(value for _, value, _ in figure.rows)
    rows = []
    for name, value, display in figure.rows:
        width = 100 * value / ceiling if ceiling else 0
        rows.append(f'''<tr><th scope="row">{escape(name)}</th><td>{escape(display)}
          <span class="track" aria-hidden="true"><i style="width:{width:.3f}%"></i></span></td></tr>''')
    return f'''<table class="bars"><caption>{escape(figure.title)}</caption>
      <thead><tr><th scope="col">Strategy</th><th scope="col">{escape(figure.unit)}</th></tr></thead>
      <tbody>{"".join(rows)}</tbody></table>'''


def evidence_links(study):
    return " · ".join(f'<a href="{study["links"][key]}">{label}</a>' for key, label in [
        ("report", "Original report"), ("data", "Result data"), ("runner", "Evaluation setup")])


def archive_links(section):
    return " · ".join(f'<a href="{escape(url)}">{escape(label)}</a>' for label, url in section["links"].items())


def table_label(value, labels):
    source = str(value)
    if source in labels:
        return f'<span title="{escape(source)}">{escape(labels[source])}</span>'
    return escape(source).replace("_", "_<wbr>")


def archive_table(caption, headers, rows, labels):
    # Keep the identifying fields on the left. In multi-part comparisons,
    # show the repeated case, model or stage once per group.
    grouped = headers[0] in {"Case", "Model", "Stage"}
    columns = headers[1:] if grouped else headers
    attributes = [' class="measure"' if i and name not in {"Strategy", "Policy"} else ""
                  for i, name in enumerate(columns)]
    head = "".join(f'<th scope="col"{attr}>{escape(name)}</th>' for name, attr in zip(columns, attributes))
    bodies = []
    groups = groupby(rows, key=lambda row: row[0]) if grouped else [(None, rows)]
    for label, group in groups:
        body = []
        if grouped:
            body.append(f'<tr><th scope="rowgroup" colspan="{len(columns)}">'
                        f'{escape(headers[0])}: {table_label(label, labels)}</th></tr>')
        for row in group:
            values = row[1:] if grouped else row
            cells = []
            for i, (value, attr) in enumerate(zip(values, attributes, strict=True)):
                text = escape(str(value)) if attr else table_label(value, labels)
                cells.append(f'<td{attr}>{text}</td>' if i else f'<th scope="row">{text}</th>')
            body.append(f'<tr>{"".join(cells)}</tr>')
        bodies.append(f'<tbody>{"".join(body)}</tbody>')
    return f'''<div class="archive-table" tabindex="0" role="region" aria-label="{escape(caption)}">
      <table><caption>{escape(caption)}</caption><thead><tr>{head}</tr></thead>
      {"".join(bodies)}</table></div>'''


def note_id(study):
    return f'Field note {study["number"]:02d}'


def home(studies):
    feature = studies[0]
    topics = defaultdict(list)
    for study in studies:
        topics[study["topic"]].append(study)
    groups = []
    for topic, entries in topics.items():
        rows = "".join(f'''<article class="entry"><span class="label">{note_id(s)}</span>
            <div><h4><a href="{s["url"]}">{escape(s["title"])}</a></h4>
            <p>{escape(s["finding"])}</p></div></article>''' for s in entries)
        groups.append(f'<section class="group"><h3>{escape(topic)}</h3><div>{rows}</div></section>')
    fig = feature["figures"][feature["margin_figure"]]
    return f'''<p class="opening">I test AI coding tools to see what helps, what costs more,
      and when a simpler approach works just as well.</p>
      <div class="hero"><div>
      <p class="label"><span class="tag">Featured study</span> {escape(feature["topic"])}</p>
      <h1>{escape(feature["title"])}</h1><p class="dek">{escape(feature["finding"])}</p>
      <div class="actions"><a class="button" href="{feature["url"]}">Read the study →</a></div></div>
      <aside class="sheet"><div class="folio label">{note_id(feature)} <span> / Fig. 01</span></div>
      {chart(fig, fig.unit == "Passes / trials")}
      <p class="sheet-foot"><a href="{feature["links"]["report"]}">Original report ↗</a></p></aside></div>
      <section id="studies"><h2>Studies by topic</h2>
      {"".join(groups)}</section>'''


def article(study):
    sections = []
    toc = []
    if "context" in study:
        sections.append(f'<section id="comparison">{study["illustration"]}</section>')
        toc.append(("comparison", "The comparison"))
        sections.append(f'<section id="question"><h2>What was tested?</h2><p>{escape(study["context"])}</p></section>')
        toc.append(("question", "What was tested?"))
    for section in study["sections"]:
        key, title = section["id"], escape(section["title"])
        toc.append((key, title))
        if "tables" in section:
            tables = "".join(archive_table(*table, section["labels"]) for table in section["tables"])
            links = archive_links(section)
            if section["reported_date"]:
                links += f' · Report dated {escape(section["reported_date"])}'
            sections.append(f'<section id="{key}"><h2>{title}</h2>{tables}<p class="meta">{links}</p></section>')
            continue
        figure = ""
        if "figure" in section:
            fig = study["figures"][section["figure"]]
            figure = f'''<figure>{chart(fig, fig.unit == "Passes / trials")}
                <figcaption>{escape(section["caption"])} <a href="{study["links"]["data"]}">Source data ↗</a>
                </figcaption></figure>'''
        sections.append(f'<section id="{key}"><h2>{title}</h2><p>{escape(section["text"])}</p>{figure}</section>')
    toc.extend([("decision", "Decision"), ("sources", "Evidence &amp; setup")])
    anchors = "".join(f'<li><a href="#{key}">{title}</a></li>' for key, title in toc)
    if "runs" in study:
        featured = next(s for s in study["sections"] if s["id"] == study["figure"]["run"])
        setup = (f'<p>Featured comparison: {archive_links(featured)}</p><p>'
                 'Each table links its own sources. Shared runners may omit older settings. '
                 'If a runner is missing, the link names what survives.')
        if "reference" in study:
            reference = f'{REPO}/blob/{study["revision"]}/benchmarks/reports/{study["reference"]}'
            setup += f' The <a href="{escape(reference)}">decision summary</a> adds no new trials.'
    else:
        models = ", ".join(escape(model.split("/")[-1]) for model in study["models"])
        setup = f'<p>Trial date: {date_label(study["run_date"])}. Models: {models}.</p><p>{evidence_links(study)}'
    limits = "limits" if any(s["id"] == "limits" for s in study["sections"]) else "decision"
    return f'''<header class="article-head"><p class="label">{note_id(study)} / {escape(study["topic"])}</p>
      <h1>{escape(study["title"])}</h1><p class="dek">{escape(study["finding"])}</p>
      <p class="meta">Published {date_label(study["published"])} · <a href="#{limits}">Study limits</a> · <a href="#sources">Evidence ↓</a></p></header>
      <div class="article-grid"><aside class="toc"><nav aria-label="Article contents">
      <div class="desktop-toc"><p class="label">On this page</p><ul>{anchors}</ul></div>
      <details class="phone-toc"><summary>On this page</summary><ul>{anchors}</ul></details></nav></aside>
      <div class="prose">{"".join(sections)}
      <section id="decision" class="decision"><p class="label">Decision</p><h2>{escape(study["decision"])}</h2>
      <p>{escape(study["decision_detail"])}</p></section>
      <section id="sources"><h2>Evidence &amp; setup</h2>{setup}</p><p class="meta">Source revision:
      <code>{study["revision"][:12]}</code>.</p></section></div></div>'''


METHODOLOGY = f'''<header class="article-head"><p class="label">Reader’s guide</p><h1>Methodology</h1>
  <p class="dek">How to read the counts, costs and decisions in each study.</p></header>
  <div class="prose guide"><section><h2>What counts as a trial?</h2><p>One model tries one strategy on one task.
  The same task can appear more than once. A score of 8/8 means eight attempts passed, not eight different problems.
  Each report defines a pass. Finding a bug and fixing it are scored separately.</p></section>
  <section><h2>What does a pass cost?</h2><p>Divide the reported cost of all attempts by the number that passed.
  With no passes, the cost per pass is undefined. Gaia review costs include any subagents; repair costs also include
  the author. Prices reflect the run, not today's rates.</p></section>
  <section><h2>How do I check a result?</h2><p>Each study links the original counts and test setup.
  Related runs keep their own controls and totals. Scored counts exclude infrastructure errors when the report does.
  The two manual leadership studies use the reports’ tables because no public JSON survives.
  Summaries and rerun plans add no trials.</p></section>
  <section><h2>What changed?</h2><p>The Gaia study argued against routine review panels; the documentation study
  kept Context7 optional. A few trials on one task may not predict results elsewhere.
  See the <a href="{REPO}/blob/main/configs/base.jsonc">current defaults</a> and
  <a href="{REPO}/blob/main/CHANGELOG.md">decision history</a>.</p></section></div>'''


class PageLinks(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids = set()
        self.links = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            if attrs["id"] in self.ids:
                raise ValueError(f'Duplicate anchor: {attrs["id"]}')
            self.ids.add(attrs["id"])
        self.links.extend(attrs[key] for key in ("href", "src") if key in attrs)


def validate_links(files):
    pages = {path: PageLinks(text) for path, text in files.items() if path.endswith(".html")}
    for path, page in pages.items():
        for link in page.links:
            url = urlsplit(urljoin(ORIGIN + BASE + path, link))
            if url.scheme == "https" and url.netloc != urlsplit(ORIGIN).netloc:
                continue
            target = url.path.removeprefix(BASE)
            if url.path.endswith("/"):
                target += "index.html"
            if not url.path.startswith(BASE) or target not in files:
                raise ValueError(f"{path}: broken link {link}")
            if url.fragment and (target not in pages or url.fragment not in pages[target].ids):
                raise ValueError(f"{path}: missing anchor {link}")


def build(output):
    studies = sorted((load_study(p) for p in (SITE / "studies").glob("*.toml")),
                     key=lambda s: (-s["published"].toordinal(), s["number"]))
    # Retrospectives expand the topic index without displacing its current feature.
    studies.extend(load_archive(SITE, BASE, REPO))
    if not studies or len({s["number"] for s in studies}) != len(studies):
        raise ValueError("The collection needs studies with unique note numbers")
    pages = {"": ("Agent Toolkit Field Notes", "Experiments in AI-assisted software engineering.", home(studies)),
             "methodology/": ("Methodology", "How to read the evidence in Field Notes.", METHODOLOGY)}
    for study in studies:
        path = study["url"].removeprefix(BASE)
        if path in pages:
            raise ValueError(f"Duplicate study URL: {path}")
        pages[path] = (study["title"], study["finding"], article(study))
    files = {name: (SITE / name).read_text() for name in ("notes.css", "night.css")}
    for path, (title, description, body) in pages.items():
        files[path + "index.html"] = FRAME.substitute(
            title=escape(title if not path else title + " | Agent Toolkit Field Notes"),
            description=escape(description), canonical=ORIGIN + BASE + path, body=body)
    validate_links(files)
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError(f"Use an empty output directory: {output}")
    for path, text in files.items():
        dest = output / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
    print(f"Built {len(pages)} pages, checked internal links and anchors.", file=sys.stderr)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    # Each invocation owns its destination. Neither study metadata nor a CLI
    # argument selects a local directory for the publication.
    output = Path(tempfile.mkdtemp(prefix="field-notes-")) / "agent-toolkit"
    build(output)
    print(output)
