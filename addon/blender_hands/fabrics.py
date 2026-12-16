"""Fabric library v2: shader + cloth-simulation properties per fabric (knowledge/clothing_study.md §5).

Structure follows the fabric grain (the garment's `grain` UV: u around the body, v along it, in
metres) so knit wales run down the body, denim twill rises at 45 deg and stitches dash along seams.
Construction lines (seams, hems, topstitching) are true displacement + bump from per-vertex signed
distance attributes written by clothing/construction. Fabric identity at a distance comes from:
heather mottling (jersey), warp slub streaks + abraded ridges + seam fade (denim), stretch whitening
(spandex), wales (rib), anisotropic sheen along the grain (satin), and cavity darkening in folds.
"""
import math
import bpy

from .ops import command

FABRICS = {
    "jersey": {"color": (0.78, 0.76, 0.72), "rough": 0.88, "sheen": 0.35, "sheen_rough": 0.45, "structure": "knit",
               "pitch": 0.0008, "heather": 0.05, "thickness": 0.0008,
               "cloth": {"mass": 0.15, "tension": 10, "shear": 4, "bending": 1.0}},
    "rib": {"color": (0.75, 0.74, 0.72), "rough": 0.88, "sheen": 0.3, "structure": "rib", "pitch": 0.0024,
            "heather": 0.06, "thickness": 0.0014, "cloth": {"mass": 0.2, "tension": 12, "shear": 5, "bending": 0.2}},
    "cotton_knit": {"color": (0.8, 0.8, 0.8), "rough": 0.9, "sheen": 0.3, "structure": "knit", "pitch": 0.001,
                    "heather": 0.05, "thickness": 0.0009,
                    "cloth": {"mass": 0.15, "tension": 10, "shear": 4, "bending": 0.08}},
    # Compression / swim knits (round 7, 7D): nylon-elastane jersey is diffuse-dominant with a soft
    # grazing sheen and a visible fine knit (wale pitch ~0.5-0.6 mm). The old values (rough 0.58,
    # full specular, smooth noise 'micro') rendered as vinyl/latex ("painted on", audit #10).
    "spandex": {"color": (0.03, 0.03, 0.035), "rough": 0.7, "spec": 0.3, "sheen": 0.2, "sheen_rough": 0.45,
                "structure": "knit", "pitch": 0.00055, "knit_depth": 0.35, "stretch_white": 0.09,
                # "compress_wrinkle": opt-in only -- shader ripples read as rib stripes or not at all at
                # full-body scale (E003); joint wrinkles need posed geometry
                "thickness": 0.0006, "cloth": {"mass": 0.12, "tension": 6, "shear": 3, "bending": 0.05}},
    "swim": {"color": (0.08, 0.12, 0.35), "rough": 0.66, "spec": 0.32, "sheen": 0.45, "sheen_rough": 0.45,
             "structure": "knit", "pitch": 0.0005, "knit_depth": 0.3, "stretch_white": 0.14, "thickness": 0.0007,
             "cloth": {"mass": 0.12, "tension": 6, "shear": 3, "bending": 0.05}},
    "sheer": {"color": (0.02, 0.018, 0.018), "rough": 0.45, "sheen": 0.5, "structure": "micro", "pitch": 0.0004,
              "alpha": True, "thickness": 0.0002, "cloth": {"mass": 0.05, "tension": 5, "shear": 2, "bending": 0.02}},
    "denim": {"color": (0.012, 0.024, 0.068), "rough": 0.84, "sheen": 0.08, "structure": "twill", "pitch": 0.0013,
              "wash": True, "slub": 0.07, "abrade": 0.2, "seam_fade": 0.35, "thread": (0.55, 0.3, 0.07),
              "thickness": 0.0011, "cloth": {"mass": 0.45, "tension": 40, "shear": 20, "bending": 6.0}},
    "twill": {"color": (0.42, 0.36, 0.26), "rough": 0.8, "sheen": 0.1, "structure": "twill", "pitch": 0.0009,
              "slub": 0.05, "thickness": 0.0008, "cloth": {"mass": 0.3, "tension": 25, "shear": 12, "bending": 2.0}},
    # matte drapey wovens: viscose crepe (fine pebbled plain weave, soft sheen), nylon taffeta
    "crepe": {"color": (0.45, 0.12, 0.12), "rough": 0.74, "sheen": 0.22, "sheen_rough": 0.5, "structure": "crepe",
              "pitch": 0.0009, "bump_dist": 0.9, "heather": 0.02, "thickness": 0.0003, "cloth": {}},
    # nylon/polyester plain weaves: rough 0.5 drew wet-plastic highlights on the swatch rig (7C)
    "nylon": {"color": (0.1, 0.1, 0.11), "rough": 0.6, "spec": 0.4, "sheen": 0.35, "sheen_rough": 0.35, "structure": "plain",
              "pitch": 0.0004, "thickness": 0.0002, "cloth": {}},
    # satin: the highlight comes from long warp floats -> anisotropic and tinted by the dye. rough 0.22
    # isotropic-looking white blobs read as plastic (7C swatch rig)
    "satin": {"color": (0.55, 0.12, 0.14), "rough": 0.32, "sheen": 0.4, "aniso": 0.85, "spec_tint": 0.55, "structure": "micro",
              "pitch": 0.0003, "thickness": 0.0004, "cloth": {"mass": 0.1, "tension": 8, "shear": 3, "bending": 0.03}},
    "canvas": {"color": (0.85, 0.84, 0.8), "rough": 0.85, "sheen": 0.05, "structure": "plain", "pitch": 0.0009,
               "slub": 0.06, "cloth": {"mass": 0.4, "tension": 40, "shear": 20, "bending": 5}},
    "rubber": {"color": (0.82, 0.82, 0.8), "rough": 0.62, "sheen": 0.0, "structure": "none", "cloth": {}},
    "rubber_dark": {"color": (0.03, 0.03, 0.03), "rough": 0.7, "sheen": 0.0, "structure": "none", "cloth": {}},
    # leather: semi-matte aniline/nappa (rough 0.52, thin coat). rough 0.45 + coat 0.12 + edge wear from
    # mild convexity read as glossy vinyl and lifted a 0.05 albedo to mid brown (jacket s9, F023)
    # 7C: rough 0.52 + coat 0.05 still read as wet plastic on the swatch rig: uniform gloss. Real
    # nappa is satin-matte, the grain pores are duller than the plateaus ("rough_grain") and the
    # colour varies a little hide to hide.
    "leather": {"color": (0.06, 0.035, 0.025), "rough": 0.6, "sheen": 0.06, "coat": 0.03, "coat_rough": 0.45,
                "rough_grain": 0.14, "dye_var": 0.06, "spec_tint": 0.2,
                "structure": "grain", "pitch": 0.0015, "edge_wear": 0.12, "edge_from": 0.65, "cloth": {"mass": 0.6, "tension": 60, "shear": 30, "bending": 10}},
    "lace": {"color": (0.9, 0.88, 0.85), "rough": 0.7, "sheen": 0.3, "structure": "lace", "pitch": 0.004,
             "alpha": True, "cloth": {"mass": 0.08, "tension": 8, "shear": 3, "bending": 0.05}},
}


def _n(nt, t, loc, **inp):
    n = nt.nodes.new(t)
    n.location = loc
    for k, v in inp.items():
        if k in n.inputs:
            n.inputs[k].default_value = v
        else:
            setattr(n, k, v)
    return n


def S(sockets, name):
    """Socket by name among the *enabled* ones (Mix/MapRange carry hidden same-name twins)."""
    for s in sockets:
        if s.name == name and s.enabled:
            return s
    return sockets[name]


class _G:
    """Small node-graph helper."""
    def __init__(self, nt):
        self.nt, self.L, self.y = nt, nt.links, 0

    def node(self, t, **kw):
        self.y -= 160
        return _n(self.nt, t, (-600, self.y), **kw)

    def math(self, op, a, b=None, clamp=False):
        m = self.node("ShaderNodeMath", operation=op)
        m.use_clamp = clamp
        for i, x in enumerate((a, b)):
            if x is None:
                continue
            if isinstance(x, (int, float)):
                m.inputs[i].default_value = x
            else:
                self.L.new(x, m.inputs[i])
        return m.outputs[0]

    def mixc(self, a, b, fac, blend="MIX"):
        m = self.node("ShaderNodeMix", data_type="RGBA", blend_type=blend)
        for name, x in (("A", a), ("B", b), ("Factor", fac)):
            if isinstance(x, (tuple, list)):
                S(m.inputs, name).default_value = (*x[:3], 1) if name != "Factor" else x
            elif isinstance(x, (int, float)):
                S(m.inputs, name).default_value = x
            else:
                self.L.new(x, S(m.inputs, name))
        return S(m.outputs, "Result")

    def maprange(self, v, a, b, c=0.0, d=1.0, smooth=False):
        m = self.node("ShaderNodeMapRange", interpolation_type="SMOOTHSTEP" if smooth else "LINEAR")
        m.inputs["From Min"].default_value = a
        m.inputs["From Max"].default_value = b
        m.inputs["To Min"].default_value = c
        m.inputs["To Max"].default_value = d
        self.L.new(v, m.inputs["Value"])
        return m.outputs["Result"]

    def attr(self, name):
        return self.node("ShaderNodeAttribute", attribute_name=name).outputs["Fac"]

    def band(self, src, centre, half):
        """1 within `half` of value `centre`, smooth falloff to 0 at 2.2*half."""
        d = self.math("ABSOLUTE", self.math("SUBTRACT", src, centre))
        return self.maprange(d, half, half * 2.2, 1.0, 0.0, smooth=True)

    def maxall(self, socks):
        acc = socks[0]
        for s in socks[1:]:
            acc = self.math("MAXIMUM", acc, s)
        return acc


def make_fabric(name, kind, color=None, features=None, overrides=None):
    """kind may be a shader kind (FABRICS) or a textile-library name (textiles.TEXTILES), whose
    shader kind + overrides are used."""
    ov = dict(overrides or {})
    if kind not in FABRICS:
        from . import textiles as _TX
        if kind in _TX.TEXTILES:
            t = _TX.TEXTILES[kind]
            ov = {**t.get("sh", {}), **ov}
            kind = t["shader"]
    spec = dict(FABRICS.get(kind, FABRICS["jersey"]))
    spec.update(ov)
    feats = features or {}
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    g = _G(nt)
    L = nt.links
    out = _n(nt, "ShaderNodeOutputMaterial", (1200, 0))
    b = _n(nt, "ShaderNodeBsdfPrincipled", (900, 0))
    col = tuple(color)[:3] if color else spec["color"]
    b.inputs["Roughness"].default_value = spec["rough"]
    if "spec" in spec:
        b.inputs["Specular IOR Level"].default_value = spec["spec"]
    b.inputs["Sheen Weight"].default_value = spec.get("sheen", 0.0)
    b.inputs["Sheen Roughness"].default_value = spec.get("sheen_rough", 0.4)
    if spec.get("coat"):
        b.inputs["Coat Weight"].default_value = spec["coat"]
        b.inputs["Coat Roughness"].default_value = spec.get("coat_rough", 0.25)
    grain = bool(feats.get("grain"))
    if grain:
        uvn = g.node("ShaderNodeUVMap", uv_map="grain")
        P = uvn.outputs["UV"]                                  # (u, v, 0) metres along the grain
    else:
        P = g.node("ShaderNodeTexCoord").outputs["Object"]
    if spec.get("spec_tint"):
        t_ = spec["spec_tint"]
        cc = tuple(color)[:3] if color else spec["color"]
        b.inputs["Specular Tint"].default_value = (*(1 - t_ + t_ * min(1.0, c_ * 4) for c_ in cc), 1)
    if spec.get("aniso"):
        b.inputs["Anisotropic"].default_value = spec["aniso"]
        if grain:
            tg = g.node("ShaderNodeTangent", direction_type="UV_MAP", uv_map="grain")
            L.new(tg.outputs["Tangent"], b.inputs["Tangent"])
    pitch = spec.get("pitch", 0.001)
    st = spec.get("structure", "none")
    colr = g.node("ShaderNodeRGB").outputs[0]
    colr.default_value = (*col, 1)
    C = colr
    fine_h = None          # fine weave/knit height (bump only)
    disp_parts = []        # true displacement contributions (metres)

    def mapped(sx, sy, sz=1.0, rot=0.0):
        mp = g.node("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (sx, sy, sz)
        mp.inputs["Rotation"].default_value = (0, 0, rot)
        L.new(P, mp.inputs["Vector"])
        return mp.outputs["Vector"]

    WAVE_K = 0.31416          # Blender wave bands: period = 2*pi / (20 * scale)
    if st in ("knit", "rib"):
        w = g.node("ShaderNodeTexWave", wave_type="BANDS", bands_direction="X")
        w.inputs["Scale"].default_value = WAVE_K / pitch
        w.inputs["Distortion"].default_value = 0.3 if st == "knit" else 0.05
        L.new(mapped(1, 1), w.inputs["Vector"])
        fine_h = w.outputs["Fac"]
        # (rib wales stay bump-only: true displacement at 2.4 mm aliases into ruffles on a band mesh)
    elif st == "twill":
        w = g.node("ShaderNodeTexWave", wave_type="BANDS", bands_direction="X")
        w.inputs["Scale"].default_value = WAVE_K / pitch
        w.inputs["Distortion"].default_value = 0.0
        L.new(mapped(1, 1, rot=0.785), w.inputs["Vector"])
        fine_h = w.outputs["Fac"]
        # weft (white) peeking between indigo floats: a fine *noise* speckle, not the regular twill
        # bands (regular bands alias into moire at full-body render scale)
        sp = g.node("ShaderNodeTexNoise")
        sp.inputs["Scale"].default_value = 1.0
        sp.inputs["Detail"].default_value = 2.0
        L.new(mapped(1 / 0.0009, 1 / 0.0009), sp.inputs["Vector"])
        C = g.mixc(C, tuple(min(1, c * 3 + 0.1) for c in col), g.maprange(sp.outputs["Fac"], 0.6, 0.85, 0.0, 0.25))
    elif st == "plain":
        w = g.node("ShaderNodeTexChecker")
        w.inputs["Scale"].default_value = 1.0 / pitch
        L.new(P, w.inputs["Vector"])
        fine_h = w.outputs["Fac"]
    elif st == "micro":
        w = g.node("ShaderNodeTexNoise")
        w.inputs["Scale"].default_value = 1.0 / pitch
        L.new(P, w.inputs["Vector"])
        fine_h = w.outputs["Fac"]
    elif st == "grain":
        v = g.node("ShaderNodeTexVoronoi")
        v.inputs["Scale"].default_value = 1.0 / pitch
        L.new(P, v.inputs["Vector"])
        fine_h = v.outputs["Distance"]
        if spec.get("rough_grain"):
            # pores (cell centres, low distance) duller than the plateaus between them
            rg = g.maprange(v.outputs["Distance"], 0.1, 0.6, spec["rough"] + spec["rough_grain"],
                            spec["rough"] - spec["rough_grain"] * 0.5)
            L.new(rg, b.inputs["Roughness"])
    elif st == "crepe":
        # crepe: over-twisted yarns pebble the surface -- an irregular fine crinkle, no regular weave
        n_ = g.node("ShaderNodeTexNoise")
        n_.inputs["Scale"].default_value = 1.0 / pitch
        n_.inputs["Detail"].default_value = 4.0
        n_.inputs["Distortion"].default_value = 1.2
        L.new(P, n_.inputs["Vector"])
        fine_h = n_.outputs["Fac"]
    elif st == "mesh":
        # engineered mesh (shoe uppers, sports panels): a regular staggered grid of round holes that
        # show the dark lining beneath (cos(u) * cos(v) peaks on a diagonal lattice). A Voronoi
        # cell pattern read as terrazzo (7C swatch rig).
        sx = g.node("ShaderNodeSeparateXYZ")
        L.new(P, sx.inputs[0])
        cu = g.math("COSINE", g.math("MULTIPLY", sx.outputs["X"], 2 * math.pi / pitch))
        cv_ = g.math("COSINE", g.math("MULTIPLY", sx.outputs["Y"], 2 * math.pi / pitch))
        hole = g.maprange(g.math("MULTIPLY", cu, cv_), 0.5, 0.62, 0.0, 1.0, smooth=True)
        C = g.mixc(C, tuple(c * 0.25 for c in col), hole)
        fine_h = g.math("SUBTRACT", 1.0, hole)
    elif st == "lace":
        v = g.node("ShaderNodeTexVoronoi", feature="DISTANCE_TO_EDGE")
        v.inputs["Scale"].default_value = 1.0 / pitch
        L.new(P, v.inputs["Vector"])
        L.new(g.maprange(v.outputs["Distance"], 0.04, 0.08, 1.0, 0.0), b.inputs["Alpha"])
        fine_h = v.outputs["Distance"]
    def cells(su, sv, fill=0.48):
        """Fibre flecks on the grain: one random value per jittered Voronoi cell (su x sv metres),
        shaped to a soft lens inside the cell. (7C: per-cell white noise on a FLOOR grid drew
        rectangular pixel blocks at macro distance -- heather, slub and linen read digital. Smooth
        noise + a threshold draws contour lines that read as wood grain.)"""
        mp = g.node("ShaderNodeVectorMath", operation="MULTIPLY")
        mp.inputs[1].default_value = (1.0 / su, 1.0 / sv, 1.0)
        L.new(P, mp.inputs[0])
        vo = g.node("ShaderNodeTexVoronoi", voronoi_dimensions="3D", feature="F1")
        vo.inputs["Scale"].default_value = 1.0
        vo.inputs["Randomness"].default_value = 1.0
        L.new(mp.outputs["Vector"], vo.inputs["Vector"])
        sep = g.node("ShaderNodeSeparateColor")
        L.new(vo.outputs["Color"], sep.inputs["Color"])
        lens = g.maprange(vo.outputs["Distance"], fill * 0.45, fill, 1.0, 0.0, smooth=True)
        # outside the lens the value falls to 0.5 (neutral: neither light nor dark fleck)
        return g.math("ADD", 0.5, g.math("MULTIPLY", g.math("SUBTRACT", sep.outputs["Red"], 0.5), lens))

    # heather: fibre flecks, lighter and darker yarns (0.7 x 2.2 mm cells along the wales)
    if spec.get("heather") and grain:
        hv = cells(0.0007, 0.0022, 0.6)
        amt = spec["heather"]
        C = g.mixc(C, tuple(min(1, c * 1.7 + 0.03) for c in col), g.maprange(hv, 0.8, 1.0, 0.0, amt * 8))
        C = g.mixc(C, tuple(c * 0.55 for c in col), g.maprange(hv, 0.2, 0.0, 0.0, amt * 7))
    # slub: thicker warp yarn segments = short straight vertical streaks (iconic on denim)
    if spec.get("slub") and grain:
        sv_ = cells(0.0011, 0.022, 0.7)
        C = g.mixc(C, tuple(min(1, c * 2.4 + 0.05) for c in col), g.maprange(sv_, 0.7, 1.0, 0.0, spec["slub"] * 2.5))
    # large-scale tone variation (dye lot, wear)
    lz = g.node("ShaderNodeTexNoise")
    lz.inputs["Scale"].default_value = 5.0
    lz.inputs["Detail"].default_value = 3.0
    L.new(g.node("ShaderNodeTexCoord").outputs["Object"], lz.inputs["Vector"])
    # (0.08 read as cloudy blotches on the full-body swatch; dye-lot variation is barely visible)
    C = g.mixc(C, lz.outputs["Color"], spec.get("dye_var", 0.03), blend="OVERLAY")
    if spec.get("wash"):
        # denim wash: lighter on front thighs/seat (object-space normal stays put on a turntable)
        sep = g.node("ShaderNodeSeparateXYZ")
        L.new(g.node("ShaderNodeTexCoord").outputs["Normal"], sep.inputs[0])
        wn = g.node("ShaderNodeTexNoise")
        wn.inputs["Scale"].default_value = 3.0
        L.new(g.node("ShaderNodeTexCoord").outputs["Object"], wn.inputs["Vector"])
        fr = g.maprange(sep.outputs["Y"], -0.2, -0.9, 0.0, 1.0)
        C = g.mixc(C, (0.05, 0.095, 0.19), g.math("MULTIPLY", g.math("MULTIPLY", fr, wn.outputs["Fac"]), 0.55))
        # placed wear (jeans: pattern_bottoms._denim_wear; 0 where the attribute is absent): faded
        # thigh/knee/seat broken up by fine noise so it reads as fibre loss, not a painted patch,
        # and pale whisker streaks at the hip crease
        fz = g.node("ShaderNodeTexNoise")
        fz.inputs["Scale"].default_value = 1.0 / 0.006
        fz.inputs["Detail"].default_value = 3.0
        L.new(P, fz.inputs["Vector"])
        wear_ = g.math("MULTIPLY", g.attr("bh_wear"), g.maprange(fz.outputs["Fac"], 0.3, 0.7, 0.45, 1.0))
        C = g.mixc(C, (0.16, 0.26, 0.4), g.math("MULTIPLY", wear_, spec.get("wear_amt", 0.5)))
        # whiskers: 6 tapered streaks fanning up from the inseam toward the hip (bh_wx/bh_wz in m)
        wx_, wz_ = g.attr("bh_wx"), g.attr("bh_wz")
        streaks = []
        for k, (z0, x0, L_, sl) in enumerate(((-0.02, -0.03, 0.10, 0.22), (-0.035, -0.02, 0.09, 0.27),
                                              (-0.048, -0.035, 0.11, 0.2), (-0.062, -0.015, 0.08, 0.3),
                                              (-0.076, -0.03, 0.09, 0.24), (-0.09, -0.02, 0.07, 0.28))):
            t_ = g.maprange(wx_, x0, x0 + L_, 0.0, 1.0)                   # 0..1 along the streak
            prof = g.math("POWER", g.math("SINE", g.math("MULTIPLY", t_, math.pi)), 1.5)
            cen = g.math("ADD", z0, g.math("MULTIPLY", g.math("SUBTRACT", wx_, x0), sl))
            dz = g.math("ABSOLUTE", g.math("SUBTRACT", wz_, cen))
            line = g.maprange(dz, 0.0006, 0.0024, 1.0, 0.0, smooth=True)
            streaks.append(g.math("MULTIPLY", g.math("MULTIPLY", line, prof), 1.0 - 0.1 * k))
        wsum = g.maxall(streaks)
        wk = g.math("MULTIPLY", g.math("MULTIPLY", wsum, g.math("MINIMUM", g.math("MULTIPLY", g.attr("bh_whisker"), 3.0), 1.0)),
                    g.maprange(fz.outputs["Fac"], 0.35, 0.65, 0.45, 1.0))
        C = g.mixc(C, (0.24, 0.35, 0.5), g.math("MULTIPLY", wk, spec.get("whisker_amt", 0.4)))
    # fold-scale curvature: valleys darker (cavity), denim ridges abrade, spandex whitens over curves
    cv = g.attr("convex")
    cav = g.maprange(cv, -1.0, 0.0, 0.62, 1.0)
    C = g.mixc(C, (0, 0, 0), g.math("SUBTRACT", 1.0, cav))
    if spec.get("abrade"):
        ridge = g.maprange(cv, 0.15, 0.9, 0.0, spec["abrade"])
        C = g.mixc(C, (0.12, 0.2, 0.32), ridge)
    if spec.get("stretch_white"):
        # stretched knit opens: lighter yarn tips show ("grin-through"). Driven by measured area
        # stretch when the garment carries it (bh_stretch, pattern garments) and by convexity (the
        # body pushing through: knees, seat, bust) for fitted shells.
        ridge = g.maprange(cv, 0.0, 0.5, 0.0, spec["stretch_white"])
        st_ = g.maprange(g.attr("bh_stretch"), 1.05, 1.35, 0.0, spec["stretch_white"])
        amt_ = g.math("MAXIMUM", ridge, st_)
        C = g.mixc(C, tuple(min(1, c * 2.2 + 0.07) for c in col), amt_)
    if spec.get("edge_wear"):
        ridge = g.maprange(cv, spec.get("edge_from", 0.3), 1.0, 0.0, spec["edge_wear"])
        C = g.mixc(C, tuple(min(1, c * 3 + 0.05) for c in col), ridge)
    # construction: seams, hems, topstitch
    groove, ridge_h, thread, fade = _construction(g, P if grain else None, feats, spec)
    if fade is not None and spec.get("seam_fade"):
        C = g.mixc(C, (0.1, 0.17, 0.3), g.math("MULTIPLY", fade, spec["seam_fade"]))
    if thread is not None:
        tcol = feats.get("thread", spec.get("thread", tuple(c * 0.8 for c in col)))
        C = g.mixc(C, tuple(tcol), thread)
        rough_t = g.mixc((spec["rough"],) * 3, (0.55, 0.55, 0.55), thread)
        L.new(rough_t, b.inputs["Roughness"])
    L.new(C, b.inputs["Base Color"])
    # displacement (true) + bump (fine)
    parts = []
    for s_, k in disp_parts:
        parts.append(g.math("MULTIPLY", s_, k))
    if groove is not None:
        parts.append(g.math("MULTIPLY", groove, -0.0006))
    if ridge_h is not None:
        parts.append(g.math("MULTIPLY", ridge_h, 0.0003))
    if thread is not None:
        parts.append(g.math("MULTIPLY", thread, 0.00022))
    if parts:
        acc = parts[0]
        for p_ in parts[1:]:
            acc = g.math("ADD", acc, p_)
        dn = g.node("ShaderNodeDisplacement")
        dn.inputs["Midlevel"].default_value = 0.0
        dn.inputs["Scale"].default_value = 1.0
        L.new(acc, dn.inputs["Height"])
        L.new(dn.outputs["Displacement"], out.inputs["Displacement"])
        # BUMP renders the displacement height as shading (cheap); BOTH (true displacement) is for
        # close-ups only -- with hair in the scene it exhausted 7 GB on full-body sheets
        meth = "BOTH" if feats.get("true_displacement") else "BUMP"
        try:
            mat.displacement_method = meth
        except (AttributeError, TypeError):
            try:
                mat.cycles.displacement_method = meth
            except AttributeError:
                pass
    if fine_h is not None:
        bump = g.node("ShaderNodeBump")
        bump.inputs["Strength"].default_value = spec.get("knit_depth", {"rib": 0.4, "twill": 0.15, "grain": 0.4,
                                                                         "knit": 0.18, "plain": 0.25,
                                                                         "crepe": 0.7, "mesh": 0.5}.get(st, 0.12))
        bump.inputs["Distance"].default_value = pitch * spec.get("bump_dist", 0.25)
        L.new(fine_h, bump.inputs["Height"])
        L.new(bump.outputs["Normal"], b.inputs["Normal"])
    if feats.get("crease"):
        # pressed trouser crease: a sharp ridge on the pattern grain line (pu == 0), masked to where
        # a crease is pressed (bh_crease_mask: whole front leg, back leg below the seat)
        rid = g.math("MULTIPLY", g.band(g.attr("pu"), 0.0, 0.0012), g.attr("bh_crease_mask"))
        cb = g.node("ShaderNodeBump")
        cb.inputs["Strength"].default_value = 0.9
        cb.inputs["Distance"].default_value = 0.0015
        L.new(rid, cb.inputs["Height"])
        if fine_h is not None:
            L.new(bump.outputs["Normal"], cb.inputs["Normal"])
        L.new(cb.outputs["Normal"], b.inputs["Normal"])
    if spec.get("compress_wrinkle") and grain:
        # compression knits wrinkle where the body folds them (hip crease, back of knee, inner elbow,
        # waist under the band): fine ripples across the limb (along the grain v), only in concave
        # regions. A shell drape has no buckling of its own, so without this the cloth read painted on.
        wv = g.node("ShaderNodeTexWave", wave_type="BANDS", bands_direction="Y")
        wv.inputs["Scale"].default_value = WAVE_K / spec.get("wrinkle_pitch", 0.006)
        wv.inputs["Distortion"].default_value = 6.0
        wv.inputs["Detail"].default_value = 1.5
        L.new(mapped(1, 1), wv.inputs["Vector"])
        # convex is a small-scale measure: p1 ~ -0.04 on fitted shells (concave folds of the body)
        conc = g.maprange(g.attr("convex"), *spec.get("wrinkle_range", (-0.01, -0.04)), 0.0, 1.0, smooth=True)
        # break the bands into short, separate ripples (uniform bands read as a rib knit stripe)
        nz = g.node("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = 1.0 / 0.025
        nz.inputs["Detail"].default_value = 2.0
        L.new(mapped(1, 2.5), nz.inputs["Vector"])
        patch = g.maprange(nz.outputs["Fac"], 0.5, 0.68, 0.0, 1.0, smooth=True)
        hgt = g.math("MULTIPLY", g.math("MULTIPLY", wv.outputs["Fac"], conc), patch)
        wb = g.node("ShaderNodeBump")
        wb.inputs["Strength"].default_value = spec["compress_wrinkle"]
        wb.inputs["Distance"].default_value = 0.0012
        L.new(hgt, wb.inputs["Height"])
        prev = b.inputs["Normal"].links[0].from_socket if b.inputs["Normal"].links else None
        if prev is not None:
            L.new(prev, wb.inputs["Normal"])
        L.new(wb.outputs["Normal"], b.inputs["Normal"])
    if spec.get("alpha") and st != "lace":
        lw = g.node("ShaderNodeLayerWeight")
        lw.inputs["Blend"].default_value = 0.35
        L.new(g.maprange(lw.outputs["Facing"], 0.0, 1.0, 0.45, 0.98), b.inputs["Alpha"])
    L.new(b.outputs[0], out.inputs[0])
    return mat


def _construction(g, P, feats, spec):
    """Seams and hems from attributes. Returns (groove, ridge, thread, seam_fade) sockets or None.

    feats["seams"]: {attr: style}; styles: overlock (knit tees: gutter + allowance ridge),
      felled (denim: gutter + double topstitch), flatlock (activewear: flat raised stitch band
      both sides), plain (gutter only).
    feats["hem"]: (width, style[, extra distances]); styles: coverstitch (twin needle), single,
      blind, binding (zig-zag on an elastic edge), edge_stitch (bands: stitches at given distances).
    feats["waistband"]: width of the sewn-on waistband (seam where it joins).
    """
    L = g.L
    grooves, ridges, threads, fades = [], [], [], []
    # stitch dashes along any seam direction: product of two sines on the grain (3.3 mm stitch length)
    if P is not None:
        sep = g.node("ShaderNodeSeparateXYZ")
        L.new(P, sep.inputs[0])
        k = 6.2832 / 0.0033
        su = g.math("SINE", g.math("MULTIPLY", sep.outputs["X"], k))
        sv = g.math("SINE", g.math("MULTIPLY", sep.outputs["Y"], k))
        dash = g.math("GREATER_THAN", g.math("MULTIPLY", su, sv), -0.25)
    else:
        ob = g.node("ShaderNodeTexCoord").outputs["Object"]
        dp = g.node("ShaderNodeVectorMath", operation="DOT_PRODUCT")
        dp.inputs[1].default_value = (0.577, 0.577, 0.577)
        L.new(ob, dp.inputs[0])
        dash = g.math("GREATER_THAN", g.math("SINE", g.math("MULTIPLY", dp.outputs["Value"], 6.2832 / 0.0033)), -0.3)

    def stitch_line(src, at):
        threads.append(g.math("MULTIPLY", g.band(src, at, 0.00035), dash))

    hem = feats.get("hem")
    if hem:
        w, style = hem[0], hem[1]
        hd = g.attr("hem_dist")
        if style == "coverstitch":
            stitch_line(hd, max(w - 0.0062, 0.002))
            stitch_line(hd, max(w - 0.0002, 0.003))
            grooves.append(g.math("MULTIPLY", g.band(hd, max(w - 0.0032, 0.002), 0.0012), 0.35))
        elif style == "single":
            stitch_line(hd, max(w - 0.003, 0.002))
            grooves.append(g.band(hd, w, 0.0005))
        elif style == "blind":
            grooves.append(g.math("MULTIPLY", g.band(hd, w, 0.0006), 0.5))
        elif style == "binding":
            # zig-zag: dashes on two close lines read as a zig-zag at render scale
            stitch_line(hd, 0.0035)
            stitch_line(hd, 0.0055)
        elif style == "edge_stitch":
            for d in (hem[2] if len(hem) > 2 else [0.004]):
                stitch_line(hd, d)
        if spec.get("seam_fade") and w > 0:
            fades.append(g.band(hd, 0.0, 0.003))           # roping/fade on the hem fold
    if feats.get("waistband"):
        wd = g.attr("waist_dist")
        grooves.append(g.band(wd, float(feats["waistband"]), 0.0006))
    for attr, style in (feats.get("seams") or {}).items():
        sdf = g.attr(attr)
        if style == "overlock":
            grooves.append(g.band(sdf, 0.0, 0.0005))
            ridges.append(g.math("MULTIPLY", g.band(g.math("ABSOLUTE", sdf), 0.0028, 0.0012), 1.0))
        elif style == "felled":
            grooves.append(g.band(sdf, 0.0, 0.0005))
            ridges.append(g.math("MULTIPLY", g.band(sdf, 0.006, 0.003), 0.7))
            stitch_line(sdf, 0.0035)
            stitch_line(sdf, 0.0095)
            fades.append(g.band(sdf, 0.006, 0.004))
        elif style == "flatlock":
            flat = g.band(g.math("ABSOLUTE", sdf), 0.0, 0.0022)
            ridges.append(g.math("MULTIPLY", flat, 0.6))
            threads.append(g.math("MULTIPLY", flat, g.math("MULTIPLY", dash, 0.85)))
        elif style == "topstitch":
            grooves.append(g.band(sdf, 0.0, 0.0005))
            stitch_line(sdf, 0.0035)
            stitch_line(sdf, 0.0095)
        else:
            grooves.append(g.band(sdf, 0.0, 0.0005))
    groove = g.maxall(grooves) if grooves else None
    ridge = g.maxall(ridges) if ridges else None
    thread = g.math("MINIMUM", g.maxall(threads), 1.0) if threads else None
    fade = g.maxall(fades) if fades else None
    return groove, ridge, thread, fade


@command()
def fabric_material(name, kind, color=None):
    """Create a fabric material from the library (jersey, rib, cotton_knit, spandex, swim, sheer, denim,
    twill, satin, canvas, rubber, rubber_dark, leather, lace)."""
    m = make_fabric(name, kind, color)
    return {"material": m.name, "kind": kind}
