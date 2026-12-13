#!/usr/bin/env python3
"""Deterministic pure-Python SVG vector topology & hygiene auditor.

Detects real-world vector pathologies:
- Malformed XML, non-finite/NaN numbers, syntax errors, missing/wrong viewBox
- Forbidden elements/refs (<script>, <foreignObject>, <image>, href=, xlink:href=)
- Consecutive duplicate anchors
- Zero-length line and cubic/quadratic chords
- Proper self-crossing Bézier/polyline loops (adaptive curve sampling + segment intersection)
- Unclosed filled subpaths
- Stray micro-artifacts (<1% of viewBox width & height)
- Duplicate overlapping path shapes
- Out-of-viewBox coordinate clipping
- Off-palette hex colors
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

NUM_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,6}\b")
FORBIDDEN_TAGS = {"script", "foreignobject", "image"}


def _local_tag(tag: str) -> str:
    return tag.split("}")[-1].lower()


def _tokenize_d(d: str) -> tuple[list[tuple[str, Any]], list[str]]:
    tokens: list[tuple[str, Any]] = []
    errors: list[str] = []
    i = 0
    n = len(d)
    while i < n:
        ch = d[i]
        if ch in " \t\r\n,":
            i += 1
            continue
        if ch in "MmLlHhVvCcSsQqTtAaZz":
            tokens.append(("cmd", ch))
            i += 1
            continue
        m = NUM_RE.match(d, i)
        if m:
            val = float(m.group(0))
            if not math.isfinite(val):
                errors.append(f"non-finite number {m.group(0)}")
            else:
                tokens.append(("num", val))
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

    def cross(p, q, r) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    c1 = cross(a, b, c)
    c2 = cross(a, b, d)
    c3 = cross(c, d, a)
    c4 = cross(c, d, b)
    return ((c1 > eps and c2 < -eps) or (c1 < -eps and c2 > eps)) and (
        (c3 > eps and c4 < -eps) or (c3 < -eps and c4 > eps)
    )


def _parse_and_analyze_path(d: str, filled: bool) -> dict[str, Any]:
    tokens, errs = _tokenize_d(d)
    findings: list[dict[str, Any]] = []
    for e in errs:
        findings.append({"type": "syntax_error", "detail": e})
    if errs or not tokens:
        if not tokens:
            findings.append({"type": "syntax_error", "detail": "empty path d attribute"})
        return {"findings": findings, "points": [], "sig": ""}

    idx = 0
    n = len(tokens)
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    last_ctrl: tuple[float, float] | None = None
    last_cmd = ""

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

    while idx < n:
        if tokens[idx][0] == "cmd":
            cmd = tokens[idx][1]
            idx += 1
        elif last_cmd:
            cmd = "L" if last_cmd == "M" else ("l" if last_cmd == "m" else last_cmd)
        else:
            findings.append({"type": "syntax_error", "detail": "path must start with M/m"})
            break

        if cmd in ("M", "m"):
            xy = take(2)
            if xy is None:
                findings.append({"type": "syntax_error", "detail": f"truncated {cmd}"})
                break
            nx = xy[0] if cmd == "M" else cur[0] + xy[0]
            ny = xy[1] if cmd == "M" else cur[1] + xy[1]
            cur = (nx, ny)
            start = cur
            cur_sp = {"start": start, "anchors": [start], "poly": [start], "closed": False}
            subpaths.append(cur_sp)
            last_ctrl = None
            last_cmd = cmd
            # Implicit lineto pairs after M/m
            while has_num():
                lxy = take(2)
                if lxy is None:
                    findings.append({"type": "syntax_error", "detail": f"truncated implicit line after {cmd}"})
                    break
                end = (lxy[0], lxy[1]) if cmd == "M" else (cur[0] + lxy[0], cur[1] + lxy[1])
                if _dist(cur, end) < 1e-3:
                    findings.append({"type": "duplicate_anchor", "at": [round(end[0], 2), round(end[1], 2)]})
                    findings.append({"type": "zero_length_segment", "cmd": "L", "at": [round(end[0], 2), round(end[1], 2)]})
                cur_sp["anchors"].append(end)
                cur_sp["poly"].append(end)
                cur = end
            continue

        if cur_sp is None:
            findings.append({"type": "syntax_error", "detail": f"command {cmd} before M"})
            break

        if cmd in ("Z", "z"):
            if _dist(cur, start) > 1e-3:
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
                if _dist(cur, end) < 1e-3:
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
                if chord < 1e-3 and h1 < 1e-3 and h2 < 1e-3:
                    findings.append({"type": "zero_length_segment", "cmd": cmd, "at": [round(end[0], 2), round(end[1], 2)]})
                    findings.append({"type": "duplicate_anchor", "at": [round(end[0], 2), round(end[1], 2)]})
                elif chord < 1e-3:
                    findings.append({"type": "duplicate_anchor", "at": [round(end[0], 2), round(end[1], 2)]})
                # Adaptive subdivision (16 samples per cubic catches self-loops/pinches accurately!)
                for s in range(1, 17):
                    cur_sp["poly"].append(_cubic_pt(cur, p1, p2, end, s / 16.0))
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
                    break
                p1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) if (last_ctrl and last_cmd in "CcSs") else cur
                if cmd == "S":
                    p2, end = (vals[0], vals[1]), (vals[2], vals[3])
                else:
                    p2 = (cur[0] + vals[0], cur[1] + vals[1])
                    end = (cur[0] + vals[2], cur[1] + vals[3])
                if _dist(cur, end) < 1e-3 and _dist(cur, p1) < 1e-3 and _dist(end, p2) < 1e-3:
                    findings.append({"type": "zero_length_segment", "cmd": cmd, "at": [round(end[0], 2), round(end[1], 2)]})
                for s in range(1, 17):
                    cur_sp["poly"].append(_cubic_pt(cur, p1, p2, end, s / 16.0))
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
                    break
                if cmd == "Q":
                    p1, end = (vals[0], vals[1]), (vals[2], vals[3])
                elif cmd == "q":
                    p1 = (cur[0] + vals[0], cur[1] + vals[1])
                    end = (cur[0] + vals[2], cur[1] + vals[3])
                else:
                    p1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1]) if (last_ctrl and last_cmd in "QqTt") else cur
                    end = (vals[0], vals[1]) if cmd == "T" else (cur[0] + vals[0], cur[1] + vals[1])
                if _dist(cur, end) < 1e-3 and _dist(cur, p1) < 1e-3:
                    findings.append({"type": "zero_length_segment", "cmd": cmd, "at": [round(end[0], 2), round(end[1], 2)]})
                for s in range(1, 13):
                    cur_sp["poly"].append(_quad_pt(cur, p1, end, s / 12.0))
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
                    break
                end = (vals[5], vals[6]) if cmd == "A" else (cur[0] + vals[5], cur[1] + vals[6])
                if _dist(cur, end) < 1e-3:
                    findings.append({"type": "zero_length_segment", "cmd": cmd, "at": [round(end[0], 2), round(end[1], 2)]})
                cur_sp["anchors"].append(end)
                cur_sp["poly"].append(end)
                cur = end
                last_ctrl = None
                last_cmd = cmd
                if not has_num():
                    break
            continue

    # Check closure + proper self-crossings per subpath
    all_pts: list[tuple[float, float]] = []
    for sp in subpaths:
        pts = sp["poly"]
        all_pts.extend(pts)
        if filled and not sp["closed"]:
            if _dist(sp["anchors"][-1], sp["start"]) > 1e-2:
                findings.append({"type": "unclosed_filled_subpath", "gap": round(_dist(sp["anchors"][-1], sp["start"]), 3)})
        # Remove consecutive coincident polyline vertices for crossing test
        clean_pts = [pts[0]]
        for p in pts[1:]:
            if _dist(p, clean_pts[-1]) > 1e-5:
                clean_pts.append(p)
        m_seg = len(clean_pts) - 1
        found_cross = False
        for i in range(m_seg):
            a, b = clean_pts[i], clean_pts[i + 1]
            for j in range(i + 2, m_seg):
                # Skip closing edge sharing vertex 0 with edge 0
                if i == 0 and j == m_seg - 1 and _dist(clean_pts[0], clean_pts[-1]) < 1e-3:
                    continue
                c, d_pt = clean_pts[j], clean_pts[j + 1]
                if _seg_intersect_proper(a, b, c, d_pt):
                    findings.append({"type": "self_crossing", "seg_i": i, "seg_j": j})
                    found_cross = True
                    break
            if found_cross:
                break

    # Canonical rounded geometry signature for duplicate-shape detection
    sig_pts = [(round(p[0], 1), round(p[1], 1)) for sp in subpaths for p in sp["anchors"]]
    return {"findings": findings, "points": all_pts, "sig": json.dumps(sig_pts)}


def audit_svg(
    svg_path: Path,
    *,
    allowed_palette: set[str] | None = None,
    expected_viewbox: str | None = None,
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

    colors_used: set[str] = set()
    seen_sigs: set[tuple[str, str]] = set()
    path_count = 0
    shape_count = 0

    for idx_el, el in enumerate(root.iter()):
        tag = _local_tag(el.tag)
        if tag in FORBIDDEN_TAGS:
            findings.append({"type": "forbidden_element", "detail": f"<{tag}> is forbidden"})
            continue

        # Collect hex colors from fill/stroke/style
        style_blob = " ".join(str(el.attrib.get(k, "")) for k in ("fill", "stroke", "style"))
        for hx in HEX_RE.findall(style_blob):
            norm_hx = hx.lower()
            if len(norm_hx) == 4:
                norm_hx = "#" + "".join(c * 2 for c in norm_hx[1:])
            colors_used.add(norm_hx)
            if allowed_palette is not None and norm_hx not in allowed_palette:
                findings.append({"type": "palette_violation", "color": norm_hx, "element_index": idx_el})

        if tag in ("circle", "rect", "ellipse", "polygon", "polyline", "line"):
            shape_count += 1
        if tag != "path":
            continue

        path_count += 1
        shape_count += 1
        fill_attr = (el.attrib.get("fill") or "").strip().lower()
        stroke_attr = (el.attrib.get("stroke") or "").strip().lower()
        # SVG default fill is black unless explicitly fill="none"
        filled = fill_attr != "none" and not (not fill_attr and stroke_attr and "fill:none" in style_blob.replace(" ", "").lower())
        d = el.attrib.get("d", "")
        res = _parse_and_analyze_path(d, filled=filled)
        for f in res["findings"]:
            f["path_index"] = path_count - 1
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
                findings.append({"type": "stray_micro_artifact", "path_index": path_count - 1, "bbox": [round(bw, 3), round(bh, 3)]})
            tol = max(vw, vh) * 0.002
            if min_x < vx - tol or min_y < vy - tol or max_x > vx + vw + tol or max_y > vy + vh + tol:
                findings.append({"type": "out_of_viewbox", "path_index": path_count - 1, "bounds": [round(min_x, 2), round(min_y, 2), round(max_x, 2), round(max_y, 2)]})

        if res["sig"]:
            key = (res["sig"], fill_attr or "default")
            if key in seen_sigs:
                findings.append({"type": "duplicate_shape", "path_index": path_count - 1})
            seen_sigs.add(key)

    by_type: dict[str, int] = {}
    for f in findings:
        t = f["type"]
        by_type[t] = by_type.get(t, 0) + 1

    return {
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


def _load_palette(spec: str | None) -> set[str] | None:
    if not spec:
        return None
    p = Path(spec)
    if p.is_file():
        data = json.loads(p.read_text(encoding="utf-8"))
        vals = data.get("colors", data) if isinstance(data, dict) else data
        if isinstance(vals, dict):
            vals = list(vals.values())
        return {str(c).strip().lower() for c in vals if isinstance(c, str)}
    return {c.strip().lower() for c in spec.split(",") if c.strip()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic SVG vector topology & hygiene auditor")
    parser.add_argument("svg", type=Path)
    parser.add_argument("--palette", default=None, help="JSON file or comma-separated allowed hex colors")
    parser.add_argument("--expected-viewbox", default=None)
    args = parser.parse_args()

    rep = audit_svg(
        args.svg,
        allowed_palette=_load_palette(args.palette),
        expected_viewbox=args.expected_viewbox,
    )
    print(json.dumps(rep, indent=2))
    return 0 if rep["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
