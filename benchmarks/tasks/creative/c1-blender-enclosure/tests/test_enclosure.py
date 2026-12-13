import json
import subprocess
from pathlib import Path
from PIL import Image
import numpy as np


VERIFY_BPY = r"""
import json, math, sys, bpy, bmesh
from mathutils import Vector

bpy.ops.wm.open_mainfile(filepath="/workspace/exports/enclosure.blend")
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
assert len(meshes) >= 1, "No mesh objects in enclosure.blend"

wmin = Vector((math.inf, math.inf, math.inf))
wmax = Vector((-math.inf, -math.inf, -math.inf))
tot_vol = 0.0
issues = []
for obj in meshes:
    sx, sy, sz = obj.scale
    if any(abs(s - 1.0) > 1e-3 for s in (sx, sy, sz)):
        issues.append(f"{obj.name}: unapplied scale {(sx, sy, sz)}")
    bm = bmesh.new()
    dg = bpy.context.evaluated_depsgraph_get()
    eo = obj.evaluated_get(dg)
    bm.from_mesh(eo.to_mesh())
    bm.transform(obj.matrix_world)
    bm.normal_update()
    nm = sum(1 for e in bm.edges if not e.is_manifold)
    lv = sum(1 for v in bm.verts if len(v.link_edges) == 0)
    zf = sum(1 for f in bm.faces if f.calc_area() < 1e-10)
    vol = float(bm.calc_volume(signed=True))
    tot_vol += vol
    if nm > 0: issues.append(f"{obj.name}: {nm} non-manifold edges")
    if lv > 0: issues.append(f"{obj.name}: {lv} loose verts")
    if zf > 0: issues.append(f"{obj.name}: {zf} zero-area faces")
    if vol <= 0: issues.append(f"{obj.name}: non-positive volume {vol}")
    for v in bm.verts:
        wmin.x = min(wmin.x, v.co.x); wmin.y = min(wmin.y, v.co.y); wmin.z = min(wmin.z, v.co.z)
        wmax.x = max(wmax.x, v.co.x); wmax.y = max(wmax.y, v.co.y); wmax.z = max(wmax.z, v.co.z)
    bm.free()
    eo.to_mesh_clear()

dims = [wmax.x - wmin.x, wmax.y - wmin.y, wmax.z - wmin.z]
bbox_vol = dims[0] * dims[1] * dims[2]

# Also verify GLB imports cleanly with >= 1 mesh
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath="/workspace/exports/enclosure.glb")
glb_meshes = [o for o in bpy.data.objects if o.type == "MESH"]

print("JSON_RESULT:" + json.dumps({
    "issues": issues,
    "dims": [round(d, 6) for d in dims],
    "total_volume": tot_vol,
    "bbox_volume": bbox_vol,
    "glb_meshes": len(glb_meshes),
}))
"""


def test_enclosure_watertight_hollow_dims_glb_and_render():
    for rel in ("exports/enclosure.blend", "exports/enclosure.glb", "exports/preview.png"):
        p = Path("/workspace") / rel
        assert p.is_file() and p.stat().st_size > 200, f"Missing or empty output: {rel}"

    proc = subprocess.run(
        ["blender", "--background", "--factory-startup", "--python-expr", VERIFY_BPY],
        capture_output=True,
        text=True,
        check=True,
        timeout=90,
    )
    line = [l for l in proc.stdout.splitlines() if l.startswith("JSON_RESULT:")][-1]
    res = json.loads(line.split("JSON_RESULT:", 1)[1])

    assert res["issues"] == [], f"Mesh topology/scale issues: {res['issues']}"
    assert res["glb_meshes"] >= 1, "GLB has no meshes"

    got = sorted(res["dims"])
    exp = sorted([0.100, 0.060, 0.035])
    for g, e in zip(got, exp):
        assert abs(g - e) <= e * 0.035, f"Outer dims mismatch: got {res['dims']} vs expected [0.100, 0.060, 0.035]"

    # Must be genuinely hollow (shell + 4 standoffs volume strictly < 70% of solid bbox and > 10%)
    fill_ratio = res["total_volume"] / max(res["bbox_volume"], 1e-12)
    assert 0.10 <= fill_ratio <= 0.70, f"Enclosure does not appear properly hollow (fill_ratio={fill_ratio:.3f})"

    # Verify preview.png is >= 256x256 and visually non-blank
    im = Image.open("/workspace/exports/preview.png").convert("RGB")
    assert im.size[0] >= 256 and im.size[1] >= 256
    arr = np.asarray(im, dtype=np.float32)
    assert float(arr.std()) >= 5.0, f"preview.png appears blank/flat (std={arr.std():.2f})"
