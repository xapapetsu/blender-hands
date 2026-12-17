"""Manufacturing details (round 7, Phase 7E): buttonholes, bartacks, woven neck labels, drawcords
with eyelets. Every detail is a small real-scale part parented to its garment like the buttons
(posing.py carries parented parts with the cloth). Placement uses the garment's pattern coordinates
(pu/pv/panel), so details land at the same construction point whatever the drape.

Real-world references (ready-to-wear):
  buttonhole      button diameter + 3 mm long, 3 mm wide, satin-stitched (purl) edge, cut slit;
                  vertical on a shirt front placket
  bartack         7-10 mm x 1.5-2 mm dense zigzag, at stress points: pocket corners, fly bottom,
                  belt-loop ends
  neck label      woven, 40-55 x 15-25 mm, inside centre back about 1 cm below the neck seam
  eyelet          metal grommet, 8-10 mm outer / 4-5 mm hole, 1.5-2.5 cm either side of the CF
  drawcord        4-6 mm round cord, hangs 20-30 cm from the eyelet, tipped (aglet) or knotted
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree


def thread_material(name, color, rough=0.55):
    """Satin-stitch thread: dense parallel floats (bump stripes across the object's local x)."""
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color[:3], 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Sheen Weight"].default_value = 0.3
    tc = nt.nodes.new("ShaderNodeTexCoord")
    w = nt.nodes.new("ShaderNodeTexWave")
    w.wave_type = "BANDS"
    w.bands_direction = "X"
    w.inputs["Scale"].default_value = 0.31416 / 0.00045        # 0.45 mm stitch pitch
    nt.links.new(tc.outputs["Object"], w.inputs["Vector"])
    bp = nt.nodes.new("ShaderNodeBump")
    bp.inputs["Strength"].default_value = 0.6
    bp.inputs["Distance"].default_value = 0.0002
    nt.links.new(w.outputs["Fac"], bp.inputs["Height"])
    nt.links.new(bp.outputs["Normal"], b.inputs["Normal"])
    return m


def _flat_material(name, color, rough=0.8):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color[:3], 1)
    b.inputs["Roughness"].default_value = rough
    return m


def _frame(p, n, up):
    """World matrix: origin p, local z = n, local y = up projected off n."""
    n = Vector(n).normalized()
    up = Vector(up)
    up = (up - n * up.dot(n))
    if up.length < 1e-6:
        up = Vector((0, 0, 1)) - n * n.z
    up.normalize()
    x = up.cross(n)
    M = Matrix((x, up, n)).transposed().to_4x4()
    M.translation = Vector(p)
    return M


def _attach(ob, parent, kind):
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = parent
    ob.matrix_parent_inverse = parent.matrix_world.inverted()
    ob["bh_part"] = kind
    return ob.name


def _box(bm, sx, sy, sz, z0=0.0, mat=0):
    r = bmesh.ops.create_cube(bm, size=1.0)
    for v in r["verts"]:
        v.co = Vector((v.co.x * sx, v.co.y * sy, v.co.z * sz + z0 + sz / 2))
    for f in {f for v in r["verts"] for f in v.link_faces}:
        f.material_index = mat
    return r


def buttonhole(name, p, n, up, thread_mat, slit_mat, parent, length=0.0145, width=0.003, lift=0.0004,
               shift=0.0028):
    """Satin-stitched buttonhole: two purl bars along the slit, bartacked ends, dark cut slit.
    `shift`: the slot centre sits this far below the button (a vertical buttonhole: the shirt hangs
    from the button, which rests at the top end; ~4 mm of slot shows below it). Centred under the
    button it was fully covered (7E check)."""
    bm = bmesh.new()
    bar_w = width * 0.42
    for sgn in (-1, 1):                                      # the two long purl bars
        r = _box(bm, bar_w, length, 0.0006)
        for v in r["verts"]:
            v.co.x += sgn * (width - bar_w) / 2
    for sgn in (-1, 1):                                      # bartacked ends
        r = _box(bm, width, 0.0011, 0.0007)
        for v in r["verts"]:
            v.co.y += sgn * (length / 2 - 0.0005)
    _box(bm, width - 2 * bar_w, length - 0.002, 0.0002, mat=1)   # the cut slit (shows dark)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(thread_mat)
    me.materials.append(slit_mat)
    ob = bpy.data.objects.new(name, me)
    M = _frame(Vector(p) + Vector(n).normalized() * lift, n, up)
    M.translation -= Vector(M.col[1][:3]) * shift
    ob.matrix_world = M
    bv = ob.modifiers.new("Round", "BEVEL")
    bv.width = 0.00018
    bv.segments = 2
    return _attach(ob, parent, "buttonhole")


def bartack(name, p, n, along, thread_mat, parent, length=0.008, width=0.0018, lift=0.0005):
    """Bartack: a short dense zigzag bar (raised ~0.7 mm), long axis along `along`."""
    bm = bmesh.new()
    _box(bm, width, length, 0.0007)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(thread_mat)
    ob = bpy.data.objects.new(name, me)
    ob.matrix_world = _frame(Vector(p) + Vector(n).normalized() * lift, n, along)
    bv = ob.modifiers.new("Round", "BEVEL")
    bv.width = 0.0003
    bv.segments = 2
    return _attach(ob, parent, "bartack")


def label_material(name="BH_WovenLabel", ground=(0.75, 0.73, 0.68), band=(0.03, 0.03, 0.035)):
    """Woven label: fine damask ground with a dark woven band (no lettering: no brand to imitate)."""
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["UV"], sep.inputs[0])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = 0.28, 0.3
    mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = 0.0, 1.0
    nt.links.new(sep.outputs["Y"], mr.inputs["Value"])
    mr2 = nt.nodes.new("ShaderNodeMapRange")
    mr2.inputs["From Min"].default_value, mr2.inputs["From Max"].default_value = 0.7, 0.72
    mr2.inputs["To Min"].default_value, mr2.inputs["To Max"].default_value = 1.0, 0.0
    nt.links.new(sep.outputs["Y"], mr2.inputs["Value"])
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    nt.links.new(mr.outputs[0], mul.inputs[0])
    nt.links.new(mr2.outputs[0], mul.inputs[1])
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = (*ground, 1)
    mix.inputs["B"].default_value = (*band, 1)
    nt.links.new(mul.outputs[0], mix.inputs["Factor"])
    nt.links.new(mix.outputs["Result"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.6
    b.inputs["Sheen Weight"].default_value = 0.35
    w = nt.nodes.new("ShaderNodeTexWave")
    w.bands_direction = "X"
    w.inputs["Scale"].default_value = 0.31416 / 0.0003
    nt.links.new(tc.outputs["Object"], w.inputs["Vector"])
    bp = nt.nodes.new("ShaderNodeBump")
    bp.inputs["Strength"].default_value = 0.25
    bp.inputs["Distance"].default_value = 0.0001
    nt.links.new(w.outputs["Fac"], bp.inputs["Height"])
    nt.links.new(bp.outputs["Normal"], b.inputs["Normal"])
    return m


def _bvh(ob):
    me = ob.data
    return BVHTree.FromPolygons([v.co[:] for v in me.vertices], [p.vertices[:] for p in me.polygons])


def conformed_sheet(name, ob, centre, n, up, w, h, inset, mat, kind, res=(8, 4)):
    """A small rectangle that follows the garment surface (label, patch): a res grid laid in the
    tangent frame, each point snapped to the garment and pushed `inset` along the local normal
    (negative = inside the garment)."""
    bvh = _bvh(ob)
    M = _frame(centre, n, up)
    ex, ey = Vector(M.col[0][:3]), Vector(M.col[1][:3])
    nx, ny = res
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    grid = []
    for j in range(ny + 1):
        row = []
        for i in range(nx + 1):
            q = Vector(centre) + ex * (w * (i / nx - 0.5)) + ey * (h * (j / ny - 0.5))
            loc, nn, _, _ = bvh.find_nearest(q, 0.05)
            if loc is None:
                loc, nn = q, Vector(n)
            if nn.dot(Vector(n)) < 0:
                nn = -nn
            row.append(bm.verts.new(loc + nn * inset))
        grid.append(row)
    for j in range(ny):
        for i in range(nx):
            f = bm.faces.new((grid[j][i], grid[j][i + 1], grid[j + 1][i + 1], grid[j + 1][i]))
            for lp, (a, b) in zip(f.loops, ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))):
                lp[uvl].uv = (a / nx, b / ny)
    if inset < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    so = bpy.data.objects.new(name, me)
    so.matrix_world = ob.matrix_world.copy()
    s_ = so.modifiers.new("Thickness", "SOLIDIFY")
    s_.thickness = 0.0003
    me.shade_smooth()
    return _attach(so, ob, kind)


def neck_label(ob, pid, pu, pv, back_k, s, thickness, name):
    """Woven label inside the centre back, ~1 cm below the neck seam."""
    me = ob.data
    sel = np.nonzero(pid == back_k)[0]
    if not len(sel):
        return None
    ytop = float(pv[sel].max())
    j = sel[np.argmin(np.abs(pu[sel]) * 3 + np.abs(pv[sel] - (ytop - 0.02 * s)))]
    X = np.array([v.co[:] for v in me.vertices])
    N = np.array([v.normal[:] for v in me.vertices])
    return conformed_sheet(f"{name}_label", ob, Vector(X[j]), Vector(N[j]), Vector((0, 0, 1)),
                           0.045 * s, 0.02 * s, -(thickness / 2 + 0.0007), label_material(), "label")


def eyelet(name, p, n, mat, parent, r_out=0.0045, r_in=0.0022, lift=0.0006):
    bm = bmesh.new()
    seg = 20
    outer, inner = [], []
    for k in range(seg):
        a = 2 * math.pi * k / seg
        outer.append(bm.verts.new((r_out * math.cos(a), r_out * math.sin(a), 0)))
        inner.append(bm.verts.new((r_in * math.cos(a), r_in * math.sin(a), 0.0004)))
    for k in range(seg):
        bm.faces.new((outer[k], outer[(k + 1) % seg], inner[(k + 1) % seg], inner[k]))
    hole = [bm.verts.new((r_in * 0.98 * math.cos(2 * math.pi * k / seg), r_in * 0.98 * math.sin(2 * math.pi * k / seg),
                          -0.0008)) for k in range(seg)]
    bm.faces.new(hole[::-1]).material_index = 1
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    me.materials.append(_flat_material("BH_EyeletHole", (0.005, 0.005, 0.005), 0.9))
    ob = bpy.data.objects.new(name, me)
    ob.matrix_world = _frame(Vector(p) + Vector(n).normalized() * lift, n, (0, 0, 1))
    so = ob.modifiers.new("Thickness", "SOLIDIFY")
    so.thickness = 0.0006
    bv = ob.modifiers.new("Round", "BEVEL")
    bv.width = 0.0002
    me.shade_smooth()
    return _attach(ob, parent, "eyelet")


def drawcord(name, ob, start, n, length, radius, mat, tip_mat, parent=None, step=0.008, sway=0.0, clear=0.0008):
    """Cord hanging from an eyelet: walks down under gravity, kept just off the garment surface."""
    bvh = _bvh(ob)
    Mw = ob.matrix_world
    pts = [Vector(start) + Vector(n).normalized() * (radius + clear)]
    down = Vector((0, 0, -1))
    travelled = 0.0
    nrm0 = Vector(n).normalized()
    phase = (sum(map(ord, name)) % 100) / 100.0 * 2 * math.pi       # deterministic (str hash is salted)
    k = 0
    while travelled < length:
        t = travelled / max(length, 1e-6)
        # a cord leaving an eyelet bows out over the band, then drifts (sway, m per m of drop) with
        # a slight wave; a straight drop read as a rigid rod (7E)
        lat = sway + 0.12 * math.cos(2 * math.pi * 1.4 * t + phase) * (0.3 + t)
        out = nrm0 * (0.35 if k < 3 else 0.0)
        q = pts[-1] + down * step + (Vector((lat, 0, 0)) + out) * step
        k += 1
        loc, nn, _, d = bvh.find_nearest(q, 0.06)
        if loc is not None:
            if nn.dot(Vector(n)) < 0:
                nn = -nn
            gap = (q - loc).dot(nn)
            if gap < radius + clear:                        # lies on the cloth: pushed off it
                q = loc + nn * (radius + clear)
        pts.append(q)
        travelled += step
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radius
    cu.bevel_resolution = 3
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for k, q in enumerate(pts):
        sp.points[k].co = (*q, 1)
    cu.materials.append(mat)
    co = bpy.data.objects.new(name, cu)
    co.matrix_world = Mw.copy()
    out = [_attach(co, parent or ob, "drawcord")]
    # aglet: 18 mm tip
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=radius * 1.1, radius2=radius * 0.95, depth=0.018)
    me = bpy.data.meshes.new(name + "_tip")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(tip_mat)
    tp = bpy.data.objects.new(name + "_tip", me)
    a, b_ = pts[-1], pts[-3] if len(pts) > 2 else pts[0]
    ax = (a - b_).normalized()
    tp.matrix_world = Mw @ (Matrix.Translation(a - ax * 0.008) @ ax.to_track_quat("Z", "Y").to_matrix().to_4x4())
    out.append(_attach(tp, parent or ob, "drawcord"))
    return out


def _nearest_pattern(pid, pu, pv, k, u, v):
    sel = np.nonzero(pid == k)[0]
    if not len(sel):
        return None
    return int(sel[np.argmin((pu[sel] - u) ** 2 + (pv[sel] - v) ** 2)])


def jeans_bartacks(ob, panels, s, name, color=(0.55, 0.3, 0.07)):
    """Bartacks at the stress points of five-pocket jeans (pattern coordinates, see jeans_details):
    back pocket top corners, front pocket ends at the side seam, bottom of the fly J-stitch."""
    me = ob.data
    g = lambda k: np.array([d.value for d in me.attributes[k].data])
    pid, pu, pv = g("panel").astype(int), g("pu"), g("pv")
    X = np.array([v.co[:] for v in me.vertices])
    N = np.array([v.normal[:] for v in me.vertices])
    tm = thread_material("BH_BartackThread_denim", color)
    out = []
    for k, p in enumerate(panels):
        mt = getattr(p, "meta", {}) or {}
        if "side" not in mt:
            continue
        sd = mt["side"]
        pts = []                                  # (x, v, along: "v" vertical / "u" across)
        if mt["front"]:
            pts.append((mt["side_top"] + 0.004, mt["y_top"] - 0.07 * s, "v"))
            if sd > 0:
                pts.append((mt["cf_top"] + 0.004 * s, mt["y_c"] + 0.043 * s, "u"))
        else:
            cx_ = 0.5 * (mt["cf_top"] + mt["side_top"]) + 0.005
            w, top = 0.125 * s, mt["y_top"] - 0.085 * s
            pts += [(cx_ - w / 2 + 0.003, top - 0.004, "v"), (cx_ + w / 2 - 0.003, top - 0.004, "v")]
        for i, (x, v, ax) in enumerate(pts):
            u = x * sd
            j = _nearest_pattern(pid, pu, pv, k, u, v)
            if j is None:
                continue
            j2 = _nearest_pattern(pid, pu, pv, k, u + (0.01 * sd if ax == "u" else 0), v + (0.01 if ax == "v" else 0))
            along = Vector(X[j2]) - Vector(X[j]) if j2 is not None and j2 != j else Vector((0, 0, 1))
            out.append(bartack(f"{name}_bartack{k}_{i}", X[j], N[j], along, tm, ob, lift=0.0012))
    return out


def waist_drawcord(ob, m, band_top_z, band_w, band_lift, name, s=1.0, color=(0.85, 0.84, 0.8)):
    """Two metal eyelets on the front waistband 2.2 cm either side of the CF, a cord out of each."""
    me = ob.data
    X = np.array([v.co[:] for v in me.vertices])
    N = np.array([v.normal[:] for v in me.vertices])
    zc = band_top_z - band_w * 0.45
    cand = np.nonzero(np.abs(X[:, 2] - zc) < 0.01)[0]
    if not len(cand):
        return []
    ymin = X[cand, 1].min()                       # the body faces -y: front of the band
    from .construction import _metal
    metal = _metal("BH_EyeletMetal", (0.6, 0.58, 0.55), 0.3)
    cord = _flat_material("BH_Drawcord", color, 0.85)
    tip = _flat_material("BH_Aglet", (0.6, 0.58, 0.55), 0.35)
    out = []
    for sd in (1, -1):
        tgt = np.array([m["cx"] + sd * 0.022 * s, ymin, zc])
        j = cand[np.argmin(np.linalg.norm(X[cand] - tgt, axis=1))]
        p, n = Vector(X[j]), Vector(N[j])
        out.append(eyelet(f"{name}_eyelet{'L' if sd > 0 else 'R'}", p, n, metal, ob, lift=band_lift + 0.0004))
        out += drawcord(f"{name}_cord{'L' if sd > 0 else 'R'}", ob, p + n * band_lift, n, 0.24 * s, 0.0024,
                        cord, tip, sway=-0.06 * sd, clear=band_lift + 0.0012)
    return out


def tuck_cords_under(outer, body_obj, radius=0.0024):
    """After an outer garment is built: cords of the garments under it that hang outside it are
    re-routed beneath it (7E: joggers' drawcords hung over a hoodie's pocket). A cord point is
    covered when a ray from it toward the body crosses the outer garment; it then moves to just
    inside that surface. Below the outer hem the cord stays where it hangs."""
    from . import construction as CN
    dg = bpy.context.evaluated_depsgraph_get()
    ev = outer.evaluated_get(dg)
    me = ev.to_mesh()
    Mo = outer.matrix_world
    T = BVHTree.FromPolygons([Mo @ v.co for v in me.vertices], [p.vertices[:] for p in me.polygons])
    ev.to_mesh_clear()
    S = CN.Surface(body_obj)
    moved = 0
    for o in bpy.data.objects:
        if o.get("bh_part") != "drawcord" or o.type != "CURVE" or o.parent is outer:
            continue
        Mw = o.matrix_world
        Mi = Mw.inverted()
        for sp in o.data.splines:
            for pt in sp.points:
                p = Mw @ Vector(pt.co[:3])
                loc, _, _, _ = S.nearest(p, 0.25)
                if loc is None:
                    continue
                # toward the body along the line to its nearest point (body normals near the hip
                # crease pointed inward and missed every hit)
                to_b = loc - p
                dist = to_b.length
                if dist < 1e-5:
                    continue
                d_ = to_b / dist
                hit, hn, _, hd = T.ray_cast(p, d_, dist + 0.002)
                if hit is None:
                    continue                                   # not covered: hangs free
                q = hit + d_ * (radius + 0.0015)               # just inside the outer garment
                pt.co = (*(Mi @ q), 1.0)
                moved += 1
                continue
                pt.co = (*(Mi @ q), 1.0)
                moved += 1
        # the tip follows the cord's last point
    for o in bpy.data.objects:
        if o.get("bh_part") == "drawcord" and o.type == "MESH" and o.name.endswith("_tip"):
            cu = bpy.data.objects.get(o.name[:-4])
            if cu is not None and cu.type == "CURVE":
                last = cu.matrix_world @ Vector(cu.data.splines[0].points[-1].co[:3])
                o.matrix_world.translation = last
    return moved
