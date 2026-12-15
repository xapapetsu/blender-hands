"""Garment construction details (knowledge/clothing_study.md §2, §3, §9):

  grain UVs       u = arc length around the body/limb from the centre front (or sleeve top),
                  v = length along it (metres). Weave, knit wales, twill and stitch dashes follow the
                  fabric grain instead of world axes.
  seam fields     signed distance fields for every construction line of a garment type: side and
                  shoulder seams, set-in or dropped armscye, underarm sleeve seam, in/outseams, rises,
                  jeans fly, front scoop pockets, back pockets, yoke.
  folds           slack folds (gravity-aligned, scaled by how far fabric stands off the body),
                  tension folds radiating from stress points (armpits, crotch, bust-to-armpit drag
                  lines), compression folds (back-of-knee honeycombs, ankle/wrist stacking).
  convexity       per-vertex curvature: fold valleys darken, denim ridges abrade lighter, spandex
                  whitens where it stretches.
  bands           waistbands, underbands, cuffs and collars as separate, thicker sewn-on pieces.
  hardware        belt loops, shank button and rivets on jeans.
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector, noise
from mathutils.bvhtree import BVHTree

TOPS_SLEEVED = ("tshirt", "tee_fitted", "longsleeve", "bodysuit")
TOPS = TOPS_SLEEVED + ("tank", "swimsuit", "sports_bra", "bikini_top", "bra")
BOTTOMS = ("leggings", "tights", "jeans_skinny", "pants_fitted", "shorts", "briefs", "bikini_bottom")

# hem construction per garment: (turned-hem width m, stitch style)
HEMS = {
    "tshirt": (0.018, "coverstitch"), "tee_fitted": (0.016, "coverstitch"), "longsleeve": (0.015, "coverstitch"),
    "tank": (0.012, "coverstitch"), "leggings": (0.012, "coverstitch"), "tights": (0.0, "none"),
    "jeans_skinny": (0.013, "single"), "pants_fitted": (0.02, "blind"), "shorts": (0.016, "single"),
    "swimsuit": (0.008, "binding"), "briefs": (0.008, "binding"), "bikini_bottom": (0.008, "binding"),
    "bikini_top": (0.008, "binding"), "sports_bra": (0.01, "coverstitch"), "bra": (0.006, "binding"),
    "socks": (0.0, "none"), "bodysuit": (0.01, "coverstitch"),
}
# seam stitch style per garment family
SEAM_STYLE = {"jersey": "overlock", "rib": "overlock", "cotton_knit": "overlock", "spandex": "flatlock",
              "swim": "overlock", "denim": "felled", "twill": "felled", "satin": "plain", "sheer": "plain",
              "crepe": "overlock", "nylon": "plain"}


# ---------------------------------------------------------------- regions and frames
def arm_frames(Q, m):
    """Per vertex: is_arm, t (arc length), centreline point c, axis a, side index (+1 L / -1 R)."""
    n = len(Q)
    is_arm = np.zeros(n, bool)
    t = np.full(n, -1.0)
    C = np.zeros((n, 3))
    A = np.zeros((n, 3))
    side_of = np.zeros(n, int)
    cx = m["cx"]
    for key, a in m.get("arms", {}).items():
        side = 1 if key == "L" else -1
        CL = np.array(a["centerline"])
        R = np.array(a["radius"])
        arc = np.array(a["arc"])
        idx = np.nonzero(np.sign(Q[:, 0] - cx) == side)[0]
        P = Q[idx]
        bd = np.full(len(P), 9.0)
        bt = np.zeros(len(P))
        br = np.zeros(len(P))
        bc = np.zeros((len(P), 3))
        ba = np.zeros((len(P), 3))
        for i in range(len(CL) - 1):
            p0, p1 = CL[i], CL[i + 1]
            v = p1 - p0
            ll = max(v @ v, 1e-9)
            s = np.clip(((P - p0) @ v) / ll, 0, 1)
            proj = p0 + np.outer(s, v)
            dd = np.linalg.norm(P - proj, axis=1)
            better = dd < bd
            bd[better] = dd[better]
            bt[better] = arc[i] + s[better] * (arc[i + 1] - arc[i])
            br[better] = R[i] + s[better] * (R[i + 1] - R[i])
            bc[better] = proj[better]
            ba[better] = v / math.sqrt(ll)
        lateral = (P[:, 0] - cx) * side > abs(a["shoulder"][0] - cx) - 0.015
        # garments stand off the arm: allow a looser radius than the body test
        sel = (bd < np.maximum(br * 1.5, 0.03) + 0.04) & ((bt > 0.03) | lateral)
        is_arm[idx[sel]] = True
        t[idx[sel]] = bt[sel]
        C[idx[sel]] = bc[sel]
        A[idx[sel]] = ba[sel]
        side_of[idx[sel]] = side
    return is_arm, t, C, A, side_of


def regions(X, m):
    """Classify garment vertices: 0 torso, 1 leg L, -1 leg R, 2 arm. Returns labels + arm frames."""
    is_arm, t, C, A, side_of = arm_frames(X, m)
    lab = np.zeros(len(X), int)
    legs = (X[:, 2] < m["crotch"] + 0.004) & ~is_arm
    lab[legs] = np.where(X[legs, 0] >= m["cx"], 1, -1)
    lab[is_arm] = 2
    return lab, (is_arm, t, C, A, side_of)


def grain_coords(X, m, lab, arm):
    """(u, v, circumference) per vertex in metres. Torso/legs: u = signed arc length from the
    centre front (wrap at centre back / back of leg), v = height. Sleeves: u = arc length from the
    sleeve top (wrap at the underarm seam), v = distance along the arm."""
    is_arm, t, C, A, side_of = arm
    u = np.zeros(len(X))
    v = X[:, 2].copy()
    circ = np.ones(len(X))
    theta = np.zeros(len(X))
    # per-slice centre and radius, then *smoothed along the height*: raw per-slice values jitter
    # from slice to slice and the grain (and every texture on it) ripples horizontally
    zb = np.round(X[:, 2] / 0.01).astype(int)
    for L in (0, 1, -1):
        sel_l = lab == L
        if sel_l.sum() < 10:
            continue
        bins = np.unique(zb[sel_l])
        xc_b, yc_b, r_b, ok_b = [], [], [], []
        for b in bins:
            s = sel_l & (zb == b)
            xs, ys = X[s, 0], X[s, 1]
            if s.sum() < 3:
                xc_b.append(0.0); yc_b.append(0.0); r_b.append(0.0); ok_b.append(False)
                continue
            xc = m["cx"] if L == 0 else 0.5 * (xs.min() + xs.max())
            yc = 0.5 * (ys.min() + ys.max())
            xc_b.append(xc); yc_b.append(yc)
            r_b.append(float(np.median(np.hypot(xs - xc, ys - yc)))); ok_b.append(True)
        ok_b = np.array(ok_b)
        zc = bins * 0.01
        arrs = []
        for arr in (np.array(xc_b), np.array(yc_b), np.array(r_b)):
            if ok_b.sum() >= 2:
                arr = np.interp(zc, zc[ok_b], arr[ok_b])
            k = np.exp(-0.5 * (np.arange(-8, 9) / 4.0) ** 2)
            k /= k.sum()
            pad = np.pad(arr, 8, mode="edge")
            arrs.append(np.convolve(pad, k, "same")[8:-8])
        xcs, ycs, rs = arrs
        zz = X[sel_l, 2]
        xc_v = np.interp(zz, zc, xcs)
        yc_v = np.interp(zz, zc, ycs)
        r_v = np.interp(zz, zc, rs)
        th = np.arctan2(X[sel_l, 0] - xc_v, -(X[sel_l, 1] - yc_v))
        theta[sel_l] = th
        u[sel_l] = th * r_v
        circ[sel_l] = 2 * math.pi * r_v
    if is_arm.any():
        idx = np.nonzero(is_arm)[0]
        a = A[idx]
        d = X[idx] - C[idx]
        up = np.array([0.0, 0.0, 1.0])
        upp = up - a * (a @ up)[:, None]
        upp /= np.linalg.norm(upp, axis=1, keepdims=True) + 1e-9
        sd = np.cross(a, upp)
        th = np.arctan2(np.einsum("ij,ij->i", d, sd), np.einsum("ij,ij->i", d, upp))
        r = np.linalg.norm(d - a * np.einsum("ij,ij->i", d, a)[:, None], axis=1)
        rm = np.median(r) if len(r) else 0.05
        theta[idx] = th
        u[idx] = th * rm
        v[idx] = -t[idx]                              # along the arm, increasing toward the cuff downwards
        circ[idx] = 2 * math.pi * rm
    return u, v, circ, theta


def write_grain_uv(bm, u, v, circ, name="grain"):
    """UV layer in metres; faces that straddle the wrap get the short way round."""
    uvl = bm.loops.layers.uv.get(name) or bm.loops.layers.uv.new(name)
    bm.verts.index_update()
    for f in bm.faces:
        ids = [l.vert.index for l in f.loops]
        us = np.array([u[i] for i in ids])
        c = max(circ[i] for i in ids)
        if us.max() - us.min() > 0.5 * c:
            us = np.where(us < 0, us + c, us)
        for l, uu, i in zip(f.loops, us, ids):
            l[uvl].uv = (uu, v[i])
    return uvl


# ---------------------------------------------------------------- seams
def seam_fields(X, m, kind, lab, arm, theta, u, v, feats, drop_shoulder=0.0):
    """Signed distance fields (m) for the construction lines of this garment type."""
    is_arm, t, C, A, side_of = arm
    s = m["height"] / 1.65
    BIG = 1.0
    out = {}
    cx = m["cx"]
    x, z = X[:, 0] - cx, X[:, 2]
    r_loc = np.abs(u) / np.maximum(np.abs(theta), 1e-3)          # local radius
    torso = lab == 0
    legs = np.abs(lab) == 1
    ztop = z.max()
    wb = feats.get("waistband", 0.0) or 0.0
    zb_seam = ztop - wb
    # side seams (and shoulder seams above the armpit): theta = +-90 deg on the torso
    side = (np.abs(theta) - math.pi / 2) * r_loc
    if kind in TOPS or kind in BOTTOMS:
        out["side_sdf"] = np.where(torso, side, BIG)
        if legs.any():
            # leg seams: outseam (plain, overlocked) and inseam (felled on jeans) are different seams
            outer = legs & (theta * lab > 0)
            out["outseam_sdf"] = np.where(outer, side, BIG)
            out["inseam_sdf"] = np.where(legs & ~outer, side, BIG)
    if kind in TOPS_SLEEVED and is_arm.any():
        arm_s = np.full(len(X), BIG)
        und = np.full(len(X), BIG)
        for key, a in m["arms"].items():
            sd = 1 if key == "L" else -1
            CL = np.array(a["centerline"])
            sh = CL[0]
            ax0 = CL[min(2, len(CL) - 1)] - CL[0]
            ax0 /= np.linalg.norm(ax0) + 1e-9
            plane = (X - sh) @ ax0 - drop_shoulder
            near = (np.sign(x) == sd) & (np.linalg.norm(X - sh, axis=1) < 0.16 * s)
            arm_s = np.where(near & (np.abs(plane) < np.abs(arm_s)), plane, arm_s)
        out["armscye_sdf"] = arm_s
        # underarm seam: bottom line of the sleeve (theta = +-pi on the sleeve frame)
        ia = is_arm
        und[ia] = (np.abs(theta[ia]) - math.pi) * r_loc[ia]
        out["underarm_sdf"] = np.where(ia & (np.abs(theta) > math.pi / 2), und, BIG)
    if kind in BOTTOMS and kind not in ("briefs", "bikini_bottom"):
        out["centre_sdf"] = np.where((z < zb_seam) & (z > m["crotch"] - 0.03) & (np.abs(x) < 0.07), x, BIG)
    front = np.abs(theta) < math.pi / 2
    back = ~front
    if feats.get("fly"):
        r = 0.034 * s
        zb = m["crotch"] + 0.075 * s
        j = np.where(z >= zb, x - r, np.hypot(x, z - zb) - r)
        out["fly_sdf"] = np.where(torso & front & (x > -0.005) & (z < zb_seam - 0.004) & (z > zb - r - 0.01), j, BIG)
    if feats.get("front_pockets"):
        a_ = 0.07 * s
        b_ = 0.075 * s
        u_side = math.pi / 2 * r_loc
        e = np.sqrt(((np.abs(u) - u_side) / a_) ** 2 + ((z - zb_seam) / b_) ** 2) - 1.0
        out["fpocket_sdf"] = np.where((torso | legs) & front & (z < zb_seam + 0.002) & (z > zb_seam - b_ - 0.02),
                                      e * min(a_, b_), BIG)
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
        yoke = z - (zb_seam - 0.03 * s - 0.045 * s * (1 - np.clip(np.abs(x) / 0.12, 0, 1)))
        out["yoke_sdf"] = np.where(back & torso & (np.abs(x) < 0.2), yoke, BIG)
    return out


# ---------------------------------------------------------------- folds
class Surface:
    """Nearest point with a *smooth* (interpolated vertex) normal. Pushing cloth out along flat face
    normals of a coarse body mesh leaves steps wherever face size changes (seen at the waist)."""
    def __init__(self, bm_or_obj):
        if isinstance(bm_or_obj, bmesh.types.BMesh):
            bb = bm_or_obj
            own = False
        else:
            dg = bpy.context.evaluated_depsgraph_get()
            be = bm_or_obj.evaluated_get(dg)
            bb = bmesh.new()
            bb.from_mesh(be.to_mesh())
            be.to_mesh_clear()
            bb.transform(be.matrix_world)
            own = True
        bb.normal_update()
        bb.verts.ensure_lookup_table()
        bb.faces.ensure_lookup_table()
        self.V = [vv.co.copy() for vv in bb.verts]
        self.VN = [vv.normal.copy() for vv in bb.verts]
        self.F = [[vv.index for vv in f.verts] for f in bb.faces]
        self.bvh = BVHTree.FromBMesh(bb)
        if own:
            bb.free()

    def nearest(self, p, max_dist=None):
        r = self.bvh.find_nearest(p) if max_dist is None else self.bvh.find_nearest(p, max_dist)
        loc, fn, fi, dist = r
        if loc is None:
            return None, None, None, None
        ids = self.F[fi]
        n = Vector()
        for i in ids:
            w = 1.0 / ((self.V[i] - loc).length + 1e-4)
            n += self.VN[i] * w
        n.normalize()
        if n.dot(fn) < 0.2:
            n = fn
        return loc, n, fi, dist

    # BVHTree-compatible
    def find_nearest(self, p, max_dist=None):
        return self.nearest(p, max_dist)


def body_bvh(body_obj):
    return Surface(body_obj)


FOLD = {  # per fabric: (slack-fold wavelength m, slack amplitude m, tension amplitude m)
    "jersey": (0.045, 0.005, 0.0022), "cotton_knit": (0.04, 0.006, 0.002), "rib": (0.035, 0.004, 0.0015),
    "denim": (0.07, 0.009, 0.0022), "twill": (0.06, 0.008, 0.002), "spandex": (0.02, 0.0, 0.0007),
    "swim": (0.02, 0.0, 0.0006), "satin": (0.05, 0.01, 0.002), "sheer": (0.02, 0.0, 0.0004),
}


def hang_envelope(bm, m, blend, z_lo=None):
    """Loose tops hang from the widest point above (bust, shoulder blades): below the armpit no
    torso vertex may sit inside the vertical envelope of the cross-sections above it."""
    bm.verts.ensure_lookup_table()
    X = np.array([vv.co[:] for vv in bm.verts])
    lab, arm = regions(X, m)
    torso = lab == 0
    z0 = m["armpit"] - 0.01
    sel = torso & (X[:, 2] < z0)
    if z_lo is not None:
        sel &= X[:, 2] > z_lo
    ref = torso & (np.abs(X[:, 2] - m["bust"]) < 0.01)
    if ref.sum() < 8 or sel.sum() == 0:
        return 0
    cx = m["cx"]
    yc = 0.5 * (X[ref, 1].min() + X[ref, 1].max())
    # keep clear of the sleeves: moving torso fabric through the armscye folds triangles over
    # and the cloth solver explodes
    is_arm = arm[0]
    if is_arm.any():
        from scipy.spatial import cKDTree
        da, _ = cKDTree(X[is_arm]).query(X)
        armw = np.clip((da - 0.02) / 0.05, 0, 1)
    else:
        armw = np.ones(len(X))
    th = np.arctan2(X[:, 0] - cx, -(X[:, 1] - yc))
    r = np.hypot(X[:, 0] - cx, X[:, 1] - yc)
    nb = 96
    tb = np.clip(((th + math.pi) / (2 * math.pi) * nb).astype(int), 0, nb - 1)
    env = np.zeros(nb)
    order = np.argsort(-X[:, 2])
    # sweep from the armpit down: the envelope only grows
    zs = X[order, 2]
    moved = 0
    # the envelope is fed only by the torso proper: near the armscye (and on dropped shoulders) the
    # garment flares into the sleeve and would propagate wing-like flaps down the sides
    hw_lim = m["torso_half_w"]["bust"] + 0.04
    feed = torso & (armw >= 0.999) & (np.abs(X[:, 0] - cx) < hw_lim)
    idx_band = [i for i in order if feed[i] and X[i, 2] >= z0 - 1e-9 and X[i, 2] < z0 + 0.06]
    for i in idx_band:
        env[tb[i]] = max(env[tb[i]], r[i])
    env = np.maximum(env, np.roll(env, 1) * 0.985)
    env = np.maximum(env, np.roll(env, -1) * 0.985)
    for i in order:
        if not sel[i] or r[i] < 0.03:
            continue
        b = tb[i]
        e = max(env[b], 0.5 * (env[(b - 1) % nb] + env[(b + 1) % nb]))
        ramp = min(max((z0 - X[i, 2]) / 0.07, 0.0), 1.0)        # no ledge where the hang starts
        ramp = ramp * ramp * (3 - 2 * ramp)
        target = r[i] + max(e - r[i], 0.0) * blend * ramp * armw[i]
        if target > r[i] + 1e-5:
            k = target / max(r[i], 1e-6)
            bm.verts[i].co.x = cx + (X[i, 0] - cx) * k
            bm.verts[i].co.y = yc + (X[i, 1] - yc) * k
            moved += 1
        if feed[i]:
            env[b] = max(env[b], r[i])
    bm.normal_update()
    return moved


def folds(bm, m, kind, fit, fabric, bvh, lab, arm, hd, min_clear, rng_seed=3, slack_only=False, theta=None,
          grain=None):
    """Displace the garment along its normals with physically placed folds. Returns stats."""
    is_arm, t, C, A, side_of = arm
    bm.verts.ensure_lookup_table()
    bm.normal_update()
    X = np.array([vv.co[:] for vv in bm.verts])
    N = np.array([vv.normal[:] for vv in bm.verts])
    lam, amp_s, amp_t = FOLD.get(fabric, (0.04, 0.006, 0.0015))
    s = m["height"] / 1.65
    cx = m["cx"]
    disp = np.zeros(len(X))
    # ---- slack folds: hanging fabric folds along gravity, amplitude grows with stand-off
    gap = np.zeros(len(X))
    for i, p in enumerate(X):
        loc, nrm, _, dist = bvh.find_nearest(Vector(p))
        gap[i] = dist if loc is not None else 0.0
    slack = np.clip((gap - 0.004) / 0.025, 0, 1)
    # shoulders and neckline carry the garment (tension, no hanging folds): fade slack folds there
    is_arm0 = arm[0]
    slack = slack * np.where(is_arm0, 1.0, np.clip((m["armpit"] + 0.02 - X[:, 2]) / 0.06, 0, 1))
    g = np.array([0.0, 0.0, -1.0])
    gt = g - N * (N @ g)[:, None]
    wt = np.linalg.norm(gt, axis=1)
    dvec = gt / (wt[:, None] + 1e-9)
    # coherent drape folds: long tubes across the grain (u = around the body / sleeve), meandering
    # slowly (phase noise along v) and starting/stopping (amplitude noise), only where fabric hangs
    if amp_s > 0 and grain is not None:
        gu_, gv_ = grain
        gu_ = np.array(gu_, dtype=float).copy()
        # torso: across-coordinate around one fixed vertical axis (per-slice centres wander with the
        # shoulder blades and would bend the folds into horizontal ripples)
        tor = lab == 0
        if tor.any():
            ref = tor & (np.abs(X[:, 2] - m["bust"]) < 0.015)
            ycr = 0.5 * (X[ref, 1].min() + X[ref, 1].max()) if ref.sum() > 4 else float(np.median(X[tor, 1]))
            gu_[tor] = np.arctan2(X[tor, 0] - cx, -(X[tor, 1] - ycr)) * 0.13
        for i in range(len(X)):
            if slack[i] <= 0.01 or wt[i] < 0.35:
                continue
            ph = noise.noise(Vector((gu_[i] * 6.0, gv_[i] * 4.0, rng_seed))) * 2.2
            am = 0.55 + 0.45 * noise.noise(Vector((gu_[i] * 9.0 + 3.3, gv_[i] * 5.0, 1.7 + rng_seed)))
            val = math.sin(2 * math.pi * gu_[i] / lam + ph)
            val = math.copysign(abs(val) ** 0.8, val)                   # rounded crests
            disp[i] += amp_s * slack[i] * min(wt[i], 1.0) * am * val
    if slack_only:
        return _apply(bm, X, N, disp, bvh, min_clear)
    x, z = X[:, 0] - cx, X[:, 2]

    def radial(anchor, R, k, amp, mask, phase=0.0):
        """Folds radiating from a stress point: cos(k*phi) in the local tangent plane."""
        d = X - anchor
        r = np.linalg.norm(d, axis=1)
        w = np.exp(-r / R) * (1 - np.exp(-r / 0.012)) * mask
        # tangent frame at the anchor: use each vertex's own normal
        e1 = np.cross(N, np.array([0.0, 0.0, 1.0]))
        e1 /= np.linalg.norm(e1, axis=1, keepdims=True) + 1e-9
        e2 = np.cross(N, e1)
        phi = np.arctan2(np.einsum("ij,ij->i", d, e2), np.einsum("ij,ij->i", d, e1))
        return amp * w * np.cos(k * phi + phase)

    def rings(centre_val, coord, period, amp, mask):
        return amp * mask * np.cos(2 * math.pi * (coord - centre_val) / period)

    hw = m["torso_half_w"]["bust"]
    # tops: armpit tension folds + bust-to-armpit drag lines
    if kind in TOPS_SLEEVED and m.get("arms"):
        for key, a in m["arms"].items():
            sd = 1 if key == "L" else -1
            pit = np.array([cx + sd * (hw + 0.005), 0.0, m["armpit"] - 0.005])
            pit[1] = float(np.median(X[np.abs(X[:, 2] - pit[2]) < 0.02, 1])) if len(X) else 0.0
            mask = (np.sign(x) == sd).astype(float)
            if theta is not None:      # side panel and sleeve only: never across the chest/back
                mask = mask * (is_arm | (np.abs(np.abs(theta) - math.pi / 2) < 0.55))
            disp += radial(pit, 0.06 * s, 4.5, amp_t * 1.3, mask)
            if kind in ("tee_fitted", "longsleeve", "bodysuit"):
                # drag lines: bust apex -> armpit, ridges parallel to the line
                apex = np.array([cx + sd * 0.055 * s, -0.08, m["bust"]])
                apex[1] = float(X[(np.abs(X[:, 2] - m["bust"]) < 0.02) & (np.sign(x) == sd), 1].min()) \
                    if ((np.abs(X[:, 2] - m["bust"]) < 0.02) & (np.sign(x) == sd)).any() else -0.08
                seg = pit - apex
                L = np.linalg.norm(seg)
                sdir = seg / max(L, 1e-6)
                rel = X - apex
                along = rel @ sdir
                perp = np.linalg.norm(rel - np.outer(along, sdir), axis=1)
                win = np.clip(along / L, 0, 1) * np.clip(1 - along / L, 0, 1) * 4 * np.exp(-(perp / 0.03) ** 2)
                disp += amp_t * 0.8 * win * np.cos(2 * math.pi * perp / 0.018) * mask
    if kind == "longsleeve" and is_arm.any():
        el = np.mean([a["elbow_t"] for a in m["arms"].values()])
        mask = is_arm * np.exp(-((t - el) / 0.035) ** 2)
        disp += rings(el, t, 0.016, amp_t * 1.4, mask)
        wr = np.mean([a["wrist_t"] for a in m["arms"].values()])
        disp += rings(wr, t, 0.014, amp_t * 1.2, is_arm * np.exp(-np.maximum(t - wr + 0.06, 0) * 0) *
                      np.clip((t - (wr - 0.07)) / 0.05, 0, 1))
    # bottoms: crotch whiskers (front), honeycombs behind the knees, stacking at the hem
    if kind in ("jeans_skinny", "pants_fitted", "shorts", "leggings", "tights"):
        frontm = (X[:, 1] < np.median(X[:, 1])).astype(float)
        yfr = X[(np.abs(x) < 0.03) & (np.abs(z - m["crotch"] - 0.02) < 0.015), 1]
        crotch = np.array([cx, float(yfr.min()) if len(yfr) else -0.05, m["crotch"] + 0.012])
        up = (z > m["crotch"] - 0.06).astype(float)
        k_amp = amp_t * (1.8 if fabric in ("denim", "twill") else 0.8)
        if fabric in ("denim", "twill"):          # whiskers: woven only (knits just stretch)
            disp += radial(crotch, 0.07 * s, 6.0, k_amp, frontm * up, phase=0.6)
        knee = m["knee"]
        backm = 1 - frontm
        disp += rings(knee, z, 0.022, k_amp * 1.1, backm * np.exp(-((z - knee) / 0.035) ** 2) * (np.abs(lab) == 1))
        if kind in ("jeans_skinny", "pants_fitted"):
            low = z.min()
            stack = np.exp(-np.maximum(z - low, 0) / 0.045) * (np.abs(lab) == 1)
            ph = np.array([noise.noise(Vector((p[0] * 30, p[1] * 30, 0.3))) for p in X]) * 0.008
            disp += amp_t * 1.6 * stack * np.cos(2 * math.pi * (z - low + ph) / 0.024)
    # a turned hem stands slightly proud of the body of the garment
    if hd is not None:
        disp += 0.0004 * hd

    return _apply(bm, X, N, disp, bvh, min_clear)


def _apply(bm, X, N, disp, bvh, min_clear):
    Y = X + N * disp[:, None]
    pushed = 0
    for i in range(len(Y) if min_clear is not None else 0):
        loc, nrm, _, _ = bvh.find_nearest(Vector(Y[i]))
        if loc is None:
            continue
        sd = (Vector(Y[i]) - loc).dot(nrm)
        if sd < min_clear:
            Y[i] = np.array(loc + nrm * min_clear)
            pushed += 1
    for vv, co in zip(bm.verts, Y):
        vv.co = co
    bm.normal_update()
    return {"fold_rms_mm": round(float(np.sqrt((disp ** 2).mean())) * 1000, 2),
            "fold_max_mm": round(float(np.abs(disp).max()) * 1000, 2), "clearance_pushed": pushed}


def hem_band_weight(hd, width):
    """0..1 weight of the turned hem (double fabric) from the hem distance."""
    if width <= 0:
        return np.zeros(len(hd))
    return np.clip((width + 0.0015 - hd) / 0.003, 0, 1)


def convexity(bm, scale=0.0012):
    """Signed curvature proxy per vertex: + ridges, - valleys (fold valleys, seam gutters)."""
    bm.verts.ensure_lookup_table()
    bm.normal_update()
    out = np.zeros(len(bm.verts))
    for i, vv in enumerate(bm.verts):
        nb = [e.other_vert(vv).co for e in vv.link_edges]
        if not nb:
            continue
        mean = sum(nb, Vector()) / len(nb)
        out[i] = (vv.co - mean).dot(vv.normal)
    # light smoothing so it reads as fold-scale, not edge noise
    for _ in range(2):
        nxt = out.copy()
        for i, vv in enumerate(bm.verts):
            ids = [e.other_vert(vv).index for e in vv.link_edges]
            if ids:
                nxt[i] = 0.5 * out[i] + 0.5 * out[ids].mean()
        out = nxt
    return np.clip(out / scale, -1, 1)


# ---------------------------------------------------------------- bands
def band(ob, which, width, lift, thickness, fabric_kind, color, suffix, stitch=(0.004,), features=None):
    """Sewn-on band (waistband, underband, cuff, collar): the garment strip within `width` of the chosen
    boundary loop ('top' | 'bottom'), duplicated `lift` proud, with its own thickness and fabric."""
    from . import clothing, fabrics
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    loops = clothing._boundary_loops(bm)
    if not loops:
        bm.free()
        return None
    key = (lambda lp: sum(vv.co.z for vv in lp) / len(lp))
    keyx = (lambda lp: sum(vv.co.x for vv in lp) / len(lp))
    if which == "top":
        loop = max(loops, key=key)
    elif which == "bottom":
        loop = min(loops, key=key)
    elif which == "cuff_L":                       # sleeve / leg openings by side
        loop = max(loops, key=keyx)
    elif which == "cuff_R":
        loop = min(loops, key=keyx)
    else:
        raise ValueError(which)
    dist = clothing._hem_distance(bm, max_d=width * 2.5, seeds=loop)
    # smooth seam edge: cut along the isoline dist == width (not whole faces -> no stair-steps)
    bm.verts.ensure_lookup_table()
    f = np.array([width - dist[vv] for vv in bm.verts])
    f = np.where(np.abs(f) < 3e-4, np.where(f < 0, -3e-4, 3e-4), f)
    src_bvh = BVHTree.FromBMesh(bm)
    clothing.level_set_cut(bm, f)
    bmesh.ops.delete(bm, geom=[vv for vv in bm.verts if not vv.link_faces], context="VERTS")
    # relax the cut seam edge along itself, staying on the garment surface (no notches)
    bnd = [vv for vv in bm.verts if vv.is_boundary]
    for _ in range(10):
        new = {}
        for vv in bnd:
            nb = [e.other_vert(vv) for e in vv.link_edges if e.is_boundary]
            if len(nb) == 2:
                new[vv] = vv.co * 0.5 + (nb[0].co + nb[1].co) * 0.25
        for vv, co in new.items():
            loc = src_bvh.find_nearest(co)[0]
            vv.co = loc if loc is not None else co
    bm.normal_update()
    for vv in bm.verts:
        vv.co += vv.normal * lift
    me = bpy.data.meshes.new(ob.name + "_" + suffix)
    bm.to_mesh(me)
    # stitches measured from both edges of the band
    d2 = clothing._hem_distance(bm, max_d=0.02)
    at = me.attributes.new("hem_dist", "FLOAT", "POINT")
    at.data.foreach_set("value", np.array([d2[vv] for vv in bm.verts], np.float32))
    bm.free()
    bo = bpy.data.objects.new(ob.name + "_" + suffix, me)
    bpy.context.scene.collection.objects.link(bo)
    bo.parent = ob
    bo["bh_part"] = suffix
    me.shade_smooth()
    sol = bo.modifiers.new("Thickness", "SOLIDIFY")
    sol.thickness = thickness
    sol.offset = 1.0
    sol.use_rim = True
    sol.use_quality_normals = True
    sub = bo.modifiers.new("Smooth", "SUBSURF")
    sub.levels = 1
    sub.render_levels = 1
    sub.quality = 2
    f = dict(features or {})
    f.setdefault("hem", (0.0, "edge_stitch", list(stitch)))
    if "grain" in ob.data.uv_layers:
        f["grain"] = True
    me.materials.append(fabrics.make_fabric(bo.name + "_" + fabric_kind, fabric_kind, color, features=f))
    return bo.name


def patch(ob, inside, lift, thickness, fabric_kind, color, suffix, stitch=(0.003, 0.009), features=None):
    """Applied patch (pocket, yoke overlay, elbow patch) cut from the garment surface along the
    isoline inside == 0 (inside > 0 within the patch; per-vertex array, usually a pattern-space SDF),
    duplicated `lift` proud with its own thickness and edge topstitching."""
    from . import clothing, fabrics
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    f = np.asarray(inside, float).copy()
    f = np.where(np.abs(f) < 3e-4, np.where(f < 0, -3e-4, 3e-4), f)
    if (f > 0).sum() < 3:
        bm.free()
        return None
    src_bvh = BVHTree.FromBMesh(bm)
    clothing.level_set_cut(bm, f)
    bmesh.ops.delete(bm, geom=[vv for vv in bm.verts if not vv.link_faces], context="VERTS")
    bnd = [vv for vv in bm.verts if vv.is_boundary]
    for _ in range(6):
        new = {}
        for vv in bnd:
            nb = [e.other_vert(vv) for e in vv.link_edges if e.is_boundary]
            if len(nb) == 2:
                new[vv] = vv.co * 0.5 + (nb[0].co + nb[1].co) * 0.25
        for vv, co in new.items():
            loc = src_bvh.find_nearest(co)[0]
            vv.co = loc if loc is not None else co
    bm.normal_update()
    for vv in bm.verts:
        vv.co += vv.normal * lift
    me = bpy.data.meshes.new(ob.name + "_" + suffix)
    bm.to_mesh(me)
    d2 = clothing._hem_distance(bm, max_d=0.02)
    at = me.attributes.new("hem_dist", "FLOAT", "POINT")
    at.data.foreach_set("value", np.array([d2[vv] for vv in bm.verts], np.float32))
    bm.free()
    bo = bpy.data.objects.new(ob.name + "_" + suffix, me)
    bpy.context.scene.collection.objects.link(bo)
    bo.parent = ob
    bo["bh_part"] = suffix
    me.shade_smooth()
    sol = bo.modifiers.new("Thickness", "SOLIDIFY")
    sol.thickness = thickness
    sol.offset = 1.0
    sol.use_rim = True
    sol.use_quality_normals = True
    sub = bo.modifiers.new("Smooth", "SUBSURF")
    sub.levels = 1
    sub.render_levels = 1
    sub.quality = 2
    fe = dict(features or {})
    fe.setdefault("hem", (0.0, "edge_stitch", list(stitch)))
    if "grain" in ob.data.uv_layers:
        fe["grain"] = True
    me.materials.append(fabrics.make_fabric(bo.name + "_" + fabric_kind, fabric_kind, color, features=fe))
    return bo.name


# ---------------------------------------------------------------- hardware
def _metal(name, color=(0.62, 0.42, 0.24), rough=0.32):
    mat = bpy.data.materials.get(name)
    if mat:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    b = mat.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Metallic"].default_value = 1.0
    b.inputs["Roughness"].default_value = rough
    return mat


def _surface_point(ob_bm_bvh, X, sel_idx):
    p = Vector(X[sel_idx])
    loc, nrm, _, _ = ob_bm_bvh.find_nearest(p)
    return loc, nrm


def _place(obj, loc, nrm, up=Vector((0, 0, 1))):
    zt = (up - nrm * up.dot(nrm)).normalized()
    xt = zt.cross(nrm).normalized()
    from mathutils import Matrix
    M = Matrix((xt, nrm, zt)).transposed().to_4x4()
    M.translation = loc
    obj.matrix_world = M


def jeans_hardware(ob, m, u, v, theta, waistband, fabric_mat, name, band_top=0.0045):
    """Belt loops (5), shank button, 4 rivets at the front pocket openings."""
    me = ob.data
    X = np.array([vv.co[:] for vv in me.vertices])
    bvh = BVHTree.FromPolygons([vv.co[:] for vv in me.vertices], [p.vertices[:] for p in me.polygons])
    s = m["height"] / 1.65
    ztop = X[:, 2].max()
    zmid = ztop - waistband * 0.5
    made = []
    col = bpy.context.scene.collection
    metal = _metal("BH_Brass")
    r_loc = np.abs(u) / np.maximum(np.abs(theta), 1e-3)

    def nearest_idx(theta_t, z_t):
        d = np.abs(theta - theta_t) * 0.1 + np.abs(X[:, 2] - z_t)
        return int(np.argmin(d))

    # belt loops: front pair, side pair (behind the side seams), centre back
    for k, th in enumerate((0.95, -0.95, 1.85, -1.85, math.pi - 0.02)):
        i = nearest_idx(th, zmid)
        loc, nrm = _surface_point(bvh, X, i)
        if loc is None:
            continue
        bmb = bmesh.new()
        w, h, dpt = 0.0105 * s, waistband + 0.004 * s, 0.0022
        bmesh.ops.create_cube(bmb, size=1.0)
        for vv in bmb.verts:
            vv.co.x *= w
            vv.co.z *= h
            vv.co.y = (vv.co.y + 0.5) * dpt + band_top    # stands on the waistband
            # tuck the ends into the band (curved loop)
            if abs(vv.co.z) > h * 0.45:
                vv.co.y -= 0.0012
        mb = bpy.data.meshes.new(f"{name}_loop{k}")
        bmb.to_mesh(mb)
        bmb.free()
        lo = bpy.data.objects.new(f"{name}_loop{k}", mb)
        col.objects.link(lo)
        _place(lo, loc + Vector((0, 0, -0.003)), nrm)
        lo.parent = ob
        lo.matrix_parent_inverse = ob.matrix_world.inverted()
        bv = lo.modifiers.new("Round", "BEVEL")
        bv.width = 0.0008
        bv.segments = 2
        mb.materials.append(fabric_mat)
        mb.shade_smooth()
        made.append(lo.name)

    def stud(nm, loc, nrm, r, hgt, segs=24, base=0.0008):
        bmb = bmesh.new()
        bmesh.ops.create_cone(bmb, cap_ends=True, segments=segs, radius1=r, radius2=r * 0.92, depth=hgt)
        for vv in bmb.verts:
            vv.co = Vector((vv.co.x, vv.co.z + hgt / 2 + base, vv.co.y))
        mb = bpy.data.meshes.new(nm)
        bmb.to_mesh(mb)
        bmb.free()
        so = bpy.data.objects.new(nm, mb)
        col.objects.link(so)
        _place(so, loc, nrm)
        so.parent = ob
        so.matrix_parent_inverse = ob.matrix_world.inverted()
        bv = so.modifiers.new("Round", "BEVEL")
        bv.width = r * 0.25
        bv.segments = 3
        mb.materials.append(metal)
        mb.shade_smooth()
        made.append(so.name)

    i = nearest_idx(0.06, zmid)                       # button just off centre (fly overlap)
    loc, nrm = _surface_point(bvh, X, i)
    if loc is not None:
        stud(f"{name}_button", loc, nrm, 0.0085 * s, 0.0035, base=band_top)
    zb_seam = ztop - waistband
    for sd in (1, -1):
        for (dth, dz) in ((0.0, -0.075 * s), (None, 0.0)):
            if dth is None:                           # pocket mouth at the waistband seam
                th = sd * (math.pi / 2 - 0.07 * s / max(float(np.median(r_loc)), 0.05))
                zt = zb_seam - 0.004
            else:                                     # bottom end at the side seam
                th = sd * (math.pi / 2 - 0.02)
                zt = zb_seam + dz
            i = nearest_idx(th, zt)
            loc, nrm = _surface_point(bvh, X, i)
            if loc is not None:
                stud(f"{name}_rivet", loc, nrm, 0.0034 * s, 0.0016, 16)
    return made
