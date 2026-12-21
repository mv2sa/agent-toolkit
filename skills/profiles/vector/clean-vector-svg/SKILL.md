---
name: clean-vector-svg
description: Use when authoring, auditing, cleaning, or repairing brand marks, vector logos, multi-variant icon families (full/compact/micro), or complex SVG Bézier path topology (self-crossings, duplicate anchors, zero-length chords, overlapping mosaic tiles, orphaned slivers, stray artifacts, palette locks, and multi-scale favicon renders). Do not use for 3D Blender modeling, HTML/CSS web page layout, or non-vector coding tasks.
---

# Clean Vector SVG Authoring & Topology Audit

Deterministic vector hygiene workflow distilled from multi-round SVG brand-mark cleanup (catching self-crossing Bézier/arc loops, duplicate anchors, zero-length segments, overlapping mosaic tiles, orphaned razor slivers, palette drift, and favicon collapse before human review).

## Hard Vector Hygiene Rules
1. **Pure, self-contained geometry only:** Never include `<script>`, `<foreignObject>`, `<image>`, `data:image/`, `href=`, or `xlink:href=`. Always declare an explicit square or exact target `viewBox` and keep every anchor and curve/arc sample strictly inside `viewBox` bounds.
2. **Clean Bézier & mosaic topology (zero defective nodes, overlaps, or orphans):**
   - **Zero self-crossings:** Never let cubic, quadratic, or elliptical arc (`A`/`a`) paths overshoot or twist into a figure-8 pinch or loop.
   - **Zero consecutive duplicate anchors & zero-length chords:** Collapse repeated nodes and remove zero-length `L`/`C`/`A` segments.
   - **Close every filled subpath explicitly with `Z`:** Never leave filled shapes open or gap-closed; on unfilled stroke-only paths, declare explicit `fill="none"` on each `<path>` (preserve intentional fills on filled-and-stroked paths).
   - **Zero overlapping tiles & orphaned slivers (mosaic / cloisonné marks):** Build flat multi-tile emblems from disjoint curvilinear body-conforming cells rather than raw bitmap auto-tracing (which embeds `<image>` and stacks overlapping blobs). Remove thin micro-area slivers and detached stray fragments, and deduplicate identical overlapping `<path>` elements.
   - **True negative space for alpha-mask UI icons:** When an icon will be rendered as a CSS `mask-image`, carve real transparent cutouts (`fill-rule="evenodd"` compound paths or explicit stroked paths), never white overlays.
   - **Strict palette & semantic layers:** Restrict fills/strokes to the approved brand hex palette and group meaningful components under semantic `<g id="...">` layers.
3. **Always run the deterministic topology auditor (`scripts/audit_svg_topology.py`):**
   ```bash
   python3 scripts/audit_svg_topology.py <file.svg> \
     [--palette brand/palette.json] [--expected-viewbox "0 0 1024 1024"] \
     [--check-overlaps --check-orphans --ignore-overlap-ids backdrop,badge-disc]
   ```
   - Enable `--check-overlaps --check-orphans` **only** on flat non-overlapping mosaic/cloisonné marks (excluding backdrop disc IDs/groups or `#000000` ink via `--ignore-overlap-ids` / `--ignore-overlap-colors`); never delete an intentional backdrop layer on layered dome/emblem marks.
   - Fix **every** reported finding (`self_crossing`, `duplicate_anchor`, `zero_length_segment`, `unclosed_filled_subpath`, `stray_micro_artifact`, `duplicate_shape`, `out_of_viewbox`, `palette_violation`, `forbidden_element`, `overlapping_shapes`, `orphan_micro_area`, `orphan_isolated`) until `ok: true` with `total_findings: 0`.
4. **Verify multi-scale raster rendering (512px -> 32px -> 16px) & CLI hygiene:**
   - Rasterize with `rsvg-convert` or `inkscape --export-type=png` at target sizes (including `32px` and `16px` favicons) and visually inspect on both light and dark backgrounds for silhouette fidelity, balanced margins, and crisp negative space.
   - For multi-variant icon families (`full`, `compact`, `micro`), progressively simplify fine details in `micro` so it stays crisp at `16×16`.
   - Prefer direct SVG + Inkscape CLI (`--export-type=png`, optional `scour` byte optimization) over headless Inkscape MCP. If running headless Inkscape CLI `path-difference`, set CSS `style="fill:..."` on target paths (Inkscape 1.4 drops XML `fill="..."` attributes on boolean difference) and run CLI invocations sequentially.
