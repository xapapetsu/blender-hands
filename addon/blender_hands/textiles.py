"""Physically informed textile library (round 7, Phase 7B).

One entry per textile with three layers:
  phys    real-world reference values: areal density (gsm), thickness (mm), construction, stretch
          (% at moderate load, weft/warp), Cusick drape coefficient target (18 cm disc, 30 cm specimen)
  sim     Blender cloth parameters. Tension/shear/compression are set from the construction and
          stretch class; BENDING is calibrated per textile with the virtual Cusick drape test below
          until the simulated drape coefficient matches phys.dc (see `calibrate`)
  shader  fabrics.py shader kind + overrides (roughness, sheen, transmission...); Phase 7C owns these

Blender limitations (documented approximations):
  - cloth is isotropic: warp/weft differences (denim warp vs weft, jersey course vs wale) cannot be
    represented; the stiffer direction is used for tension
  - Blender stiffness values are not SI; they are relative to vertex mass and mesh resolution. All
    calibration is done at h = 1 cm (the garment builder's default) and mass = gsm-scaled
  - true thickness is a render-time Solidify; the solver only knows collision distance
  - drape coefficient targets are literature *ranges* (Cusick 1965/1968; Sanad et al. 2012) reduced
    to a mid value; they are marked approx and should be replaced by measured values when available
"""
import math

import bmesh
import bpy
import numpy as np

from .ops import command

#                       gsm  thick  construction  stretch%(weft,warp)  dc    friction damping
TEXTILES = {
    "cotton_jersey_light": dict(phys=(140, 0.6, "knit", (35, 15), 0.38), fr=6.0, damp=5, shader="jersey"),
    "cotton_jersey_heavy": dict(phys=(240, 0.9, "knit", (25, 10), 0.52), fr=6.5, damp=5, shader="jersey",
                                sh={"rough": 0.9}),
    "french_terry":        dict(phys=(300, 1.4, "knit", (20, 8), 0.60), fr=7.0, damp=6, shader="jersey"),
    "fleece_brushed":      dict(phys=(320, 2.2, "knit", (20, 8), 0.66), fr=8.0, damp=6, shader="jersey",
                                sh={"rough": 0.95, "sheen": 0.55}),
    "rib_knit":            dict(phys=(220, 1.2, "knit", (80, 20), 0.45), fr=7.0, damp=6, shader="rib"),
    "cotton_elastane":     dict(phys=(200, 0.7, "knit", (60, 40), 0.40), fr=5.0, damp=5, shader="jersey"),
    # compression knits: high power (recovery force) despite high elongation -> tension set explicitly;
    # skin/knit friction is high (they grip): friction raised (Blender units)
    "athletic_compression": dict(phys=(230, 0.8, "knit", (120, 90), 0.42), fr=9.0, damp=5, shader="spandex",
                                 ten=28.0),
    "swim_tricot":         dict(phys=(190, 0.6, "knit", (150, 100), 0.35), fr=8.0, damp=4, shader="swim",
                                ten=22.0),
    "denim_rigid":         dict(phys=(400, 1.0, "woven", (2, 1), 0.82), fr=5.0, damp=4, shader="denim"),
    "denim_stretch":       dict(phys=(340, 0.9, "woven", (18, 2), 0.74), fr=5.0, damp=4, shader="denim"),
    "cotton_poplin":       dict(phys=(110, 0.25, "woven", (2, 1), 0.62), fr=3.5, damp=3, shader="twill",
                                sh={"structure": "plain", "pitch": 0.0003}),
    "chino_twill":         dict(phys=(260, 0.6, "woven", (2, 1), 0.72), fr=4.0, damp=4, shader="twill"),
    "linen":               dict(phys=(170, 0.35, "woven", (2, 1), 0.68), fr=4.5, damp=3, shader="canvas",
                                sh={"rough": 0.82, "slub": 0.25, "pitch": 0.0006}),
    "wool_suiting":        dict(phys=(260, 0.5, "woven", (4, 2), 0.58), fr=5.0, damp=5, shader="twill",
                                sh={"rough": 0.86, "sheen": 0.25}),
    "polyester_plain":     dict(phys=(120, 0.2, "woven", (2, 1), 0.50), fr=2.5, damp=3, shader="nylon"),
    "nylon_taffeta":       dict(phys=(70, 0.12, "woven", (2, 1), 0.55), fr=2.0, damp=2, shader="nylon"),
    "silk_charmeuse":      dict(phys=(80, 0.15, "woven", (3, 2), 0.24), fr=1.5, damp=2, shader="satin",
                                sh={"rough": 0.34}),
    "satin_poly":          dict(phys=(110, 0.2, "woven", (2, 1), 0.36), fr=1.5, damp=2, shader="satin"),
    "viscose_crepe":       dict(phys=(120, 0.3, "woven", (3, 2), 0.30), fr=2.5, damp=2, shader="crepe"),
    "leather_lamb":        dict(phys=(600, 1.0, "sheet", (8, 5), 0.90), fr=6.0, damp=6, shader="leather"),
    "suede":               dict(phys=(550, 1.2, "sheet", (10, 6), 0.86), fr=8.0, damp=6, shader="leather",
                                sh={"rough": 0.95, "sheen": 0.45, "coat": 0.0}),
    "rubber":              dict(phys=(900, 2.0, "sheet", (300, 300), 0.95), fr=9.0, damp=8, shader="rubber"),
    "shoe_mesh":           dict(phys=(250, 1.5, "knit", (30, 10), 0.80), fr=6.0, damp=6, shader="lace",
                                sh={"structure": "mesh", "pitch": 0.0028, "alpha": False}),
}

# bending calibrated with calibrate() (virtual Cusick, h = 1 cm); loaded from textile_calibration.json
BEND_CAL = {}


def load_calibration():
    import json
    import os
    if BEND_CAL:
        return BEND_CAL
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textile_calibration.json")
    if os.path.exists(p):
        for k, v in json.load(open(p)).items():
            BEND_CAL[k] = v["bend"]
    return BEND_CAL


def tension_for(stretch_pct, construction):
    """Blender tension from stretch class (empirical: woven 40-80, knit 6-20, sheets 40)."""
    s = max(stretch_pct[0], stretch_pct[1] * 1.5)
    if construction == "woven":
        return float(np.interp(s, [1, 5, 20], [80, 45, 25]))
    if construction == "sheet":
        return 60.0 if s < 50 else 8.0
    return float(np.interp(s, [10, 40, 150], [20, 10, 5]))


def mech(name, bend=None, garment=True):
    """MECH tuple for the pattern engine: (gsm, tension, compr, shear, bend, friction, damping,
    thickness_m, kind)."""
    t = TEXTILES[name]
    gsm, thick, cons, stretch, dc = t["phys"]
    ten = t.get("ten", tension_for(stretch, cons))
    shear = ten * (0.25 if cons == "woven" else 0.3)
    compr = ten * (0.08 if cons != "sheet" else 0.5)       # leather resists buckling, cloth does not
    E = bend if bend is not None else BEND_CAL.get(name, 1.0)
    # Effective stiffness E = bending / relative mass. Blender cloth falls through colliders above
    # bending ~100 (measured: bend 200 -> specimen tunnels through the drape disc), so stiffer
    # textiles keep bend <= 60 and lose mass instead (same gravity/bending ratio, stable solver).
    bmax = BEND_MAX if not garment else BEND_MAX_GARMENT
    b, mscale = (E, 1.0) if E <= bmax else (bmax, max(bmax / E, MASS_MIN if garment else 0.0))
    kind = "knit" if cons == "knit" else "woven"
    return (gsm * mscale, ten, compr, shear, b, t["fr"], t["damp"], thick / 1000.0, kind)


BEND_MAX = 60.0
# In full garment sims (sewing springs + body collisions) vertex mass below ~0.25x made stiff denim
# crumple and invert (jeans: 34 % inverted faces, F016); garments therefore saturate at E = 240,
# i.e. denim/leather drape less stiffly than their calibrated targets (documented limitation).
MASS_MIN = 0.25
# E002 revisited: the tunnelling at high bending is a TIMESTEP problem - quality 20 holds bend 200,
# quality 35 holds bend 600 (drape test). Garments therefore keep real mass up to bend 1000 and the
# solver quality is scaled with bending (patterns.sew_simulate: q ~ 10*sqrt(bend/50)).
BEND_MAX_GARMENT = 1000.0


# ------------------------------------------------------------------ virtual Cusick drape test
def _circle_panel(radius, h, rng):
    from . import patterns as PT
    n = max(24, int(2 * math.pi * radius / h))
    ang = np.linspace(0, 2 * math.pi, n, endpoint=False)
    pts = np.c_[np.cos(ang), np.sin(ang)] * radius
    P = PT.Panel("drape", [("edge", np.r_[pts, pts[:1]])])
    return PT.mesh_panel(P, h, rng)


def drape_test(m, frames=110, h=0.01, seed=0, keep=False, quality=10):
    """Cusick-style drape: 30 cm specimen on an 18 cm disc. Returns drape coefficient,
    node (fold) count and the mesh name if keep. m = MECH tuple."""
    rng = np.random.default_rng(seed)
    V2, T, _, _ = _circle_panel(0.15, h, rng)
    sc = bpy.context.scene
    z0 = 0.5
    me = bpy.data.meshes.new("_drape")
    me.from_pydata([(x, y, z0 + 0.003) for x, y in V2], [], T.tolist())
    ob = bpy.data.objects.new("_drape", me)
    sc.collection.objects.link(ob)
    bpy.ops.mesh.primitive_cylinder_add(radius=0.09, depth=0.02, location=(0, 0, z0 - 0.01), vertices=96)
    disc = bpy.context.active_object
    disc.name = "_disc"
    disc.modifiers.new("Collision", "COLLISION")
    disc.collision.thickness_outer = 0.001
    disc.collision.cloth_friction = 10
    gsm, ten, comp, shear, bend, fric, damp, thick, kind = m
    cl = ob.modifiers.new("Cloth", "CLOTH")
    s = cl.settings
    s.quality = quality
    s.mass = 0.15 * gsm / 160.0
    s.tension_stiffness = ten
    s.compression_stiffness = comp
    s.shear_stiffness = shear
    s.bending_stiffness = bend
    s.bending_model = "ANGULAR"
    s.tension_damping = s.compression_damping = s.shear_damping = damp
    s.air_damping = 1.0
    cs = cl.collision_settings
    cs.distance_min = 0.0025
    cs.use_self_collision = True
    cs.self_distance_min = 0.002
    cs.friction = fric
    cl.point_cache.frame_end = frames
    sc.frame_start, sc.frame_end = 1, frames
    # tiny asymmetric perturbation so buckling chooses folds naturally
    for i, v in enumerate(me.vertices):
        v.co.z += 0.0004 * math.sin(7.0 * v.co.x + 3.0 * v.co.y + seed)
    for f in range(1, frames + 1):
        sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    X = np.array([v.co[:] for v in ob.evaluated_get(dg).data.vertices])
    # shadow area by rasterising the projected triangles
    res = 0.002
    g = np.zeros((int(0.34 / res), int(0.34 / res)), bool)
    off = 0.17
    for t in T:
        p = (X[t, :2] + off) / res
        lo = np.floor(p.min(0)).astype(int)
        hi = np.ceil(p.max(0)).astype(int)
        xs, ys = np.meshgrid(np.arange(lo[0], hi[0] + 1), np.arange(lo[1], hi[1] + 1))
        q = np.c_[xs.ravel(), ys.ravel()] + 0.5
        a, b_, c = p
        d1 = (q[:, 0] - b_[0]) * (a[1] - b_[1]) - (a[0] - b_[0]) * (q[:, 1] - b_[1])
        d2 = (q[:, 0] - c[0]) * (b_[1] - c[1]) - (b_[0] - c[0]) * (q[:, 1] - c[1])
        d3 = (q[:, 0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (q[:, 1] - a[1])
        inside = ~(((d1 < 0) | (d2 < 0) | (d3 < 0)) & ((d1 > 0) | (d2 > 0) | (d3 > 0)))
        qi = q[inside].astype(int)
        ok = (qi[:, 0] >= 0) & (qi[:, 1] >= 0) & (qi[:, 0] < g.shape[0]) & (qi[:, 1] < g.shape[1])
        g[qi[ok, 0], qi[ok, 1]] = True
    A_sh = g.sum() * res * res
    A_d, A_s = math.pi * 0.09 ** 2, math.pi * 0.15 ** 2
    dc = (A_sh - A_d) / (A_s - A_d)
    # nodes: count radius maxima of the rim profile
    rim = X[np.linalg.norm(V2, axis=1) > 0.145]
    ang = np.arctan2(rim[:, 1], rim[:, 0])
    rr = np.linalg.norm(rim[:, :2], axis=1)
    o = np.argsort(ang)
    r = np.convolve(np.r_[rr[o][-3:], rr[o], rr[o][:3]], np.ones(5) / 5, "same")[3:-3]
    nodes = int(np.sum((r > np.roll(r, 1)) & (r > np.roll(r, -1)) & (r > np.median(r))))
    if not keep:
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        bpy.data.objects.remove(disc)
    if X[:, 2].min() - z0 < -0.2:          # fell through / exploded: invalid measurement
        dc = float("nan")
    return {"dc": round(float(dc), 3), "nodes": nodes, "z_min": round(float(X[:, 2].min() - z0), 3),
            "object": ob.name if keep else None}


def calibrate(name, lo=0.01, hi=80.0, iters=7):
    """Bisection on log(bending) until the virtual drape coefficient hits the textile's target."""
    target = TEXTILES[name]["phys"][4]
    best = None
    for _ in range(iters):
        b = math.sqrt(lo * hi)
        r = drape_test(mech(name, bend=b, garment=False))
        if best is None or abs(r["dc"] - target) < abs(best[1]["dc"] - target) or best[1]["dc"] != best[1]["dc"]:
            best = (b, r)            # keep the closest (drape is noisy, not strictly monotone)
        if not (r["dc"] >= target):        # nan (unstable) counts as 'too limp'? no -> stiffer side
            lo = b
        else:
            hi = b
    return {"textile": name, "bend": round(best[0], 4), "dc": best[1]["dc"], "target": target,
            "nodes": best[1]["nodes"]}


@command(mutates=True)
def textile_drape_test(textile, bend=None, keep=False):
    """Virtual Cusick drape test (30 cm specimen, 18 cm disc) for a library textile: drape
    coefficient (shadow area ratio), node/fold count. Use to calibrate or verify a preset."""
    return drape_test(mech(textile, bend=bend, garment=False), keep=keep)


@command(mutates=False)
def textile_library():
    """List the textile library with physical targets, simulation parameters and shader kind."""
    out = {}
    for k, t in TEXTILES.items():
        gsm, thick, cons, stretch, dc = t["phys"]
        out[k] = {"gsm": gsm, "thickness_mm": thick, "construction": cons, "stretch_pct": stretch,
                  "drape_coefficient_target": dc, "calibrated_bend": BEND_CAL.get(k),
                  "mech": mech(k)[:8], "shader": t["shader"]}
    return out
