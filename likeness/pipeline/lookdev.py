"""Look-dev: skin + eye shaders, lights, cameras matched to the reference photos, Cycles renders.
python3 lookdev.py [in.blend] [out_prefix] [samples]
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402,F401  (sets paths, chdir to HEAD_WORK)

import json
import math
import os
import sys

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector

HERE = _env.WORK
W = f"{HERE}/work"
blend_in = _env.ARGV[0] if len(_env.ARGV) > 0 else f"{W}/head_uv.blend"
prefix = _env.ARGV[1] if len(_env.ARGV) > 1 else f"{W}/render"
SAMPLES = int(_env.ARGV[2]) if len(_env.ARGV) > 2 else 64
ONLY = os.environ.get("VIEWS", "front,tq_right,profile,closeup").split(",")
bpy.ops.wm.open_mainfile(filepath=blend_in)
sc = bpy.context.scene
target = np.load(f"{W}/face3d_final.npy")


def node(nt, kind, loc, **inputs):
    n = nt.nodes.new(kind)
    n.location = loc
    for k, v in inputs.items():
        if k in n.inputs:
            n.inputs[k].default_value = v
        else:
            setattr(n, k, v)
    return n


# ---------------------------------------------------------------- skin
def skin_material():
    mat = bpy.data.materials.new("Skin")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = node(nt, "ShaderNodeOutputMaterial", (900, 0))
    bsdf = node(nt, "ShaderNodeBsdfPrincipled", (500, 0))
    bsdf.name = "BH_Principled"
    tex = node(nt, "ShaderNodeTexImage", (-400, 200))
    tex.image = bpy.data.images.load(f"{W}/albedo_proj.png")
    micro = node(nt, "ShaderNodeTexImage", (-400, -200))
    micro.image = bpy.data.images.load(f"{W}/micro.png")
    micro.image.colorspace_settings.name = "Non-Color"
    tint = node(nt, "ShaderNodeMix", (100, 250), data_type="RGBA", blend_type="MULTIPLY")
    tint.inputs["Factor"].default_value = 1.0
    _lpp = json.load(open(f"{W}/look_params.json")) if os.path.exists(f"{W}/look_params.json") else {}
    tint.inputs["B"].default_value = (*_lpp.get("tint", [1.0, 1.0, 1.0]), 1)
    nt.links.new(tex.outputs["Color"], tint.inputs["A"])
    nt.links.new(tint.outputs["Result"], bsdf.inputs["Base Color"])
    # ---- skin v2 (knowledge/face_study.md §4): measured production ranges -------------------
    # roughness median ~0.7 in production maps is *glossiness-blended dual lobe*; with Principled
    # (GGX + thin coat as the sharp lobe) the equivalent is base ~0.55, regionally modulated.
    bsdf.inputs["Subsurface Weight"].default_value = float(_lpp.get("sss_weight", 0.35))
    bsdf.inputs["Subsurface Radius"].default_value = (1.0, 0.36, 0.2)
    bsdf.inputs["Subsurface Scale"].default_value = float(_lpp.get("sss_scale", 0.0022))
    bsdf.inputs["Subsurface Anisotropy"].default_value = 0.8
    bsdf.inputs["IOR"].default_value = 1.4
    bsdf.inputs["Specular IOR Level"].default_value = 0.5
    bsdf.inputs["Coat Weight"].default_value = float(_lpp.get("coat", 0.08))      # sharp oily lobe
    bsdf.inputs["Coat Roughness"].default_value = 0.32
    bsdf.inputs["Coat IOR"].default_value = 1.45
    tc = node(nt, "ShaderNodeTexCoord", (-1400, -400))

    def attr(name, y):
        return node(nt, "ShaderNodeAttribute", (-1200, y), attribute_name=name).outputs["Fac"]

    def lerp_to(acc, mask, value, y):
        m = node(nt, "ShaderNodeMix", (-500, y), data_type="FLOAT")
        m.inputs["B"].default_value = value
        nt.links.new(acc, m.inputs["A"])
        nt.links.new(mask, m.inputs["Factor"])
        return m.outputs["Result"]

    base_r = node(nt, "ShaderNodeValue", (-900, -300))
    base_r.outputs[0].default_value = float(_lpp.get("roughness", 0.56))
    r = base_r.outputs[0]
    mk = _lpp.get("makeup", {})
    for i, (nm, val) in enumerate((("r_cheek", 0.6), ("r_tzone", 0.47), ("r_chin", 0.5), ("r_nosetip", 0.42),
                                   ("r_lips", float(mk.get("lip_roughness", 0.36))), ("r_undereye", 0.5))):
        r = lerp_to(r, attr(nm, -300 - 120 * i), val, -300 - 120 * i)
    # pores: rougher in the pit, slight micro breakup everywhere
    vor = node(nt, "ShaderNodeTexVoronoi", (-900, -1200))
    vor.inputs["Scale"].default_value = 1800.0
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])
    pr = node(nt, "ShaderNodeMapRange", (-700, -1200))
    pr.inputs["From Min"].default_value = 0.0
    pr.inputs["From Max"].default_value = 0.5
    pr.inputs["To Min"].default_value = 0.05
    pr.inputs["To Max"].default_value = -0.02
    nt.links.new(vor.outputs["Distance"], pr.inputs["Value"])
    radd = node(nt, "ShaderNodeMath", (-300, -500), operation="ADD", use_clamp=True)
    nt.links.new(r, radd.inputs[0])
    nt.links.new(pr.outputs["Result"], radd.inputs[1])
    nt.links.new(radd.outputs[0], bsdf.inputs["Roughness"])
    # cosmetics (look_params.json "makeup"): lip colour, blush, liner, shadow -- applied over albedo
    col = tint.outputs["Result"]
    for i, (nm, key, default_col, default_amt) in enumerate((
            ("r_lips", "lip", (0.32, 0.06, 0.07), 0.0), ("r_cheek", "blush", (0.55, 0.18, 0.16), 0.0),
            ("r_lid", "shadow", (0.08, 0.05, 0.05), 0.0), ("r_lashline", "liner", (0.01, 0.008, 0.008), 0.0))):
        amt = float(mk.get(key + "_amount", default_amt))
        if amt <= 0:
            continue
        mx = node(nt, "ShaderNodeMix", (200, 400 + 150 * i), data_type="RGBA",
                  blend_type="MULTIPLY" if key in ("blush", "shadow") else "MIX")
        mx.inputs["B"].default_value = (*mk.get(key + "_color", default_col), 1)
        fm = node(nt, "ShaderNodeMath", (0, 400 + 150 * i), operation="MULTIPLY")
        fm.inputs[1].default_value = amt
        nt.links.new(attr(nm, 400 + 150 * i), fm.inputs[0])
        nt.links.new(fm.outputs[0], mx.inputs["Factor"])
        nt.links.new(col, mx.inputs["A"])
        col = mx.outputs["Result"]
    nt.links.new(col, bsdf.inputs["Base Color"])
    # micro detail: photo micro + pores
    b1 = node(nt, "ShaderNodeBump", (0, -300))
    b1.inputs["Strength"].default_value = 0.3
    b1.inputs["Distance"].default_value = 0.0004
    nt.links.new(micro.outputs["Color"], b1.inputs["Height"])
    b2 = node(nt, "ShaderNodeBump", (250, -400))
    b2.inputs["Strength"].default_value = 0.18
    b2.inputs["Distance"].default_value = 0.00012
    nt.links.new(vor.outputs["Distance"], b2.inputs["Height"])
    nt.links.new(b1.outputs["Normal"], b2.inputs["Normal"])
    nt.links.new(b2.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs[0], out.inputs[0])
    return mat


# ---------------------------------------------------------------- eyes
def _lin(c):
    c = np.asarray(c, float) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def eye_colors():
    """Iris/sclera colours measured from the close-up photo (work/eye_measure.json)."""
    try:
        m = json.load(open(f"{W}/eye_measure.json"))
        e = m["l"]
        gain = 1.0
        dark, mid, light = (_lin(e[k]) * gain for k in ("iris_dark", "iris_mid", "iris_light"))
        ratio = np.mean([m[k]["iris_radius_mm"] for k in m]) * 1.13 / 11.8
        return dark, mid, light, ratio
    except (OSError, KeyError):
        return (np.array([0.04, 0.01, 0.009]), np.array([0.08, 0.018, 0.016]), np.array([0.16, 0.04, 0.033]), 0.49)


def eye_material(R, side=None, iris_r_local=None):
    mat = bpy.data.materials.new("Eye")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = node(nt, "ShaderNodeOutputMaterial", (1200, 0))
    bsdf = node(nt, "ShaderNodeBsdfPrincipled", (900, 0))
    tc = node(nt, "ShaderNodeTexCoord", (-1200, 0))
    sep = node(nt, "ShaderNodeSeparateXYZ", (-1000, 0))
    nt.links.new(tc.outputs["Object"], sep.inputs[0])
    comb = node(nt, "ShaderNodeCombineXYZ", (-800, 0))
    nt.links.new(sep.outputs["X"], comb.inputs["X"])
    nt.links.new(sep.outputs["Z"], comb.inputs["Z"])
    ln = node(nt, "ShaderNodeVectorMath", (-600, 0), operation="LENGTH")
    nt.links.new(comb.outputs[0], ln.inputs[0])
    div = node(nt, "ShaderNodeMath", (-400, 0), operation="DIVIDE")
    div.inputs[1].default_value = R
    nt.links.new(ln.outputs["Value"], div.inputs[0])
    # front hemisphere only (local -Y faces forward)
    front = node(nt, "ShaderNodeMath", (-400, -200), operation="LESS_THAN")
    front.inputs[1].default_value = 0.0
    nt.links.new(sep.outputs["Y"], front.inputs[0])
    ramp = node(nt, "ShaderNodeValToRGB", (-150, 150))
    cr = ramp.color_ramp
    dark, mid, light, rr = eye_colors()
    pr = rr * 0.38
    cr.elements[0].position, cr.elements[0].color = 0.0, (0.006, 0.004, 0.004, 1)
    cr.elements[1].position, cr.elements[1].color = pr, (0.006, 0.004, 0.004, 1)
    sclera_c = (0.40, 0.33, 0.30, 1)       # measured production sclera sRGB ~(177,157,151)
    for p, c in ((pr + 0.015, (*dark, 1)), (rr * 0.62, (*light, 1)), (rr * 0.82, (*mid, 1)),
                 (rr * 0.97, (*(dark * 0.45), 1)), (rr * 1.06, (0.22, 0.15, 0.13, 1)), (rr * 1.25, sclera_c),
                 (1.0, (0.44, 0.34, 0.31, 1))):
        e = cr.elements.new(min(p, 0.999))
        e.color = c
    nt.links.new(div.outputs[0], ramp.inputs["Fac"])
    # iris fibres: noise stretched radially breaks up the flat colour
    nz = node(nt, "ShaderNodeTexNoise", (-400, 400))
    nz.inputs["Scale"].default_value = 900.0
    nz.inputs["Detail"].default_value = 8.0
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    mix = node(nt, "ShaderNodeMix", (300, 200), data_type="RGBA", blend_type="OVERLAY")
    mix.inputs["Factor"].default_value = 0.35
    nt.links.new(ramp.outputs["Color"], mix.inputs["A"])
    nt.links.new(nz.outputs["Color"], mix.inputs["B"])
    sclera = node(nt, "ShaderNodeMix", (600, 200), data_type="RGBA")
    sclera.inputs["B"].default_value = (0.44, 0.34, 0.31, 1)
    inv = node(nt, "ShaderNodeMath", (300, -200), operation="SUBTRACT")
    inv.inputs[0].default_value = 1.0
    nt.links.new(front.outputs[0], inv.inputs[1])
    nt.links.new(inv.outputs[0], sclera.inputs["Factor"])
    nt.links.new(mix.outputs["Result"], sclera.inputs["A"])
    final = sclera.outputs["Result"]
    ipath = f"{W}/iris_{side}.png"
    if side and iris_r_local and os.path.exists(ipath):
        # photo iris, planar-mapped onto the front of the eyeball
        sc_ = 1.0 / (2 * iris_r_local)
        ux = node(nt, "ShaderNodeMath", (-600, 600), operation="MULTIPLY_ADD")
        ux.inputs[1].default_value, ux.inputs[2].default_value = sc_, 0.5
        nt.links.new(sep.outputs["X"], ux.inputs[0])
        uz = node(nt, "ShaderNodeMath", (-600, 500), operation="MULTIPLY_ADD")
        uz.inputs[1].default_value, uz.inputs[2].default_value = sc_, 0.5
        nt.links.new(sep.outputs["Z"], uz.inputs[0])
        uv = node(nt, "ShaderNodeCombineXYZ", (-400, 550))
        nt.links.new(ux.outputs[0], uv.inputs["X"])
        nt.links.new(uz.outputs[0], uv.inputs["Y"])
        it = node(nt, "ShaderNodeTexImage", (-200, 600))
        it.image = bpy.data.images.load(ipath)
        it.extension = "CLIP"
        nt.links.new(uv.outputs[0], it.inputs["Vector"])
        fa = node(nt, "ShaderNodeMath", (200, 500), operation="MULTIPLY")
        nt.links.new(it.outputs["Alpha"], fa.inputs[0])
        nt.links.new(front.outputs[0], fa.inputs[1])
        gain = node(nt, "ShaderNodeMix", (400, 600), data_type="RGBA", blend_type="MULTIPLY")
        gain.inputs["Factor"].default_value = 1.0
        gain.inputs["B"].default_value = (1.15, 1.1, 1.1, 1)
        nt.links.new(it.outputs["Color"], gain.inputs["A"])
        mx = node(nt, "ShaderNodeMix", (750, 400), data_type="RGBA")
        nt.links.new(fa.outputs[0], mx.inputs["Factor"])
        nt.links.new(final, mx.inputs["A"])
        nt.links.new(gain.outputs["Result"], mx.inputs["B"])
        final = mx.outputs["Result"]
    nt.links.new(final, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.35
    bsdf.inputs["Coat Weight"].default_value = 1.0
    bsdf.inputs["Coat Roughness"].default_value = 0.02
    bsdf.inputs["Coat IOR"].default_value = 1.376
    bsdf.inputs["Subsurface Weight"].default_value = 0.2
    bsdf.inputs["Subsurface Scale"].default_value = 0.002
    nt.links.new(bsdf.outputs[0], out.inputs[0])
    return mat


def cornea_material():
    mat = bpy.data.materials.new("Cornea")
    mat.use_nodes = True
    b = mat.node_tree.nodes["Principled BSDF"]
    b.inputs["Transmission Weight"].default_value = 1.0
    b.inputs["Roughness"].default_value = 0.0
    b.inputs["IOR"].default_value = 1.376
    b.inputs["Base Color"].default_value = (1, 1, 1, 1)
    return mat


head = bpy.data.objects["Head"]
from likeness import regions as _REG  # noqa: E402
_P = np.array([head.matrix_world @ v.co for v in head.data.vertices])
for _k, _a in _REG.face_masks(_P, target).items():
    _at = head.data.attributes.get(_k) or head.data.attributes.new(_k, "FLOAT", "POINT")
    _at.data.foreach_set("value", _a)
head.data.materials.clear()
head.data.materials.append(skin_material())
for k in ("l", "r"):
    e = bpy.data.objects[f"Eye_{k}"]
    R = 0.0118
    e.data.materials.clear()
    try:
        _rm = json.load(open(f"{W}/eye_measure.json"))[k]["iris_radius_mm"] / 1000 * 1.13  # corneal magnification
    except (OSError, KeyError):
        _rm = 0.0058
    e.data.materials.append(eye_material(R / max(e.scale), k, _rm / max(e.scale)))
    # cornea: a clear dome slightly in front
    cb = bmesh.new()
    bmesh.ops.create_uvsphere(cb, u_segments=48, v_segments=24, radius=R * 1.01)
    for v in cb.verts:
        if v.co.y < 0:
            r2 = (v.co.x ** 2 + v.co.z ** 2) / (R * 0.5) ** 2
            v.co.y -= R * 0.12 * max(0.0, 1 - r2)
    cm = bpy.data.meshes.new(f"Cornea_{k}")
    cb.to_mesh(cm)
    cb.free()
    co = bpy.data.objects.new(f"Cornea_{k}", cm)
    sc.collection.objects.link(co)
    co.location = e.location
    cm.shade_smooth()
    cm.materials.append(cornea_material())
    co.visible_shadow = False
    co.hide_render = True

# ---------------------------------------------------------------- hair
from likeness import hair as HAIR  # noqa: E402
HG, HC = int(os.environ.get("HAIR_GUIDES", "900")), int(os.environ.get("HAIR_CHILDREN", "40"))
HAIR_MODE = os.environ.get("HAIR_MODE", "strands")   # "procedural" = Blender hair-node stack (editable)
if HG > 0 and HAIR_MODE == "procedural":
    # Blender's own procedural hair nodes on our sectioned guides (editable modifier stack)
    from blender_hands import ops as _bh_ops  # noqa: E402
    r_ = _bh_ops.dispatch("hair_groom_procedural", {"surface": "Head", "landmarks_npy": f"{W}/face3d_final.npy",
                                                    "guides": HG, "density": float(os.environ.get("HAIR_DENSITY", "1.0e6"))})
    hob = bpy.data.objects[r_["object"]]
    hob.data.materials.append(HAIR.material())
    print("hair:", {k: r_[k] for k in ("guides", "evaluated_strands")}, "stack:", r_["stack"])
elif HG > 0:
    hob, hinfo = HAIR.build(head, target, n_guides=HG, children=HC)
    hob.data.materials.append(HAIR.material())
    print("hair:", hinfo)
# lashes and brows always (they were only built in the strands branch: procedural heads had none)
lob = HAIR.lashes(target, {k: bpy.data.objects[f"Eye_{k}"] for k in ("l", "r")}, head=head)
lob.data.materials.append(HAIR.fine_hair_material("LashHair", melanin=0.97, redness=0.2, roughness=0.35))
bob = HAIR.brows(target, head, n=int(os.environ.get("BROW_HAIRS", "520")))
bob.data.materials.append(HAIR.fine_hair_material("BrowHair", melanin=float(os.environ.get("BROW_MELANIN", "0.9")),
                                                  redness=0.3))

# ---------------------------------------------------------------- lights & world
if sc.world is None:
    sc.world = bpy.data.worlds.new("World")
sc.world.use_nodes = True
bg = sc.world.node_tree.nodes.get("Background")
bg.inputs["Color"].default_value = (0.018, 0.018, 0.02, 1)
bg.inputs["Strength"].default_value = 1.0
face_c = Vector(target[:468].mean(0))


def area(name, loc, size, power, color=(1, 1, 1)):
    ld = bpy.data.lights.new(name, "AREA")
    ld.size = size
    ld.shape = "DISK"
    ld.energy = power
    ld.color = color
    lo = bpy.data.objects.new(name, ld)
    sc.collection.objects.link(lo)
    lo.location = face_c + Vector(loc)
    d = (face_c - lo.location).normalized()
    lo.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return lo


_lp = json.load(open(f"{W}/look_params.json")) if os.path.exists(f"{W}/look_params.json") else {}
EXPO = float(os.environ.get("EXPO", _lp.get("exposure", 1.0)))
TINT = _lp.get("tint", [1.0, 1.0, 1.0])
area("Key", (-0.9, -1.3, 0.7), 0.7, 70 * EXPO, (1.0, 0.95, 0.9))
area("Fill", (1.1, -1.1, 0.1), 1.6, 22 * EXPO, (0.95, 0.97, 1.0))
area("Rim", (0.7, 1.1, 0.6), 0.7, 45 * EXPO, (1.0, 0.9, 0.85))
area("Top", (0.0, -0.2, 1.4), 1.0, 12 * EXPO)

# ---------------------------------------------------------------- cameras
cams = {c["view"]: c for c in json.load(open(f"{W}/cameras.json"))}


def cv_camera(c, scale=2):
    import cv2
    K = np.array(c["K"])
    R, _ = cv2.Rodrigues(np.array(c["rvec"]))
    t = np.array(c["tvec"])
    w, h = c["size"]
    cam = bpy.data.objects.new("cam_" + c["view"], bpy.data.cameras.new("cam_" + c["view"]))
    sc.collection.objects.link(cam)
    Rb = R.T @ np.diag([1, -1, -1])
    m = Matrix.Identity(4)
    for i in range(3):
        for j in range(3):
            m[i][j] = Rb[i, j]
    loc = -R.T @ t
    m[0][3], m[1][3], m[2][3] = loc
    cam.matrix_world = m
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.sensor_width = 36
    cam.data.lens = K[0, 0] / w * 36
    cam.data.shift_x = -(K[0, 2] - w / 2) / w
    cam.data.shift_y = (K[1, 2] - h / 2) / w
    cam.data.clip_start = 0.01
    cam.data.clip_end = 100
    return cam, (w * scale, h * scale)


def profile_camera(w=275, h=400, scale=2):
    """Camera to the subject's left looking at the face (matches 'LEFT PROFILE')."""
    cam = bpy.data.objects.new("cam_profile", bpy.data.cameras.new("cam_profile"))
    sc.collection.objects.link(cam)
    f = cams["tq_left"]["K"][0][0] / cams["tq_left"]["size"][0]
    dist = 1.3
    c = face_c + Vector((0, 0.065, -0.01))
    cam.location = c + Vector((dist, 0, 0))
    cam.rotation_euler = (Vector((-1, 0, 0))).to_track_quat("-Z", "Y").to_euler()
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.sensor_width = 36
    cam.data.lens = f * 36 * 1.0
    return cam, (w * scale, h * scale)


sc.render.engine = "CYCLES"
sc.cycles.device = "CPU"
sc.cycles.samples = SAMPLES
sc.cycles.use_denoising = True
sc.cycles.max_bounces = 8
sc.render.film_transparent = False
try:
    sc.view_settings.view_transform = os.environ.get("VT", "Standard")
except TypeError:
    pass
outs = []
for name in ONLY:
    if name == "profile":
        cam, (rw, rh) = profile_camera()
    elif name == "eyes":
        cam = bpy.data.objects.new("cam_eyes", bpy.data.cameras.new("cam_eyes"))
        sc.collection.objects.link(cam)
        ec = (bpy.data.objects["Eye_l"].location + bpy.data.objects["Eye_r"].location) / 2
        cam.location = ec + Vector((0, -0.45, 0.0))
        cam.rotation_euler = Vector((0, 1, 0)).to_track_quat("-Z", "Y").to_euler()
        cam.data.lens = 160
        rw, rh = 800, 300
    else:
        cam, (rw, rh) = cv_camera(cams[name])
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = rw, rh
    sc.render.filepath = f"{prefix}_{name}.png"
    bpy.ops.render.render(write_still=True)
    outs.append(sc.render.filepath)
bpy.ops.wm.save_as_mainfile(filepath=f"{W}/head_lookdev.blend")
print("rendered", outs)
