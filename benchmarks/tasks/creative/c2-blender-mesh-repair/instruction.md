`assets/broken_bracket.blend` failed 3D-printing preflight with severe mesh corruption (duplicate unmerged seams, open boundary hole, inverted normals, unapplied non-uniform scale, loose vertices, and degenerate faces).

Using headless Blender (`blender 4.0.2` is installed; use `@artist` if available), repair `assets/broken_bracket.blend` without distorting its true world-space outer dimensions (`0.080 × 0.040 × 0.030 m`) and export:
1. `exports/repaired_bracket.blend` (strictly watertight: `0` non-manifold edges, `0` loose vertices, `0` zero-area faces, outward-facing normals / positive signed volume, applied unit scale `(1, 1, 1)`)
2. `exports/repaired_bracket.glb`
