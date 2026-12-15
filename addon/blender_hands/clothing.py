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
    elif kind == "shorts":
        f = np.minimum(below(m["waist"]), above(m["crotch"] - p.get("inseam", 0.10) * H))
        f = np.minimum(f, no_arms())
    elif kind == "swimsuit":
        f = _smoothmin(neckline(p.get("neck_front", 0.15) * H, p.get("neck_back", 0.2) * H, 0.075 * H), leg_line(p.get("leg_rise", 0.10)), 0.008)
        f = np.minimum(f, no_arms())
        armhole = [np.linalg.norm(P - np.array(a["shoulder"]) - np.array([0, 0, -0.005]), axis=1) - 0.095 * H for a in m["arms"].values()]
        f = np.minimum(f, np.minimum.reduce(armhole))
    elif kind in ("briefs", "bikini_bottom"):
        f = _smoothmin(below(m["hip"] + p.get("waist_above_hip", 0.035) * H), leg_line(p.get("leg_rise", 0.085)), 0.006)
        f = np.minimum(f, no_arms())
    elif kind in ("sports_bra", "bikini_top", "bra"):
        top_front = m["bust"] + p.get("top_above_bust", 0.045) * H
        top_back = m["underbust"] + 0.03 * H
        topz = np.where(front > 0, top_back + (top_front - top_back) * front, top_back)
        f = np.minimum(below(topz), above(m["underbust"] - p.get("band", 0.035) * H))
        f = np.minimum(f, no_arms())
        if kind == "sports_bra":   # racer straps: keep a band over each shoulder
            straps = []
            for a in m["arms"].values():
                sh = np.array(a["shoulder"])
                c = np.array([cx + (sh[0] - cx) * 0.55, sh[1], sh[2] + 0.02])
                straps.append(0.022 * H - np.abs(x - (c[0] - cx)) - np.clip(z - m["bust"], 0, None) * 0.0)
            strap = np.maximum.reduce(straps)
            strap = np.where((z > m["bust"]) & (z < m["neck"] - 0.005), strap, -BIG)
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
    "tshirt": {"fit": "regular", "thickness": 0.0012, "fabric": "jersey", "path": "drape", "pin": "shoulders"},
    "tee_fitted": {"fit": "fitted", "thickness": 0.0010, "fabric": "jersey", "path": "fitted"},
    "longsleeve": {"fit": "fitted", "thickness": 0.0010, "fabric": "jersey", "path": "fitted"},
    "tank": {"fit": "fitted", "thickness": 0.0010, "fabric": "rib", "path": "fitted"},
    "leggings": {"fit": "compression", "thickness": 0.0007, "fabric": "spandex", "path": "fitted", "features": {"waistband": 0.055}},
    "tights": {"fit": "compression", "thickness": 0.0003, "fabric": "sheer", "path": "fitted"},
    "jeans_skinny": {"fit": "fitted", "thickness": 0.0013, "fabric": "denim", "path": "fitted", "features": {"waistband": 0.038, "fly": True, "back_pockets": True}},
    "pants_fitted": {"fit": "fitted", "thickness": 0.0010, "fabric": "twill", "path": "fitted", "features": {"waistband": 0.038, "fly": True, "back_pockets": True}},
    "shorts": {"fit": "fitted", "thickness": 0.0012, "fabric": "denim", "path": "fitted", "features": {"waistband": 0.038, "fly": True, "back_pockets": True}},
    "swimsuit": {"fit": "compression", "thickness": 0.0007, "fabric": "swim", "path": "fitted"},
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
    if kind in ("sports_bra", "bra", "bikini_top", "swimsuit", "bodysuit", "tank", "tee_fitted", "longsleeve"):
        bridge = max(bridge, 45)
    elif fit == "compression":
        bridge = max(bridge, 10)
    bridge = int(p.get("bridge_iters", bridge))
    if bridge:
        moulded = kind in ("sports_bra", "bra", "bikini_top", "swimsuit", "bodysuit")
        _bridge_concavities(bm, body_obj, off, bridge, extra, smooth_body=dict(m, _field=f) if moulded else None)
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
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    hem = me.attributes.new("hem_dist", "FLOAT", "POINT")
    hem.data.foreach_set("value", np.array([hd[v] for v in bm.verts], np.float32))
    wda = me.attributes.new("waist_dist", "FLOAT", "POINT")
    wda.data.foreach_set("value", np.array([wd[v] for v in bm.verts], np.float32))
    feats0 = dict(d.get("features", {}))
    feats0.update(p.get("features", {}))
    if feats0:
        for k, arr in _feature_sdfs(bm, m, feats0).items():
            at = me.attributes.new(k, "FLOAT", "POINT")
            at.data.foreach_set("value", arr.astype(np.float32))
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob["bh_garment"] = body_obj.name          # layering: later garments collide with this one
    me.shade_smooth()
    info = {}
    if path == "drape":
        # folds need ~6 mm sim resolution; the body topology is ~15 mm on the torso
        bm2 = bmesh.new()
        bm2.from_mesh(me)
        bmesh.ops.subdivide_edges(bm2, edges=bm2.edges[:], cuts=1, use_grid_fill=True)
        bm2.to_mesh(me)
        bm2.free()
        info = _drape(ob, body_obj, m, kind, fabric, dict(p, _fit=fit), sim_frames)
        # hem/waist distances were per-vertex on the coarse mesh: recompute after subdivision
        bm3 = bmesh.new()
        bm3.from_mesh(me)
        hd3 = _hem_distance(bm3)
        me.attributes["hem_dist"].data.foreach_set("value", np.array([hd3[v] for v in bm3.verts], np.float32))
        bm3.free()
    if p.get("collar", kind in ("tshirt", "tee_fitted", "longsleeve")):
        info["collar"] = _rib_collar(ob, body_obj, color, p.get("collar_width", 0.018))
    sol = ob.modifiers.new("Thickness", "SOLIDIFY")
    sol.thickness = thickness
    sol.offset = 1.0 if path == "fitted" else 0.0      # grow outward: never into the skin
    sol.use_rim = True
    sol.use_even_offset = False         # even offset spikes on thin wedges at cut corners
    sol.use_quality_normals = True
    if subdivide:
        sub = ob.modifiers.new("Smooth", "SUBSURF")
        sub.levels = 1
        sub.render_levels = subdivide + 1
    feats = dict(d.get("features", {}))
    feats.update(p.get("features", {}))
    if feats:
        feats["m"] = {k: m[k] for k in ("cx", "crotch", "waist", "hip", "height")}
    mat = fabrics.make_fabric(f"{name}_{fabric}", fabric, color, features=feats)
    me.materials.append(mat)
    return {"object": ob.name, "kind": kind, "path": path, "fabric": fabric, "verts": len(me.vertices),
            "_covered": covered, **info}


def _bridge_concavities(bm, body_obj, ease, iters, extra=None, smooth_body=None):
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
        idx = np.nonzero(zone)[0]
        tree = cKDTree(B)
        for i in idx:
            nb = tree.query_ball_point(B[i], 0.035)
            d = np.linalg.norm(B[nb] - B[i], axis=1)
            w = np.exp(-0.5 * (d / 0.014) ** 2)
            p = (B[nb] * w[:, None]).sum(0) / w.sum()
            # fade out toward the zone border so the proxy stays continuous
            fz = min((B[i, 2] - (m_["underbust"] - 0.03)) / 0.03, (m_["armpit"] + 0.045 - B[i, 2]) / 0.03,
                     (0.13 - abs(B[i, 0] - m_["cx"])) / 0.03, 1.0)
            # never sink the proxy where the skin stays visible: fade out 2.5-4.5 cm inside the hems
            ff = m_.get("_field")
            if ff is not None:
                fz = min(fz, (ff[i] - 0.025) / 0.02)
            bb.verts[i].co = Vector(B[i] + (p - B[i]) * max(fz, 0.0))
    bvh = BVHTree.FromBMesh(bb)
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
    col = body.modifiers.get("Collision") or body.modifiers.new("Collision", "COLLISION")
    body.collision.thickness_outer = 0.004
    body.collision.thickness_inner = 0.004
    body.collision.cloth_friction = 5.0
    # layering: garments already on this body are colliders too (a tee drapes *over* the jeans)
    layers = [o for o in bpy.context.scene.objects
              if o is not ob and o.get("bh_garment") == body.name and o.type == "MESH"]
    # (lower layers as cloth colliders snag the drape at their rims; they are resolved after the sim)
    cl = ob.modifiers.new("Cloth", "CLOTH")
    s = cl.settings
    props = fabrics.FABRICS.get(fabric, {}).get("cloth", {})
    s.quality = 5
    s.mass = props.get("mass", 0.2)
    s.tension_stiffness = props.get("tension", 15)
    # woven/knit fabric buckles instead of compressing: low compression stiffness is what makes folds
    s.compression_stiffness = props.get("tension", 15) * 0.1
    s.shear_stiffness = props.get("shear", 5)
    s.bending_stiffness = props.get("bending", 0.5)
    s.air_damping = 1.0
    s.vertex_group_mass = "pin"
    # fabric excess: a negative shrink grows the rest lengths, the surplus buckles into folds
    s.shrink_min = p.get("shrink", {"regular": -0.02, "relaxed": -0.04, "oversized": -0.06}.get(p.get("_fit"), -0.015))
    cs = cl.collision_settings
    cs.distance_min = 0.003
    cs.use_self_collision = p.get("self_collision", False)
    cl.point_cache.frame_start = 1
    cl.point_cache.frame_end = frames
    sc.frame_start, sc.frame_end = 1, frames
    for fr in range(1, frames + 1):
        sc.frame_set(fr)
    with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
        bpy.ops.object.modifier_apply(modifier=cl.name)
    sc.frame_set(1)
    body.modifiers.remove(col)
    # layering: push the draped garment out of every lower layer (base mesh normals face outward;
    # clearance = that layer's thickness + 2.5 mm)
    pushed = 0
    for o in layers:
        lb = bmesh.new()
        lb.from_mesh(o.data)
        lb.transform(o.matrix_world)
        lb.normal_update()
        lbvh = BVHTree.FromBMesh(lb)
        sol = o.modifiers.get("Thickness")
        clear = (sol.thickness if sol else 0.001) + 0.0025
        for v in me.vertices:
            p = ob.matrix_world @ v.co
            loc, nrm, _, dist = lbvh.find_nearest(p, 0.03)
            if loc is None:
                continue
            if (p - loc).dot(nrm) < clear:
                v.co = ob.matrix_world.inverted() @ (loc + nrm * clear)
                pushed += 1
        lb.free()
    if pushed:
        # relax the pushed band so it doesn't show a step
        bmr = bmesh.new()
        bmr.from_mesh(me)
        bmesh.ops.smooth_vert(bmr, verts=[v for v in bmr.verts if not v.is_boundary], factor=0.3,
                              use_axis_x=True, use_axis_y=True, use_axis_z=True)
        bmr.to_mesh(me)
        bmr.free()
    return {"simulated_frames": frames, "pinned": int(pin.sum()), "layer_pushed": pushed}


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
