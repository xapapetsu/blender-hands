"""Strand hair groomed procedurally: scalp mask from the hairline, a flow field (part line,
bangs, back fall), guide strands integrated with gravity + collision + volume, then child
strands clumped around guides with choppy length variation and red streaks.

Writes a Blender hair-curves object with per-strand attributes "red" and "rand".
"""
import math

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from . import landmarks as L


from .regions import _head_frame, scalp_mask  # noqa: E402,F401


def _ear_centers(P, target):
    zt, zb = target[L.EYE_OUT_R, 2] + 0.005, target[2, 2] - 0.01
    band = (P[:, 2] < zt) & (P[:, 2] > zb)
    out = {}
    for side in (-1, 1):
        sel = band & (P[:, 0] * side > 0)
        q = P[sel]
        far = q[np.argsort(-(q[:, 0] * side))[:40]]
        out[side] = far.mean(0)
    return out


def build(head, target, n_guides=900, children=40, seed=7, part_x=-0.010, points=20,
          red_top=0.14, red_low=0.6, name="Hair", guides_only=False):
    """Sectioned shag groom (crown, swept-back sides, face-framing, curtain bangs, layered back)."""
    rng = np.random.default_rng(seed)
    me = head.data
    P = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", P)
    P = P.reshape(-1, 3)
    Nn = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("normal", Nn)
    Nn = Nn.reshape(-1, 3)
    center = _head_frame(target)
    scalp, _, _ = scalp_mask(P, target, center)
    me.calc_loop_triangles()
    tris = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tris)
    tris = tris.reshape(-1, 3)
    # Blender hands back the same mesh's triangles in a different order and from a different first
    # corner on each build, and root sampling indexes into this list, so the same head and seed gave
    # a different groom every time. Put it in a canonical order: each triangle starts at its lowest
    # vertex index (a rotation, so the winding, and the normals the collision checks use, are kept),
    # then rows sorted.
    first = np.argmin(tris, axis=1)
    tris = np.take_along_axis(tris, (first[:, None] + np.arange(3)) % 3, axis=1)
    tris = tris[np.lexsort((tris[:, 2], tris[:, 1], tris[:, 0]))]
    T = tris[scalp[tris].all(1)]
    A = np.linalg.norm(np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]), axis=1) / 2
    bvh = BVHTree.FromPolygons([tuple(p) for p in P], [tuple(t) for t in tris])
    ears = _ear_centers(P, target)
    ear_top = max(e[2] for e in ears.values()) + 0.018
    eye_z = target[159, 2]
    chin_z = target[L.CHIN, 2]
    head_bottom_z = chin_z + 0.02

    def sample_roots(n):
        ti = rng.choice(len(T), size=n, p=A / A.sum())
        r1, r2 = rng.random(n), rng.random(n)
        s = np.sqrt(r1)
        w = np.stack([1 - s, s * (1 - r2), s * r2], 1)
        pts = (P[T[ti]] * w[:, :, None]).sum(1)
        nrm = (Nn[T[ti]] * w[:, :, None]).sum(1)
        return pts, nrm / np.linalg.norm(nrm, axis=1, keepdims=True)

    def section(p):
        d = p - center
        az = math.degrees(math.atan2(d[0], -d[1]))
        el = math.degrees(math.atan2(d[2], math.hypot(d[0], d[1])))
        a = abs(az)
        near_front = p[1] < target[10, 1] + 0.05
        if a < 34 and near_front:
            return "bangs", az, el
        if a < 66 and p[2] < ear_top + 0.07:
            if p[0] > part_x + 0.005:
                return "side", az, el          # tucked side: most hair swept back
            return "frame", az, el
        if a < 125 and p[2] < ear_top + 0.045:
            return "side", az, el
        if a >= 125 or el < 25:
            return "back", az, el
        return "crown", az, el

    def flow(p, n, sec):
        side = 1.0 if p[0] > part_x else -1.0
        d = p - center
        el = math.degrees(math.atan2(d[2], math.hypot(d[0], d[1])))
        top = max(0.0, math.sin(math.radians(max(el, 0))))
        if sec == "bangs":
            f = np.array([1.0, 0.25, -0.5]) if side > 0 else np.array([-0.45, -0.5, -0.95])
        elif sec == "frame":
            f = np.array([0.15 * side, -0.25, -1.0])
        elif sec == "side":
            f = np.array([0.1 * side, 1.0, -0.55])          # swept back over the ear
        elif sec == "back":
            f = np.array([0.12 * np.sign(p[0]), 0.3, -1.0])
        else:
            f = np.array([side * (0.35 + 0.5 * top), 0.55, -0.7])
        f = f - n * f.dot(n)
        return f / (np.linalg.norm(f) + 1e-9)

    def grow(root, n, length, sec, lift, flick):
        pts = [root + n * 0.001]
        step = length / (points - 1)
        d = flow(root, n, sec) + n * lift * 0.3
        d /= np.linalg.norm(d)
        long_bang = sec == "bangs" and root[0] < part_x and rng.random() < 0.55
        for k in range(1, points):
            t = k / (points - 1)
            q0 = pts[-1]
            loc, nrm_hit, _, dist = bvh.find_nearest(Vector(q0))
            lv, nv = np.array(loc), np.array(nrm_hit)
            if dist < 0.02 and q0[2] > head_bottom_z and t < 0.75:
                d = d * 0.45 + flow(lv, nv, sec) * 0.55
            else:
                d = d * 0.6 + np.array([0, 0, -1.0]) * 0.4
            # volume: ends flare away from the head axis, then flick out
            radial = np.array([q0[0] - center[0], q0[1] - center[1], 0.0])
            radial /= np.linalg.norm(radial) + 1e-9
            flare = (0.06 + 0.22 * t * t) if sec in ("back", "side", "frame") else 0.03
            d = d + radial * (flare + (flick if t > 0.7 else 0.0))
            d /= np.linalg.norm(d)
            q = q0 + d * step
            loc, nrm_hit, _, dist = bvh.find_nearest(Vector(q))
            lv, nv = np.array(loc), np.array(nrm_hit)
            min_off = 0.003 + lift * (0.011 if sec == "crown" else 0.005) + (0.004 if sec == "bangs" else 0.02) * t ** 1.4
            sd = (q - lv).dot(nv)
            if sd < min_off:
                q = lv + nv * min_off
            elif sec in ("bangs", "frame") and sd > min_off + 0.007 and q[2] > chin_z - 0.01:
                q = lv + nv * (min_off + 0.007)        # drape on the face, don't float in front of it
            if sec == "bangs":
                floor = (target[205, 2] if long_bang else eye_z + 0.004)
                if q[2] < floor:
                    q[2] = floor + (q[2] - floor) * 0.25
                q[1] = min(q[1], lv[1] - 0.006) if q[2] < target[10, 2] else q[1]
            if sec == "side":
                # keep swept-back hair behind the ear
                for s_, e in ears.items():
                    if s_ * q[0] > 0 and abs(q[2] - e[2]) < 0.03 and q[1] < e[1] + 0.012:
                        q[1] = e[1] + 0.012
            pts.append(q)
        return np.array(pts)

    LEN = {"bangs": (0.09, 0.18), "frame": (0.13, 0.22), "side": (0.10, 0.17), "back": (0.10, 0.22),
           "crown": (0.11, 0.24)}       # wide ranges = layered shag (groom_check wants length CV >= 0.25)
    groots, gnorms = sample_roots(n_guides)
    guides, ginfo = [], []
    for r, n in zip(groots, gnorms):
        sec, az, el = section(r)
        lo, hi = LEN[sec]
        if sec == "back":     # layering: higher roots longer, so tips stack at different heights
            hi += 0.03 * max(0.0, el / 40)
        L0 = rng.uniform(lo, hi)
        lift = rng.uniform(0.0, 1.0)
        flick = (rng.uniform(0.15, 0.6) if sec == "back" else rng.uniform(0.05, 0.25)) if sec in ("back", "side", "frame") else rng.uniform(0.0, 0.1)
        guides.append(grow(r, n, L0, sec, lift, flick))
        low = sec in ("back", "side", "frame")
        red = rng.random() < (red_low if low else red_top)
        ginfo.append({"red": float(red), "sec": sec})
    if guides_only:
        return guides, ginfo
    kd = KDTree(len(groots))
    for i, r in enumerate(groots):
        kd.insert(Vector(r), i)
    kd.balance()
    croots, cnorms = sample_roots(n_guides * children)
    strands, red, rnd = [], [], []
    tvals = np.linspace(0, 1, points)[:, None]
    for r, n in zip(croots, cnorms):
        _, gi, _ = kd.find(Vector(r))
        g = guides[gi]
        off = r - groots[gi]
        wisp = rng.random() < 0.05
        tight = rng.uniform(0.75, 0.95)
        clump = (0.05 if wisp else 0.2) + ((0.15 if wisp else tight) - 0.2) * tvals ** 1.1
        s = g + off * (1 - clump)
        s = s + rng.normal(0, 0.0015 if wisp else 0.0007, s.shape) * tvals ** 1.5
        if wisp:
            s = s + np.cumsum(rng.normal(0, 0.0012, s.shape), 0) * tvals
        cut = rng.uniform(0.5, 1.0) if wisp else rng.uniform(0.62, 1.0)   # feathered, choppy ends
        idx = np.linspace(0, 1, points) * cut
        s = np.stack([np.interp(idx, np.linspace(0, 1, points), s[:, j]) for j in range(3)], 1)
        strands.append(s)
        red.append(ginfo[gi]["red"] * rng.uniform(0.6, 1.0) if rng.random() > 0.15 else 0.0)
        rnd.append(rng.random())
    curves = bpy.data.hair_curves.new(name)
    curves.add_curves([points] * len(strands))
    curves.position_data.foreach_set("vector", np.concatenate(strands).astype(np.float32).ravel())
    rad = curves.attributes.get("radius") or curves.attributes.new("radius", "FLOAT", "POINT")
    rad.data.foreach_set("value", (np.tile(np.linspace(1, 0.12, points), len(strands)) * 0.00009).astype(np.float32))
    a1 = curves.attributes.new("red", "FLOAT", "CURVE")
    a1.data.foreach_set("value", np.array(red, np.float32))
    a2 = curves.attributes.new("rand", "FLOAT", "CURVE")
    a2.data.foreach_set("value", np.array(rnd, np.float32))
    ob = bpy.data.objects.new(name, curves)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = head        # strands are in the head's frame: share its transform, follow it
    from collections import Counter
    return ob, {"guides": n_guides, "strands": len(strands),
                "sections": dict(Counter(g["sec"] for g in ginfo))}


def material():
    mat = bpy.data.materials.new("Hair")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    h = nt.nodes.new("ShaderNodeBsdfHairPrincipled")
    h.parametrization = "COLOR"
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "red"
    rnd = nt.nodes.new("ShaderNodeAttribute")
    rnd.attribute_name = "rand"
    info = nt.nodes.new("ShaderNodeHairInfo")
    pw = nt.nodes.new("ShaderNodeMath")
    pw.operation = "POWER"
    pw.inputs[1].default_value = 0.8
    nt.links.new(info.outputs["Intercept"], pw.inputs[0])
    # dyed streaks are per clump: threshold the (possibly interpolated) mask so it never smears pink
    thr = nt.nodes.new("ShaderNodeMapRange")
    thr.inputs["From Min"].default_value = 0.48
    thr.inputs["From Max"].default_value = 0.6
    nt.links.new(attr.outputs["Fac"], thr.inputs["Value"])
    tip = nt.nodes.new("ShaderNodeMath")
    tip.operation = "MULTIPLY"
    tip.use_clamp = True
    # only ~60 % of the red-masked clumps carry dye (the reference reads ~20 % streaks overall)
    sel = nt.nodes.new("ShaderNodeMath")
    sel.operation = "LESS_THAN"
    sel.inputs[1].default_value = 0.6
    nt.links.new(rnd.outputs["Fac"], sel.inputs[0])
    gate = nt.nodes.new("ShaderNodeMath")
    gate.operation = "MULTIPLY"
    nt.links.new(thr.outputs["Result"], gate.inputs[0])
    nt.links.new(sel.outputs[0], gate.inputs[1])
    nt.links.new(gate.outputs[0], tip.inputs[0])
    nt.links.new(pw.outputs[0], tip.inputs[1])
    # melanin parametrisation (physically based black hair; COLOR mode turns the TRT lobe pink on
    # near-black colours under bright light). Dyed strands = bleached (lower melanin) + red tint.
    h.parametrization = "MELANIN"
    mel = nt.nodes.new("ShaderNodeMix")
    mel.data_type = "FLOAT"
    mel.inputs["A"].default_value = 0.96
    mel.inputs["B"].default_value = 0.78
    nt.links.new(tip.outputs[0], mel.inputs["Factor"])
    jit = nt.nodes.new("ShaderNodeMath")
    jit.operation = "MULTIPLY_ADD"
    jit.inputs[1].default_value = 0.05
    nt.links.new(info.outputs["Random"], jit.inputs[0])
    nt.links.new(mel.outputs["Result"], jit.inputs[2])
    nt.links.new(jit.outputs[0], h.inputs["Melanin"])
    h.inputs["Melanin Redness"].default_value = 0.12
    tint = nt.nodes.new("ShaderNodeMix")
    tint.data_type = "RGBA"
    tint.inputs["A"].default_value = (1, 1, 1, 1)
    tint.inputs["B"].default_value = (0.8, 0.015, 0.05, 1)      # crimson dye
    nt.links.new(tip.outputs[0], tint.inputs["Factor"])
    nt.links.new(tint.outputs["Result"], h.inputs["Tint"])
    h.inputs["Roughness"].default_value = 0.36
    h.inputs["Radial Roughness"].default_value = 0.45
    h.inputs["Coat"].default_value = 0.0
    h.inputs["Random Roughness"].default_value = 0.2
    nt.links.new(info.outputs["Random"], h.inputs["Random"])
    nt.links.new(h.outputs[0], out.inputs[0])
    return mat


def lashes(target, eye_objs, n_upper=140, n_lower=60, name="Lashes", seed=3, head=None):
    """Upper and lower lashes along the measured lid contours: longest at the outer third,
    curling up (upper) / down (lower).

    head: the head mesh the landmarks belong to. Pass it whenever the head may be away from the
    origin: the lashes are then built in its frame and parented to it. Without it the landmarks are
    taken as world coordinates, which is only right for a head at the origin."""
    rng = np.random.default_rng(seed)
    to_frame = np.array(head.matrix_world.inverted()) if head is not None else np.eye(4)
    lids = {
        "r": ([33, 246, 161, 160, 159, 158, 157, 173, 133], [33, 7, 163, 144, 145, 153, 154, 155, 133]),
        "l": ([263, 466, 388, 387, 386, 385, 384, 398, 362], [263, 249, 390, 373, 374, 380, 381, 382, 362]),
    }
    strands = []
    for k, (up_ids, lo_ids) in lids.items():
        # eye centre in the landmarks' frame (world position: the eyes may be parented to the head)
        c = to_frame[:3, :3] @ np.array(eye_objs[k].matrix_world.translation) + to_frame[:3, 3]
        for ids, n, upper in ((up_ids, n_upper, True), (lo_ids, n_lower, False)):
            lid = target[ids]
            seg = np.cumsum(np.r_[0, np.linalg.norm(np.diff(lid, axis=0), axis=1)])
            for t in np.sort(rng.random(n)):
                s = t * seg[-1]
                p = np.array([np.interp(s, seg, lid[:, j]) for j in range(3)])
                outv = p - c
                outv[1] = 0
                outv /= np.linalg.norm(outv) + 1e-9
                # t=0 is the outer corner: lashes longest toward the outer third
                prof = np.exp(-((t - 0.3) / 0.35) ** 2)
                row = rng.integers(0, 3)                      # lashes grow in 2-3 staggered rows
                if upper:
                    Ls = (0.0052 + 0.0046 * prof) * rng.uniform(0.7, 1.15)
                    curl = np.array([0, -0.15, 1.0]) * rng.uniform(0.75, 1.25)
                else:
                    Ls = (0.0020 + 0.0018 * prof) * rng.uniform(0.7, 1.2)
                    curl = np.array([0, -0.2, -1.0]) * rng.uniform(0.7, 1.2)
                root = p + np.array([0, -0.0005 - 0.00025 * row, 0]) + outv * 0.0002 * (row - 1)
                pts = [root]
                # outer lashes sweep laterally, inner ones point straighter; per-lash azimuth jitter
                lat = np.array([outv[0], 0, 0]) * (0.45 * (1 - t)) if upper else np.zeros(3)
                d = np.array([0, -1.0, 0]) + outv * 0.25 + lat + curl * 0.2 + rng.normal(0, 0.12, 3)
                for i in range(1, 7):
                    d = d / np.linalg.norm(d) + curl * 0.22
                    pts.append(pts[-1] + d / np.linalg.norm(d) * Ls / 6)
                pts = np.array(pts)
                # clumps of 3-6 lashes share a tip region (mascara-like but subtle)
                csize = 3 + (int(t * 997) % 4)
                cid = int(t * n / csize)
                tc = min((cid + 0.5) * csize / n, 1.0)
                sc_ = tc * seg[-1]
                pc = np.array([np.interp(sc_, seg, lid[:, j]) for j in range(3)])
                w_ = np.linspace(0, rng.uniform(0.35, 0.7), 7)[:, None]
                pts = pts + (pc - p) * w_
                strands.append(pts)
    curves = bpy.data.hair_curves.new(name)
    curves.add_curves([7] * len(strands))
    curves.position_data.foreach_set("vector", np.concatenate(strands).astype(np.float32).ravel())
    rad = curves.attributes.get("radius") or curves.attributes.new("radius", "FLOAT", "POINT")
    radii = np.concatenate([np.linspace(0.00013 if s_[0][2] > 0 else 0.00008, 0.00002, 7) for s_ in strands]).astype(np.float32) if False else None
    up_flags = []
    for k_, (up_ids, lo_ids) in lids.items():
        up_flags += [True] * n_upper + [False] * n_lower
    radii = np.concatenate([np.linspace(0.00013 if f_ else 0.00007, 0.00002, 7) for f_ in up_flags]).astype(np.float32)
    rad.data.foreach_set("value", radii)
    ob = bpy.data.objects.new(name, curves)
    bpy.context.scene.collection.objects.link(ob)
    if head is not None:
        ob.parent = head
    return ob


BROWS = {   # MediaPipe face-mesh brow contours, lateral -> medial
    "r": ([70, 63, 105, 66, 107], [46, 53, 52, 65, 55]),
    "l": ([300, 293, 334, 296, 336], [276, 283, 282, 295, 285]),
}


def brows(target, head, n=520, name="Brows", seed=11, length=(0.0045, 0.0085)):
    """Strand eyebrows grown on the skin inside the measured brow region.

    Growth pattern (knowledge/face_study.md §6): the medial head points up and slightly out, the body
    sweeps laterally with upper hairs angled down and lower hairs angled up (they cross into the
    brow ridge), the tail points lateral-down. Hairs lie ~15 deg off the skin and curve back to it.
    """
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    rng = np.random.default_rng(seed)
    # The landmarks are in the head mesh's own frame, and so is the BVH: query and grow there, and
    # parent the brows to the head, so a moved, rotated or scaled head gets them in the right place.
    dg = bpy.context.evaluated_depsgraph_get()
    bvh = BVHTree.FromObject(head, dg)
    strands = []
    for k, (up_ids, lo_ids) in BROWS.items():
        up, lo = target[up_ids], target[lo_ids]
        s_up = np.r_[0, np.cumsum(np.linalg.norm(np.diff(up, axis=0), axis=1))]
        s_lo = np.r_[0, np.cumsum(np.linalg.norm(np.diff(lo, axis=0), axis=1))]
        lat = lo[0] - lo[-1]
        lat /= np.linalg.norm(lat)
        for _ in range(n):
            u = rng.random() ** 0.85                            # denser toward the medial head
            v = rng.random()
            a = np.array([np.interp(u * s_up[-1], s_up, up[:, j]) for j in range(3)])
            b = np.array([np.interp(u * s_lo[-1], s_lo, lo[:, j]) for j in range(3)])
            # brow is thinner at the tail
            vv = 0.5 + (v - 0.5) * (0.55 + 0.45 * u)
            p = b + (a - b) * vv
            loc, nrm, _, _ = bvh.find_nearest(Vector(p))
            if loc is None:
                continue
            loc = np.array(loc)
            nrm = np.array(nrm.normalized())
            upv = np.array([0, 0, 1.0])
            if u > 0.82:                                        # head: up, slightly lateral
                d = upv * 1.0 + lat * 0.35
            elif u < 0.3:                                       # tail: lateral, down
                d = lat * 1.0 - upv * 0.35
            else:                                               # body: lateral, rows converge
                d = lat * 1.0 + upv * (0.45 - 0.9 * v)
            d = d + rng.normal(0, 0.12, 3)
            d = d - nrm * (d @ nrm)
            d /= np.linalg.norm(d) + 1e-9
            d = d * np.cos(0.27) + nrm * np.sin(0.27)
            L = rng.uniform(*length) * (0.75 if u > 0.82 else 1.0)
            pts = [loc - nrm * 0.0002]
            for _i in range(5):
                d = d - nrm * 0.14
                d /= np.linalg.norm(d)
                pts.append(pts[-1] + d * L / 5)
            strands.append(np.array(pts))
    curves = bpy.data.hair_curves.new(name)
    curves.add_curves([6] * len(strands))
    curves.position_data.foreach_set("vector", np.concatenate(strands).astype(np.float32).ravel())
    rad = curves.attributes.get("radius") or curves.attributes.new("radius", "FLOAT", "POINT")
    rad.data.foreach_set("value", np.tile(np.linspace(0.00005, 0.000015, 6), len(strands)).astype(np.float32))
    ob = bpy.data.objects.new(name, curves)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = head
    return ob


def fine_hair_material(name="FineHair", melanin=0.85, redness=0.35, roughness=0.42):
    """Principled Hair (melanin) for brows/lashes: no dye mask, no tip fade."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    h = nt.nodes.new("ShaderNodeBsdfHairPrincipled")
    try:
        h.parametrization = "MELANIN"
    except (AttributeError, TypeError):
        pass
    info = nt.nodes.new("ShaderNodeHairInfo")
    h.inputs["Melanin"].default_value = melanin
    h.inputs["Melanin Redness"].default_value = redness
    h.inputs["Roughness"].default_value = roughness
    h.inputs["Random Color"].default_value = 0.1
    nt.links.new(info.outputs["Random"], h.inputs["Random"])
    nt.links.new(h.outputs[0], out.inputs[0])
    return mat
