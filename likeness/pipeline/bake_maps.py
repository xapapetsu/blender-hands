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
bpy.ops.uv.pack_islands(margin=0.004, rotate=True)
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
