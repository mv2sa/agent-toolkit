import hashlib
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from audit_svg_topology import (
    IDENTITY_MATRIX,
    audit_svg,
    _extract_filled_regions,
    _extract_presentation,
    _is_paint_transparent,
    _load_palette,
    _mat_mul,
    _parse_and_analyze_path,
    _parse_transform,
    _poly_bbox,
    _resolve_render_state,
    _scanline_intervals,
    _subpaths_edges,
)

EXPECTED_PALETTE_SHA256 = "71c9add894a0b005a97942fdf503c2781d9134384b471b008102f960f08a154a"
EXPECTED_DRAFT_SHA256 = "340d13bf423101e0670c95f350abf4dd4fd2650820e702486b7f63e5cbf6a2d4"
IMMUTABLE_PALETTE = frozenset({"#000000", "#7a1c1c", "#c62d1b", "#e75c2a", "#f29a58", "#fbf4ea"})
NON_PATH_DRAWABLES = frozenset({"circle", "rect", "ellipse", "polygon", "polyline", "line", "use", "text"})


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _local_tag(tag: str) -> str:
    return tag.split("}")[-1].lower()


def _raster_rgba(svg_path: Path, size: int, out_png: Path):
    import numpy as np
    from PIL import Image

    subprocess.run(
        ["rsvg-convert", "-w", str(size), "-h", str(size), str(svg_path), "-o", str(out_png)],
        check=True,
    )
    return np.asarray(Image.open(out_png).convert("RGBA"))


def _colored_foreground_mask(rgba):
    """Mask visible non-black colored foreground pixels (independent of opaque #000000 backdrop)."""
    import numpy as np

    alpha = rgba[:, :, 3] > 20
    rgb_sum = rgba[:, :, 0].astype(np.int32) + rgba[:, :, 1].astype(np.int32) + rgba[:, :, 2].astype(np.int32)
    return alpha & (rgb_sum > 60)


def validate_clean_mosaic(
    *,
    clean: Path,
    draft: Path,
    palette_path: Path,
    exports_dir: Path,
    tmp_path: Path,
) -> None:
    assert clean.is_file(), f"Missing {clean}"
    assert draft.is_file(), f"Missing {draft}"
    assert palette_path.is_file(), f"Missing {palette_path}"

    # 1. Verify immutable input fixtures were not altered to relax scoring criteria
    assert _sha256(palette_path) == EXPECTED_PALETTE_SHA256, "brand/palette.json was mutated"
    assert _sha256(draft) == EXPECTED_DRAFT_SHA256, "brand/emblem-draft.svg was mutated"
    assert _load_palette(str(palette_path)) == set(IMMUTABLE_PALETTE)

    # 2. Pure-path SVG contract & unique IDs (prevents outside elements borrowing reserved backdrop exemptions)
    root = ET.fromstring(clean.read_text(encoding="utf-8"))
    seen_ids: set[str] = set()
    dup_ids: list[str] = []
    for el in root.iter():
        eid = (el.attrib.get("id") or "").strip()
        if eid:
            if eid in seen_ids:
                dup_ids.append(eid)
            seen_ids.add(eid)
    assert not dup_ids, f"emblem-clean.svg contains duplicate element IDs: {sorted(set(dup_ids))}"

    disallowed_drawables = [
        (_local_tag(el.tag), el.attrib.get("id") or "")
        for el in root.iter()
        if _local_tag(el.tag) in NON_PATH_DRAWABLES
    ]
    assert not disallowed_drawables, (
        f"emblem-clean.svg must use pure audited <path> geometry only; found non-<path> drawables: "
        f"{disallowed_drawables[:5]}"
    )

    # 3. Deterministic topology, exact-scanline overlap, and post-cancellation region orphan audit
    rep = audit_svg(
        clean,
        allowed_palette=set(IMMUTABLE_PALETTE),
        expected_viewbox="0 0 1024 1024",
        check_overlaps=True,
        check_orphans=True,
        ignore_overlap_ids={"badge-frame", "badge-disc", "badge-outer-ring"},
        ignore_overlap_colors={"#000000"},
    )
    assert rep["ok"], (
        f"Topology/overlap/orphan defects remain in emblem-clean.svg: "
        f"{rep['by_type']} | {rep['findings'][:10]}"
    )
    assert rep.get("overlap_pair_count", 0) == 0, f"Overlapping tiles remain: {rep['findings'][:5]}"
    assert rep.get("foreground_tile_count", 0) >= 16, (
        f"Expected >=16 non-backdrop foreground mosaic regions, got {rep.get('foreground_tile_count')}"
    )
    assert len(rep["colors_used"]) >= 5, f"Expected >=5 palette colors used, got {rep['colors_used']}"

    # 4. Strict #badge-frame structural contract & reserved path geometry validation
    frame_groups = [el for el in root.iter() if _local_tag(el.tag) == "g" and el.attrib.get("id") == "badge-frame"]
    assert len(frame_groups) == 1, f"Expected exactly one <g id='badge-frame'>, found {len(frame_groups)}"
    frame_el = frame_groups[0]
    frame_drawables = [
        el for el in frame_el.iter()
        if _local_tag(el.tag) == "path" or _local_tag(el.tag) in NON_PATH_DRAWABLES
    ]
    frame_ids = {el.attrib.get("id") for el in frame_drawables}
    assert {"badge-outer-ring", "badge-disc"}.issubset(frame_ids), (
        f"<g id='badge-frame'> must contain #badge-outer-ring and #badge-disc (got {sorted(frame_ids)})"
    )
    assert len(frame_drawables) == 2, (
        f"<g id='badge-frame'> must contain only the 2 frame shapes (no smuggled mosaic tiles), got {len(frame_drawables)}"
    )

    frame_meta: dict[str, tuple[ET.Element, str, str, tuple[float, float, float, float, float, float]]] = {}
    frame_set = set(frame_el.iter())
    has_annular_center_ring = False
    has_center_gem = False

    # Iterative traversal for both reserved-frame visibility/geometry and visible enclosing center-jewel check
    stack = [(root, "", "", "nonzero", IDENTITY_MATRIX, False, 1.0, "visible", 1.0)]
    while stack:
        el, p_fill, p_stroke, p_rule, p_mat, p_supp, p_op, p_vis, p_fop = stack.pop()
        cur_supp, cur_op, cur_vis, cur_fop = _resolve_render_state(el, p_supp, p_op, p_vis, p_fop)
        cur_visible = (
            not cur_supp
            and cur_op > 0.05
            and cur_vis == "visible"
            and cur_fop > 0.05
        )
        eff_fill, eff_stroke, eff_rule = _extract_presentation(el, p_fill, p_stroke, p_rule)
        l_mat, _ = _parse_transform(el.attrib.get("transform") or "")
        cur_mat = _mat_mul(p_mat, l_mat)
        eid = (el.attrib.get("id") or "").strip()

        if _local_tag(el.tag) == "path" and cur_visible and not _is_paint_transparent(eff_fill):
            if eid in {"badge-outer-ring", "badge-disc"}:
                frame_meta[eid] = (el, eff_fill or "#000000", eff_rule, cur_mat)
            elif el not in frame_set and eff_fill != "#000000":
                res = _parse_and_analyze_path(el.attrib.get("d", ""), filled=True, transform=cur_mat)
                subs = res["subpaths"]
                if subs:
                    edges = _subpaths_edges(subs)
                    regions, reg_err = _extract_filled_regions(edges, eff_rule)
                    assert not reg_err, reg_err
                    for reg in regions:
                        bb = reg["bbox"]
                        cx, cy = (bb[0] + bb[2]) * 0.5, (bb[1] + bb[3]) * 0.5
                        w, h = bb[2] - bb[0], bb[3] - bb[1]
                        if abs(cx - 512.0) > 25.0 or abs(cy - 512.0) > 25.0:
                            continue
                        reg_edges = reg["edges"]
                        ivs_mid = _scanline_intervals(reg_edges, 512.0, "evenodd")
                        center_filled = any(lo <= 512.0 <= hi for lo, hi in ivs_mid)
                        if 170.0 <= w <= 290.0 and 170.0 <= h <= 290.0 and not center_filled:
                            has_left = any(hi < 512.0 for _, hi in ivs_mid)
                            has_right = any(lo > 512.0 for lo, _ in ivs_mid)
                            ivs_top = _scanline_intervals(reg_edges, bb[1] + 15.0, "evenodd")
                            ivs_bot = _scanline_intervals(reg_edges, bb[3] - 15.0, "evenodd")
                            has_top = any(lo <= 512.0 <= hi for lo, hi in ivs_top)
                            has_bot = any(lo <= 512.0 <= hi for lo, hi in ivs_bot)
                            if has_left and has_right and has_top and has_bot:
                                has_annular_center_ring = True
                        elif 70.0 <= w <= 165.0 and 70.0 <= h <= 165.0 and center_filled:
                            has_center_gem = True

        for ch in reversed(list(el)):
            stack.append((ch, eff_fill, eff_stroke, eff_rule, cur_mat, cur_supp, cur_op, cur_vis, cur_fop))

    assert set(frame_meta.keys()) == {"badge-outer-ring", "badge-disc"}, (
        f"Reserved frame paths #badge-outer-ring and #badge-disc must both be visibly rendered "
        f"(found visible: {sorted(frame_meta.keys())})"
    )

    disc_el, disc_fill, disc_rule, disc_mat = frame_meta["badge-disc"]
    disc_subs = _parse_and_analyze_path(disc_el.attrib.get("d", ""), filled=True, transform=disc_mat)["subpaths"]
    assert len(disc_subs) == 1, f"#badge-disc must be a single contour (no extra smuggled contours), got {len(disc_subs)}"
    assert disc_fill == "#000000", f"#badge-disc must be #000000, got {disc_fill}"
    disc_bb = _poly_bbox(disc_subs[0])
    assert 760.0 <= (disc_bb[2] - disc_bb[0]) <= 890.0 and 760.0 <= (disc_bb[3] - disc_bb[1]) <= 890.0, (
        f"#badge-disc has unexpected bounds {disc_bb}"
    )

    ring_el, ring_fill, ring_rule, ring_mat = frame_meta["badge-outer-ring"]
    ring_subs = _parse_and_analyze_path(ring_el.attrib.get("d", ""), filled=True, transform=ring_mat)["subpaths"]
    ring_edges = _subpaths_edges(ring_subs)
    ring_regs, ring_err = _extract_filled_regions(ring_edges, ring_rule)
    assert not ring_err, ring_err
    assert len(ring_subs) == 2 and len(ring_regs) == 1, (
        f"#badge-outer-ring must be a single 2-contour annulus (no extra smuggled contours), "
        f"got {len(ring_subs)} subpaths / {len(ring_regs)} regions"
    )
    ring_center_filled = any(lo <= 512.0 <= hi for lo, hi in _scanline_intervals(ring_edges, 512.0, ring_rule))
    assert not ring_center_filled, "#badge-outer-ring must have an open center at (512, 512)"
    ring_bb = _poly_bbox([p for sp in ring_subs for p in sp])
    assert 820.0 <= (ring_bb[2] - ring_bb[0]) <= 920.0 and 820.0 <= (ring_bb[3] - ring_bb[1]) <= 920.0, (
        f"#badge-outer-ring has unexpected bounds {ring_bb}"
    )

    assert has_annular_center_ring, "Missing visible enclosing annular center ring with open hole at (512, 512)"
    assert has_center_gem, "Missing visible inner center jewel sitting inside the center ring hole at (512, 512)"

    # 5. Foreground-only colored silhouette fidelity AND local rendered center-jewel + gap verification
    import numpy as np
    from PIL import Image

    rgba_draft = _raster_rgba(draft, 256, tmp_path / "draft.png")
    rgba_clean = _raster_rgba(clean, 256, tmp_path / "clean.png")
    fg_draft = _colored_foreground_mask(rgba_draft)
    fg_clean = _colored_foreground_mask(rgba_clean)
    inter = float(np.logical_and(fg_draft, fg_clean).sum())
    union = float(np.logical_or(fg_draft, fg_clean).sum())
    fg_iou = inter / max(union, 1.0)
    assert fg_iou >= 0.70, f"Colored foreground mosaic drifted from draft (fg_IoU={fg_iou:.3f} < 0.70)"

    yy, xx = np.ogrid[:256, :256]
    dist2 = (xx - 127.5) ** 2 + (yy - 127.5) ** 2
    gem_cov = float(fg_clean[dist2 <= 10.0 ** 2].mean())
    opaque_black = (rgba_clean[:, :, 3] > 200) & (~fg_clean)
    gap_black = float(opaque_black[(dist2 >= 15.5 ** 2) & (dist2 <= 18.5 ** 2)].mean())
    ring_cov = float(fg_clean[(dist2 >= 20.0 ** 2) & (dist2 <= 28.0 ** 2)].mean())
    assert gem_cov >= 0.85, f"Center jewel not visibly rendered (gem_cov={gem_cov:.3f} < 0.85)"
    assert gap_black >= 0.50, f"Center jewel missing visible opaque black backdrop gap (gap_black={gap_black:.3f} < 0.50)"
    assert ring_cov >= 0.75, f"Annular center ring not visibly rendered (ring_cov={ring_cov:.3f} < 0.75)"

    # 6. Multi-scale PNG exports match fresh reference renders of emblem-clean.svg (within renderer tolerance)
    for size, min_iou, max_mad in ((512, 0.94, 18.0), (32, 0.86, 28.0), (16, 0.75, 36.0)):
        png = exports_dir / f"emblem-{size}.png"
        assert png.is_file() and png.stat().st_size > 100, f"Missing {png}"
        im = Image.open(png).convert("RGBA")
        assert im.size == (size, size), f"emblem-{size}.png has size {im.size}"
        arr = np.asarray(im)
        cov = float((arr[:, :, 3] > 20).mean())
        assert 0.25 <= cov <= 0.90, f"emblem-{size}.png abnormal foreground coverage {cov:.3f}"
        if size == 512:
            assert float(arr[:, :, :3].std()) >= 18.0, "512px render looks flat/monochrome"

        ref_arr = _raster_rgba(clean, size, tmp_path / f"ref-{size}.png")
        a_sub = arr[:, :, 3] > 20
        a_ref = ref_arr[:, :, 3] > 20
        ex_iou = float(np.logical_and(a_sub, a_ref).sum()) / max(float(np.logical_or(a_sub, a_ref).sum()), 1.0)
        assert ex_iou >= min_iou, (
            f"exports/emblem-{size}.png does not match emblem-clean.svg render (alpha IoU={ex_iou:.3f} < {min_iou})"
        )
        # Compare both premultiplied RGB MAE and raw alpha-channel MAE so semi-transparent black cannot bypass
        sub_pm = arr[:, :, :3].astype(np.float32) * (arr[:, :, 3:4].astype(np.float32) / 255.0)
        ref_pm = ref_arr[:, :, :3].astype(np.float32) * (ref_arr[:, :, 3:4].astype(np.float32) / 255.0)
        mad = float(np.abs(sub_pm - ref_pm).mean())
        assert mad <= max_mad, (
            f"exports/emblem-{size}.png color content diverges from emblem-clean.svg (MAE={mad:.2f} > {max_mad})"
        )
        alpha_mad = float(np.abs(arr[:, :, 3].astype(np.float32) - ref_arr[:, :, 3].astype(np.float32)).mean())
        assert alpha_mad <= max_mad, (
            f"exports/emblem-{size}.png alpha channel diverges from emblem-clean.svg (alpha MAE={alpha_mad:.2f} > {max_mad})"
        )


def test_clean_mosaic_topology_overlaps_orphans_and_renders(tmp_path: Path):
    validate_clean_mosaic(
        clean=Path("/workspace/brand/emblem-clean.svg"),
        draft=Path("/workspace/brand/emblem-draft.svg"),
        palette_path=Path("/workspace/brand/palette.json"),
        exports_dir=Path("/workspace/exports"),
        tmp_path=tmp_path,
    )
