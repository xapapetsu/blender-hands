"""Hands: modeling commands that mirror what a person does in Edit Mode.

Every command works on the *active object's* mesh selection, the same way a
human selects some faces and then presses E, I, Ctrl+B, Ctrl+R, K ...
All coordinates are WORLD space; all distances are world units.

Commands are plain functions registered with @command; dispatch() runs them.
Mutating commands push an undo snapshot first.
"""
import math
import os

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector
from mathutils.kdtree import KDTree

from . import vision

COMMANDS = {}
_UNDO = []          # [(object_name, mesh_copy)]
_CHECKPOINTS = {}   # name -> {object_name: mesh_copy}
UNDO_LIMIT = 40


def command(mutates=False):
    def wrap(fn):
        COMMANDS[fn.__name__] = (fn, mutates)
        return fn
    return wrap


def dispatch(cmd, params):
    if cmd not in COMMANDS:
        raise ValueError(f"unknown command '{cmd}'. Known: {sorted(COMMANDS)}")
    fn, mutates = COMMANDS[cmd]
    _ensure_object_mode()
    if mutates:
        _push_undo(params.get("object"))
    result = fn(**params)
    return result if result is not None else {}


# ---------------------------------------------------------------- plumbing
def _ensure_object_mode():
    obj = bpy.context.view_layer.objects.active
    if obj is not None and obj.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            pass


def _obj(name=None):
    obj = bpy.data.objects.get(name) if name else bpy.context.view_layer.objects.active
    if obj is None:
        if name:
            raise ValueError(f"no object '{name}' (objects: {sorted(o.name for o in bpy.data.objects)[:40]})")
        raise ValueError("no object (pass object= or make one active with add_object/set_active)")
    if obj.type != "MESH":
        raise ValueError(f"'{obj.name}' is not a mesh")
    return obj


_KEYED = {}   # id(bm) -> (shape key name, basis coords, (verts, edges, faces)) while a key is edited


def _active_key(obj):
    """The shape key the mesh tools should edit: the active one, unless it is the reference
    (Basis) key. None when there are no shape keys or the Basis is active."""
    keys = obj.data.shape_keys if obj.type == "MESH" else None
    if keys is None or obj.active_shape_key_index <= 0:
        return None
    kb = obj.active_shape_key
    return None if kb is None or kb == keys.reference_key else kb


def _bm(obj):
    """BMesh of the object for the mesh tools. With a non-Basis shape key active the vertices sit
    where that key puts them, and _commit writes them back into the key, as Edit Mode does."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    kb = _active_key(obj)
    if kb is not None:
        n = len(bm.verts)
        basis = np.empty(n * 3, np.float32)
        obj.data.vertices.foreach_get("co", basis)
        co = np.empty(n * 3, np.float32)
        kb.data.foreach_get("co", co)
        co = co.reshape(-1, 3)
        for v, c in zip(bm.verts, co):
            v.co = c
        _KEYED[id(bm)] = (kb.name, basis.reshape(-1, 3), (n, len(bm.edges), len(bm.faces)))
    else:
        _KEYED.pop(id(bm), None)
    return bm


def _commit(obj, bm):
    keyed = _KEYED.pop(id(bm), None)
    if keyed is not None:
        name, basis, counts = keyed
        if (len(bm.verts), len(bm.edges), len(bm.faces)) != counts:
            bm.free()
            raise ValueError(f"shape key '{name}' is active: shape keys can only move vertices. Make "
                             "topology changes on the Basis (shape_key action=activate, name='Basis')")
        moved = np.array([v.co[:] for v in bm.verts], np.float32)
        for v, c in zip(bm.verts, basis):        # the Basis keeps its shape
            v.co = c
        bm.normal_update()
        bm.to_mesh(obj.data)
        obj.data.shape_keys.key_blocks[name].data.foreach_set("co", moved.ravel())
        obj.data.update()
        bm.free()
        return
    bm.normal_update()
    bm.to_mesh(obj.data)
    obj.data.update()
    bm.free()


def _push_undo(name=None):
    try:
        obj = _obj(name)
    except ValueError:
        return
    _UNDO.append((obj.name, obj.data.copy()))
    while len(_UNDO) > UNDO_LIMIT:
        _, me = _UNDO.pop(0)
        bpy.data.meshes.remove(me)


def _mw(obj):
    return obj.matrix_world


def _to_local_point(obj, p):
    return _mw(obj).inverted() @ Vector(p)


def _to_local_vec(obj, v):
    return _mw(obj).inverted().to_3x3() @ Vector(v)


def _world_scale(obj):
    s = _mw(obj).to_scale()
    return (abs(s.x) + abs(s.y) + abs(s.z)) / 3


def _sel(bm, elem):
    seq = {"vert": bm.verts, "edge": bm.edges, "face": bm.faces}[elem]
    return [x for x in seq if x.select]


def _apply_selection(bm, elems, elem, mode="set"):
    """Combine `elems` with current selection of type elem, then flush like Blender does."""
    current = set(_sel(bm, elem))
    new = set(elems)
    if mode == "set":
        final = new
    elif mode == "add":
        final = current | new
    elif mode == "subtract":
        final = current - new
    elif mode == "intersect":
        final = current & new
    else:
        raise ValueError("mode must be set/add/subtract/intersect")
    for seq in (bm.verts, bm.edges, bm.faces):
        for x in seq:
            x.select = False
    for x in final:
        x.select_set(True)
    bm.select_mode = {elem.upper() if elem != "vert" else "VERT"}
    bm.select_flush_mode()
    return final


def _summary(obj, bm=None):
    own = bm is None
    if own:
        bm = _bm(obj)
    sv = [v for v in bm.verts if v.select]
    se = [e for e in bm.edges if e.select]
    sf = [f for f in bm.faces if f.select]
    out = {"object": obj.name, "selected": {"verts": len(sv), "edges": len(se), "faces": len(sf)},
           "totals": {"verts": len(bm.verts), "edges": len(bm.edges), "faces": len(bm.faces)}}
    if sv:
        mw = _mw(obj)
        pts = [mw @ v.co for v in sv]
        lo = [min(p[i] for p in pts) for i in range(3)]
        hi = [max(p[i] for p in pts) for i in range(3)]
        c = sum(pts, Vector()) / len(pts)
        out["selection_center"] = _r(c)
        out["selection_bounds"] = {"min": _r(lo), "max": _r(hi)}
    if sf:
        n = sum((_mw(obj).to_3x3() @ f.normal for f in sf), Vector())
        if n.length > 1e-9:
            out["selection_avg_normal"] = _r(n.normalized())
    if own:
        bm.free()
    return out


def _r(v, nd=4):
    return [round(float(x), nd) for x in v]


# ---------------------------------------------------------------- scene / objects
@command()
def scene_info():
    objs = []
    for o in bpy.context.scene.objects:
        if o.name.startswith(vision.OVERLAY_PREFIX) or o.name == vision.CAM_NAME:
            continue
        d = {"name": o.name, "type": o.type, "location": _r(o.location),
             "rotation_deg": _r([math.degrees(a) for a in o.rotation_euler], 2),
             "scale": _r(o.scale), "dimensions": _r(o.dimensions)}
        if o.type == "MESH":
            d["verts"] = len(o.data.vertices)
            d["faces"] = len(o.data.polygons)
            d["modifiers"] = [f"{m.name} ({m.type})" for m in o.modifiers]
        objs.append(d)
    act = bpy.context.view_layer.objects.active
    return {"objects": objs, "active": act.name if act else None,
            "checkpoints": list(_CHECKPOINTS), "undo_depth": len(_UNDO)}


@command(mutates=False)
def add_object(primitive="cube", name=None, location=(0, 0, 0), rotation_deg=(0, 0, 0),
               scale=(1, 1, 1), size=1.0, segments=32, rings=16, subdivisions=2,
               depth=2.0, radius2=None, x_segments=10, y_segments=10, target=None, energy=None,
               color=None, lens=None, text=None, display=None):
    """Primitive to start blocking out from: cube, plane, grid, circle, uv_sphere,
    ico_sphere, cylinder, cone, torus, monkey. Also camera, point_light, sun_light, spot_light,
    area_light, empty, text (see _add_other)."""
    p = primitive.lower()
    if p in _OTHER_KINDS:
        return _add_other(p, name, location, rotation_deg, scale, size, target, energy, color, lens, text,
                          display)
    bm = bmesh.new()
    r = size
    if p == "cube":
        bmesh.ops.create_cube(bm, size=size * 2)
    elif p == "plane":
        bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=size)
    elif p == "grid":
        bmesh.ops.create_grid(bm, x_segments=x_segments, y_segments=y_segments, size=size)
    elif p == "circle":
        bmesh.ops.create_circle(bm, cap_ends=False, segments=segments, radius=r)
    elif p == "uv_sphere":
        bmesh.ops.create_uvsphere(bm, u_segments=segments, v_segments=rings, radius=r)
    elif p == "ico_sphere":
        bmesh.ops.create_icosphere(bm, subdivisions=subdivisions, radius=r)
    elif p in ("cylinder", "cone"):
        r2 = (0.0 if p == "cone" else r) if radius2 is None else radius2
        bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segments,
                              radius1=r, radius2=r2, depth=depth)
    elif p == "monkey":
        bmesh.ops.create_monkey(bm)
    elif p == "torus":
        bm.free()
        bpy.ops.mesh.primitive_torus_add(major_radius=r, minor_radius=r * 0.25,
                                         major_segments=segments, minor_segments=max(8, segments // 3))
        obj = bpy.context.active_object
        if name:
            obj.name = name
        obj.location, obj.scale = location, scale
        obj.rotation_euler = Euler([math.radians(a) for a in rotation_deg])
        return _summary(obj)
    else:
        bm.free()
        raise ValueError(f"unknown primitive '{primitive}'")
    me = bpy.data.meshes.new(name or p.capitalize())
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name or p.capitalize(), me)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = Euler([math.radians(a) for a in rotation_deg])
    obj.scale = scale
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    return _summary(obj)


@command()
def set_active(object):
    obj = bpy.data.objects[object]
    bpy.context.view_layer.objects.active = obj
    for o in bpy.context.view_layer.objects:
        o.select_set(o == obj)
    return _summary(obj) if obj.type == "MESH" else {"active": obj.name}


@command(mutates=True)
def object_transform(object=None, location=None, rotation_deg=None, scale=None, apply=False):
    """Move/rotate/scale a whole object. apply=True bakes the transform into the mesh."""
    obj = _obj(object)
    if location is not None:
        obj.location = location
    if rotation_deg is not None:
        obj.rotation_euler = Euler([math.radians(a) for a in rotation_deg])
    if scale is not None:
        obj.scale = scale
    if apply:
        bpy.context.view_layer.update()
        obj.data.transform(obj.matrix_world)
        obj.matrix_world = Matrix.Identity(4)
    return scene_info()


@command()
def duplicate_object(object=None, name=None, linked=False):
    src = _obj(object)
    obj = src.copy()
    if not linked:
        obj.data = src.data.copy()
    obj.name = name or src.name + "_copy"
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    return _summary(obj)


@command()
def delete_object(object):
    obj = bpy.data.objects[object]
    bpy.data.objects.remove(obj, do_unlink=True)
    return scene_info()


@command()
def join_objects(objects, into):
    target = bpy.data.objects[into]
    for o in bpy.context.view_layer.objects:
        o.select_set(o.name in objects or o.name == into)
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.join()
    return _summary(target)


@command(mutates=True)
def set_look(object=None, color=None, smooth=None, auto_smooth_angle=None):
    """Display color (RGB 0-1) and flat/smooth shading."""
    obj = _obj(object)
    if color is not None:
        c = list(color) + [1.0] * (4 - len(color))
        obj.color = c
        mat = bpy.data.materials.get(f"bh_{obj.name}") or bpy.data.materials.new(f"bh_{obj.name}")
        mat.diffuse_color = c
        if not obj.data.materials:
            obj.data.materials.append(mat)
    if smooth is not None:
        if smooth:
            obj.data.shade_smooth()
        else:
            obj.data.shade_flat()
    if auto_smooth_angle is not None:
        try:
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.shade_auto_smooth(angle=math.radians(auto_smooth_angle))
        except Exception:  # noqa: BLE001
            pass
    return {"object": obj.name}


# ---------------------------------------------------------------- modifiers
@command(mutates=True)
def add_modifier(type, object=None, name=None, settings=None):
    """e.g. type=MIRROR settings={use_axis:[true,false,false], use_clip:true, use_mirror_merge:true}
    SUBSURF {levels:2, render_levels:2}, SOLIDIFY {thickness:0.05}, BEVEL {width:0.02, segments:3},
    BOOLEAN {operation:DIFFERENCE, object:'Cutter'}, REMESH {mode:VOXEL, voxel_size:0.05}."""
    obj = _obj(object)
    m = obj.modifiers.new(name or type.title(), type.upper())
    for k, v in (settings or {}).items():
        if k == "object" and isinstance(v, str):
            v = bpy.data.objects[v]
        setattr(m, k, v)
    return {"object": obj.name, "modifiers": [f"{x.name} ({x.type})" for x in obj.modifiers]}


def _modifier(obj, name):
    m = obj.modifiers.get(name)
    if m is None:
        raise KeyError(f"{obj.name} has no modifier '{name}' (has {[x.name for x in obj.modifiers]})")
    return m


@command(mutates=True)
def edit_modifier(name, object=None, settings=None):
    obj = _obj(object)
    m = _modifier(obj, name)
    for k, v in (settings or {}).items():
        if k == "object" and isinstance(v, str):
            v = bpy.data.objects[v]
        setattr(m, k, v)
    return {"object": obj.name, "modifier": name}


@command(mutates=True)
def apply_modifier(name, object=None):
    obj = _obj(object)
    _modifier(obj, name)
    bpy.context.view_layer.objects.active = obj
    with bpy.context.temp_override(object=obj, active_object=obj):
        res = bpy.ops.object.modifier_apply(modifier=name)
    # the operator reports some failures (a modifier disabled in the viewport, one that can't
    # apply to this data) by returning CANCELLED, not by raising
    if "FINISHED" not in res or obj.modifiers.get(name) is not None:
        raise RuntimeError(f"Blender did not apply modifier '{name}' on {obj.name} ({sorted(res)}); "
                           "check that it is enabled in the viewport and that it can be applied to this object")
    return _summary(obj)


@command(mutates=True)
def remove_modifier(name, object=None):
    obj = _obj(object)
    obj.modifiers.remove(_modifier(obj, name))
    return {"object": obj.name, "modifiers": [m.name for m in obj.modifiers]}


# ---------------------------------------------------------------- seeing
@command()
def look(views=("front", "right", "top", "persp"), size=512, wire=True, highlight=True,
         xray=False, focus=None, custom_dirs=None):
    """Render named views. Pixels in these images can later be used by pick/box_select."""
    imgs = vision.render_views(views, size, wire, highlight, xray, focus, custom_dirs=custom_dirs)
    info = {}
    act = bpy.context.view_layer.objects.active
    if act is not None and act.type == "MESH":
        info = _summary(act)
    return {"images": imgs, "info": info}


@command()
def silhouette(views=("front",), size=512, focus=None):
    imgs = vision.render_views(views, size, focus=focus, silhouette=True)
    return {"images": imgs}


# ---------------------------------------------------------------- selecting
def _elem_seq(bm, elem):
    return {"vert": bm.verts, "edge": bm.edges, "face": bm.faces}[elem]


def _elem_center(e, mw):
    if isinstance(e, bmesh.types.BMVert):
        return mw @ e.co
    if isinstance(e, bmesh.types.BMEdge):
        return mw @ ((e.verts[0].co + e.verts[1].co) / 2)
    return mw @ e.calc_center_median()


def _loop_from_edge(e):
    out = [e]
    seen = {e}
    for v in e.verts:
        cur_e, cur_v = e, v
        while True:
            if len(cur_v.link_edges) != 4:
                break
            faces = set(cur_e.link_faces)
            nxt = [x for x in cur_v.link_edges if x is not cur_e and not (set(x.link_faces) & faces)]
            if len(nxt) != 1 or nxt[0] in seen:
                break
            cur_e = nxt[0]
            seen.add(cur_e)
            out.append(cur_e)
            cur_v = cur_e.other_vert(cur_v)
    return out


def _ring_from_edge(e):
    out = [e]
    seen = {e}
    for f0 in e.link_faces:
        cur_e, f = e, f0
        while f is not None and len(f.edges) == 4:
            edges = list(f.edges)
            opp = edges[(edges.index(cur_e) + 2) % 4]
            if opp in seen:
                break
            seen.add(opp)
            out.append(opp)
            nf = [x for x in opp.link_faces if x is not f]
            cur_e, f = opp, (nf[0] if len(nf) == 1 else None)
    return out


@command()
def select(method="all", elem="face", mode="set", object=None, axis=None, op=">", value=0.0,
           center=None, radius=None, direction=None, max_angle=30.0, point=None, count=1,
           indices=None, steps=1, plane_normal=None, tolerance=1e-4):
    """Select geometry the way a person would describe it.

    method:
      all | none | invert
      side      - elements whose center is on one side: axis='x', op='>', value=0.2
      plane     - elements lying on a plane: point=[..], plane_normal=[..], tolerance
      sphere    - within radius of center
      normal    - faces facing a direction: direction=[0,0,1], max_angle=30
      nearest   - `count` elements closest to point
      loop      - extend each selected edge to its full edge loop (select an edge first, e.g. via pick)
      ring      - extend each selected edge to its edge ring
      face_loop - faces along the ring of the selected edge (a band of quads)
      grow | shrink - expand / contract selection by `steps`
      linked    - everything connected to the selection
      indices   - explicit element indices
      boundary | non_manifold - open border edges (holes) / bad edges; optional center+radius to limit
    mode: set | add | subtract | intersect
    """
    obj = _obj(object)
    bm = _bm(obj)
    mw = _mw(obj)
    seq = _elem_seq(bm, elem)
    m = method
    if m == "all":
        found = list(seq)
    elif m == "none":
        found, mode = [], "set"
    elif m == "invert":
        cur = set(_sel(bm, elem))
        found, mode = [x for x in seq if x not in cur], "set"
    elif m == "side":
        i = "xyz".index(axis.lower())
        cmp = {">": lambda a: a > value, "<": lambda a: a < value,
               ">=": lambda a: a >= value - tolerance, "<=": lambda a: a <= value + tolerance}[op]
        found = [x for x in seq if cmp(_elem_center(x, mw)[i])]
    elif m == "plane":
        pc, pn = Vector(point), Vector(plane_normal).normalized()
        if elem == "vert":
            found = [v for v in seq if abs((mw @ v.co - pc).dot(pn)) <= tolerance]
        else:
            found = [x for x in seq if all(abs((mw @ v.co - pc).dot(pn)) <= tolerance for v in x.verts)]
    elif m == "sphere":
        c = Vector(center)
        found = [x for x in seq if (_elem_center(x, mw) - c).length <= radius]
    elif m == "normal":
        d = Vector(direction).normalized()
        rot = mw.to_3x3()
        lim = math.cos(math.radians(max_angle))
        found = [f for f in bm.faces if (rot @ f.normal).normalized().dot(d) >= lim]
        elem = "face"
    elif m == "nearest":
        p = Vector(point)
        found = sorted(seq, key=lambda x: (_elem_center(x, mw) - p).length)[:count]
    elif m in ("loop", "ring", "face_loop"):
        seeds = _sel(bm, "edge")
        if not seeds:
            raise ValueError("select an edge first (pick with elem='edge')")
        found = []
        for e in seeds:
            found += _loop_from_edge(e) if m == "loop" else _ring_from_edge(e)
        if m == "face_loop":
            fs = set()
            for e in found:
                fs.update(f for f in e.link_faces if len(f.verts) == 4)
            found, elem = list(fs), "face"
        else:
            elem = "edge"
        mode = "set" if mode == "set" else mode
    elif m in ("grow", "shrink"):
        cur = set(_sel(bm, "vert"))
        for _ in range(steps):
            if m == "grow":
                cur |= {o for v in cur for e in v.link_edges for o in e.verts}
            else:
                cur = {v for v in cur if all(o in cur for e in v.link_edges for o in e.verts)}
        if elem == "vert":
            found = list(cur)
        elif elem == "edge":
            found = [e for e in bm.edges if all(v in cur for v in e.verts)]
        else:
            found = [f for f in bm.faces if all(v in cur for v in f.verts)]
        mode = "set"
    elif m == "linked":
        start = set(_sel(bm, "vert"))
        stack, seen = list(start), set(start)
        while stack:
            v = stack.pop()
            for e in v.link_edges:
                o = e.other_vert(v)
                if o not in seen:
                    seen.add(o)
                    stack.append(o)
        found = [x for x in seq if all(v in seen for v in (x.verts if elem != "vert" else [x]))]
        mode = "set"
    elif m == "indices":
        found = [seq[i] for i in indices]
    elif m in ("boundary", "non_manifold"):
        # open borders (holes) / problem edges — like Select > All by Trait
        if m == "boundary":
            found = [e for e in bm.edges if e.is_boundary]
        else:
            found = [e for e in bm.edges if not e.is_manifold]
        if center is not None and radius is not None:
            c = Vector(center)
            found = [e for e in found if (_elem_center(e, mw) - c).length <= radius]
        elem = "edge"
    else:
        raise ValueError(f"unknown select method '{method}'")
    _apply_selection(bm, found, elem, mode)
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command()
def pick(view, x, y, elem="face", mode="set", object=None, radius_px=18):
    """Click on pixel (x, y) of the most recent `look` image for `view`.
    Selects the face under the cursor, or its nearest edge/vertex to the hit point."""
    if view not in vision.LAST_VIEWS:
        raise ValueError(f"no render for view '{view}' yet; call look(views=['{view}']) first")
    desc = vision.LAST_VIEWS[view]
    obj = _obj(object)
    origin, direction = vision.pixel_ray(desc, x, y)
    bvh, wbm = vision.world_bvh(obj)
    loc, nrm, fidx, dist = bvh.ray_cast(origin, direction)
    bm = _bm(obj)
    chosen = None
    if fidx is not None:
        wf = wbm.faces[fidx]
        if elem == "face":
            chosen = bm.faces[fidx]
        elif elem == "vert":
            chosen = bm.verts[min(wf.verts, key=lambda v: (v.co - loc).length).index]
        else:
            def seg_d(e):
                a, b = e.verts[0].co, e.verts[1].co
                ab = b - a
                t = max(0.0, min(1.0, (loc - a).dot(ab) / max(ab.length_squared, 1e-12)))
                return (a + ab * t - loc).length
            chosen = bm.edges[min(wf.edges, key=seg_d).index]
    else:
        # missed the surface: snap to nearest projected element within radius_px (like clicking near a silhouette edge)
        best, bd = None, radius_px
        for el in _elem_seq(wbm, elem):
            pr = vision.project(desc, _elem_center(el, Matrix.Identity(4)))
            if pr is None:
                continue
            d = math.hypot(pr[0] - x, pr[1] - y)
            if d < bd:
                best, bd = el, d
        if best is not None:
            chosen = _elem_seq(bm, elem)[best.index]
    wbm.free()
    if chosen is None:
        bm.free()
        return {"hit": False, "note": "nothing under that pixel; look again and aim at the model"}
    _apply_selection(bm, [chosen], elem, mode)
    out = _summary(obj, bm)
    out.update({"hit": True, "picked": {"elem": elem, "index": chosen.index,
                                        "world": _r(_elem_center(chosen, _mw(obj)))}})
    if loc is not None:
        out["surface_point"] = _r(loc)
        out["surface_normal"] = _r(nrm)
    _commit(obj, bm)
    return out


@command()
def box_select(view, x0, y0, x1, y1, elem="face", mode="set", visible_only=True, object=None):
    """Drag a rectangle over the `view` image (pixel coords). visible_only mimics solid-mode
    box select (only what you can see); False is X-ray select (goes through)."""
    if view not in vision.LAST_VIEWS:
        raise ValueError(f"no render for view '{view}' yet; call look first")
    desc = vision.LAST_VIEWS[view]
    obj = _obj(object)
    bm = _bm(obj)
    mw = _mw(obj)
    xa, xb = sorted((x0, x1))
    ya, yb = sorted((y0, y1))
    bvh = None
    if visible_only:
        bvh, wbm = vision.world_bvh(obj)
        cam_pos = Matrix(desc["matrix"]).translation
        view_dir = Matrix(desc["matrix"]).to_3x3() @ Vector((0, 0, -1))
    eps = vision.world_bounds([obj])[1] * 1e-3

    def inside(p):
        pr = vision.project(desc, p)
        if pr is None or not (xa <= pr[0] <= xb and ya <= pr[1] <= yb):
            return False
        if bvh is None:
            return True
        if desc["ortho"]:
            origin = p - view_dir * (desc["clip_end"])
            d = view_dir
        else:
            origin, d = cam_pos, (p - cam_pos).normalized()
        hit = bvh.ray_cast(origin, d)
        if hit[0] is None:
            return True
        return (hit[0] - p).length <= eps * 5 or (hit[0] - origin).length >= (p - origin).length - eps * 5

    vin = {v for v in bm.verts if inside(mw @ v.co)}
    if elem == "vert":
        found = list(vin)
    elif elem == "edge":
        found = [e for e in bm.edges if all(v in vin for v in e.verts)]
    else:
        found = [f for f in bm.faces if inside(mw @ f.calc_center_median())]
    if bvh is not None:
        wbm.free()
    _apply_selection(bm, found, elem, mode)
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command()
def inspect(object=None, limit=40):
    """Exact numbers for the selection: vertex coordinates (world), face normals."""
    obj = _obj(object)
    bm = _bm(obj)
    mw = _mw(obj)
    out = _summary(obj, bm)
    out["verts"] = [{"i": v.index, "co": _r(mw @ v.co)} for v in _sel(bm, "vert")[:limit]]
    out["faces"] = [{"i": f.index, "center": _r(mw @ f.calc_center_median()),
                     "normal": _r((mw.to_3x3() @ f.normal).normalized()), "sides": len(f.verts)}
                    for f in _sel(bm, "face")[:limit]]
    bm.free()
    return out


@command()
def mesh_report(object=None):
    """Topology health check: ngons, tris, poles, non-manifold edges, loose parts."""
    obj = _obj(object)
    bm = _bm(obj)
    sides = [len(f.verts) for f in bm.faces]
    poles = [v for v in bm.verts if len(v.link_edges) not in (4,) and not v.is_boundary]
    report = {
        "object": obj.name,
        "verts": len(bm.verts), "edges": len(bm.edges), "faces": len(bm.faces),
        "tris": sides.count(3), "quads": sides.count(4), "ngons": sum(1 for s in sides if s > 4),
        "non_manifold_edges": sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary),
        "boundary_edges": sum(1 for e in bm.edges if e.is_boundary),
        "loose_verts": sum(1 for v in bm.verts if not v.link_edges),
        "poles": {"3": sum(1 for v in poles if len(v.link_edges) == 3),
                  "5+": sum(1 for v in poles if len(v.link_edges) >= 5)},
        "dimensions": _r(obj.dimensions),
    }
    # area and volume in world space (scale applied); volume only means something when closed
    wbm = bm.copy()
    wbm.transform(obj.matrix_world)
    report["surface_area_m2"] = round(sum(f.calc_area() for f in wbm.faces), 6)
    closed = report["boundary_edges"] == 0 and report["non_manifold_edges"] == 0 and len(wbm.faces) > 0
    report["volume_m3"] = round(abs(wbm.calc_volume(signed=False)), 6) if closed else None
    if not closed:
        report["volume_note"] = "not closed (boundary or non-manifold edges): no volume"
    wbm.free()
    # connected pieces
    seen, parts = set(), 0
    for v in bm.verts:
        if v in seen:
            continue
        parts += 1
        stack = [v]
        seen.add(v)
        while stack:
            a = stack.pop()
            for e in a.link_edges:
                b = e.other_vert(a)
                if b not in seen:
                    seen.add(b)
                    stack.append(b)
    report["separate_parts"] = parts
    bm.free()
    return report


@command()
def measure(a, b):
    """Distance between two world points (e.g. surface_point values returned by pick)."""
    va, vb = Vector(a), Vector(b)
    return {"distance": round((vb - va).length, 5), "delta": _r(vb - va)}


# ---------------------------------------------------------------- editing
def _sel_verts(bm):
    vs = [v for v in bm.verts if v.select]
    if not vs:
        raise ValueError("nothing selected")
    return vs


def _falloff(t, kind):
    t = max(0.0, min(1.0, t))
    if kind == "linear":
        return 1 - t
    if kind == "sharp":
        return (1 - t) ** 2
    if kind == "sphere":
        return math.sqrt(max(0.0, 1 - t * t))
    if kind == "constant":
        return 1.0
    return 1 - (3 * t * t - 2 * t * t * t)  # smooth


@command(mutates=True)
def transform(translate=None, rotate_deg=None, scale=None, pivot="median", object=None,
              proportional_radius=0.0, falloff="smooth", axis_constraint=None):
    """G / R / S on the selection, in world space. pivot: median | origin | [x,y,z].
    proportional_radius > 0 drags nearby unselected verts with falloff (like O in Blender).
    axis_constraint e.g. 'x' or 'yz' zeroes translation on the other axes."""
    obj = _obj(object)
    bm = _bm(obj)
    mw = _mw(obj)
    inv = mw.inverted()
    sel = _sel_verts(bm)
    wsel = [mw @ v.co for v in sel]
    if isinstance(pivot, (list, tuple)):
        pv = Vector(pivot)
    elif pivot == "origin":
        pv = mw.translation.copy()
    else:
        pv = sum(wsel, Vector()) / len(wsel)
    T = Matrix.Identity(4)
    if scale is not None:
        s = scale if isinstance(scale, (list, tuple)) else (scale, scale, scale)
        T = Matrix.Diagonal((*s, 1)) @ T
    if rotate_deg is not None:
        T = Euler([math.radians(a) for a in rotate_deg]).to_matrix().to_4x4() @ T
    T = Matrix.Translation(pv) @ T @ Matrix.Translation(-pv)
    if translate is not None:
        t = Vector(translate)
        if axis_constraint:
            t = Vector([t[i] if "xyz"[i] in axis_constraint else 0 for i in range(3)])
        T = Matrix.Translation(t) @ T
    selset = set(sel)
    weights = {v: 1.0 for v in sel}
    if proportional_radius > 0:
        kd = KDTree(len(wsel))
        for i, p in enumerate(wsel):
            kd.insert(p, i)
        kd.balance()
        for v in bm.verts:
            if v in selset:
                continue
            _, _, d = kd.find(mw @ v.co)
            if d < proportional_radius:
                weights[v] = _falloff(d / proportional_radius, falloff)
    for v, w in weights.items():
        p = mw @ v.co
        q = T @ p
        v.co = inv @ (p + (q - p) * w)
    out = _summary(obj, bm)
    out["moved_verts"] = len(weights)
    _commit(obj, bm)
    return out


@command(mutates=True)
def set_position(object=None, x=None, y=None, z=None):
    """Snap every selected vertex's world coordinate on the given axes (flatten / align)."""
    obj = _obj(object)
    bm = _bm(obj)
    mw = _mw(obj)
    inv = mw.inverted()
    for v in _sel_verts(bm):
        p = mw @ v.co
        if x is not None:
            p.x = x
        if y is not None:
            p.y = y
        if z is not None:
            p.z = z
        v.co = inv @ p
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def extrude(distance=None, vector=None, individual=False, object=None):
    """E. Extrudes selected faces (or edges/verts if no faces) along their average normal
    by `distance`, or by world `vector`. The new geometry stays selected."""
    obj = _obj(object)
    bm = _bm(obj)
    mw = _mw(obj)
    faces = _sel(bm, "face")
    rot = mw.to_3x3()
    if faces and individual:
        ret = bmesh.ops.extrude_discrete_faces(bm, faces=faces)
        new_faces = ret["faces"]
        for f in new_faces:
            d = (rot @ f.normal).normalized() * (distance or 0) if vector is None else Vector(vector)
            bmesh.ops.translate(bm, verts=list(f.verts), vec=_to_local_vec(obj, d))
        bmesh.ops.delete(bm, geom=faces, context="FACES")
        _apply_selection(bm, new_faces, "face")
    elif faces:
        n = sum((rot @ f.normal for f in faces), Vector())
        n = n.normalized() if n.length > 1e-9 else Vector((0, 0, 1))
        d = Vector(vector) if vector is not None else n * (distance or 0)
        ret = bmesh.ops.extrude_face_region(bm, geom=faces)
        verts = [g for g in ret["geom"] if isinstance(g, bmesh.types.BMVert)]
        vset = set(verts)
        new_faces = [g for g in ret["geom"] if isinstance(g, bmesh.types.BMFace)
                     and all(v in vset for v in g.verts)]  # caps only, like Blender
        bmesh.ops.delete(bm, geom=faces, context="FACES")
        bmesh.ops.translate(bm, verts=verts, vec=_to_local_vec(obj, d))
        _apply_selection(bm, new_faces, "face")
    else:
        edges = _sel(bm, "edge")
        if edges:
            ret = bmesh.ops.extrude_edge_only(bm, edges=edges)
        else:
            ret = bmesh.ops.extrude_vert_indiv(bm, verts=_sel_verts(bm))
            ret = {"geom": ret["verts"] + ret["edges"]}
        if vector is None:
            raise ValueError("extruding edges/verts needs a world `vector`")
        verts = [g for g in ret["geom"] if isinstance(g, bmesh.types.BMVert)]
        bmesh.ops.translate(bm, verts=verts, vec=_to_local_vec(obj, vector))
        new_edges = [g for g in ret["geom"] if isinstance(g, bmesh.types.BMEdge)]
        if edges:
            new_edges = [e for e in new_edges if all(v in set(verts) for v in e.verts)]
            _apply_selection(bm, new_edges, "edge")
        else:
            _apply_selection(bm, verts, "vert")
    bm.normal_update()
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def inset(thickness=0.1, depth=0.0, individual=False, object=None):
    """I. Inset selected faces; the inner faces stay selected (ready to extrude)."""
    obj = _obj(object)
    bm = _bm(obj)
    faces = _sel(bm, "face")
    if not faces:
        raise ValueError("select faces first")
    s = _world_scale(obj)
    if individual:
        bmesh.ops.inset_individual(bm, faces=faces, thickness=thickness / s, depth=depth / s,
                                   use_even_offset=True)
    else:
        bmesh.ops.inset_region(bm, faces=faces, thickness=thickness / s, depth=depth / s,
                               use_even_offset=True, use_boundary=True)
    _apply_selection(bm, faces, "face")
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def bevel(width=0.05, segments=2, profile=0.5, affect="edges", object=None):
    """Ctrl+B on selected edges (or Ctrl+Shift+B with affect='verts')."""
    obj = _obj(object)
    bm = _bm(obj)
    s = _world_scale(obj)
    if affect == "verts":
        geom = _sel_verts(bm)
    else:
        geom = _sel(bm, "edge")
        if not geom:
            raise ValueError("select edges first")
    ret = bmesh.ops.bevel(bm, geom=geom, offset=width / s, offset_type="OFFSET", segments=segments,
                          profile=profile, affect="VERTICES" if affect == "verts" else "EDGES",
                          clamp_overlap=True)
    _apply_selection(bm, ret.get("faces", []), "face")
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def loop_cut(cuts=1, slide=0.0, object=None):
    """Ctrl+R. Uses the selected edge (pick one with elem='edge'): cuts run across its edge
    ring, i.e. the new loop is perpendicular to the picked edge. slide in [-1,1] for a
    single cut shifts it toward one side. New loop(s) end up selected as edges."""
    obj = _obj(object)
    bm = _bm(obj)
    seeds = _sel(bm, "edge")
    if not seeds:
        raise ValueError("pick an edge that the new loop should cross")
    ring = []
    seen = set()
    for e in seeds:
        for x in _ring_from_edge(e):
            if x not in seen:
                seen.add(x)
                ring.append(x)
    ref = {e: (e.verts[0].co.copy(), e.verts[1].co.copy()) for e in ring}
    ret = bmesh.ops.subdivide_edges(bm, edges=ring, cuts=cuts, use_grid_fill=False,
                                    use_single_edge=False)
    inner = ret["geom_inner"]
    new_edges = [g for g in inner if isinstance(g, bmesh.types.BMEdge)]
    new_verts = [g for g in inner if isinstance(g, bmesh.types.BMVert)]
    if cuts == 1 and slide:
        nv = set(new_verts)
        for v in new_verts:
            # endpoints of the split edge = its two non-new neighbours along the old edge direction
            nbrs = [e.other_vert(v) for e in v.link_edges if e.other_vert(v) not in nv]
            if len(nbrs) == 2:
                a, b = nbrs[0].co, nbrs[1].co
                # keep orientation consistent using the reference ring edges
                for (ra, rb) in ref.values():
                    if (ra - a).length < 1e-7 and (rb - b).length < 1e-7:
                        break
                    if (ra - b).length < 1e-7 and (rb - a).length < 1e-7:
                        a, b = b, a
                        break
                t = 0.5 + 0.5 * slide
                v.co = a.lerp(b, t)
    loop_edges = [e for e in new_edges if all(v in set(new_verts) for v in e.verts)]
    _apply_selection(bm, loop_edges, "edge")
    out = _summary(obj, bm)
    out["new_loop_edges"] = len(loop_edges)
    _commit(obj, bm)
    return out


@command(mutates=True)
def knife(point, normal, selected_only=False, clear="none", object=None):
    """Knife / bisect along a world plane. clear='outer'|'inner' removes one side
    (outer = side the normal points to). The cut edges become the selection."""
    obj = _obj(object)
    bm = _bm(obj)
    mw = _mw(obj)
    co = mw.inverted() @ Vector(point)
    no = (mw.to_3x3().inverted().transposed() @ Vector(normal)).normalized()
    if selected_only:
        geom = list({*(_sel(bm, "face")), *(_sel(bm, "edge")), *(_sel(bm, "vert"))})
    else:
        geom = list(bm.verts) + list(bm.edges) + list(bm.faces)
    ret = bmesh.ops.bisect_plane(bm, geom=geom, plane_co=co, plane_no=no, dist=1e-6,
                                 clear_outer=clear == "outer", clear_inner=clear == "inner")
    cut = [g for g in ret["geom_cut"] if isinstance(g, bmesh.types.BMEdge)]
    _apply_selection(bm, cut, "edge")
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def bridge(cuts=0, twist=0, object=None):
    """Bridge two selected edge loops (e.g. after deleting faces to make a hole)."""
    obj = _obj(object)
    bm = _bm(obj)
    edges = _sel(bm, "edge")
    ret = bmesh.ops.bridge_loops(bm, edges=edges, use_pairs=False, twist_offset=twist)
    faces = ret["faces"]
    if cuts:
        side = [e for f in faces for e in f.edges if e not in set(edges)]
        bmesh.ops.subdivide_edges(bm, edges=list(set(side)), cuts=cuts, use_grid_fill=True)
    _apply_selection(bm, ret["faces"], "face")
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def fill(method="face", object=None, span=1, offset=0):
    """F / grid fill. method='face' makes one face from selection (or caps a hole);
    'grid' grid-fills a closed loop with quads; 'triangle_fan' pokes a cap."""
    obj = _obj(object)
    bm = _bm(obj)
    edges = _sel(bm, "edge")
    if method == "grid":
        ret = bmesh.ops.grid_fill(bm, edges=edges, mat_nr=0, use_smooth=False)
        faces = ret["faces"]
    elif method == "triangle_fan":
        ret = bmesh.ops.edgeloop_fill(bm, edges=edges)
        faces = ret["faces"]
        bmesh.ops.poke(bm, faces=faces)
        faces = []
    else:
        ret = bmesh.ops.contextual_create(bm, geom=_sel_verts(bm) + edges)
        faces = ret["faces"]
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if faces:
        _apply_selection(bm, faces, "face")
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def merge(at="center", distance=0.0001, object=None):
    """M. at='center' collapses selection to its median; at='distance' merges by distance
    (removes doubles within `distance`) inside the selection."""
    obj = _obj(object)
    bm = _bm(obj)
    vs = _sel_verts(bm)
    if at == "distance":
        bmesh.ops.remove_doubles(bm, verts=vs, dist=distance / _world_scale(obj))
    else:
        c = sum((v.co for v in vs), Vector()) / len(vs)
        bmesh.ops.pointmerge(bm, verts=vs, merge_co=c)
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def delete(what="faces", object=None):
    """X. what = verts | edges | faces | only_faces | edges_faces."""
    obj = _obj(object)
    bm = _bm(obj)
    ctx = {"verts": "VERTS", "edges": "EDGES", "faces": "FACES",
           "only_faces": "FACES_ONLY", "edges_faces": "EDGES_FACES"}[what]
    geom = {"VERTS": _sel(bm, "vert"), "EDGES": _sel(bm, "edge")}.get(ctx, _sel(bm, "face"))
    if ctx == "EDGES_FACES":
        geom = _sel(bm, "edge")
    bmesh.ops.delete(bm, geom=geom, context=ctx)
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def dissolve(what="edges", object=None):
    """Remove geometry without leaving holes (Ctrl+X style)."""
    obj = _obj(object)
    bm = _bm(obj)
    if what == "verts":
        bmesh.ops.dissolve_verts(bm, verts=_sel(bm, "vert"))
    elif what == "faces":
        bmesh.ops.dissolve_faces(bm, faces=_sel(bm, "face"))
    else:
        bmesh.ops.dissolve_edges(bm, edges=_sel(bm, "edge"), use_verts=True)
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def subdivide(cuts=1, smooth=0.0, object=None):
    obj = _obj(object)
    bm = _bm(obj)
    edges = _sel(bm, "edge")
    ret = bmesh.ops.subdivide_edges(bm, edges=edges, cuts=cuts, smooth=smooth,
                                    use_grid_fill=True, use_smooth_even=True)
    faces = {f for g in ret["geom"] if isinstance(g, bmesh.types.BMVert) for f in g.link_faces}
    _apply_selection(bm, list(faces), "face")
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def smooth(iterations=3, factor=0.5, object=None):
    """Relax selected verts (Smooth Vertices)."""
    obj = _obj(object)
    bm = _bm(obj)
    vs = _sel_verts(bm)
    for _ in range(iterations):
        bmesh.ops.smooth_vert(bm, verts=vs, factor=factor, use_axis_x=True, use_axis_y=True,
                              use_axis_z=True)
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def normals(action="recalc", object=None):
    """recalc (make consistent, outward) | flip (selected faces)."""
    obj = _obj(object)
    bm = _bm(obj)
    if action == "flip":
        bmesh.ops.reverse_faces(bm, faces=_sel(bm, "face"))
    else:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def symmetrize(axis="x", direction="positive", object=None):
    """Copy one half onto the other (+X to -X by default) and weld the seam."""
    obj = _obj(object)
    bm = _bm(obj)
    d = axis.upper() if direction == "positive" else "-" + axis.upper()
    bmesh.ops.symmetrize(bm, input=list(bm.verts) + list(bm.edges) + list(bm.faces),
                         direction=d, dist=1e-4)
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def sculpt(stroke, brush="draw", radius=0.2, strength=0.5, falloff="smooth", object=None,
           grab_delta=None, spacing=0.25, only_selected=False, symmetry=None):
    """Sculpt along a stroke of world points, like dragging a brush.
    brush: draw (push out along normal; negative strength pushes in), inflate, grab
    (needs grab_delta world vector, applied once at stroke[0]), smooth, flatten, pinch.
    Needs enough geometry density: subdivide or add a REMESH/SUBSURF + apply first.
    symmetry='x' mirrors the stroke across X=0."""
    obj = _obj(object)
    bm = _bm(obj)
    mw = _mw(obj)
    inv = mw.inverted()
    rot = mw.to_3x3()
    verts = [v for v in bm.verts if v.select] if only_selected else list(bm.verts)
    kd = KDTree(len(verts))
    for i, v in enumerate(verts):
        kd.insert(mw @ v.co, i)
    kd.balance()
    pts = [Vector(p) for p in stroke]
    # resample the stroke so dabs are evenly spaced
    dabs = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        n = max(1, int((b - a).length / max(radius * spacing, 1e-6)))
        dabs += [a.lerp(b, (i + 1) / n) for i in range(n)]
    if symmetry:
        i = "xyz".index(symmetry)
        mirrored = []
        for d in dabs:
            m = d.copy()
            m[i] = -m[i]
            mirrored.append(m)
        dabs = dabs + mirrored
    touched = set()
    if brush == "grab":
        if grab_delta is None:
            raise ValueError("grab needs grab_delta")
        gd = Vector(grab_delta)
        for (p, i, d) in kd.find_range(pts[0], radius):
            v = verts[i]
            w = _falloff(d / radius, falloff) * strength
            v.co = inv @ (mw @ v.co + gd * w)
            touched.add(v)
        dabs = []
    for c in dabs:
        hits = kd.find_range(c, radius)
        if not hits:
            continue
        if brush in ("flatten", "smooth"):
            avg = sum((mw @ verts[i].co for (_, i, _) in hits), Vector()) / len(hits)
            avg_n = sum((rot @ verts[i].normal for (_, i, _) in hits), Vector())
            avg_n = avg_n.normalized() if avg_n.length > 1e-9 else Vector((0, 0, 1))
        for (p, i, d) in hits:
            v = verts[i]
            w = _falloff(d / radius, falloff) * strength
            wp = mw @ v.co
            n = (rot @ v.normal).normalized()
            if brush == "draw":
                wp += n * w * radius * 0.15
            elif brush == "inflate":
                wp += n * w * radius * 0.1
            elif brush == "pinch":
                wp += (c - wp) * w * 0.1
            elif brush == "smooth":
                nb = [mw @ e.other_vert(v).co for e in v.link_edges]
                if nb:
                    wp = wp.lerp(sum(nb, Vector()) / len(nb), w * 0.5)
            elif brush == "flatten":
                wp -= avg_n * (wp - avg).dot(avg_n) * w * 0.3
            v.co = inv @ wp
            touched.add(v)
    bm.normal_update()
    out = _summary(obj, bm)
    out["verts_affected"] = len(touched)
    _commit(obj, bm)
    return out


# ---------------------------------------------------------------- history
@command()
def undo(steps=1):
    done = 0
    for _ in range(steps):
        if not _UNDO:
            break
        name, me = _UNDO.pop()
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        old = obj.data
        obj.data = me
        me.name = old.name
        if old.users == 0:
            bpy.data.meshes.remove(old)
        done += 1
    return {"undone": done, "undo_depth": len(_UNDO)}


@command()
def checkpoint(name):
    snap = {}
    for o in bpy.context.scene.objects:
        if o.type == "MESH" and not o.name.startswith(vision.OVERLAY_PREFIX):
            me = o.data.copy()
            me.use_fake_user = True
            snap[o.name] = me
    _CHECKPOINTS[name] = snap
    return {"checkpoints": list(_CHECKPOINTS)}


@command()
def restore(name):
    snap = _CHECKPOINTS[name]
    for oname, me in snap.items():
        obj = bpy.data.objects.get(oname)
        if obj is not None:
            obj.data = me.copy()
    return scene_info()


# ---------------------------------------------------------------- io / escape hatch
@command()
def save_file(path):
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    return {"saved": path}


IMPORTERS = {
    "obj": ("wm.obj_import", {}), "fbx": ("import_scene.fbx", {}), "glb": ("import_scene.gltf", {}),
    "gltf": ("import_scene.gltf", {}), "stl": ("wm.stl_import", {}), "ply": ("wm.ply_import", {}),
    "usd": ("wm.usd_import", {}), "usda": ("wm.usd_import", {}), "usdc": ("wm.usd_import", {}),
    "usdz": ("wm.usd_import", {}), "abc": ("wm.alembic_import", {}), "svg": ("import_curve.svg", {}),
    "bvh": ("import_anim.bvh", {}),
}


def forget_history():
    """Drop undo steps and checkpoints: after a file is opened or reset they point at freed meshes."""
    _UNDO.clear()
    _CHECKPOINTS.clear()


@command()
def import_file(path, fmt=None):
    """Import a model by extension: obj, fbx, glb/gltf, stl, ply, usd/usda/usdc/usdz, abc, svg, bvh.
    Returns the objects it added."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    fmt = (fmt or path.rsplit(".", 1)[-1]).lower()
    if fmt not in IMPORTERS:
        raise ValueError(f"can't import .{fmt}: supported {sorted(IMPORTERS)}")
    op, extra = IMPORTERS[fmt]
    cat, name = op.split(".")
    fn = getattr(getattr(bpy.ops, cat), name, None)
    if fn is None:
        raise RuntimeError(f"the {fmt} importer ({op}) is not available in this Blender (add-on disabled?)")
    before = set(bpy.data.objects)
    fn(filepath=path, **extra)
    new = [o for o in bpy.data.objects if o not in before]
    return {"imported": path, "objects": [{"name": o.name, "type": o.type,
                                           "dimensions": _r(o.dimensions)} for o in new]}


@command()
def open_file(path):
    """Open a .blend, replacing the current scene (unsaved changes are lost)."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    bpy.ops.wm.open_mainfile(filepath=path)
    forget_history()
    return {"opened": path, **scene_info()}


@command()
def new_file(keep=False):
    """Start an empty scene (keep=False) or Blender's default startup scene (keep=True: cube,
    camera, light). Unsaved changes are lost."""
    bpy.ops.wm.read_homefile(use_empty=not keep)
    forget_history()
    return scene_info()


APPEND_KINDS = ("objects", "collections", "materials", "node_groups", "meshes", "worlds", "images",
                "actions", "brushes", "texts")


@command()
def append_from(path, kind="objects", names=None, link=False):
    """Append (or link=True: reference) data from another .blend. kind: objects | collections |
    materials | node_groups | meshes | worlds | images | actions | brushes | texts. names=None
    lists what the file has without loading anything."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    if kind not in APPEND_KINDS:
        raise ValueError(f"kind must be one of {APPEND_KINDS}")
    with bpy.data.libraries.load(path, link=link) as (src, dst):
        have = list(getattr(src, kind))
        if names is None:
            return {"path": path, kind: have}
        missing = [n for n in names if n not in have]
        if missing:
            raise KeyError(f"{missing} not in {path} {kind} (has {have[:60]})")
        setattr(dst, kind, list(names))
    got = [x for x in getattr(dst, kind) if x is not None]
    coll = bpy.context.scene.collection
    for x in got:
        if kind == "objects" and x.name not in coll.objects and not x.users_collection:
            coll.objects.link(x)
        elif kind == "collections" and x.name not in coll.children:
            coll.children.link(x)
    return {"path": path, "kind": kind, "linked" if link else "appended": [x.name for x in got]}


_OTHER_KINDS = ("camera", "point_light", "sun_light", "spot_light", "area_light", "empty", "text")


def _aim(obj, target):
    """Point the object's -Z (the way cameras and lights face) at a world point, Y up."""
    d = Vector(target) - obj.location
    if d.length < 1e-9:
        raise ValueError("target is at the object's location")
    obj.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def _add_other(kind, name, location, rotation_deg, scale, size, target, energy, color, lens, text, display):
    """camera (lens mm; becomes the scene camera if there is none) · point/sun/spot/area_light
    (energy W, or W/m² for sun; color; size = point/spot radius, area edge) · empty (display:
    plain_axes|arrows|cube|sphere|circle|cone|single_arrow; size) · text (text, size).
    target [x,y,z] aims a camera or light at that point."""
    default = {"camera": "Camera", "empty": "Empty", "text": "Text", "point_light": "PointLight",
               "sun_light": "Sun", "spot_light": "SpotLight", "area_light": "AreaLight"}[kind]
    nm = name or default
    if kind == "camera":
        data = bpy.data.cameras.new(nm)
        if lens is not None:
            data.lens = lens
    elif kind.endswith("_light"):
        lt = kind.split("_")[0].upper()
        data = bpy.data.lights.new(nm, lt)
        data.energy = energy if energy is not None else {"POINT": 100.0, "SUN": 3.0, "SPOT": 200.0, "AREA": 100.0}[lt]
        if color is not None:
            data.color = color[:3]
        if lt == "AREA":
            data.size = size
        elif lt in ("POINT", "SPOT"):
            data.shadow_soft_size = size if size != 1.0 else 0.1
    elif kind == "text":
        data = bpy.data.curves.new(nm, "FONT")
        data.body = text or "Text"
        data.size = size
        data.align_x = "CENTER"
    else:
        data = None
    obj = bpy.data.objects.new(nm, data)
    if kind == "empty":
        obj.empty_display_type = (display or "plain_axes").upper()
        obj.empty_display_size = size
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = Euler([math.radians(a) for a in rotation_deg])
    obj.scale = scale
    if target is not None:
        _aim(obj, target)
    if kind == "camera" and bpy.context.scene.camera is None:
        bpy.context.scene.camera = obj
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    out = {"object": obj.name, "type": obj.type, "location": _r(obj.location),
           "rotation_deg": _r([math.degrees(a) for a in obj.rotation_euler])}
    if kind == "camera":
        out.update(lens=round(data.lens, 2), scene_camera=bpy.context.scene.camera.name)
    elif obj.type == "LIGHT":
        out.update(light=data.type, energy=data.energy)
    return out


EXPORTERS = {"glb": ("export_scene.gltf", "use_selection"), "gltf": ("export_scene.gltf", "use_selection"),
             "obj": ("wm.obj_export", "export_selected_objects"), "fbx": ("export_scene.fbx", "use_selection"),
             "stl": ("wm.stl_export", "export_selected_objects"), "ply": ("wm.ply_export", "export_selected_objects"),
             "usd": ("wm.usd_export", "selected_objects_only"), "usdc": ("wm.usd_export", "selected_objects_only"),
             "usda": ("wm.usd_export", "selected_objects_only"), "usdz": ("wm.usd_export", "selected_objects_only"),
             "abc": ("wm.alembic_export", "selected")}


def _glb_summary(path):
    """What a .glb holds, read back from its JSON chunk."""
    import json
    import struct
    with open(path, "rb") as f:
        if f.read(4) != b"glTF":
            return {}
        f.read(8)
        n, _ = struct.unpack("<II", f.read(8))
        j = json.loads(f.read(n))
    out = {k: len(j.get(k, [])) for k in ("meshes", "materials", "images", "skins", "animations", "nodes")}
    out["animation_names"] = [a.get("name") for a in j.get("animations", [])]
    out["morph_targets"] = sum(len(p.get("targets", [])) for m in j.get("meshes", []) for p in m.get("primitives", [])[:1])
    out["extensions"] = j.get("extensionsUsed", [])
    return out


@command()
def export_options(fmt):
    """The settings an exporter takes (for save(options=...)): name, type, default, choices."""
    from .api import ops_describe
    if fmt.lower() not in EXPORTERS:
        raise ValueError(f"unsupported format {fmt}: {sorted(EXPORTERS)}")
    return ops_describe(EXPORTERS[fmt.lower()][0])


@command()
def export(path, object=None, fmt=None, options=None):
    fmt = (fmt or path.rsplit(".", 1)[-1]).lower()
    if fmt not in EXPORTERS:
        raise ValueError(f"unsupported format {fmt}: {sorted(EXPORTERS)}")
    op_name, sel_key = EXPORTERS[fmt]
    cat, opn = op_name.split(".")
    op = getattr(getattr(bpy.ops, cat), opn)
    valid = {p.identifier for p in op.get_rna_type().properties if p.identifier != "rna_type"}
    opts = dict(options or {})
    bad = sorted(set(opts) - valid)
    if bad:
        raise ValueError(f"{op_name} has no option(s) {bad}; it takes {sorted(valid)}")
    if object:
        names = [object] if isinstance(object, str) else list(object)
        for n in names:
            if n not in bpy.data.objects:
                raise KeyError(f"no object '{n}'")
        for o in bpy.context.view_layer.objects:
            o.select_set(o.name in names)
        opts.setdefault(sel_key, True)
    if fmt == "gltf":
        opts.setdefault("export_format", "GLTF_SEPARATE")
    r = op(filepath=path, **opts)
    if "FINISHED" not in r:
        raise RuntimeError(f"{op_name} returned {sorted(r)}")
    out = {"exported": path, "bytes": os.path.getsize(path) if os.path.exists(path) else None}
    if opts:
        out["options"] = {k: v for k, v in opts.items()}
    if fmt == "glb":
        out["contains"] = _glb_summary(path)
    return out


@command(mutates=True)
def run_python(code):
    """Escape hatch for anything not covered. `result` variable is returned."""
    ns = {"bpy": bpy, "bmesh": bmesh, "Vector": Vector, "Matrix": Matrix}
    exec(code, ns)  # noqa: S102
    return {"result": repr(ns.get("result"))}


@command()
def list_commands():
    return {name: (fn.__doc__ or "").strip().split("\n")[0] for name, (fn, _) in sorted(COMMANDS.items())}


# ---------------------------------------------------------------- extension modules
# (imported last so they can register commands with @command)
from . import api, nodetools, hairtools, shape, present, clothing, fabrics, shoes, patterns, garment_qc, realtime, textiles, posing, textile_macro, uvbake, animrig, scenetools, brushes, animclips, character  # noqa: E402,F401
