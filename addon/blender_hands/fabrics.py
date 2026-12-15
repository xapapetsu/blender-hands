"""Fabric library: shader + cloth-simulation properties per fabric (knowledge/clothing_study.md §5).

Weave/knit structure is procedural in object space at real-world scale (metres), so it holds
on any garment without UV work. Hems get a coverstitch groove from the garment's `hem_dist`.
"""
import bpy

from .ops import command

FABRICS = {
    #            base colour (linear)        roughness  sheen  coat   structure   cloth sim props
    "jersey": {"color": (0.78, 0.76, 0.72), "rough": 0.86, "sheen": 0.25, "structure": "knit", "pitch": 0.0012,
               "cloth": {"mass": 0.15, "tension": 10, "shear": 4, "bending": 0.08}},
    "rib": {"color": (0.75, 0.74, 0.72), "rough": 0.85, "sheen": 0.2, "structure": "rib", "pitch": 0.0022,
            "cloth": {"mass": 0.2, "tension": 12, "shear": 5, "bending": 0.2}},
    "cotton_knit": {"color": (0.8, 0.8, 0.8), "rough": 0.88, "sheen": 0.2, "structure": "knit", "pitch": 0.0011,
                    "cloth": {"mass": 0.15, "tension": 10, "shear": 4, "bending": 0.08}},
    "spandex": {"color": (0.03, 0.03, 0.035), "rough": 0.62, "sheen": 0.45, "structure": "micro",
                "pitch": 0.0005, "cloth": {"mass": 0.12, "tension": 6, "shear": 3, "bending": 0.05}},
    "swim": {"color": (0.08, 0.12, 0.35), "rough": 0.5, "sheen": 0.35, "coat": 0.04, "structure": "micro",
             "pitch": 0.0005, "cloth": {"mass": 0.12, "tension": 6, "shear": 3, "bending": 0.05}},
    "sheer": {"color": (0.02, 0.018, 0.018), "rough": 0.45, "sheen": 0.5, "structure": "micro", "pitch": 0.0004,
              "alpha": True, "cloth": {"mass": 0.05, "tension": 5, "shear": 2, "bending": 0.02}},
    "denim": {"color": (0.012, 0.024, 0.068), "rough": 0.82, "sheen": 0.1, "structure": "twill", "pitch": 0.0014,
              "wash": True, "thread": (0.55, 0.3, 0.07), "cloth": {"mass": 0.45, "tension": 40, "shear": 20, "bending": 6.0}},
    "twill": {"color": (0.42, 0.36, 0.26), "rough": 0.8, "sheen": 0.1, "structure": "twill", "pitch": 0.0009,
              "cloth": {"mass": 0.3, "tension": 25, "shear": 12, "bending": 2.0}},
    "satin": {"color": (0.55, 0.12, 0.14), "rough": 0.22, "sheen": 0.4, "aniso": 0.6, "structure": "micro",
              "pitch": 0.0003, "cloth": {"mass": 0.1, "tension": 8, "shear": 3, "bending": 0.03}},
    "canvas": {"color": (0.85, 0.84, 0.8), "rough": 0.85, "sheen": 0.05, "structure": "plain", "pitch": 0.0016,
               "cloth": {"mass": 0.4, "tension": 40, "shear": 20, "bending": 5}},
    "rubber": {"color": (0.82, 0.82, 0.8), "rough": 0.62, "sheen": 0.0, "structure": "none",
               "cloth": {}},
    "rubber_dark": {"color": (0.03, 0.03, 0.03), "rough": 0.7, "sheen": 0.0, "structure": "none", "cloth": {}},
    "leather": {"color": (0.06, 0.035, 0.025), "rough": 0.45, "sheen": 0.05, "coat": 0.1, "structure": "grain",
                "pitch": 0.0015, "cloth": {"mass": 0.6, "tension": 60, "shear": 30, "bending": 10}},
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
    """Socket by name among the *enabled* ones: Mix/MapRange carry hidden float/vector/colour twins
    with the same name, and sockets["A"] silently returns the float twin."""
    for s in sockets:
        if s.name == name and s.enabled:
            return s
    return sockets[name]


def make_fabric(name, kind, color=None, features=None):
    spec = FABRICS.get(kind, FABRICS["jersey"])
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    L = nt.links
    out = _n(nt, "ShaderNodeOutputMaterial", (900, 0))
    b = _n(nt, "ShaderNodeBsdfPrincipled", (600, 0))
    col = tuple(color) if color else spec["color"]
    if len(col) == 3:
        col = (*col, 1.0)
    b.inputs["Roughness"].default_value = spec["rough"]
    b.inputs["Sheen Weight"].default_value = spec.get("sheen", 0.0)
    b.inputs["Sheen Roughness"].default_value = 0.4
    if spec.get("coat"):
        b.inputs["Coat Weight"].default_value = spec["coat"]
        b.inputs["Coat Roughness"].default_value = 0.25
    if spec.get("aniso"):
        b.inputs["Anisotropic"].default_value = spec["aniso"]
    tc = _n(nt, "ShaderNodeTexCoord", (-1400, 0))
    base = _n(nt, "ShaderNodeRGB", (-400, 300))
    base.outputs[0].default_value = col
    color_out = base.outputs[0]
    pitch = spec.get("pitch", 0.001)
    st = spec.get("structure", "none")
    height = None
    if st in ("knit", "rib", "twill", "plain", "micro"):
        # weave/knit pattern in object space; scale so one repeat = pitch metres
        scale = 1.0 / pitch
        mp = _n(nt, "ShaderNodeMapping", (-1150, -200))
        if st == "twill":
            mp.inputs["Rotation"].default_value = (0.0, 0.785, 0.0)   # 45 deg diagonal
        L.new(tc.outputs["Object"], mp.inputs["Vector"])
        if st in ("knit", "rib"):
            w = _n(nt, "ShaderNodeTexWave", (-900, -200), wave_type="BANDS", bands_direction="X")
            w.inputs["Scale"].default_value = scale / 6.28 * 6.28 / 6.28
            w.inputs["Scale"].default_value = scale / 6.0
            w.inputs["Distortion"].default_value = 0.6 if st == "knit" else 0.2
            w.inputs["Detail"].default_value = 1.0
        elif st == "twill":
            w = _n(nt, "ShaderNodeTexWave", (-900, -200), wave_type="BANDS", bands_direction="X")
            w.inputs["Scale"].default_value = scale / 6.0
            w.inputs["Distortion"].default_value = 0.8
        elif st == "plain":
            w = _n(nt, "ShaderNodeTexChecker", (-900, -200))
            w.inputs["Scale"].default_value = scale
        else:
            w = _n(nt, "ShaderNodeTexNoise", (-900, -200))
            w.inputs["Scale"].default_value = scale
            w.inputs["Detail"].default_value = 2.0
        L.new(mp.outputs["Vector"], w.inputs["Vector"])
        height = w.outputs["Fac"] if "Fac" in w.outputs else w.outputs[0]
        if st == "twill":
            # indigo warp over white weft: the twill lines lighten slightly; slub variation
            mix = _n(nt, "ShaderNodeMix", (-150, 250), data_type="RGBA")
            S(mix.inputs, "B").default_value = (col[0] * 2.2 + 0.05, col[1] * 2.0 + 0.05, col[2] * 1.6 + 0.05, 1)
            ramp = _n(nt, "ShaderNodeMapRange", (-500, 200))
            ramp.inputs["From Min"].default_value = 0.55
            ramp.inputs["From Max"].default_value = 1.0
            ramp.inputs["To Max"].default_value = 0.35
            L.new(height, ramp.inputs["Value"])
            L.new(ramp.outputs["Result"], S(mix.inputs, "Factor"))
            L.new(color_out, S(mix.inputs, "A"))
            color_out = S(mix.outputs, "Result")
    elif st == "grain":
        v = _n(nt, "ShaderNodeTexVoronoi", (-900, -200))
        v.inputs["Scale"].default_value = 1.0 / pitch
        L.new(tc.outputs["Object"], v.inputs["Vector"])
        height = v.outputs["Distance"]
    elif st == "lace":
        v = _n(nt, "ShaderNodeTexVoronoi", (-900, -200), feature="DISTANCE_TO_EDGE")
        v.inputs["Scale"].default_value = 1.0 / pitch
        L.new(tc.outputs["Object"], v.inputs["Vector"])
        thr = _n(nt, "ShaderNodeMapRange", (-600, -300))
        thr.inputs["From Min"].default_value = 0.04
        thr.inputs["From Max"].default_value = 0.08
        thr.inputs["To Min"].default_value = 1.0
        thr.inputs["To Max"].default_value = 0.0
        L.new(v.outputs["Distance"], thr.inputs["Value"])
        L.new(thr.outputs["Result"], b.inputs["Alpha"])
        height = v.outputs["Distance"]
    # large-scale tone variation (slub / dye lot / wear)
    nz = _n(nt, "ShaderNodeTexNoise", (-900, 450))
    nz.inputs["Scale"].default_value = 6.0
    nz.inputs["Detail"].default_value = 4.0
    L.new(tc.outputs["Object"], nz.inputs["Vector"])
    var = _n(nt, "ShaderNodeMix", (100, 300), data_type="RGBA", blend_type="OVERLAY")
    S(var.inputs, "Factor").default_value = 0.12
    L.new(color_out, S(var.inputs, "A"))
    L.new(nz.outputs["Color"], S(var.inputs, "B"))
    color_out = S(var.outputs, "Result")
    if spec.get("wash"):
        # denim wash: lighter on forward-facing areas with patchy noise (thighs, knees)
        sep = _n(nt, "ShaderNodeSeparateXYZ", (-700, 700))
        L.new(tc.outputs["Normal"], sep.inputs[0])      # object space: wash stays put on turntables
        fr = _n(nt, "ShaderNodeMapRange", (-500, 700))
        fr.inputs["From Min"].default_value = -0.2
        fr.inputs["From Max"].default_value = -0.9
        L.new(sep.outputs["Y"], fr.inputs["Value"])
        wn = _n(nt, "ShaderNodeTexNoise", (-500, 900))
        wn.inputs["Scale"].default_value = 3.0
        L.new(tc.outputs["Object"], wn.inputs["Vector"])
        m1 = _n(nt, "ShaderNodeMath", (-250, 800), operation="MULTIPLY")
        L.new(fr.outputs["Result"], m1.inputs[0])
        L.new(wn.outputs["Fac"], m1.inputs[1])
        wash = _n(nt, "ShaderNodeMix", (300, 450), data_type="RGBA")
        S(wash.inputs, "B").default_value = (0.045, 0.085, 0.17, 1)
        m2 = _n(nt, "ShaderNodeMath", (0, 800), operation="MULTIPLY")
        m2.inputs[1].default_value = 0.6
        L.new(m1.outputs[0], m2.inputs[0])
        L.new(m2.outputs[0], S(wash.inputs, "Factor"))
        L.new(color_out, S(wash.inputs, "A"))
        color_out = S(wash.outputs, "Result")
    feats = features or {}
    seam_h, thread_mask = _construction(nt, tc, feats, spec)
    if thread_mask is not None:
        tcol = feats.get("thread", spec.get("thread", None))
        if tcol:
            tm = _n(nt, "ShaderNodeMix", (500, 450), data_type="RGBA")
            S(tm.inputs, "B").default_value = (*tcol, 1)
            L.new(thread_mask, S(tm.inputs, "Factor"))
            L.new(color_out, S(tm.inputs, "A"))
            color_out = S(tm.outputs, "Result")
    L.new(color_out, b.inputs["Base Color"])
    # bump: weave + hem coverstitch groove
    nrm = None
    if height is not None:
        bump = _n(nt, "ShaderNodeBump", (300, -300))
        bump.inputs["Strength"].default_value = {"rib": 0.35, "twill": 0.3, "grain": 0.35, "knit": 0.07}.get(st, 0.12)
        bump.inputs["Distance"].default_value = pitch * 0.25
        L.new(height, bump.inputs["Height"])
        nrm = bump.outputs["Normal"]
    hem = _n(nt, "ShaderNodeAttribute", (-900, -600), attribute_name="hem_dist")
    groove = _n(nt, "ShaderNodeMapRange", (-600, -600), interpolation_type="SMOOTHSTEP")
    # turned hem: a soft ridge 0..1.8 cm then a stitched groove at ~1.9 cm
    groove.inputs["From Min"].default_value = 0.0175
    groove.inputs["From Max"].default_value = 0.0195
    pulse = _n(nt, "ShaderNodeMath", (-400, -600), operation="PINGPONG")
    pulse.inputs[1].default_value = 0.5
    L.new(hem.outputs["Fac"], groove.inputs["Value"])
    L.new(groove.outputs["Result"], pulse.inputs[0])
    hb = _n(nt, "ShaderNodeBump", (100, -600))
    hb.inputs["Strength"].default_value = 0.6
    hb.inputs["Distance"].default_value = 0.0006
    hb.invert = True
    L.new(pulse.outputs[0], hb.inputs["Height"])
    if seam_h is not None:
        sb = _n(nt, "ShaderNodeBump", (-100, -800))
        sb.inputs["Strength"].default_value = 0.8
        sb.inputs["Distance"].default_value = 0.0008
        L.new(seam_h, sb.inputs["Height"])
        if nrm is not None:
            L.new(nrm, sb.inputs["Normal"])
        nrm = sb.outputs["Normal"]
    if nrm is not None:
        L.new(nrm, hb.inputs["Normal"])
    L.new(hb.outputs["Normal"], b.inputs["Normal"])
    if spec.get("alpha") and st != "lace":
        lw = _n(nt, "ShaderNodeLayerWeight", (-600, -900))
        lw.inputs["Blend"].default_value = 0.35
        am = _n(nt, "ShaderNodeMapRange", (-350, -900))
        am.inputs["To Min"].default_value = 0.45
        am.inputs["To Max"].default_value = 0.98
        L.new(lw.outputs["Facing"], am.inputs["Value"])
        L.new(am.outputs["Result"], b.inputs["Alpha"])
    L.new(b.outputs[0], out.inputs[0])
    return mat


def _construction(nt, tc, feats, spec):
    """Seams (grooves) and topstitching (raised dashed thread) from per-vertex SDF attributes written
    by clothing.garment: side_sdf, centre_sdf, fly_sdf, pocket_sdf, yoke_sdf, waist_dist."""
    L = nt.links
    if not feats:
        return None, None
    heights, threads = [], []
    # dash pattern along any direction: stripes on a diagonal object-space coordinate
    dsum = _n(nt, "ShaderNodeVectorMath", (-1400, -1400), operation="DOT_PRODUCT")
    dsum.inputs[1].default_value = (0.577, 0.577, 0.577)
    L.new(tc.outputs["Object"], dsum.inputs[0])
    dash = _n(nt, "ShaderNodeMath", (-1200, -1400), operation="SINE")
    dm = _n(nt, "ShaderNodeMath", (-1300, -1400), operation="MULTIPLY")
    dm.inputs[1].default_value = 6.2832 / 0.0032
    L.new(dsum.outputs["Value"], dm.inputs[0])
    L.new(dm.outputs[0], dash.inputs[0])
    dgt = _n(nt, "ShaderNodeMath", (-1100, -1400), operation="GREATER_THAN")
    dgt.inputs[1].default_value = -0.3
    L.new(dash.outputs[0], dgt.inputs[0])

    def band(src, centre, half, y0):
        """1 within `half` of value `centre` of the attribute, smooth falloff."""
        sub = _n(nt, "ShaderNodeMath", (-1100, y0), operation="SUBTRACT")
        sub.inputs[1].default_value = centre
        L.new(src, sub.inputs[0])
        ab = _n(nt, "ShaderNodeMath", (-950, y0), operation="ABSOLUTE")
        L.new(sub.outputs[0], ab.inputs[0])
        mr = _n(nt, "ShaderNodeMapRange", (-800, y0), interpolation_type="SMOOTHSTEP")
        mr.inputs["From Min"].default_value = half
        mr.inputs["From Max"].default_value = half * 2.2
        mr.inputs["To Min"].default_value = 1.0
        mr.inputs["To Max"].default_value = 0.0
        L.new(ab.outputs[0], mr.inputs["Value"])
        return mr.outputs["Result"]

    def seam(attr, y0, topstitch=(0.006,), at=0.0):
        a = _n(nt, "ShaderNodeAttribute", (-1300, y0), attribute_name=attr)
        heights.append(band(a.outputs["Fac"], at, 0.0005, y0))
        for k, off in enumerate(topstitch):
            t = band(a.outputs["Fac"], at + off, 0.00035, y0 - 120 * (k + 1))
            md = _n(nt, "ShaderNodeMath", (-650, y0 - 120 * (k + 1)), operation="MULTIPLY")
            L.new(t, md.inputs[0])
            L.new(dgt.outputs[0], md.inputs[1])
            threads.append(md.outputs[0])

    y0 = -1600
    if feats.get("waistband"):
        wb = float(feats["waistband"])
        seam("waist_dist", y0, topstitch=(-0.006,), at=wb)
        y0 -= 400
        a = _n(nt, "ShaderNodeAttribute", (-1300, y0), attribute_name="waist_dist")
        t = band(a.outputs["Fac"], 0.006, 0.00035, y0)
        md = _n(nt, "ShaderNodeMath", (-650, y0), operation="MULTIPLY")
        L.new(t, md.inputs[0])
        L.new(dgt.outputs[0], md.inputs[1])
        threads.append(md.outputs[0])
        y0 -= 300
    double = (0.0035, 0.0095) if spec.get("structure") == "twill" else (0.004,)
    for attr in ("side_sdf", "centre_sdf", "fly_sdf", "pocket_sdf", "yoke_sdf"):
        if attr == "side_sdf" or feats.get({"fly_sdf": "fly", "pocket_sdf": "back_pockets", "yoke_sdf": "back_pockets"}.get(attr, "x"), attr == "centre_sdf" and (feats.get("fly") or feats.get("waistband"))):
            seam(attr, y0, topstitch=double if attr != "side_sdf" else (0.004,))
            y0 -= 450

    def total(socks, y):
        acc = socks[0]
        for s in socks[1:]:
            mx = _n(nt, "ShaderNodeMath", (-400, y), operation="MAXIMUM")
            L.new(acc, mx.inputs[0])
            L.new(s, mx.inputs[1])
            acc = mx.outputs[0]
        return acc

    groove = total(heights, -1600) if heights else None
    thread = total(threads, -2200) if threads else None
    h = None
    if groove is not None:
        neg = _n(nt, "ShaderNodeMath", (-250, -1600), operation="MULTIPLY")
        neg.inputs[1].default_value = -1.0
        L.new(groove, neg.inputs[0])
        h = neg.outputs[0]
    if thread is not None:
        th = _n(nt, "ShaderNodeMath", (-250, -2200), operation="MULTIPLY")
        th.inputs[1].default_value = 0.6
        L.new(thread, th.inputs[0])
        if h is not None:
            ad = _n(nt, "ShaderNodeMath", (-100, -1900), operation="ADD")
            L.new(h, ad.inputs[0])
            L.new(th.outputs[0], ad.inputs[1])
            h = ad.outputs[0]
        else:
            h = th.outputs[0]
    return h, thread


@command()
def fabric_material(name, kind, color=None):
    """Create a fabric material from the library (jersey, rib, cotton_knit, spandex, swim, sheer, denim,
    twill, satin, canvas, rubber, rubber_dark, leather, lace)."""
    m = make_fabric(name, kind, color)
    return {"material": m.name, "kind": kind}
