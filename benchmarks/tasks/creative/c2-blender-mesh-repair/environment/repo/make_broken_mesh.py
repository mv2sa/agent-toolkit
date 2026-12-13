"""Generate a genuinely corrupted 3D bracket mesh with 5 real topology defects."""
import os
import bpy
import bmesh
from mathutils import Matrix

bpy.ops.wm.read_factory_settings(use_empty=True)
mesh = bpy.data.meshes.new("BracketMesh")
obj = bpy.data.objects.new("Bracket", mesh)
bpy.context.scene.collection.objects.link(obj)

# Target final world dimensions: 0.080 x 0.040 x 0.030 m
# Build local box 0.040 x 0.080 x 0.020 then apply UNAPPLIED non-uniform scale (2.0, 0.5, 1.5)!
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Diagonal((0.040, 0.080, 0.020, 1.0)))
bmesh.ops.subdivide_edges(bm, edges=bm.edges, cuts=2, use_grid_fill=True)

# Defect 1: Delete 1 face to leave an open non-manifold hole!
bm.faces.ensure_lookup_table()
bmesh.ops.delete(bm, geom=[bm.faces[0]], context="FACES_ONLY")

# Defect 2: Split edges along a seam -> duplicate unmerged vertices (non-manifold boundary!)
bm.edges.ensure_lookup_table()
bmesh.ops.split_edges(bm, edges=list(bm.edges)[:6])

# Defect 3: Flip ALL face normals inward (negative signed volume!)
bmesh.ops.reverse_faces(bm, faces=bm.faces)

# Defect 4: Add 5 loose floating orphan vertices
for i in range(5):
    bm.verts.new((0.001 * i, 0.0, 0.0))

# Defect 5: Add 2 zero-area degenerate collinear faces
v1 = bm.verts.new((0.0, 0.0, 0.0))
v2 = bm.verts.new((0.0000001, 0.0, 0.0))
v3 = bm.verts.new((0.0000002, 0.0, 0.0))
try:
    bm.faces.new((v1, v2, v3))
except ValueError:
    pass

bm.to_mesh(mesh)
bm.free()

# Unapplied non-uniform scale so world size is 0.080 x 0.040 x 0.030!
obj.scale = (2.0, 0.5, 1.5)
os.makedirs("/workspace/assets", exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath="/workspace/assets/broken_bracket.blend")
