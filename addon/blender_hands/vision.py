"""Eyes: render the model from named views with wireframe + selection overlays,
and map pixels in those renders back to 3D (picking, box select).

Every render remembers its camera, so a later pick at pixel (x, y) in view
"front" hits exactly what was drawn at that pixel.
"""
import base64
import math
import operator
import os
import tempfile

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

TMP = os.path.join(tempfile.gettempdir(), "blender_hands")
os.makedirs(TMP, exist_ok=True)

CAM_NAME = "_bh_cam"
OVERLAY_PREFIX = "_bh_overlay"

# Direction the camera LOOKS FROM (camera position relative to target), Blender is Z-up, -Y is front.
VIEW_DIRS = {
    "front": Vector((0, -1, 0)),
    "back": Vector((0, 1, 0)),
    "right": Vector((1, 0, 0)),
    "left": Vector((-1, 0, 0)),
    "top": Vector((0, 0, 1)),
    "bottom": Vector((0, 0, -1)),
    "persp": Vector((1, -1.25, 0.9)).normalized(),
    "persp_back": Vector((-1, 1.25, 0.9)).normalized(),
}
ORTHO_VIEWS = {"front", "back", "right", "left", "top", "bottom"}

# view name -> camera description used for the most recent render of that view
LAST_VIEWS = {}


# ---------------------------------------------------------------- helpers
def visible_mesh_objects():
    return [o for o in bpy.context.scene.objects
            if o.type == "MESH" and not o.name.startswith(OVERLAY_PREFIX) and o.visible_get()]


def world_bounds(objs):
    pts = []
    for o in objs:
        pts += [o.matrix_world @ Vector(c) for c in o.bound_box]
    if not pts:
        return Vector((0, 0, 0)), 1.0
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return (lo + hi) / 2, max((hi - lo).length / 2, 1e-3)


def _look_rotation(direction_to_target, up_hint):
    """Rotation matrix for a camera looking along `direction_to_target`."""
    fwd = direction_to_target.normalized()
    if abs(fwd.dot(up_hint)) > 0.999:
        up_hint = Vector((0, 1, 0))
    right = fwd.cross(up_hint).normalized()
    up = right.cross(fwd).normalized()
    # camera looks down its local -Z, local +Y is up
    m = Matrix((right, up, -fwd)).transposed()
    return m


def make_camera_desc(view, center, radius, size, custom_dir=None):
    d = Vector(custom_dir).normalized() if custom_dir is not None else VIEW_DIRS[view]
    ortho = view in ORTHO_VIEWS and custom_dir is None
    up_hint = Vector((0, 1, 0)) if view in ("top", "bottom") else Vector((0, 0, 1))
    rot = _look_rotation(-d, up_hint)
    fov = math.radians(40)
    if ortho:
        dist = radius * 4
        scale = radius * 2.3
    else:
        dist = radius / math.sin(fov / 2) * 1.08
        scale = None
    pos = center + d * dist
    mw = Matrix.Translation(pos) @ rot.to_4x4()
    return {"view": view, "ortho": ortho, "matrix": [list(r) for r in mw],
            "ortho_scale": scale, "fov": fov, "size": size,
            "clip_end": dist + radius * 4}


def _desc_matrix(desc):
    return Matrix(desc["matrix"])


def project(desc, p_world):
    """World point -> (px, py, depth). Pixel origin is top-left of the render."""
    mw = _desc_matrix(desc)
    pc = mw.inverted() @ Vector(p_world)
    s = desc["size"]
    if desc["ortho"]:
        nx, ny = pc.x / (desc["ortho_scale"] / 2), pc.y / (desc["ortho_scale"] / 2)
    else:
        if pc.z >= -1e-6:
            return None
        t = math.tan(desc["fov"] / 2)
        nx, ny = pc.x / (-pc.z * t), pc.y / (-pc.z * t)
    return ((nx * 0.5 + 0.5) * s, (0.5 - ny * 0.5) * s, -pc.z)


def pixel_ray(desc, px, py):
    """Pixel -> (origin, direction) in world space."""
    mw = _desc_matrix(desc)
    s = desc["size"]
    nx, ny = (px / s) * 2 - 1, 1 - (py / s) * 2
    rot = mw.to_3x3()
    if desc["ortho"]:
        h = desc["ortho_scale"] / 2
        origin = mw @ Vector((nx * h, ny * h, 0))
        direction = rot @ Vector((0, 0, -1))
    else:
        t = math.tan(desc["fov"] / 2)
        origin = mw.translation.copy()
        direction = rot @ Vector((nx * t, ny * t, -1))
    return origin, direction.normalized()


def world_bvh(obj):
    """BVH of the object's (unmodified) mesh in world space, plus the bmesh it came from."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.transform(obj.matrix_world)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    return BVHTree.FromBMesh(bm), bm


# ---------------------------------------------------------------- overlays
def _prism_mesh(name, segments, points, thick):
    """Thin square tubes along segments + small cubes at points -> overlay mesh."""
    bm = bmesh.new()
    for a, b in segments:
        a, b = Vector(a), Vector(b)
        d = b - a
        if d.length < 1e-9:
            continue
        n = d.normalized()
        u = n.cross(Vector((0, 0, 1)) if abs(n.z) < 0.9 else Vector((1, 0, 0))).normalized() * thick
        w = n.cross(u).normalized() * thick
        ring_a = [bm.verts.new(a + u), bm.verts.new(a + w), bm.verts.new(a - u), bm.verts.new(a - w)]
        ring_b = [bm.verts.new(b + u), bm.verts.new(b + w), bm.verts.new(b - u), bm.verts.new(b - w)]
        for i in range(4):
            j = (i + 1) % 4
            bm.faces.new((ring_a[i], ring_a[j], ring_b[j], ring_b[i]))
    for p in points:
        m = Matrix.Translation(Vector(p))
        bmesh.ops.create_cube(bm, size=thick * 4.5, matrix=m)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def build_overlays(objs, radius, wire=True, highlight=True, active=None):
    made = []
    for obj in objs:
        mw = obj.matrix_world
        me = obj.data
        wpos = [mw @ v.co for v in me.vertices]
        if wire and len(me.edges) < 60000:
            segs = [(wpos[e.vertices[0]], wpos[e.vertices[1]]) for e in me.edges]
            ob = _prism_mesh(f"{OVERLAY_PREFIX}_wire_{obj.name}", segs, [], radius * 0.0028)
            ob.color = (0.05, 0.05, 0.07, 1)
            made.append(ob)
        if highlight and obj == active:
            sel_e = [e for e in me.edges if e.select]
            sel_v = [v.index for v in me.vertices if v.select]
            segs = [(wpos[e.vertices[0]], wpos[e.vertices[1]]) for e in sel_e]
            pts = [wpos[i] for i in sel_v] if len(sel_v) < 4000 else []
            if segs or pts:
                ob = _prism_mesh(f"{OVERLAY_PREFIX}_sel_{obj.name}", segs, pts, radius * 0.0055)
                ob.color = (1.0, 0.45, 0.0, 1)
                made.append(ob)
            # tint selected faces
            sel_f = [p for p in me.polygons if p.select]
            if sel_f:
                bm = bmesh.new()
                vmap = {}
                for p in sel_f:
                    vs = []
                    for vi in p.vertices:
                        if vi not in vmap:
                            vmap[vi] = bm.verts.new(wpos[vi] + (mw.to_3x3() @ me.vertices[vi].normal).normalized() * radius * 0.002)
                        vs.append(vmap[vi])
                    try:
                        bm.faces.new(vs)
                    except ValueError:
                        pass
                m2 = bpy.data.meshes.new(f"{OVERLAY_PREFIX}_selface")
                bm.to_mesh(m2)
                bm.free()
                ob = bpy.data.objects.new(f"{OVERLAY_PREFIX}_selface_{obj.name}", m2)
                bpy.context.scene.collection.objects.link(ob)
                ob.color = (1.0, 0.72, 0.35, 1)
                made.append(ob)
    return made


def clear_overlays():
    for ob in list(bpy.data.objects):
        if ob.name.startswith(OVERLAY_PREFIX):
            me = ob.data
            bpy.data.objects.remove(ob, do_unlink=True)
            if me and me.users == 0:
                bpy.data.meshes.remove(me)


# ---------------------------------------------------------------- render
def _camera():
    cam = bpy.data.objects.get(CAM_NAME)
    if cam is None:
        cam = bpy.data.objects.new(CAM_NAME, bpy.data.cameras.new(CAM_NAME))
        bpy.context.scene.collection.objects.link(cam)
    return cam


def _apply_desc(cam, desc):
    cam.matrix_world = _desc_matrix(desc)
    cd = cam.data
    if desc["ortho"]:
        cd.type = "ORTHO"
        cd.ortho_scale = desc["ortho_scale"]
    else:
        cd.type = "PERSP"
        cd.sensor_fit = "AUTO"
        cd.angle = desc["fov"]
    cd.clip_start = 0.001 * desc["clip_end"]
    cd.clip_end = desc["clip_end"]


def _setup_render(size, silhouette=False, xray=False):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x = size
    sc.render.resolution_y = size
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    sh = sc.display.shading
    if sc.world is None:
        sc.world = bpy.data.worlds.new("World")
    if silhouette:
        sh.light = "FLAT"
        sh.color_type = "SINGLE"
        sh.single_color = (1, 1, 1)
        sh.show_cavity = False
        sh.show_object_outline = False
        sh.show_xray = False
        sc.world.color = (0, 0, 0)
    else:
        sh.light = "STUDIO"
        sh.color_type = "OBJECT"
        sh.show_cavity = True
        sh.cavity_type = "WORLD"
        sh.show_object_outline = True
        sh.show_xray = xray
        sh.xray_alpha = 0.45
        sh.show_specular_highlight = True
        sc.world.color = (0.21, 0.22, 0.24)
    sc.display.render_aa = "8"


# Everything _setup_render and render_views change on the scene. render_views puts it all back,
# so a look leaves the user's own render setup (engine, size, output path, shading) as it was.
# Order matters: file_format before the colour settings it constrains.
_RENDER_STATE = (
    "render.engine", "render.resolution_x", "render.resolution_y", "render.resolution_percentage",
    "render.film_transparent", "render.filepath", "render.image_settings.file_format",
    "render.image_settings.color_mode", "render.image_settings.color_depth", "display.render_aa",
    "display.shading.light", "display.shading.color_type", "display.shading.single_color",
    "display.shading.show_cavity", "display.shading.cavity_type", "display.shading.show_object_outline",
    "display.shading.show_xray", "display.shading.xray_alpha", "display.shading.show_specular_highlight",
)


def save_render_state(sc, paths=_RENDER_STATE):
    """Snapshot scene settings (dotted paths from the scene), the world and the scene camera."""
    state = {"paths": [], "camera": sc.camera}
    for path in paths:
        try:
            v = operator.attrgetter(path)(sc)
        except AttributeError:
            continue  # not in this build (scene.cycles without the Cycles add-on)
        state["paths"].append(path)
        state[path] = v if isinstance(v, (str, int, float, bool)) else tuple(v)
    world = sc.world
    state["world"] = (world, tuple(world.color) if world else None)
    return state


def restore_render_state(sc, state):
    for path in state["paths"]:
        owner, _, attr = path.rpartition(".")
        try:
            setattr(operator.attrgetter(owner)(sc), attr, state[path])
        except (AttributeError, TypeError, ValueError):
            pass  # a value this Blender no longer accepts: keep going, restore the rest
    world, color = state["world"]
    if world is None:
        made = sc.world
        sc.world = None
        if made is not None and made.users == 0:
            bpy.data.worlds.remove(made)
    else:
        sc.world = world
        world.color = color
    try:
        sc.camera = state["camera"]
    except (ReferenceError, TypeError):
        pass  # that camera was deleted meanwhile


def render_views(views=("front", "right", "top", "persp"), size=512, wire=True,
                 highlight=True, xray=False, focus=None, silhouette=False, custom_dirs=None):
    sc = bpy.context.scene
    objs = visible_mesh_objects()
    if focus:
        fobj = [bpy.data.objects[focus]]
    else:
        fobj = objs
    center, radius = world_bounds(fobj)
    active = bpy.context.view_layer.objects.active
    hidden_others = []
    state = save_render_state(sc)
    out = []
    try:
        if focus and silhouette:
            for o in objs:
                if o.name != focus:
                    hidden_others.append((o, o.hide_render))
                    o.hide_render = True
        if not silhouette:
            build_overlays(objs, radius, wire, highlight, active)
        sc.camera = _camera()
        cam = sc.camera
        _setup_render(size, silhouette=silhouette, xray=xray)
        for v in views:
            cdir = (custom_dirs or {}).get(v)
            if v not in VIEW_DIRS and cdir is None:
                raise ValueError(f"unknown view '{v}', use one of {list(VIEW_DIRS)} or pass custom_dirs")
            desc = make_camera_desc(v, center, radius, size, cdir)
            _apply_desc(cam, desc)
            path = os.path.join(TMP, f"{'sil_' if silhouette else ''}{v}.png")
            sc.render.filepath = path
            bpy.ops.render.render(write_still=True)
            if not silhouette:
                LAST_VIEWS[v] = desc
            with open(path, "rb") as fh:
                b64 = base64.b64encode(fh.read()).decode()
            out.append({"view": v, "path": path, "png_b64": b64, "size": size,
                        "ortho": desc["ortho"], "axes": _axis_hint(v, desc)})
    finally:
        for o, was_hidden in hidden_others:
            o.hide_render = was_hidden
        clear_overlays()
        restore_render_state(sc, state)
    return out


def _axis_hint(view, desc):
    """Tell the viewer which world axis points right and up in this image."""
    rot = _desc_matrix(desc).to_3x3()
    right, up = rot.col[0], rot.col[1]

    def name(v):
        i = max(range(3), key=lambda k: abs(v[k]))
        if abs(v[i]) < 0.9:
            return f"({v.x:.2f},{v.y:.2f},{v.z:.2f})"
        return ("+" if v[i] > 0 else "-") + "XYZ"[i]
    return {"right": name(right), "up": name(up)}
