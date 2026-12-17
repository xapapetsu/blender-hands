"""Shape keys, armatures, animation and the live viewport.

shape keys   list / add / activate / set / remove / mirror / reset. While a non-Basis key is
             active, every mesh tool (transform, sculpt, select by position...) works on that key.
armatures    build bones from world points, inspect them, pose and key them, skin meshes.
animation    key transforms, bones and shape keys; list keys (Blender 5 layered actions);
             interpolation; frame range; render frames or a video.
viewport     screenshot of the user's own 3D View, optionally after changing its shading or view.
"""
import base64
import glob
import math
import os
import struct
import tempfile

import bpy
import numpy as np
from mathutils import Euler, Vector

from .ops import _r, command


def _any_obj(name=None, kind=None):
    obj = bpy.data.objects.get(name) if name else bpy.context.view_layer.objects.active
    if obj is None:
        if name:
            raise ValueError(f"no object '{name}' (objects: {sorted(o.name for o in bpy.data.objects)[:40]})")
        raise ValueError("no object: pass object=")
    if kind and obj.type != kind:
        raise ValueError(f"'{obj.name}' is a {obj.type}, not a {kind}")
    return obj


def _with_mode(obj, mode, fn):
    """Run fn() with obj active in `mode`, then go back to Object Mode."""
    from .api import _override
    for o in bpy.context.view_layer.objects:
        o.select_set(o == obj)
    bpy.context.view_layer.objects.active = obj
    with bpy.context.temp_override(**_override("VIEW_3D", obj, [obj])):
        if obj.mode != mode:
            bpy.ops.object.mode_set(mode=mode)
        try:
            return fn()
        finally:
            if obj.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")


# ---------------------------------------------------------------- shape keys
def _keys_info(obj):
    keys = obj.data.shape_keys
    if keys is None:
        return {"object": obj.name, "shape_keys": [], "active": None,
                "note": "no shape keys: mesh tools edit the mesh itself"}
    n = len(obj.data.vertices)
    ref = np.empty(n * 3, np.float32)
    keys.reference_key.data.foreach_get("co", ref)
    out = []
    for kb in keys.key_blocks:
        co = np.empty(n * 3, np.float32)
        kb.data.foreach_get("co", co)
        d = np.linalg.norm((co - ref).reshape(-1, 3), axis=1)
        out.append({"name": kb.name, "value": round(kb.value, 4), "min": kb.slider_min, "max": kb.slider_max,
                    "mute": kb.mute, "vertex_group": kb.vertex_group or None,
                    "relative_to": kb.relative_key.name, "moved_verts": int((d > 1e-6).sum()),
                    "max_offset": round(float(d.max()) if n else 0.0, 5)})
    act = obj.active_shape_key
    return {"object": obj.name, "shape_keys": out, "active": act.name if act else None,
            "editing": (act.name if act and act != keys.reference_key else "Basis (the mesh itself)")}


@command()
def shape_key(action="list", object=None, name=None, from_mix=False, value=None, min=None, max=None,
              vertex_group=None, relative_to=None, mute=None, topology=False):
    """Shape keys. action: list · add (name; creates the Basis first if needed; the new key becomes
    active, so mesh tools sculpt it) · activate (name; 'Basis' to edit the mesh itself again) ·
    set (name; value, min, max, vertex_group, relative_to, mute) · remove (name) · mirror (name: flip
    the key across X; topology=True for asymmetric meshes) · reset (name: back to the Basis shape)."""
    obj = _any_obj(object, "MESH")
    keys = obj.data.shape_keys

    def kb_of(n):
        if keys is None or n not in keys.key_blocks:
            have = [k.name for k in keys.key_blocks] if keys else []
            raise KeyError(f"no shape key '{n}' on {obj.name} (has {have})")
        return keys.key_blocks[n]
    if action == "list":
        return _keys_info(obj)
    if action == "add":
        if keys is None:
            obj.shape_key_add(name="Basis", from_mix=False)
        kb = obj.shape_key_add(name=name or "Key", from_mix=from_mix)
        obj.active_shape_key_index = list(obj.data.shape_keys.key_blocks).index(kb)
        if value is not None:
            kb.value = value
        return _keys_info(obj)
    if not name:
        raise ValueError(f"{action} needs name")
    kb = kb_of(name)
    idx = list(keys.key_blocks).index(kb)
    if action == "activate":
        obj.active_shape_key_index = idx
    elif action == "set":
        if min is not None:
            kb.slider_min = min
        if max is not None:
            kb.slider_max = max
        if value is not None:
            kb.value = value
        if vertex_group is not None:
            if vertex_group and vertex_group not in obj.vertex_groups:
                raise KeyError(f"no vertex group '{vertex_group}' (has {[g.name for g in obj.vertex_groups]})")
            kb.vertex_group = vertex_group
        if relative_to is not None:
            kb.relative_key = kb_of(relative_to)
        if mute is not None:
            kb.mute = mute
    elif action == "remove":
        obj.shape_key_remove(kb)
    elif action == "mirror":
        obj.active_shape_key_index = idx
        _with_mode(obj, "OBJECT", lambda: bpy.ops.object.shape_key_mirror(use_topology=topology))
    elif action == "reset":
        ref = np.empty(len(obj.data.vertices) * 3, np.float32)
        keys.reference_key.data.foreach_get("co", ref)
        kb.data.foreach_set("co", ref)
        obj.data.update()
    else:
        raise ValueError(f"unknown action {action}: list | add | activate | set | remove | mirror | reset")
    return _keys_info(obj)


# ---------------------------------------------------------------- armatures
def _bones_info(arm):
    M = arm.matrix_world
    out = []
    for b in arm.data.bones:
        pb = arm.pose.bones.get(b.name)
        d = {"name": b.name, "head": _r(M @ b.head_local), "tail": _r(M @ b.tail_local),
             "parent": b.parent.name if b.parent else None, "connected": b.use_connect,
             "deform": b.use_deform, "length": round(b.length * max(arm.scale), 4)}
        if pb is not None:
            if pb.rotation_mode == "QUATERNION":
                rot = pb.rotation_quaternion.to_euler()
            elif pb.rotation_mode == "AXIS_ANGLE":
                rot = None
            else:
                rot = pb.rotation_euler
            if rot is not None and any(abs(a) > 1e-6 for a in rot):
                d["pose_rotation_deg"] = _r([math.degrees(a) for a in rot], 2)
            if any(abs(a) > 1e-6 for a in pb.location):
                d["pose_location"] = _r(pb.location)
        out.append(d)
    return {"armature": arm.name, "bones": out}


@command()
def armature_build(name="Armature", bones=None, location=None, remove=None):
    """Create or extend an armature. bones: [{name, head:[x,y,z], tail:[x,y,z] (world space),
    parent, connect (head snaps to the parent's tail), roll_deg, deform (default True)}]; a bone
    that exists is moved/updated. remove: bone names to delete."""
    arm = bpy.data.objects.get(name)
    if arm is None:
        data = bpy.data.armatures.new(name)
        arm = bpy.data.objects.new(name, data)
        bpy.context.scene.collection.objects.link(arm)
        arm.location = location or (0, 0, 0)
        arm.show_in_front = True
        bpy.context.view_layer.update()
    elif arm.type != "ARMATURE":
        raise ValueError(f"'{name}' is a {arm.type}, not an armature")
    inv = arm.matrix_world.inverted()
    specs = list(bones or [])
    names = {s["name"] for s in specs} | {b.name for b in arm.data.bones}
    for s in specs:
        if "name" not in s or "head" not in s or "tail" not in s:
            raise ValueError(f"each bone needs name, head and tail: {s}")
        if s.get("parent") and s["parent"] not in names:
            raise KeyError(f"bone '{s['name']}': no parent bone '{s['parent']}'")

    def edit():
        eb = arm.data.edit_bones
        for n in remove or []:
            if n in eb:
                eb.remove(eb[n])
        for s in specs:
            b = eb.get(s["name"]) or eb.new(s["name"])
            b.head = inv @ Vector(s["head"])
            b.tail = inv @ Vector(s["tail"])
            if (b.tail - b.head).length < 1e-6:
                raise ValueError(f"bone '{s['name']}' has the same head and tail")
            b.roll = math.radians(s.get("roll_deg", 0.0))
            b.use_deform = s.get("deform", True)
        for s in specs:                       # parents after every bone exists
            b = eb[s["name"]]
            if s.get("parent"):
                b.parent = eb[s["parent"]]
                b.use_connect = bool(s.get("connect", False))
            elif "parent" in s:
                b.parent = None
    _with_mode(arm, "EDIT", edit)
    return _bones_info(arm)


@command()
def armature_info(name="Armature"):
    """Bones of an armature in world space (head, tail, parent, deform) and any pose on them."""
    return _bones_info(_any_obj(name, "ARMATURE"))


@command()
def armature_pose(name="Armature", bones=None, frame=None, reset=False):
    """Pose bones: bones={bone: {rotation_deg:[x,y,z] (bone's own axes, XYZ Euler), location,
    scale}}. frame: also keyframe what was set. reset=True clears the whole pose first."""
    arm = _any_obj(name, "ARMATURE")
    if reset:
        for pb in arm.pose.bones:
            pb.location = (0, 0, 0)
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.rotation_euler = (0, 0, 0)
            pb.scale = (1, 1, 1)
    for bn, spec in (bones or {}).items():
        pb = arm.pose.bones.get(bn)
        if pb is None:
            raise KeyError(f"no bone '{bn}' in {arm.name} (has {[b.name for b in arm.pose.bones][:60]})")
        if "rotation_deg" in spec:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = Euler([math.radians(a) for a in spec["rotation_deg"]], "XYZ")
            if frame is not None:
                pb.keyframe_insert("rotation_euler", frame=frame)
        if "location" in spec:
            pb.location = spec["location"]
            if frame is not None:
                pb.keyframe_insert("location", frame=frame)
        if "scale" in spec:
            pb.scale = spec["scale"]
            if frame is not None:
                pb.keyframe_insert("scale", frame=frame)
    bpy.context.view_layer.update()
    return _bones_info(arm)


@command()
def armature_skin(name="Armature", meshes=None, method="auto"):
    """Bind meshes to the armature: method auto (automatic weights from bone heat), envelope
    (from bone envelopes) or empty (empty vertex groups per bone, for painting or weight transfer).
    Adds the Armature modifier and parents each mesh to the armature."""
    arm = _any_obj(name, "ARMATURE")
    if not meshes:
        raise ValueError("meshes: names of the meshes to bind")
    kind = {"auto": "ARMATURE_AUTO", "envelope": "ARMATURE_ENVELOPE", "empty": "ARMATURE_NAME"}.get(method)
    if kind is None:
        raise ValueError("method must be auto, envelope or empty")
    from .api import ops_call
    objs = [_any_obj(m, "MESH") for m in meshes]
    ops_call("object.parent_set", {"type": kind}, object=arm.name, selected=[o.name for o in objs])
    deform = {b.name for b in arm.data.bones if b.use_deform}
    out = []
    for o in objs:
        groups = [g for g in o.vertex_groups if g.name in deform]
        n = len(o.data.vertices)
        weighted = np.zeros(n, bool)
        for v in o.data.vertices:
            weighted[v.index] = any(g.weight > 1e-4 and o.vertex_groups[g.group].name in deform for g in v.groups)
        out.append({"mesh": o.name, "bone_groups": len(groups), "unweighted_verts": int((~weighted).sum()),
                    "modifier": next((m.name for m in o.modifiers if m.type == "ARMATURE"), None)})
    if method == "auto" and any(r["unweighted_verts"] for r in out):
        out.append({"hint": "unweighted vertices: bone heat failed there (often non-manifold or "
                            "overlapping parts). Check with mesh_report, or bind those parts separately"})
    return {"armature": arm.name, "skinned": out}


# ---------------------------------------------------------------- animation
def _anim_ids(obj):
    """The IDs whose animation belongs to this object: itself, and its shape keys."""
    ids = [obj]
    if obj.type == "MESH" and obj.data.shape_keys is not None:
        ids.append(obj.data.shape_keys)
    return ids


def _fcurves(idb):
    ad = idb.animation_data
    if ad is None or ad.action is None:
        return []
    act = ad.action
    if hasattr(act, "layers") and getattr(ad, "action_slot", None) is not None:
        from bpy_extras import anim_utils
        cb = anim_utils.action_get_channelbag_for_slot(act, ad.action_slot)
        return list(cb.fcurves) if cb is not None else []
    return list(getattr(act, "fcurves", []))


INTERP = ("CONSTANT", "LINEAR", "BEZIER", "SINE", "QUAD", "CUBIC", "QUART", "QUINT", "EXPO", "CIRC",
          "BACK", "BOUNCE", "ELASTIC")


@command()
def animate_key(object=None, frame=None, location=None, rotation_deg=None, scale=None, bone=None,
                shape_key=None, value=None, interpolation=None):
    """Set and keyframe at `frame`: the object's (or bone=: a pose bone's) location / rotation_deg
    (XYZ Euler) / scale, or shape_key=name with value. interpolation for the new keys:
    CONSTANT | LINEAR | BEZIER | SINE | QUAD | CUBIC | EXPO | BACK | BOUNCE | ELASTIC ..."""
    obj = _any_obj(object)
    sc = bpy.context.scene
    frame = sc.frame_current if frame is None else frame
    keyed = []
    if shape_key is not None:
        keys = obj.data.shape_keys if obj.type == "MESH" else None
        if keys is None or shape_key not in keys.key_blocks:
            raise KeyError(f"no shape key '{shape_key}' on {obj.name}")
        kb = keys.key_blocks[shape_key]
        if value is not None:
            kb.value = value
        kb.keyframe_insert("value", frame=frame)
        keyed.append(f'key_blocks["{shape_key}"].value')
    else:
        target = obj
        if bone is not None:
            if obj.type != "ARMATURE" or bone not in obj.pose.bones:
                raise KeyError(f"no pose bone '{bone}' on {obj.name}")
            target = obj.pose.bones[bone]
        if location is not None:
            target.location = location
            target.keyframe_insert("location", frame=frame)
            keyed.append("location")
        if rotation_deg is not None:
            target.rotation_mode = "XYZ"
            target.rotation_euler = Euler([math.radians(a) for a in rotation_deg], "XYZ")
            target.keyframe_insert("rotation_euler", frame=frame)
            keyed.append("rotation_euler")
        if scale is not None:
            target.scale = scale
            target.keyframe_insert("scale", frame=frame)
            keyed.append("scale")
        if not keyed:
            raise ValueError("nothing to key: give location, rotation_deg, scale, or shape_key + value")
    if interpolation:
        animate_interpolation(object=obj.name, interpolation=interpolation, frames=[frame, frame])
    return {"object": obj.name, "bone": bone, "frame": frame, "keyed": keyed}


@command()
def animate_list(object=None, limit=40):
    """Every animated channel of the object (and of its shape keys): path, index, keys as
    [frame, value, interpolation], plus the scene frame range."""
    obj = _any_obj(object)
    out = []
    for idb in _anim_ids(obj):
        for fc in _fcurves(idb):
            kps = fc.keyframe_points
            out.append({"owner": idb.name, "path": fc.data_path, "index": fc.array_index,
                        "keys": [[round(k.co[0], 2), round(k.co[1], 4), k.interpolation] for k in kps[:limit]],
                        "count": len(kps)})
    sc = bpy.context.scene
    return {"object": obj.name, "channels": out, "frame_range": [sc.frame_start, sc.frame_end],
            "fps": sc.render.fps, "frame": sc.frame_current}


@command()
def animate_interpolation(object=None, interpolation="BEZIER", easing=None, frames=None, path=None):
    """Set interpolation (CONSTANT | LINEAR | BEZIER | SINE | ... | ELASTIC) and optional easing
    (AUTO | EASE_IN | EASE_OUT | EASE_IN_OUT) on the object's keys; frames=[first, last] limits
    them, path limits to channels whose path contains this text (e.g. 'rotation', a bone name)."""
    obj = _any_obj(object)
    interpolation = interpolation.upper()
    if interpolation not in INTERP:
        raise ValueError(f"interpolation must be one of {INTERP}")
    n = 0
    for idb in _anim_ids(obj):
        for fc in _fcurves(idb):
            if path and path not in fc.data_path:
                continue
            for k in fc.keyframe_points:
                if frames and not (frames[0] - 1e-3 <= k.co[0] <= frames[1] + 1e-3):
                    continue
                k.interpolation = interpolation
                if easing:
                    k.easing = easing.upper()
                n += 1
            fc.update()
    return {"object": obj.name, "keys_changed": n, "interpolation": interpolation}


@command()
def animate_clear(object=None, path=None):
    """Delete the object's keys (and its shape keys'); path limits to channels containing that text."""
    obj = _any_obj(object)
    removed = 0
    for idb in _anim_ids(obj):
        ad = idb.animation_data
        for fc in _fcurves(idb):
            if path and path not in fc.data_path:
                continue
            removed += len(fc.keyframe_points)
            fc.keyframe_points.clear()
            fc.update()
        if not path and ad is not None:
            ad.action = None
    return {"object": obj.name, "keys_removed": removed}


@command()
def animate_range(start=None, end=None, fps=None, frame=None):
    """Scene frame range, frame rate, and the current frame (frame= moves the playhead and
    evaluates the scene there)."""
    sc = bpy.context.scene
    if start is not None:
        sc.frame_start = start
    if end is not None:
        sc.frame_end = end
    if fps is not None:
        sc.render.fps = fps
        sc.render.fps_base = 1.0
    if frame is not None:
        sc.frame_set(frame)
    return {"frame_range": [sc.frame_start, sc.frame_end], "fps": sc.render.fps, "frame": sc.frame_current}


@command()
def animate_render(path, format="mp4", start=None, end=None, camera=None, engine=None, samples=None,
                   resolution_percentage=None):
    """Render the frame range: format mp4 (H.264 video) or png (one image per frame, path is the
    prefix). The scene's output and render settings are put back afterwards."""
    sc = bpy.context.scene
    if camera:
        sc.camera = _any_obj(camera, "CAMERA")
    if sc.camera is None:
        raise ValueError("the scene has no camera: add_object(primitive='camera', target=[...]) first")
    from .vision import restore_render_state, save_render_state
    paths = ["render.engine", "render.filepath", "render.resolution_percentage", "render.use_file_extension",
             "render.image_settings.media_type", "render.image_settings.file_format",
             "render.image_settings.color_mode", "render.ffmpeg.format", "render.ffmpeg.codec",
             "render.ffmpeg.constant_rate_factor", "frame_start", "frame_end", "cycles.samples",
             "eevee.taa_render_samples"]
    st = save_render_state(sc, paths)
    fmt = format.lower()
    if fmt not in ("mp4", "png"):
        raise ValueError("format must be mp4 or png")
    path = path.replace("\\", "/")
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    try:
        if start is not None:
            sc.frame_start = start
        if end is not None:
            sc.frame_end = end
        if engine:
            sc.render.engine = engine
        if samples:
            if sc.render.engine == "CYCLES":
                sc.cycles.samples = samples
            elif hasattr(sc, "eevee"):
                sc.eevee.taa_render_samples = samples
        if resolution_percentage:
            sc.render.resolution_percentage = resolution_percentage
        im = sc.render.image_settings
        if fmt == "mp4":
            if hasattr(im, "media_type"):
                im.media_type = "VIDEO"
            im.file_format = "FFMPEG"
            im.color_mode = "RGB"
            sc.render.ffmpeg.format = "MPEG4"
            sc.render.ffmpeg.codec = "H264"
            sc.render.ffmpeg.constant_rate_factor = "HIGH"
            base = path if path.lower().endswith(".mp4") else path + ".mp4"
            sc.render.filepath = base            # the exact file: no frame-range suffix added
            sc.render.use_file_extension = False
            before = set()
        else:
            if hasattr(im, "media_type"):
                im.media_type = "IMAGE"
            im.file_format = "PNG"
            sc.render.filepath = path
            sc.render.use_file_extension = True
            before = set(glob.glob(path + "*"))
        bpy.ops.render.render(animation=True)
    finally:
        restore_render_state(sc, st)
    if fmt == "mp4":
        files = [base] if os.path.isfile(base) else sorted(glob.glob(base + "*"))
    else:
        files = sorted(set(glob.glob(path + "*")) - before) or sorted(glob.glob(path + "*"))
    return {"files": files[:400], "count": len(files),
            "bytes": sum(os.path.getsize(f) for f in files if os.path.isfile(f)),
            "frames": [start if start is not None else sc.frame_start, end if end is not None else sc.frame_end]}


# ---------------------------------------------------------------- live viewport
VIEWS = {"front": "FRONT", "back": "BACK", "left": "LEFT", "right": "RIGHT", "top": "TOP", "bottom": "BOTTOM"}


@command()
def viewport_capture(shading=None, view=None, frame_object=None, max_size=1600):
    """Screenshot of the user's own 3D View (needs a Blender window). Optionally first set its
    shading (WIREFRAME | SOLID | MATERIAL | RENDERED), view (front | back | left | right | top |
    bottom | camera) and frame_object (zoom to that object). These change what the user sees."""
    wm = bpy.context.window_manager
    best = None
    for win in getattr(wm, "windows", []):
        for area in win.screen.areas:
            if area.type == "VIEW_3D" and (best is None or area.width * area.height > best[1].width * best[1].height):
                best = (win, area)
    if best is None:
        raise RuntimeError("no 3D View to capture: this Blender has no window (headless). Use look or render_image")
    win, area = best
    region = next(r for r in area.regions if r.type == "WINDOW")
    space = area.spaces.active
    ctx = dict(window=win, screen=win.screen, area=area, region=region)
    changed = []
    if shading:
        space.shading.type = shading.upper()
        changed.append(f"shading={shading.upper()}")
    with bpy.context.temp_override(**ctx):
        if frame_object:
            o = _any_obj(frame_object)
            for x in bpy.context.view_layer.objects:
                x.select_set(x == o)
            bpy.context.view_layer.objects.active = o
            bpy.ops.view3d.view_selected()
            changed.append(f"framed {o.name}")
        if view:
            v = view.lower()
            if v == "camera":
                bpy.ops.view3d.view_camera()
            elif v in VIEWS:
                bpy.ops.view3d.view_axis(type=VIEWS[v])
            else:
                raise ValueError(f"view must be one of {list(VIEWS) + ['camera']}")
            changed.append(f"view={v}")
        if changed:   # redraw so the change is in the picture; DRAW_WIN_SWAP would leave a 1x1 capture
            bpy.ops.wm.redraw_timer(type="DRAW", iterations=1)
        path = os.path.join(tempfile.gettempdir(), f"bh_viewport_{os.getpid()}.png")
        bpy.ops.screen.screenshot_area(filepath=path)
    try:
        with open(path, "rb") as f:
            data = f.read()
        w, h = struct.unpack(">II", data[16:24])      # PNG IHDR width, height
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return {"png_b64": base64.b64encode(data).decode(), "size": [w, h], "max_size": max_size,
            "shading": space.shading.type, "changed": changed,
            "view": "camera" if space.region_3d.view_perspective == "CAMERA" else space.region_3d.view_perspective.lower()}
