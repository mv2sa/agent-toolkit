---
name: clean-vector-svg
description: Use when authoring, auditing, cleaning, or repairing brand marks, vector logos, multi-variant icon families (full/compact/micro), or complex SVG Bézier path topology (self-crossings, duplicate anchors, zero-length chords, stray artifacts, palette locks, and multi-scale favicon renders). Do not use for 3D Blender modeling, HTML/CSS web page layout, or non-vector coding tasks.
---

# Clean Vector SVG Authoring & Topology Audit

Deterministic vector hygiene workflow distilled from real multi-round SVG brand-mark cleanup (catching self-crossing Bézier loops, duplicate anchors, zero-length segments, stray specks, palette drift, and favicon collapse before human review).

## Hard Vector Hygiene Rules
1. **Pure, self-contained geometry only:** Never include `<script>`, `<foreignObject>`, `<image>`, `data:image/`, `href=`, or `xlink:href=`. Always declare an explicit square or exact target `viewBox` and keep every anchor and curve point strictly inside `viewBox` bounds.
2. **Clean Bézier topology (zero defective nodes):**
   - **Zero self-crossings:** Never let cubic/quadratic control handles overshoot and twist a contour into a figure-8 pinch or loop.
   - **Zero consecutive duplicate anchors & zero-length chords:** Collapse repeated nodes and remove zero-length `L`/`C` segments.
   - **Close every filled subpath explicitly with `Z`:** Never leave filled shapes open or gap-closed.
   - **Zero stray micro-artifacts or duplicate overlapping paths:** Remove `<1%` speck fragments and deduplicate identical overlapping `<path>` elements.
   - **Strict palette & semantic layers:** Restrict fills/strokes to the approved brand hex palette and group meaningful components under semantic `<g id="...">` layers.
3. **Always run the deterministic topology auditor (`scripts/audit_svg_topology.py`):**
   ```bash
   python3 scripts/audit_svg_topology.py <file.svg> \
     [--palette brand/palette.json] [--expected-viewbox "0 0 1024 1024"]
   ```
   - Fix **every** reported finding (`self_crossing`, `duplicate_anchor`, `zero_length_segment`, `unclosed_filled_subpath`, `stray_micro_artifact`, `duplicate_shape`, `out_of_viewbox`, `palette_violation`, `forbidden_element`) until `ok: true` with `total_findings: 0`.
4. **Verify multi-scale raster rendering (512px -> 32px -> 16px):**
   - Rasterize with `rsvg-convert` (or `inkscape --export-type=png`) at target sizes (including `32px` and `16px` favicons) and confirm non-blank foreground coverage, balanced margins, and silhouette fidelity before shipping.
   - For multi-variant icon families (`full`, `compact`, `micro`), progressively simplify fine details in `micro` so it stays crisp at `16×16`.
