"""Real-time deployment pathway for garments: LOD chain, optional normal bake, skin weights, glTF.

Pipeline (what a AAA character team does after the sim/sculpt pass):
  LOD0  evaluated garment (thickness + subdivision applied) -- the 'high' / cinematic mesh
  LOD1  ~50 % triangles, LOD2 ~20 % (Decimate collapse keeps silhouette; seams/hems stay as UV
        islands so texture continuity holds)
  bake  (optional) LOD0 -> LOD2 tangent-space normal map so folds survive the decimation
  skin  vertex weights transferred from the body (Data Transfer, nearest face interpolated) and an
        Armature modifier, when the body is rigged
  glTF  .glb with materials; textile node shaders are exported as their base colour/roughness
"""
import os

import bpy

from .ops import command, _obj


def _evaluated_copy(ob, name):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev, depsgraph=dg)
    cp = bpy.data.objects.new(name, me)
    cp.matrix_world = ob.matrix_world.copy()
    bpy.context.scene.collection.objects.link(cp)
    return cp


def _decimate(ob, ratio):
    md = ob.modifiers.new("LOD", "DECIMATE")
    md.ratio = ratio
    md.use_collapse_triangulate = True
    with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
        bpy.ops.object.modifier_apply(modifier=md.name)


def _skin(ob, body_obj):
    arm = next((m.object for m in body_obj.modifiers if m.type == "ARMATURE" and m.object), None)
    if arm is None:
        return False
    for vg in body_obj.vertex_groups:
        if vg.name.startswith("BH_"):
            continue
        ob.vertex_groups.new(name=vg.name)
    dt = ob.modifiers.new("Weights", "DATA_TRANSFER")
    dt.object = body_obj
    dt.use_vert_data = True
    dt.data_types_verts = {"VGROUP_WEIGHTS"}
    dt.vert_mapping = "POLYINTERP_NEAREST"
    with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
        bpy.ops.object.datalayout_transfer(modifier=dt.name)
        bpy.ops.object.modifier_apply(modifier=dt.name)
    am = ob.modifiers.new("Armature", "ARMATURE")
    am.object = arm
    return True


def _bake_normals(high, low, size=1024, path=None):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 1
    uv = low.data.uv_layers.new(name="bake")
    low.data.uv_layers.active = uv
    with bpy.context.temp_override(object=low, active_object=low, selected_objects=[low]):
        bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.004)
    img = bpy.data.images.new(low.name + "_N", size, size, float_buffer=False)
    img.colorspace_settings.name = "Non-Color"
    for mat in low.data.materials:
        if mat is None or not mat.use_nodes:
            continue
        n = mat.node_tree.nodes.new("ShaderNodeTexImage")
        n.image = img
        mat.node_tree.nodes.active = n
    sc.render.bake.use_selected_to_active = True
    sc.render.bake.cage_extrusion = 0.01
    sc.render.bake.normal_space = "TANGENT"
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    high.select_set(True)
    low.select_set(True)
    bpy.context.view_layer.objects.active = low
    bpy.ops.object.bake(type="NORMAL")
    if path:
        img.filepath_raw = path
        img.file_format = "PNG"
        img.save()
    return img.name


@command(mutates=True)
def garment_export(garments, body="Head", out_dir="/tmp/blender_hands/export", lods=(1.0, 0.5, 0.2),
                   bake=False, bake_size=1024, gltf=True):
    """Build game-ready LODs for garments (+ their sewn-on parts), optional normal bake, skin weights
    when the body is rigged, and a .glb per LOD. Source garments stay editable."""
    os.makedirs(out_dir, exist_ok=True)
    body_obj = _obj(body)
    report = []
    for gname in garments:
        src = _obj(gname)
        parts = [src] + [c for c in src.children if c.type == "MESH"]
        lod_objs = {}
        for li, ratio in enumerate(lods):
            objs = []
            for p in parts:
                cp = _evaluated_copy(p, f"{p.name}_LOD{li}")
                if ratio < 1.0 and len(cp.data.polygons) > 200:
                    _decimate(cp, ratio)
                objs.append(cp)
            lod_objs[li] = objs
        info = {"garment": gname, "lods": {}}
        for li, objs in lod_objs.items():
            for o in objs:
                o.data.calc_loop_triangles()
            info["lods"][li] = {"triangles": sum(len(o.data.loop_triangles) for o in objs)}
        if bake and len(lods) > 1:
            info["normal_map"] = _bake_normals(lod_objs[0][0], lod_objs[len(lods) - 1][0], bake_size,
                                               os.path.join(out_dir, f"{gname}_N.png"))
        skinned = False
        for li, objs in lod_objs.items():
            for o in objs:
                skinned = _skin(o, body_obj) or skinned
        info["skinned"] = skinned
        if gltf:
            files = []
            for li, objs in lod_objs.items():
                for o in bpy.context.view_layer.objects:
                    o.select_set(False)
                for o in objs:
                    o.select_set(True)
                fp = os.path.join(out_dir, f"{gname}_LOD{li}.glb")
                bpy.ops.export_scene.gltf(filepath=fp, export_format="GLB", use_selection=True,
                                          export_apply=True)
                files.append(fp)
            info["files"] = files
        report.append(info)
    return {"exported": report}
