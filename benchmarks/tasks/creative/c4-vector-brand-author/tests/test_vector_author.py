import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from PIL import Image

from audit_svg_topology import audit_svg, _load_palette


def _tag(el) -> str:
    return el.tag.split("}")[-1].lower()


def test_brand_family_clean_topology_layers_and_renders():
    palette = _load_palette("/workspace/palette.json")
    reports = {}
    for variant in ("full", "compact", "micro"):
        p = Path(f"/workspace/brand/{variant}.svg")
        assert p.is_file(), f"Missing brand/{variant}.svg"
        rep = audit_svg(p, allowed_palette=palette, expected_viewbox="0 0 512 512")
        assert rep["ok"], f"{variant}.svg has topology defects: {rep['by_type']} | {rep['findings'][:10]}"
        min_colors = 1 if variant == "micro" else 3
        assert len(rep["colors_used"]) >= min_colors, f"{variant}.svg uses <{min_colors} brand colors: {rep['colors_used']}"
        reports[variant] = rep

    # Full mark has >= 6 clean vector paths & required semantic <g> layers
    assert reports["full"]["path_count"] >= 6, f"full.svg needs >=6 paths, got {reports['full']['path_count']}"
    assert reports["micro"]["path_count"] <= reports["full"]["path_count"], "micro.svg must not be more complex than full.svg"

    root_full = ET.fromstring(Path("/workspace/brand/full.svg").read_text(encoding="utf-8"))
    groups = {el.attrib.get("id") for el in root_full.iter() if _tag(el) == "g" and el.attrib.get("id")}
    for req in ("dome", "foliage", "base"):
        assert req in groups, f"full.svg missing <g id='{req}'> (found {sorted(groups)})"

    # Verified raster exports across 512, 32, 16px
    for fname, size in (("full-512.png", 512), ("compact-32.png", 32), ("micro-16.png", 16)):
        png = Path("/workspace/exports") / fname
        assert png.is_file() and png.stat().st_size > 100, f"Missing exports/{fname}"
        im = Image.open(png).convert("RGBA")
        assert im.size == (size, size), f"{fname} size {im.size} != {(size, size)}"
        arr = np.asarray(im)
        cov = float((arr[:, :, 3] > 20).mean())
        assert 0.12 <= cov <= 0.88, f"{fname} abnormal coverage {cov:.3f}"
        if size == 512:
            # Verify visually rich multi-color render (non-flat)
            assert float(arr[:, :, :3].std()) >= 12.0, "512px render looks flat/monochrome"
