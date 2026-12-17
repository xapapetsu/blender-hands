"""Presentation renders in the standard review format: FRONT, BACK, SIDE, QUARTER.

A seamless curved cyclorama backdrop, a three-point area-light rig scaled to the subject,
long-lens cameras framed on the subject's bounds, Cycles + denoise, then a labelled
contact sheet. Same setup every time, so rounds are comparable.
"""
import base64
import math
import os
import tempfile

import bmesh
import bpy
from mathutils import Vector

from . import vision
from .ops import command

STUDIO = "_bh_studio"
# turntable: the subject rotates about Z, camera/lights/backdrop stay put (consistent lighting)
VIEW_TURN = {"front": 0.0, "back": 180.0, "side": -90.0, "quarter": -38.0}
# scene settings present_views changes; restored afterwards (with the world and the scene camera)
_PRESENT_STATE = (
    "render.engine", "render.resolution_x", "render.resolution_y", "render.resolution_percentage",
    "render.filepath", "cycles.samples", "cycles.use_denoising", "cycles.max_bounces",
    "cycles.transparent_max_bounces", "view_settings.view_transform", "view_settings.look",
    "render.film_transparent", "render.image_settings.file_format", "render.image_settings.color_mode",
    "render.image_settings.color_depth",
)


def _bounds(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in objs:
        ev = o.evaluated_get(dg)
        try:
            if o.type in ("CURVE", "FONT", "SURFACE", "META"):
                # evaluated curve bound boxes are unreliable in background mode: measure the mesh
                me = ev.to_mesh()
                pts += [ev.matrix_world @ v.co for v in me.vertices]
                ev.to_mesh_clear()
            else:
                pts += [ev.matrix_world @ Vector(c) for c in ev.bound_box]
        except Exception:  # noqa: BLE001
            pass
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _clear_studio():
    for o in list(bpy.data.objects):
        if o.name.startswith(STUDIO):
            bpy.data.objects.remove(o, do_unlink=True)


def _cyclorama(lo, hi, tone=0.18, front_y=None):
    """Floor that curves up into a back wall, sized to the subject and centred on it.
    front_y: world y the floor must reach toward the camera (so a camera pulled back to fit a wide
    subject never sees past its front edge)."""
    size = max(hi.x - lo.x, hi.z - lo.z) * 3.0
    cx = 0.5 * (lo.x + hi.x)
    bm = bmesh.new()
    R = size * 0.35
    prof = []
    for i in range(13):                     # curved cove from floor (z=0) up to the wall (y=R)
        a = math.pi / 2 * i / 12
        prof.append((R * math.sin(a), R - R * math.cos(a)))       # (y, z) relative
    rows = [(-size, 0.0)] + [(p[0], p[1]) for p in prof[1:]] + [(R, size * 1.2)]
    yb = hi.y + size * 0.25
    near = -size * 1.2 if front_y is None else min(-size * 1.2, front_y - yb)
    verts = []
    for (y, z) in [(near, 0.0)] + prof + [(R, size * 1.2)]:
        row = [bm.verts.new((cx + x, yb + y, lo.z + z)) for x in (-size, size)]
        verts.append(row)
    for a, b in zip(verts, verts[1:]):
        try:
            bm.faces.new((a[0], a[1], b[1], b[0]))
        except ValueError:
            pass
    me = bpy.data.meshes.new(STUDIO + "_cyc")
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    ob = bpy.data.objects.new(STUDIO + "_cyc", me)
    bpy.context.scene.collection.objects.link(ob)
    mat = bpy.data.materials.new(STUDIO + "_cyc")
    mat.use_nodes = True
    b = mat.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (tone, tone, tone * 1.02, 1)
    b.inputs["Roughness"].default_value = 0.85
    me.materials.append(mat)
    return ob


def _area(name, loc, target, size, power, color=(1, 1, 1)):
    ld = bpy.data.lights.new(STUDIO + name, "AREA")
    ld.shape = "DISK"
    ld.size = size
    ld.energy = power
    ld.color = color
    ob = bpy.data.objects.new(STUDIO + name, ld)
    bpy.context.scene.collection.objects.link(ob)
    ob.location = loc
    ob.rotation_euler = (target - loc).normalized().to_track_quat("-Z", "Y").to_euler()
    return ob


@command()
def present_views(objects=None, views=("front", "back", "side", "quarter"), height=900, samples=48,
                  exposure=1.0, out=None, backdrop=0.18, lens=85.0, engine="CYCLES", focus_z=None,
                  mode="studio", frame=None):
    """Render the subject from front/back/side/quarter with a fixed studio and return a labelled sheet.
    mode: studio | clay (form only) | grazing (raking light reveals surface relief) | silhouette |
    sunset (warm low sun + sky) | overcast (soft dome). frame: (zmin, zmax) to frame a region (close-ups)."""
    sc = bpy.context.scene
    objs = [bpy.data.objects[n] for n in objects] if objects else \
        [o for o in sc.objects if o.type in ("MESH", "CURVES", "CURVE", "SURFACE", "META", "FONT", "POINTCLOUD", "VOLUME") and o.visible_get() and not o.name.startswith(("_bh", STUDIO))]
    state = vision.save_render_state(sc, _PRESENT_STATE)
    _clear_studio()
    lo, hi = _bounds(objs)
    c = (lo + hi) / 2
    H = hi.z - lo.z
    W = max(hi.x - lo.x, hi.y - lo.y)
    body_lo, body_hi = lo.copy(), hi.copy()
    s = (body_hi.z - body_lo.z) / 1.7             # scale light rig to subject height
    e = exposure * s * s * 0.26                  # calibrated: mid-grey card ~0.18 albedo reads ~sRGB 118
    world = sc.world or bpy.data.worlds.new("World")
    sc.world = world
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    saved_world = (tuple(bg.inputs[0].default_value), bg.inputs[1].default_value)
    vl = bpy.context.view_layer
    saved_override = vl.material_override
    if mode in ("studio", "clay"):
        _area("_key", c + Vector((-1.6, -2.2, 1.6)) * s, c + Vector((0, 0, 0.15 * H)), 1.6 * s, 700 * e, (1.0, 0.96, 0.92))
        _area("_fill", c + Vector((2.2, -1.6, 0.6)) * s, c, 2.2 * s, 260 * e, (0.94, 0.97, 1.0))
        _area("_rim", c + Vector((1.2, 2.4, 1.9)) * s, c + Vector((0, 0, 0.25 * H)), 1.2 * s, 520 * e, (1.0, 0.95, 0.9))
        _area("_rim2", c + Vector((-1.6, 2.2, 1.2)) * s, c, 1.2 * s, 300 * e)
    elif mode == "grazing":
        # one hard light almost parallel to the surface (camera-left, 12 deg elevation): any
        # deformation, fold or seam relief throws a shadow; weak fill so shadows stay readable
        _area("_rake", c + Vector((-3.2, -0.9, -0.05)) * s, c, 0.25 * s, 1400 * e, (1.0, 0.98, 0.95))
        _area("_fill", c + Vector((2.2, -1.6, 0.6)) * s, c, 2.2 * s, 40 * e)
    elif mode == "sunset":
        sun_d = bpy.data.lights.new(STUDIO + "_sun", "SUN")
        sun_d.energy = 4.5 * exposure
        sun_d.color = (1.0, 0.72, 0.45)
        sun_d.angle = math.radians(1.5)
        sun = bpy.data.objects.new(STUDIO + "_sun", sun_d)
        sc.collection.objects.link(sun)
        sun.rotation_euler = (math.radians(78), 0, math.radians(-50))
        bg.inputs[0].default_value = (0.35, 0.45, 0.7, 1)
        bg.inputs[1].default_value = 0.55 * exposure
    elif mode == "overcast":
        bg.inputs[0].default_value = (0.85, 0.87, 0.9, 1)
        bg.inputs[1].default_value = 1.1 * exposure
    if mode in ("clay", "grazing") or mode == "silhouette":
        ov = bpy.data.materials.get(STUDIO + "_clay") or bpy.data.materials.new(STUDIO + "_clay")
        ov.use_nodes = True
        pb = ov.node_tree.nodes.get("Principled BSDF")
        if mode == "silhouette":
            pb.inputs["Base Color"].default_value = (0, 0, 0, 1)
            pb.inputs["Roughness"].default_value = 1.0
            pb.inputs["Specular IOR Level"].default_value = 0.0
            bg.inputs[0].default_value = (1, 1, 1, 1)
            bg.inputs[1].default_value = 1.0
        else:
            pb.inputs["Base Color"].default_value = (0.42, 0.42, 0.42, 1)
            pb.inputs["Roughness"].default_value = 0.65
            pb.inputs["Specular IOR Level"].default_value = 0.5
        if mode != "grazing":
            vl.material_override = ov
    cam_d = bpy.data.cameras.new(STUDIO + "_cam")
    cam_d.lens = lens
    cam_d.sensor_fit = "VERTICAL"
    cam_d.sensor_height = 24
    cam = bpy.data.objects.new(STUDIO + "_cam", cam_d)
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.render.engine = engine
    if engine == "CYCLES":
        sc.cycles.samples = samples
        sc.cycles.use_denoising = True
        sc.cycles.max_bounces = 8
        sc.cycles.transparent_max_bounces = 16
    aspect = 0.62
    sc.render.resolution_y = height
    sc.render.resolution_x = int(height * aspect)
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False                # the cyclorama is the background
    sc.render.image_settings.file_format = "PNG"      # the sheet is built from PNGs, whatever the scene saves
    try:
        sc.view_settings.view_transform = "AgX"
        sc.view_settings.look = "AgX - Medium High Contrast"
    except TypeError:
        pass
    fov_v = 2 * math.atan(12 / lens)
    fit_h = H * 1.12
    if frame is not None:
        fit_h = (frame[1] - frame[0]) * 1.1
        focus_z = 0.5 * (frame[0] + frame[1])
    dist = (fit_h / 2) / math.tan(fov_v / 2) + W / 2
    if frame is None:
        # The subject turns on the turntable, so its widest reach from the pivot faces the camera
        # side-on in some view: fit that across the frame as well as the height (wide props, T-poses).
        reach = max(math.hypot(x - c.x, y - c.y) for x in (lo.x, hi.x) for y in (lo.y, hi.y))
        dist = max(dist, reach * 1.12 / (math.tan(fov_v / 2) * aspect) + reach)
    if mode != "silhouette":
        _cyclorama(lo, hi, backdrop, front_y=c.y - 1.1 * dist)
    target = Vector((c.x, c.y, focus_z if focus_z is not None else c.z))
    tmp = os.path.join(tempfile.gettempdir(), "blender_hands")
    os.makedirs(tmp, exist_ok=True)
    paths = []
    cam.location = target + Vector((0, -1, 0.05)) * dist
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    pivot = bpy.data.objects.new(STUDIO + "_turntable", None)
    sc.collection.objects.link(pivot)
    pivot.location = Vector((c.x, c.y, lo.z))
    roots = [o for o in objs if o.parent is None or o.parent not in objs]
    saved = {o: (o.parent, o.matrix_world.copy()) for o in roots}
    bpy.context.view_layer.update()
    for o in roots:
        mw = o.matrix_world.copy()
        o.parent = pivot
        o.matrix_parent_inverse = pivot.matrix_world.inverted()
        o.matrix_world = mw
    try:
        for v in views:
            pivot.rotation_euler = (0, 0, math.radians(VIEW_TURN[v]))
            bpy.context.view_layer.update()
            # per-process name: two renders running at once overwrote each other's views
            p = os.path.join(tmp, f"present_{os.getpid()}_{v}.png")
            sc.render.filepath = p
            bpy.ops.render.render(write_still=True)
            paths.append(p)
    finally:
        vl.material_override = saved_override
        bg.inputs[0].default_value = saved_world[0]
        bg.inputs[1].default_value = saved_world[1]
        pivot.rotation_euler = (0, 0, 0)
        bpy.context.view_layer.update()
        for o, (par, mw) in saved.items():
            o.parent = par
            o.matrix_world = mw
        _clear_studio()
        vision.restore_render_state(sc, state)
    sheet = out or os.path.join(tmp, "present_sheet.png")
    _sheet(paths, [v if mode == "studio" else f"{v}  {mode}" for v in views], sheet)
    with open(sheet, "rb") as fh:
        return {"sheet": sheet, "views": paths, "png_b64": base64.b64encode(fh.read()).decode()}


_SHEET_PAD = 34
_SHEET_BG = (18, 18, 20)
_SHEET_INK = (235, 235, 235)


def _sheet(paths, labels, out):
    """Compose the views side by side, each labelled. Uses PIL when Blender's Python has it,
    otherwise numpy and Blender's image API (a stock Blender has no PIL)."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        _sheet_bpy(paths, labels, out)
        return
    ims = [Image.open(p).convert("RGB") for p in paths]
    w, h = ims[0].size
    sheet = Image.new("RGB", (w * len(ims), h + _SHEET_PAD), _SHEET_BG)
    d = ImageDraw.Draw(sheet)
    for i, (im, lab) in enumerate(zip(ims, labels)):
        sheet.paste(im, (i * w, _SHEET_PAD))
        d.text((i * w + 12, 9), lab.upper(), fill=_SHEET_INK)
    sheet.save(out)


# 5x7 capitals for the sheet labels when PIL is missing ('#' = ink); other characters draw blank
_GLYPHS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", """
.###. #...# #...# ##### #...# #...# #...#|####. #...# #...# ####. #...# #...# ####.
.#### #.... #.... #.... #.... #.... .####|####. #...# #...# #...# #...# #...# ####.
##### #.... #.... ####. #.... #.... #####|##### #.... #.... ####. #.... #.... #....
.#### #.... #.... #.### #...# #...# .###.|#...# #...# #...# ##### #...# #...# #...#
##### ..#.. ..#.. ..#.. ..#.. ..#.. #####|..### ...#. ...#. ...#. ...#. #..#. .##..
#...# #..#. #.#.. ##... #.#.. #..#. #...#|#.... #.... #.... #.... #.... #.... #####
#...# ##.## #.#.# #.#.# #...# #...# #...#|#...# ##..# #.#.# #..## #...# #...# #...#
.###. #...# #...# #...# #...# #...# .###.|####. #...# #...# ####. #.... #.... #....
.###. #...# #...# #...# #.#.# #..#. .##.#|####. #...# #...# ####. #.#.. #..#. #...#
.#### #.... #.... .###. ....# ....# ####.|##### ..#.. ..#.. ..#.. ..#.. ..#.. ..#..
#...# #...# #...# #...# #...# #...# .###.|#...# #...# #...# #...# #...# .#.#. ..#..
#...# #...# #...# #.#.# #.#.# ##.## #...#|#...# #...# .#.#. ..#.. .#.#. #...# #...#
#...# #...# .#.#. ..#.. ..#.. ..#.. ..#..|##### ....# ...#. ..#.. .#... #.... #####
""".replace("\n", "|").strip("|").split("|")))


def _label_mask(text, scale=2):
    import numpy as np
    cols = []
    for ch in text.upper():
        rows = _GLYPHS[ch].split() if ch in _GLYPHS else ["....."] * 7
        cols += [np.array([[c == "#" for c in r] for r in rows]), np.zeros((7, 1), bool)]
    mask = np.hstack(cols) if cols else np.zeros((7, 1), bool)
    return np.kron(mask, np.ones((scale, scale), bool))


def _sheet_bpy(paths, labels, out):
    import numpy as np

    def read(path):  # top-down float RGBA
        img = bpy.data.images.load(path, check_existing=False)
        try:
            w, h = img.size
            px = np.empty(w * h * 4, np.float32)
            img.pixels.foreach_get(px)
            return px.reshape(h, w, 4)[::-1]
        finally:
            bpy.data.images.remove(img)

    ims = [read(p) for p in paths]
    h, w = ims[0].shape[:2]
    pad = _SHEET_PAD
    sheet = np.empty((h + pad, w * len(ims), 4), np.float32)
    sheet[...] = [c / 255 for c in _SHEET_BG] + [1.0]
    ink = [c / 255 for c in _SHEET_INK] + [1.0]
    for i, (im, lab) in enumerate(zip(ims, labels)):
        sheet[pad:, i * w:(i + 1) * w] = im[:h, :w]
        m = _label_mask(lab)[:, :max(w - 12, 0)]
        sheet[10:10 + m.shape[0], i * w + 12:i * w + 12 + m.shape[1]][m] = ink
    sheet[..., 3] = 1.0
    img = bpy.data.images.new(STUDIO + "_sheet", sheet.shape[1], sheet.shape[0], alpha=False)
    try:
        img.pixels.foreach_set(np.ascontiguousarray(sheet[::-1]).ravel())
        img.filepath_raw = out
        img.file_format = "PNG"
        img.save()
    finally:
        bpy.data.images.remove(img)
