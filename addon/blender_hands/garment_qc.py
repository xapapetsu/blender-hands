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


# ---------------------------------------------------------------- forensic audit
def _eval_world(ob):
    """Evaluated mesh (thickness/subdiv applied) as world-space arrays + polygons."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    M = np.array(ob.matrix_world)
    V = np.array([v.co[:] for v in me.vertices]) @ M[:3, :3].T + M[:3, 3]
    F = [p.vertices[:] for p in me.polygons]
    ev.to_mesh_clear()
    return V, F


def self_intersections(V, F, sample=None):
    """Pairs of non-adjacent faces that intersect (BVH overlap)."""
    bvh = BVHTree.FromPolygons([Vector(v) for v in V], F, all_triangles=False)
    pairs = bvh.overlap(bvh)
    bad = 0
    Fs = [set(f) for f in F]
    for a, b in pairs:
        if a < b and not (Fs[a] & Fs[b]):
            bad += 1
    return bad


def body_penetration(V, body_obj, max_d=0.05):
    """Signed distance of garment points to the body surface (negative = inside the body)."""
    from . import construction as CN
    surf = CN.Surface(body_obj)
    sd = np.full(len(V), np.nan)
    for i, x in enumerate(V):
        loc, n, _, dist = surf.nearest(Vector(x), max_d)
        if loc is None:
            continue
        sd[i] = (Vector(x) - loc).dot(n)
    return sd


def islands(me):
    bm = bmesh.new()
    bm.from_mesh(me)
    seen, count, sizes = set(), 0, []
    for v in bm.verts:
        if v in seen:
            continue
        stack, n = [v], 0
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            n += 1
            stack.extend(e.other_vert(x) for e in x.link_edges)
        count += 1
        sizes.append(n)
    bm.free()
    return count, sorted(sizes, reverse=True)[:5]


def boundary_loop_stats(me, X, body_obj):
    """Each boundary loop: size, centroid height, perimeter, stand-off from the body (median/max)."""
    from . import clothing as CL
    bm = bmesh.new()
    bm.from_mesh(me)
    loops = CL._boundary_loops(bm)
    out = []
    from . import construction as CN
    surf = CN.Surface(body_obj)
    for lp in loops:
        P = np.array([X[v.index] for v in lp])
        per = float(np.linalg.norm(np.diff(np.r_[P, P[:1]], axis=0), axis=1).sum())
        d = []
        for p in P:
            loc, n, _, dist = surf.nearest(Vector(p), 0.3)
            d.append(dist if loc is not None else np.nan)
        d = np.array(d)
        out.append({"n": len(lp), "z": round(float(P[:, 2].mean()), 3), "x": round(float(P[:, 0].mean()), 3),
                    "perimeter_m": round(per, 3), "standoff_med_mm": round(float(np.nanmedian(d)) * 1000, 1),
                    "standoff_max_mm": round(float(np.nanmax(d)) * 1000, 1)})
    bm.free()
    return out


def panel_standoff(me, X, d):
    """Stand-off (mm) per pattern panel and, for sleeves, the cap zone vs the rest."""
    at = me.attributes.get("panel")
    if at is None:
        return {}
    pid = np.array([a.value for a in at.data])
    pv = np.array([a.value for a in me.attributes["pv"].data]) if "pv" in me.attributes else None
    res = {}
    for k in np.unique(pid):
        s = pid == k
        r = {"p50": round(float(np.nanmedian(d[s])) * 1000, 1), "p95": round(float(np.nanpercentile(d[s], 95)) * 1000, 1)}
        if pv is not None:
            top = s & (pv > np.nanpercentile(pv[s], 85))
            r["top15pct_p95"] = round(float(np.nanpercentile(d[top], 95)) * 1000, 1)
        res[int(k)] = r
    return res


@command(mutates=False)
def garment_audit(garment, body="Head", self_isect=True):
    """Forensic numbers for one garment (+ its sewn-on parts): body penetration (garment inside
    skin), self-intersections of the evaluated (thick) mesh, inverted faces, islands, boundary loops
    (openings: stand-off, perimeter), stand-off per panel (sleeve cap zone), strain, solidify
    thickness. Masks are removed while measuring."""
    from . import clothing as CL
    ob = _obj(garment)
    body_obj = _obj(body)
    out = {"garment": ob.name}
    with CL._NoMask(body_obj):
        me = ob.data
        Xb = np.array([v.co[:] for v in me.vertices]) @ np.array(ob.matrix_world)[:3, :3].T + \
            np.array(ob.matrix_world)[:3, 3]
        sd = body_penetration(Xb, body_obj, 0.08)
        out["base_inside_body_pct"] = round(float(np.nanmean(sd < -0.001) * 100), 2)
        out["base_standoff_mm_p50"] = round(float(np.nanmedian(sd)) * 1000, 1)
        d = np.abs(sd)
        out["panels"] = panel_standoff(me, Xb, d)
        out["openings"] = boundary_loop_stats(me, Xb, body_obj)
        n_isl, sizes = islands(me)
        out["islands"] = n_isl
        # inverted faces: face normal pointing into the body
        from . import construction as CN
        surf = CN.Surface(body_obj)
        inv = 0
        for p in me.polygons:
            c = ob.matrix_world @ p.center
            loc, n, _, _ = surf.nearest(c, 0.15)
            if loc is not None and (ob.matrix_world.to_3x3() @ p.normal).dot(n) < -0.2:
                inv += 1
        out["inverted_face_pct"] = round(inv / max(len(me.polygons), 1) * 100, 2)
        sol = next((m for m in ob.modifiers if m.type == "SOLIDIFY"), None)
        out["thickness_mm"] = round(sol.thickness * 1000, 2) if sol else 0.0
        parts = {}
        for ch in ob.children:
            if ch.type != "MESH":
                continue
            Vc, Fc = _eval_world(ch)
            sdc = body_penetration(Vc[:: max(1, len(Vc) // 3000)], body_obj, 0.05)
            sol_c = next((m for m in ch.modifiers if m.type == "SOLIDIFY"), None)
            parts[ch.name] = {"inside_body_pct": round(float(np.nanmean(sdc < -0.0005) * 100), 2),
                              "standoff_mm_p50": round(float(np.nanmedian(sdc)) * 1000, 1),
                              "thickness_mm": round(sol_c.thickness * 1000, 2) if sol_c else 0.0}
        out["parts"] = parts
        if self_isect:
            V, F = _eval_world(ob)
            out["eval_faces"] = len(F)
            out["self_intersecting_pairs"] = self_intersections(V, F)
        st = strain(me)
        if st is not None and len(st):
            out["strain"] = {q: round(float(np.percentile(st, q)), 3) for q in (5, 50, 95)}
    return out


def paint_strain(ob, lo=0.85, hi=1.25):
    """Per-face-corner colour attribute 'bh_strain' from 3D/pattern edge-length ratio:
    blue = compressed (< lo), white = 1.0, red = stretched (> hi). Diagnostic only."""
    me = ob.data
    lay = me.uv_layers.get("grain")
    if lay is None:
        return None
    col = me.color_attributes.get("bh_strain") or me.color_attributes.new("bh_strain", "FLOAT_COLOR", "CORNER")
    for poly in me.polygons:
        li = list(poly.loop_indices)
        r = []
        for a, b in zip(li, li[1:] + li[:1]):
            va, vb = me.loops[a].vertex_index, me.loops[b].vertex_index
            l2 = (Vector(lay.data[a].uv) - Vector(lay.data[b].uv)).length
            if l2 > 1e-6:
                r.append((me.vertices[va].co - me.vertices[vb].co).length / l2)
        s = max(r, key=lambda x: abs(math.log(x))) if r else 1.0
        if s >= 1:
            t = min((s - 1) / (hi - 1), 1.0)
            c = (1.0, 1 - t, 1 - t, 1)
        else:
            t = min((1 - s) / (1 - lo), 1.0)
            c = (1 - t, 1 - t * 0.6, 1.0, 1)
        for l in li:
            col.data[l].color = c
    return col.name


def diag_material(attr="bh_strain"):
    m = bpy.data.materials.get("BH_Diag_" + attr) or bpy.data.materials.new("BH_Diag_" + attr)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    a = nt.nodes.new("ShaderNodeAttribute")
    a.attribute_name = attr
    bs = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bs.inputs["Roughness"].default_value = 0.7
    o = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(a.outputs["Color"], bs.inputs["Base Color"])
    nt.links.new(bs.outputs[0], o.inputs[0])
    return m


def store_strain(ob):
    """Per-vertex area stretch ('bh_stretch' = 3D area / pattern area of the incident faces, before
    thickness) for stretch-dependent shading: knit loops open, yarn shows through, sheen drops."""
    me = ob.data
    lay = me.uv_layers.get("grain")
    if lay is None:
        return None
    acc = np.zeros(len(me.vertices))
    w = np.zeros(len(me.vertices))
    for p in me.polygons:
        uv = [lay.data[l].uv for l in p.loop_indices]
        a2 = 0.5 * abs(sum(uv[i][0] * uv[(i + 1) % len(uv)][1] - uv[(i + 1) % len(uv)][0] * uv[i][1]
                           for i in range(len(uv))))
        if a2 < 1e-9:
            continue
        r = p.area / a2
        for v in p.vertices:
            acc[v] += r * p.area
            w[v] += p.area
    s = np.where(w > 0, acc / np.maximum(w, 1e-12), 1.0).astype(np.float32)
    at = me.attributes.get("bh_stretch") or me.attributes.new("bh_stretch", "FLOAT", "POINT")
    at.data.foreach_set("value", s)
    return float(np.median(s))
