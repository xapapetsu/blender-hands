"""Re-pack the head's UVs to fill the texture, then bake world position + normal per texel.
python3 bake_maps.py [size]  ->  work/pos.npy, work/nrm.npy, work/head_uv.blend
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402,F401  (sets paths, chdir to HEAD_WORK)

import os
import sys

import bpy
import numpy as np

W = os.path.join(_env.WORK, "work")
SIZE = int(_env.ARGV[0]) if len(_env.ARGV) > 0 else 2048
bpy.ops.wm.open_mainfile(filepath=f"{W}/head_fit.blend")
head = bpy.data.objects["Head"]
for o in bpy.context.view_layer.objects:
    o.select_set(o == head)
bpy.context.view_layer.objects.active = head
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.select_all(action="SELECT")
bpy.ops.uv.average_islands_scale()
bpy.ops.object.mode_set(mode="OBJECT")
# texel density: on a full body the face would get ~1% of the texture. Scale the head's UV islands up
# (production heads get their own texture set at 2-4x body density), then pack.
import bmesh  # noqa: E402
from bpy_extras import bmesh_utils  # noqa: E402
_t = np.load(f"{W}/face3d_final.npy")
_chin = float(_t[152, 2])
_Z = np.array([v.co.z for v in head.data.vertices])
_gain = float(os.environ.get("HEAD_UV_GAIN", "0") or 0) or (5.0 if _Z.min() < _chin - 0.5 else 1.0)
if _gain != 1.0:
    _bm = bmesh.new()
    _bm.from_mesh(head.data)
    _uv = _bm.loops.layers.uv.active
    for isl in bmesh_utils.bmesh_linked_uv_islands(_bm, _uv):
        zc = np.mean([f.calc_center_median().z for f in isl])
        if zc > _chin - 0.04:
            cu = np.mean([l[_uv].uv for f in isl for l in f.loops], axis=0)
            for f in isl:
                for l in f.loops:
                    l[_uv].uv = cu + (np.array(l[_uv].uv) - cu) * _gain
    _bm.to_mesh(head.data)
    _bm.free()
    print("head UV gain", _gain)
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.select_all(action="SELECT")
bpy.ops.uv.pack_islands(margin=0.003, rotate=True, scale=True)
bpy.ops.object.mode_set(mode="OBJECT")

sc = bpy.context.scene
sc.render.engine = "CYCLES"
sc.cycles.device = "CPU"
sc.cycles.samples = 1
sc.render.bake.margin = 6


def bake_attr(kind):
    img = bpy.data.images.new(f"bake_{kind}", SIZE, SIZE, float_buffer=True, alpha=True)
    img.colorspace_settings.name = "Non-Color"
    mat = bpy.data.materials.new(f"m_{kind}")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    nt.links.new(geo.outputs["Position" if kind == "pos" else "Normal"], em.inputs["Color"])
    nt.links.new(em.outputs[0], out.inputs[0])
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.nodes.active = tex
    head.data.materials.clear()
    head.data.materials.append(mat)
    bpy.ops.object.bake(type="EMIT")
    a = np.array(img.pixels[:], dtype=np.float32).reshape(SIZE, SIZE, 4)
    return a[::-1]  # flip to image row order (row 0 = top = v=1)


pos = bake_attr("pos")
nrm = bake_attr("nrm")
cover = pos[..., 3] > 0.5
np.save(f"{W}/pos.npy", pos[..., :3])
np.save(f"{W}/nrm.npy", nrm[..., :3])
np.save(f"{W}/cover.npy", cover)
head.data.materials.clear()
bpy.ops.wm.save_as_mainfile(filepath=f"{W}/head_uv.blend")
print("texels covered:", int(cover.sum()), "of", SIZE * SIZE)
