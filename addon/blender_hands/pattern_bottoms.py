"""Trouser / shorts / jeans and skirt blocks for the pattern engine.

Trouser block (per leg, front + back panel): crease line at x=0; quarter-hip widths with front/back
balance (front narrower, back wider); crotch extensions ~1/16 (front) and ~1/9 (back) of hip girth;
back rise raised and angled for the seat; knee and hem widths from girths + ease. Jeans details
(scoop pockets, J-fly, yoke, patch pockets) are drawn in pattern space, exactly where a cutter
would mark them.
"""
import math

import numpy as np

from . import construction as CN
from . import patterns as PT
from .patterns import Panel, bezier, polylen

BOTTOM_EASE = {
    # hip, thigh, knee, hem(+ankle girth) ; skinny relies on stretch denim
    "skinny": (-0.01, 0.0, 0.0, 0.035),
    "slim": (0.03, 0.04, 0.05, 0.08),
    "straight": (0.05, 0.08, 0.10, 0.16),
    "relaxed": (0.08, 0.12, 0.14, 0.22),
    "wide": (0.10, 0.18, 0.30, 0.40),
    # negative ease: four-way stretch knit cut ~10 % smaller than the body; the fabric is stretched on
    # (tension, not a painted shell) and the strain field drives stretch-dependent shading (7D)
    "compression": (0.0, 0.0, 0.0, 0.0),        # drafted at body size; negative ease = shrink in sim
}


def _leg_outline(xs, ys, front, B, g, taper=0.0):
    """Return CCW segments for a left-leg panel (side seam toward +x).
    taper: the outseam leaves the hip and runs in toward the knee from the hip line instead of
    holding the full hip width down to the crotch line (that carried hip width into the upper
    thigh, where it hung as a bulge on straight-cut wool trousers: weft-compressed, trous s3)."""
    (x_cp, cf_x, side_x, cf_top, side_top, fk, hf, ext) = xs
    (y_k, y_c, y_hip, y_top) = ys
    hem = np.array([[-hf, 0.0], [hf, 0.0]])
    side_c = side_x - taper * max(0.0, side_x - fk)
    out_pts = PT.resample(np.array([[hf, 0], [fk, y_k], [side_c, y_c]]), 12)
    hip_curve = bezier((side_c, y_c), (side_c + (side_x - side_c) * 0.8 + 0.002, y_c + (y_hip - y_c) * 0.6),
                       (side_x, y_hip), (side_top, y_top), 14)
    outseam = np.r_[out_pts, hip_curve[1:]]
    waist = np.array([[side_top, y_top], [cf_top, y_top]])
    rise = np.array([[cf_top, y_top], [cf_x, y_c + ext * 1.4]])
    curve = bezier((cf_x, y_c + ext * 1.4), (cf_x, y_c + ext * 0.35), (cf_x - ext * 0.45, y_c), (x_cp, y_c), 14)
    crotch = np.r_[rise, curve[1:]]
    inseam = PT.resample(np.array([[x_cp, y_c], [-fk, y_k], [-hf, 0]]), 12)
    return [("hem", hem), ("outseam", outseam), ("waist", waist), ("crotch", crotch), ("inseam", inseam)]


def _mirror_panel(name, segs):
    out = []
    for n, p in reversed(segs):
        q = p[::-1].copy()
        q[:, 0] *= -1
        out.append((n, q))
    return Panel(name, out)


def draft_trousers(B, cut="skinny", length="full", rise=0.0, taper=None, hem_ease=None):
    m = B.m
    if taper is None:
        taper = {"straight": 0.3, "relaxed": 0.2}.get(cut, 0.0)
    g = PT._measures(B)
    s = g["s"]
    eh, et, ek, ea = BOTTOM_EASE[cut]
    top_z = m["waist"] - 0.035 * s + rise * s            # mid-rise sits below the natural waist
    Hg = B.girth(m["hip"])
    # the waistband runs tilted (back sits ~2 cm higher than front): measure the body along that line
    Wtop = 0.5 * (B.girth(top_z + 0.008 * s) + B.girth(top_z + 0.03 * s))
    w_ease = {"skinny": -0.005, "slim": 0.005, "straight": 0.012, "relaxed": 0.02, "wide": 0.02,
              "compression": 0.0}[cut]
    # "full" ends on the foot: m["ankle"] is the narrowest lower leg (well above the malleolus)
    hem_z = {"full": m["floor"] + 0.055 * s, "break": m["floor"] + 0.08 * s,
             "ankle": m["ankle"] - 0.035 * s, "crop": m["ankle"] + 0.06 * s,
             "knee": m["knee"] - 0.03, "shorts": m["crotch"] - 0.1 * s, "short": m["crotch"] - 0.05 * s}[length]
    if hem_z > m["knee"]:
        taper = 0.0                   # shorts: the hem opening is the thigh; nothing to taper toward
    y_c = m["crotch"] - hem_z + 0.004
    y_hip = y_c + (m["hip"] - m["crotch"])
    y_k = max(y_c - (m["crotch"] - m["knee"]), 0.02) if hem_z < m["knee"] else y_c * 0.5
    base_top = y_c + (top_z - m["crotch"])
    panels = []
    info = {"top_z": top_z, "hem_z": hem_z, "y_c": y_c}
    for side_name, front in (("front", True), ("back", False)):
        H4 = (Hg + eh) / 4 + (-0.01 if front else 0.01)
        ext = (Hg + eh) * (1 / 16 if front else 1 / 9.5)
        x_cp = -(ext + H4) / 2
        cf_x = x_cp + ext
        side_x = cf_x + H4
        W4 = (Wtop + w_ease) / 4 + (-0.005 if front else 0.005)
        y_top = base_top + (0.008 if front else 0.03) * s     # back rise climbs over the seat
        cf_top = cf_x + (0.008 if front else 0.028)            # back centre seam angled
        side_top = cf_top + W4
        Kg = g["knee"] + ek
        Ag = g["ankle"] + (ea if hem_ease is None else hem_ease)
        if hem_z > m["knee"]:                                  # shorts: leg opening from thigh
            # leg opening from the thigh girth *at the hem* + a share of the thigh ease (a wider
            # opening than the crotch-level width makes the inner hems meet under the crotch)
            Ag = B.girth(hem_z, "leg", 1) + et * 0.6 + 0.01
            Kg = Ag
        fk = Kg / 4 + (-0.005 if front else 0.005)
        hf = Ag / 4 + (-0.005 if front else 0.005)
        segs = _leg_outline((x_cp, cf_x, side_x, cf_top, side_top, fk, hf, ext), (y_k, y_c, y_hip, y_top), front, B, g,
                            taper=taper)
        L = Panel(f"{side_name}_L", segs)
        R = _mirror_panel(f"{side_name}_R", segs)
        L.meta = {"crotch_seg": dict(segs)["crotch"], "cf_x": cf_x, "side_x": side_x, "cf_top": cf_top, "side_top": side_top, "y_top": y_top,
                  "y_c": y_c, "y_hip": y_hip, "front": front, "side": 1}
        R.meta = dict(L.meta, side=-1)
        panels += [L, R]
    return panels, info


def arrange_trousers(B, panels, info, gap=0.006):
    """Each row of each panel is wrapped on a ring sized to the *combined* width of all panels at that
    height (front + back), so nothing starts compressed and the sewing gaps are only a few mm."""
    m = B.m
    hem_z = info["hem_z"]
    zc = m["crotch"]
    by = {p.name: p for p in panels}
    polys = {p.name: PT.outline(p) for p in panels}

    def leg_total(v, sd):
        t = 0.0
        for w in ("front", "back"):
            x0, x1 = PT.row_extent(polys[f"{w}_{'L' if sd > 0 else 'R'}"], v)
            t += x1 - x0
        return t

    def pelvis_arc(name, v):
        P = by[name]
        cl = centre_line(P.meta, v)
        x0, x1 = PT.row_extent(polys[name], v)
        x1 = x1 if P.meta["side"] > 0 else -x0          # left-leg coordinates
        return cl, max(x1 - cl, 1e-3)

    def centre_line(meta, v):
        # straight centre-front/back line (waist -> start of the crotch curve), continued downward;
        # cloth beyond it is the crotch extension, which folds *under* the body between the legs
        cs = meta["crotch_seg"]
        (x0, y0), (x1, y1) = cs[0], cs[1]
        return x0 + (x1 - x0) * (v - y0) / (y1 - y0)

    # ring stand-off per height, computed on a grid and smoothed (a per-row fit makes steps/ledges)
    vmax = max(p.meta["y_top"] for p in panels) + 0.01
    vg = np.arange(0.0, vmax + 0.005, 0.005)

    def smooth_max(a, r=4):
        b = np.array([a[max(0, i - r):i + r + 1].max() for i in range(len(a))])
        k = np.ones(2 * r + 1) / (2 * r + 1)
        return np.convolve(np.pad(b, r, mode="edge"), k, mode="valid")

    def needed(hull, total):
        perim = PT.polylen(np.r_[hull, hull[:1]])
        return max(gap, (total + 0.006 - perim) / (2 * math.pi))

    off_leg = {}
    for sd in (1, -1):
        o = []
        for v in vg:
            z = hem_z + v
            o.append(needed(B.slice_hull(min(z, zc - 0.01), "leg", sd), leg_total(min(v, panels[0].meta["y_c"] - 0.01), sd)))
        off_leg[sd] = smooth_max(np.array(o))
    o = []
    for v in vg:
        z = hem_z + v
        tot = 2 * (pelvis_arc("front_L", v)[1] + pelvis_arc("back_L", v)[1])
        o.append(needed(B.slice_hull(max(z, zc + 0.01)), tot))
    off_pel = smooth_max(np.array(o), r=6)

    for P in panels:
        meta = P.meta
        which = "front" if meta["front"] else "back"
        sd = meta["side"]

        def f(V, meta=meta, which=which, sd=sd, P=P):
            out = np.zeros((len(V), 3))
            zs = hem_z + V[:, 1]
            xs = V[:, 0] * sd                         # left-leg coordinates (side seam toward +)
            for zq in np.unique(np.round(zs, 3)):
                sel = np.round(zs, 3) == zq
                x = xs[sel]
                vq = zq - hem_z
                hull_l = B.slice_hull(min(zq, zc - 0.01), "leg", sd)
                Rl, sl = PT.ring_param(hull_l, float(np.interp(vq, vg, off_leg[sd])), start=which)
                pl = PT.ring_point(Rl, sl, x * sd)
                cl, _ = pelvis_arc(P.name, vq)
                arc = np.maximum(x - cl, 0.0)
                ext_e = np.maximum(cl - x, 0.0)
                hull_t = B.slice_hull(max(zq, zc + 0.01))
                Rt, st = PT.ring_param(hull_t, float(np.interp(vq, vg, off_pel)), start=which, centre_x=m["cx"])
                pt = PT.ring_point(Rt, st, arc * sd)
                inward = 1.0 if which == "front" else -1.0
                pt[:, 1] += inward * ext_e * 0.45
                # the extension wraps under the body: it may fall to just below the crotch, no further
                drop = np.minimum(ext_e * 0.85, max(zq - (zc - 0.015), 0.0))
                tb = np.clip((zq - (zc - 0.03)) / 0.06, 0, 1)
                tb = tb * tb * (3 - 2 * tb)
                p = pl * (1 - tb) + pt * tb
                out[sel, 0], out[sel, 1], out[sel, 2] = p[:, 0], p[:, 1], zq - drop * tb
            return out
        P.place = f


SEAMS_TROUSERS = [("front_L", "outseam", "back_L", "outseam"), ("front_L", "inseam", "back_L", "inseam"),
                  ("front_R", "outseam", "back_R", "outseam"), ("front_R", "inseam", "back_R", "inseam"),
                  ("front_L", "crotch", "front_R", "crotch"), ("back_L", "crotch", "back_R", "crotch")]


def _pattern_sdfs(ob, panels, details):
    """Construction lines drawn in pattern space (per panel, signed, metres)."""
    me = ob.data
    pu = np.array([d.value for d in me.attributes["pu"].data])
    pv = np.array([d.value for d in me.attributes["pv"].data])
    pid = np.array([d.value for d in me.attributes["panel"].data])
    names = [p.name for p in panels]
    out = {}
    BIG = 1.0
    for fam, fn in details.items():
        arr = np.full(len(pu), BIG)
        for k, p in enumerate(panels):
            sel = pid == k
            if not sel.any():
                continue
            v = fn(p, pu[sel], pv[sel])
            if v is not None:
                arr[sel] = v
        out[fam] = arr.astype(np.float32)
    return out


def jeans_details(s):
    """Pattern-space SDFs for five-pocket jeans (left-leg panel coordinates; mirrored via side)."""
    def lx(p, u):
        return u * p.meta["side"]

    def fpocket(p, u, v):
        if not p.meta["front"]:
            return None
        x = lx(p, u)
        cx_, cy = p.meta["side_top"] + 0.004, p.meta["y_top"]
        a, b = 0.075 * s, 0.07 * s
        e = np.sqrt(((x - cx_) / a) ** 2 + ((v - cy) / b) ** 2) - 1
        return np.where((x < cx_ + 0.01) & (v < cy + 0.01), e * min(a, b), 1.0)

    def fly(p, u, v):
        if not p.meta["front"] or p.meta["side"] < 0:
            return None
        x = lx(p, u)
        r = 0.032 * s
        x0 = p.meta["cf_top"] + r
        zb = p.meta["y_c"] + 0.075 * s
        j = np.where(v >= zb, x - x0, np.hypot(x - (x0 - r), v - zb) - r)
        return np.where((v > zb - r - 0.01) & (x < x0 + 0.02), j, 1.0)

    def yoke(p, u, v):
        if p.meta["front"]:
            return None
        x = lx(p, u)
        y_cb = p.meta["y_top"] - 0.075 * s
        y_side = p.meta["y_top"] - 0.04 * s
        t = np.clip((x - p.meta["cf_top"]) / max(p.meta["side_top"] - p.meta["cf_top"], 1e-3), 0, 1)
        return v - (y_cb + (y_side - y_cb) * t)

    def bpocket(p, u, v):
        if p.meta["front"]:
            return None
        x = lx(p, u)
        cx_ = 0.5 * (p.meta["cf_top"] + p.meta["side_top"]) + 0.005
        w, h = 0.125 * s, 0.14 * s
        top = p.meta["y_top"] - 0.085 * s
        dx = np.abs(x - cx_) - w / 2
        bot = (top - h + 0.02 * s * (1 - np.clip(np.abs(x - cx_) / (w / 2), 0, 1))) - v
        return np.maximum.reduce([dx, v - top, bot])
    return {"fpocket_sdf": fpocket, "fly_sdf": fly, "yoke_sdf": yoke, "pocket_sdf": bpocket}


def make_trousers(kind, B, fit, fabric, color, name, p):
    from . import pattern_drafts as PD
    cut = p.get("cut", {"jeans": "skinny", "trousers": "straight", "shorts": "relaxed",
                         "leggings": "compression", "bike_shorts": "compression"}[kind])
    # tailored trousers end with a slight break (barefoot 'full' puddled on the foot, trous s1)
    length = p.get("length", {"shorts": "shorts", "bike_shorts": "knee"}.get(
        kind, "break" if kind == "trousers" and fabric not in (None, "denim", "stretch_denim") else "full"))
    fabric = fabric or {"jeans": "stretch_denim", "trousers": "twill", "shorts": "denim",
                        "leggings": "athletic_compression", "bike_shorts": "athletic_compression"}[kind]
    stretchy = kind in ("leggings", "bike_shorts")
    # joggers (knit fleece / terry trousers): the leg narrows to a gathered rib ankle cuff -- an open
    # straight hem on fleece read as pyjama trousers (bench b4)
    jogger = kind == "trousers" and p.get("jogger", fabric in ("fleece", "french_terry", "fleece_brushed",
                                                                 "heavy_jersey", "cotton_jersey_heavy"))
    if jogger and "length" not in p:
        length = "ankle"            # cuff on the ankle bone ("crop" sat mid-shin, fin_jog s1)
    panels, info = draft_trousers(B, cut, length, rise=p.get("rise", 0.045 if stretchy else 0.0),
                                  taper=p.get("thigh_taper", 0.35 if jogger else None),
                                  hem_ease=p.get("hem_ease", 0.045 if jogger else None))
    arrange_trousers(B, panels, info, gap=p.get("gap", 0.006))
    ob, data = PT.build_garment(name, panels, SEAMS_TROUSERS, B, h=p.get("h", 0.01), seed=p.get("seed", 2))
    fams = {"outseam_sdf": (("outseam",), [0, 1]), "inseam_sdf": (("inseam",), [0, 1]),
            "centre_sdf": (("crotch",), [0, 2])}
    PD._mark_seams(ob, data, fams)
    col = PD._proxy_collider(B, tops=False, crotch=True)
    mech = PT.mech_of(fabric, tight=cut in ("skinny", "compression"))
    # pressed crease only on wovens for tailoring (not denim, not knits: fleece sweatpants have none)
    crease = p.get("crease", kind == "trousers" and not stretchy and fabric in (
        "twill", "chino_twill", "wool_suiting", "wool", "linen", "poplin", "cotton_poplin", "polyester"))
    bend_group = None
    if crease:
        # pressed crease = a stiff strip on the grain line: keeps the built (straight) line, so the
        # leg falls straight instead of twisting the crease into an S (trous s2)
        mask, pu = _crease_mask(ob, B, panels)
        vg = ob.vertex_groups.new(name="crease")
        w = np.exp(-(pu / 0.014) ** 2) * mask
        for i in np.nonzero(w > 0.02)[0]:
            vg.add([int(i)], float(w[i]), "REPLACE")
        bend_group = ("crease", p.get("crease_stiff", 15.0))
    try:
        sim = PT.sew_simulate(ob, B, mech, frames=p.get("frames", 140 if stretchy else 115), collider_obj=col,
                              shrink=(p.get("negative_ease", 0.09), 50, 95) if stretchy else None,
                              bend_group=bend_group)
    finally:
        PD._drop_collider(col)
    shader = PT.SHADER_OF.get(fabric, fabric)
    if kind in ("leggings", "bike_shorts"):
        from . import garment_qc as QC
        QC.store_strain(ob)               # stretch field for stretch-dependent shading
    s = B.m["height"] / 1.65
    extra = {}
    if fabric in ("denim", "stretch_denim") and p.get("jeans_details", True):
        sd = _pattern_sdfs(ob, panels, jeans_details(s))
        for k, arr in sd.items():
            a = ob.data.attributes.new(k, "FLOAT", "POINT")
            a.data.foreach_set("value", arr)
        extra = {"waistband": 0.0}
    if fabric in ("denim", "stretch_denim", "denim_rigid", "denim_stretch") and p.get("wear", True):
        _denim_wear(ob, panels, info, s)
    if crease:
        _press_crease(ob, B, panels, p.get("crease_height", 0.0022))
        extra = dict(extra, crease=True)
    hem = (0.013, "single") if shader == "denim" else (0.02, "blind")
    wbw = 0.038 * s
    bands = [("top", wbw, 0.0012, mech[7] * 2.4, shader, (0.003, wbw - 0.003))]
    if stretchy:
        # wide folded waistband (double layer + elastic), coverstitched hems, flatlock seams
        hem = (0.015, "coverstitch")
        wbw = 0.06 * s
        bands = [("top", wbw, 0.0008, mech[7] * 3.0, fabric, (0.004,))]
    if jogger:
        cw_ = 0.055 * s
        bands += [("cuff_L", cw_, 0.0012, mech[7] * 2.4, "rib", (0.004,)),
                  ("cuff_R", cw_, 0.0012, mech[7] * 2.4, "rib", (0.004,))]
        hem = (0.004, "single")
    finfo, X, hd = PD._finish(ob, B, data, fabric, shader, color, name, fams, hem, bands, extra_feats=extra, mech=mech)
    import json as _json
    # the exact drape mechanics (tight cuts use real mass + low bending): pose_test must reuse them
    ob["bh_mech"] = _json.dumps([float(x) if isinstance(x, (int, float, np.floating)) else x for x in mech])
    ob["bh_spec"] = _json.dumps({"kind": kind, "cut": cut, "fabric": fabric})
    # topstitched construction lines from pattern space
    mat = ob.data.materials[0]
    if fabric in ("denim", "stretch_denim"):
        from . import fabrics as FB
        feats = {"grain": True, "hem": hem,
                 "seams": {"outseam_sdf": "overlock", "inseam_sdf": "felled", "centre_sdf": "felled",
                           "fpocket_sdf": "topstitch", "fly_sdf": "topstitch", "yoke_sdf": "felled",
                           "pocket_sdf": "topstitch"}}
        ob.data.materials.clear()
        ob.data.materials.append(FB.make_fabric(f"{name}_{fabric}_v", shader, color, features=feats))
        if p.get("hardware", True):
            # belt loops, button, rivets via the construction module (grain coords from the mesh)
            Xm = np.array([v.co[:] for v in ob.data.vertices])
            lab, armf = CN.regions(Xm, B.m)
            gu, gv, gc, gth = CN.grain_coords(Xm, B.m, lab, armf)
            finfo["parts"] += CN.jeans_hardware(ob, B.m, gu, gv, gth, wbw, ob.data.materials[0], name,
                                                band_top=0.0012 + mech[7] * 2.4 + 0.0004)
            from . import finishing as FN                 # 7E: bartacks at the stress points
            finfo["parts"] += FN.jeans_bartacks(ob, panels, s, name)
    if jogger and p.get("drawcord", True):
        from . import finishing as FN                     # 7E: eyelets + drawcord on the waistband
        ztop_ = float(np.max([v.co.z for v in ob.data.vertices]))
        finfo["parts"] += FN.waist_drawcord(ob, B.m, ztop_, wbw, 0.0012 + mech[7] * 3.0, name, s)
    res = {"object": ob.name, "kind": kind, "cut": cut, "fabric": fabric, "verts": len(ob.data.vertices),
           "sewing_edges": data["sew_edges"], **sim, **finfo}
    res["_covered"] = PD._covered(B, ob, hd)
    return res


def _press_crease(ob, B, panels, height):
    """Pressed crease on tailored trousers: the grain line (pattern x = 0, attribute pu) of the
    front panel from waist to hem and of the back panel below the seat is lifted into a narrow
    ridge (geometry, so it catches light in silhouette) and recorded as bh_crease_mask for the
    shader's sharp line. A cloth solver cannot hold a pressed fold, so it is applied after the drape."""
    me = ob.data
    mask, pu = _crease_mask(ob, B, panels)
    X = np.array([v.co[:] for v in me.vertices])
    N = np.array([v.normal[:] for v in me.vertices])
    prof = np.exp(-(pu / 0.006) ** 2) * mask
    X = X + N * (height * prof)[:, None]
    me.vertices.foreach_set("co", X.astype(np.float32).ravel())
    a = me.attributes.get("bh_crease_mask") or me.attributes.new("bh_crease_mask", "FLOAT", "POINT")
    a.data.foreach_set("value", mask.astype(np.float32))
    me.update()


def _denim_wear(ob, panels, info, s=1.0):
    """Wear maps for jeans (7C: a uniform indigo read as new raw denim at every distance). In pattern
    space (pv = height above the hem, pu = across the panel, 0 on the grain line) so the marks sit
    where real jeans wear, whatever the drape:
      bh_wear     fade: front thigh (strongest just above the knee), knee, seat
      bh_whisker  short horizontal streaks across the top of the front thigh, below the fly, where
                  the hip crease folds when sitting ("whiskers")"""
    me = ob.data
    n = len(me.vertices)
    g = lambda k: np.array([d.value for d in me.attributes[k].data]) if k in me.attributes else np.zeros(n)
    pu, pv, pid = g("pu"), g("pv"), g("panel").astype(int)
    names = [pn.name for pn in panels]
    front = np.array([0 <= i < len(names) and names[i].startswith("front") for i in pid])
    back = np.array([0 <= i < len(names) and names[i].startswith("back") for i in pid])
    y_c = info["y_c"]
    y_k = max(y_c - 0.30 * s, 0.05)
    thigh = np.exp(-(pu / (0.055 * s)) ** 2) * np.clip((pv - (y_k - 0.04 * s)) / (0.06 * s), 0, 1) \
        * np.clip((y_c - 0.02 * s - pv) / (0.12 * s), 0, 1)
    knee = np.exp(-(pu / (0.05 * s)) ** 2) * np.exp(-((pv - y_k) / (0.05 * s)) ** 2)
    seat = np.exp(-(pu / (0.07 * s)) ** 2) * np.exp(-((pv - (y_c + 0.07 * s)) / (0.06 * s)) ** 2)
    wear = np.where(front, np.maximum(thigh * 0.8, knee * 0.6), 0.0) + np.where(back, seat * 0.7, 0.0)
    # whiskers are drawn per pixel in the shader (fabrics.py): 2 mm streaks cannot be stored per
    # vertex on a ~1 cm mesh (first try rendered as blotches). Here only linear pattern coordinates,
    # which interpolate exactly: bh_wx across the thigh (+ toward the outseam, per panel, because the
    # mirrored panels' pu runs the other way), bh_wz height above the crotch line; bh_whisker = zone.
    ins = g("inseam_sdf")
    wx = np.zeros(n)
    for k_p in sorted(set(pid[front].tolist())):
        sel = pid == k_p
        near_in = sel & (np.abs(ins) < 0.012)
        sgn = -1.0 if (near_in.any() and pu[near_in].mean() < 0) else 1.0
        wx = np.where(sel, pu * sgn / s, wx)
    wz = (pv - y_c) / s
    wh = np.where(front, np.clip(1 - np.abs(wz + 0.05) / 0.08, 0, 1), 0.0)
    for k_, arr in (("bh_wx", wx), ("bh_wz", wz)):
        a_ = me.attributes.get(k_) or me.attributes.new(k_, "FLOAT", "POINT")
        a_.data.foreach_set("value", arr.astype(np.float32))
    for k_, arr in (("bh_wear", wear), ("bh_whisker", wh)):
        a = me.attributes.get(k_) or me.attributes.new(k_, "FLOAT", "POINT")
        a.data.foreach_set("value", np.clip(arr, 0, 1).astype(np.float32))


def _crease_mask(ob, B, panels):
    """Where a crease is pressed (whole front leg, back leg below the seat; fades above the hem)
    and the pattern x (pu) of every vertex; the crease is the grain line pu == 0."""
    me = ob.data
    n = len(me.vertices)
    pu = np.zeros(n)
    me.attributes["pu"].data.foreach_get("value", pu)
    pid = np.zeros(n, np.int32)
    me.attributes["panel"].data.foreach_get("value", pid)
    names = [pn.name for pn in panels]
    X = np.array([v.co[:] for v in me.vertices])
    me.calc_loop_triangles()
    N = np.array([v.normal[:] for v in me.vertices])
    M = np.array(ob.matrix_world)
    Z = (X @ M[:3, :3].T + M[:3, 3])[:, 2]
    is_front = np.array([names[i].startswith("front") if 0 <= i < len(names) else False for i in pid])
    is_back = np.array([names[i].startswith("back") if 0 <= i < len(names) else False for i in pid])
    m = B.m
    # fade in from the fly/seat and out just above the hem fold
    mask = np.where(is_front, np.clip((m["crotch"] + 0.06 - Z) / 0.08 + 1.0, 0, 1), 0.0)
    mask = np.where(is_back, np.clip((m["crotch"] - 0.04 - Z) / 0.08, 0, 1), mask)
    mask *= np.clip((Z - (m["floor"] + 0.06)) / 0.05, 0, 1)
    return mask, pu


# ------------------------------------------------------------------ skirt
def make_skirt(B, fit, fabric, color, name, p):
    from . import pattern_drafts as PD
    m = B.m
    s = m["height"] / 1.65
    fabric = fabric or "viscose"
    top_z = m["waist"] - 0.01
    length = {"mini": 0.36, "knee": 0.52, "midi": 0.68, "maxi": 0.88}[p.get("length", "midi")] * s
    hem_z = top_z - length
    Wg = B.girth(top_z) + 0.015
    Hg = B.girth(m["hip"]) + 0.05
    flare = {"pencil": 0.0, "aline": 0.22, "full": 0.55}[p.get("shape", "aline")]
    y_top = length
    y_hip = length - (top_z - m["hip"])
    panels = []
    for nm, adj in (("front", -0.005), ("back", 0.005)):
        ww = Wg / 4 + adj
        hh = Hg / 4 + adj
        he = hh + flare * (y_hip)                    # flare below the hip line
        waist = bezier((ww, y_top), (ww * 0.6, y_top + 0.004), (ww * 0.3, y_top + 0.006), (0, y_top + 0.006), 12)
        hipc = bezier((he, 0), (hh + flare * y_hip * 0.4, y_hip * 0.55), (hh, y_hip), (ww, y_top), 18)
        hem = np.array([[0, -0.0 - flare * 0.03], [he, 0]])
        half = [("hem_C", bezier((0, -flare * 0.05), (he * 0.5, -flare * 0.045), (he * 0.85, -flare * 0.02), (he, 0), 16)),
                ("side", hipc), ("waist_C", waist)]
        panels.append(Panel(nm, PT.mirror_half(half)))
    hem_z_eff = hem_z
    polys = [PT.outline(p) for p in panels]

    def total(v):
        t = 0.0
        for pl in polys:
            x0, x1 = PT.row_extent(pl, v)
            t += x1 - x0
        return t
    # stand-off per height on a grid, smoothed; below the hips the skirt hangs free, so the
    # ring is the hip ring (never the legs) widened only as much as the flare needs
    vmin = min(pl[:, 1].min() for pl in polys)
    vg = np.arange(vmin, y_top + 0.006, 0.005)
    offs = []
    for v in vg:
        z = hem_z + v
        hull = B.slice_hull(max(z, m["hip"]))
        per = PT.polylen(np.r_[hull, hull[:1]])
        offs.append(max(0.006, (total(v) + 0.006 - per) / (2 * math.pi)))
    offs = np.array(offs)
    offs = np.array([offs[max(0, i - 4):i + 5].max() for i in range(len(offs))])
    offs = np.convolve(np.pad(offs, 4, mode="edge"), np.ones(9) / 9, mode="valid")

    def mk(which):
        def f(V):
            out = np.zeros((len(V), 3))
            zs = hem_z_eff + V[:, 1]
            for zq in np.unique(np.round(zs, 3)):
                sel = np.round(zs, 3) == zq
                hull = B.slice_hull(max(min(zq, top_z), m["hip"]))
                R, st = PT.ring_param(hull, float(np.interp(zq - hem_z, vg, offs)), start=which,
                                      centre_x=m["cx"])
                pt = PT.ring_point(R, st, V[sel, 0])
                out[sel, 0], out[sel, 1], out[sel, 2] = pt[:, 0], pt[:, 1], zq
            return out
        return f
    panels[0].place = mk("front")
    panels[1].place = mk("back")
    seams = [("front", "side_R", "back", "side_R"), ("front", "side_L", "back", "side_L")]
    ob, data = PT.build_garment(name, panels, seams, B, h=p.get("h", 0.011), seed=p.get("seed", 3))
    fams = {"side_sdf": (("side",), [0])}
    PD._mark_seams(ob, data, fams)
    col = PD._proxy_collider(B, tops=False, crotch=True)
    mech = PT.mech_of(fabric)
    try:
        sim = PT.sew_simulate(ob, B, mech, frames=p.get("frames", 110), collider_obj=col)
    finally:
        PD._drop_collider(col)
    shader = PT.SHADER_OF.get(fabric, fabric)
    wbw = 0.03 * s
    bands = [("top", wbw, 0.001, mech[7] * 3, shader, (0.003,))]
    finfo, X, hd = PD._finish(ob, B, data, fabric, shader, color, name, fams, (0.012, "blind"), bands, mech=mech)
    res = {"object": ob.name, "kind": "skirt", "fabric": fabric, "verts": len(ob.data.vertices), **sim, **finfo}
    res["_covered"] = PD._covered(B, ob, hd)
    return res
