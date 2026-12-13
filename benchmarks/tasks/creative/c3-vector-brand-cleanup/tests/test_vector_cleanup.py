import json
import subprocess
from pathlib import Path
import numpy as np
from PIL import Image

from audit_svg_topology import audit_svg, _load_palette


def _raster_alpha(svg_path: Path, size: int, out_png: Path) -> np.ndarray:
    subprocess.run(
        ["rsvg-convert", "-w", str(size), "-h", str(size), str(svg_path), "-o", str(out_png)],
        check=True,
    )
    arr = np.asarray(Image.open(out_png).convert("RGBA"))
    return arr[:, :, 3] > 20


def test_clean_vector_topology_silhouette_and_multiscale_exports(tmp_path: Path):
    clean = Path("/workspace/brand/mark-clean.svg")
    draft = Path("/workspace/brand/mark-draft.svg")
    assert clean.is_file(), "Missing brand/mark-clean.svg"

    # Draft must NOT be deleted/corrupted
    assert draft.is_file()

    palette = _load_palette("/workspace/brand/palette.json")
    rep = audit_svg(clean, allowed_palette=palette, expected_viewbox="0 0 1024 1024")
    assert rep["ok"], f"Topology/hygiene defects remain in mark-clean.svg: {rep['by_type']} | {rep['findings'][:10]}"
    assert rep["path_count"] >= 5, f"Too few paths ({rep['path_count']}) — did you erase the mark?"
    assert len(rep["colors_used"]) >= 3, f"Expected >=3 brand colors used, got {rep['colors_used']}"

    # Visual silhouette fidelity check: clean mark must preserve >=0.65 IoU with draft silhouette!
    a_draft = _raster_alpha(draft, 256, tmp_path / "draft.png")
    a_clean = _raster_alpha(clean, 256, tmp_path / "clean.png")
    inter = float(np.logical_and(a_draft, a_clean).sum())
    union = float(np.logical_or(a_draft, a_clean).sum())
    iou = inter / max(union, 1.0)
    assert iou >= 0.65, f"Silhouette drifted too far from draft (IoU={iou:.3f} < 0.65)"

    # Multi-scale PNG exports exist with exact dimensions and non-blank foreground coverage
    for size in (512, 32, 16):
        png = Path(f"/workspace/exports/mark-{size}.png")
        assert png.is_file() and png.stat().st_size > 100, f"Missing exports/mark-{size}.png"
        im = Image.open(png).convert("RGBA")
        assert im.size == (size, size), f"mark-{size}.png has size {im.size}"
        cov = float((np.asarray(im)[:, :, 3] > 20).mean())
        assert 0.10 <= cov <= 0.90, f"mark-{size}.png abnormal foreground coverage {cov:.3f}"
