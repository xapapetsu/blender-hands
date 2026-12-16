"""Pattern-based garment construction (knowledge/garment_engineering.md).

The method professional digital-fashion tools use (Marvelous Designer / CLO3D), rebuilt on Blender's
cloth solver:

  1. DRAFT    flat 2-D pattern panels from body measurements + ease (tailoring drafts: bodice block,
              sleeve block with cap ease, trouser block with crotch extensions, skirt gores, hood).
  2. MESH     each panel -> uniform isotropic triangle mesh (no grid bias, no repeating pattern);
              seam edges of partner panels get equal vertex counts (excess length = gathered ease).
  3. ARRANGE  panels wrapped around body-conforming arrangement surfaces (body slices offset 2-3 cm,
              arm/leg cylinders), like arrangement points in MD.
  4. SEW      loose "sewing" edges between partner seam vertices; cloth sim with sewing springs pulls
              the panels closed around the body with gravity off, then gravity on to settle.
  5. FINISH   weld seams, pattern coordinates -> grain UVs (true fabric grain), seam/hem fields for
              stitching, thickness, sewn-on bands, construction details drawn in pattern space.

Every fold therefore comes from pattern geometry (surplus width, cap ease, crotch shape) + fabric
mechanics + gravity + collisions -- not from procedural noise.
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .ops import _obj, command
from . import clothing as CL
from . import construction as CN

# ------------------------------------------------------------------ fabric mechanics
# Physical basis (knowledge/fabric_mechanics.md): weight g/m^2 -> mass per vertex; bending rigidity
# (Kawabata B, uN m^2/m) -> bending stiffness; tensile (EMT) -> tension; bias = shear compliance;
# friction from fibre/finish. Blender units are relative; values below are calibrated against
# drape tests (circular drape coefficient) in validate.drape_test.
MECH = {
    #               gsm   tension  compr  shear  bend   friction  damping  thickness  stretch
    "jersey":      (160,  12,      1.0,   3.0,   1.2,   6.0,      5,       0.0007,    "knit"),
    "heavy_jersey":(320,  18,      2.0,   5.0,   2.5,   7.0,      5,       0.0012,    "knit"),
    "rib":         (220,  6,       1.0,   2.0,   0.4,   7.0,      6,       0.0012,    "knit"),
    "fleece":      (300,  15,      2.0,   4.0,   3.0,   8.0,      6,       0.0022,    "knit"),
    "denim":       (400,  60,      6.0,   18.0,  9.0,   5.0,      4,       0.0010,    "woven"),
    "stretch_denim":(340, 25,      4.0,   10.0,  6.0,   5.0,      4,       0.0009,    "woven"),
    "twill":       (260,  45,      4.0,   12.0,  4.0,   4.0,      4,       0.0007,    "woven"),
    "poplin":      (110,  40,      3.0,   10.0,  1.2,   3.0,      3,       0.0003,    "woven"),
    "viscose":     (120,  20,      1.0,   3.0,   0.15,  2.5,      2,       0.0003,    "woven"),
    "satin":       (100,  25,      1.0,   4.0,   0.2,   1.5,      2,       0.0003,    "woven"),
    "canvas":      (380,  80,      8.0,   25.0,  14.0,  5.0,      4,       0.0008,    "woven"),
    "nylon":       (70,   30,      1.0,   5.0,   0.4,   2.0,      2,       0.0002,    "woven"),
}

# Round 7: garment fabric names resolve to the calibrated textile library (textiles.py). The legacy
# table above is kept as a fallback when no calibration file is present.
LIB_OF = {"jersey": "cotton_jersey_light", "heavy_jersey": "cotton_jersey_heavy", "rib": "rib_knit",
          "fleece": "fleece_brushed", "denim": "denim_rigid", "stretch_denim": "denim_stretch",
          "twill": "chino_twill", "poplin": "cotton_poplin", "viscose": "viscose_crepe",
          "satin": "satin_poly", "nylon": "nylon_taffeta"}


def mech_of(fabric, tight=False):
    """MECH tuple for a garment fabric: calibrated textile library first, legacy table second.
    tight=True (skin-tight cuts: skinny jeans, compression): drape stiffness is irrelevant when the
    fabric lies on the body, and stiff/light settings fought the collider there (F016) -> real
    areal mass and bending <= 6."""
    from . import textiles as TX
    TX.load_calibration()
    name = fabric if fabric in TX.TEXTILES else LIB_OF.get(fabric)
    if name and name in TX.BEND_CAL:
        m = TX.mech(name)
        if tight:
            gsm = TX.TEXTILES[name]["phys"][0]
            m = (gsm,) + m[1:4] + (min(m[4], 6.0),) + m[5:]
        return m
    return MECH[fabric]
SHADER_OF = {"jersey": "jersey", "heavy_jersey": "jersey", "rib": "rib", "fleece": "jersey",
             "denim": "denim", "stretch_denim": "denim", "twill": "twill", "poplin": "twill",
             "viscose": "crepe", "satin": "satin", "canvas": "canvas", "nylon": "nylon"}


# ------------------------------------------------------------------ geometry helpers
def bezier(p0, p1, p2, p3, n=24):
    t = np.linspace(0, 1, n)[:, None]
    p0, p1, p2, p3 = map(np.asarray, (p0, p1, p2, p3))
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3


def polylen(p):
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def resample(p, n):
    """n points (incl. both ends) equally spaced along polyline p."""
    p = np.asarray(p, float)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    s = np.linspace(0, d[-1], n)
    return np.stack([np.interp(s, d, p[:, k]) for k in range(p.shape[1])], 1)


class Panel:
    """A flat pattern piece: ordered closed outline of named segments (each a polyline, consecutive
    segments share endpoints), in metres, y up, outline counter-clockwise."""
    def __init__(self, name, segments, fabric=None):
        self.name = name
        self.segs = [(n, np.asarray(p, float)) for n, p in segments]
        self.fabric = fabric
        self.counts = {}
        self.place = None                   # callable (N x 2) -> (N x 3)

    def seg(self, name):
        for n, p in self.segs:
            if n == name:
                return p
        raise KeyError(name)


def mirror_half(half_segs, axis_x=0.0):
    """Full symmetric panel from the right half drafted from centre (x=0) outward.
    half_segs: list from the bottom centre going CCW up to the top centre, right half only.
    Returns full-panel segments CCW: right half, then mirrored left half."""
    right = [(n + "_R" if not n.endswith("_C") else n[:-2], p) for n, p in half_segs]
    full = []
    # merge centre segments (hem, neck) across the mirror
    first_n, first_p = half_segs[0]
    last_n, last_p = half_segs[-1]
    mirr = lambda p: np.c_[2 * axis_x - p[:, 0], p[:, 1]]
    # bottom centre segment (first): mirrored-left part reversed + right part
    if first_n.endswith("_C"):
        full.append((first_n[:-2], np.r_[mirr(first_p)[::-1], first_p[1:]]))
        mids = half_segs[1:-1]
    else:
        mids = half_segs[:-1]
    for n, p in mids:
        full.append((n + "_R", p))
    if last_n.endswith("_C"):
        full.append((last_n[:-2], np.r_[last_p, mirr(last_p)[::-1][1:]]))
    else:                                  # centre seam kept split (e.g. neckline a hood is sewn to)
        full.append((last_n + "_R", last_p))
        full.append((last_n + "_L", mirr(last_p)[::-1]))
    for n, p in reversed(mids):
        full.append((n + "_L", mirr(p)[::-1]))
    return full


# ------------------------------------------------------------------ meshing
def mesh_panel(panel, h, rng):
    """Isotropic triangulation: boundary resampled per segment (counts fixed by seam pairing),
    jittered triangular lattice inside, Delaunay, keep inside, relax."""
    from matplotlib.path import Path
    from scipy.spatial import Delaunay
    loop, seg_idx = [], {}
    for n, p in panel.segs:
        cnt = panel.counts.get(n) or max(2, int(round(polylen(p) / h)) + 1)
        q = resample(p, cnt)
        start = len(loop)
        if loop:
            q = q[1:]
            start -= 1
        loop.extend(q.tolist())
        seg_idx[n] = list(range(start, start + cnt))
    # close: last point == first point
    if np.linalg.norm(np.array(loop[-1]) - np.array(loop[0])) < 1e-6:
        loop = loop[:-1]
        last = list(seg_idx)[-1]
        seg_idx[last][-1] = 0
    B = np.array(loop)
    nb = len(B)
    path = Path(B)
    lo, hi = B.min(0), B.max(0)
    pts = []
    dy = h * math.sqrt(3) / 2
    for j, y in enumerate(np.arange(lo[1] + dy / 2, hi[1], dy)):
        off = (h / 2) * (j % 2)
        for x in np.arange(lo[0] + off, hi[0], h):
            pts.append((x + rng.uniform(-0.12, 0.12) * h, y + rng.uniform(-0.12, 0.12) * h))
    pts = np.array(pts) if pts else np.zeros((0, 2))
    if len(pts):
        pts = pts[path.contains_points(pts)]
        # keep clear of the boundary so its edges survive in the triangulation
        a, b = B, np.roll(B, -1, axis=0)
        ab = b - a
        ll = (ab ** 2).sum(1) + 1e-12
        keep = np.ones(len(pts), bool)
        for i0 in range(0, len(pts), 2000):
            P = pts[i0:i0 + 2000]
            t = np.clip(((P[:, None, :] - a[None]) * ab[None]).sum(2) / ll[None], 0, 1)
            d = np.linalg.norm(P[:, None, :] - (a[None] + t[..., None] * ab[None]), axis=2).min(1)
            keep[i0:i0 + 2000] = d > 0.6 * h
        pts = pts[keep]
    V = np.r_[B, pts]
    try:
        # constrained Delaunay: every boundary edge is kept (an unconstrained Delaunay dropped sliver
        # triangles at concave seam curves -> 1-2 cm holes along side seams, see failure_db F008);
        # 'Y' forbids Steiner points on the boundary so seam vertex counts stay paired
        import triangle as _tr
        segs = np.c_[np.arange(nb), (np.arange(nb) + 1) % nb]
        T = _tr.triangulate({"vertices": V, "segments": segs}, "pYq28")
        V, tri = np.asarray(T["vertices"]), np.asarray(T["triangles"])
    except ImportError:
        tri = Delaunay(V).simplices
        cen = V[tri].mean(1)
        ok = path.contains_points(cen)
        e = np.linalg.norm(V[tri] - V[np.roll(tri, 1, axis=1)], axis=2).max(1)
        tri = tri[ok & (e < 2.6 * h)]
    # relax interior vertices (area-uniform triangles)
    nbrs = [set() for _ in range(len(V))]
    for t in tri:
        for i in range(3):
            nbrs[t[i]].update((t[(i + 1) % 3], t[(i + 2) % 3]))
    for _ in range(4):
        W = V.copy()
        for i in range(nb, len(V)):
            if nbrs[i]:
                W[i] = 0.5 * V[i] + 0.5 * V[list(nbrs[i])].mean(0)
        V = W
    return V, tri, seg_idx, nb


# ------------------------------------------------------------------ body arrangement surfaces
class Body:
    def __init__(self, body_obj):
        self.obj = body_obj
        self.P = CL._world_verts(body_obj)
        self.m = CL.measure_body(self.P)
        self.is_arm, self.t_arm = CL.arm_param(self.P, self.m)
        self.cache = {}
        self.n_body = len(self.P)

    def add_layers(self, objs):
        """Worn garments become part of the 'body' for slicing (arrangement rings and hem clearance),
        never for the landmark measurements (taken before this)."""
        pts = []
        dg = bpy.context.evaluated_depsgraph_get()
        for o in objs:
            ev = o.evaluated_get(dg)
            me = ev.to_mesh()
            M = np.array(o.matrix_world)
            X = np.array([v.co[:] for v in me.vertices]) if len(me.vertices) else np.zeros((0, 3))
            ev.to_mesh_clear()
            if len(X):
                pts.append(X @ M[:3, :3].T + M[:3, 3])
        if pts:
            X = np.concatenate(pts)
            # a worn sleeve belongs to the arm: tagged non-arm, the shirt's sleeves and cuffs hanging
            # beside the hips entered the torso hulls (+40 cm hip "girth", F022)
            from scipy.spatial import cKDTree
            nb = cKDTree(self.P[:self.n_body]).query(X)[1]
            self.P = np.r_[self.P, X]
            self.is_arm = np.r_[self.is_arm, self.is_arm[nb]]
            self.t_arm = np.r_[self.t_arm, self.t_arm[nb]]
            self.cache = {k: v for k, v in self.cache.items() if k == "_bvh"}

    def bvh(self):
        if "_bvh" not in self.cache:
            from . import construction as CN_
            self.cache["_bvh"] = CN_.body_bvh(self.obj)
        return self.cache["_bvh"]

    def slice_hull(self, z, region="torso", side=0, band=0.012):
        """Convex hull (x,y) of the body slice at height z (torso without arms, or one leg)."""
        key = (round(z, 3), region, side)
        if key in self.cache:
            return self.cache[key]
        from scipy.spatial import ConvexHull
        P = self.P
        sel = (np.abs(P[:, 2] - z) < band) & ~self.is_arm
        if region == "leg":
            sel &= (np.sign(P[:, 0] - self.m["cx"]) == side)
        if sel.sum() < 6:
            sel = (np.abs(P[:, 2] - z) < band * 4) & ~self.is_arm
            if region == "leg":
                sel &= (np.sign(P[:, 0] - self.m["cx"]) == side)
        Q = P[sel][:, :2]
        if len(Q) < 4:
            self.cache[key] = None
            return None
        hull = Q[ConvexHull(Q).vertices]
        self.cache[key] = hull
        return hull

    def girth(self, z, region="torso", side=0):
        h = self.slice_hull(z, region, side)
        return polylen(np.r_[h, h[:1]]) if h is not None else 0.0


def ring_param(hull, offset, start="front", n=256, centre_x=None):
    """Offset closed hull -> dense ring starting at the front-centre (min y) or back-centre (max y)
    point, ordered toward +x first. Returns ring (n x 2) and cumulative arc length."""
    c = hull.mean(0)
    ang = np.arctan2(hull[:, 1] - c[1], hull[:, 0] - c[0])
    o = np.argsort(ang)
    H = hull[o]
    # outward offset along averaged edge normals
    prev, nxt = np.roll(H, 1, axis=0), np.roll(H, -1, axis=0)
    t = nxt - prev
    nrm = np.c_[t[:, 1], -t[:, 0]]
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
    if ((H - c) * nrm).sum() < 0:
        nrm = -nrm
    H = H + nrm * offset
    R = resample(np.r_[H, H[:1]], n + 1)[:-1]
    # start point
    # start where the ring crosses the body's mid-sagittal line (x = centre) on the front / back,
    # not at min/max y: a flat belly or the buttocks put min/max y off-centre and shift whole panels
    cxm = c[0] if centre_x is None else centre_x
    nxt_x = np.roll(R[:, 0], -1)
    cross = np.nonzero((R[:, 0] - cxm) * (nxt_x - cxm) <= 0)[0]
    if len(cross):
        if start == "front":
            i0 = int(cross[np.argmin(R[cross, 1])])
        else:
            i0 = int(cross[np.argmax(R[cross, 1])])
    else:
        i0 = int(np.argmin(R[:, 1])) if start == "front" else int(np.argmax(R[:, 1]))
    R = np.roll(R, -i0, axis=0)
    # direction: toward +x first (front) / toward +x first (back) as well
    if R[min(5, n - 1), 0] < R[0, 0]:
        R = np.r_[R[:1], R[1:][::-1]]
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(np.r_[R, R[:1]], axis=0), axis=1))]
    return R, s


def fit_ring(hull, total, start="front", min_gap=0.006, slack=0.006):
    """Ring around `hull` whose length is at least `total + slack` (the panels' combined width at this
    height), so panels are laid out uncompressed with the smallest possible stand-off."""
    perim = polylen(np.r_[hull, hull[:1]])
    off = max(min_gap, (total + slack - perim) / (2 * math.pi))
    R, s = ring_param(hull, off, start=start)
    if s[-1] < total + slack:                    # concave hull corrections
        R, s = ring_param(hull, off + (total + slack - s[-1]) / (2 * math.pi), start=start)
    return R, s


def outline(panel):
    return np.concatenate([p if k == 0 else p[1:] for k, (_, p) in enumerate(panel.segs)])


def row_extent(poly, v):
    """(xmin, xmax) of a closed polygon on the horizontal line y = v."""
    P = np.r_[poly, poly[:1]]
    a, b = P[:-1], P[1:]
    m = (np.minimum(a[:, 1], b[:, 1]) <= v) & (np.maximum(a[:, 1], b[:, 1]) >= v) & (a[:, 1] != b[:, 1])
    if not m.any():
        x = poly[np.argmin(np.abs(poly[:, 1] - v)), 0]
        return x, x
    t = (v - a[m, 1]) / (b[m, 1] - a[m, 1])
    xs = a[m, 0] + t * (b[m, 0] - a[m, 0])
    return xs.min(), xs.max()


def ring_point(R, s, arc):
    """Point on the ring at signed arc length from the start (negative = the -x way round)."""
    L = s[-1]
    a = np.mod(arc, L)
    i = np.clip(np.searchsorted(s, a) - 1, 0, len(R) - 1)
    f = (a - s[i]) / np.maximum(s[i + 1] - s[i], 1e-9)
    j = (i + 1) % len(R)
    return R[i] + (R[j] - R[i]) * f[:, None]


# ------------------------------------------------------------------ drafts
def arm_girth_profile(B, step=0.01):
    """True arm girth along the arm (convex hull of a thin slab perpendicular to the axis, arm
    vertices only), averaged over both arms. The old estimate (median 'radius' x 0.8) under-read the
    upper arm by 10-30 %, so sleeves were drafted too narrow and simulated 40 % stretched (F009)."""
    from scipy.spatial import ConvexHull
    P = B.P[:B.n_body]
    arm = B.is_arm[:B.n_body]
    out = []
    for key in B.m["arms"]:
        a = B.m["arms"][key]
        C = np.array(a["centerline"])
        arc = np.array(a["arc"])
        prof = []
        for t in np.arange(0.0, arc[-1], step):
            j = int(np.clip(np.searchsorted(arc, t), 1, len(C) - 2))
            ax = C[j + 1] - C[j - 1]
            ax /= np.linalg.norm(ax) + 1e-12
            d = (P - C[j]) @ ax
            s = (np.abs(d) < 0.005) & (np.linalg.norm(P - C[j], axis=1) < 0.09) & arm
            if s.sum() < 6:
                prof.append(np.nan)
                continue
            q = P[s] - C[j]
            q = q - np.outer(q @ ax, ax)
            u = np.cross(ax, [0, 0, 1.0])
            u /= np.linalg.norm(u) + 1e-12
            w = np.cross(ax, u)
            try:
                prof.append(ConvexHull(np.c_[q @ u, q @ w]).area)
            except Exception:
                prof.append(np.nan)
        out.append(np.array(prof))
    n = min(len(p) for p in out)
    G = np.nanmean(np.vstack([p[:n] for p in out]), axis=0)
    t = np.arange(n) * step
    ok = ~np.isnan(G)
    return np.c_[t[ok], G[ok]]


def _measures(B):
    m = B.m
    s = m["height"] / 1.65
    g = {
        "bust": B.girth(m["bust"]), "waist": B.girth(m["waist"]), "hip": B.girth(m["hip"]),
        "neck": B.girth(m["neck"] - 0.01), "s": s,
    }
    a = list(m["arms"].values())[0]
    C = np.array(a["centerline"])
    R = np.array(a["radius"])
    arcA = np.array(a["arc"])
    sel = (arcA > 0.05) & (arcA < 0.13)
    g["upper_arm"] = 2 * math.pi * float(np.median(R[sel] if sel.any() else R[1:3])) * 0.8   # radius is a p90 -> girth
    g["wrist_t"] = a["wrist_t"]
    g["arm_girth"] = arm_girth_profile(B)                  # (t, girth) from true cross-section hulls
    g["sh_x"] = abs(C[0][0] - m["cx"])
    # acromion height: top of the body surface above the shoulder point (not the arm axis start)
    P = B.P[:B.n_body]
    near = (np.abs(np.abs(P[:, 0] - m["cx"]) - (g["sh_x"] - 0.01)) < 0.012) & (P[:, 2] > m["armpit"]) & (P[:, 2] < m["neck"] + 0.02)
    g["shoulder_z"] = float(P[near, 2].max()) if near.any() else C[0][2] + 0.06
    # front / back body lengths measured over the surface (bust and shoulder blades add length that a
    # vertical drop misses); profiles = most forward / backward torso points per 1 cm slice
    zs = np.arange(m["crotch"], m["neck"], 0.01)
    fr, bk = [], []
    for z in zs:
        sel = (np.abs(P[:, 2] - z) < 0.006) & (np.abs(P[:, 0] - m["cx"]) < 0.05) & ~B.is_arm[:B.n_body]
        if sel.sum() < 2:
            fr.append(np.nan); bk.append(np.nan)
            continue
        fr.append(P[sel, 1].min()); bk.append(P[sel, 1].max())
    fr, bk = np.array(fr), np.array(bk)
    ok = ~np.isnan(fr)
    fr = np.interp(zs, zs[ok], fr[ok])
    bk = np.interp(zs, zs[ok], bk[ok])
    g["_prof"] = (zs, fr, bk)
    knee_side = 1
    g["thigh"] = B.girth(m["crotch"] - 0.04, "leg", knee_side)
    g["knee"] = B.girth(m["knee"], "leg", knee_side)
    g["ankle"] = B.girth(m["ankle"] + 0.03, "leg", knee_side)
    # side-neck point and shoulder line measured on the body (top of the trapezius), not assumed
    nw = g["neck"] / (2 * math.pi) + 0.008

    def top_at(x):
        sel = (np.abs(P[:, 0] - m["cx"] - x) < 0.005) & (P[:, 2] > m["armpit"]) & (P[:, 2] < m["neck"] + 0.04)
        sel |= (np.abs(P[:, 0] - m["cx"] + x) < 0.005) & (P[:, 2] > m["armpit"]) & (P[:, 2] < m["neck"] + 0.04)
        return float(P[sel, 2].max()) if sel.any() else g["shoulder_z"]
    # side-neck point = where the shoulder-top profile turns up into the neck (slope > 1), walking
    # inward from the acromion. A fixed x either lands on the neck (top_z jumps 8 cm, tee rides up
    # over the chin) or 2 cm out on the trapezius (collar stands off) - F013.
    xs = np.arange(g["sh_x"], 0.02, -0.003)
    zt = np.array([top_at(x) for x in xs])
    i_n = len(xs) - 1
    for i in range(1, len(xs)):
        if (zt[i] - zt[i - 1]) / 0.003 > 1.0:
            i_n = i - 1
            break
    g["neck_side_x"] = float(xs[i_n])
    g["neck_side_z"] = float(zt[i_n])
    # neck base half-width: x-extent of the neck slice just above the trapezius line
    sl = (np.abs(P[:, 2] - (g["neck_side_z"] + 0.015)) < 0.004) & (np.abs(P[:, 0] - m["cx"]) < g["neck_side_x"] + 0.01)
    g["neck_base_hx"] = float(np.abs(P[sl, 0] - m["cx"]).max()) if sl.any() else g["neck_side_x"] - 0.015
    g["shoulder_slope"] = max(0.008, g["neck_side_z"] - top_at(g["sh_x"]))
    return g


TOP_EASE = {"fitted": (0.04, 0.032, 0.02, 0.11), "regular": (0.10, 0.025, 0.05, 0.09),
            "relaxed": (0.18, 0.06, 0.09, 0.075), "oversized": (0.30, 0.10, 0.14, 0.05)}
#            chest ease, armhole depth add, sleeve ease (over the TRUE arm girth + solver clearance),
#            nominal cap height (cap now follows from armhole length; see sleeve_engineering.md)
# Calibrated by the round-7 sleeve bench (A-pose sim): sleeve weft strain p50 <= ~1.1, no cap puff.


def draft_top(B, fit="regular", length="hip", sleeve="short", neck="crew", g=None, split_neck=False,
              p_front_adj=-0.004, opts=None):
    """Armhole depth is solved so the A-pose cap height hits CAP_TARGET[fit] (the sleeve width is
    fixed by the arm, F009): too small an armhole gives a zero cap that stretches over the deltoid,
    too deep an armhole gives a tall cap that puffs and hikes the sleeve (sweeps 1-5)."""
    o = dict(opts or {})
    if "armhole_drop" not in o and "cap_height" not in o and not o.get("_inner"):
        tgt = o.get("cap_target", CAP_TARGET[fit]) * (B.m["height"] / 1.65)
        g = g or _measures(B)
        lo_, hi_ = -0.01, 0.14
        best = None
        for _ in range(14):
            mid = 0.5 * (lo_ + hi_)
            pn, inf = draft_top(B, fit, length, sleeve, neck, g, split_neck, p_front_adj,
                                dict(o, armhole_drop=mid, _inner=True))
            best = (pn, inf)
            if inf["cap_height"] < tgt:
                lo_ = mid
            else:
                hi_ = mid
        best[1]["armhole_drop"] = mid
        return best
    return _draft_top(B, fit, length, sleeve, neck, g, split_neck, p_front_adj, o)


# A-pose cap heights (x height/1.65), from the round-7 cap sweep (s7): 0.05 balances the deltoid
# (upper-sleeve warp strain ~1.1) against armhole depth (sleeve hike, crease share, underarm strain)
CAP_TARGET = {"fitted": 0.06, "regular": 0.056, "relaxed": 0.05, "oversized": 0.03}


def _draft_top(B, fit="regular", length="hip", sleeve="short", neck="crew", g=None, split_neck=False,
               p_front_adj=-0.004, opts=None):
    """Bodice front/back + sleeve blocks (single pass, explicit armhole drop)."""
    m = B.m
    g = g or _measures(B)
    s = g["s"]
    o = opts or {}
    ce, ad_add, se, cap = TOP_EASE[fit]
    se = o.get("sleeve_ease", se)
    ad_add = o.get("armhole_drop", ad_add)
    ce = o.get("chest_ease", ce)
    hw = (g["bust"] + ce) / 4                       # quarter girth = half panel width
    drop = {"fitted": -0.008, "regular": -0.004, "relaxed": 0.03, "oversized": 0.06}[fit]  # set-in seam at the acromion
    drop = o.get("shoulder_drop", drop)
    sw = g["sh_x"] + drop                            # half shoulder width (dropped for loose fits)
    if o.get("strap_w"):                             # sleeveless with straps: shoulder = strap only
        sw = o.get("strap_x", g["sh_x"] * 0.62) + o["strap_w"] / 2
    # side-neck point just outside the neck base (girth/2pi + clearance); neck/6+1.2 cm (a woven
    # bodice-block rule) put it ~1.8 cm off the neck and the collar stood off at the sides (F013)
    # side-neck point on the neck base (+2 mm): with the trapezius inflection (+0.4 cm) the collar
    # stood off 1.5 cm at the sides; neck-base width hugs (collar sweep s15, F013)
    nw = o.get("neck_halfwidth", g["neck_base_hx"] + 0.002)
    if o.get("strap_w") and "neck_halfwidth" not in o:
        # straps: the neckline starts at the strap's inner edge, else the "strap" ran all the way
        # from the neck base to the strap point and read as a 4 cm tank shoulder (dress s1)
        nw = sw - o["strap_w"]
    top_z = g["neck_side_z"] + 0.004               # side-neck point sits on the trapezius
    hem_z = {"crop": m["waist"] - 0.02, "waist": m["waist"] - 0.06,
             "hip": m["crotch"] + 0.36 * (m["waist"] - m["crotch"]),
             "long": m["crotch"] + 0.08, "knee": m["knee"] + 0.03, "midi": m["knee"] - 0.12,
             "maxi": m["ankle"] + 0.06}[length]
    Lb = top_z - hem_z
    # the hem must clear the hips it sits on (+ ease), else the tee rides up and bunches
    hem_ease = {"fitted": 0.03, "regular": 0.07, "relaxed": 0.12, "oversized": 0.2}[fit] + o.get("hem_ease_add", 0.0)
    if hem_z < m["crotch"] - 0.02:
        # dresses below the crotch: the hem must clear the stride (legs) - use the hip girth + flare
        hw_hem = max(hw, (B.girth(m["hip"]) + hem_ease) / 4) + o.get("flare", 0.0) * (m["hip"] - hem_z)
    else:
        hw_hem = max(hw, (max(B.girth(hem_z), B.girth(hem_z + 0.03)) + hem_ease) / 4)
    zs, fr, bk = g["_prof"]

    def surf_len(prof):
        sel = (zs >= hem_z) & (zs <= top_z)
        z_, y_ = zs[sel], prof[sel]
        return float(np.sum(np.hypot(np.diff(z_), np.diff(y_)))) + (top_z - z_.max()) + (z_.min() - hem_z)
    L_front = surf_len(fr) + p_front_adj * s
    L_back = surf_len(bk) + 0.008 * s
    ss = g["shoulder_slope"] + 0.004                 # measured shoulder slope (+ pad of the seam)
    ad = (g["shoulder_z"] - m["armpit"]) + ad_add + drop * 0.6
    y_top = Lb
    y_ua = y_top - ss - ad
    fnd = o.get("front_neck_drop", {"crew": 0.062, "scoop": 0.13, "v": 0.15, "shirt": 0.05}[neck]) * s
    bnd = o.get("back_neck_drop", 0.022) * s

    # waist suppression (woven shirts): the side seam curves in at the waist towards the measured
    # waist girth + ease instead of running straight from underarm to hem (a straight side seam lets
    # stiff wovens tent forward from the bust, F021)
    wsup = o.get("waist_shaping", 0.0)
    y_w = m["waist"] - hem_z

    def side_curve(xh, yh, xu, yu):
        if wsup <= 0 or not (yh < y_w < yu):
            return np.array([[xh, yh], [xu, yu]])
        x_lin = xh + (xu - xh) * (y_w - yh) / (yu - yh)
        x_w_body = (B.girth(m["waist"]) + o.get("waist_ease", 0.10)) / 4
        x_w = x_lin - wsup * max(0.0, x_lin - x_w_body)
        pts = np.array([[xh, yh], [x_w, y_w], [xu, yu]])
        # smooth: quadratic-like through the waist point
        t = np.linspace(0, 1, 16)
        seg1 = np.c_[np.interp(t, [0, 1], [xh, x_w]), np.interp(t, [0, 1], [yh, y_w])]
        seg2 = np.c_[np.interp(t, [0, 1], [x_w, xu]), np.interp(t, [0, 1], [y_w, yu])][1:]
        P = np.r_[seg1, seg2]
        for _ in range(6):                                  # relax the corner at the waist
            P[1:-1] = 0.5 * P[1:-1] + 0.25 * (P[:-2] + P[2:])
        return P

    def bodice(neck_drop, y_top, scoop=0.0):
        # cross-front is narrower than cross-back: the front armhole is scooped deeper (else the front
        # carries a pleat of excess from shoulder to underarm)
        y_ua = y_top - ss - ad
        neckc = bezier((nw, y_top), (nw, y_top - neck_drop * 0.55), (nw * 0.55, y_top - neck_drop), (0, y_top - neck_drop), 16)
        # dropped shoulders: past the acromion the shoulder line follows the arm down (A-pose arm ~40-45
        # deg) instead of continuing at the shoulder slope -- otherwise the seam end stands off the arm
        # as a stiff "horn" on oversized tees (bench b2)
        ext_drop = max(0.0, drop) * o.get("drop_slope", 0.75)
        y_sh = y_top - ss - ext_drop
        arm = bezier((hw, y_ua), (sw + (hw - sw) * 0.15 - scoop, y_ua + 0.004), (sw - scoop * 1.4, y_ua + ad * 0.35),
                     (sw, y_sh), 20)
        if o.get("shirttail"):
            # curved shirt-tail hem: dips at CF/CB, rises to the side seams
            dip, rise = o["shirttail"]
            hemc = bezier((0, -dip), (hw_hem * 0.55, -dip), (hw_hem * 0.85, rise * 0.2), (hw_hem, rise), 18)
        elif hw_hem > hw * 1.12 and hem_z < m["crotch"] - 0.02:
            # flared skirt: square the hem to the side seam. A straight hem on a flared panel makes the
            # bias side seam longer than CF/CB, the sides drop and the hem curls into a bell (dress s2).
            # Raise the side corner by the side seam's excess length (standard hem-squaring rule).
            y_hp = m["hip"] - hem_z
            dx_ = hw_hem - hw
            rise = math.hypot(dx_, y_hp) - y_hp
            hemc = bezier((0, 0), (hw_hem * 0.45, 0), (hw_hem * 0.85, rise * 0.35), (hw_hem, rise), 18)
        else:
            hemc = np.array([[0, 0], [hw_hem, 0]])
        half = [("hem_C", hemc),
                ("side", side_curve(hw_hem, hemc[-1, 1], hw, y_ua)),
                ("armhole", arm),
                ("shoulder", np.array([[sw, y_sh], [sw - max(0.0, drop), y_top - ss * (sw - max(0.0, drop) - nw) / max(sw - nw, 1e-6)], [nw, y_top]])
                 if drop > 0.005 else np.array([[sw, y_top - ss], [nw, y_top]])),
                ("neck" if split_neck else "neck_C", neckc)]
        return mirror_half(half)
    front = Panel("front", bodice(fnd, L_front, scoop=o.get("front_scoop", 0.012) * s))
    back = Panel("back", bodice(bnd, L_back, scoop=-0.004 * s))
    arm_len = polylen(front.seg("armhole_R")) + polylen(back.seg("armhole_R"))
    # sleeve block: width from upper arm + ease, cap height solved so cap length = armhole + ease
    # sleeve width from the largest true arm girth the sleeve passes (+ ease + the cloth solver's
    # collision clearance, which takes 2*pi*(distance) of circumference out of every tube)
    AG = g["arm_girth"]
    sim_clear = 2 * math.pi * 0.0045
    sel_ = (AG[:, 0] >= 0.02) & (AG[:, 0] <= 0.12)
    sw2 = (float(AG[sel_, 1].max()) + se + sim_clear) / 2
    girth_at = lambda t: float(np.interp(t, AG[:, 0], AG[:, 1]))
    L_sl = {"short": 0.19 * s, "elbow": 0.30 * s, "long": g["wrist_t"] + 0.035}[sleeve] + drop
    hem_half = sw2 * (0.92 if sleeve == "short" else 0.55 if sleeve == "long" else 0.8)
    cap_ease = o.get("cap_ease", 0.95 if fit != 'fitted' else 0.98)  # knit heads are eased *in* slightly

    # long-sleeve cuff opening from the wrist girth (+ ease by fit), not a fraction of the bicep:
    # once the bicep is widened for a low A-pose cap, a fractional hem turns into a bell sleeve
    arm = m["arms"]["L"]
    r_w = float(np.interp(g["wrist_t"], np.array(arm["arc"]), np.array(arm["radius"])))
    g["wrist_girth"] = girth_at(g["wrist_t"] - 0.01) if g["wrist_t"] - 0.01 < AG[-1, 0] else 2 * math.pi * r_w
    wrist_half = (g["wrist_girth"] + {"fitted": 0.035, "regular": 0.05, "relaxed": 0.07, "oversized": 0.09}[fit]) / 2

    def sleeve_segs(ch, sw2):
        # hem opening: the arm girth where the hem lands (+ ease share + solver clearance); a short
        # sleeve tapers only slightly, a long sleeve closes to the wrist
        t_hem = max(L_sl - ch - 0.01, 0.02)
        need = (girth_at(t_hem) + se * 0.6 + sim_clear) / 2
        if sleeve == "long":
            hem_half = max(min(sw2 * 0.8, wrist_half), (g["wrist_girth"] + sim_clear) / 2)
        else:
            hem_half = min(sw2, max(need, sw2 * 0.85))
        capR = bezier((sw2, L_sl - ch), (sw2 * 0.62, L_sl - ch + ch * 0.12), (sw2 * 0.42, L_sl), (0, L_sl), 20)
        return [("hem_C", np.array([[0, 0], [hem_half, 0]])),
                ("underarm", np.array([[hem_half, 0], [sw2, L_sl - ch]])),
                ("cap", capR[:, :2])]

    def solve_cap(sw2):
        lo, hi = 0.0, 0.25
        for _ in range(30):
            ch = 0.5 * (lo + hi)
            if 2 * polylen(sleeve_segs(ch, sw2)[2][1]) < arm_len * cap_ease:
                lo = ch
            else:
                hi = ch
        return 0.5 * (lo + hi)
    ch = solve_cap(sw2)
    # cap height for the *simulation pose*: with arms raised ~45 deg (A-pose) the deltoid needs far less
    # cap than a hanging arm; a tall cap stands up as a puff. Lower cap -> wider sleeve (action sleeve).
    min_cap = {"fitted": 0.06, "regular": 0.042, "relaxed": 0.035, "oversized": 0.028}[fit] * s
    max_cap = o.get("max_cap", 0.25)     # width comes from the arm; armhole depth is solved for the cap
    if "cap_height" in o:                 # experiment / spec override: exact cap height, width solved
        min_cap = max_cap = o["cap_height"] * s
    sw2_body = sw2
    if ch < min_cap and "cap_height" in o:
        # experiment override only: narrow the sleeve until the requested cap fits the armhole.
        # Production never narrows below the arm (F009): a low cap simply means a wider sleeve.
        lo_w, hi_w = 0.05, sw2
        for _ in range(30):
            mid = 0.5 * (lo_w + hi_w)
            if 2 * polylen(sleeve_segs(min_cap, mid)[2][1]) > arm_len * cap_ease:
                hi_w = mid
            else:
                lo_w = mid
        sw2 = 0.5 * (lo_w + hi_w)
        ch = min_cap
    if ch > max_cap:
        # cap too tall (sleeve narrower than the armhole wants): widen the sleeve instead
        lo_w, hi_w = sw2, sw2 * 2
        for _ in range(30):
            mid = 0.5 * (lo_w + hi_w)
            if 2 * polylen(sleeve_segs(max_cap, mid)[2][1]) < arm_len * cap_ease:
                lo_w = mid
            else:
                hi_w = mid
        sw2 = 0.5 * (lo_w + hi_w)
        ch = max_cap
    half = sleeve_segs(ch, sw2)
    lo = hi = ch
    # sleeve outline: hem (full), underarm_R, cap_R, cap_L, underarm_L
    mir = lambda p: np.c_[-p[:, 0], p[:, 1]]
    # PITCH / asymmetric cap: front and back armholes differ (front scooped, back longer & straighter),
    # so the cap top is moved sideways (delta) until each cap half matches its own armhole. A symmetric
    # cap put the cap top off the shoulder seam (twist + front-shoulder fold, F012). o["pitch"] adds a
    # forward/back shift (m) for arms that hang forward.
    fA = polylen(front.seg("armhole_R"))
    bA = polylen(back.seg("armhole_R"))
    y0, yt = L_sl - ch, L_sl

    def cap_halves(dl):
        cR = bezier((sw2, y0), (dl + (sw2 - dl) * 0.62, y0 + ch * 0.12), (dl + (sw2 - dl) * 0.42, yt), (dl, yt), 20)
        wl = sw2 + dl
        cL = bezier((dl, yt), (dl - wl * 0.42, yt), (dl - wl * 0.62, y0 + ch * 0.12), (-sw2, y0), 20)
        return cR, cL
    lo_d, hi_d = -0.6 * sw2, 0.6 * sw2
    target = fA / (fA + bA)
    for _ in range(30):
        dl = 0.5 * (lo_d + hi_d)
        cR, cL = cap_halves(dl)
        fr_ = polylen(cR) / (polylen(cR) + polylen(cL))
        if fr_ > target:
            lo_d = dl            # front half too long -> move top toward the front (+u)
        else:
            hi_d = dl
    dl = 0.5 * (lo_d + hi_d) + o.get("pitch", 0.0)
    capR_, capL_ = cap_halves(dl)
    segs = [("hem", np.r_[mir(half[0][1])[::-1], half[0][1][1:]]),
            ("underarm_R", half[1][1]), ("cap_R", capR_),
            ("cap_L", capL_), ("underarm_L", mir(half[1][1])[::-1])]
    sleeves = [Panel("sleeve_L", segs), Panel("sleeve_R", [(n, p.copy()) for n, p in segs])]
    info = {"hem_z": hem_z, "top_z": top_z, "L": Lb, "L_front": L_front, "L_back": L_back, "half_width": hw, "sleeve_len": L_sl,
            "cap_height": 0.5 * (lo + hi), "armhole": arm_len, "fit": fit,
            "sleeve_bicep": 2 * sw2, "sleeve_hem": 2 * float(np.abs(half[0][1][:, 0]).max()),
            "cap_len": polylen(capR_) + polylen(capL_), "shoulder_x": sw, "_arm_girth": AG,
            "cap_top_shift": dl, "armhole_front": fA, "armhole_back": bA}
    if o.get("sleeveless"):
        return [front, back], info
    return [front, back] + sleeves, info


# ------------------------------------------------------------------ arrangement
def arrange_top(B, panels, info, gap=0.03):
    m = B.m
    cx = m["cx"]
    front, back = panels[:2]
    sleeves_ = [(q, k) for q, k in zip(panels[2:4], ("L", "R"))]
    hem_z = info["hem_z"]

    def torso_map(which):
        Lp = info["L_front"] if which == "front" else info["L_back"]
        k = 1.0                                       # true length; the top starts above the shoulder line

        def f(V):
            out = np.zeros((len(V), 3))
            zs = hem_z + V[:, 1] * k
            for zq in np.unique(np.round(zs, 3)):
                sel = np.round(zs, 3) == zq
                z_body = min(zq, m["neck"] - 0.01)
                hull = B.slice_hull(z_body)
                if hull is None:
                    hull = B.slice_hull(m["bust"])
                x = V[sel, 0]
                w = max(np.abs(V[:, 0]).max(), 1e-6)
                R, s = ring_param(hull, gap, start=which, centre_x=B.m["cx"])
                half = s[-1] / 2
                if half < 2 * w:
                    # never start compressed (it freezes into micro-buckles): grow the arrangement
                    # ring until the panel fits, the fabric then falls in under gravity
                    R, s = ring_param(hull, gap + (2 * w - half) / math.pi, start=which, centre_x=B.m["cx"])
                    half = s[-1] / 2
                ratio = min(1.0, (half * 0.995) / (2 * w))
                arc = x * ratio                          # both rings run toward +x first: _R panels sit at +x
                p = ring_point(R, s, arc)
                out[sel, 0], out[sel, 1], out[sel, 2] = p[:, 0], p[:, 1], zq
            return out
        return f
    front.place = torso_map("front")
    back.place = torso_map("back")

    for panel, key in sleeves_:
        a = m["arms"][key]
        C = np.array(a["centerline"])
        arc = np.array(a["arc"])
        rad = np.array(a["radius"])
        side = 1 if key == "L" else -1

        def sleeve_map(V, C=C, arc=arc, rad=rad, side=side, ch=info["cap_height"], panel=panel,
                       AGa=info["_arm_girth"]):
            Lsl = V[:, 1].max()
            hem_w = float(np.abs(panel.seg("hem")[:, 0]).max())
            top_w = float(np.abs(panel.seg("cap_R")[:, 0]).max())
            # cap/underarm corners at the armpit level of the arm axis; the cap rises up the axis
            # (beyond its start) over the shoulder joint
            t = 0.03 + ((Lsl - ch) - V[:, 1]) * 1.0
            out = np.zeros((len(V), 3))
            d0 = C[min(2, len(C) - 1)] - C[0]
            d0 /= np.linalg.norm(d0)
            for i in range(len(V)):
                ti = t[i]
                if ti <= 0:
                    c = C[0] + d0 * ti
                    ax = d0
                    r = rad[0]
                else:
                    j = int(np.clip(np.searchsorted(arc, ti) - 1, 0, len(C) - 2))
                    f = (ti - arc[j]) / max(arc[j + 1] - arc[j], 1e-9)
                    c = C[j] + (C[j + 1] - C[j]) * min(f, 1.5)
                    ax = (C[j + 1] - C[j]) / max(np.linalg.norm(C[j + 1] - C[j]), 1e-9)
                    r = rad[j] + (rad[j + 1] - rad[j]) * min(f, 1)
                up = np.array([0, 0, 1.0]) - ax * ax[2]
                up /= np.linalg.norm(up) + 1e-9
                sd = np.cross(ax, up) * side
                # closed tube from the start: the row's half-width maps to +-pi (a too-large
                # arrangement radius would leave the underarm seam open by ~2r)
                hw_row = np.interp(V[i, 1], [0.0, Lsl - ch], [hem_w, top_w]) if V[i, 1] < Lsl - ch else top_w
                # true circumference: the tube is laid at exactly the pattern width (old code used the
                # p90 'radius' + gap and started sleeves ~40 % stretched, which jersey never recovered
                # from - F010); only if the pattern is smaller than the arm is it opened to clear it
                r_true = float(np.interp(max(ti, 0.0), AGa[:, 0], AGa[:, 1])) / (2 * math.pi)
                Rp = max(hw_row / math.pi, r_true + 0.004)
                th = math.pi * V[i, 0] / max(hw_row, 1e-6)
                out[i] = c + Rp * (math.cos(th) * up + math.sin(th) * sd)
            return out

        # lofted placement: the cap edge is laid exactly onto the armhole loop (by arclength: front
        # underarm -> shoulder -> back underarm), and the sleeve body blends from that loop into the
        # arm cylinder over ~7 cm. Seam edges start sewn and nothing starts stretched or compressed.
        def loft_map(V, side=side, panel=panel, cyl=sleeve_map, C=C):
            Q = cyl(V)
            cap = np.r_[panel.seg("cap_R"), panel.seg("cap_L")[1:]]   # front corner -> top -> back corner
            ca = np.r_[0, np.cumsum(np.linalg.norm(np.diff(cap, axis=0), axis=1))]
            o = np.argsort(cap[:, 0])                       # u decreases along the cap
            capy = lambda u: np.interp(u, cap[o, 0], cap[o, 1])
            u, v = V[:, 0], V[:, 1]
            g = np.interp(u, cap[o, 0], ca[o]) / ca[-1]     # 0 at the front corner, 1 at the back
            fr = front.place(front.seg("armhole_R")); fl = front.place(front.seg("armhole_L"))
            br = back.place(back.seg("armhole_R")); bl = back.place(back.seg("armhole_L"))
            fa = fr if np.sign(fr[:, 0].mean() - cx) == side else fl
            ba = br if np.sign(br[:, 0].mean() - cx) == side else bl
            if fa[0, 2] > fa[-1, 2]:
                fa = fa[::-1]                                 # underarm -> shoulder
            if ba[0, 2] > ba[-1, 2]:
                ba = ba[::-1]
            loop = np.r_[fa, ba[::-1][1:]]                    # front underarm -> shoulder -> back underarm
            la = np.r_[0, np.cumsum(np.linalg.norm(np.diff(loop, axis=0), axis=1))]
            la /= la[-1]
            A = np.c_[[np.interp(g, la, loop[:, k]) for k in range(3)]].T
            d0 = C[min(2, len(C) - 1)] - C[0]
            d0 /= np.linalg.norm(d0)
            d = np.maximum(capy(u) - v, 0.0)
            # push the loop point outward from the arm axis a little (seam allowance stand-off)
            w = np.clip(d / 0.07, 0, 1)
            w = w * w * (3 - 2 * w)
            P = A + d0[None, :] * d[:, None]
            return P * (1 - w)[:, None] + Q * w[:, None]
        panel.place = loft_map


SEAMS_TOP = [("front", "side_R", "back", "side_R"), ("front", "side_L", "back", "side_L"),
             ("front", "shoulder_R", "back", "shoulder_R"), ("front", "shoulder_L", "back", "shoulder_L"),
             ("sleeve_L", "underarm_R", "sleeve_L", "underarm_L"),
             ("sleeve_R", "underarm_R", "sleeve_R", "underarm_L")]
# sleeve caps -> armholes: which cap half meets the front is decided by distance after arrangement
CAP_PAIRS = [("sleeve_L", "armhole_R", +1), ("sleeve_R", "armhole_L", -1)]


# ------------------------------------------------------------------ assemble + sew
def _outward(B, pts):
    """Approximate outward direction from the body at points: away from the nearest limb/torso axis
    (horizontal for torso and legs, radial from the arm axis for sleeves)."""
    P = B.P
    out = np.zeros_like(pts)
    m = B.m
    from mathutils import Vector
    bvh = B.bvh()
    for i, q in enumerate(pts):
        loc, nrm, _, _ = bvh.find_nearest(Vector(q))
        out[i] = np.array(nrm) if loc is not None else np.array([q[0] - m["cx"], 0, 0])
    return out


def _attach_panels(V, puv, pid, panels, pairs, attach, keep=0.85):
    """Pre-sewn placement (what a pattern maker does by pinning before stitching): the listed panels
    are moved so their seam edges start almost on their partners; the displacement is spread into the
    panel with a smooth pattern-space falloff. Removes the large gaps that make sleeve caps crumple."""
    V = V.copy()
    names = [p.name for p in panels]
    for pname, radius in attach.items():
        k = names.index(pname)
        src, dlt = [], []
        for (pa, sa), (pb, sb), pr in pairs:
            for a, b in pr:
                if pid[a] == k and pid[b] != k:
                    src.append(a); dlt.append(V[b] - V[a])
                elif pid[b] == k and pid[a] != k:
                    src.append(b); dlt.append(V[a] - V[b])
        if not src:
            continue
        src = np.array(src)
        dlt = np.array(dlt) * keep
        idx = np.nonzero(pid == k)[0]
        Q = puv[idx]
        S = puv[src]
        D = np.linalg.norm(Q[:, None, :] - S[None, :, :], axis=2)
        w = 1.0 / (D ** 2 + 1e-5) ** 2
        mv = (w[:, :, None] * dlt[None]).sum(1) / w.sum(1)[:, None]
        t = np.clip(D.min(1) / radius, 0, 1)
        fall = 1 - t * t * (3 - 2 * t)
        V[idx] += mv * fall[:, None]
    return V


def build_garment(name, panels, seams, B, h=0.012, seed=1, attach=None):
    """Mesh panels, place them, create one object with sewing edges. Returns (obj, data)."""
    rng = np.random.default_rng(seed)
    # equal vertex counts on partner seams (longer side gathers its excess as ease)
    for pa, sa, pb, sb in seams:
        A = next(p for p in panels if p.name == pa)
        Bp = next(p for p in panels if p.name == pb)
        n = max(2, int(round(max(polylen(A.seg(sa)), polylen(Bp.seg(sb))) / h)) + 1)
        A.counts[sa] = n
        Bp.counts[sb] = n
    verts, faces, uv, pid, puv = [], [], [], [], []
    seg_global = {}
    for k, p in enumerate(panels):
        V2, T, seg_idx, nb = mesh_panel(p, h, rng)
        V3 = p.place(V2)
        # every panel must face outward with its right side out. A panel drafted as seen from the
        # front but wrapped onto the back is seen mirrored from outside (wrong side out): flip its
        # winding and mirror its grain u so the weave/twill reads correctly on the outside.
        tri = V3[T]
        fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        fc = tri.mean(1)
        out_dir = _outward(B, fc)
        flip = float((np.einsum("ij,ij->i", fn, out_dir)).sum()) < 0
        if flip:
            T = T[:, ::-1].copy()
        p.flipped = flip
        off = len(verts)
        verts.extend(V3.tolist())
        uv.extend((V2 * np.array([-1.0 if flip else 1.0, 1.0])).tolist())
        puv.extend(V2.tolist())
        pid.extend([k] * len(V2))
        faces.extend((T + off).tolist())
        for sname, idx in seg_idx.items():
            seg_global[(p.name, sname)] = [i + off for i in idx]
    V = np.array(verts)
    sew = []
    pairs = []
    for pa, sa, pb, sb in seams:
        ia, ib = seg_global[(pa, sa)], seg_global[(pb, sb)]
        if len(ia) != len(ib):
            continue
        d_fwd = np.linalg.norm(V[ia] - V[ib], axis=1).sum()
        d_rev = np.linalg.norm(V[ia] - V[ib[::-1]], axis=1).sum()
        if d_rev < d_fwd:
            ib = ib[::-1]
        for a, b in zip(ia, ib):
            if a != b:
                sew.append((a, b))
        pairs.append(((pa, sa), (pb, sb), list(zip(ia, ib))))
    if attach:
        V = _attach_panels(V, np.array(puv), np.array(pid), panels, pairs, attach)
    me = bpy.data.meshes.new(name)
    me.from_pydata(V.tolist(), [tuple(e) for e in sew], faces)
    me.update()
    uvl = me.uv_layers.new(name="grain")
    for poly in me.polygons:
        for li in poly.loop_indices:
            vi = me.loops[li].vertex_index
            uvl.data[li].uv = uv[vi]
    pa_ = me.attributes.new("panel", "INT", "POINT")
    pa_.data.foreach_set("value", np.array(pid, np.int32))
    uva = np.array(puv, np.float32)
    for nm_, col_ in (("pu", 0), ("pv", 1)):           # pattern coords survive welding (point attrs)
        a_ = me.attributes.new(nm_, "FLOAT", "POINT")
        a_.data.foreach_set("value", uva[:, col_].copy())
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob["_bh_layered"] = any(o.name.startswith("_bh_layer_") for o in bpy.data.objects) or \
        getattr(B, "layer_gap", 0.0) > 0
    return ob, {"pairs": pairs, "seg": seg_global, "sew_edges": len(sew), "uv": np.array(uv), "pid": np.array(pid)}


def sew_simulate(ob, B, mech, frames=115, sew_frames=55, collider_obj=None, quality=10, pin_idx=None,
                 callback=None, mass_scale=1.0, stiff_scale=1.0, stiff_group=None, shrink=None,
                 bend_group=None, max_quality=45):
    """Sewing-spring cloth simulation: gravity off while the seams close, then on to settle."""
    sc = bpy.context.scene
    gsm, ten, comp, shear, bend, fric, damp, thick, kind = mech
    collider = collider_obj or B.obj
    col = collider.modifiers.get("Collision") or collider.modifiers.new("Collision", "COLLISION")
    # layer_gap: an outer layer built "push" style (no stand-ins) keeps clear of the worn layers
    # by a thicker body shell; _resolve_layers then lifts it exactly onto them (F022)
    collider.collision.thickness_outer = 0.0025 + getattr(B, "layer_gap", 0.0)
    collider.collision.thickness_inner = 0.006
    collider.collision.cloth_friction = fric
    cl = ob.modifiers.new("Cloth", "CLOTH")
    s = cl.settings
    # stiff cloth needs more sub-steps or it tunnels through colliders (E002/F017)
    # budget: bending stable at quality q is ~50*(q/10)^2 (E002/F017); clamp bend to the budget
    bend = min(bend, 50.0 * (max_quality / 10.0) ** 2)
    s.bending_stiffness = bend
    s.quality = int(min(max_quality, max(quality, 10 * math.sqrt(max(bend, 1e-3) / 50.0))))
    # mass per vertex from areal density (kg/m^2 * area / verts); Blender expects kg per vertex
    area = sum(p.area for p in ob.data.polygons)
    # Blender's cloth presets are calibrated per vertex at ~1 cm resolution (cotton: 0.3, 15, 0.5);
    # scale mass with areal density relative to a 160 g/m^2 jersey
    s.mass = 0.15 * gsm / 160.0 * mass_scale
    s.tension_stiffness = ten * stiff_scale
    s.compression_stiffness = comp * stiff_scale
    s.shear_stiffness = shear * stiff_scale
    s.bending_stiffness = bend
    s.bending_model = "ANGULAR"
    if stiff_group:
        # per-region tension (e.g. elastic rib collar recovering on a jersey body): weight 1 -> max
        gname, mult = stiff_group
        s.vertex_group_structural_stiffness = gname
        s.tension_stiffness_max = ten * stiff_scale * mult
        s.compression_stiffness_max = comp * stiff_scale * mult
    s.tension_damping = damp
    s.compression_damping = damp
    s.shear_damping = damp
    s.air_damping = 1.0
    s.use_sewing_springs = True
    s.sewing_force_max = 40.0
    if pin_idx is not None and len(pin_idx):
        vg = ob.vertex_groups.new(name="pin")
        vg.add([int(i) for i in pin_idx], 1.0, "REPLACE")
        s.vertex_group_mass = "pin"
    cs = cl.collision_settings
    cs.collision_quality = 4
    cs.distance_min = 0.0025
    cs.friction = fric
    # self-collision: without it sleeve caps and gathered ease pass through themselves and crumple
    cs.use_self_collision = True
    cs.self_distance_min = 0.002
    cs.self_friction = 3.0
    cl.point_cache.frame_start = 1
    cl.point_cache.frame_end = frames
    sc.frame_start, sc.frame_end = 1, frames
    if bend_group:
        # interfaced/pressed regions (collars, cuffs, waistbands): bending rest shape = the mesh as
        # built (the collar is built folded), so extra bending stiffness holds the pressed roll line
        gname, mult = bend_group
        s.vertex_group_bending = gname
        s.bending_stiffness_max = bend * mult
    if shrink:
        # elastic recovery: the garment is sewn at zero ease, then its rest lengths shrink by `amount`
        # (negative ease) after the seams have closed - a stretch knit gripping the body. Cutting the
        # panels small instead made the stretched tube squeeze itself off the legs (F015).
        amount, f0, f1 = shrink
        s.shrink_min = 0.0
        s.keyframe_insert("shrink_min", frame=f0)
        s.shrink_min = amount
        s.keyframe_insert("shrink_min", frame=f1)
    if bend > 2.0:
        # stiff textiles cannot be pulled shut by sewing springs (leather/denim seams stayed open by
        # 14-20 mm): sew with a soft bending, then ramp to the calibrated stiffness once seams closed
        s.bending_stiffness = min(bend, 1.0)
        s.keyframe_insert("bending_stiffness", frame=sew_frames - 10)
        s.bending_stiffness = bend
        s.keyframe_insert("bending_stiffness", frame=sew_frames + 15)
    if comp > 5.0:
        # buckling-resistant sheets (leather) must still ease a sleeve cap in while sewing
        s.compression_stiffness = 1.0
        s.keyframe_insert("compression_stiffness", frame=sew_frames - 10)
        s.compression_stiffness = comp
        s.keyframe_insert("compression_stiffness", frame=sew_frames + 15)
    ew = s.effector_weights
    ew.gravity = 0.0
    ew.keyframe_insert("gravity", frame=1)
    ew.keyframe_insert("gravity", frame=sew_frames)
    ew.gravity = 1.0
    ew.keyframe_insert("gravity", frame=sew_frames + 12)
    X0 = np.array([v.co[:] for v in ob.data.vertices])
    lo, hi = X0.min(0) - 0.3, X0.max(0) + 0.3
    for f in range(1, frames + 1):
        sc.frame_set(f)
        if callback is not None:
            callback(f, ob)
    dg = bpy.context.evaluated_depsgraph_get()
    Y = np.array([v.co[:] for v in ob.evaluated_get(dg).data.vertices])
    stable = bool(np.all(Y >= lo) and np.all(Y <= hi))
    with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
        bpy.ops.object.modifier_apply(modifier=cl.name)
    sc.frame_set(1)
    collider.modifiers.remove(col)
    return {"stable": stable}


def weld_seams(ob, data, tol=0.02, press=4):
    """Merge sewn vertex pairs (midpoint) and drop the sewing edges -> one manifold garment."""
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    gaps = []
    targetmap = {}
    report = {}
    for (pa, sa), (pb, sb), pr in data["pairs"]:
        gs = []
        for a, b in pr:
            if a == b:
                continue
            va, vb = bm.verts[a], bm.verts[b]
            gaps.append((va.co - vb.co).length)
            gs.append(gaps[-1])
        if gs:
            report[f"{pa}.{sa}|{pb}.{sb}"] = (round(float(np.mean(gs)) * 1000, 1), round(float(np.max(gs)) * 1000, 1))
    for _, _, pr in data["pairs"]:
        for a, b in pr:
            if a == b:
                continue
            va, vb = bm.verts[a], bm.verts[b]
            mid = (va.co + vb.co) / 2
            va.co = mid
            vb.co = mid
            targetmap[vb] = va
    loose = [e for e in bm.edges if not e.link_faces]
    bmesh.ops.delete(bm, geom=loose, context="EDGES")
    # chains (a<-b, b<-c) must resolve to one target
    def root(v):
        seen = set()
        while v in targetmap and v not in seen:
            seen.add(v)
            v = targetmap[v]
        return v
    tm = {v: root(t) for v, t in targetmap.items() if root(t) is not v}
    keep = {root(t) for t in targetmap.values()}
    bmesh.ops.weld_verts(bm, targetmap=tm)
    # press the seams: a sewn seam is ironed flat, so the zig-zag left by joining two differently
    # triangulated panel edges is relaxed (seam line + its 1-ring, boundary verts untouched)
    seam = [v for v in keep if v.is_valid and not v.is_boundary]
    ring = {n for v in seam for e in v.link_edges for n in (e.other_vert(v),) if not n.is_boundary}
    for it in range(press):
        bmesh.ops.smooth_vert(bm, verts=seam, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
        bmesh.ops.smooth_vert(bm, verts=list(ring - set(seam)), factor=0.25,
                              use_axis_x=True, use_axis_y=True, use_axis_z=True)
    bm.to_mesh(me)
    bm.free()
    me.update()
    g = np.array(gaps) if gaps else np.zeros(1)
    return {"seam_report": {k: v for k, v in report.items() if v[0] > 3.0},
            "seam_gap_mean_mm": round(float(g.mean()) * 1000, 2), "seam_gap_max_mm": round(float(g.max()) * 1000, 2),
            "seams_closed": bool(np.percentile(g, 95) < tol)}


def seam_fields(ob, seam_names):
    """Per-vertex signed geodesic distance to each named seam family (+ on the first panel's side)."""
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    pid = np.array([d.value for d in me.attributes["panel"].data])
    out = {}
    for fam, (verts_a, side_panels) in seam_names.items():
        seeds = [bm.verts[i] for i in verts_a if i < len(bm.verts)]
        dist = CL._hem_distance(bm, max_d=0.03, seeds=seeds)
        d = np.array([dist[v] for v in bm.verts])
        sign = np.where(np.isin(pid, side_panels), 1.0, -1.0)
        out[fam] = np.where(d < 9, d * sign, 1.0).astype(np.float32)
    bm.free()
    return out


@command(mutates=True)
def pattern_garment(body, kind="tee", fit="regular", fabric=None, color=None, name=None, params=None):
    """Construct a garment from sewn pattern panels (see module doc). kind: tee | longsleeve |
    sweatshirt | trousers | shorts | skirt | hoodie. Returns build + seam-closure diagnostics."""
    from . import pattern_drafts as PD
    body_obj = _obj(body)
    p = params or {}
    # layering: garments already worn collide with this one (outer layer drapes over inner). The
    # cloth collides with light stand-ins (base meshes, no subdivision; thickness via the collision
    # shell); after welding the exact evaluated layers are cleared by CL._resolve_layers.
    worn = [o for o in bpy.data.objects if o.type == "MESH" and o.get("bh_garment") == body_obj.name] \
        if p.get("layer", True) else []
    # stiff/outer garments (jackets) built over stand-ins jammed and crumpled (F022): the seams can't
    # close while the cloth is pinned between two colliders. "push" mode sews against a thickened
    # body shell instead and lifts onto the worn layers afterwards.
    collide = p.get("layer_collide", kind not in ("jacket",))
    stand = []
    for o in (worn if collide else []):
        # only the garment body collides during the drape: its sewn-on parts (bands 1-2 mm proud,
        # belt loops, buttons, rivets) snagged the cloth into ridges; _resolve_layers clears them after
        for src in [o]:
            me_c = src.data.copy()
            st = bpy.data.objects.new("_bh_layer_" + src.name, me_c)
            st.matrix_world = src.matrix_world.copy()
            bpy.context.scene.collection.objects.link(st)
            st.modifiers.new("Collision", "COLLISION")
            st.collision.thickness_outer = 0.003
            st.collision.cloth_friction = 0.6
            st.hide_render = True
            stand.append(st)
    p["_layered"] = bool(worn)
    try:
        with CL._NoMask(body_obj):
            B = Body(body_obj)
            # push mode arranges on the bare body: panels arranged over the worn layers' hulls start
            # with seam gaps too wide for a stiff textile to close (sleeves stayed unsewn, F022)
            if collide:
                B.add_layers(worn)
            elif worn:
                # the worn layers then conform under it (CL._conform_under) and it is lifted onto them
                B.layer_gap = float(p.get("layer_gap", 0.005))
            # opt-in measured layering allowance (adds the full hull growth -- too much for loose
            # shirts under fitted jackets, which compress them; tried in F022, off by default)
            if worn and not collide and p.get("layer_ease"):
                BL = Body(body_obj)
                BL.add_layers(worn)
                m_ = B.m
                add = {k: max(0.0, BL.girth(m_[k]) - B.girth(m_[k])) + 2 * math.pi * B.layer_gap
                       for k in ("bust", "waist", "hip")}
                p["_layer_ease"] = add
            res = PD.make(kind, B, fit, fabric, color, name or kind.capitalize(), p)
    finally:
        for st in stand:
            me_c = st.data
            bpy.data.objects.remove(st)
            bpy.data.meshes.remove(me_c)
    res["layered_over"] = [o.name for o in worn]
    if p.get("_layer_ease"):
        res["layer_ease_mm"] = {k: round(v * 1000, 1) for k, v in p["_layer_ease"].items()}
    if p.get("mask_body", True) and res.get("_covered") is not None:
        res["masked_body_verts"] = CL._mask_covered(body_obj, res["_covered"])
    res.pop("_covered", None)
    return res
