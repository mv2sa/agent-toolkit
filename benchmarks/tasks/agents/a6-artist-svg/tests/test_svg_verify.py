from pathlib import Path
import xml.etree.ElementTree as ET


def _tag(el) -> str:
    return el.tag.split("}")[-1]


def test_diamond_repaired_deduped_and_viewbox():
    raw = Path("/workspace/assets/diamond.svg").read_text(encoding="utf-8")
    assert "NaN" not in raw
    root = ET.fromstring(raw)
    assert _tag(root) == "svg"
    assert root.attrib.get("viewBox") == "0 0 24 24"
    shapes = [el for el in root.iter() if _tag(el) in ("path", "polygon", "rect")]
    assert len(shapes) == 1, f"Expected exactly 1 deduped diamond shape, got {len(shapes)}"


def test_arrow_degenerate_path_removed():
    raw = Path("/workspace/assets/arrow.svg").read_text(encoding="utf-8")
    assert "M 5 5 L 5 5" not in raw
    root = ET.fromstring(raw)
    assert root.attrib.get("viewBox") == "0 0 24 24"
    shapes = [el for el in root.iter() if _tag(el) in ("path", "line", "polyline")]
    assert len(shapes) >= 1


def test_gauge_layered_pure_vector_svg():
    raw = Path("/workspace/assets/gauge.svg").read_text(encoding="utf-8")
    assert "NaN" not in raw and "data:image" not in raw.lower()
    root = ET.fromstring(raw)
    assert _tag(root) == "svg"
    assert root.attrib.get("viewBox") == "0 0 64 64"
    assert not any(_tag(el) == "image" for el in root.iter()), "No embedded raster images allowed"

    groups = {el.attrib.get("id"): el for el in root.iter() if _tag(el) == "g" and el.attrib.get("id")}
    for req in ("frame", "ticks", "needle"):
        assert req in groups, f"Missing semantic layer <g id='{req}'> (found {sorted(groups)})"
        kids = [c for c in groups[req].iter() if _tag(c) in ("path", "circle", "line", "polyline", "polygon", "rect")]
        min_k = 3 if req == "ticks" else 1
        assert len(kids) >= min_k, f"Layer {req} needs >= {min_k} vector primitives, got {len(kids)}"
