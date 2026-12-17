"""Garment recipes on top of the pattern engine: draft -> arrange -> sew -> finish."""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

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


def _layer_span(mech):
    """Feather span for lifting onto worn layers: stiff textiles bridge, limp ones follow (F022)."""
    if not mech:
        return 1.0
    bend = mech[4]
    return float(np.clip(1.0 + 0.75 * np.log10(max(bend, 1.0) / 20.0), 1.0, 2.5))


def _finish(ob, B, data, fabric, shader, color, name, seam_fams, hem_spec, bands, extra_feats=None,
            thickness=None, mech=None):
    """Weld, fields (hem, waist, seams, curvature), thickness, material, sewn-on bands."""
    info = PT.weld_seams(ob, data)
    # triangles -> quads: cleaner subdivision limit surface and ~3x less OpenSubdiv memory (an all-
    # triangle 22k-face trouser needed 2.7 GB to subdivide and OOM-killed a full-character render)
    import math as _m
    _bm = bmesh.new()
    _bm.from_mesh(ob.data)
    bmesh.ops.join_triangles(_bm, faces=_bm.faces, angle_face_threshold=_m.radians(40),
                             angle_shape_threshold=_m.radians(40))
    _bm.to_mesh(ob.data)
    _bm.free()
    ob["seam_gap_mean_mm"] = info["seam_gap_mean_mm"]
    ob["seams_closed"] = info["seams_closed"]
    if ob.get("_bh_layered") and getattr(B, "layer_gap", 0.0) > 0:
        info["layer_conformed"] = CL._conform_under(ob, B.obj)
    if ob.get("_bh_layered"):
        info["layer_pushed"] = CL._resolve_layers(ob, B.obj, span=_layer_span(mech),
                                                    # push mode: wrists poked 2.8 mm at 2.2 (F022)
                                                    clear=0.0035 if getattr(B, "layer_gap", 0.0) > 0 else 0.0022)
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
    mech = mech or PT.mech_of(fabric)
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
    sub.quality = 2
    if ob.get("_bh_layered") and getattr(B, "layer_gap", 0.0) > 0:
        # second press against the final (solidified + subdivided) surface: subdivision pulls a
        # coarse sleeve tube inward between vertices and the shirt showed through (F022)
        dg_ = bpy.context.evaluated_depsgraph_get()
        dg_.update()
        info["layer_conformed_final"] = CL._conform_under(ob, B.obj, clear=0.0015)
        info["layer_culled_verts"] = CL._mask_covered_layers(ob, B.obj)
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
    from . import textiles as TX
    sk = PT.SHADER_OF.get(fabric, fabric)
    sk = TX.TEXTILES[sk]["shader"] if sk in TX.TEXTILES else sk
    style = CN.SEAM_STYLE.get(sk, "overlock")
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
    # around the neck a collar leaf rolls 3-4 cm away from the skin: a hit that far out does not hide
    # the skin (masked neck showed as black stair-steps under a shirt collar, F019)
    z_neck = B.m["shoulder"] if "shoulder" in B.m else B.m["neck"] - 0.06
    for v in bm.verts:
        reach = 0.012 if v.co.z > z_neck else 0.045
        loc, n, fi, d = bvh.ray_cast(v.co + v.normal * 0.0005, v.normal, reach)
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
    if kind in ("tee", "longsleeve", "sweatshirt", "shirt", "jacket", "dress"):
        return make_top(kind, B, fit, fabric, color, name, p)
    if kind in ("trousers", "shorts", "jeans", "leggings", "bike_shorts"):
        from . import pattern_bottoms
        return pattern_bottoms.make_trousers(kind, B, fit, fabric, color, name, p)
    if kind == "skirt":
        from . import pattern_bottoms
        return pattern_bottoms.make_skirt(B, fit, fabric, color, name, p)
    if kind == "hoodie":
        return make_top("hoodie", B, fit, fabric, color, name, p)
    raise ValueError(kind)


def draft_hood(B, front, back, s):
    """Two-piece hood (left/right halves sewn along the crown). Neck edge = half the neckline."""
    from .patterns import Panel, bezier
    Lf = PT.polylen(front.seg("neck_R"))
    Lb = PT.polylen(back.seg("neck_R"))
    Ln = Lf + Lb
    Hh, Hd = 0.355 * s, 0.25 * s
    nF = np.array([[0.0, 0.0], [Lf, 0.0]])
    nB = np.array([[Lf, 0.0], [Ln, 0.012]])
    crown = bezier((Ln, 0.012), (Hd * 1.08, 0.09), (Hd * 0.98, Hh * 0.97), (0.07 * s, Hh), 28)
    face = bezier((0.07 * s, Hh), (0.015, Hh * 0.62), (0.0, 0.18), (0.0, 0.0), 22)
    segs = [("neckF", nF), ("neckB", nB), ("crown", crown), ("face", face)]
    P = Panel("hood_P", segs)
    out = []
    for n, p in reversed(segs):
        q = p[::-1].copy()
        q[:, 0] *= -1
        out.append((n, q))
    N = Panel("hood_N", out)
    return P, N


def arrange_hood(B, hoodP, hoodN, front, back, down=True, fold_deg=150.0, lean=0.0):
    """Hood starts as an open funnel standing off the neckline (never through the head); gravity then
    lays it down over the upper back. The neck edge is pinned onto the neckline by `attach`."""
    m = B.m
    nf = front.place(front.seg("neck_R"))[::-1]       # CF -> +x side neck
    nb = back.place(back.seg("neck_R"))               # +x side neck -> CB ... orientation checked below
    if np.linalg.norm(nb[0] - nf[-1]) > np.linalg.norm(nb[-1] - nf[-1]):
        nb = nb[::-1]
    if np.linalg.norm(nf[0][:1] - m["cx"]) > np.linalg.norm(nf[-1][:1] - m["cx"]):
        nf = nf[::-1]
    path = np.r_[nf, nb[1:]]
    arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    neck_axis = np.array([m["cx"], path[:, 1].mean(), 0.0])
    # neck ring in polar form (angle from CF toward the side, 0..pi) for the hood-down cone
    c_xy = np.array([m["cx"], 0.5 * (path[0, 1] + path[-1, 1])])
    rel = path[:, :2] - c_xy
    ang_s = np.arctan2(np.abs(rel[:, 0]), -rel[:, 1])
    o = np.argsort(ang_s)
    ang_s, rad_s, z_s = ang_s[o], np.linalg.norm(rel, axis=1)[o], path[o, 2]
    for H, sgn in ((hoodP, 1.0), (hoodN, -1.0)):
        def f(V, sgn=sgn):
            x = np.abs(V[:, 0])
            y = V[:, 1]
            t = np.clip(x / max(PT.polylen(hoodP.seg("neckF")) + PT.polylen(hoodP.seg("neckB")), 1e-6), 0, 1) * arc[-1]
            base = np.c_[[np.interp(t, arc, path[:, k]) for k in range(3)]].T
            base[:, 0] = m["cx"] + sgn * np.abs(base[:, 0] - m["cx"])
            rad = base - neck_axis
            rad[:, 2] = 0
            rad /= np.linalg.norm(rad, axis=1, keepdims=True) + 1e-9
            # lean > 0 tilts the funnel backward (+y is the back here) so gravity folds it onto the back
            d = rad * 0.55 + np.array([0, 0, 1.0]) * 0.83 + np.array([0, 1.0, 0]) * lean
            d /= np.linalg.norm(d, axis=1, keepdims=True)
            # past the back neck the crown continues straight back
            over = np.maximum(x - arc[-1] * 0 - (PT.polylen(hoodP.seg("neckF")) + PT.polylen(hoodP.seg("neckB"))), 0)
            up_pos = base + d * y[:, None] + np.array([0, 1.0, 0]) * over[:, None] + rad * 0.01
            if not down:
                return up_pos
            # hood down: the halves lie on a cone around the neck. Angle round the neck runs from the
            # CF (0) to the CB (pi) along the neck edge, and the face edge wraps from the CF over the
            # shoulder to the hood tip at the centre back; distance down the cone grows with height.
            Ln_ = PT.polylen(hoodP.seg("neckF")) + PT.polylen(hoodP.seg("neckB"))
            Hh_ = max(V[:, 1].max(), 1e-3)
            # hood down: the face edges stay close round the neck (a low collar at the front and sides)
            # and the hood body hangs behind. The old mapping (phi ~ x + 0.6 y, distance 0.8 y) laid
            # the front of the hood over the shoulders as flaps (bench b4: front "wings").
            # normalise by the crown's x at that height so the whole crown seam lands on the CB
            # (phi = pi): with a constant denominator the crown tip sat at 0.78 pi, the two halves'
            # crowns started ~10 cm apart and the sewing dragged one half across the back (b4h:
            # hood_P spanned x -0.10..0.15, a flap stood on the other shoulder)
            cr = np.asarray(hoodP.seg("crown"), float)
            cr = cr[np.argsort(cr[:, 1])]
            xc = np.interp(y, cr[:, 1], cr[:, 0], left=Ln_, right=cr[-1, 0])
            phi = np.pi * np.clip((x + y * 1.6) / (np.maximum(xc, 1e-3) + y * 1.6), 0, 1)
            dd = y * (0.25 + 0.95 * (phi / np.pi) ** 1.2)
            u = np.c_[sgn * np.sin(phi), -np.cos(phi)]
            # the back part hangs nearly vertical just clear of the shoulder blades (a 72 deg cone stood
            # out behind like a cape and the sim then dropped the halves unevenly, b4h)
            slope = np.radians(28 + 54 * (phi / np.pi))
            r0 = np.interp(phi, ang_s, rad_s) + 0.012 + 0.03 * (phi / np.pi) ** 2
            xy = c_xy + (r0 + dd * np.cos(slope))[:, None] * u
            zb = np.interp(phi, ang_s, z_s)
            return np.c_[xy, zb - dd * np.sin(slope)]
        H.place = f


def _kangaroo_pocket(ob, B, fabric, color, name):
    """Kangaroo pocket: a patch cut in front-panel pattern space (above the rib band), slanted
    hand openings left open (no stitch across them visually: the patch edge itself)."""
    me = ob.data
    g = lambda n: np.array([d.value for d in me.attributes[n].data])
    pid, pu, pv = g("panel"), g("pu"), g("pv")
    s = B.m["height"] / 1.65
    y0, y1 = 0.065 * s, 0.25 * s
    wb, wt = 0.165 * s, 0.10 * s
    t = np.clip((pv - y0) / (y1 - y0), 0, 1)
    half = wb + (wt - wb) * t
    sd = np.maximum.reduce([np.abs(pu) - half, y0 - pv, pv - y1])
    inside = np.where(pid == 0, -sd, -1.0)
    return CN.patch(ob, inside, 0.0012, PT.mech_of(fabric)[7] * 2, PT.SHADER_OF.get(fabric, fabric), color, "pocket",
                    stitch=(0.004,))


def draft_collar(front, back, ratio=0.86, width=0.018):
    """Crew-neck rib collar: a strip cut shorter than the neckline (rib is stretched onto it, which
    pulls the neckline in against the neck - the old duplicated band had no tension, F013)."""
    from .patterns import Panel
    Lf = PT.polylen(front.seg("neck")) * ratio
    Lb = PT.polylen(back.seg("neck")) * ratio
    Lc = Lf + Lb
    segs = [("neckF", np.array([[0.0, 0.0], [Lf, 0.0]])), ("neckB", np.array([[Lf, 0.0], [Lc, 0.0]])),
            ("endB", np.array([[Lc, 0.0], [Lc, width]])), ("fold", np.array([[Lc, width], [0.0, width]])),
            ("endA", np.array([[0.0, width], [0.0, 0.0]]))]
    P = Panel("collar", segs)
    P.meta = {"Lf": Lf, "Lc": Lc, "w": width}
    return P


def arrange_collar(B, collar, front, back):
    m = B.m
    fn = front.place(front.seg("neck"))            # +x side neck -> CF -> -x side neck
    bn = back.place(back.seg("neck"))              # +x side neck -> CB -> -x side neck
    loop = np.r_[fn, bn[::-1][1:]]                 # around the neck, ends back at the +x side neck
    la = np.r_[0, np.cumsum(np.linalg.norm(np.diff(loop, axis=0), axis=1))]
    lf = la[len(fn) - 1] / la[-1]
    c_xy = loop[:, :2].mean(0)
    Lf, Lc = collar.meta["Lf"], collar.meta["Lc"]

    def f(V):
        x, y = V[:, 0], V[:, 1]
        # front part of the strip -> front neckline, back part -> back neckline (by fraction)
        g = np.where(x <= Lf, x / Lf * lf, lf + (x - Lf) / (Lc - Lf) * (1 - lf))
        A = np.c_[[np.interp(g * la[-1], la, loop[:, k]) for k in range(3)]].T
        rad = A[:, :2] - c_xy
        rad /= np.linalg.norm(rad, axis=1, keepdims=True) + 1e-9
        d = np.c_[-rad * 0.25, np.ones(len(V))]
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        return A + d * y[:, None] + np.c_[rad * 0.002, np.zeros(len(V))]
    collar.place = f


def _collar_finish(ob, k, color, name):
    """Collar faces get the rib material and double (folded) thickness; no hem stitch on the fold."""
    me = ob.data
    pid = np.array([d.value for d in me.attributes["panel"].data])
    rib = FB.make_fabric(f"{name}_collar_rib", "rib", color, features={"grain": True})
    me.materials.append(rib)
    mi = len(me.materials) - 1
    for poly in me.polygons:
        if np.mean(pid[list(poly.vertices)] == k) > 0.5:
            poly.material_index = mi
    vg = ob.vertex_groups.get("hem_band")
    if vg is not None:
        vg.add([int(i) for i in np.nonzero(pid == k)[0]], 1.0, "REPLACE")



# ------------------------------------------------------------------ woven shirt (7E)
def draft_shirt_collar(front, back, s, stand_h=0.028, leaf_h=0.046, point_ext=0.026, point_drop=0.012,
                       stand_curve=0.03):
    """Two-piece shirt collar: a stand sewn to the (split) neckline, centre front to centre front,
    and a leaf (fall) sewn to the top of the stand and folded down over it."""
    from .patterns import Panel
    fl, bl = PT.polylen(front.seg("neck_L")), PT.polylen(back.seg("neck_L"))
    br, fr = PT.polylen(back.seg("neck_R")), PT.polylen(front.seg("neck_R"))
    Lc = fl + bl + br + fr
    h1, h2 = stand_h * s, leaf_h * s
    xs = np.cumsum([0, fl, bl, br, fr])
    # curved stand: the top edge is shorter than the neckline edge (the neck narrows upward), so the
    # stand stands up against the neck. A rectangular stand opened into a cone and the whole collar
    # sat 2 cm off the neck like a cowl (outfit 7). Stand = annular sector, centre above the panel.
    Lt = Lc - stand_curve * s
    Rs = h1 * Lc / (Lc - Lt)
    c_s = np.array([Lc / 2, Rs])

    def sarc(t0, t1, r, n=12):
        a_ = (np.linspace(t0, t1, n) - Lc / 2) / Rs
        return np.c_[c_s[0] + r * np.sin(a_), c_s[1] - r * np.cos(a_)]
    rt = Rs - h1
    stand = Panel("stand", [("sF_L", sarc(xs[0], xs[1], Rs)), ("sB_L", sarc(xs[1], xs[2], Rs)),
                            ("sB_R", sarc(xs[2], xs[3], Rs)), ("sF_R", sarc(xs[3], xs[4], Rs)),
                            ("endB", np.array([sarc(Lc, Lc, Rs, 1)[0], sarc(Lc, Lc, rt, 1)[0]])),
                            ("stand_top", sarc(Lc, 0.0, rt, 40)),
                            ("endA", np.array([sarc(0.0, 0.0, rt, 1)[0], sarc(0.0, 0.0, Rs, 1)[0]]))])
    # leaf: bottom sewn to the stand top; outer edge spread 8 % so it rolls over the stand; points
    # folded down, the leaf's outer edge lies on a circle ~ (h2 - h1) larger in radius than the stand
    # top: it needs ~2pi*(h2-h1)*k more length or it stands out like a funnel (F018). Real collars get
    # it from the leaf's curved (convex) neck edge; here: a fan-shaped leaf.
    spread = 2 * math.pi * (h2 - h1 + 0.004) * 0.7
    ext = 0.008 * s                                     # collar points beyond the stand ends
    # annular sector: inner arc = stand length, outer arc = +spread; the ends are radial lines, so the
    # points hang straight instead of fanning out (a straight trapezoid ruffled at the points, F018)
    theta = spread / h2
    R = Lt / theta                                  # leaf neck edge = the (shorter) stand top
    a0 = math.pi / 2 + theta / 2
    arc = lambda r, n=40: np.c_[R + 0 * np.arange(n), np.zeros(n)]
    angs = np.linspace(a0, a0 - theta, 41)
    cx_, cy_ = Lt / 2, -R
    inner = np.c_[cx_ + R * np.cos(angs), cy_ + R * np.sin(angs)]
    outer = np.c_[cx_ + (R + h2) * np.cos(angs[::-1]), cy_ + (R + h2) * np.sin(angs[::-1])]
    # collar POINTS: the outer edge sweeps out beyond the stand ends toward each point (tangent +
    # a little longer radially), ramped over the last third of the arc. 8 mm ends read as a rounded
    # roll / funnel at full-body scale (outfit 7); a shirt collar point projects ~2.5-3 cm.
    pt_x, pt_r = point_ext * s, point_drop * s
    nO = len(outer)
    ramp = np.clip(1.0 - np.arange(nO) / (nO * 0.33), 0, 1) ** 1.5      # 1 at outer[0] (end B side)
    for w_, sign_ in ((ramp, 1.0), (ramp[::-1], -1.0)):
        a_ = np.arctan2(outer[:, 1] - cy_, outer[:, 0] - cx_)
        radial = np.c_[np.cos(a_), np.sin(a_)]
        tang = np.c_[np.sin(a_), -np.cos(a_)] * sign_            # along the arc, away from CB
        outer += (tang * pt_x + radial * pt_r) * w_[:, None]
    leaf = Panel("leaf", [("attach", inner),
                          ("lend_B", np.array([inner[-1], outer[0]])),
                          ("outer", outer),
                          ("lend_A", np.array([outer[-1], inner[0]]))])
    stand.meta = {"Lc": Lc, "h": h1, "Rs": Rs, "c": tuple(c_s)}
    leaf.meta = {"Lc": Lc, "h": h2, "spread": spread + 2 * point_ext * s, "R": R, "theta": theta, "a0": a0,
                 "c": (Lt / 2, -R)}
    return stand, leaf


def arrange_shirt_collar(B, stand, leaf, front, back):
    fL = front.place(front.seg("neck_L"))
    bL = back.place(back.seg("neck_L"))
    bR = back.place(back.seg("neck_R"))
    fR = front.place(front.seg("neck_R"))
    cfx = B.m["cx"]
    # chain CF -> -x side -> CB -> +x side -> CF, orienting each piece by continuity
    pieces = [fL, bL, bR, fR]
    chain = []
    cur = None
    for k, P in enumerate(pieces):
        if k == 0:
            P = P if abs(P[0, 0] - cfx) < abs(P[-1, 0] - cfx) else P[::-1]
        else:
            P = P if np.linalg.norm(P[0] - cur) < np.linalg.norm(P[-1] - cur) else P[::-1]
        chain.append(P if not chain else P[1:])
        cur = P[-1]
    loop = np.concatenate(chain)
    la = np.r_[0, np.cumsum(np.linalg.norm(np.diff(loop, axis=0), axis=1))]
    c_xy = loop[:, :2].mean(0)
    Lc = stand.meta["Lc"]

    def at(xf):
        A = np.c_[[np.interp(np.clip(xf, 0, 1) * la[-1], la, loop[:, k]) for k in range(3)]].T
        rad = A[:, :2] - c_xy
        rad /= np.linalg.norm(rad, axis=1, keepdims=True) + 1e-9
        d = np.c_[-rad * 0.12, np.ones(len(A))]
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        return A, rad, d

    def fs(V):
        # sector coordinates -> (position along the neckline, height up the stand)
        mt = stand.meta
        rel = V - np.array(mt["c"])
        a_ = np.arctan2(rel[:, 0], -rel[:, 1])
        hgt = np.clip(mt["Rs"] - np.linalg.norm(rel, axis=1), 0, None)
        xf = (a_ * mt["Rs"] + Lc / 2) / Lc
        A, rad, d = at(xf)
        return A + d * hgt[:, None] + np.c_[rad * 0.002, np.zeros(len(V))]

    def fl(V):
        # sector coordinates: angle -> position along the collar, radius -> distance from the stand
        mt = leaf.meta
        rel = V - np.array(mt["c"])
        ang = np.arctan2(rel[:, 1], rel[:, 0])
        rr = np.linalg.norm(rel, axis=1) - mt["R"]
        xf = (mt["a0"] - ang) / mt["theta"]
        V = np.c_[xf * Lc, np.clip(rr, 0, None)]
        A, rad, d = at(xf)
        top = A + d * stand.meta["h"] + np.c_[rad * 0.002, np.zeros(len(V))]
        # folded down over the outside of the stand, rolling out onto the shoulders
        down = -d + np.c_[rad * 0.3, np.zeros(len(V))]     # falls close over the stand (0.6 rolled it out)
        down /= np.linalg.norm(down, axis=1, keepdims=True)
        out = top + np.c_[rad * 0.0035, np.zeros(len(V))] + down * V[:, 1:2]
        # collar points (7E): the leaf runs past the stand ends at the CF. at() clamps xf to [0, 1],
        # so all of that point fabric started stacked on the CF end and sprang out during the sim as
        # a curled flap in front of the chin. Lay the overshoot down the chest instead, slightly back
        # toward its own side, where a pressed collar point lies.
        for end, sel in ((0.0, xf < 0), (1.0, xf > 1)):
            if not sel.any():
                continue
            o = (np.abs(xf[sel] - end) * Lc)[:, None]
            A0, r0, d0 = at(np.array([end]))
            A1, _, _ = at(np.array([abs(end - 0.03)]))
            into = (A1 - A0)[0]
            into[2] = 0
            into /= np.linalg.norm(into) + 1e-9
            dn = -d0[0] + np.r_[r0[0] * 0.3, 0.0]
            dn /= np.linalg.norm(dn)
            dirn = dn * 0.8 + into * 0.6       # 0.35: the two points met at the CF and one stood up
            dirn /= np.linalg.norm(dirn)
            base = A0[0] + d0[0] * stand.meta["h"] + np.r_[r0[0] * 0.0055, 0.0]
            out[sel] = base + dn * V[sel, 1:2] + dirn * o
        return out
    stand.place = fs
    leaf.place = fl


def _shirt_details(ob, B, panels, fabric, color, name, hem, s):
    """Placket patch at CF, back yoke seam, buttons on the simulated front."""
    from . import fabrics as FB
    me = ob.data
    gv = lambda n: np.array([d.value for d in me.attributes[n].data])
    pid, pu, pv = gv("panel"), gv("pu"), gv("pv")
    names = [p.name for p in panels]
    kf, kb = names.index("front"), names.index("back")
    ytop_f = float(pv[pid == kf].max())
    ytop_b = float(pv[pid == kb].max())
    parts = []
    # placket: 3.5 cm strip centred on CF (front only), double-layer patch, topstitched both edges
    inside = np.where(pid == kf, 0.0175 * s - np.abs(pu), -1.0)
    parts.append(CN.patch(ob, inside, 0.0007, PT.mech_of(fabric)[7] * 2, fabric, color, "placket",
                          stitch=(0.003, 0.0145 * s)))
    # back yoke: horizontal seam 9 cm below the back neck, felled
    yk = np.where(pid == kb, pv - (ytop_b - 0.09 * s), 1.0).astype(np.float32)
    a = me.attributes.get("yoke_sdf") or me.attributes.new("yoke_sdf", "FLOAT", "POINT")
    a.data.foreach_set("value", yk)
    seams = {at.name: "felled" for at in me.attributes if at.name.endswith("_sdf") and not at.name.startswith("_seam")}
    mat = FB.make_fabric(f"{name}_{fabric}_s", fabric, color, features={"grain": True, "seams": seams, "hem": hem})
    me.materials[0] = mat
    # buttons along CF (on the placket), first 6 cm below the collar seam, every ~9 cm
    X = np.array([v.co[:] for v in me.vertices])
    me.calc_normals_split() if hasattr(me, "calc_normals_split") else None
    N = np.array([v.normal[:] for v in me.vertices])
    front_idx = np.nonzero((pid == kf) & (np.abs(pu) < 0.006))[0]
    ys = np.arange(ytop_f - 0.075 * s, float(pv[pid == kf].min()) + 0.1 * s, -0.09 * s)
    bmat = _button_material()
    from . import finishing as FN
    from . import textiles as _TX
    base_c = tuple(color[:3]) if color else FB.FABRICS.get(
        _TX.TEXTILES.get(fabric, {}).get("shader", fabric), FB.FABRICS["twill"])["color"]
    thr = FN.thread_material(f"{name}_bh_thread", tuple(min(1.0, c * 1.08) for c in base_c))
    slit = FN._flat_material(f"{name}_bh_slit", tuple(c * 0.2 for c in base_c), 0.9)
    for i, y in enumerate(ys):
        j = front_idx[np.argmin(np.abs(pv[front_idx] - y))]
        parts.append(_button(f"{name}_button{i}", X[j], N[j], bmat, ob, lift=PT.mech_of(fabric)[7] * 3 + 0.0012))
        # 7E: vertical buttonhole on the placket, the button sitting over it (button 11 mm + 3 mm)
        parts.append(FN.buttonhole(f"{name}_buttonhole{i}", X[j], N[j], (0, 0, 1), thr, slit, ob,
                                   length=0.0145, width=0.003,
                                   # on top of the placket patch (lift 0.7 mm + 2 x fabric thickness)
                                   lift=PT.mech_of(fabric)[7] * 2.5 + 0.0011))
    parts.append(FN.neck_label(ob, pid, pu, pv, kb, s, PT.mech_of(fabric)[7], name))
    return [p for p in parts if p]



def _jacket_details(ob, B, panels, fabric, color, name, hem, s, p):
    """Leather jacket: lining on the inner shell (Solidify material offset), topstitched front and
    back yokes, centre-front zipper (tape, teeth, pull) laid on the simulated surface."""
    from . import fabrics as FB
    me = ob.data
    gv = lambda n: np.array([d.value for d in me.attributes[n].data])
    pid, pu, pv = gv("panel"), gv("pu"), gv("pv")
    names = [q.name for q in panels]
    kf, kb = names.index("front"), names.index("back")
    ytop_f, ytop_b = float(pv[pid == kf].max()), float(pv[pid == kb].max())
    for nm_, k_, y_ in (("fyoke_sdf", kf, ytop_f - 0.075 * s), ("yoke_sdf", kb, ytop_b - 0.1 * s)):
        a = me.attributes.get(nm_) or me.attributes.new(nm_, "FLOAT", "POINT")
        a.data.foreach_set("value", np.where(pid == k_, pv - y_, 1.0).astype(np.float32))
    seams = {at.name: "felled" for at in me.attributes if at.name.endswith("_sdf") and not at.name.startswith("_seam")}
    me.materials[0] = FB.make_fabric(f"{name}_{fabric}_j", fabric, color,
                                     features={"grain": True, "seams": seams, "hem": hem})
    # lining: the Solidify inner shell gets material index +1 (visible at hems, cuffs, collar, inside)
    lining = FB.make_fabric(f"{name}_lining", "satin_poly", p.get("lining_color", (0.06, 0.06, 0.07)),
                            features={"grain": True})
    me.materials.append(lining)
    sol = ob.modifiers.get("Thickness")
    if sol:
        sol.material_offset = len(me.materials) - 1
        sol.material_offset_rim = 0
        sol.thickness = max(sol.thickness, 0.0022)          # leather + lining + wadding
    parts = []
    # zipper along CF: tape patch + teeth strip + pull
    inside = np.where(pid == kf, 0.006 * s - np.abs(pu), -1.0)
    tape = FB.make_fabric(f"{name}_ziptape", "nylon_taffeta", (0.02, 0.02, 0.022), features={"grain": True})
    parts.append(CN.patch(ob, inside, 0.0009, 0.0008, "nylon_taffeta", (0.02, 0.02, 0.022), "ziptape", stitch=(0.0025,)))
    X = np.array([v.co[:] for v in me.vertices])
    N = np.array([v.normal[:] for v in me.vertices])
    idx = np.nonzero((pid == kf) & (np.abs(pu) < 0.004))[0]
    idx = idx[np.argsort(-pv[idx])]
    zmat = _metal_material("BH_ZipMetal", (0.55, 0.53, 0.5), 0.3)
    parts.append(_zip_teeth(f"{name}_zipteeth", X[idx], N[idx], zmat, ob, lift=0.0028))
    if len(idx):
        parts.append(_button(f"{name}_zippull", X[idx[2]], N[idx[2]], zmat, ob, r=0.004, t=0.0015, lift=0.004))
    return [q for q in parts if q]


def _metal_material(name, col, rough):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*col, 1)
    b.inputs["Metallic"].default_value = 1.0
    b.inputs["Roughness"].default_value = rough
    return m


def _zip_teeth(name, P, N, mat, parent, lift=0.0025, pitch=0.0042):
    """Interlocking zipper teeth (alternating left/right) every pitch metres along a CF polyline."""
    if len(P) < 2:
        return None
    seg = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    ts = np.arange(0.0, seg[-1], pitch)
    bm = bmesh.new()
    for i, t in enumerate(ts):
        p = np.array([np.interp(t, seg, P[:, k]) for k in range(3)])
        n = np.array([np.interp(t, seg, N[:, k]) for k in range(3)])
        n /= np.linalg.norm(n) + 1e-9
        tng = P[min(np.searchsorted(seg, t), len(P) - 1)] - P[max(np.searchsorted(seg, t) - 1, 0)]
        tng /= np.linalg.norm(tng) + 1e-9
        side = np.cross(n, tng)
        side /= np.linalg.norm(side) + 1e-9
        c = p + n * lift + side * (0.0012 if i % 2 else -0.0012)
        M = Matrix(((*side, 0), (*tng, 0), (*n, 0), (0, 0, 0, 1))).transposed()
        M.translation = Vector(c)
        bmesh.ops.create_cube(bm, size=1.0, matrix=M @ Matrix.Diagonal((0.0042, 0.0026, 0.0016, 1.0)))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    me.materials.append(mat)
    bev = ob.modifiers.new("Bevel", "BEVEL")
    bev.width = 0.0004
    ob.parent = parent
    ob.matrix_parent_inverse = parent.matrix_world.inverted()
    ob["bh_part"] = "zipper"
    return ob.name

def _button_material():
    m = bpy.data.materials.get("BH_ShirtButton") or bpy.data.materials.new("BH_ShirtButton")
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (0.82, 0.8, 0.74, 1)
    b.inputs["Roughness"].default_value = 0.35
    b.inputs["Subsurface Weight"].default_value = 0.2
    return m


def _button(name, p, n, mat, parent, r=0.0055, t=0.0022, lift=0.002):
    """4-hole shirt button: bevelled disc with a dished face and four through-holes."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=r, radius2=r, depth=t)
    holes = []
    for hx, hy in ((0.0012, 0.0012), (-0.0012, 0.0012), (0.0012, -0.0012), (-0.0012, -0.0012)):
        hb = bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.00045, radius2=0.00045, depth=t * 1.6,
                                   matrix=Matrix.Translation((hx, hy, 0)))
        holes.append(hb)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    # holes as boolean difference of the small cylinders: split islands
    me.materials.append(mat)
    nv = Vector(n).normalized()
    ob.matrix_world = Matrix.Translation(Vector(p) + nv * (lift + t / 2)) @ nv.to_track_quat("Z", "Y").to_matrix().to_4x4()
    bev = ob.modifiers.new("Bevel", "BEVEL")
    bev.width = 0.0005
    bev.segments = 2
    ob.parent = parent
    ob.matrix_parent_inverse = parent.matrix_world.inverted()
    ob["bh_part"] = "button"
    return ob.name


def make_top(kind, B, fit, fabric, color, name, p):
    fabric = fabric or {"tee": "jersey", "longsleeve": "jersey", "sweatshirt": "fleece", "hoodie": "fleece",
                        "shirt": "cotton_poplin", "jacket": "leather_lamb", "dress": "viscose_crepe"}[kind]
    sleeve = {"tee": "short", "longsleeve": "long", "sweatshirt": "long", "hoodie": "long", "shirt": "long",
              "jacket": "long", "dress": "short"}[kind]     # dress: sleeves drafted then dropped (sleeveless)
    dress = kind == "dress"
    if dress:
        dr = dict(p.get("draft") or {})
        dr.setdefault("sleeveless", True)
        dr.setdefault("strap_w", 0.012 * B.m["height"] / 1.65)
        dr.setdefault("chest_ease", 0.06)
        dr.setdefault("waist_shaping", 0.95)
        dr.setdefault("waist_ease", 0.05)
        # flare 0.6 + squared hem: clean A-line fall (dress s3). 0.8, or a finer mesh (h 0.009),
        # curled the hem inward into a balloon -- keep h 0.012 for dresses until the hem field is fixed
        dr.setdefault("flare", p.get("flare", 0.6))
        dr.setdefault("back_neck_drop", 0.09)
        dr.setdefault("neck_halfwidth", None)
        if dr["neck_halfwidth"] is None:
            dr.pop("neck_halfwidth")
        p = dict(p, draft=dr, neck=p.get("neck", "v"), length=p.get("length", "midi"))
    jacket = kind == "jacket"
    shirt = kind == "shirt" or jacket
    s_ = B.m["height"] / 1.65
    if shirt:
        # woven shirt block: more chest ease than knits, shirt neckline, curved shirt-tail hem
        dr = dict(p.get("draft") or {})
        dr.setdefault("chest_ease", {"fitted": 0.08, "regular": 0.11, "relaxed": 0.18, "oversized": 0.3}[fit]
                      + (0.04 if jacket and "_layer_ease" not in p else 0.0))   # jackets: over a shirt
        le = p.get("_layer_ease")
        if le:                         # push-mode layering: measured girth of what is worn underneath
            dr["chest_ease"] += le["bust"]
            dr.setdefault("waist_ease", {"fitted": 0.07, "regular": 0.12, "relaxed": 0.2, "oversized": 0.3}[fit])
            dr["waist_ease"] += le["waist"]
            dr["hem_ease_add"] = dr.get("hem_ease_add", 0.0) + le["hip"]
            # sleeve ease unchanged: +5 cm let the leather sleeve tube balloon and its underarm seam
            # never closed (F022); the shirt sleeve is lifted by _resolve_layers instead
        if not jacket:
            dr.setdefault("shirttail", (0.035 * s_, 0.035 * s_))
        dr.setdefault("sleeve_ease", 0.07)
        dr.setdefault("waist_shaping", {"fitted": 0.8, "regular": 0.55, "relaxed": 0.25, "oversized": 0.0}[fit])
        dr.setdefault("waist_ease", {"fitted": 0.07, "regular": 0.12, "relaxed": 0.2, "oversized": 0.3}[fit])
        p = dict(p, draft=dr, neck=p.get("neck", "shirt"), length=p.get("length", "hip" if jacket else "long"))
    if kind == "sweatshirt":
        dr = dict(p.get("draft") or {})
        dr.setdefault("front_neck_drop", 0.075)
        p = dict(p, draft=dr)
    length = p.get("length", "hip" if kind in ("tee", "longsleeve") else "long")
    hood = kind == "hoodie" and p.get("hood", True)
    panels, info = PT.draft_top(B, fit, length=length, sleeve=p.get("sleeve", sleeve), neck=p.get("neck", "crew"),
                                opts=p.get("draft"),
                                split_neck=hood or shirt)
    PT.arrange_top(B, panels, info, gap=p.get("gap", 0.03))
    if dress:
        seams = [s_ for s_ in PT.SEAMS_TOP if s_[0] in ("front", "back") and s_[2] in ("front", "back")]
    else:
        seams = list(PT.SEAMS_TOP) + _cap_seams(panels, None)
    attach = {}                       # sleeves are lofted onto the armholes (patterns.arrange_top)
    if hood:
        byn = {q.name: q for q in panels}
        hP, hN = draft_hood(B, byn["front"], byn["back"], B.m["height"] / 1.65)
        arrange_hood(B, hP, hN, byn["front"], byn["back"], down=p.get("hood_down", True),
                     lean=p.get("hood_lean", 0.0))
        panels += [hP, hN]
        seams += [("front", "neck_R", "hood_P", "neckF"), ("back", "neck_R", "hood_P", "neckB"),
                  ("front", "neck_L", "hood_N", "neckF"), ("back", "neck_L", "hood_N", "neckB"),
                  ("hood_P", "crown", "hood_N", "crown")]
        attach.update({"hood_P": 0.06, "hood_N": 0.06})
    # rib collars belong to knits; wovens/leather get a bound (faced) neckline instead
    sewn_collar = (not hood) and (not shirt) and p.get("collar", "sewn") == "sewn" and PT.mech_of(fabric)[8] == "knit"
    if shirt:
        byn = {q.name: q for q in panels}
        st_p, lf_p = draft_shirt_collar(byn["front"], byn["back"], s_, stand_h=0.036 if jacket else 0.028)
        arrange_shirt_collar(B, st_p, lf_p, byn["front"], byn["back"])
        panels += [st_p] if jacket else [st_p, lf_p]
        seams += [("front", "neck_L", "stand", "sF_L"), ("back", "neck_L", "stand", "sB_L"),
                  ("back", "neck_R", "stand", "sB_R"), ("front", "neck_R", "stand", "sF_R"),
                  ("stand", "endA", "stand", "endB")]
        if not jacket:
            seams += [("stand", "stand_top", "leaf", "attach")]
    if sewn_collar:
        byn = {q.name: q for q in panels}
        # sweatshirt: a lower crew (7.5 cm) and a narrower, tighter rib: 2.2 cm at 0.9 x neckline stood
        # up as a mock-neck on stiff fleece (bench b3)
        cw = {"tee": 0.018, "longsleeve": 0.016, "sweatshirt": 0.018}.get(kind, 0.018) * B.m["height"] / 1.65
        col_p = draft_collar(byn["front"], byn["back"], ratio=p.get("collar_ratio", 0.86 if fabric == "jersey" else
                                                                     0.84 if kind == "sweatshirt" else 0.9),
                             width=cw)
        arrange_collar(B, col_p, byn["front"], byn["back"])
        panels.append(col_p)
        seams += [("front", "neck", "collar", "neckF"), ("back", "neck", "collar", "neckB"),
                  ("collar", "endA", "collar", "endB")]
    ob, data = PT.build_garment(name, panels, seams, B, h=p.get("h", 0.012), seed=p.get("seed", 1), attach=attach)
    fams = {"side_sdf": (("side", "shoulder"), [0]),       # front(+) | back: side + shoulder seams
            "armscye_sdf": (("armhole",), [0, 1]),          # bodice(+) | sleeve: set-in seam
            "underarm_sdf": (("underarm",), None)}          # closes the sleeve tube
    _mark_seams(ob, data, fams)
    stiff_group = None
    if sewn_collar:
        k_col = len(panels) - 1
        vg = ob.vertex_groups.new(name="rib_tension")
        vg.add([int(i) for i in np.nonzero(data["pid"] == k_col)[0]], 1.0, "REPLACE")
        stiff_group = ("rib_tension", p.get("rib_tension_mult", 5.0))
    bend_group = None
    if shirt:
        names_ = [q.name for q in panels]
        ks = [names_.index(n_) for n_ in ("stand", "leaf") if n_ in names_]
        vg2 = ob.vertex_groups.new(name="interfacing")
        vg2.add([int(i) for i in np.nonzero(np.isin(data["pid"], ks))[0]], 1.0, "REPLACE")
        bend_group = ("interfacing", p.get("interfacing", 12.0))
    col = _proxy_collider(B, tops=True)
    mech = PT.mech_of(fabric)
    # hoodies: the hood must fold down onto the back; at the calibrated fleece stiffness (clamped to
    # 200) it stood as a cowl with its front edges as flaps on the shoulders. 40 lets it collapse;
    # the body tubes barely change with bending (E004). Documented deviation from the calibration.
    bend_ = p.get("bend", 40.0 if kind == "hoodie" and p.get("hood", True) else None)
    if bend_ is not None:               # spec override of the drape stiffness
        mech = mech[:4] + ((float(bend_) if "bend" in p else min(float(bend_), mech[4])),) + mech[5:]
    try:
        sim = PT.sew_simulate(ob, B, mech, frames=p.get("frames", 95), collider_obj=col,
                              mass_scale=p.get("mass_scale", 1.0), stiff_scale=p.get("stiff_scale", 1.0),
                              stiff_group=stiff_group, sew_frames=p.get("sew_frames", 55), bend_group=bend_group,
                              max_quality=p.get("max_quality", 45))
    finally:
        _drop_collider(col)
    hem = (0.018, "coverstitch") if fabric in ("jersey",) else (0.0, "none")
    bands = [] if (sewn_collar or shirt) else [("top", 0.018, 0.001, 0.0014, "rib", (0.0045, 0.0105))]
    if dress:
        hem = (0.006, "single")
        bands = [("top", 0.008, 0.0006, 0.0008, fabric, (0.003,)),
                 ("cuff_L", 0.008, 0.0006, 0.0008, fabric, (0.003,)),
                 ("cuff_R", 0.008, 0.0006, 0.0008, fabric, (0.003,))]
    if shirt:
        hem = (0.006, "single") if not jacket else (0.03, "single")
        cw_ = 0.06 * s_
        bands = [("cuff_L", cw_, 0.0012, PT.mech_of(fabric)[7] * 3, fabric, (0.004, cw_ - 0.004)),
                 ("cuff_R", cw_, 0.0012, PT.mech_of(fabric)[7] * 3, fabric, (0.004, cw_ - 0.004))]
    if kind in ("sweatshirt", "hoodie"):
        bands = [("bottom", 0.06, 0.0015, 0.0022, "rib", (0.004,)),
                 ("cuff_L", 0.055, 0.0013, 0.002, "rib", (0.004,)), ("cuff_R", 0.055, 0.0013, 0.002, "rib", (0.004,))]
        if not hood and not sewn_collar:
            bands.insert(0, ("top", 0.02, 0.0012, 0.002, "rib", (0.004,)))
    finfo, X, hd = _finish(ob, B, data, fabric, PT.SHADER_OF.get(fabric, fabric), color, name, fams, hem, bands, mech=mech)
    if sewn_collar:
        _collar_finish(ob, len(panels) - 1, color, name)
    if dress:
        pass
    if jacket:
        finfo["parts"] += _jacket_details(ob, B, panels, fabric, color, name, hem, s_, p)
    elif shirt:
        finfo["parts"] += _shirt_details(ob, B, panels, fabric, color, name, hem, s_)
    if kind == "hoodie" and p.get("pocket", True):
        finfo["parts"].append(_kangaroo_pocket(ob, B, fabric, color, name))
    if kind in ("tee", "longsleeve", "sweatshirt", "hoodie") and p.get("label", True):
        # 7E: woven neck label inside the centre back
        from . import finishing as FN
        me_ = ob.data
        gv_ = lambda k_: np.array([d.value for d in me_.attributes[k_].data])
        finfo["parts"].append(FN.neck_label(ob, gv_("panel").astype(int), gv_("pu"), gv_("pv"),
                                            [q.name for q in panels].index("back"), s_, mech[7], name))
    # 7E: drawcords of the garments already worn go under this top where it covers them
    from . import finishing as _FN
    finfo["cords_tucked"] = _FN.tuck_cords_under(ob, B.obj)
    import json as _json
    ob["bh_draft"] = _json.dumps({k: (float(v) if isinstance(v, (float, np.floating)) else v)
                                  for k, v in info.items() if isinstance(v, (int, float, str, np.floating))})
    ob["bh_spec"] = _json.dumps({"kind": kind, "fit": fit, "fabric": fabric, "length": length,
                                 "sleeve": p.get("sleeve", sleeve)})
    ob["bh_mech"] = _json.dumps([float(x) if isinstance(x, (int, float, np.floating)) else x for x in mech])
    res = {"object": ob.name, "kind": kind, "fit": fit, "fabric": fabric, "verts": len(ob.data.vertices),
           "sewing_edges": data["sew_edges"], **sim, **finfo,
           "draft": {k: round(v, 4) if isinstance(v, float) else v for k, v in info.items()}}
    res["_covered"] = _covered(B, ob, hd)
    return res
