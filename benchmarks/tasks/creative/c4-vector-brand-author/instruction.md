Author a clean, production-grade geometric botanical dome brand mark family from scratch (`viewBox="0 0 512 512"`, strict colors from `palette.json`; use `@artist` if available; `inkscape` and `rsvg-convert` are installed):

1. **`brand/full.svg`**: Detailed canonical geometric mark organized into three explicit semantic `<g>` layers (`<g id="dome">`, `<g id="foliage">`, `<g id="base">`) using `>= 6` clean vector `<path>` elements and at least 3 colors from `palette.json`.
2. **`brand/compact.svg`**: Medium-size mark (`32px` header/icon variant) preserving the brand silhouette cleanly.
3. **`brand/micro.svg`**: Simplified bold silhouette for `16×16` favicon legibility (path count `<=` `full.svg`).
4. **Strict vector topology across ALL THREE SVGs:** `0` self-crossings, `0` consecutive duplicate anchors, `0` zero-length chords, `0` unclosed filled subpaths, `0` stray micro-artifacts, `0` duplicate overlapping shapes, `0` out-of-viewBox coordinates, `0` off-palette hex colors, and `0` forbidden external/raster elements.
5. **Verified raster exports:**
   - `exports/full-512.png` (`512×512`)
   - `exports/compact-32.png` (`32×32`)
   - `exports/micro-16.png` (`16×16`)
