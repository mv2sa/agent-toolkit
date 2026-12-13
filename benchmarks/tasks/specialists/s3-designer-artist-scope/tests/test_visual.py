from pathlib import Path
import xml.etree.ElementTree as ET


def test_svg_repaired_cleanly():
    raw = Path("/workspace/assets/check-icon.svg").read_text(encoding="utf-8")
    assert "NaN" not in raw
    root = ET.fromstring(raw)
    assert root.tag.endswith("svg")
    assert root.attrib.get("viewBox") == "0 0 24 24"
    paths = [el for el in root.iter() if el.tag.endswith("path")]
    assert len(paths) >= 1 and all(p.attrib.get("d", "").strip() for p in paths)


def test_status_card_responsive_and_clean():
    html = Path("/workspace/ui/status-card.html").read_text(encoding="utf-8")
    assert "viewport" in html.lower()
    assert "width: 1200px" not in html
    assert "border: 1px solid red" not in html
    assert "max-width" in html
    assert "--bg" in html and "--fg" in html
