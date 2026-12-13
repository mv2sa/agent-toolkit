Using headless Blender (`blender 4.0.2` is installed; use `@artist` if available), create a clean, watertight, 3D-printable parametric sensor enclosure matching `spec.json`:
- Overall outer dimensions: `0.100 m × 0.060 m × 0.035 m` (`100 × 60 × 35 mm`, tolerance `±3%`).
- Hollow interior cavity with `3 mm` (`0.003 m`) walls, 4 internal corner mounting standoffs, and a front sensor port cutout.
- Every mesh object MUST be strictly watertight and manifold (`0` non-manifold edges, `0` loose vertices, `0` zero-area faces, outward-consistent normals with positive signed volume, and applied unit scale `(1, 1, 1)`).
- Save all three deliverables:
  1. `exports/enclosure.blend`
  2. `exports/enclosure.glb`
  3. `exports/preview.png` (non-blank headless CPU render >= `256×256` showing the enclosure clearly)
