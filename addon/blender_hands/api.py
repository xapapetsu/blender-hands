"""Full-Blender access: discover and drive *any* operator, property, data-block or setting
of the running Blender version, instead of only the hand-written modeling commands.

  blender_info     version, engines, devices, bundled node assets, enabled add-ons
  ops_search       find operators by words (searches id, name and description)
  ops_describe     an operator's parameters (types, defaults, enum choices)
  ops_call         run an operator with the right mode / context override
  rna_get / rna_set / rna_describe   read, write and introspect any property path
  keyframe         insert a keyframe on any animatable property
  render_image     render the active (or a named) camera to an image
  scene_audit      inventory + shading/texture/rig analysis of the open file
"""
import base64
import collections
import os
import tempfile

import bpy

from .ops import command

ASSET_DIR = os.path.join(bpy.utils.resource_path("LOCAL"), "datafiles", "assets", "nodes")
NODE_LIBS = {
    "hair": "procedural_hair_node_assets.blend",
    "dynamics": "geometry_nodes_dynamics_assets.blend",
    "geometry": "geometry_nodes_essentials.blend",
    "shading": "shading_nodes_essentials.blend",
    "compositing": "compositing_nodes_essentials.blend",
}


# ---------------------------------------------------------------- value conversion
def _to_json(v, depth=0):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, bpy.types.ID):
        return {"id": v.name, "type": type(v).__name__}
    if hasattr(v, "to_list"):
        return v.to_list()
    if hasattr(v, "__len__") and not isinstance(v, bpy.types.bpy_struct) and len(v) <= 64:
        try:
            return [_to_json(x, depth + 1) for x in v]
        except TypeError:
            pass
    if isinstance(v, bpy.types.bpy_prop_collection):
        return {"collection": [getattr(x, "name", str(i)) for i, x in enumerate(v)][:200], "len": len(v)}
    if isinstance(v, bpy.types.bpy_struct):
        if depth >= 1:
            return _brief(v)
        out = {}
        for p in v.bl_rna.properties:
            if p.identifier == "rna_type":
                continue
            try:
                x = getattr(v, p.identifier)
                if isinstance(x, str) and x and _secret(p.identifier):
                    out[p.identifier] = "(hidden)"
                    continue
                out[p.identifier] = _to_json(x, depth + 1)
            except Exception:  # noqa: BLE001
                pass
        return out
    return str(v)


def _secret(name):
    """Settings that hold credentials (asset library auth tokens, passwords) are never echoed."""
    n = name.lower()
    return any(k in n for k in ("token", "password", "secret", "api_key"))


def _brief(v):
    """A nested struct in a reply: its type and its plain settings (name, path, numbers, flags,
    enum values, short vectors, ID names), not the whole tree."""
    out = {"type": type(v).__name__}
    for p in v.bl_rna.properties:
        if p.identifier == "rna_type" or len(out) > 16:
            continue
        try:
            x = getattr(v, p.identifier)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(x, str) and x and _secret(p.identifier):
            out[p.identifier] = "(hidden)"
        elif x is None or isinstance(x, (bool, int, float, str)):
            out[p.identifier] = x
        elif isinstance(x, bpy.types.ID):
            out[p.identifier] = x.name
        elif hasattr(x, "to_list") and len(x) <= 4:
            out[p.identifier] = [round(c, 4) if isinstance(c, float) else c for c in x.to_list()]
    return out


def _ns():
    return {"bpy": bpy, "data": bpy.data, "D": bpy.data, "C": bpy.context, "context": bpy.context,
            "scene": bpy.context.scene, "object": bpy.context.view_layer.objects.active}


def _resolve(path):
    """Evaluate a property path. Shorthands: 'objects["Head"].location' (-> bpy.data),
    'scene.render.engine', 'object.modifiers[0].levels', 'C.preferences...'."""
    p = path.strip()
    first = p.split(".")[0].split("[")[0]
    if first not in _ns():
        p = "bpy.data." + p
    return eval(p, {"__builtins__": {}}, _ns())  # noqa: S307


def _split(path):
    p = path.strip()
    i = max(p.rfind("."), p.rfind("["))
    if p.endswith("]"):
        j = p.rfind("[")
        return p[:j], p[j:]
    return p[:p.rfind(".")], p[p.rfind(".") + 1:]


def _coerce(owner, attr, value):
    if isinstance(value, str) and ":" in value and value.split(":", 1)[0] in dir(bpy.data):
        coll, name = value.split(":", 1)
        return getattr(bpy.data, coll)[name]
    cur = getattr(owner, attr, None)
    if isinstance(value, list):
        return tuple(value)
    if isinstance(cur, float) and isinstance(value, int):
        return float(value)
    return value


# ---------------------------------------------------------------- info / discovery
@command()
def blender_info():
    sc = bpy.context.scene
    engines = [e.identifier for e in sc.render.bl_rna.properties["engine"].enum_items]
    engines += [e for e in ("CYCLES", "BLENDER_WORKBENCH") if e not in engines]
    assets = {}
    for k, f in NODE_LIBS.items():
        path = os.path.join(ASSET_DIR, f)
        if os.path.exists(path):
            with bpy.data.libraries.load(path, assets_only=True) as (src, _dst):
                assets[k] = sorted(src.node_groups)
    devices = []
    try:
        cprefs = bpy.context.preferences.addons["cycles"].preferences
        cprefs.refresh_devices()
        devices = [(d.name, d.type) for d in cprefs.devices]
    except Exception:  # noqa: BLE001
        pass
    return {"version": bpy.app.version_string, "build_hash": bpy.app.build_hash.decode() if isinstance(bpy.app.build_hash, bytes) else bpy.app.build_hash,
            "background": bpy.app.background, "engines": engines, "cycles_devices": devices,
            "node_assets": assets, "addons": sorted(bpy.context.preferences.addons.keys()),
            "file": bpy.data.filepath, "api_note": "use ops_search / rna_describe to discover anything else"}


@command()
def ops_search(query, limit=30):
    words = [w.lower() for w in query.split()]
    hits = []
    for mod in dir(bpy.ops):
        if mod.startswith("_"):
            continue
        sub = getattr(bpy.ops, mod)
        for name in dir(sub):
            if name.startswith("_"):
                continue
            idn = f"{mod}.{name}"
            try:
                rna = getattr(sub, name).get_rna_type()
                text = f"{idn} {rna.name} {rna.description}".lower()
            except Exception:  # noqa: BLE001
                text, rna = idn, None
            score = sum(w in text for w in words)
            if score == len(words):
                hits.append({"op": idn, "name": rna.name if rna else "", "description": (rna.description if rna else "")[:160]})
    return {"query": query, "count": len(hits), "ops": hits[:limit]}


def _op(idname):
    mod, name = idname.split(".", 1)
    return getattr(getattr(bpy.ops, mod), name)


@command()
def ops_describe(op):
    rna = _op(op).get_rna_type()
    props = []
    for p in rna.properties:
        if p.identifier == "rna_type":
            continue
        d = {"name": p.identifier, "type": p.type, "description": p.description[:120]}
        if p.type == "ENUM":
            d["choices"] = [e.identifier for e in p.enum_items]
            d["default"] = p.default if not p.is_enum_flag else list(p.default_flag)
        elif getattr(p, "is_array", False) and p.array_length:
            d["default"] = list(p.default_array)
        elif hasattr(p, "default"):
            d["default"] = p.default
        props.append(d)
    return {"op": op, "name": rna.name, "description": rna.description, "properties": props}


def _override(area_type="VIEW_3D", obj=None, selected=None):
    ctx = {}
    wm = bpy.context.window_manager
    for win in getattr(wm, "windows", []):
        for area in win.screen.areas:
            if area.type == area_type:
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                ctx.update(window=win, screen=win.screen, area=area, region=region)
                break
        if ctx:
            break
    if obj is not None:
        sel = list(selected) if selected else [obj]
        ctx.update(object=obj, active_object=obj, selected_objects=sel,
                   selected_editable_objects=[o for o in sel if not o.library])
    return ctx


@command(mutates=False)
def ops_call(op, props=None, mode=None, object=None, area_type="VIEW_3D", select_all_in_edit=False,
             selected=None):
    """Run any bpy.ops operator. mode: OBJECT / EDIT / SCULPT / WEIGHT_PAINT / TEXTURE_PAINT /
    SCULPT_CURVES ... (entered on `object` first). In a GUI session the call is overridden into a
    3D View (or `area_type`) so view-dependent operators work; headless, they may report poll
    failure, in which case use the bmesh-based commands.

    selected: other objects to select alongside `object`, which stays the active one, for
    operators that act from the selection onto the active object (parent_set, make_links_data,
    bake selected-to-active, data_transfer, join, armature auto weights...)."""
    def find(name):
        o = bpy.data.objects.get(name)
        if o is None:
            raise KeyError(f"no object '{name}' (objects: {sorted(x.name for x in bpy.data.objects)[:40]})")
        return o
    obj = find(object) if object else bpy.context.view_layer.objects.active
    others = [find(n) for n in (selected or []) if n != (obj.name if obj else None)]
    if others and obj is None:
        raise ValueError("selected= needs an active object: pass object=")
    sel = [obj] + others if obj is not None else []
    before = {o.as_pointer(): o.name for o in bpy.data.objects}
    if obj is not None:
        for o in bpy.context.view_layer.objects:
            o.select_set(o in sel)
        bpy.context.view_layer.objects.active = obj
    with bpy.context.temp_override(**_override(area_type, obj, sel)):
        if mode and obj is not None and obj.mode != mode:
            bpy.ops.object.mode_set(mode=mode)
            if mode == "EDIT" and select_all_in_edit:
                bpy.ops.mesh.select_all(action="SELECT")
        fn = _op(op)
        if not fn.poll():
            return {"op": op, "result": "POLL_FAILED",
                    "hint": "wrong mode/context; try mode=..., a GUI session, or a bmesh command"}
        res = fn(**(props or {}))
        if mode and mode != "OBJECT" and obj is not None:
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except RuntimeError:
                pass
    out = {"op": op, "result": sorted(res)}
    # report what the operator made or deleted: Blender picks the names (a new curve is
    # "BézierCurve", a new area light "Area"), so the next call can't guess them
    after = {o.as_pointer(): o for o in bpy.data.objects}
    new = [o for p, o in after.items() if p not in before]
    if new:
        out["created"] = [{"name": o.name, "type": o.type} for o in new]
    gone = [n for p, n in before.items() if p not in after]
    if gone:
        out["removed"] = gone
    act = bpy.context.view_layer.objects.active
    out["active"] = act.name if act else None
    return out


def _read(path):
    v = _resolve(path)
    if isinstance(v, str) and v and _secret(path.rsplit(".", 1)[-1]):
        return "(hidden)"
    return _to_json(v)


@command()
def rna_get(path):
    return {"path": path, "value": _read(path)}


@command(mutates=False)
def rna_set(path, value):
    owner_path, attr = _split(path)
    owner = _resolve(owner_path)
    if attr.startswith("["):
        key = eval(attr[1:-1], {"__builtins__": {}})  # noqa: S307
        owner[key] = value
    else:
        setattr(owner, attr, _coerce(owner, attr, value))
    return {"path": path, "value": _read(path)}


@command()
def rna_describe(path, functions=True):
    obj = _resolve(path)
    rna = obj.bl_rna if hasattr(obj, "bl_rna") else None
    if rna is None:
        return {"path": path, "value": _to_json(obj)}
    props = []
    for p in rna.properties:
        if p.identifier == "rna_type":
            continue
        d = {"name": p.identifier, "type": p.type, "readonly": p.is_readonly, "description": p.description[:100]}
        if p.type == "ENUM":
            d["choices"] = [e.identifier for e in p.enum_items][:60]
        if p.type == "POINTER":
            d["points_to"] = p.fixed_type.identifier
        if p.type == "COLLECTION":
            d["of"] = p.fixed_type.identifier
        try:
            v = getattr(obj, p.identifier)
            if p.type in ("BOOLEAN", "INT", "FLOAT", "STRING", "ENUM"):
                d["value"] = _to_json(v, 1)
        except Exception:  # noqa: BLE001
            pass
        props.append(d)
    out = {"path": path, "type": rna.identifier, "properties": props}
    if functions:
        out["functions"] = [{"name": f.identifier, "params": [q.identifier for q in f.parameters]}
                            for f in rna.functions][:80]
    return out


@command(mutates=False)
def keyframe(path, frame, value=None):
    owner_path, attr = _split(path)
    owner = _resolve(owner_path)
    if value is not None:
        setattr(owner, attr, _coerce(owner, attr, value))
    owner.keyframe_insert(data_path=attr, frame=frame)
    return {"path": path, "frame": frame}


@command()
def render_image(camera=None, path=None, engine=None, samples=None, width=None, height=None):
    sc = bpy.context.scene
    if camera:
        sc.camera = bpy.data.objects[camera]
    if engine:
        sc.render.engine = engine
    if samples and sc.render.engine == "CYCLES":
        sc.cycles.samples = samples
    if width:
        sc.render.resolution_x = width
    if height:
        sc.render.resolution_y = height
    path = path or os.path.join(tempfile.gettempdir(), "blender_hands", "render.png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # The reply is a PNG, so render one whatever the scene saves (EXR, JPEG...), then put the
    # scene's own output path and format back.
    im = sc.render.image_settings
    saved = (sc.render.filepath, im.file_format, im.color_mode, im.color_depth)
    sc.render.filepath = path
    im.file_format = "PNG"
    try:
        bpy.ops.render.render(write_still=True)
    finally:
        sc.render.filepath = saved[0]
        for attr, v in zip(("file_format", "color_mode", "color_depth"), saved[1:]):
            try:
                setattr(im, attr, v)
            except (TypeError, ValueError):
                pass
    with open(path, "rb") as fh:
        return {"path": path, "png_b64": base64.b64encode(fh.read()).decode()}


# ---------------------------------------------------------------- study any file
@command()
def scene_audit(object_limit=80):
    """What a senior artist would look at first: objects/topology/modifiers/shape keys,
    rigs, materials (node kinds, textures + whether they're present), render setup."""
    D = bpy.data
    sc = bpy.context.scene
    objs = []
    for o in D.objects:
        r = {"name": o.name, "type": o.type, "parent": o.parent.name if o.parent else None}
        if o.type == "MESH":
            m = o.data
            sides = collections.Counter(len(p.vertices) for p in m.polygons)
            r.update(verts=len(m.vertices), quads=sides.get(4, 0), tris=sides.get(3, 0),
                     ngons=sum(v for k, v in sides.items() if k > 4), uvs=[u.name for u in m.uv_layers],
                     shape_keys=len(m.shape_keys.key_blocks) if m.shape_keys else 0,
                     materials=[s.material.name for s in o.material_slots if s.material])
        if o.type == "CURVES":
            r.update(curves=len(o.data.curves), points=len(o.data.points))
        if o.type == "ARMATURE":
            r.update(bones=len(o.data.bones))
        if o.modifiers:
            r["modifiers"] = [f"{m.name}:{m.type}" for m in o.modifiers]
        objs.append(r)
    objs.sort(key=lambda r: -(r.get("verts", 0) + r.get("points", 0) + r.get("bones", 0) * 100))
    mats = []
    for m in D.materials:
        if not m.node_tree:
            continue
        kinds = collections.Counter(n.bl_idname.replace("ShaderNode", "") for n in m.node_tree.nodes)
        texs = [{"image": n.image.name, "size": list(n.image.size), "colorspace": n.image.colorspace_settings.name,
                 "found": bool(n.image.has_data or n.image.packed_file or os.path.exists(bpy.path.abspath(n.image.filepath)))}
                for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeTexImage" and n.image]
        groups = [n.node_tree.name for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeGroup" and n.node_tree]
        mats.append({"name": m.name, "users": m.users, "nodes": dict(kinds), "groups": groups, "textures": texs})
    missing = sorted({i.filepath for i in D.images if i.source == "FILE" and not i.packed_file
                      and not os.path.exists(bpy.path.abspath(i.filepath))})
    render = {"engine": sc.render.engine, "resolution": [sc.render.resolution_x, sc.render.resolution_y],
              "view_transform": sc.view_settings.view_transform, "look": sc.view_settings.look}
    if sc.render.engine == "CYCLES":
        render.update(samples=sc.cycles.samples, denoise=sc.cycles.use_denoising)
    return {"file": D.filepath, "saved_with": list(D.version), "counts": {k: len(getattr(D, k)) for k in
            ("objects", "meshes", "materials", "images", "node_groups", "armatures", "actions", "hair_curves", "lights", "cameras")},
            "objects": objs[:object_limit], "materials": mats, "missing_textures": missing[:200],
            "missing_texture_count": len(missing), "render": render,
            "lights": [(o.name, o.data.type, o.data.energy) for o in D.objects if o.type == "LIGHT"],
            "embedded_scripts": [t.name for t in D.texts]}
