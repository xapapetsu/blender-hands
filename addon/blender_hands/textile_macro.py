"""Fabric close-up validation (round 7, Phase 7C).

`fabric_swatches` renders every textile of the library on the SAME folded 24 x 24 cm swatch, at four
reading distances, so shaders can be judged side by side at real-world scale:

  full    the swatch at full-body render scale (24 cm = 127 px, as on a 900 px full-body sheet): aliasing, moire,
          cloudy tone and plastic gloss show up here
  medium  the whole swatch (~0.24 m frame), studio light: colour, fold shading, construction
  grazing the same frame lit at a raking angle: relief, bump scale, directional gloss
  macro   a 4 cm frame: weave/knit/grain scale against the 1 cm ruler printed beside it

The swatch carries what a garment carries: a 'grain' UV in metres, 'convex' (fold curvature),
'pu'/'pv', a vertical seam with its signed-distance attribute and a hem along the bottom, so the
shader runs the same code path as on clothing. Folds are analytic (no simulation): fast and the
same for every textile.
"""
import math
import os

import bmesh
import bpy
import numpy as np

from .ops import command

SWATCH = "_bh_swatch"
SIZE = 0.24
# a typical colourway per textile kind, so each is judged in a colour it is actually made in
COLORWAY = {
    "cotton_jersey_light": (0.5, 0.5, 0.49), "cotton_jersey_heavy": (0.02, 0.025, 0.05),
    "french_terry": (0.36, 0.37, 0.38), "fleece_brushed": (0.2, 0.21, 0.23), "rib_knit": (0.2, 0.21, 0.23),
    "cotton_elastane": (0.25, 0.03, 0.04), "athletic_compression": (0.015, 0.015, 0.018),
    "swim_tricot": (0.02, 0.06, 0.2), "denim_rigid": None, "denim_stretch": None,
    "cotton_poplin": (0.62, 0.66, 0.7), "chino_twill": None, "linen": (0.6, 0.56, 0.47),
    "wool_suiting": (0.04, 0.045, 0.06), "polyester_plain": (0.08, 0.15, 0.1),
    "nylon_taffeta": (0.02, 0.02, 0.022), "silk_charmeuse": None, "satin_poly": (0.05, 0.05, 0.12),
    "viscose_crepe": (0.6, 0.45, 0.32), "leather_lamb": None, "suede": (0.22, 0.12, 0.06),
    "rubber": None, "shoe_mesh": None,
}


def _swatch_mesh(res=0.0015):
    """Vertical sheet in XZ (faces -y, like the body), with soft folds and one deep fold."""
    n = int(SIZE / res) + 1
    xs = np.linspace(-SIZE / 2, SIZE / 2, n)
    zs = np.linspace(0.0, SIZE, n)
    X, Z = np.meshgrid(xs, zs)
    # two families of soft folds + one deep vertical fold: valleys, ridges and a grazing slope
    Y = (0.006 * np.sin(2 * np.pi * X / 0.085 + 0.9 * np.sin(2 * np.pi * Z / 0.19))
         + 0.004 * np.sin(2 * np.pi * (X * 0.6 + Z) / 0.11)
         - 0.018 * np.exp(-((X - 0.055) / 0.016) ** 2) * np.clip(Z / SIZE * 1.6, 0, 1))
    # a gentle cylinder bend so light falls off across the swatch (grazing reflection)
    Y += 0.5 * X ** 2 / 0.18
    bm = bmesh.new()
    V = [bm.verts.new((float(x), float(y), float(z))) for x, y, z in zip(X.ravel(), Y.ravel(), Z.ravel())]
    for j in range(n - 1):
        for i in range(n - 1):
            a = j * n + i
            bm.faces.new((V[a], V[a + 1], V[a + n + 1], V[a + n]))
    me = bpy.data.meshes.new(SWATCH)
    bm.to_mesh(me)
    # grain UV in metres (u across, v up), along the surface (arc length) like a flat pattern piece
    from . import construction as CN
    bm2 = bmesh.new()
    bm2.from_mesh(me)
    cvx = CN.convexity(bm2)
    bm2.free()
    bm.free()
    U = X.ravel()
    Vv = Z.ravel()
    uvl = me.uv_layers.new(name="grain")
    for poly in me.polygons:
        for li in poly.loop_indices:
            vi = me.loops[li].vertex_index
            uvl.data[li].uv = (U[vi], Vv[vi])
    attrs = {"convex": cvx, "pu": U, "pv": Vv, "hem_dist": Vv,
             # vertical seam 3 cm left of centre: signed distance across it
             "seam_cf": np.clip(U + 0.03, -1.0, 1.0)}
    for k, arr in attrs.items():
        a = me.attributes.new(k, "FLOAT", "POINT")
        a.data.foreach_set("value", np.asarray(arr, np.float32))
    me.shade_smooth()
    return me


def _ruler(z0):
    """1 cm black/white ticks just left of the macro frame (scale reference)."""
    bm = bmesh.new()
    for k in range(4):
        x0 = -0.008
        z = z0 + k * 0.01
        vs = [bm.verts.new(c) for c in ((x0 - 0.004, -0.02, z), (x0, -0.02, z), (x0, -0.02, z + 0.01),
                                         (x0 - 0.004, -0.02, z + 0.01))]
        f = bm.faces.new(vs)
        f.material_index = k % 2
    me = bpy.data.meshes.new("_bh_ruler")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("_bh_ruler", me)
    for c in ((0.02, 0.02, 0.02), (0.8, 0.8, 0.8)):
        m = bpy.data.materials.new("_bh_ruler_m")
        m.use_nodes = True
        m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*c, 1)
        me.materials.append(m)
    return ob


@command(mutates=True)
def fabric_swatches(textiles=None, out_dir="/tmp/bh_swatches", height=420, samples=24, true_displacement=False):
    """Render the textile library on one folded swatch at full-body, medium, grazing and macro
    distances. Returns the per-textile image paths (one PNG per textile with 4 panels)."""
    from . import fabrics as FB, textiles as TX, present, construction as CN, patterns as PT
    os.makedirs(out_dir, exist_ok=True)
    names = list(textiles) if textiles else list(TX.TEXTILES)
    sc = bpy.context.scene
    for o in list(bpy.data.objects):
        if o.name.startswith(("_bh_swatch", "_bh_ruler")):
            bpy.data.objects.remove(o)
    me = _swatch_mesh()
    ob = bpy.data.objects.new(SWATCH, me)
    sc.collection.objects.link(ob)
    # hide everything else (the swatch is judged alone)
    hidden = []
    for o in sc.objects:
        if o is not ob and not o.hide_render:
            hidden.append(o)
            o.hide_render = True
            o.hide_viewport = True
    out = {}
    try:
        for t in names:
            spec = TX.TEXTILES.get(t, {})
            sk = spec.get("shader", t)
            mech = PT.mech_of(t) if hasattr(PT, "mech_of") else None
            thick = (spec.get("phys", (0, 1.0))[1] / 1000.0) if spec else 0.001
            hem_style = {"jersey": "coverstitch", "rib": "coverstitch", "spandex": "coverstitch",
                         "swim": "coverstitch", "leather": "edge_stitch"}.get(sk, "single")
            feats = {"grain": True, "hem": (0.02, hem_style),
                     "seams": {"seam_cf": CN.SEAM_STYLE.get(sk, "overlock")},
                     "true_displacement": bool(true_displacement)}
            mat = FB.make_fabric(f"_bh_sw_{t}", t, COLORWAY.get(t), features=feats)
            me.materials.clear()
            me.materials.append(mat)
            for md in list(ob.modifiers):
                ob.modifiers.remove(md)
            so = ob.modifiers.new("Solidify", "SOLIDIFY")
            so.thickness = max(thick, 0.0003)
            so.offset = 1.0
            panels = []
            for tag, mode, frame, h in (("full", "studio", None, 127), ("medium", "studio", None, height),
                                         ("grazing", "grazing", None, height),
                                         ("macro", "studio", (0.06, 0.10), height)):
                path = os.path.join(out_dir, f"{t}_{tag}.png")
                rul = None
                if tag == "macro":
                    rul = _ruler(0.06)
                    sc.collection.objects.link(rul)
                present.present_views(objects=[ob.name] + ([rul.name] if rul else []), views=["front"],
                                      height=h, samples=samples if tag != "full" else max(8, samples // 2),
                                      mode=mode, frame=frame, out=path, backdrop=0.18)
                if rul:
                    bpy.data.objects.remove(rul)
                panels.append(path)
            out[t] = panels
    finally:
        for o in hidden:
            o.hide_render = False
            o.hide_viewport = False
        bpy.data.objects.remove(ob)
    return {"out_dir": out_dir, "swatches": out}
