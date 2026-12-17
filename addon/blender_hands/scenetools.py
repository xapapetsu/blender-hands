"""Scene-level tools the mesh undo can't cover, plus data the operators can't reach from a script.

snapshots    save the whole scene to a temporary .blend and go back to it later (objects deleted,
             imports, materials, transforms... everything, unlike the mesh-only undo).
attributes   vertex colours and other attributes, set on the selected elements.
drivers      add / list / remove drivers (the operator needs a UI button under the mouse).
collections  list, create, move / link objects, hide, exclude, instance, remove.
images       list, load, create, save (any format), pack, reload.
"""
import os
import tempfile
import time

import bpy
import numpy as np

from .ops import _push_undo, _r, command, forget_history, scene_info

_SNAPSHOTS = {}       # name -> {"path", "file", "time"}; survives file loads (module state)


def _snap_dir():
    d = os.path.join(tempfile.gettempdir(), "blender_hands_snapshots", str(os.getpid()))
    os.makedirs(d, exist_ok=True)
    return d


def _user_file():
    """The user's own .blend, or "" for an unsaved scene (a snapshot copy left open by revert counts as unsaved)."""
    f = bpy.data.filepath
    if f and os.path.normcase(os.path.dirname(os.path.abspath(f))) == os.path.normcase(os.path.abspath(_snap_dir())):
        return ""
    return f


@command()
def snapshot(name):
    """Save the whole scene (every object, material, setting) under `name` to go back to with
    revert. Unlike checkpoint/undo it also covers deleted objects, imports, materials, transforms."""
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)[:60] or "snap"
    path = os.path.join(_snap_dir(), f"{safe}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, compress=False)
    _SNAPSHOTS[name] = {"path": path, "file": _user_file(), "time": time.strftime("%H:%M:%S")}
    return {"snapshot": name, "objects": len(bpy.data.objects), "snapshots": snapshots()["snapshots"]}


@command()
def snapshots():
    """The scene snapshots taken this session."""
    return {"snapshots": [{"name": n, "taken": s["time"], "from_file": s["file"] or None}
                          for n, s in _SNAPSHOTS.items() if os.path.isfile(s["path"])]}


@command()
def revert(name):
    """Go back to a snapshot: the scene is replaced by the state saved under `name` (changes since
    are lost; mesh checkpoints and undo steps are cleared). A snapshot of an unsaved scene comes back
    unsaved (untitled), so Ctrl+S asks where to save; one of a saved file leaves the snapshot copy open,
    and save(path=...) writes it back to that file."""
    s = _SNAPSHOTS.get(name)
    if s is None or not os.path.isfile(s["path"]):
        raise KeyError(f"no snapshot '{name}' (have {list(_SNAPSHOTS)})")
    if s["file"]:
        bpy.ops.wm.open_mainfile(filepath=s["path"])
    else:  # load it as an untitled scene: saving must not land in the temporary snapshot folder
        bpy.ops.wm.read_homefile(filepath=s["path"], load_ui=True)
    forget_history()
    out = {"reverted_to": name, **scene_info()}
    if s["file"]:
        out["note"] = (f"Blender now has the snapshot copy open, not {s['file']}: "
                       f"save(path={s['file']!r}) to write this state back to it")
    return out


# ---------------------------------------------------------------- attributes / vertex colours
ATTR_TYPES = ("FLOAT", "INT", "BOOLEAN", "FLOAT_VECTOR", "FLOAT_COLOR", "BYTE_COLOR", "FLOAT2")
DOMAINS = ("POINT", "EDGE", "FACE", "CORNER")


def _mesh_obj(name):
    obj = bpy.data.objects.get(name) if name else bpy.context.view_layer.objects.active
    if obj is None or obj.type != "MESH":
        raise ValueError(f"no mesh '{name}'" if name else "no active mesh: pass object=")
    return obj


def _selection(me, domain):
    if domain == "POINT":
        s = np.zeros(len(me.vertices), bool)
        me.vertices.foreach_get("select", s)
    elif domain == "EDGE":
        s = np.zeros(len(me.edges), bool)
        me.edges.foreach_get("select", s)
    else:
        f = np.zeros(len(me.polygons), bool)
        me.polygons.foreach_get("select", f)
        if domain == "FACE":
            s = f
        else:
            start = np.zeros(len(me.polygons), np.int64)
            tot = np.zeros(len(me.polygons), np.int64)
            me.polygons.foreach_get("loop_start", start)
            me.polygons.foreach_get("loop_total", tot)
            s = np.repeat(f, tot)
    return s


def _attr_info(me):
    out = []
    for a in me.attributes:
        if a.name.startswith(".") or a.name in ("position",) or a.is_internal:
            continue
        d = {"name": a.name, "type": a.data_type, "domain": a.domain}
        if a.data_type in ("FLOAT_COLOR", "BYTE_COLOR"):
            d["color"] = True
        out.append(d)
    ac = me.color_attributes.active_color
    return {"attributes": out, "active_color": ac.name if ac else None,
            "render_color": me.color_attributes[me.color_attributes.render_color_index].name
            if len(me.color_attributes) and me.color_attributes.render_color_index >= 0 else None}


def _fill(a, value):
    width = {"FLOAT_VECTOR": 3, "FLOAT2": 2, "FLOAT_COLOR": 4, "BYTE_COLOR": 4}.get(a.data_type, 1)
    key = {"FLOAT_VECTOR": "vector", "FLOAT2": "vector", "FLOAT_COLOR": "color", "BYTE_COLOR": "color"}.get(a.data_type, "value")
    v = list(np.atleast_1d(np.asarray(value, float)))
    if width == 4 and len(v) == 3:
        v.append(1.0)
    if len(v) != width:
        raise ValueError(f"{a.data_type} needs {width} value(s), got {len(v)}")
    dt = {"INT": np.int32, "BOOLEAN": bool}.get(a.data_type, np.float32)
    a.data.foreach_set(key, np.tile(np.asarray(v, dt), len(a.data)))


@command()
def attribute(action="list", object=None, name=None, type="FLOAT_COLOR", domain="CORNER", value=None,
              selected_only=True):
    """Mesh attributes and vertex colours. action: list · add (name, type FLOAT | INT | BOOLEAN |
    FLOAT_VECTOR | FLOAT_COLOR | BYTE_COLOR | FLOAT2, domain POINT | EDGE | FACE | CORNER, value =
    fill) · set (name, value on the selected elements; selected_only=False = all) · remove (name) ·
    active (name: the colour attribute that is shown and rendered)."""
    obj = _mesh_obj(object)
    me = obj.data
    if action == "list":
        return {"object": obj.name, **_attr_info(me)}
    if not name:
        raise ValueError(f"{action} needs name")
    if action == "add":
        type, domain = type.upper(), domain.upper()
        if type not in ATTR_TYPES or domain not in DOMAINS:
            raise ValueError(f"type must be one of {ATTR_TYPES}, domain one of {DOMAINS}")
        if name in me.attributes:
            raise ValueError(f"'{name}' exists ({me.attributes[name].data_type} on {me.attributes[name].domain})")
        _push_undo(obj.name)
        if type in ("FLOAT_COLOR", "BYTE_COLOR"):
            a = me.color_attributes.new(name, type, domain)
            me.color_attributes.active_color = a
            if me.color_attributes.render_color_index < 0:
                me.color_attributes.render_color_index = list(me.color_attributes).index(a)
        else:
            me.attributes.new(name, type, domain)
        if value is not None:
            _fill(me.attributes[name], value)
        return {"object": obj.name, **_attr_info(me)}
    a = me.attributes.get(name)
    if a is None:
        raise KeyError(f"no attribute '{name}' on {obj.name} (has {[x['name'] for x in _attr_info(me)['attributes']]})")
    if action == "remove":
        _push_undo(obj.name)
        me.attributes.remove(a)
        return {"object": obj.name, **_attr_info(me)}
    if action == "active":
        if a.data_type not in ("FLOAT_COLOR", "BYTE_COLOR"):
            raise ValueError(f"'{name}' is not a colour attribute")
        ca = me.color_attributes[name]
        me.color_attributes.active_color = ca
        me.color_attributes.render_color_index = list(me.color_attributes).index(ca)
        return {"object": obj.name, **_attr_info(me)}
    if action != "set":
        raise ValueError(f"unknown action {action}: list | add | set | remove | active")
    if value is None:
        raise ValueError("set needs value")
    n = len(a.data)
    key, width = {"FLOAT": ("value", 1), "INT": ("value", 1), "BOOLEAN": ("value", 1),
                  "FLOAT_VECTOR": ("vector", 3), "FLOAT2": ("vector", 2),
                  "FLOAT_COLOR": ("color", 4), "BYTE_COLOR": ("color", 4)}[a.data_type]
    v = np.atleast_1d(np.asarray(value, float))
    if width == 4 and v.size == 3:
        v = np.r_[v, 1.0]
    if v.size != width:
        raise ValueError(f"{a.data_type} needs {width} value(s), got {v.size}")
    dt = {"INT": np.int32, "BOOLEAN": bool}.get(a.data_type, np.float32)
    cur = np.empty(n * width, dt)
    a.data.foreach_get(key, cur)
    cur = cur.reshape(n, width) if width > 1 else cur.reshape(n, 1)
    mask = _selection(me, a.domain) if selected_only else np.ones(n, bool)
    if selected_only and not mask.any():
        raise ValueError(f"nothing selected on the {a.domain} domain: select elements first, or selected_only=False")
    _push_undo(obj.name)
    cur[mask] = v.astype(dt)
    a.data.foreach_set(key, cur.ravel())
    me.update()
    return {"object": obj.name, "attribute": name, "domain": a.domain, "set": int(mask.sum()), "of": n}


# ---------------------------------------------------------------- drivers
def _owner(path):
    from .api import _resolve, _split
    owner_path, attr = _split(path)
    owner = _resolve(owner_path)
    if attr.startswith("["):
        raise ValueError("drive a named property: the path must end in .property")
    return owner, attr


def _driver_info(fc):
    d = fc.driver
    return {"path": fc.data_path, "index": fc.array_index, "expression": d.expression, "type": d.type,
            "valid": d.is_valid, "simple_expression": d.is_simple_expression,
            "variables": [{"name": v.name, "type": v.type,
                           "targets": [{"id": t.id.name if t.id else None, "data_path": t.data_path,
                                        "bone": t.bone_target or None, "transform": t.transform_type,
                                        "space": t.transform_space} for t in v.targets[:len(v.targets)]]}
                          for v in d.variables]}


@command()
def driver(action="list", path=None, expression=None, variables=None, index=-1, object=None):
    """Drivers: make a property follow others through an expression. action:
    add: path = the property to drive (rna path, e.g. 'objects["Face"].data.shape_keys.key_blocks["Smile"].value'
    or 'objects["Box"].location', index for one component), expression ('var * 2', 'max(0, -rot) / 1.2'),
    variables = [{name, type: SINGLE_PROP | TRANSFORMS | ROTATION_DIFF | LOC_DIFF, id: object name,
    data_path (SINGLE_PROP), bone, transform: LOC_X..ROT_Z..SCALE_Z (TRANSFORMS), space: WORLD_SPACE |
    LOCAL_SPACE | TRANSFORM_SPACE}] · list (object=: its drivers and its shape keys') · remove (path, index)."""
    if action == "list":
        obj = bpy.data.objects.get(object) if object else None
        ids = [obj] if obj else [o for o in bpy.data.objects]
        if obj is not None and obj.type == "MESH" and obj.data.shape_keys:
            ids.append(obj.data.shape_keys)
        out = []
        for idb in ids:
            ad = idb.animation_data
            for fc in (ad.drivers if ad else []):
                out.append({"owner": idb.name, **_driver_info(fc)})
        return {"drivers": out}
    if not path:
        raise ValueError(f"{action} needs path")
    owner, attr = _owner(path)
    if action == "remove":
        ok = owner.driver_remove(attr, index)
        return {"removed": bool(ok), "path": path}
    if action != "add":
        raise ValueError(f"unknown action {action}: add | list | remove")
    if not expression:
        raise ValueError("add needs expression (e.g. 'var')")
    made = owner.driver_add(attr, index)
    fcs = made if isinstance(made, list) else [made]
    try:
        _setup_drivers(fcs, expression, variables)
    except Exception:
        owner.driver_remove(attr, index)
        raise
    bpy.context.view_layer.update()
    return _driver_result(fcs, path)


def _setup_drivers(fcs, expression, variables):
    for fc in fcs:
        d = fc.driver
        d.type = "SCRIPTED"
        while d.variables:
            d.variables.remove(d.variables[0])
        for spec in variables or []:
            v = d.variables.new()
            v.name = spec.get("name", "var")
            v.type = spec.get("type", "SINGLE_PROP").upper()
            n_targets = 2 if v.type in ("ROTATION_DIFF", "LOC_DIFF") else 1
            ids = spec.get("ids") or [spec.get("id")] * n_targets
            bones = spec.get("bones") or [spec.get("bone")] * n_targets
            for i in range(n_targets):
                t = v.targets[i]
                tid = ids[i]
                if tid is None:
                    raise ValueError(f"variable {v.name}: id (object name) required")
                if v.type == "SINGLE_PROP":
                    t.id_type = spec.get("id_type", "OBJECT").upper()
                    coll = {"OBJECT": bpy.data.objects, "KEY": bpy.data.shape_keys, "MESH": bpy.data.meshes,
                            "SCENE": bpy.data.scenes, "MATERIAL": bpy.data.materials}[t.id_type]
                    if tid not in coll:
                        raise KeyError(f"variable {v.name}: no {t.id_type.lower()} '{tid}'")
                    t.id = coll[tid]
                    t.data_path = spec.get("data_path", "")
                else:
                    if tid not in bpy.data.objects:
                        raise KeyError(f"variable {v.name}: no object '{tid}'")
                    t.id = bpy.data.objects[tid]
                    if bones[i]:
                        t.bone_target = bones[i]
                    if v.type == "TRANSFORMS":
                        t.transform_type = spec.get("transform", "LOC_X").upper()
                        t.transform_space = spec.get("space", "WORLD_SPACE").upper()
        d.expression = expression
        fc.update()


def _driver_result(fcs, path):
    out = {"drivers": [_driver_info(fc) for fc in fcs], "value_now": None}
    try:
        from .api import _resolve, _to_json
        out["value_now"] = _to_json(_resolve(path))
    except Exception:
        pass
    bad = [x for x in out["drivers"] if not x["valid"]]
    if bad:
        out["warning"] = "driver is invalid: check the variable targets and the expression"
    elif not all(x["simple_expression"] for x in out["drivers"]):
        out["note"] = ("not a simple expression: Blender only evaluates it with Auto Run Python "
                       "Scripts enabled (Preferences > Save & Load)")
    return out


# ---------------------------------------------------------------- collections
def _coll(name):
    if name in (None, "", "Scene Collection", "scene"):
        return bpy.context.scene.collection
    c = bpy.data.collections.get(name)
    if c is None:
        raise KeyError(f"no collection '{name}' (have {[x.name for x in bpy.data.collections]})")
    return c


def _layer_coll(lc, c):
    if lc.collection == c:
        return lc
    for ch in lc.children:
        r = _layer_coll(ch, c)
        if r is not None:
            return r
    return None


def _tree(c, depth=0):
    lc = _layer_coll(bpy.context.view_layer.layer_collection, c)
    d = {"name": c.name if c != bpy.context.scene.collection else "Scene Collection",
         "objects": [o.name for o in c.objects][:200]}
    if c != bpy.context.scene.collection:
        d.update(hide_viewport=c.hide_viewport, hide_render=c.hide_render,
                 excluded=bool(lc.exclude) if lc else None)
    if c.children and depth < 8:
        d["children"] = [_tree(ch, depth + 1) for ch in c.children]
    return d


@command()
def collection(action="list", name=None, objects=None, parent=None, hide_viewport=None, hide_render=None,
               exclude=None, location=None):
    """Collections. action: list (tree with objects and visibility) · new (name, parent) · move
    (objects into `name`, out of every other collection) · link (objects also into `name`) · unlink
    (objects out of `name`) · set (name: hide_viewport, hide_render, exclude from the view layer) ·
    instance (name: an empty that instances the collection at location) · remove (name; its
    objects and children go to the parent)."""
    sc = bpy.context.scene
    if action == "list":
        return _tree(sc.collection)
    if not name:
        raise ValueError(f"{action} needs name")
    if action == "new":
        if name in bpy.data.collections:
            raise ValueError(f"collection '{name}' exists")
        c = bpy.data.collections.new(name)
        _coll(parent).children.link(c)
        return _tree(sc.collection)
    c = _coll(name)
    obs = []
    for n in objects or []:
        o = bpy.data.objects.get(n)
        if o is None:
            raise KeyError(f"no object '{n}'")
        obs.append(o)
    if action in ("move", "link", "unlink") and not obs:
        raise ValueError(f"{action} needs objects")
    if action == "move":
        for o in obs:
            for uc in list(o.users_collection):
                if uc != c:
                    uc.objects.unlink(o)
            if o.name not in c.objects:
                c.objects.link(o)
    elif action == "link":
        for o in obs:
            if o.name not in c.objects:
                c.objects.link(o)
    elif action == "unlink":
        for o in obs:
            if o.name in c.objects:
                if len(o.users_collection) == 1:
                    raise ValueError(f"'{o.name}' is only in '{name}': move it elsewhere instead")
                c.objects.unlink(o)
    elif action == "set":
        if c == sc.collection:
            raise ValueError("the Scene Collection can't be hidden or excluded")
        if hide_viewport is not None:
            c.hide_viewport = hide_viewport
        if hide_render is not None:
            c.hide_render = hide_render
        if exclude is not None:
            _layer_coll(bpy.context.view_layer.layer_collection, c).exclude = exclude
    elif action == "instance":
        e = bpy.data.objects.new(f"{c.name}_instance", None)
        e.instance_type = "COLLECTION"
        e.instance_collection = c
        e.location = location or (0, 0, 0)
        sc.collection.objects.link(e)
        return {"instance": e.name, "collection": c.name, "location": _r(e.location)}
    elif action == "remove":
        if c == sc.collection:
            raise ValueError("the Scene Collection can't be removed")
        parents = [p for p in [sc.collection, *bpy.data.collections] if c.name in p.children]
        dest = parents[0] if parents else sc.collection
        for o in list(c.objects):
            if o.name not in dest.objects:
                dest.objects.link(o)
        for ch in list(c.children):
            if ch.name not in dest.children:
                dest.children.link(ch)
        bpy.data.collections.remove(c)
    else:
        raise ValueError(f"unknown action {action}: list | new | move | link | unlink | set | instance | remove")
    return _tree(sc.collection)


# ---------------------------------------------------------------- images
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".exr": "OPEN_EXR", ".tif": "TIFF", ".tiff": "TIFF",
           ".tga": "TARGA", ".bmp": "BMP", ".webp": "WEBP", ".hdr": "HDR"}


def _img_info(i):
    return {"name": i.name, "size": list(i.size), "source": i.source, "filepath": i.filepath or None,
            "packed": bool(i.packed_file), "dirty": i.is_dirty, "colorspace": i.colorspace_settings.name,
            "float": i.is_float, "users": i.users}


@command()
def image(action="list", name=None, path=None, width=1024, height=1024, color=None, colorspace=None,
          float_buffer=False):
    """Images and textures. action: list · load (path; returns its name) · new (name, width, height,
    color [r,g,b,a], float_buffer) · save (name to path; the format follows the extension: .png .jpg
    .exr .tif .tga .bmp .webp .hdr; without path, to its own file) · pack (name, or all images when
    name is omitted: stored inside the .blend for sharing) · unpack (name: write to files next to the
    .blend) · reload (name, from disk) · set (name: colorspace e.g. 'Non-Color' for data maps) ·
    remove (name)."""
    if action == "list":
        return {"images": [_img_info(i) for i in bpy.data.images if i.type == "IMAGE"]}
    if action == "load":
        if not path or not os.path.isfile(path):
            raise FileNotFoundError(path)
        img = bpy.data.images.load(path, check_existing=True)
        if colorspace:
            img.colorspace_settings.name = colorspace
        return _img_info(img)
    if action == "new":
        img = bpy.data.images.new(name or "Image", width, height, alpha=True, float_buffer=float_buffer)
        if color is not None:
            img.generated_color = (list(color) + [1.0])[:4]
        if colorspace:
            img.colorspace_settings.name = colorspace
        return _img_info(img)
    if action == "pack" and not name:
        done = []
        for i in bpy.data.images:
            if i.type == "IMAGE" and not i.packed_file and (i.has_data or i.filepath):
                i.pack()
                done.append(i.name)
        return {"packed": done}
    img = bpy.data.images.get(name or "")
    if img is None:
        raise KeyError(f"no image '{name}' (have {[i.name for i in bpy.data.images][:60]})")
    if action == "save":
        if path:
            path = path.replace("\\", "/")
            ext = os.path.splitext(path)[1].lower()
            if ext not in FORMATS:
                raise ValueError(f"unsupported extension {ext}: {sorted(FORMATS)}")
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            if img.type == "RENDER_RESULT":
                img.save_render(path)
            else:
                img.filepath_raw = path
                img.file_format = FORMATS[ext]
                img.save()
        else:
            if not img.filepath:
                raise ValueError(f"'{img.name}' has no file yet: give path")
            img.save()
        return _img_info(img)
    if action == "pack":
        img.pack()
    elif action == "unpack":
        img.unpack(method="WRITE_LOCAL")
    elif action == "reload":
        img.reload()
    elif action == "set":
        if colorspace:
            img.colorspace_settings.name = colorspace
    elif action == "remove":
        bpy.data.images.remove(img)
        return {"removed": name}
    else:
        raise ValueError(f"unknown action {action}: list | load | new | save | pack | unpack | reload | set | remove")
    return _img_info(img)
