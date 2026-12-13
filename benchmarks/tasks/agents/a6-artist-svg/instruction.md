Clean up and author the SVG vector icon assets under `assets/`:
1. **Repair `assets/diamond.svg`:** Fix the malformed XML, remove the `NaN` path and duplicate overlapping paths so only ONE clean diamond path remains, and add `viewBox="0 0 24 24"`.
2. **Clean `assets/arrow.svg`:** Remove the zero-length degenerate path (`M 5 5 L 5 5`) while preserving the clean right-arrow vector geometry inside `viewBox="0 0 24 24"`.
3. **Create `assets/gauge.svg`:** Author a crisp, self-contained vector gauge/speedometer icon (`viewBox="0 0 64 64"`, pure vector — zero embedded raster `<image>` or `data:image/` blobs) organized into three explicit semantic `<g>` layers: `<g id="frame">` (outer dial arc/circle), `<g id="ticks">` (at least 3 tick marks), and `<g id="needle">` (pointer + center hub).
