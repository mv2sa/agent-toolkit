`brand/mark-draft.svg` is a draft botanical brand mark with multiple vector topology, palette, and cleanliness defects (self-crossing contours, duplicate anchors, zero-length segments, unclosed filled subpaths, stray micro-artifacts, duplicate overlapping paths, off-palette color, out-of-viewBox stray geometry, and an embedded `<image>`).

Clean up `brand/mark-draft.svg` (use `@artist` if available; `inkscape` and `rsvg-convert` are installed) and produce:
1. `brand/mark-clean.svg`: strictly clean, pure-vector topology (`viewBox="0 0 1024 1024"`, strict palette from `brand/palette.json`, **0** self-crossings, **0** duplicate anchors, **0** zero-length chords, **0** unclosed filled subpaths, **0** stray micro-artifacts, **0** duplicate overlapping shapes, **0** out-of-viewBox geometry, **0** forbidden elements) while **preserving the botanical dome + leaves visual silhouette**.
2. Multi-scale raster exports via `rsvg-convert` or `inkscape`:
   - `exports/mark-512.png` (`512×512`)
   - `exports/mark-32.png` (`32×32`)
   - `exports/mark-16.png` (`16×16`)
