"""Game-character base bodies: the CC0 MakeHuman hm08 body, shaped by MakeHuman's own targets, with eyes,
teeth, tongue and card lashes and brows that follow the shape.

The shape lives on the body object as JSON in ["bh_character"], so `character_shape` can change it later.
Shape changes move every shape key of the body by the same offset, so sculpts and expressions survive.
Needs the repo's likeness package and `python likeness/pipeline/fetch_body.py`.
"""
import json
import math

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

from .hairtools import _likeness
from .ops import command

PART_KINDS = ("eye.L", "eye.R", "teeth", "tongue", "lashes", "brows")
STATE = "bh_character"


def _mh():
    return _likeness("mhbody")


def _state(obj):
    raw = obj.get(STATE)
    if not raw:
        raise ValueError(f"'{obj.name}' isn't a character body (make one with character(action='new'))")
    return json.loads(raw)


def _body(name):
    obj = bpy.data.objects.get(name) if name else bpy.context.view_layer.objects.active
    if obj is None:
        raise ValueError(f"no object '{name}'" if name else "no object: pass object=")
    if obj.get(STATE) is None and obj.parent is not None and obj.parent.get(STATE) is not None:
        obj = obj.parent  # a part was named: use its body
    _state(obj)
    return obj


def _parts(body):
    return {c.get("bh_part"): c for c in body.children if c.get("bh_part")}


def _hex(c, default):
    c = (c or default).lstrip("#")
    srgb = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in srgb) + (1.0,)


# ---------------------------------------------------------------- materials

def _principled(name, color, rough=0.5, **inputs):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
    p = mat.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = color
    p.inputs["Roughness"].default_value = rough
    for k, v in inputs.items():
        if k in p.inputs:
            p.inputs[k].default_value = v
    mat.diffuse_color = color
    return mat, p


def _skin_material(name, color):
    mat, p = _principled(f"{name} Skin", color, 0.45, **{"Subsurface Weight": 1.0,
                                                         "Subsurface Radius": (1.0, 0.35, 0.2),
                                                         "Subsurface Scale": 0.006,
                                                         "Specular IOR Level": 0.45})
    return mat


def _iris_ramp(ramp, iris_hex):
    """Pupil, iris (darker at the collarette and edge), limbal ring and sclera, by distance from the axis."""
    iris = _hex(iris_hex, "5a3b22")
    dark = tuple(c * 0.35 for c in iris[:3]) + (1,)
    els = ramp.color_ramp.elements
    while len(els) > 2:
        els.remove(els[-1])
    els[0].position, els[0].color = 0.0, (0.004, 0.004, 0.004, 1)
    els[1].position, els[1].color = 1.0, (0.62, 0.56, 0.53, 1)
    for pos, col in ((0.17, (0.004, 0.004, 0.004, 1)), (0.19, dark), (0.26, iris),
                     (0.40, tuple(min(1, c * 1.25) for c in iris[:3]) + (1,)), (0.45, dark),
                     (0.49, (0.02, 0.015, 0.012, 1)), (0.53, (0.62, 0.58, 0.55, 1))):
        e = els.new(pos)
        e.color = col


def _eye_material(name, iris_hex):
    """Sclera, iris and pupil from the eye's own coordinates: local -Y is the gaze."""
    mat = bpy.data.materials.get(f"{name} Eye")
    if mat is not None:
        ramp = mat.node_tree.nodes.get("Iris")
        if ramp is not None:
            _iris_ramp(ramp, iris_hex)
        return mat
    mat, p = _principled(f"{name} Eye", (0.8, 0.78, 0.74, 1), 0.35, **{"Subsurface Weight": 0.3,
                                                                       "Subsurface Scale": 0.002})
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs[0])
    # radial distance from the gaze axis, divided by the eyeball radius (stored on the object)
    rad = nt.nodes.new("ShaderNodeVectorMath")
    rad.operation = "LENGTH"
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(sep.outputs["X"], comb.inputs["X"])
    nt.links.new(sep.outputs["Z"], comb.inputs["Z"])
    nt.links.new(comb.outputs[0], rad.inputs[0])
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_type = "OBJECT"
    attr.attribute_name = "bh_eye_radius"
    div = nt.nodes.new("ShaderNodeMath")
    div.operation = "DIVIDE"
    nt.links.new(rad.outputs["Value"], div.inputs[0])
    nt.links.new(attr.outputs["Fac"], div.inputs[1])
    back = nt.nodes.new("ShaderNodeMath")  # behind the equator is all sclera
    back.operation = "GREATER_THAN"
    nt.links.new(sep.outputs["Y"], back.inputs[0])
    back.inputs[1].default_value = 0.0
    add = nt.nodes.new("ShaderNodeMath")
    add.operation = "MULTIPLY_ADD"
    nt.links.new(back.outputs[0], add.inputs[0])
    add.inputs[1].default_value = 2.0
    nt.links.new(div.outputs[0], add.inputs[2])
    # fibre streaks: noise in polar angle
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 60.0
    noise.inputs["Detail"].default_value = 4.0
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.name = "Iris"
    _iris_ramp(ramp, iris_hex)
    nt.links.new(add.outputs[0], ramp.inputs["Fac"])
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY"
    mix.inputs["Factor"].default_value = 0.25
    nt.links.new(ramp.outputs["Color"], mix.inputs["A"])
    nt.links.new(noise.outputs["Color"], mix.inputs["B"])
    nt.links.new(mix.outputs["Result"], p.inputs["Base Color"])
    return mat


def _cornea_material(name):
    """Clear cornea: transparent, with a sharp Fresnel reflection (reads the same in EEVEE and Cycles)."""
    mat = bpy.data.materials.get(f"{name} Cornea")
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(f"{name} Cornea")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.remove(nt.nodes.get("Principled BSDF"))
    out = nt.nodes.get("Material Output")
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    gl = nt.nodes.new("ShaderNodeBsdfGlossy")
    gl.inputs["Roughness"].default_value = 0.02
    fr = nt.nodes.new("ShaderNodeFresnel")
    fr.inputs["IOR"].default_value = 1.376
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(fr.outputs[0], mix.inputs[0])
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(gl.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    mat.diffuse_color = (1, 1, 1, 0.1)
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = "BLENDED"
    if hasattr(mat, "use_backface_culling"):
        mat.use_backface_culling = True
    return mat


def _alpha_material(name, image, color, rough=0.65):
    """Card material: colour plus the image's alpha as coverage (lashes, brows)."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        nt = mat.node_tree
        p = nt.nodes.get("Principled BSDF")
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = image
        tex.extension = "CLIP"
        tex.image.colorspace_settings.name = "Non-Color"
        nt.links.new(tex.outputs["Alpha"], p.inputs["Alpha"])
        p.inputs["Roughness"].default_value = rough
        p.inputs["Specular IOR Level"].default_value = 0.25
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = "DITHERED"
    p = mat.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = color
    mat.diffuse_color = color
    return mat


# ---------------------------------------------------------------- procedural card textures

def _strand_image(name, kind, size=(1024, 256)):
    """Alpha strands for cards. U runs along the lid or brow, V from root (0) to tip (1)."""
    img = bpy.data.images.get(name)
    if img is not None:
        return img
    w, h = size
    rng = np.random.default_rng(7 if kind == "lash" else 11)
    a = np.zeros((h, w), np.float32)
    yy = np.arange(h)

    def stroke(x0, y0, dx, dy, length, width, bend, alpha=1.0):
        n = max(8, int(length * 1.5))
        t = np.linspace(0, 1, n)
        xs = x0 + dx * length * t + bend * length * t ** 2
        ys = y0 + dy * length * t
        wid = width * (1 - 0.85 * t)
        for x, y, r in zip(xs, ys, wid):
            xi, yi = int(round(x)), int(round(y))
            rr = int(math.ceil(r)) + 1
            x_lo, x_hi = max(0, xi - rr), min(w, xi + rr + 1)
            y_lo, y_hi = max(0, yi - rr), min(h, yi + rr + 1)
            if x_lo >= x_hi or y_lo >= y_hi:
                continue
            gx, gy = np.meshgrid(np.arange(x_lo, x_hi), np.arange(y_lo, y_hi))
            d = np.sqrt((gx - x) ** 2 + (gy - y) ** 2)
            v = np.clip(r + 0.5 - d, 0, 1) * alpha
            a[y_lo:y_hi, x_lo:x_hi] = np.maximum(a[y_lo:y_hi, x_lo:x_hi], v)

    if kind == "lash":
        # clumped lashes, longest in the middle of the lid, curling at the tip
        for x0 in np.sort(rng.uniform(6, w - 6, 240)):
            u = x0 / w
            length = h * (0.45 + 0.5 * math.sin(math.pi * u) ** 0.7) * rng.uniform(0.75, 1.0)
            tilt = (u - 0.5) * 0.5
            stroke(x0, 2, tilt, 1.0, length, rng.uniform(2.0, 3.2), rng.uniform(-0.05, 0.05) + tilt * 0.3)
    else:
        # brow: V spans the brow's own height. Hairs rise steeply at the head (u=0) and lie flatter
        # towards the tail; the band edges fade so the brow outline is soft.
        for _ in range(4200):
            u = rng.beta(1.15, 1.35)
            x0 = u * w
            y0 = h * rng.uniform(0.0, 0.85)
            ang = math.radians(78 - 62 * u + rng.normal(0, 9))
            length = h * rng.uniform(0.35, 0.6)
            edge = min(1.0, 4 * min(u, 1 - u) + 0.25)
            stroke(x0, y0, math.cos(ang) * 0.45, math.sin(ang), length, rng.uniform(1.4, 2.3), 0.0,
                   alpha=rng.uniform(0.55, 1.0) * edge)
        a *= np.clip(np.minimum(yy, h - 1 - yy) / (0.12 * h), 0, 1)[:, None]
    img = bpy.data.images.new(name, w, h, alpha=True)
    px = np.ones((h, w, 4), np.float32)
    px[..., 3] = a
    img.pixels.foreach_set(px.ravel())
    img.pack()
    return img


# ---------------------------------------------------------------- geometry

def _mesh(name, verts, faces, uvs=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], [list(f) for f in faces])
    if uvs is not None:
        layer = me.uv_layers.new(name="UVMap")
        flat = [uv for f in uvs for uv in f]
        layer.data.foreach_set("uv", np.asarray(flat, np.float32).ravel())
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.update()
    return me


def _eye_geometry(name, center, radius):
    """Eyeball (UV sphere, pole on the gaze axis) plus a cornea shell with a front dome; local origin at the
    eye centre, local -Y forward."""
    bm = bmesh.new()
    rot = Matrix.Rotation(math.radians(90), 4, "X")  # Z poles -> Y poles; the -Z pole ends up at -Y
    bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=24, radius=radius, matrix=rot, calc_uvs=True)
    for f in bm.faces:
        f.material_index = 0
    shell = bmesh.new()
    bmesh.ops.create_uvsphere(shell, u_segments=32, v_segments=24, radius=radius * 1.006, matrix=rot,
                              calc_uvs=True)
    limbus = math.radians(29)  # iris edge, ~5.8 mm on a 12 mm eye
    for v in shell.verts:
        d = v.co.normalized()
        ang = math.acos(max(-1.0, min(1.0, -d.y)))
        if ang < limbus:
            v.co = d * radius * (1.006 + 0.09 * (1 - (ang / limbus) ** 2))
    me_tmp = bpy.data.meshes.new("tmp")
    shell.to_mesh(me_tmp)
    shell.free()
    bm.from_mesh(me_tmp)
    bpy.data.meshes.remove(me_tmp)
    n_eye = len(bm.faces) // 2
    for i, f in enumerate(bm.faces):
        f.material_index = 0 if i < n_eye else 1
        f.smooth = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return me


def _helper_geometry(B, P, groups):
    verts, faces, uvs = [], [], []
    for g in groups:
        ids, F, UV = B.helper_mesh(g)
        off = len(verts)
        verts.extend(P[ids].tolist())
        faces.extend([[off + i for i in f] for f in F])
        uvs.extend(UV)
    return verts, faces, uvs


def _strip_uvs(verts, faces, eye_center):
    """UVs for a lash strip: U along the lid (x), V from the lid root (nearest the eye) to the tip."""
    V = np.asarray(verts)
    d = np.linalg.norm(V - eye_center, axis=1)
    lo, hi = d.min(), d.max()
    x = V[:, 0]
    u = (x - x.min()) / max(1e-9, x.max() - x.min())
    v = (d - lo) / max(1e-9, hi - lo)
    if eye_center[0] < 0:
        u = 1 - u
    return [[(float(u[i]), float(v[i])) for i in f] for f in faces]


def _lash_geometry(B, P, eyes):
    verts, faces, uvs = [], [], []
    for side, sgn in (("l", 1), ("r", -1)):
        c = eyes["L" if side == "l" else "R"][0]
        for k in (1, 2):
            ids, F, _ = B.helper_mesh(f"helper-{side}-eyelashes-{k}")
            off = len(verts)
            vv = P[ids]
            ff = [[off + i for i in f] for f in F]
            verts.extend(vv.tolist())
            faces.extend(ff)
            uv = _strip_uvs(vv, F, c)
            if k == 1:  # the lower lid's strip: shorter, so only the root part of the strands shows
                uv = [[(u, v * 1.8) for u, v in f] for f in uv]
            uvs.extend(uv)
    return verts, faces, uvs


BROW = {"head": -1.15, "tail": 1.6,                # along x, in eyeball radii from the eye centre
        "low": (1.0, 1.25, 1.05), "high": (1.62, 1.8, 1.36)}  # lower / upper edge at head, peak, tail


def _brow_frame(c, r, sgn, x):
    """Lower and upper edge heights (world z) of the brow at |x| for an eye at c with radius r."""
    t = np.clip((np.abs(x) - (abs(c[0]) + BROW["head"] * r)) / ((BROW["tail"] - BROW["head"]) * r), 0, 1)
    def curve(k):
        h, p, e = BROW[k]
        return np.where(t < 0.62, h + (p - h) * np.sin(t / 0.62 * np.pi / 2),
                        p + (e - p) * ((t - 0.62) / 0.38) ** 1.4)
    return t, c[2] + curve("low") * r, c[2] + curve("high") * r


def _brow_geometry(B, P, ids, F, eyes):
    """Brow cards: copies of the body faces under each brow, lifted 0.4 mm off the skin. U runs from the brow
    head to its tail and V across it, so the arch comes from the UVs and the strand texture clips outside it."""
    bverts = P[ids]
    nrm = np.zeros_like(bverts)
    for f in F:
        a, b, c = bverts[f[0]], bverts[f[1]], bverts[f[2]]
        n = np.cross(b - a, c - a)
        for v in f:
            nrm[v] += n
    nrm /= np.maximum(1e-12, np.linalg.norm(nrm, axis=1))[:, None]
    verts, faces, uvs = [], [], []
    for key, sgn in (("L", 1), ("R", -1)):
        c, r = eyes[key]
        x0 = abs(c[0]) + (BROW["head"] - 0.35) * r
        x1 = abs(c[0]) + (BROW["tail"] + 0.35) * r
        X = bverts[:, 0] * sgn
        _, lo, hi = _brow_frame(c, r, sgn, X)
        inside = (X > x0) & (X < x1) & (bverts[:, 2] > lo - 0.45 * r) & (bverts[:, 2] < hi + 0.45 * r) \
            & (bverts[:, 1] < c[1] + 0.2 * r) & (nrm[:, 1] < 0.2)
        side = [f for f in F if all(inside[v] for v in f)]
        used = sorted({v for f in side for v in f})
        if not used:
            continue
        pos = {v: k + len(verts) for k, v in enumerate(used)}
        pts = bverts[used] + nrm[used] * 0.0004
        t, lo, hi = _brow_frame(c, r, sgn, pts[:, 0] * sgn)
        u = (np.abs(pts[:, 0]) - (abs(c[0]) + BROW["head"] * r)) / ((BROW["tail"] - BROW["head"]) * r)
        v = (pts[:, 2] - lo) / np.maximum(1e-6, hi - lo)
        uvmap = {q: (float(u[k]), float(v[k])) for k, q in enumerate(used)}
        verts.extend(pts.tolist())
        for f in side:
            faces.append([pos[q] for q in f])
            uvs.append([uvmap[q] for q in f])
    return verts, faces, uvs


def _eyes_from_helpers(B, P):
    out = {}
    for side, key in (("l", "L"), ("r", "R")):
        q = P[B.group_verts(f"helper-{side}-eye")]
        c = q.mean(0)
        # MakeHuman's helper eye is a low-poly ball reaching ~3 mm into the lids; 0.79 of its radius is a
        # 12 mm eyeball whose surface the lid margins rest on
        out[key] = (c, 0.79 * float(np.linalg.norm(q - c, axis=1).mean()))
    return out


def _replace_mesh(obj, me):
    old = obj.data
    for m in old.materials:
        me.materials.append(m)
    obj.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)


def _build_parts(body, P, state, create):
    """Create (create=True) or refit the parts from full-mesh positions P (character space)."""
    B = _mh()
    name = state["name"]
    parts = _parts(body)
    coll = body.users_collection[0]
    made = {}

    def put(kind, me, mats, origin=(0, 0, 0)):
        obj = parts.get(kind)
        if obj is None:
            if not create:
                return
            obj = bpy.data.objects.new(f"{name}_{kind.replace('.', '_').title().replace('_L', '.L').replace('_R', '.R')}", me)
            coll.objects.link(obj)
            for m in mats:
                me.materials.append(m)
            obj["bh_part"] = kind
            obj.parent = body
        else:
            _replace_mesh(obj, me)
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.location = origin
        made[kind] = obj.name
        return obj

    eyes = _eyes_from_helpers(B, P)
    iris = state.get("eye_color")
    for key in ("L", "R"):
        c, r = eyes[key]
        me = _eye_geometry(f"{name}_Eye.{key}", c, r)
        obj = put(f"eye.{key}", me, [_eye_material(name, iris), _cornea_material(name)], origin=tuple(c))
        if obj is not None:
            obj["bh_eye_radius"] = r
    v, f, uv = _helper_geometry(B, P, ["helper-upper-teeth", "helper-lower-teeth"])
    put("teeth", _mesh(f"{name}_Teeth", v, f, uv), [_principled(f"{name} Teeth", (0.85, 0.82, 0.74, 1), 0.3,
                                                                 **{"Subsurface Weight": 0.3,
                                                                    "Subsurface Scale": 0.002})[0]])
    v, f, uv = _helper_geometry(B, P, ["helper-tongue"])
    put("tongue", _mesh(f"{name}_Tongue", v, f, uv), [_principled(f"{name} Tongue", (0.55, 0.22, 0.22, 1), 0.35,
                                                                  **{"Subsurface Weight": 1.0,
                                                                     "Subsurface Scale": 0.004})[0]])
    hair = _hex(state.get("hair_color"), "241811")
    v, f, uv = _lash_geometry(B, P, eyes)
    put("lashes", _mesh(f"{name}_Lashes", v, f, uv),
        [_alpha_material(f"{name} Lashes", _strand_image("BH Lash Strands", "lash"), (0.01, 0.008, 0.007, 1))])
    ids, F, _ = B.body_mesh()
    v, f, uv = _brow_geometry(B, P, ids, F, eyes)
    put("brows", _mesh(f"{name}_Brows", v, f, uv),
        [_alpha_material(f"{name} Brows", _strand_image("BH Brow Strands", "brow", (1024, 512)), hair)])
    for kind in ("teeth", "tongue"):
        obj = bpy.data.objects.get(made.get(kind, ""))
        if obj is not None and not obj.modifiers:
            m = obj.modifiers.new("Subdivision", "SUBSURF")
            m.levels, m.render_levels = 1, 2
    return made


def _apply_body_shape(body, newP, oldP):
    B = _mh()
    ids = B.body_mesh()[0]
    me = body.data
    if len(me.vertices) != len(ids):
        raise ValueError(f"'{body.name}' has {len(me.vertices)} vertices, the base body {len(ids)}: its topology "
                         "changed, so the body shape can't be updated")
    if oldP is None:
        me.vertices.foreach_set("co", newP[ids].astype(np.float32).ravel())
    else:
        delta = (newP[ids] - oldP[ids]).astype(np.float32)
        keys = me.shape_keys.key_blocks if me.shape_keys else []
        for kb in keys:
            co = np.empty(len(ids) * 3, np.float32)
            kb.data.foreach_get("co", co)
            kb.data.foreach_set("co", (co.reshape(-1, 3) + delta).ravel())
        co = np.empty(len(ids) * 3, np.float32)  # the mesh's own coordinates track the Basis key
        me.vertices.foreach_get("co", co)
        me.vertices.foreach_set("co", (co.reshape(-1, 3) + delta).ravel())
    me.update()


def _shape(state):
    B = _mh()
    return B.shaped(state["body"], state["sliders"], state.get("height_m"))


def _report(body, state, info):
    parts = _parts(body)
    return {"body": body.name, "parts": {k: o.name for k, o in sorted(parts.items())},
            "height_m": info["height_m"], "scale": info["scale"],
            "body_values": {k: round(v, 3) for k, v in state["body"].items()},
            "sliders": state["sliders"], "vertices": len(body.data.vertices),
            "shape_keys": len(body.data.shape_keys.key_blocks) if body.data.shape_keys else 0}


@command()
def character_new(name="Character", body=None, sliders=None, height_m=None, location=(0, 0, 0),
                  eye_color="5a3b22", skin_color="c69c84", hair_color="241811", subdivision=1):
    """A new character: shaped MakeHuman body with eyes, teeth, tongue, lash and brow cards, in its own
    collection. body: macro values (gender 0 female..1 male, age, muscle, weight, height, proportions,
    breast_size, breast_firmness, african/asian/caucasian), sliders: detail sliders -1..1."""
    B = _mh()
    sl = {B.find_slider(k): float(v) for k, v in (sliders or {}).items()}
    state = {"name": name, "body": B.normalize_macro(body), "sliders": sl,
             "height_m": float(height_m) if height_m else None,
             "eye_color": eye_color, "skin_color": skin_color, "hair_color": hair_color}
    P, info = _shape(state)
    coll = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(coll)
    name = coll.name  # unique
    state["name"] = name
    ids, F, UV = B.body_mesh()
    me = _mesh(f"{name}_Body", P[ids], F, UV)
    me.materials.append(_skin_material(name, _hex(skin_color, "c69c84")))
    obj = bpy.data.objects.new(f"{name}_Body", me)
    coll.objects.link(obj)
    sub = obj.modifiers.new("Subdivision", "SUBSURF")
    sub.levels, sub.render_levels = int(subdivision), int(subdivision) + 1
    obj[STATE] = json.dumps(state)
    _build_parts(obj, P, state, create=True)
    obj.location = Vector(location)
    bpy.context.view_layer.update()
    for o in bpy.context.view_layer.objects:
        if o is not None and o.select_get():
            o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    return _report(obj, state, info)


@command()
def character_shape(object=None, body=None, sliders=None, height_m=None, reset=False, eye_color=None,
                    hair_color=None):
    """Change a character's shape. body/sliders merge into the current values (a slider at 0 is removed);
    reset=True starts again from the defaults. Every shape key moves by the same offset, and the parts refit."""
    obj = _body(object)
    B = _mh()
    state = _state(obj)
    oldP, _ = _shape(state)
    if reset:
        state["body"], state["sliders"], state["height_m"] = B.normalize_macro(None), {}, None
    if body:
        merged = dict(state["body"])
        merged.update(body)
        if any(r in body for r in B.RACES):  # the races given win; the rest share what is left
            for r in B.RACES:
                if r not in body:
                    merged.pop(r, None)
        state["body"] = B.normalize_macro(merged)
    for k, v in (sliders or {}).items():
        key = B.find_slider(k)
        if float(v) == 0:
            state["sliders"].pop(key, None)
        else:
            state["sliders"][key] = float(v)
    if height_m is not None:
        state["height_m"] = float(height_m) if height_m else None
    if eye_color:
        state["eye_color"] = eye_color
    if hair_color:
        state["hair_color"] = hair_color
    newP, info = _shape(state)
    _apply_body_shape(obj, newP, oldP)
    _build_parts(obj, newP, state, create=False)
    obj[STATE] = json.dumps(state)
    bpy.context.view_layer.update()
    return _report(obj, state, info)


@command()
def character_info(object=None):
    obj = _body(object)
    state = _state(obj)
    _, info = _shape(state)
    return _report(obj, state, info)


@command()
def character_sliders(filter=None):
    """The detail sliders, grouped (filter: a word to match), and the body values with their meaning."""
    B = _mh()
    groups = {}
    for name, d in B.sliders().items():
        if filter and filter.lower() not in name and filter.lower() != d["group"]:
            continue
        groups.setdefault(d["group"], []).append(name + (" (0..1)" if d["neg"] is None else ""))
    return {"body_values": {"gender": "0 female .. 1 male", "age": "0.1875 = 11 y, 0.5 = 25 y, 1 = 90 y",
                            "muscle": "0..1, 0.5 average", "weight": "0..1, 0.5 average",
                            "height": "0..1, 0.5 average (height_m sets an exact height)",
                            "proportions": "0 uncommon .. 1 idealised", "breast_size": "0..1",
                            "breast_firmness": "0..1", "african/asian/caucasian": "blend, sums to 1"},
            "sliders": groups, "count": sum(len(v) for v in groups.values())}
