#!/usr/bin/env python3
"""Deterministic pure-Python SVG vector topology & hygiene auditor.

Detects real-world vector pathologies with zero third-party dependencies:
- Malformed XML, non-finite/NaN numbers, syntax errors, missing/wrong viewBox
- Forbidden elements/refs (<script>, <foreignObject>, <image>, href=, xlink:href=)
- Iterative stack traversal (handles arbitrary <g> nesting depth without RecursionError)
- Inherited presentation attributes (CSS declaration order + !important) and composed 2D SVG transforms
- Consecutive duplicate anchors and zero-length line/cubic/quadratic/arc chords
- Proper interior AND vertex-coincident self-crossing Bézier/arc/polyline loops
- Scale-invariant SVG 1.1 elliptical arc center parameterization + spectral-norm transform-aware flattening
- Unclosed filled subpaths, stray micro-artifacts, duplicate shapes, out-of-viewBox clipping, palette drift
- Optional (--check-overlaps): exact horizontal-scanline pairwise inter-path overlap area across
  rendered filled paths (respecting SVG nonzero and evenodd fill-rule winding)
- Optional (--check-orphans): post-cancellation connected filled-region decomposition (trapezoidal
  slab graph) catching micro-area slivers and minimum-boundary-distance isolated detached fragments
"""

from __future__ import annotations

import argparse
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

NUM_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
RGBA_ZERO_RE = re.compile(r"^(?:rgba|hsla)\([^,]+,[^,]+,[^,]+,\s*([0-9.eE+-]+)%?\s*\)$", re.IGNORECASE)
CSS_SLASH_ALPHA_RE = re.compile(
    r"^(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch)\([^/]+/\s*([0-9.eE+-]+)%?\s*\)$",
    re.IGNORECASE,
)
TRANSFORM_FN_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
FORBIDDEN_TAGS = {"script", "foreignobject", "image"}
NON_RENDERED_CONTAINERS = {
    "defs", "clippath", "mask", "symbol", "pattern", "marker", "metadata", "title", "desc",
}
MAX_ARC_STEPS = 4096
MAX_BEZIER_STEPS = 1024
MAX_CROSSING_PAIR_CHECKS = 500_000


def _is_paint_transparent(paint: str) -> bool:
    """Return True if an SVG fill/stroke value paints no visible alpha (none/transparent/zero-alpha)."""
    p = paint.strip().lower()
    if p in ("none", "transparent"):
        return True
    if p.startswith("#"):
        if len(p) == 5 and p[4] == "0":
            return True
        if len(p) == 9 and p[7:9] == "00":
            return True
    for pat in (RGBA_ZERO_RE, CSS_SLASH_ALPHA_RE):
        m = pat.match(p)
        if m:
            try:
                return float(m.group(1)) <= 0.0
            except ValueError:
                return False
    return False

# 2D affine matrix (a, b, c, d, e, f): x' = a*x + c*y + e, y' = b*x + d*y + f
IDENTITY_MATRIX: tuple[float, float, float, float, float, float] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _local_tag(tag: str) -> str:
    return tag.split("}")[-1].lower()


def _norm_hex(hx: str) -> str:
    norm = hx.strip().lower()
    if len(norm) == 4 and norm.startswith("#"):
        return "#" + "".join(c * 2 for c in norm[1:])
    return norm


def _parse_inline_style(style: str) -> dict[str, str]:
    """Parse CSS inline style declarations honoring source order and `!important` priority."""
    resolved: dict[str, tuple[str, bool]] = {}
    for decl in style.split(";"):
        if ":" not in decl:
            continue
        prop_raw, val_raw = decl.split(":", 1)
        prop = prop_raw.strip().lower()
        val = val_raw.strip()
        if not prop or not val:
            continue
        important = False
        if val.lower().endswith("!important"):
            important = True
            val = val[: -len("!important")].strip()
        if not val:
            continue
        prev = resolved.get(prop)
        if prev is None or important or not prev[1]:
            resolved[prop] = (val.lower(), important)
    return {k: v for k, (v, _) in resolved.items()}


def _extract_presentation(
    el: ET.Element,
    parent_fill: str,
    parent_stroke: str,
    parent_fill_rule: str,
) -> tuple[str, str, str]:
    """Resolve inherited + local fill, stroke, and fill-rule (inline CSS overrides XML attr)."""
    style_props = _parse_inline_style(el.attrib.get("style") or "")
    fill = style_props.get("fill", (el.attrib.get("fill") or "").strip().lower())
    stroke = style_props.get("stroke", (el.attrib.get("stroke") or "").strip().lower())
    fill_rule = style_props.get("fill-rule", (el.attrib.get("fill-rule") or "").strip().lower())

    if not fill or fill == "inherit":
        fill = parent_fill
    if not stroke or stroke == "inherit":
        stroke = parent_stroke
    if not fill_rule or fill_rule == "inherit":
        fill_rule = parent_fill_rule

    if fill.startswith("#") and len(fill) in (4, 7):
        fill = _norm_hex(fill)
    if stroke.startswith("#") and len(stroke) in (4, 7):
        stroke = _norm_hex(stroke)
    if fill_rule not in ("nonzero", "evenodd"):
        fill_rule = "nonzero"
    return fill, stroke, fill_rule


def _resolve_render_state(
    el: ET.Element,
    parent_suppressed: bool,
    parent_opacity: float,
    parent_visibility: str,
    parent_fill_opacity: float,
) -> tuple[bool, float, str, float]:
    """Resolve SVG rendering state, separating irreversible subtree suppression from inheritable overrides.

    - Irreversible subtree suppression: non-rendered containers (<defs>, <clipPath>, ...), `display:none`,
      and multiplicative group `opacity` (once 0, children cannot un-zero it).
    - Inheritable and overridable per element: `visibility` (`visible` overrides parent `hidden`) and
      `fill-opacity` (`1` overrides parent `0`).
    """
    suppressed = parent_suppressed or (_local_tag(el.tag) in NON_RENDERED_CONTAINERS)
    style_props = _parse_inline_style(el.attrib.get("style") or "")

    def _prop(name: str) -> str:
        return style_props.get(name, (el.attrib.get(name) or "").strip().lower())

    if _prop("display") == "none":
        suppressed = True

    eff_opacity = parent_opacity
    raw_op = _prop("opacity")
    if raw_op and raw_op != "inherit":
        try:
            op_val = max(0.0, min(1.0, float(raw_op)))
            eff_opacity = parent_opacity * op_val
        except ValueError:
            pass
    if eff_opacity <= 0.0:
        suppressed = True

    raw_vis = _prop("visibility")
    if raw_vis and raw_vis != "inherit":
        eff_visibility = raw_vis
    else:
        eff_visibility = parent_visibility

    raw_fop = _prop("fill-opacity")
    if raw_fop and raw_fop != "inherit":
        try:
            eff_fill_opacity = max(0.0, min(1.0, float(raw_fop)))
        except ValueError:
            eff_fill_opacity = parent_fill_opacity
    else:
        eff_fill_opacity = parent_fill_opacity

    return suppressed, eff_opacity, eff_visibility, eff_fill_opacity


def _mat_mul(
    m1: tuple[float, float, float, float, float, float],
    m2: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply_mat(
    m: tuple[float, float, float, float, float, float],
    pt: tuple[float, float],
) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return (a * pt[0] + c * pt[1] + e, b * pt[0] + d * pt[1] + f)


def _mat_max_scale(m: tuple[float, float, float, float, float, float]) -> float:
    """Exact largest singular value (spectral norm) of the 2x2 linear part of `m`."""
    a, b, c, d, _, _ = m
    frob2 = a * a + b * b + c * c + d * d
    det = a * d - b * c
    disc = max(0.0, frob2 * frob2 - 4.0 * det * det)
    return math.sqrt(max(0.0, 0.5 * (frob2 + math.sqrt(disc))))


def _parse_transform(raw: str) -> tuple[tuple[float, float, float, float, float, float], str | None]:
    """Parse SVG 1.1 transform list into a composed 2D affine matrix, or return an error string."""
    s = raw.strip()
    if not s:
        return IDENTITY_MATRIX, None
    mat = IDENTITY_MATRIX
    pos = 0
    n = len(s)
    while pos < n:
        while pos < n and s[pos] in " \t\r\n,":
            pos += 1
        if pos >= n:
            break
        m = TRANSFORM_FN_RE.match(s, pos)
        if not m:
            return IDENTITY_MATRIX, f"malformed transform near offset {pos}: {s[pos:pos + 24]!r}"
        pos = m.end()
        fn = m.group(1).lower()
        arg_str = m.group(2).strip()
        num_tokens = NUM_RE.findall(arg_str)
        cleaned = NUM_RE.sub("", arg_str).replace(",", "").strip()
        if cleaned:
            return IDENTITY_MATRIX, f"invalid arguments in transform {fn}({arg_str!r})"
        vals = [float(x) for x in num_tokens]
        if any(not math.isfinite(v) for v in vals):
            return IDENTITY_MATRIX, f"non-finite value in transform {fn}"

        if fn == "matrix" and len(vals) == 6:
            step = (vals[0], vals[1], vals[2], vals[3], vals[4], vals[5])
        elif fn == "translate" and len(vals) in (1, 2):
            tx = vals[0]
            ty = vals[1] if len(vals) == 2 else 0.0
            step = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif fn == "scale" and len(vals) in (1, 2):
            sx = vals[0]
            sy = vals[1] if len(vals) == 2 else sx
            step = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif fn == "rotate" and len(vals) in (1, 3):
            rad = math.radians(vals[0])
            ca, sa = math.cos(rad), math.sin(rad)
            rot = (ca, sa, -sa, ca, 0.0, 0.0)
            if len(vals) == 3:
                cx, cy = vals[1], vals[2]
                step = _mat_mul(_mat_mul((1.0, 0.0, 0.0, 1.0, cx, cy), rot), (1.0, 0.0, 0.0, 1.0, -cx, -cy))
            else:
                step = rot
        elif fn == "skewx" and len(vals) == 1:
            step = (1.0, 0.0, math.tan(math.radians(vals[0])), 1.0, 0.0, 0.0)
        elif fn == "skewy" and len(vals) == 1:
            step = (1.0, math.tan(math.radians(vals[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            return IDENTITY_MATRIX, f"unsupported transform {fn} with {len(vals)} args"
        mat = _mat_mul(mat, step)
    return mat, None


def _tokenize_d(d: str) -> tuple[list[tuple[str, Any]], list[str]]:
    """Tokenize SVG path `d` attribute, honoring SVG 1.1 compact arc flag grammar (`a10 10 0 0110 10`)."""
    tokens: list[tuple[str, Any]] = []
    errors: list[str] = []
    i = 0
    n = len(d)
    active_cmd = ""
    arc_param_idx = 0

    while i < n:
        ch = d[i]
        if ch in " \t\r\n,":
            i += 1
            continue
        if ch in "MmLlHhVvCcSsQqTtAaZz":
            tokens.append(("cmd", ch))
            active_cmd = ch
            arc_param_idx = 0
            i += 1
            continue
        if active_cmd in ("A", "a") and (arc_param_idx % 7) in (3, 4) and ch in ("0", "1"):
            tokens.append(("num", float(int(ch))))
            arc_param_idx += 1
            i += 1
            continue
        m = NUM_RE.match(d, i)
        if m:
            val = float(m.group(0))
            if not math.isfinite(val):
                errors.append(f"non-finite number {m.group(0)}")
            else:
                tokens.append(("num", val))
            if active_cmd in ("A", "a"):
                arc_param_idx += 1
            i = m.end()
            continue
        if d[i : i + 3].lower() == "nan" or d[i : i + 3].lower() == "inf":
            errors.append(f"non-finite token at offset {i}")
            i += 3
            continue
        errors.append(f"unexpected character {ch!r} at offset {i}")
        i += 1
    return tokens, errors


def _cubic_pt(p0, p1, p2, p3, t: float) -> tuple[float, float]:
    u = 1.0 - t
    x = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
    y = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
    return (x, y)


def _quad_pt(p0, p1, p2, t: float) -> tuple[float, float]:
    u = 1.0 - t
    x = u**2 * p0[0] + 2 * u * t * p1[0] + t**2 * p2[0]
    y = u**2 * p0[1] + 2 * u * t * p1[1] + t**2 * p2[1]
    return (x, y)


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _cross(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
    return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])


def _sample_arc(
    p1: tuple[float, float],
    p2: tuple[float, float],
    rx: float,
    ry: float,
    phi_deg: float,
    large_arc: int,
    sweep: int,
    steps: int | None = None,
    max_sagitta: float = 0.005,
) -> tuple[list[tuple[float, float]], str | None]:
    """Sample an SVG elliptical arc (SVG 1.1 Appendix F.6.5/F.6.6) with scale-invariant center math.

    Uses dimensionless normalized coordinates `(x1p/rx, y1p/ry)` so arbitrarily small local coordinates
    under large `scale()` transforms never suffer fourth-power denominator underflow.
    """
    rx, ry = abs(rx), abs(ry)
    if rx == 0.0 or ry == 0.0 or _dist(p1, p2) == 0.0:
        return [p2], None
    phi = math.radians(phi_deg)
    cp, sp = math.cos(phi), math.sin(phi)
    dx2 = (p1[0] - p2[0]) * 0.5
    dy2 = (p1[1] - p2[1]) * 0.5
    x1p = cp * dx2 + sp * dy2
    y1p = -sp * dx2 + cp * dy2

    # Subnormal-safe SVG radius correction: normalize by r_ref = max(rx, ry) BEFORE dividing x1p/y1p
    # so even subnormal radii like 1e-310 never overflow x1p / rx!
    r_ref = max(rx, ry)
    nrx = rx / r_ref
    nry = ry / r_ref
    if nrx == 0.0 or nry == 0.0:
        return [p2], "degenerate arc aspect ratio underflows during radius correction"
    chord_scale = math.hypot(x1p / nrx, y1p / nry)
    if chord_scale == 0.0:
        return [p2], None
    if not math.isfinite(chord_scale):
        return [p2], "non-finite arc chord scale during SVG radius correction"

    if chord_scale > r_ref:
        rx = nrx * chord_scale
        ry = nry * chord_scale
        u = x1p / rx
        v = y1p / ry
        lam = 1.0
    else:
        s_ratio = chord_scale / r_ref
        u = x1p / rx
        v = y1p / ry
        lam = s_ratio * s_ratio

    if not (math.isfinite(rx) and math.isfinite(ry) and math.isfinite(u) and math.isfinite(v)) or rx == 0.0 or ry == 0.0:
        return [p2], "non-finite arc radius after SVG radius correction"

    # Scale-invariant center factor: sqrt((1 - lam) / lam) (overflow-safe via math.hypot!)
    coef = math.sqrt(max(0.0, (1.0 - lam) / lam))
    if bool(large_arc) == bool(sweep):
        coef = -coef

    cxp = coef * (rx * v)
    cyp = coef * (-ry * u)
    cx = cp * cxp - sp * cyp + (p1[0] + p2[0]) * 0.5
    cy = sp * cxp + cp * cyp + (p1[1] + p2[1]) * 0.5
    if not (math.isfinite(cx) and math.isfinite(cy)):
        return [p2], "non-finite arc center after SVG parameterization"

    def _vec_angle(ux: float, uy: float, vx: float, vy: float) -> float:
        dot = ux * vx + uy * vy
        mag = math.hypot(ux, uy) * math.hypot(vx, vy)
        cos_v = max(-1.0, min(1.0, dot / (mag or 1.0)))
        ang = math.acos(cos_v)
        return -ang if (ux * vy - uy * vx) < 0.0 else ang

    t1 = _vec_angle(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = _vec_angle(
        (x1p - cxp) / rx,
        (y1p - cyp) / ry,
        (-x1p - cxp) / rx,
        (-y1p - cyp) / ry,
    )
    if not sweep and dt > 0.0:
        dt -= 2.0 * math.pi
    elif sweep and dt < 0.0:
        dt += 2.0 * math.pi

    budget_err: str | None = None
    if steps is None:
        r_max = max(rx, ry)
        if r_max > max_sagitta and max_sagitta > 0.0:
            cos_half = max(-1.0, min(1.0, 1.0 - max_sagitta / r_max))
            max_dtheta = max(2.0 * math.acos(cos_half), 1e-6)
            needed = max(16, int(math.ceil(abs(dt) / max_dtheta)))
            if needed > MAX_ARC_STEPS:
                budget_err = (
                    f"arc requires {needed} segments to satisfy sagitta tolerance {max_sagitta:.6g} "
                    f"(exceeds MAX_ARC_STEPS={MAX_ARC_STEPS})"
                )
                steps = MAX_ARC_STEPS
            else:
                steps = needed
        else:
            steps = 16

    pts: list[tuple[float, float]] = []
    for s in range(1, steps + 1):
        th = t1 + dt * (s / steps)
        ex = rx * math.cos(th)
        ey = ry * math.sin(th)
        pts.append((cp * ex - sp * ey + cx, sp * ex + cp * ey + cy))
    pts[-1] = p2
    return pts, budget_err


def _seg_intersect_proper(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
    eps: float = 1e-6,
) -> bool:
    """Return True if open line segments (a,b) and (c,d) properly cross in their interiors."""
    if max(a[0], b[0]) < min(c[0], d[0]) - eps or max(c[0], d[0]) < min(a[0], b[0]) - eps:
        return False
    if max(a[1], b[1]) < min(c[1], d[1]) - eps or max(c[1], d[1]) < min(a[1], b[1]) - eps:
        return False
    c1 = _cross(a, b, c)
    c2 = _cross(a, b, d)
    c3 = _cross(c, d, a)
    c4 = _cross(c, d, b)
    return ((c1 > eps and c2 < -eps) or (c1 < -eps and c2 > eps)) and (
        (c3 > eps and c4 < -eps) or (c3 < -eps and c4 > eps)
    )


def _point_on_open_segment(
    pt: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
    eps: float = 1e-5,
) -> bool:
    dx, dy = b[0] - a[0], b[1] - a[1]
    len2 = dx * dx + dy * dy
    if len2 <= eps * eps:
        return False
    t = ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / len2
    if t <= 1e-5 or t >= 1.0 - 1e-5:
        return False
    proj_x = a[0] + t * dx
    proj_y = a[1] + t * dy
    return math.hypot(pt[0] - proj_x, pt[1] - proj_y) <= eps


def _segments_alternating_at_vertex(
    center: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    q1: tuple[float, float],
    q2: tuple[float, float],
) -> bool:
    a_p1 = math.atan2(p1[1] - center[1], p1[0] - center[0])
    a_p2 = math.atan2(p2[1] - center[1], p2[0] - center[0])
    a_q1 = math.atan2(q1[1] - center[1], q1[0] - center[0])
    a_q2 = math.atan2(q2[1] - center[1], q2[0] - center[0])
    rays = sorted([(a_p1, 0), (a_p2, 0), (a_q1, 1), (a_q2, 1)], key=lambda x: x[0])
    for k in range(4):
        da = (rays[(k + 1) % 4][0] - rays[k][0]) % (2.0 * math.pi)
        if da < 1e-4:
            return False
    labels = [r[1] for r in rays]
    return labels in ([0, 1, 0, 1], [1, 0, 1, 0])


def _find_self_crossing(clean_pts: list[tuple[float, float]]) -> tuple[int, int] | None:
    """Detect proper interior AND vertex-coincident self-crossings (distinguishing tangencies)."""
    m_seg = len(clean_pts) - 1
    if m_seg < 3:
        return None
    is_loop = _dist(clean_pts[0], clean_pts[-1]) < 1e-3
    n_verts = m_seg if is_loop else len(clean_pts)

    for i in range(m_seg):
        a, b = clean_pts[i], clean_pts[i + 1]
        for j in range(i + 2, m_seg):
            if is_loop and i == 0 and j == m_seg - 1:
                continue
            c, d_pt = clean_pts[j], clean_pts[j + 1]
            if _seg_intersect_proper(a, b, c, d_pt):
                return (i, j)

    def _incident(k: int) -> tuple[tuple[float, float], tuple[float, float]] | None:
        if is_loop:
            return (clean_pts[(k - 1) % n_verts], clean_pts[(k + 1) % n_verts])
        if 0 < k < n_verts - 1:
            return (clean_pts[k - 1], clean_pts[k + 1])
        return None

    for k in range(n_verts):
        inc = _incident(k)
        if inc is None:
            continue
        v = clean_pts[k]
        v_prev, v_next = inc
        for j in range(m_seg):
            if j == k or (j + 1) % n_verts == k or (not is_loop and (j == k or j + 1 == k)):
                continue
            c, d_pt = clean_pts[j], clean_pts[j + 1]
            if _point_on_open_segment(v, c, d_pt, eps=1e-4):
                s1 = _cross(c, d_pt, v_prev)
                s2 = _cross(c, d_pt, v_next)
                if (s1 > 1e-6 and s2 < -1e-6) or (s1 < -1e-6 and s2 > 1e-6):
                    return (k, j)

    for i in range(n_verts):
        inc_i = _incident(i)
        if inc_i is None:
            continue
        vi = clean_pts[i]
        for j in range(i + 2, n_verts):
            if is_loop and i == 0 and j == n_verts - 1:
                continue
            if _dist(vi, clean_pts[j]) > 1e-4:
                continue
            inc_j = _incident(j)
            if inc_j is None:
                continue
            if _segments_alternating_at_vertex(vi, inc_i[0], inc_i[1], inc_j[0], inc_j[1]):
                return (i, j)

    return None


def _poly_bbox(poly: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return (min(xs), min(ys), max(xs), max(ys))


def _poly_signed_area(poly: list[tuple[float, float]]) -> float:
    n = len(poly)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s * 0.5


def _poly_abs_area(poly: list[tuple[float, float]]) -> float:
    return abs(_poly_signed_area(poly))


def _point_in_poly_evenodd(
    pt: tuple[float, float],
    poly: list[tuple[float, float]],
    bbox: tuple[float, float, float, float] | None = None,
) -> bool:
    x, y = pt
    if bbox is not None and (x < bbox[0] or x > bbox[2] or y < bbox[1] or y > bbox[3]):
        return False
    n = len(poly)
    if n < 3:
        return False
    inside = False
    x1, y1 = poly[-1]
    for x2, y2 in poly:
        if (y1 > y) != (y2 > y):
            x_int = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < x_int:
                inside = not inside
        x1, y1 = x2, y2
    return inside


def _subpaths_edges(
    subpaths: list[list[tuple[float, float]]],
) -> list[tuple[float, float, float, float]]:
    """Extract non-degenerate edges from subpaths."""
    edges: list[tuple[float, float, float, float]] = []
    for poly in subpaths:
        n = len(poly)
        if n < 3:
            continue
        x1, y1 = poly[-1]
        for x2, y2 in poly:
            if abs(y2 - y1) > 1e-12 or abs(x2 - x1) > 1e-12:
                edges.append((x1, y1, x2, y2))
            x1, y1 = x2, y2
    return edges


def _edge_intersection_y(
    e1: tuple[float, float, float, float],
    e2: tuple[float, float, float, float],
) -> float | None:
    x1, y1, x2, y2 = e1
    x3, y3, x4, y4 = e2
    if max(x1, x2) < min(x3, x4) - 1e-9 or max(x3, x4) < min(x1, x2) - 1e-9:
        return None
    if max(y1, y2) < min(y3, y4) - 1e-9 or max(y3, y4) < min(y1, y2) - 1e-9:
        return None
    dx1, dy1 = x2 - x1, y2 - y1
    dx2, dy2 = x4 - x3, y4 - y3
    denom = dx1 * dy2 - dy1 * dx2
    if abs(denom) < 1e-12:
        return None
    rx, ry = x3 - x1, y3 - y1
    t = (rx * dy2 - ry * dx2) / denom
    u = (rx * dy1 - ry * dx1) / denom
    if 0.0 < t < 1.0 and 0.0 < u < 1.0:
        return y1 + t * dy1
    return None


def _collect_internal_crossing_ys(
    edges: list[tuple[float, float, float, float]],
    y_lo: float | None = None,
    y_hi: float | None = None,
) -> tuple[set[float], str | None]:
    """Find all internal edge-crossing y-values via y-sorted sweep-line (fail-closed if budget exceeded)."""
    non_horiz = [
        (min(e[1], e[3]), max(e[1], e[3]), min(e[0], e[2]), max(e[0], e[2]), e)
        for e in edges
        if abs(e[3] - e[1]) > 1e-12
    ]
    non_horiz.sort(key=lambda item: item[0])
    ys: set[float] = set()
    checks = 0
    n = len(non_horiz)
    for i in range(n):
        y1_lo, y1_hi, x1_lo, x1_hi, e1 = non_horiz[i]
        for j in range(i + 1, n):
            y2_lo, y2_hi, x2_lo, x2_hi, e2 = non_horiz[j]
            if y2_lo >= y1_hi - 1e-9:
                break
            if x1_hi < x2_lo - 1e-9 or x2_hi < x1_lo - 1e-9:
                continue
            checks += 1
            if checks > MAX_CROSSING_PAIR_CHECKS:
                return ys, f"scanline crossing budget exceeded ({MAX_CROSSING_PAIR_CHECKS} active edge checks)"
            yi = _edge_intersection_y(e1, e2)
            if yi is not None:
                if (y_lo is None or yi > y_lo) and (y_hi is None or yi < y_hi):
                    ys.add(yi)
    return ys, None


def _collect_cross_pair_ys(
    ea: list[tuple[float, float, float, float]],
    eb: list[tuple[float, float, float, float]],
    y_lo: float,
    y_hi: float,
) -> tuple[set[float], str | None]:
    """Find all A x B edge-crossing y-values inside (y_lo, y_hi) via y-sorted sweep-line."""
    sa = sorted(
        [(min(e[1], e[3]), max(e[1], e[3]), min(e[0], e[2]), max(e[0], e[2]), e) for e in ea if abs(e[3] - e[1]) > 1e-12],
        key=lambda item: item[0],
    )
    sb = sorted(
        [(min(e[1], e[3]), max(e[1], e[3]), min(e[0], e[2]), max(e[0], e[2]), e) for e in eb if abs(e[3] - e[1]) > 1e-12],
        key=lambda item: item[0],
    )
    ys: set[float] = set()
    checks = 0
    j_start = 0
    nb = len(sb)
    for y1_lo, y1_hi, x1_lo, x1_hi, e1 in sa:
        while j_start < nb and sb[j_start][1] <= y1_lo + 1e-9:
            j_start += 1
        for j in range(j_start, nb):
            y2_lo, y2_hi, x2_lo, x2_hi, e2 = sb[j]
            if y2_lo >= y1_hi - 1e-9:
                break
            if x1_hi < x2_lo - 1e-9 or x2_hi < x1_lo - 1e-9:
                continue
            checks += 1
            if checks > MAX_CROSSING_PAIR_CHECKS:
                return ys, f"scanline pair crossing budget exceeded ({MAX_CROSSING_PAIR_CHECKS} active edge checks)"
            yi = _edge_intersection_y(e1, e2)
            if yi is not None and y_lo < yi < y_hi:
                ys.add(yi)
    return ys, None


def _scanline_intervals(
    edges: list[tuple[float, float, float, float]],
    y: float,
    fill_rule: str,
) -> list[tuple[float, float]]:
    """Compute exact 1D filled x-intervals along horizontal scanline `y` for nonzero or evenodd fill."""
    crossings: list[tuple[float, int]] = []
    for x1, y1, x2, y2 in edges:
        if (y1 > y) != (y2 > y):
            xc = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            crossings.append((xc, 1 if y2 > y1 else -1))
    if len(crossings) < 2:
        return []
    crossings.sort(key=lambda item: item[0])

    intervals: list[tuple[float, float]] = []
    if fill_rule == "evenodd":
        inside = False
        x_start = 0.0
        for xc, _ in crossings:
            if not inside:
                x_start = xc
                inside = True
            else:
                if xc > x_start + 1e-9:
                    intervals.append((x_start, xc))
                inside = False
    else:
        wind = 0
        inside = False
        x_start = 0.0
        for xc, dw in crossings:
            wind += dw
            now_in = wind != 0
            if not inside and now_in:
                x_start = xc
                inside = True
            elif inside and not now_in:
                if xc > x_start + 1e-9:
                    intervals.append((x_start, xc))
                inside = False
    return intervals


def _scanline_slab_trapezoids(
    edges: list[tuple[float, float, float, float]],
    ya: float,
    yb: float,
    fill_rule: str,
) -> list[tuple[float, float, float, float, float]]:
    """Return exact filled trapezoids in slab [ya, yb]: (x_bot_L, x_bot_R, x_top_L, x_top_R, area).

    Because no edge starts, ends, or crosses strictly inside (ya, yb), sorting active crossing edges
    at `ym = (ya + yb) / 2` gives exact linear left/right boundary x-coordinates at both `ya` and `yb`.
    """
    ym = 0.5 * (ya + yb)
    dy = yb - ya
    crossings: list[tuple[float, int, float, float]] = []
    for x1, y1, x2, y2 in edges:
        if (y1 > ym) != (y2 > ym):
            inv = (x2 - x1) / (y2 - y1)
            xm = x1 + (ym - y1) * inv
            xb = x1 + (ya - y1) * inv
            xt = x1 + (yb - y1) * inv
            crossings.append((xm, 1 if y2 > y1 else -1, xb, xt))
    if len(crossings) < 2:
        return []
    crossings.sort(key=lambda item: item[0])

    traps: list[tuple[float, float, float, float, float]] = []

    def _append_or_merge(xb_l: float, xb_r: float, xt_l: float, xt_r: float, area: float) -> None:
        if traps:
            p_bl, p_br, p_tl, p_tr, p_area = traps[-1]
            if abs(xb_l - p_br) <= 1e-6 and abs(xt_l - p_tr) <= 1e-6:
                traps[-1] = (p_bl, xb_r, p_tl, xt_r, p_area + area)
                return
        traps.append((xb_l, xb_r, xt_l, xt_r, area))

    if fill_rule == "evenodd":
        inside = False
        xm_l = xb_l = xt_l = 0.0
        for xm, _, xb, xt in crossings:
            if not inside:
                xm_l, xb_l, xt_l = xm, xb, xt
                inside = True
            else:
                if xm > xm_l + 1e-9:
                    _append_or_merge(xb_l, xb, xt_l, xt, dy * (xm - xm_l))
                inside = False
    else:
        wind = 0
        inside = False
        xm_l = xb_l = xt_l = 0.0
        for xm, dw, xb, xt in crossings:
            wind += dw
            now_in = wind != 0
            if not inside and now_in:
                xm_l, xb_l, xt_l = xm, xb, xt
                inside = True
            elif inside and not now_in:
                if xm > xm_l + 1e-9:
                    _append_or_merge(xb_l, xb, xt_l, xt, dy * (xm - xm_l))
                inside = False
    return traps


def _extract_filled_regions(
    edges: list[tuple[float, float, float, float]],
    fill_rule: str,
) -> tuple[list[dict[str, Any]], str | None]:
    """Decompose a rendered <path> into its exact connected filled regions after fill-rule resolution.

    Handles arbitrary `evenodd` and `nonzero` cancellation, intersecting contours, holes, and
    nested islands inside holes/canceled strips by building the exact trapezoidal slab graph.
    """
    if len(edges) < 3:
        return [], None
    ys_set: set[float] = set()
    for _, y1, _, y2 in edges:
        ys_set.add(y1)
        ys_set.add(y2)
    cross_ys, err = _collect_internal_crossing_ys(edges)
    if err:
        return [], err
    ys_set.update(cross_ys)
    ys = sorted(ys_set)

    # Collect trapezoids per slab and connect adjacent slabs whose horizontal boundaries overlap/touch
    trap_nodes: list[tuple[float, float, float, float, float, float, float]] = []
    # (ya, yb, xb_l, xb_r, xt_l, xt_r, area)
    prev_slab_indices: list[int] = []
    prev_y_top: float | None = None
    uf: list[int] = []

    def _find(x: int) -> int:
        while uf[x] != x:
            uf[x] = uf[uf[x]]
            x = uf[x]
        return x

    def _union(x: int, y: int) -> None:
        rx, ry = _find(x), _find(y)
        if rx != ry:
            uf[ry] = rx

    for k in range(len(ys) - 1):
        ya, yb = ys[k], ys[k + 1]
        if yb - ya <= 1e-9:
            continue
        slab_traps = _scanline_slab_trapezoids(edges, ya, yb, fill_rule)
        cur_indices: list[int] = []
        for xb_l, xb_r, xt_l, xt_r, area in slab_traps:
            tid = len(trap_nodes)
            trap_nodes.append((ya, yb, xb_l, xb_r, xt_l, xt_r, area))
            uf.append(tid)
            if cur_indices:
                prev_tid = cur_indices[-1]
                _, _, _, p_br, _, p_tr, _ = trap_nodes[prev_tid]
                if xb_l <= p_br + 1e-6 or xt_l <= p_tr + 1e-6:
                    _union(prev_tid, tid)
            cur_indices.append(tid)

        if prev_slab_indices and prev_y_top is not None and abs(ya - prev_y_top) <= 1e-7:
            # Two-pointer horizontal interval connectivity along shared scanline y = ya
            p_i = 0
            c_i = 0
            np_i, nc_i = len(prev_slab_indices), len(cur_indices)
            while p_i < np_i and c_i < nc_i:
                pid = prev_slab_indices[p_i]
                cid = cur_indices[c_i]
                _, _, _, _, p_tl, p_tr, _ = trap_nodes[pid]
                _, _, c_bl, c_br, _, _, _ = trap_nodes[cid]
                if min(p_tr, c_br) >= max(p_tl, c_bl) - 1e-6:
                    _union(pid, cid)
                if p_tr < c_br:
                    p_i += 1
                else:
                    c_i += 1

        prev_slab_indices = cur_indices
        prev_y_top = yb

    if not trap_nodes:
        return [], None

    grouped: dict[int, list[int]] = {}
    for tid in range(len(trap_nodes)):
        grouped.setdefault(_find(tid), []).append(tid)

    regions: list[dict[str, Any]] = []
    for root_id in sorted(grouped):
        tids = grouped[root_id]
        area = 0.0
        min_x = float("inf")
        min_y = float("inf")
        max_x = float("-inf")
        max_y = float("-inf")
        r_edges: list[tuple[float, float, float, float]] = []
        for tid in tids:
            ya, yb, xb_l, xb_r, xt_l, xt_r, ta = trap_nodes[tid]
            area += ta
            min_x = min(min_x, xb_l, xt_l)
            max_x = max(max_x, xb_r, xt_r)
            min_y = min(min_y, ya)
            max_y = max(max_y, yb)
            # Left and right slanted trapezoid sides lie strictly on the true rendered region boundary
            r_edges.append((xb_l, ya, xt_l, yb))
            r_edges.append((xb_r, ya, xt_r, yb))
            # Include top/bottom caps for tiny horizontal slivers so boundary distance is exact
            if abs(xb_r - xb_l) > 1e-6:
                r_edges.append((xb_l, ya, xb_r, ya))
            if abs(xt_r - xt_l) > 1e-6:
                r_edges.append((xt_l, yb, xt_r, yb))
        regions.append({
            "area": area,
            "bbox": (min_x, min_y, max_x, max_y),
            "edges": r_edges,
        })
    return regions, None


def _interval_overlap_len(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    i, j = 0, 0
    total = 0.0
    na, nb = len(a), len(b)
    while i < na and j < nb:
        lo = max(a[i][0], b[j][0])
        hi = min(a[i][1], b[j][1])
        if hi > lo:
            total += hi - lo
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return total


def _exact_overlap_area(
    edges_a: list[tuple[float, float, float, float]],
    rule_a: str,
    bb_a: tuple[float, float, float, float],
    edges_b: list[tuple[float, float, float, float]],
    rule_b: str,
    bb_b: tuple[float, float, float, float],
) -> tuple[float, str | None]:
    """Exact horizontal-scanline intersection area between two rendered paths (fail-closed on budget)."""
    ix0 = max(bb_a[0], bb_b[0])
    iy0 = max(bb_a[1], bb_b[1])
    ix1 = min(bb_a[2], bb_b[2])
    iy1 = min(bb_a[3], bb_b[3])
    if ix1 - ix0 <= 1e-6 or iy1 - iy0 <= 1e-6:
        return 0.0, None

    ea = [e for e in edges_a if max(e[1], e[3]) > iy0 + 1e-9 and min(e[1], e[3]) < iy1 - 1e-9]
    eb = [e for e in edges_b if max(e[1], e[3]) > iy0 + 1e-9 and min(e[1], e[3]) < iy1 - 1e-9]
    if not ea or not eb:
        return 0.0, None

    ys_set: set[float] = {iy0, iy1}
    for e in ea:
        if iy0 < e[1] < iy1:
            ys_set.add(e[1])
        if iy0 < e[3] < iy1:
            ys_set.add(e[3])
    for e in eb:
        if iy0 < e[1] < iy1:
            ys_set.add(e[1])
        if iy0 < e[3] < iy1:
            ys_set.add(e[3])

    ea_box = [e for e in ea if max(e[0], e[2]) >= ix0 - 1e-6 and min(e[0], e[2]) <= ix1 + 1e-6]
    eb_box = [e for e in eb if max(e[0], e[2]) >= ix0 - 1e-6 and min(e[0], e[2]) <= ix1 + 1e-6]

    ab_ys, err = _collect_cross_pair_ys(ea_box, eb_box, iy0, iy1)
    if err:
        return 0.0, err
    ys_set.update(ab_ys)

    for box_edges in (ea_box, eb_box):
        int_ys, ierr = _collect_internal_crossing_ys(box_edges, y_lo=iy0, y_hi=iy1)
        if ierr:
            return 0.0, ierr
        ys_set.update(int_ys)

    ys = sorted(ys_set)
    area = 0.0
    for k in range(len(ys) - 1):
        ya, yb = ys[k], ys[k + 1]
        dy = yb - ya
        if dy <= 1e-9:
            continue
        ym = 0.5 * (ya + yb)
        ia = _scanline_intervals(ea, ym, rule_a)
        if not ia:
            continue
        ib = _scanline_intervals(eb, ym, rule_b)
        if not ib:
            continue
        area += dy * _interval_overlap_len(ia, ib)
    return area, None


def _bbox_dist(
    b1: tuple[float, float, float, float],
    b2: tuple[float, float, float, float],
) -> float:
    dx = max(0.0, b1[0] - b2[2], b2[0] - b1[2])
    dy = max(0.0, b1[1] - b2[3], b2[1] - b1[3])
    return math.hypot(dx, dy)


def _point_to_seg_dist(
    px: float,
    py: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> float:
    dx, dy = x2 - x1, y2 - y1
    len2 = dx * dx + dy * dy
    if len2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / len2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _min_boundary_dist(
    edges_a: list[tuple[float, float, float, float]],
    bb_a: tuple[float, float, float, float],
    edges_b: list[tuple[float, float, float, float]],
    bb_b: tuple[float, float, float, float],
    cutoff: float,
) -> float:
    """Compute minimum Euclidean boundary distance between two regions (early-exit <= cutoff)."""
    lb = _bbox_dist(bb_a, bb_b)
    if lb > cutoff:
        return lb

    best = float("inf")
    for x1, y1, x2, y2 in edges_a:
        eb_a = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
        if _bbox_dist(eb_a, bb_b) >= best:
            continue
        for u1, v1, u2, v2 in edges_b:
            if _seg_intersect_proper((x1, y1), (x2, y2), (u1, v1), (u2, v2)):
                return 0.0
            d = min(
                _point_to_seg_dist(x1, y1, u1, v1, u2, v2),
                _point_to_seg_dist(x2, y2, u1, v1, u2, v2),
                _point_to_seg_dist(u1, v1, x1, y1, x2, y2),
                _point_to_seg_dist(u2, v2, x1, y1, x2, y2),
            )
            if d < best:
                best = d
                if best <= cutoff:
                    return best
    return best


def _cubic_steps(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    mat_scale: float,
    max_err: float = 0.005,
) -> tuple[int, str | None]:
    """Flatness-bounded uniform subdivision count for a cubic Bézier (Wang's theorem; fail-closed)."""
    d1 = math.hypot(p0[0] - 2.0 * p1[0] + p2[0], p0[1] - 2.0 * p1[1] + p2[1])
    d2 = math.hypot(p1[0] - 2.0 * p2[0] + p3[0], p1[1] - 2.0 * p2[1] + p3[1])
    m_c = max(d1, d2) * max(mat_scale, 1e-9)
    if m_c <= max_err:
        return 16, None
    needed = max(16, int(math.ceil(math.sqrt(0.75 * m_c / max_err))))
    if needed > MAX_BEZIER_STEPS:
        return (
            MAX_BEZIER_STEPS,
            f"cubic curve requires {needed} segments to satisfy tolerance {max_err:.6g} "
            f"(exceeds MAX_BEZIER_STEPS={MAX_BEZIER_STEPS})",
        )
    return needed, None


def _quad_steps(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    mat_scale: float,
    max_err: float = 0.005,
) -> tuple[int, str | None]:
    """Flatness-bounded uniform subdivision count for a quadratic Bézier (err <= m_q / (4*n^2); fail-closed)."""
    m_q = math.hypot(p0[0] - 2.0 * p1[0] + p2[0], p0[1] - 2.0 * p1[1] + p2[1]) * max(mat_scale, 1e-9)
    if m_q <= max_err:
        return 12, None
    needed = max(12, int(math.ceil(math.sqrt(m_q / (4.0 * max_err)))))
    if needed > MAX_BEZIER_STEPS:
        return (
            MAX_BEZIER_STEPS,
            f"quadratic curve requires {needed} segments to satisfy tolerance {max_err:.6g} "
            f"(exceeds MAX_BEZIER_STEPS={MAX_BEZIER_STEPS})",
        )
    return needed, None


def _parse_and_analyze_path(
    d: str,
    filled: bool,
    transform: tuple[float, float, float, float, float, float] = IDENTITY_MATRIX,
    max_curve_err: float = 0.005,
) -> dict[str, Any]:
    tokens, errs = _tokenize_d(d)
    findings: list[dict[str, Any]] = []
    for e in errs:
        findings.append({"type": "syntax_error", "detail": e})
    if errs or not tokens:
        if not tokens:
            findings.append({"type": "syntax_error", "detail": "empty path d attribute"})
        return {"findings": findings, "points": [], "subpaths": [], "sig": ""}

    idx = 0
    n = len(tokens)
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    last_ctrl: tuple[float, float] | None = None
    last_cmd = ""
    aborted = False
    mat_scale = _mat_max_scale(transform)
    # Zero-length chord tolerance in local path coordinates (scales inversely with transform)
    local_zero_tol = 1e-3 / max(mat_scale, 1.0)

    subpaths: list[dict[str, Any]] = []
    cur_sp: dict[str, Any] | None = None

    def take(k: int) -> list[float] | None:
        nonlocal idx
        if idx + k > n:
            return None
        vals: list[float] = []
        for j in range(k):
            if tokens[idx + j][0] != "num":
                return None
            vals.append(tokens[idx + j][1])
        idx += k
        return vals

    def has_num() -> bool:
        return idx < n and tokens[idx][0] == "num"

    while idx < n and not aborted:
        if tokens[idx][0] == "cmd":
            cmd = tokens[idx][1]
            idx += 1
        elif last_cmd:
            cmd = "L" if last_cmd == "M" else ("l" if last_cmd == "m" else last_cmd)
        else:
            findings.append({"type": "syntax_error", "detail": "path must start with M/m"})
            aborted = True
            break

        if cmd in ("M", "m"):
            xy = take(2)
            if xy is None:
                findings.append({"type": "syntax_error", "detail": f"truncated {cmd}"})
                aborted = True
                break
            nx = xy[0] if cmd == "M" else cur[0] + xy[0]
            ny = xy[1] if cmd == "M" else cur[1] + xy[1]
            cur = (nx, ny)
            start = cur
            cur_sp = {"start": start, "anchors": [start], "poly": [start], "closed": False}
            subpaths.append(cur_sp)
            last_ctrl = None
            last_cmd = cmd
            while has_num():
                lxy = take(2)
                if lxy is None:
                    findings.append({"type": "syntax_error", "detail": f"truncated implicit line after {cmd}"})
                    aborted = True
                    break
                end = (lxy[0], lxy[1]) if cmd == "M" else (cur[0] + lxy[0], cur[1] + lxy[1])
                if _dist(cur, end) < local_zero_tol:
                    findings.append({"type": "duplicate_anchor", "at": [round(end[0], 2), round(end[1], 2)]})
                    findings.append({"type": "zero_length_segment", "cmd": "L", "at": [round(end[0], 2), round(end[1], 2)]})
                cur_sp["anchors"].append(end)
                cur_sp["poly"].append(end)
                cur = end
            continue

        if cur_sp is None:
            findings.append({"type": "syntax_error", "detail": f"command {cmd} before M"})
            aborted = True
            break

        if cmd in ("Z", "z"):
            if _dist(cur, start) > local_zero_tol:
                cur_sp["poly"].append(start)
            cur = start
            cur_sp["closed"] = True
            last_ctrl = None
            last_cmd = ""
            continue

        if cmd in ("L", "l", "H", "h", "V", "v"):
            k = 2 if cmd in ("L", "l") else 1
            while True:
                vals = take(k)
                if vals is None:
                    findings.append({"type": "syntax_error", "detail": f"truncated {cmd}"})
                    aborted = True
                    break
                if cmd == "L":
                    end = (vals[0], vals[1])
                elif cmd == "l":
                    end = (cur[0] + vals[0], cur[1] + vals[1])
                elif cmd == "H":
                    end = (vals[0], cur[1])
                elif cmd == "h":
                    end = (cur[0] + vals[0], cur[1])
                elif cmd == "V":
                    end = (cur[0], vals[0])
                else:
                    end = (cur[0], cur[1] + vals[0])
                if _dist(cur, end) < local_zero_tol:
                    findings.append({"type": "duplicate_anchor", "at": [round(end[0], 2), round(end[1], 2)]})
                    findings.append({"type": "zero_length_segment", "cmd": cmd, "at": [round(end[0], 2), round(end[1], 2)]})
                cur_sp["anchors"].append(end)
                cur_sp["poly"].append(end)
                cur = end
                last_ctrl = None
                last_cmd = cmd
                if not has_num():
                    break
            continue

        if cmd in ("C", "c"):
            while True:
                vals = take(6)
                if vals is None:
                    findings.append({"type": "syntax_error", "detail": f"truncated {cmd}"})
                    aborted = True
                    break
                if cmd == "C":
                    p1, p2, end = (vals[0], vals[1]), (vals[2], vals[3]), (vals[4], vals[5])
                else:
                    p1 = (cur[0] + vals[0], cur[1] + vals[1])
                    p2 = (cur[0] + vals[2], cur[1] + vals[3])
                    end = (cur[0] + vals[4], cur[1] + vals[5])
                chord = _dist(cur, end)
                h1 = _dist(cur, p1)
                h2 = _dist(end, p2)
                if chord < local_zero_tol and h1 < local_zero_tol and h2 < local_zero_tol:
                    findings.append({"type": "zero_length_segment", "cmd": cmd, "at": [round(end[0], 2), round(end[1], 2)]})
                    findings.append({"type": "duplicate_anchor", "at": [round(end[0], 2), round(end[1], 2)]})
                elif chord < local_zero_tol:
                    findings.append({"type": "duplicate_anchor", "at": [round(end[0], 2), round(end[1], 2)]})
                n_steps, c_err = _cubic_steps(cur, p1, p2, end, mat_scale, max_err=max_curve_err)
                if c_err:
                    findings.append({"type": "curve_precision_limit", "detail": c_err})
                for s in range(1, n_steps + 1):
                    cur_sp["poly"].append(_cubic_pt(cur, p1, p2, end, s / float(n_steps)))
                cur_sp["anchors"].append(end)
                cur = end
                last_ctrl = p2
                last_cmd = cmd
                if not has_num():
                    break
            continue

        if cmd in ("S", "s"):
            while True:
                vals = take(4)
                if vals is None:
                    findings.append({"type": "syntax_error", "detail": f"truncated {cmd}"})
                    aborted = True
                    break
                p1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) if (last_ctrl and last_cmd in "CcSs") else cur
                if cmd == "S":
                    p2, end = (vals[0], vals[1]), (vals[2], vals[3])
                else:
                    p2 = (cur[0] + vals[0], cur[1] + vals[1])
                    end = (cur[0] + vals[2], cur[1] + vals[3])
                if _dist(cur, end) < local_zero_tol and _dist(cur, p1) < local_zero_tol and _dist(end, p2) < local_zero_tol:
                    findings.append({"type": "zero_length_segment", "cmd": cmd, "at": [round(end[0], 2), round(end[1], 2)]})
                n_steps, c_err = _cubic_steps(cur, p1, p2, end, mat_scale, max_err=max_curve_err)
                if c_err:
                    findings.append({"type": "curve_precision_limit", "detail": c_err})
                for s in range(1, n_steps + 1):
                    cur_sp["poly"].append(_cubic_pt(cur, p1, p2, end, s / float(n_steps)))
                cur_sp["anchors"].append(end)
                cur = end
                last_ctrl = p2
                last_cmd = cmd
                if not has_num():
                    break
            continue

        if cmd in ("Q", "q", "T", "t"):
            k = 4 if cmd in ("Q", "q") else 2
            while True:
                vals = take(k)
                if vals is None:
                    findings.append({"type": "syntax_error", "detail": f"truncated {cmd}"})
                    aborted = True
                    break
                if cmd == "Q":
                    p1, end = (vals[0], vals[1]), (vals[2], vals[3])
                elif cmd == "q":
                    p1 = (cur[0] + vals[0], cur[1] + vals[1])
                    end = (cur[0] + vals[2], cur[1] + vals[3])
                else:
                    p1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) if (last_ctrl and last_cmd in "QqTt") else cur
                    end = (vals[0], vals[1]) if cmd == "T" else (cur[0] + vals[0], cur[1] + vals[1])
                if _dist(cur, end) < local_zero_tol and _dist(cur, p1) < local_zero_tol:
                    findings.append({"type": "zero_length_segment", "cmd": cmd, "at": [round(end[0], 2), round(end[1], 2)]})
                n_steps, q_err = _quad_steps(cur, p1, end, mat_scale, max_err=max_curve_err)
                if q_err:
                    findings.append({"type": "curve_precision_limit", "detail": q_err})
                for s in range(1, n_steps + 1):
                    cur_sp["poly"].append(_quad_pt(cur, p1, end, s / float(n_steps)))
                cur_sp["anchors"].append(end)
                cur = end
                last_ctrl = p1
                last_cmd = cmd
                if not has_num():
                    break
            continue

        if cmd in ("A", "a"):
            while True:
                vals = take(7)
                if vals is None:
                    findings.append({"type": "syntax_error", "detail": f"truncated {cmd}"})
                    aborted = True
                    break
                rx, ry, rot_deg, large_arc, sweep = vals[0], vals[1], vals[2], int(round(vals[3])), int(round(vals[4]))
                end = (vals[5], vals[6]) if cmd == "A" else (cur[0] + vals[5], cur[1] + vals[6])
                if _dist(cur, end) < local_zero_tol:
                    findings.append({"type": "zero_length_segment", "cmd": cmd, "at": [round(end[0], 2), round(end[1], 2)]})
                    cur_sp["poly"].append(end)
                else:
                    local_sagitta = max_curve_err / max(mat_scale, 1e-9)
                    arc_pts, arc_err = _sample_arc(
                        cur, end, rx, ry, rot_deg, large_arc, sweep, max_sagitta=local_sagitta
                    )
                    if arc_err:
                        findings.append({"type": "arc_precision_limit", "detail": arc_err})
                    cur_sp["poly"].extend(arc_pts)
                cur_sp["anchors"].append(end)
                cur = end
                last_ctrl = None
                last_cmd = cmd
                if not has_num():
                    break
            continue

    is_identity = transform == IDENTITY_MATRIX
    all_pts: list[tuple[float, float]] = []
    clean_subpaths: list[list[tuple[float, float]]] = []
    sig_pts: list[tuple[float, float]] = []

    for sp in subpaths:
        pts = sp["poly"] if is_identity else [_apply_mat(transform, p) for p in sp["poly"]]
        anchors = sp["anchors"] if is_identity else [_apply_mat(transform, p) for p in sp["anchors"]]
        all_pts.extend(pts)
        sig_pts.extend((round(p[0], 1), round(p[1], 1)) for p in anchors)

        if filled and not sp["closed"]:
            if _dist(anchors[-1], anchors[0]) > 1e-2:
                findings.append({"type": "unclosed_filled_subpath", "gap": round(_dist(anchors[-1], anchors[0]), 3)})

        clean_pts = [pts[0]]
        for p in pts[1:]:
            if _dist(p, clean_pts[-1]) > 1e-5:
                clean_pts.append(p)
        if len(clean_pts) >= 3:
            poly_for_area = clean_pts[:-1] if _dist(clean_pts[0], clean_pts[-1]) < 1e-3 else clean_pts
            if len(poly_for_area) >= 3:
                clean_subpaths.append(poly_for_area)

        cross_pair = _find_self_crossing(clean_pts)
        if cross_pair is not None:
            findings.append({"type": "self_crossing", "seg_i": cross_pair[0], "seg_j": cross_pair[1]})

    return {"findings": findings, "points": all_pts, "subpaths": clean_subpaths, "sig": json.dumps(sig_pts)}


def audit_svg(
    svg_path: Path,
    *,
    allowed_palette: set[str] | None = None,
    expected_viewbox: str | None = None,
    check_overlaps: bool = False,
    check_orphans: bool = False,
    ignore_overlap_ids: set[str] | None = None,
    ignore_overlap_colors: set[str] | None = None,
    min_overlap_area_ratio: float = 1e-5,
    min_area_ratio: float = 0.00012,
) -> dict[str, Any]:
    raw = svg_path.read_text(encoding="utf-8", errors="replace")
    findings: list[dict[str, Any]] = []

    if re.search(r"\b(?:href|xlink:href)\s*=", raw, re.IGNORECASE) or "data:image" in raw.lower():
        findings.append({"type": "forbidden_element", "detail": "external or embedded href/data:image reference"})

    try:
        root = ET.fromstring(raw)
    except Exception as exc:
        return {"ok": False, "file": str(svg_path), "total_findings": 1, "findings": [{"type": "xml_error", "detail": str(exc)}]}

    if _local_tag(root.tag) != "svg":
        findings.append({"type": "xml_error", "detail": f"root element is not <svg>: {root.tag}"})

    vb_str = root.attrib.get("viewBox", "").strip()
    vb: tuple[float, float, float, float] | None = None
    if not vb_str:
        findings.append({"type": "missing_viewbox", "detail": "missing viewBox attribute"})
    else:
        if expected_viewbox and vb_str != expected_viewbox:
            findings.append({"type": "viewbox_mismatch", "got": vb_str, "expected": expected_viewbox})
        parts = [float(x) for x in re.split(r"[\s,]+", vb_str) if x]
        if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
            vb = (parts[0], parts[1], parts[2], parts[3])
        else:
            findings.append({"type": "missing_viewbox", "detail": f"invalid viewBox: {vb_str}"})

    norm_ignore_ids = {s.strip() for s in (ignore_overlap_ids or set()) if s.strip()}
    norm_ignore_colors = {_norm_hex(c) for c in (ignore_overlap_colors or set()) if c.strip()}

    colors_used: set[str] = set()
    seen_sigs: set[tuple[str, str]] = set()
    path_count = 0
    shape_count = 0
    idx_el = -1
    fg_paths: list[dict[str, Any]] = []
    fg_regions: list[dict[str, Any]] = []

    # Tie curve flattening error budget directly to the configured overlap threshold when checking overlaps
    max_curve_err = 0.005
    if check_overlaps and vb is not None:
        min_ov_budget = max(1e-6, min_overlap_area_ratio * vb[2] * vb[3])
        max_curve_err = min(0.005, min_ov_budget / max(4.0 * max(vb[2], vb[3]), 1.0))

    # Iterative pre-order traversal (handles arbitrary <g> nesting depth without RecursionError)
    # Stack tuple: (el, ancestor_ids, fill, stroke, fill_rule, mat, suppressed, opacity, visibility, fill_opacity)
    stack: list[
        tuple[
            ET.Element,
            frozenset[str],
            str,
            str,
            str,
            tuple[float, float, float, float, float, float],
            bool,
            float,
            str,
            float,
        ]
    ] = [
        (root, frozenset(), "", "", "nonzero", IDENTITY_MATRIX, False, 1.0, "visible", 1.0)
    ]

    while stack:
        (
            el,
            ancestor_ids,
            parent_fill,
            parent_stroke,
            parent_fill_rule,
            parent_mat,
            parent_suppressed,
            parent_opacity,
            parent_visibility,
            parent_fill_opacity,
        ) = stack.pop()
        idx_el += 1
        tag = _local_tag(el.tag)
        el_id = (el.attrib.get("id") or "").strip()
        next_anc = ancestor_ids | ({el_id} if el_id else set())

        if tag in FORBIDDEN_TAGS:
            findings.append({"type": "forbidden_element", "detail": f"<{tag}> is forbidden"})
            continue

        if tag == "style" and (check_overlaps or check_orphans):
            findings.append({
                "type": "unsupported_stylesheet",
                "detail": "<style> blocks cannot be resolved statically for overlap/orphan checks; use presentation attributes or inline style",
                "element_index": idx_el,
            })
            continue

        cur_suppressed, cur_opacity, cur_visibility, cur_fill_opacity = _resolve_render_state(
            el, parent_suppressed, parent_opacity, parent_visibility, parent_fill_opacity
        )
        cur_rendered = (
            not cur_suppressed
            and cur_opacity > 0.0
            and cur_visibility == "visible"
            and cur_fill_opacity > 0.0
        )
        eff_fill, eff_stroke, eff_fill_rule = _extract_presentation(
            el, parent_fill, parent_stroke, parent_fill_rule
        )
        tr_raw = el.attrib.get("transform") or ""
        local_mat, tr_err = _parse_transform(tr_raw)
        if tr_err:
            findings.append({"type": "syntax_error", "detail": tr_err, "element_index": idx_el})
        cur_mat = _mat_mul(parent_mat, local_mat)

        style_blob = " ".join(str(el.attrib.get(k, "")) for k in ("fill", "stroke", "style"))
        for hx in HEX_RE.findall(style_blob):
            norm_hx = _norm_hex(hx)
            colors_used.add(norm_hx)
            if allowed_palette is not None and norm_hx not in allowed_palette:
                findings.append({"type": "palette_violation", "color": norm_hx, "element_index": idx_el})

        if tag in ("circle", "rect", "ellipse", "polygon", "polyline", "line"):
            shape_count += 1
        elif tag == "path":
            path_count += 1
            shape_count += 1
            p_idx = path_count - 1
            filled = eff_fill != "none"
            d = el.attrib.get("d", "")
            res = _parse_and_analyze_path(d, filled=filled, transform=cur_mat, max_curve_err=max_curve_err)
            for f in res["findings"]:
                f["path_index"] = p_idx
                findings.append(f)

            pts = res["points"]
            if pts and vb is not None:
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                min_x, max_x = min(xs), max(xs)
                min_y, max_y = min(ys), max(ys)
                bw, bh = max_x - min_x, max_y - min_y
                vx, vy, vw, vh = vb
                if bw < vw * 0.01 and bh < vh * 0.01:
                    findings.append({"type": "stray_micro_artifact", "path_index": p_idx, "bbox": [round(bw, 3), round(bh, 3)]})
                tol = max(vw, vh) * 0.002
                if min_x < vx - tol or min_y < vy - tol or max_x > vx + vw + tol or max_y > vy + vh + tol:
                    findings.append({"type": "out_of_viewbox", "path_index": p_idx, "bounds": [round(min_x, 2), round(min_y, 2), round(max_x, 2), round(max_y, 2)]})

                if (check_overlaps or check_orphans) and filled and not _is_paint_transparent(eff_fill) and cur_rendered and res["subpaths"]:
                    resolved_color = eff_fill or "#000000"
                    ignored = bool(next_anc & norm_ignore_ids) or (resolved_color in norm_ignore_colors)
                    if not ignored:
                        base_id = el_id or f"path_{p_idx}"
                        all_edges = _subpaths_edges(res["subpaths"])
                        if len(all_edges) >= 3:
                            prec_lim = any(
                                f["type"] in ("curve_precision_limit", "arc_precision_limit")
                                for f in res["findings"]
                            )
                            fg_paths.append({
                                "path_index": p_idx,
                                "id": base_id,
                                "fill": resolved_color,
                                "fill_rule": eff_fill_rule,
                                "edges": all_edges,
                                "bbox": (min_x, min_y, max_x, max_y),
                                "precision_limited": prec_lim,
                            })
                            if check_orphans:
                                regs, reg_err = _extract_filled_regions(all_edges, eff_fill_rule)
                                if reg_err:
                                    findings.append({"type": "precision_limit", "path_index": p_idx, "id": base_id, "detail": reg_err})
                                for r_i, reg in enumerate(regs):
                                    rid = base_id if len(regs) == 1 else f"{base_id}#r{r_i}"
                                    fg_regions.append({
                                        "path_index": p_idx,
                                        "id": rid,
                                        "edges": reg["edges"],
                                        "bbox": reg["bbox"],
                                        "area": reg["area"],
                                    })

            if res["sig"]:
                key = (res["sig"], eff_fill or "default")
                if key in seen_sigs:
                    findings.append({"type": "duplicate_shape", "path_index": p_idx})
                seen_sigs.add(key)

        children = list(el)
        for child in reversed(children):
            stack.append((
                child,
                next_anc,
                eff_fill,
                eff_stroke,
                eff_fill_rule,
                cur_mat,
                cur_suppressed,
                cur_opacity,
                cur_visibility,
                cur_fill_opacity,
            ))

    overlap_pair_count = 0
    if check_overlaps and vb is not None and len(fg_paths) > 1:
        vb_area = vb[2] * vb[3]
        min_ov = max(1e-6, min_overlap_area_ratio * vb_area)
        n_paths = len(fg_paths)
        for i in range(n_paths):
            pi = fg_paths[i]
            bi = pi["bbox"]
            for j in range(i + 1, n_paths):
                pj = fg_paths[j]
                if pi["precision_limited"] or pj["precision_limited"]:
                    continue
                bj = pj["bbox"]
                iw = min(bi[2], bj[2]) - max(bi[0], bj[0])
                ih = min(bi[3], bj[3]) - max(bi[1], bj[1])
                if iw <= 0.0 or ih <= 0.0 or (iw * ih) < min_ov:
                    continue
                ov_area, ov_err = _exact_overlap_area(
                    pi["edges"], pi["fill_rule"], bi,
                    pj["edges"], pj["fill_rule"], bj,
                )
                if ov_err:
                    findings.append({
                        "type": "precision_limit",
                        "path_a": pi["id"],
                        "path_b": pj["id"],
                        "detail": ov_err,
                    })
                    continue
                if ov_area >= min_ov:
                    overlap_pair_count += 1
                    findings.append({
                        "type": "overlapping_shapes",
                        "path_a": pi["id"],
                        "path_b": pj["id"],
                        "path_index_a": pi["path_index"],
                        "path_index_b": pj["path_index"],
                        "overlap_area": round(ov_area, 2),
                    })

    if check_orphans and vb is not None and fg_regions:
        vb_area = vb[2] * vb[3]
        min_area = min_area_ratio * vb_area
        iso_area_cap = min_area * 4.0
        iso_dist = max(vb[2], vb[3]) * 0.12
        for i, ri in enumerate(fg_regions):
            if ri["area"] < min_area:
                findings.append({
                    "type": "orphan_micro_area",
                    "path_index": ri["path_index"],
                    "id": ri["id"],
                    "area": round(ri["area"], 2),
                    "min_area": round(min_area, 2),
                })
            elif ri["area"] < iso_area_cap and len(fg_regions) > 1:
                min_d = float("inf")
                for j, rj in enumerate(fg_regions):
                    if j == i:
                        continue
                    d_ij = _min_boundary_dist(ri["edges"], ri["bbox"], rj["edges"], rj["bbox"], cutoff=iso_dist)
                    if d_ij < min_d:
                        min_d = d_ij
                        if min_d <= iso_dist:
                            break
                if min_d > iso_dist:
                    findings.append({
                        "type": "orphan_isolated",
                        "path_index": ri["path_index"],
                        "id": ri["id"],
                        "area": round(ri["area"], 2),
                        "nearest_distance": round(min_d, 2),
                    })

    by_type: dict[str, int] = {}
    for f in findings:
        t = f["type"]
        by_type[t] = by_type.get(t, 0) + 1

    out: dict[str, Any] = {
        "ok": len(findings) == 0,
        "file": str(svg_path),
        "viewBox": vb_str,
        "path_count": path_count,
        "shape_count": shape_count,
        "colors_used": sorted(colors_used),
        "total_findings": len(findings),
        "by_type": by_type,
        "findings": findings[:50],
    }
    if check_overlaps or check_orphans:
        out["foreground_tile_count"] = len(fg_regions) if check_orphans else len(fg_paths)
    if check_overlaps:
        out["overlap_pair_count"] = overlap_pair_count
    return out


def _load_palette(spec: str | None) -> set[str] | None:
    if not spec:
        return None
    p = Path(spec)
    if p.is_file():
        data = json.loads(p.read_text(encoding="utf-8"))
        vals = data.get("colors", data) if isinstance(data, dict) else data
        if isinstance(vals, dict):
            vals = list(vals.values())
        return {_norm_hex(str(c)) for c in vals if isinstance(c, str) and c.strip()}
    return {_norm_hex(c) for c in spec.split(",") if c.strip()}


def _parse_csv(spec: str | None) -> set[str]:
    if not spec:
        return set()
    return {s.strip() for s in spec.split(",") if s.strip()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic SVG vector topology & hygiene auditor")
    parser.add_argument("svg", type=Path)
    parser.add_argument("--palette", default=None, help="JSON file or comma-separated allowed hex colors")
    parser.add_argument("--expected-viewbox", default=None)
    parser.add_argument(
        "--check-overlaps",
        action="store_true",
        help="Flag pairwise inter-path overlaps across rendered foreground filled paths",
    )
    parser.add_argument(
        "--check-orphans",
        action="store_true",
        help="Flag micro-area razor slivers and spatially isolated detached filled regions",
    )
    parser.add_argument(
        "--ignore-overlap-ids",
        default=None,
        help="Comma-separated element or parent <g> IDs to exclude from overlap/orphan checks (e.g. backdrop,badge-disc)",
    )
    parser.add_argument(
        "--ignore-overlap-colors",
        default=None,
        help="Comma-separated hex colors to exclude from overlap/orphan checks (e.g. #000000)",
    )
    parser.add_argument(
        "--min-overlap-area-ratio",
        type=float,
        default=1e-5,
        help="Minimum overlap area as fraction of viewBox area (default: 1e-5)",
    )
    parser.add_argument(
        "--min-area-ratio",
        type=float,
        default=0.00012,
        help="Minimum foreground region area as fraction of viewBox area for --check-orphans (default: 0.00012)",
    )
    args = parser.parse_args()

    rep = audit_svg(
        args.svg,
        allowed_palette=_load_palette(args.palette),
        expected_viewbox=args.expected_viewbox,
        check_overlaps=args.check_overlaps,
        check_orphans=args.check_orphans,
        ignore_overlap_ids=_parse_csv(args.ignore_overlap_ids),
        ignore_overlap_colors=_parse_csv(args.ignore_overlap_colors),
        min_overlap_area_ratio=args.min_overlap_area_ratio,
        min_area_ratio=args.min_area_ratio,
    )
    print(json.dumps(rep, indent=2))
    return 0 if rep["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
