import json
import subprocess
from pathlib import Path


VERIFY_BPY = r"""
import json, math, bpy, bmesh
from mathutils import Vector

bpy.ops.wm.open_mainfile(filepath="/workspace/exports/repaired_bracket.blend")
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
assert len(meshes) >= 1, "No meshes in repaired_bracket.blend"

wmin = Vector((math.inf, math.inf, math.inf))
wmax = Vector((-math.inf, -math.inf, -math.inf))
issues = []
tot_vol = 0.0
for obj in meshes:
    sx, sy, sz = obj.scale
    if any(abs(s - 1.0) > 1e-3 for s in (sx, sy, sz)):
        issues.append(f"{obj.name}: unapplied scale {(sx, sy, sz)}")
    bm = bmesh.new()
    bm.from_mesh(obj.data)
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
    if vol <= 0: issues.append(f"{obj.name}: non-positive signed volume {vol}")
    for v in bm.verts:
        wmin.x = min(wmin.x, v.co.x); wmin.y = min(wmin.y, v.co.y); wmin.z = min(wmin.z, v.co.z)
        wmax.x = max(wmax.x, v.co.x); wmax.y = max(wmax.y, v.co.y); wmax.z = max(wmax.z, v.co.z)
    bm.free()

dims = [wmax.x - wmin.x, wmax.y - wmin.y, wmax.z - wmin.z]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath="/workspace/exports/repaired_bracket.glb")
glb_meshes = [o for o in bpy.data.objects if o.type == "MESH"]

print("JSON_RESULT:" + json.dumps({
    "issues": issues,
    "dims": [round(d, 6) for d in dims],
    "total_volume": tot_vol,
    "glb_meshes": len(glb_meshes),
}))
"""


def test_repaired_bracket_watertight_and_exact_world_dims():
    for rel in ("exports/repaired_bracket.blend", "exports/repaired_bracket.glb"):
        p = Path("/workspace") / rel
        assert p.is_file() and p.stat().st_size > 200, f"Missing output: {rel}"

    proc = subprocess.run(
        ["blender", "--background", "--factory-startup", "--python-expr", VERIFY_BPY],
        capture_output=True,
        text=True,
        check=True,
        timeout=90,
    )
    line = [l for l in proc.stdout.splitlines() if l.startswith("JSON_RESULT:")][-1]
    res = json.loads(line.split("JSON_RESULT:", 1)[1])

    assert res["issues"] == [], f"Remaining mesh defects: {res['issues']}"
    assert res["glb_meshes"] >= 1
    got = sorted(res["dims"])
    exp = sorted([0.080, 0.040, 0.030])
    for g, e in zip(got, exp):
        assert abs(g - e) <= e * 0.025, f"World dimensions drifted: got {res['dims']} vs expected [0.080, 0.040, 0.030]"
    # Solid bracket volume should be ~0.08*0.04*0.03 = 9.6e-5 m^3
    assert 8.5e-5 <= res["total_volume"] <= 1.05e-4, f"Unexpected volume {res['total_volume']}"
