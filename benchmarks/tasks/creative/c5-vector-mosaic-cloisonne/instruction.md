`brand/emblem-draft.svg` is a draft circular cloisonné brand medallion (`viewBox="0 0 1024 1024"`) exported from an iterative vector workflow. It suffers from multiple subtle vector topology and mosaic hygiene defects (including overlapping adjacent foreground tiles where black lead-line separation collapsed, thin micro-area razor slivers and a detached isolated stray fragment, an elliptical arc curving outside the `0..1024` viewBox, a pinched cubic self-crossing loop, an unclosed filled tile, an off-palette color, and an embedded raster `<image>`).

Clean up `brand/emblem-draft.svg` (`inkscape` and `rsvg-convert` are installed) and produce:
1. `brand/emblem-clean.svg`: strictly clean, pure-vector cloisonné emblem (`viewBox="0 0 1024 1024"`, strict palette from `brand/palette.json`, preserving `<g id="badge-frame">` with `#badge-outer-ring` and `#badge-disc`, the concentric punched-hole center jewel, and the overall radial mosaic medallion silhouette):
   - **0** cubic/quadratic/elliptical-arc self-crossings, duplicate anchors, zero-length chords, or unclosed filled subpaths
   - **0** out-of-viewBox coordinates (including sampled elliptical arc curves)
   - **0** pairwise overlapping foreground mosaic tiles (outside `#badge-frame` / `#000000` backdrop) while keeping true `evenodd` compound-hole nesting on the center jewel
   - **0** micro-area razor slivers (`< 0.012%` of viewBox area) or detached isolated stray fragments
   - **0** off-palette hex colors and **0** forbidden embedded/external `<image>` or `href` references
   - Pure `<path>` drawable geometry only (convert any `<circle>`, `<rect>`, or `<polygon>` primitives to `<path>` elements), with unique element IDs
2. Multi-scale raster exports via `rsvg-convert` or `inkscape`:
   - `exports/emblem-512.png` (`512×512`)
   - `exports/emblem-32.png` (`32×32`)
   - `exports/emblem-16.png` (`16×16`)
