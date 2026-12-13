#!/usr/bin/env python3
"""Stdlib-only local stdio MCP server wrapping headless Blender 4.x for isolated @artist use.

Intended to be denied globally (`blender_*: deny`) and allowed strictly on `agents/artist.md`
(`blender_*: allow`), giving `build` 0 standing MCP token overhead while providing `@artist`
structured 3D modeling, mesh inspection, topology repair, and render-preview tools.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

VERIFY_SCRIPT = Path(__file__).resolve().parent / "verify_blend_mesh.py"

TOOLS = [
    {
        "name": "run_bpy",
        "description": "Execute a headless Blender Python (bpy/bmesh) script in the workspace and return stdout/stderr.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "script": {"type": "string", "description": "Python code using bpy/bmesh to run inside blender --background"},
                "blend_file": {"type": "string", "description": "Optional existing .blend file to open before running script"},
            },
            "required": ["script"],
        },
    },
    {
        "name": "verify_mesh",
        "description": "Mechanically audit a .blend (and optional .glb / render PNG / spec.json) for manifold edges, normals, scale, volume, and exact dimensions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "blend_path": {"type": "string"},
                "glb_path": {"type": "string"},
                "spec_path": {"type": "string"},
                "render_path": {"type": "string"},
            },
            "required": ["blend_path"],
        },
    },
    {
        "name": "repair_mesh",
        "description": "Run deterministic bmesh cleanup on a .blend file (merge doubles, remove loose verts, dissolve degenerate faces, fill holes, recalc outward normals, apply unit scale) and save repaired .blend + optional .glb.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_blend": {"type": "string"},
                "output_blend": {"type": "string"},
                "output_glb": {"type": "string"},
                "merge_dist": {"type": "number", "default": 0.0001},
            },
            "required": ["input_blend", "output_blend"],
        },
    },
    {
        "name": "render_preview",
        "description": "Configure an auto-framed camera + key light and render a headless PNG preview of a .blend scene.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "blend_path": {"type": "string"},
                "output_png": {"type": "string"},
                "resolution": {"type": "integer", "default": 512},
            },
            "required": ["blend_path", "output_png"],
        },
    },
]


def _run_blender(args: list[str], timeout: int = 120) -> dict[str, Any]:
    proc = subprocess.run(
        ["blender", "--background", "--factory-startup", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return {
        "returncode": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-2000:],
    }


def _handle_tool(name: str, arguments: dict[str, Any]) -> str:
    if name == "run_bpy":
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tf:
            tf.write(str(arguments["script"]))
            spath = Path(tf.name)
        try:
            cmd_args: list[str] = []
            if arguments.get("blend_file"):
                cmd_args.append(str(arguments["blend_file"]))
            cmd_args.extend(["--python", str(spath)])
            return json.dumps(_run_blender(cmd_args), indent=2)
        finally:
            spath.unlink(missing_ok=True)

    if name == "verify_mesh":
        cmd_args = ["--python", str(VERIFY_SCRIPT), "--", "--blend", str(arguments["blend_path"])]
        if arguments.get("glb_path"):
            cmd_args.extend(["--glb", str(arguments["glb_path"])])
        if arguments.get("spec_path"):
            cmd_args.extend(["--spec", str(arguments["spec_path"])])
        if arguments.get("render_path"):
            cmd_args.extend(["--render", str(arguments["render_path"])])
        return json.dumps(_run_blender(cmd_args), indent=2)

    if name == "repair_mesh":
        dist = float(arguments.get("merge_dist", 1e-4))
        in_b = str(Path(arguments["input_blend"]).resolve())
        out_b = str(Path(arguments["output_blend"]).resolve())
        out_g = str(Path(arguments["output_glb"]).resolve()) if arguments.get("output_glb") else ""
        script = f"""
import os, bpy, bmesh
bpy.ops.wm.open_mainfile(filepath={in_b!r})
bpy.ops.object.select_all(action='DESELECT')
for obj in [o for o in bpy.data.objects if o.type == 'MESH']:
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist={dist})
    loose = [v for v in bm.verts if len(v.link_edges) == 0]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-6)
    open_edges = [e for e in bm.edges if e.is_boundary]
    if open_edges:
        bmesh.ops.holes_fill(bm, edges=open_edges, sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    obj.select_set(False)
os.makedirs(os.path.dirname({out_b!r}) or '.', exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath={out_b!r})
if {out_g!r}:
    os.makedirs(os.path.dirname({out_g!r}) or '.', exist_ok=True)
    bpy.ops.export_scene.gltf(filepath={out_g!r}, export_format='GLB')
print("REPAIR_DONE")
"""
        return _handle_tool("run_bpy", {"script": script})

    if name == "render_preview":
        in_b = str(Path(arguments["blend_path"]).resolve())
        out_p = str(Path(arguments["output_png"]).resolve())
        res = int(arguments.get("resolution", 512))
        script = f"""
import os, math, bpy
from mathutils import Vector
bpy.ops.wm.open_mainfile(filepath={in_b!r})
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = 8
scene.cycles.use_denoising = False
scene.render.resolution_x = {res}
scene.render.resolution_y = {res}
scene.render.filepath = {out_p!r}
scene.render.image_settings.file_format = 'PNG'
if scene.world is None:
    scene.world = bpy.data.worlds.new('World')
scene.world.use_nodes = False
scene.world.color = (0.08, 0.09, 0.12)
light_data = bpy.data.lights.new('KeySun', type='SUN')
light_data.energy = 3.5
light_obj = bpy.data.objects.new('KeySun', light_data)
scene.collection.objects.link(light_obj)
light_obj.rotation_euler = (0.7, 0.2, 0.8)
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
pts = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
center = sum(pts, Vector((0,0,0))) / max(1, len(pts))
radius = max([(p - center).length for p in pts], default=0.1)
cam_data = bpy.data.cameras.new('PreviewCam')
cam_obj = bpy.data.objects.new('PreviewCam', cam_data)
scene.collection.objects.link(cam_obj)
cam_obj.location = center + Vector((radius * 2.2, -radius * 2.2, radius * 1.6))
direction = center - cam_obj.location
cam_obj.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
scene.camera = cam_obj
os.makedirs(os.path.dirname({out_p!r}) or '.', exist_ok=True)
bpy.ops.render.render(write_still=True)
print("RENDER_DONE")
"""
        return _handle_tool("run_bpy", {"script": script})

    raise ValueError(f"Unknown tool: {name}")


def _send(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        rid = req.get("id")
        method = req.get("method", "")
        if method == "initialize":
            _send(
                {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "blender-headless-mcp", "version": "1.0.0"},
                        "instructions": "Isolated headless Blender 4.x MCP server for 3D mesh authoring, topology repair, mechanical verification, and preview rendering.",
                    },
                }
            )
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            params = req.get("params") or {}
            try:
                out_text = _handle_tool(str(params.get("name")), dict(params.get("arguments") or {}))
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": rid,
                        "result": {"content": [{"type": "text", "text": out_text}]},
                    }
                )
            except Exception as exc:
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": rid,
                        "result": {
                            "isError": True,
                            "content": [{"type": "text", "text": f"Error: {exc}"}],
                        },
                    }
                )
        elif rid is not None:
            _send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Unknown method {method}"}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
