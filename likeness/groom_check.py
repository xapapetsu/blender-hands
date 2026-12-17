"""Measure a strand groom against real-hair numbers (knowledge/hair_data.json).
Runs inside Blender: check(curves_obj, head_obj, scalp_mask_fn=None)."""
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

REAL_COVER = 223e4 * 70e-6          # per metre: density (1/m^2) * diameter (m)


def _strands(cobj):
    c = cobj.evaluated_get(__import__("bpy").context.evaluated_depsgraph_get()).data
    pos = np.empty(len(c.points) * 3, np.float32)
    c.position_data.foreach_get("vector", pos)
    pos = pos.reshape(-1, 3)
    offs = np.empty(len(c.curves) + 1, np.int32)
    c.curve_offset_data.foreach_get("value", offs)
    rad = None
    if "radius" in c.attributes:
        rad = np.empty(len(c.points), np.float32)
        c.attributes["radius"].data.foreach_get("value", rad)
    return pos, offs, rad


def check(cobj, head, scalp_area_m2=None):
    import bpy  # noqa: F401
    pos, offs, rad = _strands(cobj)
    n = len(offs) - 1
    me = head.data
    P = np.array([v.co[:] for v in me.vertices])
    # measure in world space: strands and head are separate objects and either may be moved,
    # rotated or scaled (a head placed on a body is far from the origin)
    Mc, Mh = np.array(cobj.matrix_world), np.array(head.matrix_world)
    pos = pos @ Mc[:3, :3].T + Mc[:3, 3]
    P = P @ Mh[:3, :3].T + Mh[:3, 3]
    me.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in me.loop_triangles]
    bvh = BVHTree.FromPolygons([tuple(p) for p in P], tris)
    roots = pos[offs[:-1]]
    tips = pos[offs[1:] - 1]
    seg = np.linalg.norm(np.diff(pos, axis=0), axis=1)
    lengths = np.add.reduceat(np.r_[seg, 0], offs[:-1]) - np.r_[[0] * 0, np.zeros(n)]
    # fix reduceat crossing strand boundaries: recompute exactly
    lengths = np.array([seg[offs[i]:offs[i + 1] - 1].sum() for i in range(n)])
    if scalp_area_m2 is None:
        # approximate scalp area by the head area within 1.5 cm of any root
        from mathutils.kdtree import KDTree
        kd = KDTree(len(roots))
        for i, r in enumerate(roots[:: max(1, n // 4000)]):
            kd.insert(Vector(r), i)
        kd.balance()
        T = P[np.array(tris, dtype=np.int64).reshape(-1, 3)]          # world-space triangles
        centres = T.mean(axis=1)
        areas = 0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1)
        near = np.array([kd.find(Vector(c))[2] < 0.015 for c in centres], dtype=bool)
        scalp_area_m2 = float(areas[near].sum())
    r_root = float(np.median(rad[offs[:-1]])) if rad is not None else 0.0001
    cover = n / max(scalp_area_m2, 1e-6) * 2 * r_root / REAL_COVER
    # penetration and shell thickness (sample points)
    idx = np.random.default_rng(0).choice(len(pos), size=min(20000, len(pos)), replace=False)
    inside, offset = 0, []
    for i in idx:
        loc, nrm, _, dist = bvh.find_nearest(Vector(pos[i]))
        if loc is None:
            continue
        sd = (Vector(pos[i]) - loc).dot(nrm)
        if sd < -0.0005:
            inside += 1
        offset.append(sd)
    offset = np.array(offset)
    # clumping: for strand i and its root-neighbour j, tip distance / root distance
    #   < 0.6 strongly clumped (piecey), ~1 parallel (combed), > 1 diverging
    from mathutils.kdtree import KDTree
    sel = np.arange(0, n, max(1, n // 4000))
    kd = KDTree(len(sel))
    for k, i in enumerate(sel):
        kd.insert(Vector(roots[i]), k)
    kd.balance()
    ratios = []
    for k, i in enumerate(sel):
        # neighbours at clump scale (2-6 mm apart at the root)
        for (co, kj, d) in kd.find_range(Vector(roots[i]), 0.006):
            if d > 0.002:
                j = sel[kj]
                ratios.append(np.linalg.norm(tips[i] - tips[j]) / d)
                break
    clump = float(np.median(ratios)) if ratios else 1.0
    cv = float(lengths.std() / max(lengths.mean(), 1e-9))
    res = {
        "strands": int(n), "points": int(len(pos)), "scalp_area_cm2": round(scalp_area_m2 * 1e4, 1),
        "root_radius_um": round(r_root * 1e6, 1), "coverage_ratio": round(float(cover), 2),
        "length_cm": {"p10": round(float(np.percentile(lengths, 10) * 100), 1), "p50": round(float(np.median(lengths) * 100), 1),
                      "p90": round(float(np.percentile(lengths, 90) * 100), 1)},
        "length_cv": round(cv, 2), "penetrating_points_pct": round(inside / max(len(idx), 1) * 100, 2),
        "shell_cm": {"median": round(float(np.median(offset) * 100), 2), "p90": round(float(np.percentile(offset, 90) * 100), 2)},
        "neighbour_divergence": round(clump, 2),
    }
    warn = []
    if cover < 0.6:
        warn.append("coverage low: scalp will show (add strands or raise radius)")
    if cover > 2.0:
        warn.append("coverage very high: may read as a solid shell")
    if cv < 0.25:
        warn.append("lengths too uniform for a layered cut (helmet risk)")
    if res["penetrating_points_pct"] > 1.0:
        warn.append("strands penetrate the head: raise collision offset")
    # neighbour_divergence is informational: tip distance / root distance for strands 2-6 mm apart.
    # It mixes clumping with intentional length variation, so it is not used as a warning.
    if res["shell_cm"]["median"] < 0.4:
        warn.append("very thin volume shell: painted-on look")
    res["warnings"] = warn
    return res
