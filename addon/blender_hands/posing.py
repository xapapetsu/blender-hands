"""Pose tests for garments (7F): rig the body from its landmarks, animate A-pose -> target pose, and
re-simulate every worn garment from its finished (sewn, settled) state against the moving body.

Pipeline
1. rig_body: an armature built from measure_body landmarks (pelvis, spine, chest, neck, head, upper
   arm / forearm / hand, thigh / shin / foot) and smooth region-aware weights computed from the
   landmark parameterisation (arm arc parameter, leg side and height). Heat weighting is not used: the
   body mesh is not manifold (eyes, mouth) and bone heat fails silently on such meshes.
2. pose_test: every garment gets the body's weights by nearest body vertex + an Armature modifier
   (so pinned regions follow the skeleton), then a Cloth modifier pinned at its support (waistband for
   bottoms, neckline/shoulders for tops, straps for dresses) and colliding with the posed body. The
   rest of the cloth is free: knees and elbows buckle, hems swing. Sewn-on parts (bands, buttons, zips,
   patches) follow the simulated cloth by Surface Deform.
3. The pose is keyed over `frames_in` frames and held for `settle`; the last frame is the result.
"""
import math

import bpy
import numpy as np
from mathutils import Matrix, Vector

from .ops import _obj, command
from . import clothing as CL

RIG = "BH_Rig"

# target poses: bone -> (axis in body space, degrees). Axes: x = body left/right, y = front/back,
# z = up. Sign conventions are resolved per side in _pose_rotations (mirror for R).
# target poses: bone -> list of (motion, degrees), composed in order, relative to the parent.
# Motions: flex/knee/ankle/bend (sagittal), swing (arm forward/back), abduct (arm out/up; negative
# brings the A-pose arm down to the side), elbow, twist (about vertical).
# Round-7 rig review ("bad rigging"): the first poses kept the A-pose arms, lifted the front foot
# off the floor (a kick, not a step) and had no counter-motion. These are contact poses with the
# arms down, feet planted, and the opposite arm swinging.
# "aim": point the bone at a body-space direction (out, forward, up) from wherever its rest pose
# has it. This body's A-pose arms point 53 % forward, so a fixed adduction left them reaching
# forward (rig audit); aiming is independent of the rest pose.
ARMS_DOWN = [("aim", (0.2, 0.06, -1.0))]
FORE_DOWN = [("aim", (0.1, 0.22, -1.0))]          # the rest pose has ~50 deg of elbow bend
POSES = {
    "a_pose": {},
    "relaxed": {"upper_arm_L": ARMS_DOWN, "upper_arm_R": ARMS_DOWN,
                "forearm_L": FORE_DOWN, "forearm_R": FORE_DOWN},
    "walk": {"thigh_L": [("flex", 20)], "shin_L": [("knee", 4)], "foot_L": [("ankle", -8)],
             "thigh_R": [("flex", -16)], "shin_R": [("knee", 14)], "foot_R": [("ankle", 18)],
             "upper_arm_L": ARMS_DOWN + [("swing", -16)], "upper_arm_R": ARMS_DOWN + [("swing", 18)],
             "forearm_L": [("aim", (0.08, 0.15, -1.0))], "forearm_R": [("aim", (0.08, 0.45, -1.0))],
             "pelvis": [("twist", 5)], "chest": [("twist", -7)]},
    "arm_raise": {"upper_arm_L": [("aim", (1.0, 0.12, 0.45))], "upper_arm_R": [("aim", (1.0, 0.12, 0.45))],
                  "forearm_L": [("aim", (1.0, 0.18, 0.6))], "forearm_R": [("aim", (1.0, 0.18, 0.6))]},
    "reach": {"upper_arm_R": [("aim", (0.12, 1.0, 0.05))], "forearm_R": [("aim", (0.05, 1.0, 0.08))],
              "upper_arm_L": ARMS_DOWN, "forearm_L": FORE_DOWN, "chest": [("twist", 12)],
              "spine": [("bend", 6)]},
    "sit": {"thigh_L": [("flex", 86)], "thigh_R": [("flex", 86)], "shin_L": [("knee", 86)],
            "shin_R": [("knee", 86)], "upper_arm_L": ARMS_DOWN + [("swing", 18)],
            "upper_arm_R": ARMS_DOWN + [("swing", 18)], "forearm_L": [("aim", (0.0, 1.0, -0.35))],
            "forearm_R": [("aim", (0.0, 1.0, -0.35))], "spine": [("bend", 4)]},
    "crouch": {"thigh_L": [("flex", 95)], "thigh_R": [("flex", 95)], "shin_L": [("knee", 118)],
               "shin_R": [("knee", 118)], "foot_L": [("ankle", 23)], "foot_R": [("ankle", 23)],
               "spine": [("bend", 22)], "chest": [("bend", 10)],
               "upper_arm_L": [("aim", (0.2, 0.75, -0.6))], "upper_arm_R": [("aim", (0.2, 0.75, -0.6))],
               "forearm_L": [("aim", (0.0, 1.0, 0.0))], "forearm_R": [("aim", (0.0, 1.0, 0.0))]},
}


def _body_pts(body_obj):
    # always measure the REST body: with the armature live, a posed body (arms raised) broke
    # measure_body and silently skewed every landmark-based step after posing
    am = body_obj.modifiers.get("BH_Armature")
    was = am.show_viewport if am else None
    if am:
        am.show_viewport = False
    try:
        with CL._NoMask(body_obj):
            P = CL._world_verts(body_obj)
            m = CL.measure_body(P)
    finally:
        if am:
            am.show_viewport = was
    is_arm, t_arm = CL.arm_param(P, m)
    return P, m, is_arm, t_arm


def _joints(P, m, is_arm):
    """Joint positions (world) from landmarks + slice centres."""
    cx = m["cx"]
    J = {}
    def slice_c(z, side=0, band=0.015):
        sel = (np.abs(P[:, 2] - z) < band) & ~is_arm
        if side:
            sel &= np.sign(P[:, 0] - cx) == side
        Q = P[sel]
        return Q.mean(0) if len(Q) else np.array([cx, 0.0, z])
    pel = slice_c(m["hip"])
    J["pelvis"] = np.array([cx, pel[1], m["crotch"] + 0.06])
    J["spine"] = np.array([cx, slice_c(m["waist"])[1], m["waist"]])
    J["chest"] = np.array([cx, slice_c(m["bust"])[1], m["underbust"]])
    J["neck"] = np.array([cx, slice_c(m["neck"])[1], m["shoulder"] - 0.01])
    J["head"] = np.array([cx, slice_c(m["neck"])[1], m["neck"] + 0.02])
    J["head_top"] = np.array([cx, J["head"][1], m["top"]])
    for sd, k in ((1, "L"), (-1, "R")):
        a = m["arms"][k]
        s0, d, L = np.array(a["shoulder"]), np.array(a["dir"]), a["length"]
        cl = np.array(a.get("centerline")) if a.get("centerline") is not None else None
        def on_arm(t):
            if cl is not None and len(cl) > 2:
                tt = np.linspace(0, L, len(cl))
                return np.array([np.interp(t, tt, cl[:, i]) for i in range(3)])
            return s0 + d * t
        J[f"shoulder_{k}"] = s0
        J[f"elbow_{k}"] = on_arm(a["elbow_t"])
        J[f"wrist_{k}"] = on_arm(a["wrist_t"])
        J[f"hand_{k}"] = on_arm(min(L, a["wrist_t"] + 0.08))
        hipj = slice_c(m["crotch"] + 0.02, sd)
        J[f"hip_{k}"] = np.array([hipj[0], hipj[1], m["crotch"] + 0.07])
        J[f"knee_{k}"] = slice_c(m["knee"], sd)
        J[f"ankle_{k}"] = slice_c(m["ankle"] - 0.04, sd)
        # toe joint = ball of the foot: 70 % of the way from the ankle to the toe tip, at sole height
        sole = P[(P[:, 2] < m["floor"] + 0.03) & (np.sign(P[:, 0] - cx) == sd)]
        if len(sole):
            ay = J[f"ankle_{k}"][1]
            tip = sole[np.argmax(np.abs(sole[:, 1] - ay))]
            J[f"toe_{k}"] = np.array([J[f"ankle_{k}"][0] + 0.7 * (tip[0] - J[f"ankle_{k}"][0]),
                                      ay + 0.7 * (tip[1] - ay), m["floor"] + 0.025])
        else:
            J[f"toe_{k}"] = J[f"ankle_{k}"] + np.array([0, 0.0, -0.05])
    return J


def _facing(P, m, J, body_obj=None):
    """+1 if the body faces +y, -1 if it faces -y. Primary: the toes reach forward of the ankles.
    Cross-check: the eyes sit in the front half of the head. (Rig audit: the earlier test used
    measure_body's front_y_bust, which is a distance, not a signed position -> +1 on a body facing
    -y, which mirrored every sagittal motion: hips flexed backward, knees bent forward, elbows
    hyperextended.)"""
    feet = P[P[:, 2] < m["floor"] + 0.02]
    ank = P[np.abs(P[:, 2] - (m["ankle"] - 0.04)) < 0.01]
    toe_dir = 0.0
    if len(feet) and len(ank):
        ext = feet[:, 1]
        # the far end of the foot from the ankle is the toe tip
        lo, hi = ext.min() - ank[:, 1].mean(), ext.max() - ank[:, 1].mean()
        toe_dir = -1.0 if abs(lo) > abs(hi) else 1.0
    eye_dir = 0.0
    eyes = [o for o in bpy.data.objects if o.type == "MESH" and o.name.lower().startswith("eye")]
    if eyes:
        E = np.array([e.matrix_world @ v.co for e in eyes for v in e.data.vertices])
        head = P[P[:, 2] > m["neck"] + 0.04]
        eye_dir = float(np.sign(E[:, 1].mean() - head[:, 1].mean()))
    if toe_dir and eye_dir and toe_dir != eye_dir:
        print("[posing] facing: toes and eyes disagree; using the eyes")
        return eye_dir
    return toe_dir or eye_dir or 1.0


BONES = [  # name, head joint, tail joint, parent
    ("pelvis", "pelvis", "spine", None), ("spine", "spine", "chest", "pelvis"), ("chest", "chest", "neck", "spine"),
    ("neck", "neck", "head", "chest"), ("head", "head", "head_top", "neck"),
] + [b for k in ("L", "R") for b in [
    (f"upper_arm_{k}", f"shoulder_{k}", f"elbow_{k}", "chest"), (f"forearm_{k}", f"elbow_{k}", f"wrist_{k}", f"upper_arm_{k}"),
    (f"hand_{k}", f"wrist_{k}", f"hand_{k}", f"forearm_{k}"),
    (f"thigh_{k}", f"hip_{k}", f"knee_{k}", "pelvis"), (f"shin_{k}", f"knee_{k}", f"ankle_{k}", f"thigh_{k}"),
    (f"foot_{k}", f"ankle_{k}", f"toe_{k}", f"shin_{k}")]]


def _smooth(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _weights(P, m, is_arm, t_arm, J):
    """Region-aware smooth weights (n_verts x n_bones)."""
    names = [b[0] for b in BONES]
    W = np.zeros((len(P), len(names)))
    ix = {n: i for i, n in enumerate(names)}
    z, cx = P[:, 2], m["cx"]
    side = np.sign(P[:, 0] - cx)
    # torso chain by height
    zp, zs, zc, zn, zh = J["pelvis"][2], J["spine"][2], J["chest"][2], J["neck"][2], J["head"][2]
    def ramp(a, b):
        return _smooth((z - a) / max(b - a, 1e-6))
    torso = ~is_arm
    w_head = ramp(zn + 0.01, zh + 0.02)
    w_neck = ramp(zc + 0.05, zn + 0.01) * (1 - w_head)
    w_chest = ramp(zs + 0.02, zc + 0.03) * (1 - w_neck - w_head)
    w_spine = ramp(zp + 0.02, zs + 0.02) * (1 - w_chest - w_neck - w_head)
    w_pelvis = 1 - w_spine - w_chest - w_neck - w_head
    for n, w in (("head", w_head), ("neck", w_neck), ("chest", w_chest), ("spine", w_spine), ("pelvis", w_pelvis)):
        W[:, ix[n]] = np.where(torso, np.clip(w, 0, 1), 0)
    # legs (rig audit: height bands left the top 12 cm of the thigh half on the pelvis, which bulged
    # into a blob at 85-95 deg of hip flexion). Now measured ALONG each leg bone, with an asymmetric
    # hip blend: short in front (the groin creases), longer behind (the buttock stretches over the
    # hip), and a soft left/right split across the crotch.
    front_v = np.array([0.0, float(np.sign(J["toe_L"][1] - J["ankle_L"][1]) or -1.0), 0.0])
    for sd, k in ((1, "L"), (-1, "R")):
        hp, kn, an = J[f"hip_{k}"], J[f"knee_{k}"], J[f"ankle_{k}"]
        d_t = (kn - hp) / np.linalg.norm(kn - hp)
        d_s = (an - kn) / np.linalg.norm(an - kn)
        s_h = (P - hp) @ d_t                                  # metres down the thigh from the hip joint
        in_front = (P - hp) @ front_v > 0
        g_front = _smooth((s_h + 0.035) / 0.06)
        g_back = _smooth((s_h + 0.005) / 0.13)
        g_leg = np.where(in_front, g_front, g_back)
        xr = (P[:, 0] - cx) * sd                              # >0 on this leg's side
        g_side = _smooth(xr / 0.03 + 0.5)
        g_leg = g_leg * g_side * (z < m["waist"])
        s_k = (P - kn) @ d_s                                  # metres down the shin from the knee
        w_foot = 1 - _smooth((z - (an[2] - 0.02)) / 0.045)
        w_shin = _smooth((s_k + 0.035) / 0.07) * (1 - w_foot)
        w_thigh = 1 - w_shin - w_foot
        leg = torso
        for n, w in ((f"thigh_{k}", w_thigh), (f"shin_{k}", w_shin), (f"foot_{k}", w_foot)):
            W[:, ix[n]] += np.where(leg, w * g_leg, 0)
        for n in ("pelvis", "spine", "chest", "neck", "head"):
            W[:, ix[n]] = np.where(leg, W[:, ix[n]] * (1 - g_leg), W[:, ix[n]])
    # arms: arc parameter along the arm
    for sd, k in ((1, "L"), (-1, "R")):
        a = m["arms"][k]
        arm = is_arm & (side == sd)
        t = t_arm
        w_sh = 1 - _smooth(t / 0.05)                         # shoulder: share with the chest
        w_hand = _smooth((t - (a["wrist_t"] - 0.015)) / 0.03)
        w_fore = _smooth((t - (a["elbow_t"] - 0.03)) / 0.06) * (1 - w_hand)
        w_up = 1 - w_fore - w_hand
        W[:, ix[f"upper_arm_{k}"]] += np.where(arm, w_up * (1 - 0.5 * w_sh), 0)
        W[:, ix["chest"]] += np.where(arm, w_up * 0.5 * w_sh, 0)
        W[:, ix[f"forearm_{k}"]] += np.where(arm, w_fore, 0)
        W[:, ix[f"hand_{k}"]] += np.where(arm, w_hand, 0)
    # shoulder cap: torso verts around the shoulder joint follow the upper arm partly, or the
    # deltoid stays behind as a flap when the arm is raised (rig test 1)
    for sd, k in ((1, "L"), (-1, "R")):
        d = np.linalg.norm(P - J[f"shoulder_{k}"], axis=1)
        near = (~is_arm) & (side == sd) & (z > J["chest"][2])
        w_s = np.where(near, 0.6 * (1 - _smooth((d - 0.02) / 0.07)), 0.0)
        W[:, ix[f"upper_arm_{k}"]] += w_s
        W[:, ix["chest"]] *= 1 - 0.5 * w_s
    W = np.clip(W, 0, None)
    s = W.sum(1, keepdims=True)
    W = np.where(s > 1e-6, W / np.maximum(s, 1e-9), 0)
    W[s[:, 0] <= 1e-6, ix["chest"]] = 1.0
    return W


def _assign_groups(ob, W, idx=None):
    names = [b[0] for b in BONES]
    for j, n in enumerate(names):
        vg = ob.vertex_groups.get(n) or ob.vertex_groups.new(name=n)
        col = W[:, j]
        nz = np.nonzero(col > 1e-3)[0]
        for i in nz:
            vg.add([int(i if idx is None else idx[i])], float(col[i]), "REPLACE")


@command(mutates=True)
def rig_body(body="Head"):
    """Build BH_Rig from the body's landmarks, weight the body, add an Armature modifier."""
    body_obj = _obj(body)
    P, m, is_arm, t_arm = _body_pts(body_obj)
    J = _joints(P, m, is_arm)
    front = _facing(P, m, J, body_obj)
    old = bpy.data.objects.get(RIG)
    if old:
        bpy.data.objects.remove(old)
    arm_d = bpy.data.armatures.new(RIG)
    rig = bpy.data.objects.new(RIG, arm_d)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_d.edit_bones
    for n, h, t, par in BONES:
        b = eb.new(n)
        b.head, b.tail = Vector(J[h]), Vector(J[t])
        if (b.tail - b.head).length < 0.01:
            b.tail = b.head + Vector((0, 0, 0.03))
        b.use_deform = True
        if par:
            b.parent = eb[par]
    bpy.ops.object.mode_set(mode="OBJECT")
    W = _weights(P, m, is_arm, t_arm, J)
    for vg in [g for g in body_obj.vertex_groups if g.name in {b[0] for b in BONES}]:
        body_obj.vertex_groups.remove(vg)
    _assign_groups(body_obj, W)
    md = body_obj.modifiers.get("BH_Armature") or body_obj.modifiers.new("BH_Armature", "ARMATURE")
    md.object = rig
    import os as _os
    md.use_deform_preserve_volume = _os.environ.get("BH_DQ", "1") == "1"
    # armature first (before masks / subdivision)
    body_obj.modifiers.move(body_obj.modifiers.find("BH_Armature"), 0)
    rig["bh_joints"] = {k: list(map(float, v)) for k, v in J.items()}
    rig["bh_front_sign"] = front
    return {"rig": rig.name, "bones": len(BONES), "weighted_verts": int((W.sum(1) > 0).sum())}


def _axis(name, kind, front):
    """(world axis, angle sign) for a joint motion. Sagittal motions rotate about the left-right
    axis X; with the body facing +y, +angle about +X swings a down-pointing limb forward."""
    sd = 1 if name.endswith("_L") else -1
    X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))
    # a +angle about +X swings a DOWN-pointing bone toward +y and an UP-pointing bone toward -y:
    # limb flexion (thigh, arm, forearm) and trunk flexion (spine/chest bend) need opposite signs
    if kind in ("flex", "swing", "elbow"):
        return X, front
    if kind == "bend":
        return X, -front
    if kind in ("knee",):
        return X, -front
    if kind == "ankle":
        return X, front
    if kind == "abduct":           # away from the body toward overhead: about the front axis
        return Y, -sd
    if kind == "twist":
        return Z, 1.0
    return X, front


@command(mutates=True)
def pose_rig(pose="walk", frame=30, rest_frame=1):
    """Key the rig: rest pose at rest_frame, target pose at frame."""
    rig = bpy.data.objects.get(RIG)
    if rig is None:
        raise ValueError(f"no rig '{RIG}' in the scene: build one with rig_body first")
    if pose not in POSES:
        raise ValueError(f"unknown pose '{pose}' (poses: {sorted(POSES)})")
    spec = POSES[pose]
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="POSE")
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.keyframe_insert("rotation_quaternion", frame=rest_frame)
    front = float(rig.get("bh_front_sign", 1.0))
    from mathutils import Quaternion
    # process parent-first, tracking each bone's world (rest-frame) rotation Dw. A motion about a
    # rest-frame axis is relative to the parent; an "aim" is absolute: rel = Dw_p^-1 R(Dw_p u -> t) Dw_p
    Dw = {}
    for bn, _h, _t, par in BONES:
        motions = spec.get(bn, [])
        if isinstance(motions, tuple):
            motions = [motions]
        Dp = Dw.get(par, Quaternion()) if par else Quaternion()
        pb = rig.pose.bones[bn]
        rel = Quaternion()
        for kind, deg in motions:
            if kind == "aim":
                sd_ = 1.0 if bn.endswith("_L") else -1.0 if bn.endswith("_R") else 0.0
                tgt = Vector((deg[0] * sd_, deg[1] * front, deg[2])).normalized()
                u = (pb.bone.tail_local - pb.bone.head_local).normalized()
                cur = (Dp @ rel) @ u                      # where the bone points now
                rel = Dp.inverted() @ cur.rotation_difference(tgt) @ (Dp @ rel)
                continue
            ax, sgn = _axis(bn, kind, front)
            if kind == "elbow" and pb.parent:
                u = (pb.parent.bone.tail_local - pb.parent.bone.head_local).normalized()
                f = Vector((0, front, 0))
                ax = u.cross(f).normalized()
                v = pb.bone.tail_local - pb.bone.head_local
                sgn = 1.0 if ((Quaternion(ax, 0.1) @ v) - v).dot(f) > 0 else -1.0
            rel = Quaternion(ax, math.radians(deg) * sgn) @ rel
        Dw[bn] = Dp @ rel
        if bn in spec:
            Rb = pb.bone.matrix_local.to_3x3().to_quaternion()
            pb.rotation_quaternion = Rb.inverted() @ rel @ Rb
            pb.keyframe_insert("rotation_quaternion", frame=frame)
    bpy.ops.object.mode_set(mode="OBJECT")
    return {"pose": pose, "bones": list(spec)}


def _ground(rig, body_obj, m, frame):
    """Lower (or raise) the pelvis so the lowest foot point stays on the floor in the target pose
    (a crouch otherwise floats with the feet in the air)."""
    sc = bpy.context.scene
    sc.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body_obj.evaluated_get(dg)
    me = ev.to_mesh()
    M = np.array(body_obj.matrix_world)
    Z = (np.array([v.co[:] for v in me.vertices]) @ M[:3, :3].T + M[:3, 3])[:, 2]
    ev.to_mesh_clear()
    dz = m["floor"] - float(Z.min())
    if abs(dz) < 0.005:
        return 0.0
    pb = rig.pose.bones["pelvis"]
    R = pb.bone.matrix_local.to_3x3()
    cur = pb.location.copy()                # keyed offset at this frame (re-grounding accumulates)
    pb.location = (0, 0, 0)
    pb.keyframe_insert("location", frame=1)
    sc.frame_set(frame)
    pb.location = cur + R.inverted() @ Vector((0, 0, dz))
    pb.keyframe_insert("location", frame=frame)
    sc.frame_set(1)
    return dz


def _remask_shells(body_obj, shells, reach=0.006):
    from mathutils.bvhtree import BVHTree
    import bmesh
    dg = bpy.context.evaluated_depsgraph_get()
    bm = bmesh.new()
    for o in shells:
        ev = o.evaluated_get(dg)
        t = bmesh.new()
        t.from_mesh(ev.to_mesh())
        ev.to_mesh_clear()
        t.transform(o.matrix_world)
        me_t = bpy.data.meshes.new("_tmp_sh")
        t.to_mesh(me_t)
        t.free()
        bm.from_mesh(me_t)
        bpy.data.meshes.remove(me_t)
    tree = BVHTree.FromBMesh(bm)
    # shell boundary (open edges): skin within 12 mm of an edge stays visible, or the mask cut
    # jagged holes along the bra and waistband edges (athletic crouch)
    # (open edges of the BASE meshes: the solidified evaluated shell has no open edges at all)
    bl = []
    for o in shells:
        Mo = o.matrix_world
        cnt = {}
        for poly in o.data.polygons:
            for ek in poly.edge_keys:
                cnt[ek] = cnt.get(ek, 0) + 1
        for (a_, b_), c_ in cnt.items():
            if c_ == 1:
                bl.append(((Mo @ o.data.vertices[a_].co) + (Mo @ o.data.vertices[b_].co))[:])
    bnd = np.array(bl) * 0.5 if bl else np.zeros((0, 3))
    bm.free()
    from scipy.spatial import cKDTree
    btree = cKDTree(bnd) if len(bnd) else None
    Mw = body_obj.matrix_world
    cov = []
    for v in body_obj.data.vertices:
        pw = Mw @ v.co
        loc, nrm, idx, d = tree.find_nearest(pw, reach)
        if loc is not None:
            if btree is not None and btree.query(pw[:])[0] < 0.012:
                continue
            cov.append(v.index)
    vg = body_obj.vertex_groups.get("bh_shell_cover") or body_obj.vertex_groups.new(name="bh_shell_cover")
    vg.remove(list(range(len(body_obj.data.vertices))))
    vg.add(cov, 1.0, "REPLACE")
    mk = body_obj.modifiers.get("BH_ShellMask") or body_obj.modifiers.new("BH_ShellMask", "MASK")
    mk.vertex_group = "bh_shell_cover"
    mk.invert_vertex_group = True
    return len(cov)


def _foot_lows(rig, body_obj, frame):
    sc = bpy.context.scene
    sc.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body_obj.evaluated_get(dg)
    me = ev.to_mesh()
    M = np.array(body_obj.matrix_world)
    P = np.array([v.co[:] for v in me.vertices]) @ M[:3, :3].T + M[:3, 3]
    ev.to_mesh_clear()
    out = {}
    for k in "LR":
        a = np.array(rig.pose.bones[f"foot_{k}"].head)
        sel = (np.linalg.norm(P - a, axis=1) < 0.16) & (P[:, 2] < a[2] + 0.02)
        out[k] = float(P[sel, 2].min()) if sel.any() else None
    return out


def _contact_solve(rig, body_obj, m, frame, tol=0.004, iters=3):
    """Per-leg ground contact: a foot that floats above the floor after pelvis grounding (this body's
    legs differ by 1-2 cm in deep flexion; the walk's front heel floated 12 mm) gets a small thigh
    rotation that brings it down, solved by a secant step on the measured foot height."""
    from mathutils import Quaternion
    front = float(rig.get("bh_front_sign", 1.0))
    fixes = {}
    for k in "LR":
        pb = rig.pose.bones[f"thigh_{k}"]
        Rb = pb.bone.matrix_local.to_3x3().to_quaternion()
        total = 0.0
        for _ in range(iters):
            z0 = _foot_lows(rig, body_obj, frame)[k]
            if z0 is None:
                break
            dz = z0 - m["floor"]
            if dz <= tol:
                break
            # probe: +1.5 deg of flexion, measure the change in foot height
            q0 = pb.rotation_quaternion.copy()
            probe = math.radians(1.5)
            for sgn in (1.0, -1.0):
                dq = Rb.inverted() @ Quaternion(Vector((1, 0, 0)), probe * front * sgn) @ Rb
                pb.rotation_quaternion = q0 @ dq
                pb.keyframe_insert("rotation_quaternion", frame=frame)
                z1 = _foot_lows(rig, body_obj, frame)[k]
                if z1 < z0:
                    break
            slope = (z1 - z0) / probe
            if slope >= -1e-4:
                pb.rotation_quaternion = q0
                pb.keyframe_insert("rotation_quaternion", frame=frame)
                break
            step = float(np.clip(-dz / slope, 0, math.radians(8)))
            dq = Rb.inverted() @ Quaternion(Vector((1, 0, 0)), step * front * sgn) @ Rb
            pb.rotation_quaternion = q0 @ dq
            pb.keyframe_insert("rotation_quaternion", frame=frame)
            total += math.degrees(step) * sgn
        fixes[k] = round(total, 2)
    # contact may now be below the floor on the other foot: re-ground
    _ground(rig, body_obj, m, frame)
    return fixes


def _make_seat(rig, body_obj, m, frame):
    """A stool under the seated body: top just under the posed thighs/buttocks, rising from below the
    floor during the pose ramp (a static seat would cut through the standing legs at frame 1).
    Without it a seated garment hangs from the lap into empty space (pose test: dress sit)."""
    sc = bpy.context.scene
    sc.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body_obj.evaluated_get(dg)
    me = ev.to_mesh()
    M = np.array(body_obj.matrix_world)
    P = np.array([v.co[:] for v in me.vertices]) @ M[:3, :3].T + M[:3, 3]
    ev.to_mesh_clear()
    front = float(rig.get("bh_front_sign", 1.0))
    hip = np.array(rig.pose.bones["thigh_L"].head)
    kneeL, kneeR = np.array(rig.pose.bones["shin_L"].head), np.array(rig.pose.bones["shin_R"].head)
    fwd = lambda v: v[..., 1] * front
    y0, y1 = fwd(hip) - 0.16, min(fwd(kneeL), fwd(kneeR)) - 0.07
    sel = (fwd(P) > y0) & (fwd(P) < y1) & (np.abs(P[:, 0] - m["cx"]) < 0.22) & (P[:, 2] < hip[2])
    top = float(P[sel, 2].min()) - 0.002 if sel.any() else hip[2] - 0.08
    h = top - m["floor"]
    # absolute box geometry, object at the origin: only the rise is animated (an operator-added cube
    # landed 1.2 m below the floor -- cursor/active-object context in pose mode)
    import bmesh
    me_s = bpy.data.meshes.new("BH_Seat")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    yc = front * (y0 + y1) / 2
    for v in bm.verts:
        v.co = Vector((m["cx"] + v.co.x * 0.46, yc + v.co.y * (abs(y1 - y0) + 0.08), m["floor"] + (v.co.z + 0.5) * h))
    bm.to_mesh(me_s)
    bm.free()
    st = bpy.data.objects.new("BH_Seat", me_s)
    sc.collection.objects.link(st)
    bv = st.modifiers.new("Bevel", "BEVEL")
    bv.width, bv.segments = 0.012, 3
    st.modifiers.new("Collision", "COLLISION")
    st.collision.thickness_outer = 0.004
    st.collision.cloth_friction = 8.0
    mat = bpy.data.materials.new("BH_Seat_mat")
    mat.use_nodes = True
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.08, 0.08, 0.09, 1)
    mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.6
    st.data.materials.append(mat)
    st.location.z = -h
    st.keyframe_insert("location", frame=1)
    st.location.z = 0.0
    st.keyframe_insert("location", frame=frame)
    sc.frame_set(1)
    return {"top_mm": round(h * 1000), "depth_mm": round((y1 - y0) * 1000)}


def _support(ob, body_obj, m):
    """Pin weights: where the garment hangs from."""
    X = np.array([v.co[:] for v in ob.data.vertices]) @ np.array(ob.matrix_world)[:3, :3].T + np.array(ob.matrix_world)[:3, 3]
    z = X[:, 2]
    top = z.max()
    if top < m["waist"] + 0.06:                       # bottoms: waistband
        w = _smooth((z - (top - 0.045)) / 0.02)
    else:                                              # tops / dresses: shoulders + neckline
        x = np.abs(X[:, 0] - m["cx"])
        w = _smooth((z - (m["shoulder"] - 0.03)) / 0.025) * (x < 0.14)
    return w


CARRY_GOAL = 0.7          # sleeve goal while the pose is keyed in (see F028)
CARRY_RELEASE = 0.26      # pin_stiffness after the settle: 0.7 x 0.26 = 0.18, the old holding force


@command(mutates=True)
def pose_test(body="Head", pose="walk", frames_in=30, settle=25, quality=8):
    """Rig (if needed), pose, and re-simulate every garment on the body. Returns timings."""
    import time
    from . import patterns as PT
    t0 = time.time()
    body_obj = _obj(body)
    if RIG not in bpy.data.objects:
        rig_body(body)
    rig = bpy.data.objects[RIG]
    P, m, is_arm, t_arm = _body_pts(body_obj)
    J_rest = _joints(P, m, is_arm)
    # front sign: the bust is in front of the spine
    for md in body_obj.modifiers:                 # feet are masked under shoes: unmask first
        if md.type == "MASK":
            md.show_viewport = False
    pose_rig(pose, frame=1 + frames_in)
    grounded = _ground(rig, body_obj, m, 1 + frames_in)
    contact_fix = _contact_solve(rig, body_obj, m, 1 + frames_in) if pose not in ("a_pose",) else {}
    seat = _make_seat(rig, body_obj, m, 1 + frames_in) if pose == "sit" else None
    W_body = None
    names = [b[0] for b in BONES]
    W_body = np.zeros((len(body_obj.data.vertices), len(names)))
    gi = {body_obj.vertex_groups[n].index: j for j, n in enumerate(names)}
    for v in body_obj.data.vertices:
        for g in v.groups:
            j = gi.get(g.group)
            if j is not None:
                W_body[v.index, j] = g.weight
    from scipy.spatial import cKDTree
    tree = cKDTree(P)
    # shoes carry bh_garment too: they are rigid followers, never cloth or "tight garments" (a shoe
    # upper classified as both was skinned twice and sank 19 cm into the floor)
    worn = [o for o in bpy.data.objects if o.type == "MESH" and o.get("bh_garment") == body_obj.name
            and not o.name.startswith("Shoe")]
    # skin-tight shells (garment(kind) fitted path: leggings, bras, swim, socks) move with the skin:
    # skinned, not simulated (a 30k-vertex shell cloth pass took > 13 min for no visible gain)
    shells = [o for o in worn if o.get("bh_kind") and CL.KIND_DEFAULTS.get(o["bh_kind"], {}).get("path") == "fitted"]
    # skin-tight PATTERN garments (skinny stretch jeans: median stand-off < 8 mm) are skinned too:
    # simulated, they could not stretch over a 95/118 deg squat and the seat and knees broke through
    # (re-run 3 even at the build's real stiffness). Tight wovens/knits follow the skin in reality.
    from scipy.spatial import cKDTree as _K0
    _bt = _K0(P)
    def _tight(o):
        Mo = np.array(o.matrix_world)
        Xo = np.array([v.co[:] for v in o.data.vertices]) @ Mo[:3, :3].T + Mo[:3, 3]
        return float(np.median(_bt.query(Xo)[0])) < 0.008
    shell_parts = [o for o in bpy.data.objects if o.type == "MESH" and o.parent in shells]
    tight_g = [o for o in worn if o not in shells and _tight(o)]
    shells = shells + tight_g
    shell_parts = shell_parts + [o for o in bpy.data.objects if o.type == "MESH" and o.parent in tight_g]
    garments = [o for o in worn if o not in shells]
    # drawcords are curves: as curves nothing carries them; as meshes they follow like any part (7E)
    for o in [o for o in bpy.data.objects if o.type == "CURVE" and o.parent in garments]:
        with bpy.context.temp_override(object=o, active_object=o, selected_objects=[o]):
            try:
                bpy.ops.object.convert(target="MESH")
            except RuntimeError:
                pass
    parts = [o for o in bpy.data.objects if o.type == "MESH" and o.parent in garments]
    # shoe laces are curves: convert to meshes so they can be skinned like the rest of the shoe
    for o in [o for o in bpy.data.objects if o.type == "CURVE" and o.name.startswith("Shoe")]:
        me_ = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        mo = bpy.data.objects.new(o.name + "_m", me_)
        mo.matrix_world = o.matrix_world.copy()
        for c in o.users_collection:
            c.objects.link(mo)
        if o.data.materials:
            for mt in o.data.materials:
                me_.materials.append(mt)
        bpy.data.objects.remove(o)
    # rigid followers (shoes, eyes): skinned to the body, no cloth
    rigid = [o for o in bpy.data.objects if o.type == "MESH" and o not in garments and o not in parts
             and o not in shells and o not in shell_parts
             and o is not body_obj and o.name.startswith("Eye")] + shells + shell_parts
    # shoes are rigid: moved by their foot bone's transform after the simulation (skinned, an upper
    # sank 19 cm with 100 % foot weights while the soles stayed -- skinning a rigid object is the
    # wrong tool)
    shoes = [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("Shoe")]
    # (shoe soles are children of the uppers: a deformed parent does not carry its children, so
    #  every Shoe*/Eye* mesh is skinned itself; parented soles stayed on the floor in the crouch)
    # layer culling (hidden inner faces under an outer garment) was valid for the rest pose only:
    # when a jacket rides up on an arm raise the culled shirt band showed as a hole (pose test)
    for o in [o for o in bpy.data.objects if o.type == "MESH"]:
        if o.modifiers.get("LayerCull"):
            o.modifiers.remove(o.modifiers["LayerCull"])
    # the body's covered-skin Mask must not cut holes in the collider (viewport = sim, render kept)
    for md in body_obj.modifiers:
        if md.type == "MASK":
            md.show_viewport = False
    # body collision
    col = body_obj.modifiers.get("Collision") or body_obj.modifiers.new("Collision", "COLLISION")
    body_obj.collision.thickness_outer = 0.003
    body_obj.collision.cloth_friction = 5.0
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, 1 + frames_in + settle
    info = {}
    def _rank0(o):
        Mo = np.array(o.matrix_world)
        top = (np.array([v.co[:] for v in o.data.vertices]) @ Mo[:3, :3].T + Mo[:3, 3])[:, 2].max()
        if top < m["waist"] + 0.06:
            return 0
        return 2 if any(k in o.name.lower() for k in ("jacket", "coat")) else 1
    ranks_pre = {o.name: _rank0(o) for o in garments}
    for ob in garments:
        Mw = np.array(ob.matrix_world)
        X = np.array([v.co[:] for v in ob.data.vertices]) @ Mw[:3, :3].T + Mw[:3, 3]
        _, nn = tree.query(X)
        _assign_groups(ob, W_body[nn])
        am = ob.modifiers.new("BH_Armature", "ARMATURE")
        am.object = rig
        am.use_deform_preserve_volume = True     # match the body (linear skinning let the skin poke through)
        ob.modifiers.move(ob.modifiers.find("BH_Armature"), 0)
        pin = _support(ob, body_obj, m)
        # sleeves: a soft goal along the arms (0.18) so a stiff sleeve is carried by the arm instead of
        # being left behind while the arm tunnels out of it (leather jacket, arm_raise)
        # Carry-then-release (F028): the goal is 0.7 while the arm moves and pin_stiffness is
        # keyed down to 0.26 over the settle, which leaves the same ~0.18 holding force as before at
        # the result frame. A constant 0.18 could not carry a stiff sleeve through a 120 deg arm
        # raise: the arm tunnelled out of both the leather sleeve and the shirt sleeve, which ended
        # up as crumpled cap sleeves. Weights >= 0.999 are hard pins and pin_stiffness leaves them alone.
        # only garments with real sleeves: releasing pin_stiffness also weakens the soft support
        # band, and a sleeveless dress then slid down and bunched on the seat (pose23 sit, F028)
        sleeved = float((is_arm[nn] & (t_arm[nn] > 0.10)).mean()) > 0.03
        carry_goal, release = (CARRY_GOAL, CARRY_RELEASE) if sleeved else (0.18, 1.0)
        pin = np.maximum(pin, carry_goal * is_arm[nn].astype(float))
        # trouser legs: same soft goal along the legs (knees broke through stretch denim at 118 deg of
        # knee flexion: the skin outran the cloth). Not for skirts/dresses, which must swing free.
        Xz = X[:, 2]
        if Xz.max() < m["waist"] + 0.06 and getattr(ob, "get", None) and ob.get("bh_kind") not in ("skirt",) \
                and "skirt" not in ob.name.lower():
            legw = W_body[nn][:, [names.index(n) for n in ("thigh_L", "thigh_R", "shin_L", "shin_R")]].sum(1)
            pin = np.maximum(pin, 0.15 * np.clip(legw, 0, 1))
        pg = ob.vertex_groups.get("bh_pin") or ob.vertex_groups.new(name="bh_pin")
        for i in np.nonzero(pin > 0.02)[0]:
            pg.add([int(i)], float(pin[i]), "REPLACE")
        import json as _json
        try:
            fab = _json.loads(ob.get("bh_spec", "{}")).get("fabric") or _fabric_from_material(ob)
        except ValueError:
            fab = _fabric_from_material(ob)
        # reuse the build mechanics. Re-deriving them without the build's tight-cut flag posed skinny
        # stretch jeans at bending 200 instead of 6 (33x stiffer): knees broke through in the crouch
        mech = None
        if ob.get("bh_mech"):
            try:
                mech = tuple(_json.loads(ob["bh_mech"]))
            except ValueError:
                mech = None
        if mech is None:
            # older builds: tight if the garment hugs the body (median stand-off < 8 mm)
            from scipy.spatial import cKDTree as _K
            sd_, _ = _K(P).query(X)
            tight = float(np.median(sd_)) < 0.008
            try:
                mech = PT.mech_of(fab, tight=tight)
            except Exception:
                mech = PT.MECH["jersey"]
        gsm, ten, comp, shear, bend, fric, damp, thick, kind = mech
        # start every outer layer OUTSIDE the cloth-on-cloth collision shell (margins 1.5 + 1.8 mm):
        # the as-built clearance is ~2-3 mm, so on frame 1 the solver either shoved the hem off the
        # jeans (crumpled ridges) or let it sink through (jeans showing through the tee hem)
        below = [g for g in garments if ranks_pre.get(g.name, 0) < ranks_pre.get(ob.name, 0)] + tight_g
        below += [p_ for p_ in parts + shell_parts if p_.parent in below]
        if below and ranks_pre.get(ob.name, 0) > 0:
            try:
                info.setdefault("_prelift", {})[ob.name] = CL._resolve_layers(ob, body_obj, clear=0.0042, span=1.5,
                                                                              only=below)
            except Exception as e:                       # noqa: BLE001 - report, never block the pose
                info.setdefault("_prelift", {})[ob.name] = f"skipped: {e}"
        cl = ob.modifiers.new("BH_PoseCloth", "CLOTH")
        ob.modifiers.move(ob.modifiers.find("BH_PoseCloth"), 1)
        s = cl.settings
        # moving collisions need steps whatever the bending: at the build's quality 8 soft skinny
        # jeans fell through the seat and knees in a deep crouch
        s.quality = int(min(22, max(quality, 14, 10 * math.sqrt(max(bend, 1e-3) / 50.0))))
        s.mass = 0.15 * gsm / 160.0
        s.tension_stiffness = s.compression_stiffness = ten
        s.shear_stiffness = shear
        s.bending_stiffness = min(bend, 50.0 * (s.quality / 10.0) ** 2)
        # Armhole relief (F029): on an arm raise the bodice under the arm is compressed hard and a
        # very stiff textile (leather, bend 242) buckled into sharp serrated fins along the armhole
        # seam, finer than the mesh can resolve. Around the shoulder joints bending drops to 35 % so
        # it folds in rounded ridges. Only for the very stiff ones (bend > 60).
        if ranks_pre.get(ob.name, 0) >= 1 and s.bending_stiffness > 60.0:
            dsh = np.minimum(np.linalg.norm(X - J_rest["shoulder_L"], axis=1),
                             np.linalg.norm(X - J_rest["shoulder_R"], axis=1))
            wb = 0.35 + 0.65 * np.clip((dsh - 0.10) / 0.06, 0.0, 1.0)
            # only at the sides: softened across the chest, the front yoke seam folded flat into a
            # sharp crease and the lining showed through along it (pose21)
            lat = np.clip((np.abs(X[:, 0] - m["cx"]) - 0.10) / 0.04, 0.0, 1.0)
            wb = 1.0 - (1.0 - wb) * lat
            bg = ob.vertex_groups.get("bh_bendrel") or ob.vertex_groups.new(name="bh_bendrel")
            for i in range(len(wb)):
                bg.add([i], float(wb[i]), "REPLACE")
            s.vertex_group_bending = "bh_bendrel"
            s.bending_stiffness_max = s.bending_stiffness
            s.bending_stiffness = 0.0
        s.air_damping = 1.0
        s.vertex_group_mass = "bh_pin"
        s.pin_stiffness = 1.0
        if release < 1.0:
            f_rel = 1 + frames_in
            s.keyframe_insert("pin_stiffness", frame=f_rel)
            s.pin_stiffness = release
            s.keyframe_insert("pin_stiffness", frame=f_rel + max(settle - 6, 4))
            s.pin_stiffness = 1.0
        cl.collision_settings.use_collision = True
        # garment-on-garment margins must fit inside the as-built layer clearance (~2-3 mm after
        # _resolve_layers). With 3 mm here + 3 mm on the inner collider the solver shoved the tee
        # hem off the jeans on frame 1 and it crumpled into ridges (hem close-up, walk).
        cl.collision_settings.distance_min = 0.0018
        cl.collision_settings.collision_quality = 3
        cl.collision_settings.use_self_collision = False
        cl.point_cache.frame_start, cl.point_cache.frame_end = 1, 1 + frames_in + settle
        info[ob.name] = {"fabric": fab, "bend": round(s.bending_stiffness, 1), "quality": s.quality}
    def _collider_on_midsurface(o2, margin=0.0015, friction=1.5):
        """Collision on the MID-surface (before Solidify) + half the cloth thickness as margin.
        After Solidify the outer cloth saw both faces of the denim and, landing between them, was
        pushed INWARD through the jeans (25 % poke-through at the waist in a walk)."""
        sol_ = [md for md in o2.modifiers if md.type == "SOLIDIFY"]
        half = abs(sol_[0].thickness) * 0.5 if sol_ else 0.0
        c2 = o2.modifiers.get("BH_PoseCollide") or o2.modifiers.new("BH_PoseCollide", "COLLISION")
        idx_sol = o2.modifiers.find(sol_[0].name) if sol_ else len(o2.modifiers) - 1
        o2.modifiers.move(o2.modifiers.find("BH_PoseCollide"), max(0, idx_sol))
        o2.collision.thickness_outer = half + margin
        o2.collision.cloth_friction = friction
    for o2 in tight_g + [p_ for p_ in shell_parts if p_.parent in tight_g and any(md.type == "SOLIDIFY" for md in p_.modifiers)]:
        _collider_on_midsurface(o2)
    for ob in rigid:
        if ob.data.users > 1:            # L/R soles share one mesh: weights would overwrite each other
            ob.data = ob.data.copy()
        Mw = np.array(ob.matrix_world)
        X = np.array([v.co[:] for v in ob.data.vertices]) @ Mw[:3, :3].T + Mw[:3, 3]
        _, nn = tree.query(X)
        _assign_groups(ob, W_body[nn])
        am = ob.modifiers.new("BH_Armature", "ARMATURE")
        am.object = rig
        am.use_deform_preserve_volume = True     # match the body (linear skinning let the skin poke through)
        ob.modifiers.move(ob.modifiers.find("BH_Armature"), 0)
    # layered cloth: each garment collides with the body and with every garment worn under it
    # (rank: bottoms 0 < tops 1 < outerwear 2). Without this a raised tee passed through the jeans
    # waistband and belt loops (pose test arm_raise). Collision sits after the cloth in the stack so the
    # simulated (moving) surface is what pushes.
    def rank(o):
        X = np.array([v.co[:] for v in o.data.vertices])
        top = (X @ np.array(o.matrix_world)[:3, :3].T + np.array(o.matrix_world)[:3, 3])[:, 2].max()
        if top < m["waist"] + 0.06:
            return 0
        return 2 if any(k in o.name.lower() for k in ("jacket", "coat")) else 1
    ranks = {o.name: rank(o) for o in garments}
    for ob in garments:
        r = ranks[ob.name]
        cname = f"BH_PoseCol_{ob.name}"
        coll = bpy.data.collections.get(cname) or bpy.data.collections.new(cname)
        if coll.name not in bpy.context.scene.collection.children:
            bpy.context.scene.collection.children.link(coll)
        seat_o = [bpy.data.objects["BH_Seat"]] if "BH_Seat" in bpy.data.objects else []
        seat_o = seat_o + tight_g + [p_ for p_ in shell_parts if p_.parent in tight_g
                                     and any(md.type == "SOLIDIFY" for md in p_.modifiers)]
        # inner sewn-on sheets (bands) collide; small hardware (rivets, buttons, loops' bartacks) does
        # not -- the tee hem snagged on the jeans' rivets/button and bunched at the waistband
        for o2 in [body_obj] + seat_o + [g for g in garments if ranks[g.name] < r] + [
                p_ for p_ in parts if p_.parent and ranks.get(p_.parent.name, 9) < r
                and any(md.type == "SOLIDIFY" for md in p_.modifiers)]:
            if o2.name not in coll.objects:
                coll.objects.link(o2)
        ob.modifiers["BH_PoseCloth"].collision_settings.collection = coll
    for o2 in [g for g in garments if ranks[g.name] < max(ranks.values(), default=0)]:
        c2 = o2.modifiers.new("BH_PoseCollide", "COLLISION")
        o2.modifiers.move(o2.modifiers.find("BH_PoseCollide"), o2.modifiers.find("BH_PoseCloth") + 1)
        sol_ = [md for md in o2.modifiers if md.type == "SOLIDIFY"]
        o2.collision.thickness_outer = (abs(sol_[0].thickness) * 0.5 if sol_ else 0.0) + 0.0015
        o2.collision.cloth_friction = 1.5     # cloth slides over cloth (5 bunched the tee on the waistband)
    # sewn-on parts follow the cloth surface
    for pt in parts:
        sd = pt.modifiers.new("BH_Follow", "SURFACE_DEFORM")
        sd.target = pt.parent
        pt.modifiers.move(pt.modifiers.find("BH_Follow"), 0)
        if ranks.get(pt.parent.name, 9) < max(ranks.values(), default=0) and any(
                md.type == "SOLIDIFY" for md in pt.modifiers):
            _collider_on_midsurface(pt)
            pt.collision.thickness_outer = pt.collision.thickness_outer
            pt.collision.cloth_friction = 1.0     # default 5 let a tee hem catch on the jeans band
    # Surface Deform refuses targets with concave polygons and the bind then fails silently: the
    # shirt's right cuff stayed floating at the hip in walk/arm raise (final pass, F032). Triangulate
    # the evaluated garment (after subdivision: no visible change) while parts follow it.
    for g in {pt.parent for pt in parts}:
        if not g.modifiers.get("BH_Tri"):
            g.modifiers.new("BH_Tri", "TRIANGULATE")
    unbound = []
    for f in range(1, sc.frame_end + 1):
        sc.frame_set(f)
        if f == 1:
            for pt in parts:
                md = pt.modifiers["BH_Follow"]
                with bpy.context.temp_override(object=pt, active_object=pt):
                    try:
                        bpy.ops.object.surfacedeform_bind(modifier="BH_Follow")
                    except RuntimeError:
                        pass
                if not md.is_bound:
                    unbound.append(pt.name)
    info["unbound_parts"] = unbound            # never silent: a part that does not follow floats
    # rigid shoes follow the foot bones (final frame)
    for o in shoes:
        k = "L" if "_L" in o.name else "R"
        pb = rig.pose.bones[f"foot_{k}"]
        D = rig.matrix_world @ pb.matrix @ pb.bone.matrix_local.inverted() @ rig.matrix_world.inverted()
        o.matrix_world = D @ o.matrix_world
    import os as _os
    if _os.environ.get("BH_POSE_DEBUG"):
        for g in garments:
            c_ = g.modifiers.get("BH_PoseCloth")
            if c_:
                col_ = c_.collision_settings.collection
                print("DBGCOL", g.name, col_.name if col_ else None, [(o.name, [md.type for md in o.modifiers]) for o in (col_.objects if col_ else [])], flush=True)
        dg_ = bpy.context.evaluated_depsgraph_get()
        for o_ in [body_obj] + [o for o in rigid if "upper" in o.name or "sole" in o.name]:
            e_ = o_.evaluated_get(dg_)
            me_ = e_.to_mesh()
            Z_ = np.array([o_.matrix_world @ v.co for v in me_.vertices])[:, 2]
            e_.to_mesh_clear()
            print("DBG", o_.name, "eval z", round(float(Z_.min()), 3), round(float(Z_.max()), 3),
                  [md.name + (":" + md.object.name if getattr(md, "object", None) else "") for md in o_.modifiers], flush=True)
    # freeze the posed state into the meshes: cached cloth does not follow later object transforms
    # (the presentation turntable rotated the body but left every garment facing front)
    frozen = 0
    for ob in [body_obj] + rigid + garments + parts:
        if ob.modifiers.get("BH_PoseCollide"):
            ob.modifiers.remove(ob.modifiers["BH_PoseCollide"])
        for name_ in ("BH_Armature", "BH_PoseCloth", "BH_Follow"):
            if ob.modifiers.get(name_):
                with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
                    try:
                        bpy.ops.object.modifier_apply(modifier=name_)
                        frozen += 1
                    except RuntimeError:
                        ob.modifiers.remove(ob.modifiers[name_])
    for g in garments:                          # parts are frozen now: drop the bind-only triangulation
        if g.modifiers.get("BH_Tri"):
            g.modifiers.remove(g.modifiers["BH_Tri"])
    # skin mask: the rest-pose mask is invalid for simulated garments (they move off the skin), but
    # skin-tight shells move with the skin and rely on it (body showed through a sports bra). Re-mask
    # only the skin under shells, measured on the frozen pose.
    for md in body_obj.modifiers:
        if md.type == "MASK":
            md.show_render = md.show_viewport = False
    # re-cull inner layers under outer ones on the posed geometry (the production fix for thin
    # layers interpenetrating in deep poses; leather jacket over shirt on an arm raise)
    culled = 0
    for ob in sorted(garments, key=lambda o: -ranks.get(o.name, 0)):
        if ranks.get(ob.name, 0) > 0:
            inner = [g for g in garments if ranks.get(g.name, 0) < ranks[ob.name]] + tight_g
            inner += [p_ for p_ in parts + shell_parts if p_.parent in inner]
            # wide visible band: a moving hem uncovered the edge of the culled region (black gaps)
            culled += CL._mask_covered_layers(ob, body_obj, only=inner, keep=0.015, edge_keep=0.06)
    # small hardware (rivets, buttons) of inner layers does not collide (it snagged hems), so where an
    # outer garment now covers it, hide it -- rivets showed through a raised tee (pose test)
    from mathutils.bvhtree import BVHTree as _BV
    import bmesh as _bm
    outer = [g for g in garments if ranks.get(g.name, 0) > 0]
    hidden_hw = 0
    if outer:
        dg_ = bpy.context.evaluated_depsgraph_get()
        trees = []
        for g in outer:
            e_ = g.evaluated_get(dg_)
            b_ = _bm.new()
            b_.from_mesh(e_.to_mesh())
            e_.to_mesh_clear()
            b_.transform(g.matrix_world)
            trees.append(_BV.FromBMesh(b_))
            b_.free()
        inner_hw = [o for o in parts + shell_parts if o.parent not in outer
                    and not any(md.type == "SOLIDIFY" for md in o.modifiers)]
        from . import construction as _CN
        surf = _CN.Surface(body_obj)
        for o in inner_hw:
            c = o.matrix_world @ (sum((v.co for v in o.data.vertices), Vector()) / max(len(o.data.vertices), 1))
            loc, nb, _, _ = surf.nearest(c, 0.1)
            if loc is None:
                continue
            # covered = the outer garment lies over it along the body normal (not merely nearby: a
            # back-pocket rivet just below a tee hem stays visible)
            if any(t.ray_cast(c - nb * 0.002, nb, 0.05)[0] is not None for t in trees):
                o.hide_render = True
                o.hide_viewport = True
                hidden_hw += 1
    shoes_ = shoes
    if shells or shoes_:
        _remask_shells(body_obj, shells + shell_parts + shoes_)
    if body_obj.modifiers.get("Collision"):
        body_obj.modifiers.remove(body_obj.modifiers["Collision"])
    rig.hide_render = True
    # the seat keeps its final position (presentation renders at frame 1, where it is still sunk)
    st = bpy.data.objects.get("BH_Seat")
    if st:
        st.animation_data_clear()
        st.location.z = 0.0
    return {"pose": pose, "frames": sc.frame_end, "garments": info, "frozen_modifiers": frozen,
            "pelvis_dz": round(grounded, 3), "contact_fix_deg": contact_fix, "seat": seat,
            "hidden_inner_hardware": hidden_hw, "culled_inner_verts": culled,
            "secs": round(time.time() - t0, 1)}


def _fabric_from_material(ob):
    from . import textiles as TX
    from . import patterns as PT
    nm = ob.data.materials[0].name if ob.data.materials else ""
    for k in sorted(list(TX.TEXTILES) + list(PT.MECH), key=len, reverse=True):
        if k in nm:
            return k
    return "jersey"
