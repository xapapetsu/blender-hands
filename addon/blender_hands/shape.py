"""Form-making tools that artists reach for before pushing vertices:
lathe (revolve a profile), sweep (a shape along a path), and the edge flags
(crease / sharp / seam) that control how a model smooths and unwraps.

lathe and sweep write clean quad topology and proper UVs straight away.
"""
import math

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

from .ops import _apply_selection, _bm, _commit, _obj, _summary, command


def _link_new(name, bm, location=(0, 0, 0), rotation_deg=(0, 0, 0)):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = Euler([math.radians(a) for a in rotation_deg])
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    return obj


def _smooth_by_angle(me, angle_deg):
    me.shade_smooth()
    if angle_deg is not None and hasattr(me, "set_sharp_from_angle"):
        me.set_sharp_from_angle(angle=math.radians(angle_deg))


def _catmull(points, closed, resolution):
    """Smooth a polyline through its points (Catmull-Rom)."""
    pts = [Vector(p) for p in points]
    if resolution <= 1 or len(pts) < 3:
        return pts
    n = len(pts)
    out = []
    segs = n if closed else n - 1
    for i in range(segs):
        p0 = pts[(i - 1) % n] if (closed or i > 0) else pts[0] * 2 - pts[1]
        p1, p2 = pts[i], pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if (closed or i + 2 < n) else p2 * 2 - p1
        for s in range(resolution):
            t = s / resolution
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                              + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    if not closed:
        out.append(pts[-1])
    return out


@command()
def lathe(profile, segments=48, name="Lathe", location=(0, 0, 0), rotation_deg=(0, 0, 0),
          closed=False, smooth_angle=40.0, profile_resolution=1):
    """Revolve a side profile around the Z axis (bottles, mugs, barrels, wheels, lamps, columns).
    profile = [[radius, z], ...] in order (e.g. outside bottom -> outside top -> rim -> inside down).
    Points with radius 0 close to a single pole. closed=True joins last point to first.
    profile_resolution > 1 rounds the profile through the points (Catmull-Rom).
    Writes cylindrical UVs (seam at +X) scaled for even texel density."""
    pts2 = _catmull([(p[0], 0, p[1]) for p in profile], closed, profile_resolution)
    prof = [(max(0.0, p.x), p.z) for p in pts2]
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    rings = []
    for r, z in prof:
        if r < 1e-6:
            rings.append([bm.verts.new((0, 0, z))])
        else:
            rings.append([bm.verts.new((r * math.cos(2 * math.pi * j / segments),
                                        r * math.sin(2 * math.pi * j / segments), z))
                          for j in range(segments)])
    # profile arc length for v, circumference for u
    lens = [0.0]
    for a, b in zip(prof, prof[1:] + ([prof[0]] if closed else [])):
        lens.append(lens[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total_v = lens[-1] or 1.0
    circ = 2 * math.pi * max(r for r, _ in prof)
    norm = max(total_v, circ)
    pairs = list(range(len(rings) - 1)) + ([len(rings) - 1] if closed else [])
    for i in pairs:
        A, B = rings[i], rings[(i + 1) % len(rings)]
        va, vb = lens[i] / norm, lens[i + 1] / norm
        for j in range(segments):
            j2 = (j + 1) % segments
            ua, ub = j / segments * circ / norm, (j + 1) / segments * circ / norm
            if len(A) == 1 and len(B) == 1:
                continue
            if len(A) == 1:
                vs = (A[0], B[j2], B[j])
                uvs = [((ua + ub) / 2, va), (ub, vb), (ua, vb)]
            elif len(B) == 1:
                vs = (A[j], B[0], A[j2])
                uvs = [(ua, va), ((ua + ub) / 2, vb), (ub, va)]
            else:
                vs = (A[j], A[j2], B[j2], B[j])
                uvs = [(ua, va), (ub, va), (ub, vb), (ua, vb)]
            try:
                f = bm.faces.new(vs)
            except ValueError:
                continue
            for loop, uv in zip(f.loops, uvs):
                loop[uvl].uv = uv
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    # seam along the u=0 line so unwrap tools keep it
    for e in bm.edges:
        if all(abs(math.atan2(v.co.y, v.co.x)) < 1e-6 and v.co.x > 0 for v in e.verts):
            e.seam = True
    obj = _link_new(name, bm, location, rotation_deg)
    _smooth_by_angle(obj.data, smooth_angle)
    return _summary(obj)


@command()
def sweep(path, radius=0.1, radius_xy=None, profile=None, sides=16, name="Sweep",
          closed=False, resolution=6, taper=None, twist_deg=0.0, caps=True, smooth_angle=60.0):
    """Sweep a cross-section along a 3D path (handles, pipes, cables, rails, straps, horns).
    path: world points (smoothed through with `resolution` samples per segment).
    Cross-section: circle `radius`, ellipse `radius_xy`=[w,h] (w is sideways, h is along the
    path's bend normal), or a custom closed `profile` [[x,y],...].
    taper: [start_scale, end_scale] or one value per path point. Writes tube UVs."""
    pts = _catmull(path, closed, resolution)
    n = len(pts)
    if profile:
        sec = [Vector((p[0], p[1], 0)) for p in profile]
    else:
        rx, ry = radius_xy if radius_xy else (radius, radius)
        sec = [Vector((rx * math.cos(2 * math.pi * k / sides), ry * math.sin(2 * math.pi * k / sides), 0))
               for k in range(sides)]
    m = len(sec)
    tangents = []
    for i in range(n):
        a = pts[i - 1] if (i > 0 or closed) else pts[i]
        b = pts[(i + 1) % n] if (i < n - 1 or closed) else pts[i]
        tangents.append((b - a).normalized())
    # parallel-transport frames, seeded with the path's own bend plane when it has one
    seed = None
    for i in range(1, n - 1):
        c = (pts[i] - pts[i - 1]).cross(pts[i + 1] - pts[i])
        if c.length > 1e-8:
            seed = tangents[0].cross(c).normalized() * -1
            seed = (seed - tangents[0] * seed.dot(tangents[0])).normalized()
            break
    if seed is None:
        up = Vector((0, 0, 1)) if abs(tangents[0].z) < 0.9 else Vector((1, 0, 0))
        seed = (up - tangents[0] * up.dot(tangents[0])).normalized()
    normals = [seed]
    for i in range(1, n):
        prev = normals[-1]
        axis = tangents[i - 1].cross(tangents[i])
        if axis.length > 1e-9:
            ang = tangents[i - 1].angle(tangents[i])
            prev = Matrix.Rotation(ang, 3, axis.normalized()) @ prev
        normals.append(prev.normalized())
    if taper is None:
        scales = [1.0] * n
    elif isinstance(taper, (int, float)):
        scales = [1.0 + (taper - 1.0) * i / max(1, n - 1) for i in range(n)]
    elif len(taper) == 2:
        scales = [taper[0] + (taper[1] - taper[0]) * i / max(1, n - 1) for i in range(n)]
    else:
        src = list(taper)
        scales = [src[min(len(src) - 1, int(i / max(1, n - 1) * (len(src) - 1) + 0.5))] for i in range(n)]
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    rings = []
    for i in range(n):
        t, nrm = tangents[i], normals[i]
        b = t.cross(nrm).normalized()
        tw = math.radians(twist_deg) * i / max(1, n - 1)
        rot = Matrix.Rotation(tw, 3, t)
        frame = Matrix((b, nrm, t)).transposed()
        rings.append([bm.verts.new(pts[i] + rot @ (frame @ (s * scales[i]))) for s in sec])
    # UV: u around (perimeter), v along path, same scale
    per = sum((sec[(k + 1) % m] - sec[k]).length for k in range(m)) or 1.0
    along = [0.0]
    for i in range(1, n + (1 if closed else 0)):
        along.append(along[-1] + (pts[i % n] - pts[i - 1]).length)
    norm = max(per, along[-1])
    cum = [0.0]
    for k in range(m):
        cum.append(cum[-1] + (sec[(k + 1) % m] - sec[k]).length)
    segs = n if closed else n - 1
    for i in range(segs):
        A, B = rings[i], rings[(i + 1) % n]
        va, vb = along[i] / norm, along[i + 1] / norm
        for k in range(m):
            k2 = (k + 1) % m
            f = bm.faces.new((A[k], A[k2], B[k2], B[k]))
            ua, ub = cum[k] / norm, cum[k + 1] / norm
            for loop, uv in zip(f.loops, [(ua, va), (ub, va), (ub, vb), (ua, vb)]):
                loop[uvl].uv = uv
    if caps and not closed:
        bm.faces.new(list(reversed(rings[0])))
        bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for k in range(1):
        for i in range(segs):
            e = bm.edges.get((rings[i][0], rings[(i + 1) % n][0]))
            if e:
                e.seam = True
    obj = _link_new(name, bm)
    _smooth_by_angle(obj.data, smooth_angle)
    return _summary(obj)


@command(mutates=True)
def edge_flags(crease=None, sharp=None, seam=None, object=None):
    """Flag the selected edges. crease 0..1 (holds the edge under Subdivision),
    sharp True/False (hard shading edge), seam True/False (UV cut)."""
    obj = _obj(object)
    bm = _bm(obj)
    cl = None
    if crease is not None:
        # add the layer before collecting edges: adding a layer invalidates BMEdge references
        cl = bm.edges.layers.float.get("crease_edge") or bm.edges.layers.float.new("crease_edge")
    edges = [e for e in bm.edges if e.select]
    if not edges:
        bm.free()
        raise ValueError("select edges first")
    for e in edges:
        if cl is not None:
            e[cl] = float(crease)
        if sharp is not None:
            e.smooth = not sharp
        if seam is not None:
            e.seam = bool(seam)
    out = _summary(obj, bm)
    out["flagged_edges"] = len(edges)
    _commit(obj, bm)
    return out


@command(mutates=True)
def select_sharp_edges(angle=30.0, object=None, mode="set"):
    """Select edges whose faces meet at more than `angle` degrees (hard-surface edges).
    mode: set | add | subtract."""
    obj = _obj(object)
    bm = _bm(obj)
    lim = math.radians(angle)
    found = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle(0) > lim]
    _apply_selection(bm, found, "edge", mode)
    out = _summary(obj, bm)
    _commit(obj, bm)
    return out


@command(mutates=True)
def assign_material(material, object=None, selected_only=False):
    """Give the object (or only its selected faces) a material, adding a slot if needed."""
    obj = _obj(object)
    mat = bpy.data.materials.get(material) or bpy.data.materials.new(material)
    slots = [s.material for s in obj.material_slots]
    if mat not in slots:
        obj.data.materials.append(mat)
    idx = [s.material for s in obj.material_slots].index(mat)
    bm = _bm(obj)
    n = 0
    for f in bm.faces:
        if not selected_only or f.select:
            f.material_index = idx
            n += 1
    _commit(obj, bm)
    return {"object": obj.name, "material": mat.name, "slot": idx, "faces": n}
