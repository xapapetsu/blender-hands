"""UV unwrapping, UV checks and texture baking.

uv_unwrap   seams from sharp edges (optional), then unwrap / project, pack.
uv_report   islands, stretch, flipped and overlapping faces, texel density, out-of-tile UVs,
            and a picture of the layout (overlaps red, flipped blue).
bake        Cycles bake of any pass into an image (optionally from high-poly sources onto this
            object), saved to disk, with the scene's render settings put back afterwards.
"""
import base64
import math
import os
import tempfile

import bmesh
import bpy
import numpy as np

from .ops import _bm, _commit, _obj, command

METHODS = ("smart", "angle_based", "conformal", "minimum_stretch", "cube", "cylinder", "sphere",
           "lightmap", "follow_quads")
PASSES = ("NORMAL", "AO", "COMBINED", "DIFFUSE", "GLOSSY", "TRANSMISSION", "ROUGHNESS", "EMIT", "SHADOW",
          "POSITION", "UV", "ENVIRONMENT")
DATA_PASSES = {"NORMAL", "POSITION", "UV", "ROUGHNESS", "AO", "SHADOW"}   # stored without colour management


def _edit_override(obj):
    from .api import _override
    return _override("VIEW_3D", obj, [obj])


def _select_only(obj):
    for o in bpy.context.view_layer.objects:
        o.select_set(o == obj)
    bpy.context.view_layer.objects.active = obj


@command(mutates=True)
def uv_unwrap(object=None, method="smart", seams_from_angle=None, clear_seams=False, selected_only=False,
              angle_limit=66.0, island_margin=0.005, pack=True, rotate=True, uv_map=None):
    """Unwrap a mesh. method: smart (angle-based islands, no seams needed) | angle_based |
    conformal | minimum_stretch (these three cut at seams: mark them with seams_from_angle, or
    edit(action='flag', seam=True) on picked edges) | cube | cylinder | sphere (projections) |
    lightmap (one island per face) | follow_quads (grid-like UVs from the active quad).
    seams_from_angle: first mark every edge sharper than this many degrees as a seam.
    selected_only: only the selected faces. pack: pack islands into the 0-1 tile afterwards."""
    obj = _obj(object)
    method = method.lower()
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    me = obj.data
    if uv_map:
        layer = me.uv_layers.get(uv_map) or me.uv_layers.new(name=uv_map)
        me.uv_layers.active = layer
    elif not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    seams = None
    if clear_seams or seams_from_angle is not None:
        bm = _bm(obj)
        if clear_seams:
            for e in bm.edges:
                e.seam = False
        if seams_from_angle is not None:
            lim = math.radians(seams_from_angle)
            for e in bm.edges:
                if len(e.link_faces) != 2 or e.calc_face_angle(0) > lim:
                    e.seam = True
        seams = sum(e.seam for e in bm.edges)
        _commit(obj, bm)
    lay = me.uv_layers.active
    uv_before = np.empty(len(me.loops) * 2, np.float32)
    lay.data.foreach_get("uv", uv_before)
    sel_before = None
    if not selected_only:
        sel_before = np.zeros(len(me.polygons), bool)
        me.polygons.foreach_get("select", sel_before)
    _select_only(obj)
    with bpy.context.temp_override(**_edit_override(obj)):
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            bpy.ops.mesh.select_mode(type="FACE")
            if not selected_only:
                bpy.ops.mesh.select_all(action="SELECT")
            if method == "smart":
                bpy.ops.uv.smart_project(angle_limit=math.radians(angle_limit), island_margin=island_margin,
                                         rotate_method="AXIS_ALIGNED" if rotate else "NONE")
            elif method in ("angle_based", "conformal", "minimum_stretch"):
                bpy.ops.uv.unwrap(method=method.upper(), margin=island_margin)
            elif method == "cube":
                bpy.ops.uv.cube_project()
            elif method == "cylinder":
                bpy.ops.uv.cylinder_project(direction="ALIGN_TO_OBJECT")
            elif method == "sphere":
                bpy.ops.uv.sphere_project(direction="ALIGN_TO_OBJECT")
            elif method == "lightmap":
                bpy.ops.uv.lightmap_pack()
            elif method == "follow_quads":
                bpy.ops.uv.follow_active_quads()
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")
    # Blender only warns when it cannot solve an island (a closed surface without seams) and leaves
    # the UVs as they were: compare before packing, which always moves them.
    uv_mid = np.empty(len(me.loops) * 2, np.float32)
    me.uv_layers.active.data.foreach_get("uv", uv_mid)
    unchanged = bool(len(uv_mid)) and float(np.abs(uv_before - uv_mid).max()) < 1e-5   # float noise only
    if pack and not unchanged and method != "lightmap":
        with bpy.context.temp_override(**_edit_override(obj)):
            bpy.ops.object.mode_set(mode="EDIT")
            try:
                bpy.ops.uv.pack_islands(rotate=rotate, margin=island_margin)
            finally:
                bpy.ops.object.mode_set(mode="OBJECT")
    if sel_before is not None:
        me.polygons.foreach_set("select", sel_before)
        me.update()
    out = uv_report(object=obj.name, image=False)
    if seams is not None:
        out["seams"] = seams
    if unchanged:
        out["warning"] = ("the UVs did not change: Blender could not unwrap this. A closed surface "
                          "(sphere, torus, a whole head) needs seams for angle_based / conformal / "
                          "minimum_stretch: seams_from_angle, or pick edges and edit(action='flag', "
                          "seam=True). method='smart' needs none.")
    return out


def _uv_tris(me, layer):
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    loops = np.empty(nt * 3, np.int64)
    me.loop_triangles.foreach_get("loops", loops)
    verts = np.empty(nt * 3, np.int64)
    me.loop_triangles.foreach_get("vertices", verts)
    poly = np.empty(nt, np.int64)
    me.loop_triangles.foreach_get("polygon_index", poly)
    uv = np.empty(len(me.loops) * 2, np.float32)
    layer.data.foreach_get("uv", uv)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    return (uv.reshape(-1, 2)[loops].reshape(-1, 3, 2).astype(float),
            co.reshape(-1, 3)[verts].reshape(-1, 3, 3).astype(float), poly)


def _islands(obj, layer_name):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    uvl = bm.loops.layers.uv.get(layer_name)
    parent = list(range(len(bm.faces)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for e in bm.edges:
        if len(e.link_loops) != 2:
            continue
        l1, l2 = e.link_loops
        # each loop's UV for both edge ends, matched by vertex (faces may wind either way)
        u1 = {l1.vert: l1[uvl].uv, l1.link_loop_next.vert: l1.link_loop_next[uvl].uv}
        u2 = {l2.vert: l2[uvl].uv, l2.link_loop_next.vert: l2.link_loop_next[uvl].uv}
        if all((u1[v] - u2[v]).length < 1e-5 for v in e.verts):
            r1, r2 = root(l1.face.index), root(l2.face.index)
            if r1 != r2:
                parent[r1] = r2
    n = len({root(i) for i in range(len(bm.faces))})
    bm.free()
    return n


def _raster(uv, res):
    """Coverage count per texel of the 0-1 tile, and which texels a flipped triangle covers."""
    cnt = np.zeros((res, res), np.int32)
    flip = np.zeros((res, res), bool)
    p = uv * res
    area2 = ((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1])
             - (p[:, 2, 0] - p[:, 0, 0]) * (p[:, 1, 1] - p[:, 0, 1]))
    lo = np.clip(np.floor(p.min(1)).astype(int), 0, res)
    hi = np.clip(np.ceil(p.max(1)).astype(int), 0, res)
    for t in np.nonzero(np.abs(area2) > 1e-12)[0]:
        x0, y0 = lo[t]
        x1, y1 = hi[t]
        if x1 <= x0 or y1 <= y0:
            continue
        xs = np.arange(x0, x1) + 0.5
        ys = np.arange(y0, y1) + 0.5
        X, Y = np.meshgrid(xs, ys)
        a, b, c = p[t]
        s = np.sign(area2[t])
        w0 = ((b[0] - a[0]) * (Y - a[1]) - (b[1] - a[1]) * (X - a[0])) * s
        w1 = ((c[0] - b[0]) * (Y - b[1]) - (c[1] - b[1]) * (X - b[0])) * s
        w2 = ((a[0] - c[0]) * (Y - c[1]) - (a[1] - c[1]) * (X - c[0])) * s
        inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        cnt[y0:y1, x0:x1] += inside
        if s < 0:
            flip[y0:y1, x0:x1] |= inside
    return cnt, flip


def _save_png(rgba, path):
    h, w = rgba.shape[:2]
    img = bpy.data.images.new("BH_uv_layout", w, h, alpha=True)
    try:
        img.pixels.foreach_set(rgba.astype(np.float32).ravel())
        img.filepath_raw = path
        img.file_format = "PNG"
        img.save()
    finally:
        bpy.data.images.remove(img)


@command()
def uv_report(object=None, uv_map=None, texture_size=1024, image=True, res=512):
    """UV check: islands, stretch (UV area vs 3-D area per face, 1.0 = the mesh average),
    flipped and overlapping faces, texel density at texture_size, UVs outside the 0-1 tile.
    image=True also writes a layout picture: islands grey, overlaps red, flipped blue."""
    obj = _obj(object)
    me = obj.data
    layer = me.uv_layers.get(uv_map) if uv_map else me.uv_layers.active
    if layer is None:
        raise ValueError(f"'{obj.name}' has no UV map{' ' + repr(uv_map) if uv_map else ''}: unwrap it first (uv action=unwrap)")
    uv, co, poly = _uv_tris(me, layer)
    if not len(uv):
        raise ValueError(f"'{obj.name}' has no faces")
    S = np.array(obj.matrix_world.to_3x3())
    co = co @ S.T
    a3 = 0.5 * np.linalg.norm(np.cross(co[:, 1] - co[:, 0], co[:, 2] - co[:, 0]), axis=1)
    e1, e2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    a2s = 0.5 * (e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    a2 = np.abs(a2s)
    npoly = len(me.polygons)
    A3 = np.bincount(poly, a3, npoly)
    A2 = np.bincount(poly, a2, npoly)
    A2s = np.bincount(poly, a2s, npoly)
    ok = A3 > 1e-12
    scale = A2[ok].sum() / max(A3[ok].sum(), 1e-12)
    ratio = A2[ok] / (A3[ok] * scale)                    # 1 = average texel density
    stretched = int(((ratio < 0.5) | (ratio > 2.0)).sum())
    zero_uv = int((A2[ok] < 1e-10).sum())
    flipped = int((A2s < -1e-12).sum())
    density = np.sqrt(A2[ok] / A3[ok]) * texture_size    # texels per metre
    outside = float(((uv < -1e-4) | (uv > 1 + 1e-4)).any(axis=(1, 2)).mean())
    cnt, flip = _raster(np.clip(uv, -1, 2), res)
    covered = cnt > 0
    overlap = cnt > 1
    out = {
        "object": obj.name, "uv_map": layer.name, "faces": npoly, "islands": _islands(obj, layer.name),
        "tile_used_pct": round(float(covered.mean() * 100), 1),
        "overlap_pct_of_used": round(float(overlap.sum() / max(covered.sum(), 1) * 100), 2),
        "flipped_faces": flipped, "zero_area_uv_faces": zero_uv,
        "stretch": {"faces_off_by_2x": stretched,
                    "p05": round(float(np.percentile(ratio, 5)), 3), "p95": round(float(np.percentile(ratio, 95)), 3)},
        "texel_density_px_per_m": {"texture_size": texture_size, "median": round(float(np.median(density)), 1),
                                   "p10": round(float(np.percentile(density, 10)), 1),
                                   "p90": round(float(np.percentile(density, 90)), 1)},
        "faces_outside_0_1_pct": round(outside * 100, 2),
        "seams": int(sum(e.use_seam for e in me.edges)),
    }
    if image:
        rgba = np.zeros((res, res, 4))
        rgba[..., :3] = 0.1
        rgba[..., 3] = 1.0
        rgba[covered, :3] = 0.55
        rgba[overlap] = (0.95, 0.15, 0.1, 1.0)
        rgba[flip] = (0.15, 0.35, 0.95, 1.0)
        rgba[::res // 8, :, :3] = np.maximum(rgba[::res // 8, :, :3], 0.25)       # 1/8 grid
        rgba[:, ::res // 8, :3] = np.maximum(rgba[:, ::res // 8, :3], 0.25)
        path = os.path.join(tempfile.gettempdir(), f"bh_uv_{os.getpid()}.png")
        _save_png(rgba, path)
        with open(path, "rb") as f:
            out["png_b64"] = base64.b64encode(f.read()).decode()
        os.remove(path)
    return out


# ---------------------------------------------------------------- baking
def _bake_state(sc):
    b = sc.render.bake
    keys = ("use_selected_to_active", "cage_extrusion", "max_ray_distance", "margin", "normal_space",
            "use_clear", "target", "use_cage", "cage_object")
    st = {"engine": sc.render.engine, "bake": {k: getattr(b, k) for k in keys if hasattr(b, k)}}
    if hasattr(sc, "cycles"):
        st["samples"] = sc.cycles.samples
        st["device"] = sc.cycles.device
    return st


def _restore_bake_state(sc, st):
    sc.render.engine = st["engine"]
    for k, v in st["bake"].items():
        try:
            setattr(sc.render.bake, k, v)
        except (AttributeError, TypeError):
            pass
    if "samples" in st:
        sc.cycles.samples = st["samples"]
        sc.cycles.device = st["device"]


@command()
def bake(object=None, type="NORMAL", size=1024, path=None, sources=None, samples=None, margin=16,
         cage_extrusion=0.02, max_ray_distance=0.0, normal_space="TANGENT", pass_filter=None,
         uv_map=None, image_name=None, float_buffer=None, connect=False):
    """Bake a Cycles pass of `object` into a new image and save it.
    type: NORMAL | AO | COMBINED | DIFFUSE | GLOSSY | TRANSMISSION | ROUGHNESS | EMIT | SHADOW |
    POSITION | UV | ENVIRONMENT. sources: high-poly objects to bake FROM onto this object
    (selected-to-active; normal maps for a low-poly mesh): cage_extrusion pushes the rays out,
    max_ray_distance limits them. pass_filter for DIFFUSE/GLOSSY/TRANSMISSION/COMBINED, e.g.
    ["COLOR"] (albedo only, the default for those three) or ["DIRECT","INDIRECT","COLOR"].
    The object needs UVs (uv action=unwrap) and gets a material if it has none. path: .png / .exr /
    .jpg / .tif (default: a PNG in the temp folder). connect=True wires the result into the
    material (Base Color, Normal via a Normal Map node, Roughness, Emission)."""
    obj = _obj(object)
    type = type.upper()
    if type not in PASSES:
        raise ValueError(f"unknown bake type {type}: {PASSES}")
    me = obj.data
    if not me.uv_layers:
        raise ValueError(f"'{obj.name}' has no UVs: unwrap it first (uv action=unwrap)")
    if uv_map:
        if uv_map not in me.uv_layers:
            raise ValueError(f"no UV map '{uv_map}' (has {[u.name for u in me.uv_layers]})")
        me.uv_layers.active = me.uv_layers[uv_map]
    srcs = []
    for n in sources or []:
        o = bpy.data.objects.get(n)
        if o is None:
            raise KeyError(f"no object '{n}'")
        if o is not obj:
            srcs.append(o)
    sc = bpy.context.scene
    data = type in DATA_PASSES
    if float_buffer is None:
        float_buffer = type in ("POSITION", "NORMAL") and (path or "").lower().endswith(".exr")
    name = image_name or f"{obj.name}_{type.lower()}"
    old = bpy.data.images.get(name)
    if old is not None:
        bpy.data.images.remove(old)
    img = bpy.data.images.new(name, size, size, alpha=True, float_buffer=float_buffer)
    img.generated_color = (0, 0, 0, 0)
    if data:
        img.colorspace_settings.name = "Non-Color"
    if not me.materials or all(m is None for m in me.materials):
        mat = bpy.data.materials.new(f"{obj.name}_Bake")
        mat.use_nodes = True
        if me.materials:
            me.materials[0] = mat
        else:
            me.materials.append(mat)
    nodes_made = []
    # one image node per pass, so a bake never writes into a map the material already reads
    node_name = f"BH_Bake_{type}"
    slot = PASSES.index(type)
    for mat in {m for m in me.materials if m is not None}:
        mat.use_nodes = True
        nt = mat.node_tree
        n = nt.nodes.get(node_name) or nt.nodes.new("ShaderNodeTexImage")
        n.name = n.label = node_name
        n.image = img
        n.location = (-700, 400 - 300 * slot)
        for x in nt.nodes:
            x.select = False
        n.select = True
        nt.nodes.active = n
        nodes_made.append(mat.name)
    st = _bake_state(sc)
    sel_before = [o for o in bpy.context.view_layer.objects if o.select_get()]
    act_before = bpy.context.view_layer.objects.active
    try:
        sc.render.engine = "CYCLES"
        sc.cycles.samples = samples or (1 if type in ("NORMAL", "POSITION", "UV", "ROUGHNESS", "EMIT") else 64)
        b = sc.render.bake
        b.use_selected_to_active = bool(srcs)
        b.cage_extrusion = cage_extrusion
        b.max_ray_distance = max_ray_distance
        b.margin = margin
        b.normal_space = normal_space
        b.use_clear = True
        if hasattr(b, "target"):
            b.target = "IMAGE_TEXTURES"
        for o in bpy.context.view_layer.objects:
            o.select_set(o is obj or o in srcs)
        bpy.context.view_layer.objects.active = obj
        props = {"type": type}
        if type in ("DIFFUSE", "GLOSSY", "TRANSMISSION", "COMBINED"):
            pf = pass_filter or (["COLOR"] if type != "COMBINED" else None)
            if pf:
                props["pass_filter"] = set(pf)
        from .api import _override
        with bpy.context.temp_override(**_override("VIEW_3D", obj, [obj] + srcs)):
            bpy.ops.object.bake(**props)
    finally:
        _restore_bake_state(sc, st)
        for o in bpy.context.view_layer.objects:
            o.select_set(o in sel_before)
        bpy.context.view_layer.objects.active = act_before
    path = path or os.path.join(tempfile.gettempdir(), f"bh_bake_{name}.png")
    path = path.replace("\\", "/")
    ext = os.path.splitext(path)[1].lower()
    fmt = {".png": "PNG", ".exr": "OPEN_EXR", ".jpg": "JPEG", ".jpeg": "JPEG", ".tif": "TIFF",
           ".tiff": "TIFF"}.get(ext)
    if fmt is None:
        raise ValueError(f"unsupported image type {ext}: use .png, .exr, .jpg or .tif")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    img.filepath_raw = path
    img.file_format = fmt
    img.save()
    px = np.empty(len(img.pixels), np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(-1, 4)
    hit = px[:, 3] > 0.5
    out = {"object": obj.name, "type": type, "image": img.name, "path": path, "size": size,
           "from": [o.name for o in srcs], "materials": nodes_made,
           "coverage_pct": round(float(hit.mean() * 100), 1),
           "mean_rgb": [round(float(v), 3) for v in (px[hit, :3].mean(0) if hit.any() else (0, 0, 0))]}
    if connect:
        out["connected"] = [_connect(m, node_name, type) for m in (bpy.data.materials[n] for n in nodes_made)]
    return out


def _connect(mat, node_name, type):
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return f"{mat.name}: no Principled BSDF, left unconnected"
    tex = nt.nodes[node_name]
    if type == "NORMAL":
        nm = nt.nodes.get("BH_BakeNormal") or nt.nodes.new("ShaderNodeNormalMap")
        nm.name = "BH_BakeNormal"
        nm.location = (-350, 400)
        nt.links.new(tex.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
        return f"{mat.name}: Normal"
    sock = {"ROUGHNESS": "Roughness", "EMIT": "Emission Color", "DIFFUSE": "Base Color",
            "COMBINED": "Base Color"}.get(type)
    if sock is None:
        return f"{mat.name}: {type} maps are not wired automatically"
    nt.links.new(tex.outputs["Color"], bsdf.inputs[sock])
    return f"{mat.name}: {sock}"
