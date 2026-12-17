"""Blender's own sculpt and paint brushes, driven by strokes given as world-space points.

The brush operators read mouse positions in a 3D View, so this needs Blender with a window (not
-b). The stroke points are projected into the largest 3D View: by default the view is turned to look
straight at the stroke (along the mean surface normal) for the stroke and put back afterwards.
"""
import os

import bpy
import numpy as np
from mathutils import Vector

from . import ops as _ops
from .ops import _obj, _push_undo, command

MODES = {
    # mode: (object mode, tool settings attr, operator, essentials file)
    "SCULPT": ("SCULPT", "sculpt", "sculpt.brush_stroke", "mesh_sculpt"),
    "TEXTURE_PAINT": ("TEXTURE_PAINT", "image_paint", "paint.image_paint", "mesh_texture"),
    "VERTEX_PAINT": ("VERTEX_PAINT", "vertex_paint", "paint.vertex_paint", "mesh_vertex"),
    "WEIGHT_PAINT": ("WEIGHT_PAINT", "weight_paint", "paint.weight_paint", "mesh_weight"),
}
VIEWS = ("FRONT", "BACK", "LEFT", "RIGHT", "TOP", "BOTTOM")


def _brush_file(kind):
    return os.path.join(bpy.utils.system_resource("DATAFILES"), "assets", "brushes", f"essentials_brushes-{kind}.blend")


def brush_names(mode):
    with bpy.data.libraries.load(_brush_file(MODES[mode][3]), assets_only=True) as (src, _):
        return sorted(src.brushes)


def _view3d():
    wm = bpy.context.window_manager
    best = None
    for win in wm.windows:
        for a in win.screen.areas:
            if a.type == "VIEW_3D" and (best is None or a.width * a.height > best[1].width * best[1].height):
                best = (win, a)
    if best is None:
        raise RuntimeError("brush strokes need Blender with a window showing a 3D View (not blender -b)")
    win, area = best
    region = next(r for r in area.regions if r.type == "WINDOW")
    return win, area, region, area.spaces.active.region_3d


def _px_radius(region, rv3d, p, radius):
    """The brush radius in region pixels at world point p (paint strokes size dabs in pixels)."""
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    right = rv3d.view_rotation @ Vector((1.0, 0.0, 0.0))
    a = location_3d_to_region_2d(region, rv3d, p)
    b = location_3d_to_region_2d(region, rv3d, p + right * radius)
    return max(1.0, (b - a).length) if a is not None and b is not None else 50.0


def _densify(pts, step):
    out = [pts[0]]
    for a, b in zip(pts[:-1], pts[1:]):
        n = max(1, int(np.ceil((b - a).length / step)))
        out += [a.lerp(b, (i + 1) / n) for i in range(n)]
    return out


def _snapshot(obj, mode, vgroup):
    me = obj.data
    if mode == "SCULPT":
        a = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", a)
        return a.reshape(-1, 3)
    if mode == "VERTEX_PAINT":
        ca = me.color_attributes.active_color
        if ca is None:
            return None
        a = np.empty(len(ca.data) * 4)
        ca.data.foreach_get("color", a)
        return a.reshape(-1, 4)
    if mode == "WEIGHT_PAINT":
        g = obj.vertex_groups.get(vgroup) if vgroup else obj.vertex_groups.active
        if g is None:
            return None
        w = np.zeros(len(me.vertices))
        for v in me.vertices:
            for e in v.groups:
                if e.group == g.index:
                    w[v.index] = e.weight
        return w
    img = _paint_image(obj)
    if img is None:
        return None
    a = np.empty(img.size[0] * img.size[1] * 4, np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(-1, 4)


def _paint_image(obj):
    """The image texture paint draws on: the material's active Image Texture node, else its first."""
    mat = obj.active_material
    if mat is None or not mat.node_tree:
        return None
    nodes = [n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image is not None]
    act = mat.node_tree.nodes.active
    if act is not None and act in nodes:
        return act.image
    return nodes[0].image if nodes else None


def _change(mode, before, after):
    if before is None or after is None or before.shape != after.shape:
        return {}
    if mode == "SCULPT":
        d = np.linalg.norm(after - before, axis=1)
        return {"moved_verts": int((d > 1e-6).sum()), "max_move": round(float(d.max()) if len(d) else 0.0, 4)}
    if mode == "WEIGHT_PAINT":
        d = np.abs(after - before)
        return {"changed_verts": int((d > 1e-5).sum()), "mean_weight_in_group": round(float(after[after > 0].mean()) if (after > 0).any() else 0.0, 3)}
    d = np.abs(after - before).max(axis=1)
    key = "changed_pixels" if mode == "TEXTURE_PAINT" else "changed_corners"
    return {key: int((d > 1e-4).sum())}


def _activate(paint, mode, name):
    """Make `name` the active brush. Right after a file load Blender's brush library is still loading
    and activating from it is silently cancelled, so fall back to a copy of the brush appended into
    this file (marked as an asset, which is what the local library activates)."""
    if paint.brush is not None and paint.brush.name == name:
        return
    kind = MODES[mode][3]
    try:
        r = bpy.ops.brush.asset_activate(asset_library_type="ESSENTIALS",
                                         relative_asset_identifier=f"brushes/essentials_brushes-{kind}.blend/Brush/{name}")
    except RuntimeError:
        r = {"CANCELLED"}
    if "FINISHED" in r and paint.brush is not None and paint.brush.name == name:
        return
    if name not in brush_names(mode):
        raise ValueError(f"no {mode.lower().replace('_', ' ')} brush '{name}': {brush_names(mode)}")
    local = next((b for b in bpy.data.brushes if b.name == name and b.library is None and b.asset_data), None)
    if local is None:
        with bpy.data.libraries.load(_brush_file(kind), link=False, assets_only=True) as (_, dst):
            dst.brushes = [name]
        local = dst.brushes[0]
        if local.asset_data is None:
            local.asset_mark()
    r = bpy.ops.brush.asset_activate(asset_library_type="LOCAL", relative_asset_identifier=f"Brush/{local.name}")
    if "FINISHED" not in r or paint.brush is None or paint.brush.name != local.name:
        raise RuntimeError(f"Blender would not activate the brush '{name}'")


@command()
def brush(action="stroke", object=None, mode="SCULPT", name="Draw", points=None, radius=0.05, strength=None,
          invert=False, smooth=False, color=None, weight=None, vertex_group=None, view="auto", spacing=0.25,
          mirror=None):
    """Blender's real sculpt and paint brushes along a stroke of world-space points (GUI only).
    action: list (mode: the brush names) · stroke. mode SCULPT | TEXTURE_PAINT | VERTEX_PAINT |
    WEIGHT_PAINT; name = brush ('Clay Strips', 'Crease Sharp', 'Grab', 'Mask', 'Paint Hard',
    'Add Weight'...); points = [[x,y,z], ...] on the surface (one point = one dab); radius in metres;
    strength 0-1; invert (dig instead of add, subtract weight); smooth (the stroke smooths);
    color [r,g,b] (paint); weight 0-1 and vertex_group (weight paint, made if missing);
    view 'auto' (look along the surface normal, restored afterwards) | FRONT.. | 'current';
    spacing = dab spacing as a fraction of the radius; mirror e.g. 'X' = symmetric stroke."""
    mode = mode.upper()
    if mode not in MODES:
        raise ValueError(f"mode must be one of {list(MODES)}")
    if action == "list":
        return {"mode": mode, "brushes": brush_names(mode)}
    if action != "stroke":
        raise ValueError("action must be stroke or list")
    obj = _obj(object)
    bpy.context.view_layer.update()     # a just-added object's matrix_world is stale until this
    if not points:
        raise ValueError("stroke needs points: [[x,y,z], ...] in world space")
    pts = [Vector(p) for p in points]
    obj_mode, ts_attr, op_name, kind = MODES[mode]
    win, area, region, rv3d = _view3d()
    if mode == "TEXTURE_PAINT" and _paint_image(obj) is None:
        raise ValueError(f"'{obj.name}' has no image to paint: give it a material with an Image Texture node "
                         "(image action=new, node_tree) and a UV map first")
    _push_undo(obj.name)
    me = obj.data
    stroked = False

    saved_view = (rv3d.view_location.copy(), rv3d.view_rotation.copy(), rv3d.view_distance, rv3d.view_perspective)
    saved_mirror = (me.use_mirror_x, me.use_mirror_y, me.use_mirror_z)
    ts = bpy.context.scene.tool_settings
    paint = getattr(ts, ts_attr)
    ups = paint.unified_paint_settings
    saved_ups = {k: getattr(ups, k) for k in ("use_locked_size", "unprojected_size", "size", "strength", "weight")}
    saved_ups["color"] = tuple(ups.color)

    if mode == "WEIGHT_PAINT":
        g = obj.vertex_groups.get(vertex_group) if vertex_group else obj.vertex_groups.active
        if g is None:
            g = obj.vertex_groups.new(name=vertex_group or "Group")
        obj.vertex_groups.active_index = g.index
        vertex_group = g.name
    if mode == "VERTEX_PAINT" and me.color_attributes.active_color is None:
        a = me.color_attributes.new("Color", "BYTE_COLOR", "CORNER")
        me.color_attributes.active_color = a
        a.data.foreach_set("color", [1.0] * (len(a.data) * 4))

    mw = obj.matrix_world
    mwi = mw.inverted()
    nmat = mw.to_3x3().inverted().transposed()
    normals = []
    for p in pts:
        ok, loc, nrm, _ = obj.closest_point_on_mesh(mwi @ p)
        if ok:
            normals.append((nmat @ nrm).normalized())
    try:
        with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region,
                                       object=obj, active_object=obj):
            for o in bpy.context.view_layer.objects:
                o.select_set(o == obj)
            bpy.context.view_layer.objects.active = obj
            if view == "auto":
                n = sum(normals, Vector()) if normals else Vector((0, -1, 0))
                n = n.normalized() if n.length > 1e-6 else Vector((0, -1, 0))
                c = sum(pts, Vector()) / len(pts)
                ext = max((p - c).length for p in pts)
                rv3d.view_perspective = "ORTHO"
                rv3d.view_rotation = n.to_track_quat("Z", "Y")
                rv3d.view_location = c
                rv3d.view_distance = max(2.5 * (ext + radius), 6 * radius)
            elif view and view.upper() in VIEWS:
                bpy.ops.view3d.view_axis(type=view.upper())
                bpy.ops.view3d.view_selected()
            elif view not in (None, "current"):
                raise ValueError(f"view must be 'auto', 'current' or one of {VIEWS}")
            rv3d.update()
            bpy.ops.object.mode_set(mode=obj_mode)
            _activate(paint, mode, name)
            br = paint.brush
            used = br.name if br else None
            c = sum(pts, Vector()) / len(pts)
            px = 2.0 * _px_radius(region, rv3d, c, radius)     # paint sizes are diameters in pixels
            for s in (br, ups):
                if mode == "SCULPT":
                    s.use_locked_size = "SCENE"           # world size: exact whatever the view
                    s.unprojected_size = 2.0 * radius     # a diameter
                else:
                    s.use_locked_size = "VIEW"            # the paint modes only size in pixels (checked:
                                                          # 2x the pixel radius covers exactly the radius)
                    s.size = max(1, int(round(px)))
                if strength is not None:
                    s.strength = float(strength)
                if weight is not None:
                    s.weight = float(weight)
                if color is not None:
                    s.color = tuple(color)[:3]
            if mirror:
                me.use_mirror_x, me.use_mirror_y, me.use_mirror_z = ("X" in mirror.upper(), "Y" in mirror.upper(), "Z" in mirror.upper())
            before = _snapshot(obj, mode, vertex_group)

            from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_origin_3d, region_2d_to_vector_3d
            dabs = _densify(pts, max(radius * spacing, 1e-4)) if len(pts) > 1 else pts
            stroke, missed = [], 0
            for i, p in enumerate(dabs):
                m = location_3d_to_region_2d(region, rv3d, p)
                if m is None or not (0 <= m.x < region.width and 0 <= m.y < region.height):
                    missed += 1
                    continue
                o3 = region_2d_to_origin_3d(region, rv3d, m)
                d3 = region_2d_to_vector_3d(region, rv3d, m)
                hit, loc, _, _ = obj.ray_cast(mwi @ o3, (mwi.to_3x3() @ d3).normalized())
                if not hit or ((mw @ loc) - p).length > max(radius, 0.01):
                    missed += 1
                    continue
                stroke.append({"name": "", "location": mwi @ p, "mouse": m, "mouse_event": m, "pressure": 1.0,
                               "size": px, "x_tilt": 0.0, "y_tilt": 0.0, "time": len(stroke) * 0.01,
                               "is_start": not stroke})
            if not stroke:
                raise ValueError(f"none of the {len(dabs)} stroke points is on the visible surface of "
                                 f"'{obj.name}' from this view: put the points on the surface, or try view='auto'")
            stroke_mode = "SMOOTH" if smooth else ("INVERT" if invert else "NORMAL")
            cat, opn = op_name.split(".")
            getattr(getattr(bpy.ops, cat), opn)(stroke=stroke, mode=stroke_mode)
            stroked = True
            bpy.ops.object.mode_set(mode="OBJECT")
            after = _snapshot(obj, mode, vertex_group)
    except Exception:
        if not stroked:
            if obj.mode != "OBJECT":
                with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region,
                                               object=obj, active_object=obj):
                    bpy.ops.object.mode_set(mode="OBJECT")
            _ops.undo(1)     # drop the undo step (and a vertex group / colour layer made for it)
        raise
    finally:
        if obj.mode != "OBJECT":
            with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region,
                                           object=obj, active_object=obj):
                bpy.ops.object.mode_set(mode="OBJECT")
        for k, v in saved_ups.items():
            setattr(ups, k, v)
        me = obj.data     # an undo on the error path swaps the mesh
        me.use_mirror_x, me.use_mirror_y, me.use_mirror_z = saved_mirror
        if view == "auto":
            rv3d.view_location, rv3d.view_rotation, rv3d.view_distance, rv3d.view_perspective = saved_view
    out = {"object": obj.name, "mode": mode, "brush": used, "dabs": len(stroke), "missed_points": missed,
           **_change(mode, before, after)}
    if mode == "TEXTURE_PAINT":
        img = _paint_image(obj)
        out["image"] = img.name
        out["note"] = "painted pixels live in memory: image(action='save' or 'pack') keeps them"
    if mode == "WEIGHT_PAINT":
        out["vertex_group"] = vertex_group
    if missed:
        out["warning"] = f"{missed} of {len(dabs)} dabs were not on the visible surface and were skipped"
    return out
