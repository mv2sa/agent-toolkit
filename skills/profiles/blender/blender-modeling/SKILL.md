---
name: blender-modeling
description: Use when creating, repairing, inspecting, or rendering 3D meshes and scenes with Blender (bpy/bmesh, headless Blender CLI, or isolated Blender MCP tools) and exporting .blend/.glb/.png assets. Do not use for 2D web HTML/CSS layout, plain 2D SVG icons, or non-3D coding tasks.
---

# Blender 3D Modeling & Mechanical Mesh Verification

Deterministic headless Blender (`bpy`/`bmesh`) and isolated Blender MCP workflow for clean, watertight, printable/export-ready 3D assets.

## Mandatory Quality Pipeline
1. **Build or repair in clean meters (`bpy` / `bmesh` or `blender_*` MCP tools):**
   - Work in consistent metric coordinates (`1.0` Blender unit = `1 meter`, so `100 mm = 0.100`).
   - Prefer `bmesh` constructive operations or verified boolean modifiers followed by modifier application (`bpy.ops.object.convert(target='MESH')`).
2. **Enforce clean topology before export:**
   - Remove loose vertices/edges (`bmesh.ops.delete(..., context='VERTS')`), merge duplicate vertices (`bmesh.ops.remove_doubles(..., dist=1e-5)`), dissolve degenerate zero-area faces (`bmesh.ops.dissolve_degenerate`), fill unintended open holes, and recalculate outward normals (`bmesh.ops.recalc_face_normals`).
   - Apply all object transforms (`bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)`) so every mesh has unit scale `(1, 1, 1)` and exact world-space bounding box.
3. **Verify mechanically with `scripts/verify_blend_mesh.py` (NEVER guess geometry):**
   ```bash
   blender --background --python scripts/verify_blend_mesh.py -- \
     --blend <output.blend> [--glb <output.glb>] [--spec <spec.json>] [--render <preview.png>]
   ```
   - Fix every reported failure (`non_manifold_edges > 0`, `loose_verts > 0`, `zero_area_faces > 0`, `negative_volume`, `unapplied_scale`, `bbox_mismatch`, or blank render) before finishing.
4. **Export & render check:**
   - Save `.blend` (`bpy.ops.wm.save_as_mainfile`), export `.glb` (`bpy.ops.export_scene.gltf(filepath=..., export_format='GLB')`), and configure a camera + sun light + headless CPU `CYCLES` render (`scene.render.engine = 'CYCLES'`, `scene.cycles.device = 'CPU'`, `samples = 8`, `use_denoising = False` — never rely on OpenGL/Workbench in headless Linux) so `preview.png` renders reliably and non-blank.
