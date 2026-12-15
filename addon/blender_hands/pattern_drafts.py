"""Garment recipes on top of the pattern engine: draft -> arrange -> sew -> finish."""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector

from . import clothing as CL
from . import construction as CN
from . import fabrics as FB
from . import patterns as PT


def _proxy_collider(B, tops=True, crotch=False):
    m = dict(B.m)
    m["_crotch"] = crotch
    m["_bust"] = tops
    bb = CL._body_proxy(B.obj, m if (tops or crotch) else None)
    me = bpy.data.meshes.new("_bh_collider")
    bb.to_mesh(me)
    bb.free()
    ob = bpy.data.objects.new("_bh_collider", me)
    bpy.context.scene.collection.objects.link(ob)
    ob.hide_render = True
    return ob


def _drop_collider(ob):
    me = ob.data
    bpy.data.objects.remove(ob)
    bpy.data.meshes.remove(me)


def _cap_seams(panels, data_place):
    """Which sleeve-cap half meets the front armhole: decided geometrically after arrangement."""
    seams = []
    byname = {p.name: p for p in panels}
    for sl, arm in (("sleeve_L", "armhole_R"), ("sleeve_R", "armhole_L")):
        S = byname[sl]
        fr = byname["front"].place(byname["front"].seg(arm))
        bk = byname["back"].place(byname["back"].seg(arm))
        cR = S.place(S.seg("cap_R"))
        cL = S.place(S.seg("cap_L"))
        mid = lambda P: P[len(P) // 2]
        d1 = np.linalg.norm(mid(cR) - mid(fr)) + np.linalg.norm(mid(cL) - mid(bk))
        d2 = np.linalg.norm(mid(cL) - mid(fr)) + np.linalg.norm(mid(cR) - mid(bk))
        if d1 <= d2:
            seams += [("front", arm, sl, "cap_R"), ("back", arm, sl, "cap_L")]
        else:
            seams += [("front", arm, sl, "cap_L"), ("back", arm, sl, "cap_R")]
    return seams


def _mark_seams(ob, data, seam_fams):
    """Tag sewn vertices per seam family as attributes (they survive welding)."""
    me = ob.data
    n = len(me.vertices)
    for fam, (keys, _plus) in seam_fams.items():
        arr = np.zeros(n, np.float32)
        for (pa, sa), (pb, sb), pr in data["pairs"]:
            if any(k in sa or k in sb for k in keys):
                for a, b in pr:
                    arr[a] = 1
                    arr[b] = 1
        at = me.attributes.new("_seam_" + fam, "FLOAT", "POINT")
        at.data.foreach_set("value", arr)


def _finish(ob, B, data, fabric, shader, color, name, seam_fams, hem_spec, bands, extra_feats=None,
            thickness=None, mech=None):
    """Weld, fields (hem, waist, seams, curvature), thickness, material, sewn-on bands."""
    info = PT.weld_seams(ob, data)
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.normal_update()
    hd = CL._hem_distance(bm)
    hd_arr = np.array([hd[v] for v in bm.verts])
    loops = CL._boundary_loops(bm)
    top = max(loops, key=lambda lp: sum(v.co.z for v in lp) / len(lp)) if loops else []
    wd = CL._hem_distance(bm, max_d=0.08, seeds=top)
    wd_arr = np.array([wd[v] for v in bm.verts])
    cvx = CN.convexity(bm)
    X = np.array([v.co[:] for v in bm.verts])
    pid = np.array([d.value for d in me.attributes["panel"].data])
    seam_arrays = {}
    for fam, (_keys, plus) in seam_fams.items():
        at = me.attributes.get("_seam_" + fam)
        if at is None:
            continue
        mark = np.array([d.value for d in at.data])
        seeds = [bm.verts[i] for i in np.nonzero(mark > 0.5)[0]]
        if not seeds:
            continue
        dist = CL._hem_distance(bm, max_d=0.03, seeds=seeds)
        d = np.array([dist[v] for v in bm.verts])
        if plus is None:      # seam inside one panel (sleeve underarm): sign by grain-u side
            uv = np.zeros(len(me.vertices))
            for poly in me.polygons:
                for li in poly.loop_indices:
                    uv[me.loops[li].vertex_index] = me.uv_layers["grain"].data[li].uv[0]
            sign = np.where(uv >= 0, 1.0, -1.0)
        else:
            sign = np.where(np.isin(pid, plus), 1.0, -1.0)
        seam_arrays[fam] = np.where(d < 9, d * sign, 1.0).astype(np.float32)
    bm.free()
    for nm, arr in (("hem_dist", hd_arr), ("waist_dist", wd_arr), ("convex", cvx), *seam_arrays.items()):
        a = me.attributes.get(nm) or me.attributes.new(nm, "FLOAT", "POINT")
        a.data.foreach_set("value", np.asarray(arr, np.float32))
    me.shade_smooth()
    mech = mech or PT.MECH[fabric]
    thick = thickness or mech[7]
    hw, hstyle = hem_spec
    w = CN.hem_band_weight(hd_arr, hw)
    vg = ob.vertex_groups.new(name="hem_band")
    wq = np.round(0.5 + 0.5 * w, 2)
    for val in np.unique(wq):
        vg.add([int(i) for i in np.nonzero(wq == val)[0]], float(val), "REPLACE")
    sol = ob.modifiers.new("Thickness", "SOLIDIFY")
    sol.thickness = thick * 2
    sol.vertex_group = "hem_band"
    sol.thickness_vertex_group = 0.5
    sol.offset = 0.0
    sol.use_rim = True
    sol.use_even_offset = False
    sol.use_quality_normals = True
    sub = ob.modifiers.new("Smooth", "SUBSURF")
    sub.levels = 1
    sub.render_levels = 1
    feats = {"grain": True, "seams": seam_style(fabric, seam_arrays), "hem": (hw, hstyle)}
    feats.update(extra_feats or {})
    mat = FB.make_fabric(f"{name}_{fabric}", shader, color, features=feats)
    me.materials.append(mat)
    parts = []
    for (which, width, lift, th, sh, stitch) in bands:
        parts.append(CN.band(ob, which, width, lift, th, sh, color, f"band_{which}", stitch=stitch))
    info["parts"] = [p for p in parts if p]
    ob["bh_garment"] = B.obj.name
    return info, X, hd_arr


def seam_style(fabric, seam_arrays):
    style = CN.SEAM_STYLE.get(PT.SHADER_OF.get(fabric, fabric), "overlock")
    return {k: style for k in seam_arrays}


def _covered(B, ob, hd_arr):
    """Body vertices hidden under the garment: a ray along the body normal hits the garment within
    6 cm at a point >= 2 cm from any hem (nearest-point tests hide skin below hems)."""
    from mathutils.bvhtree import BVHTree
    me = ob.data
    bvh = BVHTree.FromPolygons([v.co[:] for v in me.vertices], [p.vertices[:] for p in me.polygons])
    dg = bpy.context.evaluated_depsgraph_get()
    ev = B.obj.evaluated_get(dg)
    bm = bmesh.new()
    bm.from_mesh(ev.to_mesh())
    ev.to_mesh_clear()
    bm.transform(B.obj.matrix_world)
    bm.normal_update()
    out = []
    for v in bm.verts:
        loc, n, fi, d = bvh.ray_cast(v.co + v.normal * 0.0005, v.normal, 0.045)
        if loc is None:
            # skin poking *through* the garment (e.g. bust under a tee that draped on the smoothed
            # bra proxy): the garment lies just inside -> hide it too
            loc, n, fi, d = bvh.ray_cast(v.co, -v.normal, 0.015)
            if loc is None:
                continue
        poly = me.polygons[fi]
        if min(hd_arr[i] for i in poly.vertices) >= 0.035:
            out.append(v.index)
    bm.free()
    return np.array(out, int)


def make(kind, B, fit, fabric, color, name, p):
    if kind in ("tee", "longsleeve", "sweatshirt"):
        return make_top(kind, B, fit, fabric, color, name, p)
    if kind in ("trousers", "shorts", "jeans"):
        from . import pattern_bottoms
        return pattern_bottoms.make_trousers(kind, B, fit, fabric, color, name, p)
    if kind == "skirt":
        from . import pattern_bottoms
        return pattern_bottoms.make_skirt(B, fit, fabric, color, name, p)
    if kind == "hoodie":
        return make_top("hoodie", B, fit, fabric, color, name, p)
    raise ValueError(kind)


def make_top(kind, B, fit, fabric, color, name, p):
    fabric = fabric or {"tee": "jersey", "longsleeve": "jersey", "sweatshirt": "fleece", "hoodie": "fleece"}[kind]
    sleeve = {"tee": "short", "longsleeve": "long", "sweatshirt": "long", "hoodie": "long"}[kind]
    length = p.get("length", "hip" if kind in ("tee", "longsleeve") else "long")
    panels, info = PT.draft_top(B, fit, length=length, sleeve=p.get("sleeve", sleeve), neck=p.get("neck", "crew"))
    PT.arrange_top(B, panels, info, gap=p.get("gap", 0.03))
    seams = list(PT.SEAMS_TOP) + _cap_seams(panels, None)
    ob, data = PT.build_garment(name, panels, seams, B, h=p.get("h", 0.012), seed=p.get("seed", 1),
                                attach={"sleeve_L": p.get("attach_r", 0.14), "sleeve_R": p.get("attach_r", 0.14)})
    fams = {"side_sdf": (("side", "shoulder"), [0]),       # front(+) | back: side + shoulder seams
            "armscye_sdf": (("armhole",), [0, 1]),          # bodice(+) | sleeve: set-in seam
            "underarm_sdf": (("underarm",), None)}          # closes the sleeve tube
    _mark_seams(ob, data, fams)
    col = _proxy_collider(B, tops=True)
    mech = PT.MECH[fabric]
    try:
        sim = PT.sew_simulate(ob, B, mech, frames=p.get("frames", 70), collider_obj=col)
    finally:
        _drop_collider(col)
    hem = (0.018, "coverstitch") if fabric in ("jersey",) else (0.0, "none")
    bands = [("top", 0.018, 0.001, 0.0014, "rib", (0.0045, 0.0105))]
    if kind in ("sweatshirt", "hoodie"):
        bands = [("top", 0.02, 0.0012, 0.002, "rib", (0.004,)), ("bottom", 0.06, 0.0015, 0.0022, "rib", (0.004,))]
    finfo, X, hd = _finish(ob, B, data, fabric, PT.SHADER_OF[fabric], color, name, fams, hem, bands, mech=mech)
    res = {"object": ob.name, "kind": kind, "fit": fit, "fabric": fabric, "verts": len(ob.data.vertices),
           "sewing_edges": data["sew_edges"], **sim, **finfo,
           "draft": {k: round(v, 4) if isinstance(v, float) else v for k, v in info.items()}}
    res["_covered"] = _covered(B, ob, hd)
    return res
