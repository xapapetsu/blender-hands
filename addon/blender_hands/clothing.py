"""Clothing that is constructed, not painted on.

  body_measure      automatic landmarks of an A-pose body (crotch, waist, hip, bust, underbust,
                    neck, shoulders, armpits, arm axes, knees, ankles, feet)
  garment           build a garment from a library type (fitted path A or draped path B)
  garment_check     penetration, hem smoothness, thickness, ease

Path A (fitted / compression): body region -> level-set cut along smooth field isolines (clean
hems) -> offset along normals -> hem roll + Solidify thickness -> Subdivision.
Path B (draped): looser shell (ease) -> Cloth simulation over the body collider with pinned
support lines -> folds from physics -> Solidify + Subdivision.
See knowledge/clothing_study.md.
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .ops import _obj, command
from . import construction as CN

FIT = {  # ease offsets (metres, along normals) by fit class
    "compression": 0.0008, "fitted": 0.0025, "regular": 0.012, "relaxed": 0.02, "oversized": 0.032,
}


# ---------------------------------------------------------------- body measurements
def _world_verts(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    P = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", P)
    P = P.reshape(-1, 3)
    M = np.array(ev.matrix_world)
    P = P @ M[:3, :3].T + M[:3, 3]
    ev.to_mesh_clear()
    return P


def measure_body(P):
    z0, z1 = P[:, 2].min(), P[:, 2].max()
    H = z1 - z0
    cx = float(np.median(P[:, 0]))
    m = {"height": float(H), "floor": float(z0), "top": float(z1), "cx": cx}
    # crotch: lowest body point on the mid-sagittal plane above 30% height
    mid = P[(np.abs(P[:, 0] - cx) < 0.012) & (P[:, 2] > z0 + 0.3 * H)]
    m["crotch"] = float(mid[:, 2].min())

    def slice_(z, dz=0.006):
        return P[np.abs(P[:, 2] - z) < dz]

    # armpit: highest z (below the shoulders) where there's a lateral gap between torso and arm
    armpit = None
    for z in np.arange(z0 + 0.8 * H, m["crotch"], -0.004):
        s = slice_(z)
        xs = np.sort(s[s[:, 0] > cx, 0])
        if len(xs) > 10 and np.max(np.diff(xs)) > 0.012:
            armpit = z
            break
    m["armpit"] = float(armpit if armpit is not None else z0 + 0.72 * H)

    def torso_halfwidth(z):
        s = slice_(z)
        xs = np.sort(np.abs(s[:, 0] - cx))
        if len(xs) < 5:
            return 0.0
        gaps = np.diff(xs)
        cut = np.nonzero(gaps > 0.012)[0]
        return float(xs[cut[0]] if len(cut) else xs[-1])

    zs = np.arange(m["crotch"] + 0.02, m["armpit"] - 0.02, 0.005)
    widths = np.array([torso_halfwidth(z) for z in zs])
    # waist: narrowest torso slice in the middle band; hip: widest below the waist
    span = m["armpit"] - m["crotch"]
    band = (zs > m["crotch"] + 0.38 * span) & (zs < m["crotch"] + 0.62 * span)       # natural waist
    m["waist"] = float(zs[band][np.argmin(widths[band])])
    hb = (zs > m["crotch"] + 0.08 * span) & (zs < m["waist"] - 0.04 * span)          # hip: above the thigh split
    m["hip"] = float(zs[hb][np.argmax(widths[hb])]) if hb.any() else m["crotch"] + 0.18 * span
    # bust: largest forward protrusion relative to the slice centre, in the band just below the armpit
    # (absolute most-forward point picks the belly/ribcage on slight or leaning bodies)
    best, bz = -1, None
    for zb in np.arange(m["armpit"] - 0.10 * H / 1.65, m["armpit"] + 0.02, 0.004):
        s = P[(np.abs(P[:, 2] - zb) < 0.003) & (np.abs(P[:, 0] - cx) < 0.09)]
        if len(s) < 10:
            continue
        prot = s[:, 1].max() - s[:, 1].min()          # chest depth (robust to forward/back lean)
        if prot > best:
            best, bz = prot, zb
    m["bust"] = float(bz if bz is not None else m["armpit"] - 0.03)
    m["front_y_bust"] = float(best)
    m["underbust"] = float(m["bust"] - 0.06 * H / 1.65)
    # neck: narrowest slice between armpit and the chin region
    zsn = np.arange(m["armpit"] + 0.04, z1 - 0.20 * H / 1.65, 0.004)
    wn = [np.ptp(slice_(z)[:, 0]) if len(slice_(z)) > 3 else 9 for z in zsn]
    m["neck"] = float(zsn[int(np.argmin(wn))]) if len(zsn) else m["armpit"] + 0.15
    m["shoulder"] = float(m["armpit"] + 0.075 * H / 1.65)
    # legs / ankles / knees
    legs = P[P[:, 2] < m["crotch"]]
    zsa = np.arange(z0 + 0.04 * H, z0 + 0.14 * H, 0.004)
    wa = [np.ptp(legs[(np.abs(legs[:, 2] - z) < 0.004) & (legs[:, 0] > cx), 1]) if ((np.abs(legs[:, 2] - z) < 0.004) & (legs[:, 0] > cx)).sum() > 3 else 9 for z in zsa]
    m["ankle"] = float(zsa[int(np.argmin(wa))])
    m["knee"] = float(m["ankle"] + 0.55 * (m["crotch"] - m["ankle"]))
    m["torso_half_w"] = {"waist": torso_halfwidth(m["waist"]), "hip": torso_halfwidth(m["hip"]),
                         "bust": torso_halfwidth(m["bust"])}
    # arms: lateral-of-torso vertices, then a centreline from binned centroids (handles bent elbows
    # and A/T poses); t = arc length along the centreline
    arms = {}
    tw_ap = torso_halfwidth(m["armpit"] - 0.03)
    for side in (1, -1):
        sh = np.array([cx + side * (tw_ap + 0.03), 0.0, m["armpit"] + 0.035])
        sidev = P[(np.sign(P[:, 0] - cx) == side) & (P[:, 2] > m["crotch"] - 0.25) & (P[:, 2] < m["armpit"] + 0.07)]
        sh[1] = float(np.median(sidev[np.abs(sidev[:, 2] - sh[2]) < 0.02, 1])) if len(sidev) else 0.0
        zs_u = np.round(sidev[:, 2] / 0.006)
        tw_map = {u: torso_halfwidth(u * 0.006) for u in np.unique(zs_u)}
        tw_v = np.array([tw_map[u] for u in zs_u])
        lat = np.abs(sidev[:, 0] - cx)
        a = sidev[np.where(sidev[:, 2] < m["armpit"] - 0.01, lat > tw_v + 0.004, lat > abs(sh[0] - cx) - 0.01)]
        if len(a) < 50:
            continue
        r = np.linalg.norm(a - sh, axis=1)
        pts, rads = [sh.copy()], [0.06]
        for r0 in np.arange(0.02, r.max(), 0.025):
            sel = a[(r >= r0) & (r < r0 + 0.025)]
            if len(sel) < 6:
                continue
            cpt = sel.mean(0)
            if np.linalg.norm(cpt - pts[-1]) > 0.07:   # jumped to another limb: the arm ended
                break
            pts.append(cpt)
            rads.append(float(np.percentile(np.linalg.norm(sel - cpt, axis=1), 90)))
        pts = np.array(pts)
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        arc = np.concatenate([[0], np.cumsum(seg)])
        L = float(arc[-1])
        # wrist: thinnest centreline radius in the outer part of the arm
        idx = [i for i in range(len(pts)) if 0.55 * L <= arc[i] <= 0.92 * L]
        wrist = float(arc[min(idx, key=lambda i: rads[i])]) if idx else 0.8 * L
        d = (pts[-1] - sh) / max(np.linalg.norm(pts[-1] - sh), 1e-6)
        arms["L" if side > 0 else "R"] = {"shoulder": sh.tolist(), "dir": d.tolist(), "length": L, "wrist_t": wrist,
                                         "elbow_t": float(wrist * 0.52), "centerline": pts.tolist(),
                                         "radius": rads, "arc": arc.tolist()}
    m["arms"] = arms
    return m


def arm_param(P, m):
    """Per vertex: (is_arm, t = arc length along the arm centreline in metres)."""
    cx = m["cx"]
    is_arm = np.zeros(len(P), bool)
    tpar = np.full(len(P), -1.0)
    for key, a in m["arms"].items():
        side = 1 if key == "L" else -1
        C = np.array(a["centerline"])
        R = np.array(a["radius"])
        arc = np.array(a["arc"])
        idx = np.nonzero(np.sign(P[:, 0] - cx) == side)[0]
        Q = P[idx]
        best_d = np.full(len(Q), 9.0)
        best_t = np.zeros(len(Q))
        best_r = np.zeros(len(Q))
        for i in range(len(C) - 1):
            p0, p1 = C[i], C[i + 1]
            v = p1 - p0
            ll = max(v @ v, 1e-9)
            s = np.clip(((Q - p0) @ v) / ll, 0, 1)
            proj = p0 + np.outer(s, v)
            dd = np.linalg.norm(Q - proj, axis=1)
            better = dd < best_d
            best_d[better] = dd[better]
            best_t[better] = arc[i] + s[better] * (arc[i + 1] - arc[i])
            best_r[better] = R[i] + s[better] * (R[i + 1] - R[i])
        # beyond the shoulder start the arm joins the torso: require being lateral of the shoulder point too
        lateral = (Q[:, 0] - cx) * side > abs(a["shoulder"][0] - cx) - 0.015
        sel = (best_d < np.maximum(best_r * 1.5, 0.03)) & ((best_t > 0.03) | lateral)
        is_arm[idx[sel]] = True
        tpar[idx[sel]] = best_t[sel]
    return is_arm, tpar


@command()
def body_measure(object):
    with _NoMask(_obj(object)):
        m = measure_body(_world_verts(_obj(object)))
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()}


# ---------------------------------------------------------------- level-set cutting
def level_set_cut(bm, f_by_index):
    """Keep the part where f >= 0, cutting faces exactly along the f = 0 isoline (smooth hems)."""
    f = {v: float(f_by_index[v.index]) for v in bm.verts}
    new = set()
    for e in list(bm.edges):
        a, b = e.verts
        fa, fb = f[a], f[b]
        if (fa < 0) != (fb < 0) and abs(fa - fb) > 1e-12:
            t = fa / (fa - fb)
            ne, nv = bmesh.utils.edge_split(e, a, t)
            f[nv] = 0.0
            new.add(nv)
    for face in list(bm.faces):
        zs = [v for v in face.verts if v in new]
        if len(zs) == 2 and not bm.edges.get(zs):
            try:
                bmesh.ops.connect_verts(bm, verts=zs)
            except Exception:  # noqa: BLE001
                pass
    kill = [fc for fc in bm.faces if any(f.get(v, 0.0) < -1e-9 for v in fc.verts)]
    bmesh.ops.delete(bm, geom=kill, context="FACES")
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context="VERTS")
    return bm


def _smoothmin(a, b, k=0.01):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0, 1)
    return b * (1 - h) + a * h - k * h * (1 - h)


# ---------------------------------------------------------------- garment library (fields)
def garment_field(kind, P, N, m, p):
    """Scalar field per vertex; the garment is where field >= 0. Hems follow the isolines.
    All lengths in metres; heights relative to the measured landmarks."""
    cx = m["cx"]
    x = P[:, 0] - cx
    y, z = P[:, 1], P[:, 2]
    H = m["height"] / 1.65
    is_arm, t_arm = arm_param(P, m)
    # front/back from the torso cross-section centre at each height (global median y is skewed by
    # A-pose arms and feet): +1 front surface, -1 back surface
    zb = np.round(z / 0.01).astype(int)
    core = (~is_arm) & (np.abs(x) < 0.2)
    yc = np.zeros_like(y)
    for b in np.unique(zb):
        sel = zb == b
        cs = sel & core
        ys = y[cs] if cs.sum() > 8 else y[sel]
        yc[sel] = 0.5 * (ys.min() + ys.max())     # mid-depth: vertex density (nipples, navel) skews a median
    front = np.clip(-(y - yc) / 0.04, -1, 1)
    BIG = 1.0

    def below(zc):
        return zc - z

    def above(zc):
        return z - zc

    def neckline(depth_front, depth_back, width):
        base = m["neck"] - 0.01 * H
        drop = np.where(front > 0, depth_front * front, depth_back * (-front))
        shape = np.clip(1 - (x / width) ** 2, 0, 1)
        return (base - drop * shape) - z

    def sleeve(t_cut):
        return np.where(is_arm, t_cut - t_arm, BIG)

    def no_arms():
        return np.where(is_arm, -BIG, BIG)

    def leg_line(rise, front_scoop=0.0):
        hw = max(m["torso_half_w"]["hip"], 0.1)
        return z - (m["crotch"] + rise * np.clip(np.abs(x) / hw, 0, 1) ** 1.6 * H + front_scoop)

    if kind in ("tshirt", "tee_fitted"):
        f = _smoothmin(neckline(p.get("neck_front", 0.07) * H, p.get("neck_back", 0.02) * H, p.get("neck_width", 0.075) * H),
                       above(m["crotch"] + p.get("hem", 0.36) * (m["waist"] - m["crotch"])))
        f = np.minimum(f, sleeve(p.get("sleeve", 0.16) * H))
    elif kind == "longsleeve":
        f = _smoothmin(neckline(0.05 * H, 0.015 * H, 0.07 * H), above(m["hip"] - 0.03 * H))
        f = np.minimum(f, np.where(is_arm, np.array([m["arms"][k]["wrist_t"] for k in m["arms"]]).mean() - 0.01 - t_arm, BIG))
    elif kind == "tank":
        f = _smoothmin(neckline(0.11 * H, 0.06 * H, 0.06 * H), above(m["hip"] - 0.02 * H))
        f = np.minimum(f, no_arms())
        armhole = []
        for a in m["arms"].values():
            armhole.append(np.linalg.norm(P - np.array(a["shoulder"]) - np.array([0, 0, -0.01]), axis=1) - 0.085 * H)
        f = np.minimum(f, np.minimum.reduce(armhole) if armhole else BIG)
    elif kind in ("leggings", "tights", "jeans_skinny", "pants_fitted"):
        top = m["waist"] + p.get("rise", 0.0) * H
        cuff = m["ankle"] + p.get("hem_above_ankle", 0.012) * H
        f = np.minimum(below(top), above(cuff))
        f = np.minimum(f, no_arms())
    elif kind in ("shorts", "swim_shorts"):
        ins = p.get("inseam", 0.10 if kind == "shorts" else 0.07)
        f = np.minimum(below(m["waist"] - (0.02 * H if kind == "swim_shorts" else 0.0)), above(m["crotch"] - ins * H))
        f = np.minimum(f, no_arms())
    elif kind == "swimsuit":
        f = _smoothmin(neckline(p.get("neck_front", 0.15) * H, p.get("neck_back", 0.2) * H, 0.075 * H), leg_line(p.get("leg_rise", 0.10)), 0.008)
        f = np.minimum(f, no_arms())
        armhole = [np.linalg.norm(P - np.array(a["shoulder"]) - np.array([0, 0, -0.005]), axis=1) - 0.095 * H for a in m["arms"].values()]
        f = np.minimum(f, np.minimum.reduce(armhole))
    elif kind in ("briefs", "bikini_bottom"):
        f = _smoothmin(below(m["hip"] + p.get("waist_above_hip", 0.035) * H), leg_line(p.get("leg_rise", 0.085)), 0.006)
        f = np.minimum(f, no_arms())
    elif kind in ("sports_bra", "bikini_top", "bra", "swim_top"):
        top_front = m["bust"] + p.get("top_above_bust", 0.045) * H
        top_back = m["underbust"] + 0.03 * H
        topz = np.where(front > 0, top_back + (top_front - top_back) * front, top_back)
        f = np.minimum(below(topz), above(m["underbust"] - p.get("band", 0.035) * H))
        f = np.minimum(f, no_arms())
        if kind in ("sports_bra", "swim_top"):   # racer straps: keep a band over each shoulder
            straps = []
            for a in m["arms"].values():
                sh = np.array(a["shoulder"])
                c = np.array([cx + (sh[0] - cx) * 0.55, sh[1], sh[2] + 0.02])
                straps.append(0.022 * H - np.abs(x - (c[0] - cx)) - np.clip(z - m["bust"], 0, None) * 0.0)
            strap = np.maximum.reduce(straps)
            strap = np.where((z > m["underbust"]) & (z < m["neck"] - 0.005), strap, -BIG)
            f = np.maximum(f, np.minimum(strap, no_arms()))
    elif kind == "socks":
        f = np.minimum(below(m["ankle"] + p.get("height", 0.07) * H), no_arms())
    elif kind == "bodysuit":
        f = _smoothmin(neckline(0.03 * H, 0.01 * H, 0.06 * H), leg_line(p.get("leg_rise", 0.06)), 0.006)
        f = np.minimum(f, np.where(is_arm, np.array([m["arms"][k]["wrist_t"] for k in m["arms"]]).mean() - 0.012 - t_arm, BIG))
    else:
        raise ValueError(f"unknown garment kind '{kind}'")
    return f


KIND_DEFAULTS = {
    "tshirt": {"fit": "regular", "thickness": 0.0008, "fabric": "jersey", "path": "drape", "pin": "shoulders"},
    "tee_fitted": {"fit": "fitted", "thickness": 0.0008, "fabric": "jersey", "path": "fitted"},
    "longsleeve": {"fit": "fitted", "thickness": 0.0008, "fabric": "jersey", "path": "fitted"},
    "tank": {"fit": "fitted", "thickness": 0.0010, "fabric": "rib", "path": "fitted"},
    "leggings": {"fit": "compression", "thickness": 0.0006, "fabric": "spandex", "path": "fitted", "features": {"waistband": 0.055}},
    "tights": {"fit": "compression", "thickness": 0.0003, "fabric": "sheer", "path": "fitted"},
    "jeans_skinny": {"fit": "fitted", "thickness": 0.0011, "fabric": "denim", "path": "fitted", "features": {"waistband": 0.038, "fly": True, "back_pockets": True, "front_pockets": True}},
    "pants_fitted": {"fit": "fitted", "thickness": 0.0009, "fabric": "twill", "path": "fitted", "features": {"waistband": 0.038, "fly": True, "back_pockets": True, "front_pockets": True}},
    "shorts": {"fit": "fitted", "thickness": 0.0011, "fabric": "denim", "path": "fitted", "features": {"waistband": 0.038, "fly": True, "back_pockets": True, "front_pockets": True}},
    "swimsuit": {"fit": "compression", "thickness": 0.0007, "fabric": "swim", "path": "fitted"},
    # two-piece swim (sporty, full coverage): swim shorts = elastic waistband, coverstitched legs, no
    # denim hardware (the denim "shorts" kind carried a button, loops and pockets into swimwear, 7D)
    "swim_shorts": {"fit": "compression", "thickness": 0.0007, "fabric": "swim", "path": "fitted",
                    "features": {"waistband": 0.03}},
    "swim_top": {"fit": "compression", "thickness": 0.0009, "fabric": "swim", "path": "fitted"},
    "briefs": {"fit": "compression", "thickness": 0.0006, "fabric": "cotton_knit", "path": "fitted"},
    "bikini_bottom": {"fit": "compression", "thickness": 0.0007, "fabric": "swim", "path": "fitted"},
    "bikini_top": {"fit": "compression", "thickness": 0.0009, "fabric": "swim", "path": "fitted"},
    "sports_bra": {"fit": "compression", "thickness": 0.0012, "fabric": "spandex", "path": "fitted"},
    "bra": {"fit": "compression", "thickness": 0.0015, "fabric": "satin", "path": "fitted"},
    "socks": {"fit": "compression", "thickness": 0.0012, "fabric": "cotton_knit", "path": "fitted"},
    "bodysuit": {"fit": "compression", "thickness": 0.0008, "fabric": "spandex", "path": "fitted"},
}


def _feature_sdfs(bm, m, feats):
    """Signed distance fields (metres) for construction lines, stored per vertex so the shader can
    groove/topstitch them: linear interpolation of a *signed* field keeps an exact zero crossing."""
    X = np.array([v.co[:] for v in bm.verts])
    Nv = np.array([v.normal[:] for v in bm.verts])
    x, y, z = X[:, 0] - m["cx"], X[:, 1], X[:, 2]
    s = m["height"] / 1.65
    BIG = 1.0
    out = {}
    ztop = z.max()
    wb = feats.get("waistband", 0.0)
    zb_seam = ztop - (wb or 0.0)
    # per-height (and per-leg) mid-depth -> centre seams / out-in seams at y == yc
    yc = np.zeros_like(y)
    key = np.round(z / 0.01).astype(int) * 3 + np.where(z < m["crotch"], np.sign(x).astype(int), 0)
    for k in np.unique(key):
        sel = key == k
        yc[sel] = 0.5 * (y[sel].min() + y[sel].max())
    front = Nv[:, 1] < -0.15
    back = Nv[:, 1] > 0.15
    if feats.get("side_seams", True):
        legs = z < m["crotch"] + 0.02
        out["side_sdf"] = np.where(legs, y - yc, BIG)
    centre = np.where((z < zb_seam) & (z > m["crotch"] - 0.02) & (np.abs(x) < 0.06), x, BIG)
    if feats.get("fly"):
        r = 0.034 * s
        zb = m["crotch"] + 0.075 * s
        j = np.where(z >= zb, x - r, np.hypot(x, z - zb) - r)
        j = np.where(front & (x > -0.005) & (z < zb_seam - 0.004) & (z > zb - r - 0.01), j, BIG)
        out["fly_sdf"] = j
    if feats.get("back_pockets"):
        w, h = 0.125 * s, 0.14 * s
        pz_top = zb_seam - 0.045 * s
        best = np.full(len(X), BIG)
        for sx in (-1, 1):
            px = sx * 0.075 * s
            dx = np.abs(x - px) - w / 2
            top = z - pz_top
            bot = (pz_top - h + 0.02 * s * (1 - np.clip(np.abs(x - px) / (w / 2), 0, 1))) - z
            sdf = np.maximum.reduce([dx, top, bot])
            best = np.where(np.abs(sdf) < np.abs(best), sdf, best)
        out["pocket_sdf"] = np.where(back & (z > pz_top - h - 0.04), best, BIG)
        # yoke: V seam across the back below the waistband
        yoke = z - (zb_seam - 0.03 * s - 0.35 * np.abs(x) * 0.0 - 0.045 * s * (1 - np.clip(np.abs(x) / 0.12, 0, 1)))
        out["yoke_sdf"] = np.where(back & (np.abs(x) < 0.2), yoke, BIG)
    out["centre_sdf"] = centre
    return out


def _boundary_loops(bm):
    left = {v for v in bm.verts if v.is_boundary}
    loops = []
    while left:
        v0 = left.pop()
        loop, stack = [v0], [v0]
        while stack:
            v = stack.pop()
            for e in v.link_edges:
                if e.is_boundary:
                    o = e.other_vert(v)
                    if o in left:
                        left.discard(o)
                        loop.append(o)
                        stack.append(o)
        loops.append(loop)
    return loops


def _hem_distance(bm, max_d=0.05, seeds=None):
    """Approximate geodesic distance from the garment boundary (Dijkstra along edges)."""
    import heapq
    seeds = set(seeds) if seeds is not None else {v for v in bm.verts if v.is_boundary}
    dist = {v: (0.0 if v in seeds else 9.9) for v in bm.verts}
    heap = [(0.0, i, v) for i, v in enumerate(bm.verts) if v in seeds]
    heapq.heapify(heap)
    cnt = len(heap)
    while heap:
        d, _, v = heapq.heappop(heap)
        if d > dist[v] or d > max_d:
            continue
        for e in v.link_edges:
            o = e.other_vert(v)
            nd = d + e.calc_length()
            if nd < dist[o]:
                dist[o] = nd
                cnt += 1
                heapq.heappush(heap, (nd, cnt, o))
    return dist


MASK_GROUP = "BH_covered"


class _NoMask:
    """Body masks (hidden-under-clothes) must be gone while measuring, fitting and simulating.
    Toggling show_viewport is not enough: cloth collision still read the masked mesh, so the mask
    is removed and re-created on exit."""
    def __init__(self, obj):
        self.obj = obj

    def __enter__(self):
        md = self.obj.modifiers.get("BH_CoveredMask")
        self.had = md is not None
        if md is not None:
            self.obj.modifiers.remove(md)
        bpy.context.view_layer.update()

    def __exit__(self, *a):
        if self.had and self.obj.modifiers.get("BH_CoveredMask") is None:
            md = self.obj.modifiers.new("BH_CoveredMask", "MASK")
            md.vertex_group = MASK_GROUP
            md.invert_vertex_group = True
        bpy.context.view_layer.update()


def _mask_covered(body_obj, covered_idx):
    """Production practice: body polygons fully under opaque clothing are hidden (no poke-through,
    no wasted shading). Accumulates over garments; a Mask modifier (inverted) does the hiding."""
    if len(covered_idx) == 0:
        return 0
    vg = body_obj.vertex_groups.get(MASK_GROUP) or body_obj.vertex_groups.new(name=MASK_GROUP)
    vg.add([int(i) for i in covered_idx], 1.0, "ADD")
    md = body_obj.modifiers.get("BH_CoveredMask")
    if md is None:
        md = body_obj.modifiers.new("BH_CoveredMask", "MASK")
        md.vertex_group = MASK_GROUP
        md.invert_vertex_group = True
    return len(covered_idx)


@command(mutates=True)
def garment(body, kind, name=None, fit=None, thickness=None, fabric=None, color=None, path=None, params=None,
            sim_frames=40, subdivide=1, mask_body=True):
    """Build a garment on `body` (see _garment). The body under opaque fabric is hidden with a Mask
    modifier (`mask_body`), as production characters do."""
    body_obj = _obj(body)
    with _NoMask(body_obj):
        res = _garment(body, kind, name, fit, thickness, fabric, color, path, params, sim_frames, subdivide)
    if mask_body and res.get("_covered") is not None and (fabric or KIND_DEFAULTS.get(kind, {}).get("fabric")) not in ("sheer", "lace"):
        res["masked_body_verts"] = _mask_covered(body_obj, res["_covered"])
    res.pop("_covered", None)
    return res


def _garment(body, kind, name=None, fit=None, thickness=None, fabric=None, color=None, path=None, params=None,
            sim_frames=40, subdivide=1):
    """Build a garment on `body`. kind: tshirt, tee_fitted, longsleeve, tank, leggings, tights, jeans_skinny,
    pants_fitted, shorts, swimsuit, briefs, bikini_top, bikini_bottom, sports_bra, bra, socks, bodysuit.
    path: fitted | drape (cloth simulation). fabric: see fabrics.FABRICS."""
    from . import fabrics
    body_obj = _obj(body)
    d = dict(KIND_DEFAULTS.get(kind, {}))
    fit = fit or d.get("fit", "fitted")
    thickness = thickness if thickness is not None else d.get("thickness", 0.001)
    fabric = fabric or d.get("fabric", "jersey")
    path = path or d.get("path", "fitted")
    p = params or {}
    name = name or kind.capitalize()
    P = _world_verts(body_obj)
    m = measure_body(P)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body_obj.evaluated_get(dg)
    me_eval = ev.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(me_eval)
    ev.to_mesh_clear()
    bm.transform(body_obj.matrix_world)
    bm.verts.ensure_lookup_table()
    bm.normal_update()
    Nn = np.array([v.normal[:] for v in bm.verts])
    f = garment_field(kind, P, Nn, m, p)
    covered = np.nonzero(f > p.get("mask_margin", 0.015))[0]
    # nudge near-zero samples off the isoline so the cut never creates sliver edges (t ~ 0 or 1),
    # then weld anything that still collapsed: slivers explode under Solidify/Subsurf
    f = np.where(np.abs(f) < 4e-4, np.where(f < 0, -4e-4, 4e-4), f)
    level_set_cut(bm, f)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0012)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=0.0008)
    bm.normal_update()
    # keep the largest connected piece (drop crumbs from the cut)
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
    min_keep = max(200, len(comps[0]) * 0.08) if comps else 0
    drop = [v for c in comps if len(c) < min_keep for v in c]
    if drop:
        bmesh.ops.delete(bm, geom=drop, context="VERTS")
    # offset (ease); compression garments hug, looser ones stand off
    off = FIT.get(fit, 0.003) + p.get("extra_ease", 0.0)
    flare = {"regular": 0.012, "relaxed": 0.02, "oversized": 0.03}.get(fit, 0.0)
    if flare and m.get("arms"):
        Q = np.array([v.co[:] for v in bm.verts])
        ia, ta = arm_param(Q, m)
        tmax = max(float(ta[ia].max()) if ia.any() else 0.0, 1e-3)
        extra = np.where(ia, flare * np.clip(ta / tmax, 0, 1) ** 0.7, 0.0)
    else:
        extra = np.zeros(len(bm.verts))
    for v, ex in zip(bm.verts, extra):
        v.co += v.normal * (off + ex)
    # fabric bridges concavities (between breasts, navel, small of the back, crotch): anything
    # looser than compression is relaxed (Laplacian) while being kept outside the body + ease
    bridge = {"compression": 0, "fitted": 8, "regular": 90, "relaxed": 130, "oversized": 170}.get(fit, 20)
    # tops worn over the bust (bras, swimwear, bodysuits) are moulded/compressive: they smooth the
    # bust into one form and never show anatomy through the fabric; compression bottoms bridge the crotch
    if kind in ("sports_bra", "bra", "bikini_top", "swim_top", "swimsuit", "bodysuit", "tank", "tee_fitted", "longsleeve"):
        bridge = max(bridge, 45)
    elif fit == "compression":
        bridge = max(bridge, 10)
    bridge = int(p.get("bridge_iters", bridge))
    if bridge:
        moulded = kind in CN.TOPS      # tops are worn over a bra: smooth bust, no anatomy through fabric
        crotch = kind in ("swimsuit", "bodysuit", "leggings", "tights", "briefs", "bikini_bottom",
                          "jeans_skinny", "pants_fitted", "shorts", "swim_shorts")
        proxy = None
        if moulded or crotch:
            proxy = dict(m, _field=f, _crotch=crotch, _bust=moulded)
        _bridge_concavities(bm, body_obj, off, bridge, extra, smooth_body=proxy)
    # loose tops hang straight from the bust / shoulder blades instead of wrapping the waist
    hang = {"regular": 0.75, "relaxed": 0.9, "oversized": 1.0}.get(fit, 0.0)
    if hang and kind in CN.TOPS:
        CN.hang_envelope(bm, m, float(p.get("hang", hang)))
    # relax the hem loop along itself (Laplacian on boundary neighbours only), re-project onto the
    # offset surface so the hem stays on the body: removes stair-steps without shrinking the opening
    bvh0 = BVHTree.FromBMesh(bm)
    bnd = [v for v in bm.verts if v.is_boundary]
    for _ in range(12):
        new = {}
        for v in bnd:
            nb = [e.other_vert(v) for e in v.link_edges if e.is_boundary]
            if len(nb) == 2:
                new[v] = v.co * 0.5 + (nb[0].co + nb[1].co) * 0.25
        for v, co in new.items():
            loc, _, _, _ = bvh0.find_nearest(co)
            v.co = loc if loc is not None else co
    # detail resolution: folds, seams and true displacement need ~7 mm base edges (body torso ~15 mm)
    if p.get("subdivide_base", True):
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
        bm.normal_update()
    bm.verts.ensure_lookup_table()
    bm.verts.index_update()
    hd = _hem_distance(bm)
    # body mask by *surface* distance from the hem (the field isn't metric on sloped areas like the
    # trapezius): hide a body vertex only if the garment over it is >= 2 cm from any hem
    from scipy.spatial import cKDTree
    _GV = np.array([v.co[:] for v in bm.verts])
    _GH = np.array([hd[v] for v in bm.verts])
    if len(covered):
        _d, _j = cKDTree(_GV).query(P[covered])
        covered = covered[(_GH[_j] >= 0.02) & (_d < 0.03)]
    loops = _boundary_loops(bm)
    top_loop = max(loops, key=lambda lp: sum(v.co.z for v in lp) / len(lp)) if loops else []
    wd = _hem_distance(bm, max_d=0.08, seeds=top_loop)
    # ---- construction: regions, grain, seams ------------------------------------------------
    feats0 = dict(d.get("features", {}))
    feats0.update(p.get("features", {}))
    lab, armf = CN.regions(_GV, m)
    gu, gv, gc, gth = CN.grain_coords(_GV, m, lab, armf)
    CN.write_grain_uv(bm, gu, gv, gc)
    drop = p.get("drop_shoulder", 0.05 if fit == "oversized" else (0.025 if fit == "relaxed" else 0.0))
    sdfs = CN.seam_fields(_GV, m, kind, lab, armf, gth, gu, gv, feats0, drop_shoulder=drop)
    hd_arr = np.array([hd[v] for v in bm.verts])
    hem_w, hem_style = CN.HEMS.get(kind, (0.012, "coverstitch"))
    hem_w = p.get("hem_width", hem_w)
    bvh_body = CN.body_bvh(body_obj)
    min_clear = {"compression": 0.0004, "fitted": 0.0012}.get(fit, 0.002)
    if kind in CN.TOPS:
        min_clear = None          # tops rest on a smoothed bust (bra underneath); the skin is masked
    fold_info = {}
    if path != "drape" and p.get("folds", True):
        fold_info = CN.folds(bm, m, kind, fit, fabric, bvh_body, lab, armf,
                             CN.hem_band_weight(hd_arr, hem_w), min_clear, theta=gth, grain=(gu, gv))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    hem = me.attributes.new("hem_dist", "FLOAT", "POINT")
    hem.data.foreach_set("value", hd_arr.astype(np.float32))
    wda = me.attributes.new("waist_dist", "FLOAT", "POINT")
    wda.data.foreach_set("value", np.array([wd[v] for v in bm.verts], np.float32))
    for k, arr in sdfs.items():
        at = me.attributes.new(k, "FLOAT", "POINT")
        at.data.foreach_set("value", arr.astype(np.float32))
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob["bh_garment"] = body_obj.name          # layering: later garments are resolved against this one
    ob["bh_kind"] = kind
    me.shade_smooth()
    info = dict(fold_info)
    if path == "drape":
        info.update(_drape(ob, body_obj, m, kind, fabric,
                           dict(p, _fit=fit, _proxy=dict(m, _field=f) if (kind in CN.TOPS and p.get("proxy", True)) else None), sim_frames))
        # the sim lets a loose top cling to the waist; re-establish the fall line from the bust over
        # whatever is worn underneath (no shelf at the waistband), then add folds on top of it
        info["layer_pushed_pre"] = _resolve_layers(ob, body_obj)
        if hang and kind in CN.TOPS:
            bmh = bmesh.new()
            bmh.from_mesh(me)
            info["hang_moved"] = CN.hang_envelope(bmh, m, float(p.get("hang", hang)))
            bmh.to_mesh(me)
            bmh.free()
        if p.get("folds", True):
            bmd = bmesh.new()
            bmd.from_mesh(me)
            info.update(CN.folds(bmd, m, kind, fit, fabric, bvh_body, lab, armf,
                                 CN.hem_band_weight(hd_arr, hem_w), min_clear, theta=gth, grain=(gu, gv)))
            bmd.to_mesh(me)
            bmd.free()
    info["layer_pushed"] = _resolve_layers(ob, body_obj)
    # curvature attribute (cavity darkening, denim abrasion, spandex stretch whitening)
    bmc = bmesh.new()
    bmc.from_mesh(me)
    cvx = CN.convexity(bmc)
    bmc.free()
    ca = me.attributes.new("convex", "FLOAT", "POINT")
    ca.data.foreach_set("value", cvx.astype(np.float32))
    # thickness: turned hems are double fabric; Solidify scales by the hem weight
    hw_arr = CN.hem_band_weight(hd_arr, hem_w)
    vg = ob.vertex_groups.new(name="hem_band")
    for i, w in enumerate(hw_arr):
        vg.add([i], 0.5 + 0.5 * float(w), "REPLACE")
    sol = ob.modifiers.new("Thickness", "SOLIDIFY")
    sol.thickness = thickness * 2.0
    sol.vertex_group = "hem_band"
    sol.thickness_vertex_group = 0.5
    sol.offset = 1.0 if path == "fitted" else 0.0      # grow outward: never into the skin
    sol.use_rim = True
    sol.use_even_offset = False         # even offset spikes on thin wedges at cut corners
    sol.use_quality_normals = True
    if subdivide:
        sub = ob.modifiers.new("Smooth", "SUBSURF")
        sub.levels = 1
        sub.render_levels = subdivide          # base is already subdivided once (~7 mm); keeps renders in memory
    # material: grain-aligned fabric with this garment's seams and hem construction
    style = CN.SEAM_STYLE.get(fabric, "plain")
    seams = {}
    for k in sdfs:
        if k in ("fly_sdf", "pocket_sdf", "yoke_sdf", "fpocket_sdf"):
            seams[k] = "topstitch"
        elif k == "outseam_sdf" and style == "felled":
            seams[k] = "overlock"            # jeans outseam: closed seam, no topstitch
        elif kind == "swimsuit" and k == "side_sdf":
            continue
        else:
            seams[k] = style
    feats = dict(feats0)
    feats.update({"grain": True, "seams": seams, "hem": (hem_w, hem_style)})
    mat = fabrics.make_fabric(f"{name}_{fabric}", fabric, color, features=feats)
    me.materials.append(mat)
    # sewn-on parts
    parts = []
    stretch = fabric in ("spandex", "swim")
    if p.get("collar", kind in ("tshirt", "tee_fitted", "longsleeve")):
        if stretch:
            # activewear: narrow self-fabric binding, twin-needle coverstitch (a 1.8 cm rib collar on
            # a compression top read as a casual tee; no binding read as painted on, 7D)
            parts.append(CN.band(ob, "top", p.get("collar_width", 0.010), 0.0007, 0.0011, fabric, color, "binding",
                                 stitch=(0.0025, 0.0075)))
        else:
            parts.append(CN.band(ob, "top", p.get("collar_width", 0.018), 0.001, 0.0014, "rib", color, "collar",
                                 stitch=(0.0045, 0.0105)))
    if stretch and kind in ("tee_fitted", "longsleeve") and p.get("cuff_binding", True):
        for w_ in ("cuff_L", "cuff_R"):
            parts.append(CN.band(ob, w_, 0.012, 0.0007, 0.0011, fabric, color, f"binding_{w_}",
                                 stitch=(0.003, 0.009)))
    wbw = feats0.get("waistband")
    if wbw:
        wfab = "spandex" if fabric in ("spandex", "swim") else fabric
        parts.append(CN.band(ob, "top", wbw, 0.0012, thickness * (2.4 if fabric == "denim" else 2.0), wfab, color,
                             "waistband", stitch=(0.003, wbw - 0.003) if fabric == "denim" else (0.004,)))
    if kind in ("sports_bra", "swim_top"):
        parts.append(CN.band(ob, "bottom", p.get("underband", 0.03 if kind == "sports_bra" else 0.018), 0.001, 0.0022, "spandex", color, "underband",
                             stitch=(0.004, 0.026)))
    if kind == "socks":
        parts.append(CN.band(ob, "top", 0.028, 0.0008, 0.0016, "rib", color, "cuff", stitch=()))
    if feats0.get("fly") and p.get("hardware", True):
        parts += CN.jeans_hardware(ob, m, gu, gv, gth, wbw or 0.038, mat, name,
                                   band_top=0.0012 + thickness * 2.4 + 0.0004)
    info["parts"] = [x for x in parts if x]
    return {"object": ob.name, "kind": kind, "path": path, "fabric": fabric, "verts": len(me.vertices),
            "_covered": covered, **info}


def _body_proxy(body_obj, smooth_body=None):
    """World-space body bmesh; with `smooth_body` the bust is Gaussian-smoothed (bra/moulded proxy)."""
    dg = bpy.context.evaluated_depsgraph_get()
    be = body_obj.evaluated_get(dg)
    bb = bmesh.new()
    bb.from_mesh(be.to_mesh())
    bb.transform(be.matrix_world)
    if smooth_body:
        # moulded garments rest on a smoothed bust (no nipples read through): Gaussian position
        # average (sigma 1.4 cm) over the front chest only, so straps/shoulders keep the true surface.
        # The body underneath is masked, so the smoothed proxy can sit inside the real skin.
        from scipy.spatial import cKDTree
        bb.verts.ensure_lookup_table()
        B = np.array([v.co[:] for v in bb.verts])
        m_ = smooth_body
        zone = ((B[:, 2] > m_["underbust"] - 0.03) & (B[:, 2] < m_["armpit"] + 0.045)
                & (np.abs(B[:, 0] - m_["cx"]) < 0.13))
        if m_.get("_crotch"):
            # pubic mound / crotch: garments bridge it (a gusset), anatomy never reads through
            czone = ((B[:, 2] > m_["crotch"] - 0.03) & (B[:, 2] < m_["crotch"] + 0.09)
                     & (np.abs(B[:, 0] - m_["cx"]) < 0.07) & (B[:, 1] < np.median(B[:, 1])))
            if not m_.get("_bust", True):
                zone = czone
            else:
                zone = zone | czone
        idx = np.nonzero(zone)[0]
        tree = cKDTree(B)
        # area-fair weights: the nipple/areola is densely meshed and would dominate a plain average
        dens = np.array([len(tree.query_ball_point(B[i], 0.006)) for i in range(len(B))]) if len(idx) else None
        for i in idx:
            nb = tree.query_ball_point(B[i], 0.045)
            d = np.linalg.norm(B[nb] - B[i], axis=1)
            w = np.exp(-0.5 * (d / 0.018) ** 2) / np.maximum(dens[nb], 1)
            p = (B[nb] * w[:, None]).sum(0) / w.sum()
            # fade out toward the zone border so the proxy stays continuous
            if B[i, 2] < m_["crotch"] + 0.1:
                fz = min((B[i, 2] - (m_["crotch"] - 0.03)) / 0.02, (m_["crotch"] + 0.09 - B[i, 2]) / 0.03,
                         (0.07 - abs(B[i, 0] - m_["cx"])) / 0.025, 1.0)
            else:
                fz = min((B[i, 2] - (m_["underbust"] - 0.03)) / 0.03, (m_["armpit"] + 0.045 - B[i, 2]) / 0.03,
                         (0.13 - abs(B[i, 0] - m_["cx"])) / 0.03, 1.0)
            # never sink the proxy where the skin stays visible: fade out 2.5-4.5 cm inside the hems
            ff = m_.get("_field")
            if ff is not None:
                fz = min(fz, (ff[i] - 0.025) / 0.02)
            bb.verts[i].co = Vector(B[i] + (p - B[i]) * max(fz, 0.0))
    return bb


def _bridge_concavities(bm, body_obj, ease, iters, extra=None, smooth_body=None):
    bb = _body_proxy(body_obj, smooth_body)
    bb.normal_update()
    bvh = CN.Surface(bb)
    bm.verts.ensure_lookup_table()
    bm.verts.index_update()
    X = np.array([v.co[:] for v in bm.verts])
    E = np.array([(e.verts[0].index, e.verts[1].index) for e in bm.edges])
    bnd_e = np.array([e.is_boundary for e in bm.edges])
    is_b = np.array([v.is_boundary for v in bm.verts])
    # interior verts average all neighbours; boundary verts only boundary neighbours (hem keeps its line)
    use = ~is_b[E[:, 0]] | bnd_e
    use2 = ~is_b[E[:, 1]] | bnd_e
    for _ in range(iters):
        acc = np.zeros_like(X)
        cnt = np.zeros(len(X))
        np.add.at(acc, E[use, 0], X[E[use, 1]])
        np.add.at(cnt, E[use, 0], 1)
        np.add.at(acc, E[use2, 1], X[E[use2, 0]])
        np.add.at(cnt, E[use2, 1], 1)
        ok = cnt > 0
        Y = X.copy()
        Y[ok] = X[ok] * 0.4 + acc[ok] / cnt[ok, None] * 0.6
        for i in range(len(Y)):
            loc, nrm, _, _ = bvh.find_nearest(Vector(Y[i]))
            if loc is None:
                continue
            e = ease + (extra[i] if extra is not None else 0.0)
            d = Vector(Y[i]) - loc
            if d.dot(nrm) < e:
                Y[i] = loc + nrm * e
        X = Y
    if iters >= 60 or smooth_body:
        # (moulded garments too: on the densely meshed areola the uniform Laplacian barely moves,
        # so the garment is rebuilt from the smoothed proxy + a smoothed stand-off)
        # the uniform Laplacian drifts differently on dense/sparse body topology (a step at the waist
        # where MakeHuman's loop density changes). Re-derive positions from a spatially smoothed
        # stand-off field: topology-independent, so the bridged surface is smooth.
        from scipy.spatial import cKDTree
        locs, nrms, gaps = [], [], []
        for i in range(len(X)):
            loc, nrm, _, _ = bvh.find_nearest(Vector(X[i]))
            locs.append(loc)
            nrms.append(nrm)
            gaps.append((Vector(X[i]) - loc).dot(nrm) if loc is not None else 0.0)
        gaps = np.array(gaps)
        tree = cKDTree(X)
        gs = gaps.copy()
        for i in range(len(X)):
            if is_b[i] or locs[i] is None:
                continue
            nb = tree.query_ball_point(X[i], 0.03)
            d = np.linalg.norm(X[nb] - X[i], axis=1)
            w = np.exp(-0.5 * (d / 0.013) ** 2)
            gs[i] = float((gaps[nb] * w).sum() / w.sum())
        for i in range(len(X)):
            if is_b[i] or locs[i] is None:
                continue
            e = ease + (extra[i] if extra is not None else 0.0)
            X[i] = np.array(locs[i] + nrms[i] * max(gs[i], e))
    for v, co in zip(bm.verts, X):
        v.co = co
    bm.normal_update()
    bb.free()


def _rib_collar(ob, body_obj, color, width):
    """Sewn-on rib neckband: the garment strip within `width` of the neckline loop, duplicated as its own
    rib-knit object standing 1.2 mm proud (separate fabric, visible seam where it meets the body)."""
    from . import fabrics
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    loops = _boundary_loops(bm)
    if not loops:
        bm.free()
        return None
    neck = max(loops, key=lambda lp: sum(v.co.z for v in lp) / len(lp))
    dist = _hem_distance(bm, max_d=width * 1.5, seeds=neck)
    keep = {f for f in bm.faces if all(dist[v] <= width for v in f.verts)}
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f not in keep], context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bm.normal_update()
    for v in bm.verts:
        v.co += v.normal * 0.0012
    me = bpy.data.meshes.new(ob.name + "_collar")
    bm.to_mesh(me)
    bm.free()
    co = bpy.data.objects.new(ob.name + "_collar", me)
    bpy.context.scene.collection.objects.link(co)
    co.parent = ob
    me.shade_smooth()
    sol = co.modifiers.new("Thickness", "SOLIDIFY")
    sol.thickness = 0.0018
    sol.offset = 0.0
    sol.use_rim = True
    sub = co.modifiers.new("Smooth", "SUBSURF")
    sub.levels = 1
    sub.render_levels = 2
    me.materials.append(fabrics.make_fabric(co.name + "_rib", "rib", color))
    return co.name


def _conform_under(ob, body_obj, clear=0.004, feather=0.035):
    """Layering, the other half: an inner layer conforms to the outer one. Where a worn garment
    stands further out than the new outer garment's inner face allows, it is pressed inward along
    the body normal (never below its own thickness off the body). Without this a fitted jacket over
    a looser shirt copied every shirt fold as a lump (F022). Small sewn-on parts move rigidly.
    (Pressing along the outer garment's normal instead was tried and was worse: near the A-pose
    armpit the body's nearest point is ambiguous and half the shirt was pushed outward.)"""
    from scipy.spatial import cKDTree
    dg = bpy.context.evaluated_depsgraph_get()
    lower = _lower_layers(ob, body_obj)
    if not lower:
        return 0
    ev = ob.evaluated_get(dg)
    bm = bmesh.new()
    bm.from_mesh(ev.to_mesh())
    ev.to_mesh_clear()
    bm.transform(ob.matrix_world)
    obvh = BVHTree.FromBMesh(bm)
    bm.free()
    body = CN.Surface(body_obj)
    moved = 0
    for o in lower:
        me = o.data
        if not len(me.vertices):
            continue
        sol = [md for md in o.modifiers if md.type == "SOLIDIFY"]
        th = abs(sol[0].thickness) if sol else 0.001
        M = np.array(o.matrix_world)
        X = np.array([v.co[:] for v in me.vertices]) @ M[:3, :3].T + M[:3, 3]
        # rigid = solid hardware (buttons, rivets: no Solidify); sewn-on bands/cuffs are sheets
        # (a 113-vertex shirt cuff band was moved as a block and poked through a jacket sleeve)
        rigid = not sol
        pts = [X.mean(0)] if rigid else X
        D = np.zeros((len(pts), 3))
        for i, p in enumerate(pts):
            p = Vector(p)
            loc, n, _, _ = body.nearest(p, 0.08)
            if loc is None:
                continue
            have = (p - loc).dot(n)
            hit, _, _, _ = obvh.ray_cast(loc + n * 0.001, n, 0.12)
            if hit is None:
                continue
            lim = (hit - loc).dot(n) - th - clear      # this layer's outer face must stay under
            target = max(lim, th + 0.0015)
            if have > target:
                D[i] = -np.array(n) * (have - target)
        if not np.any(D):
            continue
        if rigid:
            o.matrix_world.translation = o.matrix_world.translation + Vector(D[0])
            moved += 1
            continue
        # feather: the press fades out past the outer garment's edge (shirt tail below a jacket hem)
        hitm = np.linalg.norm(D, axis=1) > 0
        tree = cKDTree(X[hitm])
        dd, jj = tree.query(X, distance_upper_bound=feather * 2)
        Dh = D[hitm]
        out = np.zeros_like(X)
        for i in range(len(X)):
            if hitm[i]:
                out[i] = D[i]
            elif np.isfinite(dd[i]):
                out[i] = Dh[jj[i]] * math.exp(-(dd[i] / feather) ** 2)
        Xn = X + out
        Minv = np.linalg.inv(M)
        Lc = Xn @ Minv[:3, :3].T + Minv[:3, 3]
        me.vertices.foreach_set("co", Lc.astype(np.float32).ravel())
        me.update()
        moved += int(hitm.sum())
    return moved


def _lower_layers(ob, body_obj):
    return [o for o in bpy.context.scene.objects if o is not ob and o.type == "MESH"
            and (o.get("bh_garment") == body_obj.name or (o.parent and o.parent.get("bh_garment") == body_obj.name))
            and o.parent is not ob]


def _mask_covered_layers(ob, body_obj, reach=0.06, keep=0.015, only=None, edge_keep=0.0):
    """Production layer culling (as for the body under clothes): faces of worn garments that the
    new outer garment fully covers are hidden with a Mask modifier (vertex group 'bh_covered'),
    so thin inner layers can never flicker through the outer one. A band `keep` wide is kept
    visible inside every outer-garment edge (hem, cuffs, neckline) so nothing gaps. Non-destructive:
    removing the outer garment means removing the 'LayerCull' modifier. (F022: after pressing, a
    shirt still showed through a leather jacket's upper sleeves in 1-3 % of the surface.)"""
    from scipy.spatial import cKDTree
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    bm = bmesh.new()
    bm.from_mesh(ev.to_mesh())
    ev.to_mesh_clear()
    bm.transform(ob.matrix_world)
    obvh = BVHTree.FromBMesh(bm)
    bm.free()
    body = CN.Surface(body_obj)
    # never cull inner faces near the OUTER garment's open edges (hem, cuffs, neckline): a moving hem
    # uncovers them (black gaps under a tee hem in a walk)
    etree = None
    if edge_keep > 0:
        from scipy.spatial import cKDTree as _K
        cnt = {}
        for poly in ob.data.polygons:
            for ek in poly.edge_keys:
                cnt[ek] = cnt.get(ek, 0) + 1
        Mo = ob.matrix_world
        E = [((Mo @ ob.data.vertices[a].co) + (Mo @ ob.data.vertices[b].co))[:] for (a, b), c in cnt.items() if c == 1]
        if E:
            etree = _K(np.array(E) * 0.5)
    total = 0
    for o in (only if only is not None else _lower_layers(ob, body_obj)):
        me = o.data
        if not any(md.type == "SOLIDIFY" for md in o.modifiers):   # buttons, rivets: leave them
            continue
        M = np.array(o.matrix_world)
        X = np.array([v.co[:] for v in me.vertices]) @ M[:3, :3].T + M[:3, 3]
        cov = np.zeros(len(X), bool)
        poke = np.zeros(len(X), bool)            # outside the outer layer's surface: always hidden
        for i, p in enumerate(X):
            p = Vector(p)
            loc, n, _, _ = body.nearest(p, 0.1)
            if loc is None:
                continue
            hit, _, _, _ = obvh.ray_cast(p, n, reach)
            if hit is None:                        # poking just through: the outer layer is inside
                hit, _, _, _ = obvh.ray_cast(p, -n, 0.012)
                poke[i] = hit is not None
            if hit is None:
                # body normals are ambiguous at the A-pose armpit/upper arm: also accept "under the
                # outer surface" by its own (consistently outward) normal, if p projects inside a face
                q, nq, _, dq = obvh.find_nearest(p, 0.04)
                if q is not None:
                    dv = p - q
                    a = dv.dot(nq)
                    hit = q if (a < 0.003 and (dv - nq * a).length < 0.004) else None
                    poke[i] = hit is not None and a > 0
            cov[i] = hit is not None
        if etree is not None:
            cov &= etree.query(X)[0] > edge_keep
        if not cov.any():
            continue
        # erode: keep a band visible near every uncovered vertex (outer-garment edges)
        if (~cov).any():
            d, _ = cKDTree(X[~cov]).query(X[cov])
            ci = np.nonzero(cov)[0]
            cov[ci[(d < keep) & ~poke[ci]]] = False   # the edge band stays, unless it pokes through
        vg = o.vertex_groups.get("bh_covered") or o.vertex_groups.new(name="bh_covered")
        vg.remove(list(range(len(X))))
        vg.add([int(i) for i in np.nonzero(cov)[0]], 1.0, "REPLACE")
        mk = o.modifiers.get("LayerCull") or o.modifiers.new("LayerCull", "MASK")
        mk.vertex_group = "bh_covered"
        mk.invert_vertex_group = True
        # mask before thickness/subdivision so the cut edge is solidified and smoothed
        o.modifiers.move(o.modifiers.find("LayerCull"), 0)
        total += int(cov.sum())
    return total


def _resolve_layers(ob, body_obj, clear=0.0022, span=1.0, only=None):
    """Layering: the new garment (incl. its folds) must clear every garment already on this body and
    their sewn-on parts (waistbands, belt loops, buttons) -- evaluated, i.e. with thickness.
    only: restrict to these lower objects (pose tests: never lift a shirt over the jacket on it)."""
    dg = bpy.context.evaluated_depsgraph_get()
    lower = [o for o in bpy.context.scene.objects if o is not ob and o.type == "MESH"
             and (o.get("bh_garment") == body_obj.name or (o.parent and o.parent.get("bh_garment") == body_obj.name))
             and o.parent is not ob] if only is None else list(only)
    if not lower:
        return 0
    bb = bmesh.new()
    for o in lower:
        ev = o.evaluated_get(dg)
        tmp = bmesh.new()
        tmp.from_mesh(ev.to_mesh())
        ev.to_mesh_clear()
        tmp.transform(o.matrix_world)
        me_t = bpy.data.meshes.new("_tmp_layer")
        tmp.to_mesh(me_t)
        tmp.free()
        bb.from_mesh(me_t)
        bpy.data.meshes.remove(me_t)
    lbvh = BVHTree.FromBMesh(bb)
    bb.free()
    body = CN.Surface(body_obj)
    me = ob.data
    Minv = ob.matrix_world.inverted()
    disp = np.zeros(len(me.vertices))
    dirs = [None] * len(me.vertices)
    # cast from outside, inward along the *body* normal: the first lower-layer surface met is the
    # outermost one under this point (works for thin parts like belt loops and never snags on rims)
    for i, v in enumerate(me.vertices):
        p = ob.matrix_world @ v.co
        loc, n, _, _ = body.nearest(p, 0.08)
        if loc is None:
            continue
        start = p + n * 0.03
        hit, hn, _, hd_ = lbvh.ray_cast(start, -n, 0.03 + 0.02)
        if hit is None:
            continue
        need = (hit - loc).dot(n) + clear          # required stand-off from the body
        have = (p - loc).dot(n)
        if need > have:
            disp[i] = need - have
            dirs[i] = n
    hit = np.nonzero(disp > 0)[0]
    if not len(hit):
        return 0
    # feather the push into the neighbourhood so it reads as fabric riding over, not a dent
    from scipy.spatial import cKDTree
    X = np.array([v.co[:] for v in me.vertices])
    tree = cKDTree(X[hit])
    # span > 1 for stiff outer textiles (leather, denim jackets): they bridge the ridges of the layer
    # beneath as a broad swell, not a local bump that copies a shirt seam (F022)
    near = tree.query_ball_point(X, 0.09 * span)
    for i, nb in enumerate(near):
        if not nb:
            continue
        j = hit[nb]
        d = np.linalg.norm(X[j] - X[i], axis=1)
        # fabric spans over a ridge: the lift decays over several cm (more above, where it hangs from)
        up = (X[j, 2] - X[i, 2]) < 0                    # this vertex is above the obstacle
        w = np.exp(-d / (np.where(up, 0.04, 0.02) * span))
        amt = float((disp[j] * w).max())
        if amt <= 0:
            continue
        n = dirs[j[int(np.argmax(disp[j] * w))]]
        me.vertices[i].co = Minv @ (ob.matrix_world @ me.vertices[i].co + n * amt)
    me.update()
    return int(len(hit))


def _drape(ob, body, m, kind, fabric, p, frames):
    """Cloth-simulate the garment over the body; support lines pinned."""
    from . import fabrics
    sc = bpy.context.scene
    me = ob.data
    P = np.array([v.co[:] for v in me.vertices])
    x = P[:, 0] - m["cx"]
    vg = ob.vertex_groups.new(name="pin")
    if p.get("pin", KIND_DEFAULTS.get(kind, {}).get("pin")) == "shoulders":
        pin = (P[:, 2] > m["armpit"] + 0.03) & (np.abs(x) < m["torso_half_w"]["bust"] * 1.15)
    else:   # waistband
        top = P[:, 2].max()
        pin = P[:, 2] > top - 0.025
    vg.add([int(i) for i in np.nonzero(pin)[0]], 1.0, "REPLACE")
    collider = body
    if p.get("_proxy") is not None:
        pb = _body_proxy(body, p["_proxy"])
        pme = bpy.data.meshes.new("_bh_collider")
        pb.to_mesh(pme)
        pb.free()
        collider = bpy.data.objects.new("_bh_collider", pme)
        bpy.context.scene.collection.objects.link(collider)
        collider.hide_render = True
    col = collider.modifiers.get("Collision") or collider.modifiers.new("Collision", "COLLISION")
    collider.collision.thickness_outer = 0.004
    collider.collision.thickness_inner = 0.004
    collider.collision.cloth_friction = 5.0
    # layering: garments already on this body are colliders too (a tee drapes *over* the jeans)
    layers = [o for o in bpy.context.scene.objects
              if o is not ob and o.get("bh_garment") == body.name and o.type == "MESH"]
    # (lower layers as cloth colliders snag the drape at their rims; they are resolved after the sim)
    cl = ob.modifiers.new("Cloth", "CLOTH")
    s = cl.settings
    props = fabrics.FABRICS.get(fabric, {}).get("cloth", {})
    s.quality = 8
    s.mass = props.get("mass", 0.2)
    s.tension_stiffness = props.get("tension", 15)
    # woven/knit fabric buckles instead of compressing: low compression stiffness is what makes folds
    s.compression_stiffness = props.get("tension", 15) * 0.1
    s.shear_stiffness = props.get("shear", 5)
    s.bending_stiffness = props.get("bending", 0.5)
    s.air_damping = 1.0
    s.vertex_group_mass = "pin"
    # fabric excess: a negative shrink grows the rest lengths, the surplus buckles into folds
    s.shrink_min = p.get("shrink", {"regular": -0.004, "relaxed": -0.012, "oversized": -0.02}.get(p.get("_fit"), -0.004))
    cs = cl.collision_settings
    cs.distance_min = 0.003
    cs.use_self_collision = p.get("self_collision", False)
    cl.point_cache.frame_start = 1
    cl.point_cache.frame_end = frames
    sc.frame_start, sc.frame_end = 1, frames
    X0 = np.array([v.co[:] for v in me.vertices])
    lo, hi = X0.min(0) - 0.15, X0.max(0) + 0.15

    def run():
        for fr in range(1, frames + 1):
            sc.frame_set(fr)
        dg = bpy.context.evaluated_depsgraph_get()
        ev = ob.evaluated_get(dg)
        Y = np.array([v.co[:] for v in ev.data.vertices])
        return bool(np.all(Y >= lo) and np.all(Y <= hi))

    ok = run()
    if not ok:                       # unstable: retry finer, then give up (procedural folds still apply)
        cl.point_cache.frame_end = frames
        s.quality = 16
        cs.distance_min = 0.004
        for fr in range(frames, 0, -1):
            pass
        bpy.ops.ptcache.free_bake_all() if False else None
        cl.point_cache.frame_start = 1
        sc.frame_set(1)
        ok = run()
    if ok:
        with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
            bpy.ops.object.modifier_apply(modifier=cl.name)
    else:
        ob.modifiers.remove(cl)
        for v, co in zip(me.vertices, X0):
            v.co = co
    sc.frame_set(1)
    if collider is body:
        body.modifiers.remove(col)
    else:
        pme = collider.data
        bpy.data.objects.remove(collider)
        bpy.data.meshes.remove(pme)
    return {"simulated_frames": frames, "pinned": int(pin.sum()), "sim_stable": ok}


# ---------------------------------------------------------------- checks
@command()
def garment_check(garment, body):
    with _NoMask(_obj(body)):
        return _garment_check(garment, body)


def _garment_check(garment, body):
    g = _obj(garment)
    b = _obj(body)
    G = _world_verts(g)
    B = _world_verts(b)
    dg = bpy.context.evaluated_depsgraph_get()
    be = b.evaluated_get(dg)
    bme = bmesh.new()
    bme.from_mesh(be.to_mesh())
    bme.transform(be.matrix_world)
    bvh = BVHTree.FromBMesh(bme)
    idx = np.random.default_rng(0).choice(len(G), size=min(15000, len(G)), replace=False)
    # body regions hidden under clothes (mask group) can't show poke-through: don't count them
    hidden = set()
    vg = b.vertex_groups.get(MASK_GROUP)
    if vg is not None:
        gi = vg.index
        hidden = {v.index for v in b.data.vertices if any(g.group == gi for g in v.groups)}
    bme.faces.ensure_lookup_table()
    inside, gap, counted = 0, [], 0
    for i in idx:
        loc, nrm, fi, dist = bvh.find_nearest(Vector(G[i]))
        if loc is None:
            continue
        sd = (Vector(G[i]) - loc).dot(nrm)
        gap.append(sd)
        if hidden and fi is not None and all(v.index in hidden for v in bme.faces[fi].verts):
            continue
        counted += 1
        inside += sd < -0.0005
    gm = g.data
    bmg = bmesh.new()
    bmg.from_mesh(gm)
    bnd_edges = [e for e in bmg.edges if e.is_boundary]
    turns = []
    for e in bnd_edges:
        for v in e.verts:
            others = [o for o in v.link_edges if o.is_boundary and o is not e]
            if others:
                a = (e.other_vert(v).co - v.co).normalized()
                c = (others[0].other_vert(v).co - v.co).normalized()
                turns.append(180 - math.degrees(a.angle(c)))
    res = {"penetration_pct": round(inside / max(counted, 1) * 100, 2),
           "gap_mm": {"median": round(float(np.median(gap)) * 1000, 2), "p90": round(float(np.percentile(gap, 90)) * 1000, 2)},
           "hem_turn_deg": {"median": round(float(np.median(turns)), 1) if turns else 0, "p95": round(float(np.percentile(turns, 95)), 1) if turns else 0},
           "has_thickness": any(md.type == "SOLIDIFY" for md in g.modifiers)}
    warn = []
    if res["penetration_pct"] > 0.5:
        warn.append("garment penetrates the body")
    if turns and res["hem_turn_deg"]["p95"] > 25:
        warn.append("jagged hem")
    # evaluated geometry must stay near the body: a vertex far away = exploded sliver / bad sim
    far = float(np.max([bvh.find_nearest(Vector(p))[3] for p in G[:: max(1, len(G) // 20000)]]))
    res["max_stray_mm"] = round(far * 1000, 1)
    if far > 0.08:
        warn.append("stray geometry far from the body (spike)")
    if not res["has_thickness"]:
        warn.append("no thickness: openings will show back-faces")
    res["warnings"] = warn
    bme.free()
    bmg.free()
    return res
