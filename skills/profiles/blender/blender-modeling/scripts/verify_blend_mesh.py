#!/usr/bin/env python3
"""Headless Blender deterministic 3D mesh, transform, export, and render verifier.

Run via:
  blender --background --python verify_blend_mesh.py -- --blend out.blend [--glb out.glb] [--spec spec.json] [--render preview.png]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bmesh  # type: ignore
import bpy  # type: ignore
from mathutils import Vector  # type: ignore


def _argv_after_dash() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def inspect_scene_meshes() -> dict:
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
    if not meshes:
        return {"ok": False, "errors": ["No MESH objects found in scene"], "objects": []}

    errors: list[str] = []
    obj_reports: list[dict] = []
    world_min = Vector((math.inf, math.inf, math.inf))
    world_max = Vector((-math.inf, -math.inf, -math.inf))
    total_volume = 0.0

    for obj in meshes:
        # Check applied unit scale
        sx, sy, sz = obj.scale
        unapplied_scale = any(abs(s - 1.0) > 1e-3 for s in (sx, sy, sz))
        if unapplied_scale:
            errors.append(f"{obj.name}: unapplied scale ({sx:.4f}, {sy:.4f}, {sz:.4f}) != (1,1,1)")

        bm = bmesh.new()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        bm.from_mesh(eval_obj.to_mesh())
        bm.transform(obj.matrix_world)
        bm.normal_update()

        non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
        loose_verts = sum(1 for v in bm.verts if len(v.link_edges) == 0)
        zero_faces = sum(1 for f in bm.faces if f.calc_area() < 1e-10)
        signed_vol = float(bm.calc_volume(signed=True))
        total_volume += signed_vol

        xs = [v.co.x for v in bm.verts]
        ys = [v.co.y for v in bm.verts]
        zs = [v.co.z for v in bm.verts]
        if xs:
            world_min.x = min(world_min.x, min(xs))
            world_min.y = min(world_min.y, min(ys))
            world_min.z = min(world_min.z, min(zs))
            world_max.x = max(world_max.x, max(xs))
            world_max.y = max(world_max.y, max(ys))
            world_max.z = max(world_max.z, max(zs))

        if non_manifold > 0:
            errors.append(f"{obj.name}: {non_manifold} non-manifold edge(s)")
        if loose_verts > 0:
            errors.append(f"{obj.name}: {loose_verts} loose vertex/vertices")
        if zero_faces > 0:
            errors.append(f"{obj.name}: {zero_faces} degenerate zero-area face(s)")
        if signed_vol <= 0.0:
            errors.append(f"{obj.name}: non-positive signed volume ({signed_vol:.8f}) — inverted normals or open shell")

        obj_reports.append(
            {
                "name": obj.name,
                "verts": len(bm.verts),
                "faces": len(bm.faces),
                "non_manifold_edges": non_manifold,
                "loose_verts": loose_verts,
                "zero_area_faces": zero_faces,
                "signed_volume": round(signed_vol, 9),
                "scale": [round(sx, 4), round(sy, 4), round(sz, 4)],
            }
        )
        bm.free()
        eval_obj.to_mesh_clear()

    dims = (
        [round(world_max.x - world_min.x, 6), round(world_max.y - world_min.y, 6), round(world_max.z - world_min.z, 6)]
        if math.isfinite(world_min.x)
        else [0.0, 0.0, 0.0]
    )
    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "mesh_count": len(meshes),
        "world_dims": dims,
        "total_signed_volume": round(total_volume, 9),
        "objects": obj_reports,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Blender .blend/.glb mesh topology & dimensions")
    parser.add_argument("--blend", type=Path, default=None)
    parser.add_argument("--glb", type=Path, default=None)
    parser.add_argument("--spec", type=Path, default=None)
    parser.add_argument("--render", type=Path, default=None)
    args = parser.parse_args(_argv_after_dash())

    errors: list[str] = []
    report: dict = {}

    if args.blend:
        if not args.blend.is_file():
            print(json.dumps({"ok": False, "errors": [f"Missing blend file: {args.blend}"]}, indent=2))
            return 2
        bpy.ops.wm.open_mainfile(filepath=str(args.blend.resolve()))
        report["blend"] = inspect_scene_meshes()
        errors.extend(report["blend"]["errors"])

    if args.glb:
        if not args.glb.is_file() or args.glb.stat().st_size < 100:
            errors.append(f"Missing or empty glb file: {args.glb}")
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(filepath=str(args.glb.resolve()))
            glb_rep = inspect_scene_meshes()
            report["glb"] = glb_rep
            # GLB importer uses Y-up -> Z-up rotation cleanly; verify non-empty manifold meshes
            if glb_rep["mesh_count"] < 1:
                errors.append("Imported GLB has 0 meshes")

    if args.spec and args.spec.is_file() and "blend" in report:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        want_dims = spec.get("expected_dims_m")
        tol = float(spec.get("dim_tolerance_rel", 0.03))
        if want_dims:
            got = sorted(report["blend"]["world_dims"])
            exp = sorted(float(x) for x in want_dims)
            for g, e in zip(got, exp):
                if abs(g - e) > max(1e-4, e * tol):
                    errors.append(f"Dimension mismatch: got {report['blend']['world_dims']} vs expected {want_dims}")
                    break

    if args.render:
        if not args.render.is_file() or args.render.stat().st_size < 500:
            errors.append(f"Missing or tiny render PNG: {args.render}")
        else:
            img = bpy.data.images.load(str(args.render.resolve()))
            w, h = img.size[0], img.size[1]
            px = list(img.pixels)
            # Sample RGB variance across image to confirm non-blank render
            rgb_vals = [px[i] for i in range(0, len(px), 16) if (i % 4) < 3]
            spread = (max(rgb_vals) - min(rgb_vals)) if rgb_vals else 0.0
            report["render"] = {"width": w, "height": h, "rgb_spread": round(spread, 4)}
            if w < 128 or h < 128 or spread < 0.03:
                errors.append(f"Render appears blank or too small: {w}x{h} spread={spread:.4f}")

    out = {"ok": len(errors) == 0, "errors": errors, "report": report}
    print(json.dumps(out, indent=2))
    return 0 if out["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
