"""Shoe generator (knowledge/clothing_study.md §4): a shoe is a last + sole unit + upper + closures.

The last comes from the body's own foot: foot surface -> offset -> concavities bridged (toes become a
toe box). The sole unit is extruded from the footprint outline with heel-to-toe drop and toe spring;
the outsole gets a tread. Laces are criss-cross tubes over an eyelet stay. Everything sits on the
body's floor, so the foot sole hides inside the midsole.
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .ops import _obj, command
from . import clothing, fabrics


STYLES = {
    #               collar height, midsole heel/toe, upper fabric, sole colours, laces
    "sneaker": {"collar": 0.068, "mid_heel": 0.030, "mid_toe": 0.019, "upper": "canvas",
                "upper_color": (0.5, 0.48, 0.44), "mid_color": (0.8, 0.8, 0.77), "out_color": (0.28, 0.14, 0.06),
                "laces": True, "lace_color": (0.86, 0.85, 0.83)},
    "runner": {"collar": 0.072, "mid_heel": 0.036, "mid_toe": 0.024, "upper": "jersey",
               "upper_color": (0.03, 0.03, 0.035), "mid_color": (0.8, 0.8, 0.78), "out_color": (0.02, 0.02, 0.02),
               "laces": True, "lace_color": (0.04, 0.04, 0.04)},
    "boot": {"collar": 0.16, "mid_heel": 0.032, "mid_toe": 0.016, "upper": "leather",
             "upper_color": None, "mid_color": (0.03, 0.025, 0.02), "out_color": (0.02, 0.02, 0.02),
             "laces": True, "lace_color": (0.08, 0.05, 0.03)},
    "flat": {"collar": 0.035, "mid_heel": 0.008, "mid_toe": 0.006, "upper": "leather",
             "upper_color": (0.02, 0.02, 0.02), "mid_color": (0.02, 0.02, 0.02), "out_color": (0.05, 0.04, 0.03),
             "laces": False},
    "slide": {"collar": 0.0, "mid_heel": 0.03, "mid_toe": 0.022, "upper": "rubber_dark",
              "upper_color": None, "mid_color": (0.03, 0.03, 0.03), "out_color": (0.02, 0.02, 0.02),
              "laces": False, "strap_only": True},
}


def _foot_frame(P, m, side):
    cx = m["cx"]
    floor = m["floor"]
    sel = (np.sign(P[:, 0] - cx) == side) & (P[:, 2] < m["ankle"] + 0.08)
    F = P[sel]
    foot = F[F[:, 2] < floor + 0.025]
    xy = foot[:, :2] - foot[:, :2].mean(0)
    w, v = np.linalg.eigh(xy.T @ xy)
    ax = v[:, np.argmax(w)]
    if ax[1] > 0:            # point toward the toes (front = -Y)
        ax = -ax
    t = (foot[:, :2] - foot[:, :2].mean(0)) @ ax
    heel = foot[:, :2].mean(0) + ax * t.min()
    length = float(t.max() - t.min())
    lat = np.array([-ax[1], ax[0]])
    return {"sel": sel, "axis": ax, "lat": lat, "heel": heel, "length": length, "floor": floor}


def _u(XY, fr):
    return ((XY - fr["heel"]) @ fr["axis"]) / fr["length"]


def _outline(points2d, n=72, grow=0.005):
    """Smooth closed footprint outline: convex hull, resampled by angle, grown outward."""
    from scipy.spatial import ConvexHull
    hull = points2d[ConvexHull(points2d).vertices]
    c = hull.mean(0)
    ang = np.arctan2(hull[:, 1] - c[1], hull[:, 0] - c[0])
    order = np.argsort(ang)
    hull, ang = hull[order], ang[order]
    rad = np.linalg.norm(hull - c, axis=1)
    A = np.linspace(-math.pi, math.pi, n, endpoint=False)
    ang_ext = np.concatenate([ang - 2 * math.pi, ang, ang + 2 * math.pi])
    rad_ext = np.concatenate([rad, rad, rad])
    R = np.interp(A, ang_ext, rad_ext)
    R = np.convolve(np.concatenate([R[-3:], R, R[:3]]), np.ones(5) / 5, "same")[3:-3]
    pts = c + np.stack([np.cos(A), np.sin(A)], 1) * (R + grow)[:, None]
    return pts


def _slab(name, ring, z_bot, z_top, mat):
    """Closed prism from a 2-D ring with per-point bottom/top heights."""
    bm = bmesh.new()
    bot = [bm.verts.new((p[0], p[1], zb)) for p, zb in zip(ring, z_bot)]
    top = [bm.verts.new((p[0], p[1], zt)) for p, zt in zip(ring, z_top)]
    n = len(ring)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((bot[i], bot[j], top[j], top[i]))
    bm.faces.new(list(reversed(bot)))
    bm.faces.new(top)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    bev = ob.modifiers.new("Round", "BEVEL")
    bev.width = 0.003
    bev.segments = 3
    bev.limit_method = "ANGLE"
    ws = ob.modifiers.new("Normals", "WEIGHTED_NORMAL")
    ws.keep_sharp = True
    me.materials.append(mat)
    return ob


def _tread_material(name, color):
    mat = fabrics.make_fabric(name, "rubber_dark", color)
    nt = mat.node_tree
    b = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    w = nt.nodes.new("ShaderNodeTexWave")
    w.bands_direction = "DIAGONAL"
    w.inputs["Scale"].default_value = 60.0
    v = nt.nodes.new("ShaderNodeTexVoronoi")
    v.inputs["Scale"].default_value = 140.0
    mx = nt.nodes.new("ShaderNodeMath")
    mx.operation = "MAXIMUM"
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.7
    bump.inputs["Distance"].default_value = 0.001
    nt.links.new(tc.outputs["Object"], w.inputs["Vector"])
    nt.links.new(tc.outputs["Object"], v.inputs["Vector"])
    nt.links.new(w.outputs["Fac"], mx.inputs[0])
    nt.links.new(v.outputs["Distance"], mx.inputs[1])
    nt.links.new(mx.outputs[0], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return mat


def _upper(body_obj, P, m, fr, st, name, s):
    """Shoe upper from the foot: cut, offset, bridge toes into a toe box, Solidify."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body_obj.evaluated_get(dg)
    bm = bmesh.new()
    bm.from_mesh(ev.to_mesh())
    ev.to_mesh_clear()
    bm.transform(body_obj.matrix_world)
    bm.verts.ensure_lookup_table()
    XY = P[:, :2]
    u = _u(XY, fr)
    z = P[:, 2] - fr["floor"]
    collar = st["collar"] * s
    # collar line: low at the heel/sides, rises over the instep into the throat (laced region)
    collar_u = collar + np.clip(u - 0.38, 0, None) * 0.9
    f = np.where(fr["sel"], np.minimum(collar_u - z, z - 0.010), -1.0)
    if st.get("strap_only"):
        band = 0.045 * s
        f = np.where(fr["sel"], np.minimum(np.minimum(band - np.abs(u - 0.62) * 1.0, z - 0.012), 0.06 - z), -1.0)
    f = np.where(np.abs(f) < 4e-4, np.where(f < 0, -4e-4, 4e-4), f)
    clothing.level_set_cut(bm, f)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=0.0006)
    # keep the largest piece
    comps, seen = [], set()
    for v0 in bm.verts:
        if v0 in seen:
            continue
        stack, comp = [v0], []
        seen.add(v0)
        while stack:
            v = stack.pop()
            comp.append(v)
            for e in v.link_edges:
                o = e.other_vert(v)
                if o not in seen:
                    seen.add(o)
                    stack.append(o)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    drop = [v for c in comps[1:] for v in c]
    if drop:
        bmesh.ops.delete(bm, geom=drop, context="VERTS")
    bm.normal_update()
    # subdivide once (toes need resolution to bridge smoothly), then bridge into a last shape
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
    bm.normal_update()
    for v in bm.verts:
        v.co += v.normal * 0.004
    clothing._bridge_concavities(bm, body_obj, 0.005, 160)    # toes vanish into one toe box
    # toe box: individual toes must not read through. Snap the forefoot onto the convex hull of the
    # forefoot (bridges every gap between toes), blended in from 50 % to 65 % of the foot length,
    # then relax so hull facets don't show.
    from scipy.spatial import ConvexHull
    co = np.array([v.co[:] for v in bm.verts])
    uu = _u(co[:, :2], fr)
    hh = co[:, 2] - fr["floor"]
    sel = (uu > 0.45) & (hh > 0.003)
    if sel.sum() > 50:
        pts = co[sel]
        hull = ConvexHull(pts)
        hb = bmesh.new()
        hv = [hb.verts.new(p) for p in pts]
        for simp in hull.simplices:
            try:
                hb.faces.new([hv[i] for i in simp])
            except ValueError:
                pass
        hbvh = BVHTree.FromBMesh(hb)
        k = np.clip((uu - 0.5) / 0.15, 0, 1)
        k = k * k * (3 - 2 * k)
        for i, v in enumerate(bm.verts):
            if k[i] <= 0 or hh[i] < 0.003:
                continue
            loc, _, _, _ = hbvh.find_nearest(v.co)
            if loc is not None:
                v.co = v.co.lerp(loc, float(k[i]))
        hb.free()
        fore = [v for i, v in enumerate(bm.verts) if k[i] > 0 and not v.is_boundary]
        for _ in range(24):
            bmesh.ops.smooth_vert(bm, verts=fore, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
        # smoothing shrinks the toe box a little: re-snap anything that fell inside the hull
        hb2 = bmesh.new()
        hv2 = [hb2.verts.new(p) for p in pts]
        for simp in hull.simplices:
            try:
                hb2.faces.new([hv2[i] for i in simp])
            except ValueError:
                pass
        hb2.normal_update()
        hbvh2 = BVHTree.FromBMesh(hb2)
        cen = Vector(pts.mean(0))
        for v in fore:
            loc, nrm, _, _ = hbvh2.find_nearest(v.co)
            if loc is not None and (v.co - loc).dot((loc - cen).normalized()) < 0:
                v.co = v.co.lerp(loc, 0.8)
        hb2.free()
    bm.normal_update()
    # toe box: extend the front ~8 mm beyond the toes and round it
    for v in bm.verts:
        uu = float(_u(np.array([v.co.x, v.co.y]), fr))
        k = np.clip((uu - 0.72) / 0.28, 0, 1) ** 1.5
        if k > 0:
            v.co.x += fr["axis"][0] * 0.008 * k
            v.co.y += fr["axis"][1] * 0.008 * k
            v.co.z += 0.004 * k * np.clip((v.co.z - fr["floor"]) / 0.04, 0, 1)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    me.shade_smooth()
    sol = ob.modifiers.new("Thickness", "SOLIDIFY")
    sol.thickness = 0.0028
    sol.offset = 1.0
    sol.use_rim = True
    sol.use_quality_normals = True
    sub = ob.modifiers.new("Smooth", "SUBSURF")
    sub.levels = 1
    sub.render_levels = 2
    return ob


def _laces(upper, fr, st, s, name):
    if not st.get("laces"):
        return None
    dg = bpy.context.evaluated_depsgraph_get()
    bvh = BVHTree.FromObject(upper, dg)
    pairs = []
    n_eye = 6 if st["collar"] < 0.1 else 8
    u0, u1 = (0.42, 0.70) if st["collar"] < 0.1 else (0.30, 0.68)
    for i in range(n_eye):
        uu = u0 + (u1 - u0) * i / (n_eye - 1)
        base = fr["heel"] + fr["axis"] * fr["length"] * uu
        row = []
        for sgn in (-1, 1):
            half = (0.011 + 0.004 * (1 - i / (n_eye - 1))) * s
            xy = base + fr["lat"] * sgn * half
            hit, nrm, _, _ = bvh.ray_cast(Vector((xy[0], xy[1], fr["floor"] + 0.3)), Vector((0, 0, -1)))
            if hit is None:
                break
            row.append(hit + nrm * 0.0025)
        if len(row) == 2:
            pairs.append(row)
    if len(pairs) < 2:
        return None
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = 0.0018
    cu.bevel_resolution = 2
    def poly(points):
        sp = cu.splines.new("POLY")
        sp.points.add(len(points) - 1)
        for pt, co in zip(sp.points, points):
            pt.co = (co.x, co.y, co.z, 1.0)

    def arc(a, b, lift=0.0015, n=6):
        return [a.lerp(b, i / (n - 1)) + Vector((0, 0, lift * math.sin(math.pi * i / (n - 1)))) for i in range(n)]

    # criss-cross: each segment goes from one side of row i to the other side of row i+1
    for i in range(len(pairs) - 1):
        for a, b in ((pairs[i][0], pairs[i + 1][1]), (pairs[i][1], pairs[i + 1][0])):
            poly(arc(a, b))
    for row in (pairs[0], pairs[-1]):          # bar across the first and last rows
        poly(arc(row[0], row[1], 0.001))
    top = pairs[-1]
    mid = (top[0] + top[1]) / 2 + Vector((0, 0, 0.004))
    ax = Vector((fr["axis"][0], fr["axis"][1], 0))
    for sgn in (-1, 1):                        # bow loops + hanging ends
        lat = Vector((fr["lat"][0], fr["lat"][1], 0)) * sgn
        loop = [mid + lat * (0.02 * math.sin(t)) + ax * (0.012 * (1 - math.cos(t))) + Vector((0, 0, 0.003 * math.sin(t)))
                for t in np.linspace(0, 2 * math.pi, 14)]
        poly(loop)
        poly([mid, mid + lat * 0.006 + ax * 0.015 - Vector((0, 0, 0.004)), mid + lat * 0.01 + ax * 0.035 - Vector((0, 0, 0.012))])
    ob = bpy.data.objects.new(name, cu)
    bpy.context.scene.collection.objects.link(ob)
    cu.materials.append(fabrics.make_fabric(name + "_cord", "cotton_knit", st["lace_color"]))
    return ob


@command(mutates=True)
def shoes(body, style="sneaker", color=None, sole_color=None, name="Shoe", mask_body=True):
    """Generate a pair of shoes fitted to the body's feet (see _shoes); the feet inside are masked."""
    body_obj = _obj(body)
    with clothing._NoMask(body_obj):
        res = _shoes(body, style, color, sole_color, name)
    cov = res.pop("_covered", [])
    if mask_body and style != "slide":
        res["masked_body_verts"] = clothing._mask_covered(body_obj, cov)
    return res


def _shoes(body, style="sneaker", color=None, sole_color=None, name="Shoe"):
    """Generate a pair of shoes fitted to the body's feet. style: sneaker | runner | boot | flat | slide.
    Built as: upper (foot-derived last, bridged toe box, thickness) + midsole (heel-to-toe drop, toe spring)
    + outsole (tread) + laces. The foot sole hides inside the midsole."""
    body_obj = _obj(body)
    st = dict(STYLES[style])
    if color is not None:
        st["upper_color"] = color
    if sole_color is not None:
        st["mid_color"] = sole_color
    P = clothing._world_verts(body_obj)
    m = clothing.measure_body(P)
    s = m["height"] / 1.65
    made = []
    covered = []
    upper_mat = fabrics.make_fabric(f"{name}_upper", st["upper"], st["upper_color"])
    mid_mat = fabrics.make_fabric(f"{name}_midsole", "rubber", st["mid_color"])
    out_mat = _tread_material(f"{name}_outsole", st["out_color"])
    for side, tag in ((1, "L"), (-1, "R")):
        fr = _foot_frame(P, m, side)
        zf = P[:, 2] - fr["floor"]
        covered += list(np.nonzero(fr["sel"] & (zf < st["collar"] * s * 0.75))[0])
        up = _upper(body_obj, P, m, fr, st, f"{name}_{tag}_upper", s)
        up.data.materials.append(upper_mat)
        foot2d = P[fr["sel"] & (P[:, 2] < fr["floor"] + 0.03)][:, :2]
        ring = _outline(foot2d, grow=0.002 if style != "flat" else 0.0)
        # toe extension to match the toe box
        uu = _u(ring, fr)
        k = np.clip((uu - 0.72) / 0.28, 0, 1) ** 1.5
        ring = ring + np.outer(k * 0.008, fr["axis"])
        uu = _u(ring, fr)
        spring = 0.012 * np.clip((uu - 0.8) / 0.2, 0, 1) ** 2 * s
        heel_lift = st["mid_heel"] * s
        toe_lift = st["mid_toe"] * s
        thick = heel_lift + (toe_lift - heel_lift) * np.clip(uu, 0, 1)
        fz = fr["floor"]
        out_t = 0.006 * s
        outs = _slab(f"{name}_{tag}_outsole", ring * 1.0, fz + spring, fz + spring + out_t, out_mat)
        mids = _slab(f"{name}_{tag}_midsole", ring - (ring - ring.mean(0)) * 0.004, fz + spring + out_t - 0.001,
                     fz + spring + thick, mid_mat)
        # the body stands on the outsole: everything is built from the floor up, so lift the shoe
        # parts' bottoms to the floor and accept the foot inside the midsole
        made += [up.name, outs.name, mids.name]
        lc = _laces(up, fr, st, s, f"{name}_{tag}_laces")
        if lc:
            made.append(lc.name)
    return {"objects": made, "style": style, "_covered": covered}
