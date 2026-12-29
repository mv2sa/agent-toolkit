"""Verify the public collection against the historical reviewer report."""

import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "site"))
from archive import strategies
from build import SITE, archive_table, build, validate_links
from evidence import docs_access, gaia_review


class Text(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.parts = []
        self.feed(html)

    def handle_data(self, data):
        self.parts.extend(data.split())


class FieldNotesTests(unittest.TestCase):
    def test_pinned_figures_and_public_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build(root)
            page = root / "studies/review-checklist/index.html"
            article = " ".join(Text(page.read_text()).parts)
            # Independently transcribed from the two different tables at dfaea0e.
            for snippet in ("60 of 60", "71% less per passing review", "Checklist $0.092",
                            "Prompted to delegate $0.320", "Checklist 13/18",
                            "Prompted to delegate 12/18", "In 12 of the 60 panel trials"):
                self.assertIn(snippet, article)
            self.assertIn("Read the study", (root / "index.html").read_text())
            docs = (root / "studies/docs-access/index.html").read_text()
            self.assertIn("12/12 documentation trials", docs)
            self.assertIn("passed 11/12", docs)
            edition = tomllib.loads((SITE / "archive.toml").read_text())
            pinned = subprocess.check_output(
                ["git", "ls-tree", "-r", "--name-only", edition["revision"], "benchmarks/reports"],
                cwd=SITE.parent, text=True).splitlines()
            # Every report and the JSON-only creative tool measurement must be
            # reachable; method proposals (such as RERUN_PLAN.md) aren't trials.
            expected = {Path(p).parent.name for p in pinned if Path(p).name in ("report.md", "summary.json")}
            visited = {tomllib.loads(p.read_text())["report"] for p in (SITE / "studies").glob("*.toml")}
            index = (root / "index.html").read_text()
            self.assertLess(index.index("I test AI coding tools"), index.index("Featured study"))
            for study in edition["notes"]:
                slug = study["slug"]
                self.assertIn(f'href="/agent-toolkit/studies/{slug}/"', index)
                html = (root / f"studies/{slug}/index.html").read_text()
                self.assertIn('aria-labelledby="comparison-title"', html)
                self.assertIn(f'href="#{study["figure"]["run"]}"', html)
                for run, _ in study["runs"]:
                    self.assertNotIn(run, visited)
                    visited.add(run)
                    section = html.split(f'<section id="{run}">', 1)[1].split("</section>", 1)[0]
                    self.assertIn(f'/{edition["revision"]}/benchmarks/reports/{run}/', section)
                    setups = re.findall(r'href="https://github\.com/mv2sa/agent-toolkit/blob/'
                                        r'([0-9a-f]{40})/((?!benchmarks/reports/)[^"]+)"', section)
                    self.assertEqual(len(setups), 1, run)
                    commit, path = setups[0]
                    self.assertEqual(subprocess.check_output(["git", "cat-file", "-t", f"{commit}:{path}"],
                                                            cwd=SITE.parent, text=True).strip(), "blob")
                    if run == "round4-lean-beam-mcp":
                        self.assertEqual(path, "benchmarks/scripts/run_lean_beam_mcp_eval.py")
                    if run == "pr10-dual-review-policy-eval":
                        self.assertEqual((commit, path), ("48082c974be770e43a88d3108579b9087bbadf9d", "global/AGENTS.md"))
            self.assertEqual(visited, expected)
            for slug, fragment in [
                ("lean-delegation", "Sol · Delegated specialist 8/8 $0.2118"),
                ("stained-glass-svg", "Direct 1/4 Vector skill 4/4"),
                ("ui-clarity", "Control 15/18 11/18 Clarity checklist 13/18 9/18"),
                ("explicit-leadership", "portable 31/32 1 0.00069718 lead 30/32 0"),
            ]:
                html = (root / f"studies/{slug}/index.html").read_text()
                self.assertIn(fragment, " ".join(Text(html).parts))
            for file in root.rglob("*"):
                if file.is_file():
                    self.assertIn(file.name, {"index.html", "notes.css", "night.css"})

    def test_grouped_table_keeps_rows_and_headers_together(self):
        html = archive_table("Comparison", ["Model", "Strategy", "Passed"],
                             [["Luna", "control", "1/2"], ["Luna", "guided", "2/2"],
                              ["Sol", "control", "0/2"]], {})
        luna, sol = html.split("</tbody>")[:2]
        self.assertEqual(html.count('scope="rowgroup"'), 2)
        self.assertIn('scope="rowgroup" colspan="2">Model: Luna', luna)
        self.assertIn("Model: Luna control 1/2 guided 2/2", " ".join(Text(luna).parts))
        self.assertIn("Model: Sol control 0/2", " ".join(Text(sol).parts))

    def test_nonzero_infrastructure_errors_stay_in_result_rows(self):
        arm = {"passes": 1, "scored": 2, "infra_errors": 0, "cost_per_pass_usd": .25}
        data = {"arms": {"direct": arm, "guided": dict(arm, infra_errors=1)}}
        _, headers, rows = strategies(data)
        self.assertIn("Infra errors", headers)
        self.assertEqual([row[2] for row in rows], [0, 1])
        data["arms"]["guided"]["infra_errors"] = 0
        caption, headers, rows = strategies(data)
        self.assertIn("No infrastructure errors", caption)
        self.assertNotIn("Infra errors", headers)
        self.assertEqual(rows[0], ["direct", "1/2", "$0.2500"])

    def test_bad_project_path_and_fragment_fail(self):
        for target in ["/methodology/", "/agent-toolkit/missing/", "#unpublished", "notes.css#missing"]:
            with self.subTest(target=target), self.assertRaises(ValueError):
                validate_links({"index.html": f'<a href="{target}">link</a>', "notes.css": ""})

    def test_cli_owns_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli = [sys.executable, str(SITE / "build.py")]
            env = dict(os.environ, TMPDIR=tmp)
            runs = [subprocess.run(cli, check=True, capture_output=True, text=True, env=env)
                    for _ in range(2)]
            paths = [Path(run.stdout.strip()) for run in runs]
            self.assertNotEqual(*paths)
            for path in paths:
                self.assertEqual(path.parent.parent, Path(tmp))
                self.assertTrue((path / "index.html").is_file())
            supplied = Path(tmp) / "writer-selected"
            rejected = subprocess.run([*cli, str(supplied)], capture_output=True, env=env)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertFalse(supplied.exists())

    def test_refuses_to_package_unrelated_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "private.txt").write_text("unrelated")
            with self.assertRaisesRegex(ValueError, "empty output"):
                build(root)

    def test_relative_cost_and_undefined_rates(self):
        panel = {"passes": 1, "valid_n": 1, "pass_rate": 1, "total_billed_usd": 1}
        checklist = {**panel, "total_billed_usd": 2}
        arms = {"arm_c_flat_checks": checklist, "arm_d_7subagents": panel}
        data = {"track1_by_arm": arms, "track2_by_arm": arms, "models": [],
                "arm_d_delegation_breakdown": {"zero_delegation": {"valid_n": 0}}}
        self.assertIn("100% more", gaia_review(data)[0]["cost_comparison"])
        checklist["passes"] = 0
        with self.assertRaisesRegex(ValueError, "no passes"):
            gaia_review(data)
        with self.assertRaisesRegex(ValueError, "no documentation trials"):
            docs_access({"summary": {}})
