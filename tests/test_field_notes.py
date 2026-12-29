"""Verify the public collection against the historical reviewer report."""

import os
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "site"))
from build import SITE, build, validate_links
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
            for file in root.rglob("*"):
                if file.is_file():
                    self.assertIn(file.name, {"index.html", "notes.css"})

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
