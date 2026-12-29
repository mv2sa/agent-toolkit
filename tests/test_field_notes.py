"""Verify the public collection against the historical reviewer report."""

import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "site"))
from build import build, validate_links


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
        for target in ["/methodology/", "/agent-toolkit/missing/", "#unpublished"]:
            with self.subTest(target=target), self.assertRaises(ValueError):
                validate_links({"index.html": f'<a href="{target}">link</a>'})

    def test_refuses_to_package_unrelated_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "private.txt").write_text("unrelated")
            with self.assertRaisesRegex(ValueError, "empty output"):
                build(root)
