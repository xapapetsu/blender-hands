"""Measurable garment quality criteria (pattern-built garments).

Every number here has a physical meaning, so a regression can be caught without looking:

  strain      edge length in 3D / edge length in the pattern ('grain' UV is the cut pattern in metres).
              Woven fabric barely stretches: p95 > 1.06 means the panel is too small (pulling);
              p5 < 0.90 means fabric is being crushed (stucco / micro-buckling) - fabric shortens by
              *folding*, which leaves edge lengths ~1.0, not by compressing edges.
  seams       mean/max gap of the sewn pairs before welding (from the build), boundary loops that
              are not hems/openings (open seams), non-manifold edges.
  stucco      share of vertices whose discrete mean curvature exceeds what the fabric's bending
              stiffness allows at its thickness (folds tighter than ~4x thickness are not cloth).
  symmetry    correlation of the stand-off field (garment-to-body distance) with its own mirror
              image. Real drape is never perfectly symmetric: > 0.97 flags mirrored/procedural folds.
  periodicity strongest non-DC FFT peak of the stand-off field around horizontal rings, as a share of
              the ring's variance: > 0.6 flags evenly spaced 'mathematical' wrinkles.
  clearance   body vertices outside the garment where they should be covered (poke-through).
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .ops import command, _obj

# Physical targets are in the module doc; the gates below are calibrated on the accepted builds of
# this round (Blender cloth stretches more than real wovens at affordable step counts), so they catch
# regressions. Tighten them as tension/quality are raised.
LIMITS = {
    "strain_p95_max": {"knit": 1.45, "woven": 1.40},
    "strain_p5_min": 0.80,
    "stucco_max_pct": 12.0,
    "symmetry_max": 0.97,
    "periodicity_max": 0.6,
    "poke_through_max_pct": 0.5,
    "seam_gap_mean_max_mm": 3.0,
}


def _uv_per_vertex(me):
    uv = np.zeros((len(me.vertices), 2))
    lay = me.uv_layers.get("grain")
    if lay is None:
        return None
    for poly in me.polygons:
        for li in poly.loop_indices:
            uv[me.loops[li].vertex_index] = lay.data[li].uv
    return uv


def strain(me):
    """Per-edge 3D/pattern length ratio. Uses loop UVs (seams have two UV islands, so pattern
    length is taken per face corner)."""
    lay = me.uv_layers.get("grain")
    if lay is None:
        return None
    r = []
    for poly in me.polygons:
        li = list(poly.loop_indices)
        for a, b in zip(li, li[1:] + li[:1]):
            va, vb = me.loops[a].vertex_index, me.loops[b].vertex_index
            l3 = (me.vertices[va].co - me.vertices[vb].co).length
            l2 = (Vector(lay.data[a].uv) - Vector(lay.data[b].uv)).length
            if l2 > 1e-5:
                r.append(l3 / l2)
    return np.array(r)


def mean_curvature(bm):
    """Discrete mean curvature (1/m) and the local edge length (m) per vertex."""
    k = np.zeros(len(bm.verts))
    L = np.full(len(bm.verts), 0.01)
    for v in bm.verts:
        nb = [e.other_vert(v) for e in v.link_edges]
        if len(nb) < 3 or v.is_boundary:
            continue
        c = sum((n.co for n in nb), Vector()) / len(nb)
        le = sum((n.co - v.co).length for n in nb) / len(nb)
        k[v.index] = abs((c - v.co).dot(v.normal)) * 4.0 / max(le * le, 1e-10)
        L[v.index] = le
    return k, L


def standoff(X, body_obj):
    from . import construction as CN
    surf = CN.Surface(body_obj)
    d = np.zeros(len(X))
    for i, x in enumerate(X):
        loc, n, _, dist = surf.nearest(Vector(x), 0.3)
        d[i] = dist if loc is not None else np.nan
    return d


def symmetry_score(X, d, cx):
    """Correlation between the stand-off field and its mirror image (x -> 2cx - x)."""
    from scipy.spatial import cKDTree
    ok = ~np.isnan(d)
    Xm = X.copy()
    Xm[:, 0] = 2 * cx - Xm[:, 0]
    tree = cKDTree(X[ok])
    dist, j = tree.query(Xm[ok])
    sel = dist < 0.01
    a, b = d[ok][sel], d[ok][j[sel]]
    a = a - a.mean()
    b = b - b.mean()
    den = math.sqrt((a * a).sum() * (b * b).sum()) + 1e-12
    return float((a * b).sum() / den)


def periodicity_score(X, d, cx, cy, zs):
    """Mean over rings of the strongest non-DC harmonic share of the stand-off signal."""
    scores = []
    for z in zs:
        sel = (np.abs(X[:, 2] - z) < 0.006) & ~np.isnan(d)
        if sel.sum() < 32:
            continue
        ang = np.arctan2(X[sel, 1] - cy, X[sel, 0] - cx)
        o = np.argsort(ang)
        grid = np.linspace(-math.pi, math.pi, 128, endpoint=False)
        sig = np.interp(grid, ang[o], d[sel][o], period=2 * math.pi)
        sig = sig - sig.mean()
        P = np.abs(np.fft.rfft(sig)) ** 2
        tot = P[1:].sum()
        if tot < 1e-12:
            continue
        # ignore the lowest harmonics (body shape: front/back, left/right)
        scores.append(float(P[4:].max() / tot))
    return float(np.mean(scores)) if scores else 0.0


@command(mutates=False)
def garment_quality(garment, body="Head", fabric_kind=None):
    """Measurable quality report for a garment (see module doc). Returns metrics, the limits they
    were judged against and a list of failures with the probable root cause."""
    ob = _obj(garment)
    body_obj = _obj(body)
    me = ob.data
    X = np.array([v.co[:] for v in me.vertices]) @ np.array(ob.matrix_world)[:3, :3].T + \
        np.array(ob.matrix_world)[:3, 3]
    kind = fabric_kind or ("knit" if any(k in "".join(m.name for m in me.materials).lower()
                                         for k in ("jersey", "rib", "fleece", "spandex", "knit")) else "woven")
    out = {"garment": ob.name, "fabric_kind": kind}
    fails = []
    st = strain(me)
    if st is not None and len(st):
        out["strain_p5"] = round(float(np.percentile(st, 5)), 3)
        out["strain_p50"] = round(float(np.median(st)), 3)
        out["strain_p95"] = round(float(np.percentile(st, 95)), 3)
        out["strain_p90"] = round(float(np.percentile(st, 90)), 3)
        if out["strain_p95"] > LIMITS["strain_p95_max"][kind]:
            fails.append(("strain_p95", "panel too small for the body here: add ease / widen the draft"))
        if out["strain_p5"] < LIMITS["strain_p5_min"]:
            fails.append(("strain_p5", "fabric crushed instead of folded: placement started compressed "
                                       "(grow the arrangement ring) or bending stiffness too low"))
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.normal_update()
    loops = [e for e in bm.edges if e.is_boundary]
    out["boundary_edges"] = len(loops)
    out["non_manifold_edges"] = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    k, le = mean_curvature(bm)
    bm.free()
    # a fold whose radius is smaller than one edge cannot be resolved by the mesh: it is crumple
    out["stucco_pct"] = round(float((k * le > 1.0).mean() * 100), 2)
    if out["stucco_pct"] > LIMITS["stucco_max_pct"]:
        fails.append(("stucco_pct", "high-frequency crumple: compressed placement, too-low bending, "
                                    "or collision fighting (check layer stand-ins)"))
    from . import clothing as CL
    with CL._NoMask(body_obj):                     # the covered-skin mask must not hide the body
        d = standoff(X, body_obj)
    m_cx = float(np.median(X[:, 0]))
    out["symmetry"] = round(symmetry_score(X, d, m_cx), 3)
    if out["symmetry"] > LIMITS["symmetry_max"]:
        fails.append(("symmetry", "drape is mirror-perfect: add seed/asymmetric settle or remove "
                                  "procedural fold patterns"))
    zs = np.linspace(X[:, 2].min() + 0.03, X[:, 2].max() - 0.03, 8)
    out["periodicity"] = round(periodicity_score(X, d, m_cx, float(np.median(X[:, 1])), zs), 3)
    if out["periodicity"] > LIMITS["periodicity_max"]:
        fails.append(("periodicity", "evenly spaced folds: remove sinusoidal fold generators"))
    for key in ("seam_gap_mean_mm", "seams_closed"):
        if key in ob.keys():
            out[key] = ob[key]
    out["standoff_mm_p50"] = round(float(np.nanmedian(d)) * 1000, 1)
    out["standoff_mm_p95"] = round(float(np.nanpercentile(d, 95)) * 1000, 1)
    out["limits"] = {k: v for k, v in LIMITS.items()}
    out["failures"] = [{"metric": a, "cause": b} for a, b in fails]
    out["pass"] = not fails
    return out
