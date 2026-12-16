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
POSES = {
    "a_pose": {},
    "walk": {"thigh_L": ("flex", 28), "shin_L": ("knee", 12), "thigh_R": ("flex", -14), "shin_R": ("knee", 35),
             "upper_arm_L": ("swing", -18), "upper_arm_R": ("swing", 20), "forearm_L": ("elbow", 15),
             "forearm_R": ("elbow", 20)},
    "arm_raise": {"upper_arm_L": ("abduct", 70), "upper_arm_R": ("abduct", 70), "forearm_L": ("elbow", 10),
                  "forearm_R": ("elbow", 10)},
    "reach": {"upper_arm_R": ("swing", 85), "forearm_R": ("elbow", 10), "spine": ("twist", 10)},
    "sit": {"thigh_L": ("flex", 80), "thigh_R": ("flex", 80), "shin_L": ("knee", 80), "shin_R": ("knee", 80)},
    "crouch": {"thigh_L": ("flex", 75), "thigh_R": ("flex", 75), "shin_L": ("knee", 95),
               "shin_R": ("knee", 95), "spine": ("bend", 15), "foot_L": ("ankle", 20), "foot_R": ("ankle", 20)},
}


def _body_pts(body_obj):
    with CL._NoMask(body_obj):
        P = CL._world_verts(body_obj)
        m = CL.measure_body(P)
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
        ft = slice_c(m["floor"] + 0.015, sd)
        J[f"toe_{k}"] = np.array([J[f"ankle_{k}"][0], ft[1] + (ft[1] - J[f"ankle_{k}"][1]) * 0.8, m["floor"] + 0.02])
    return J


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
    # legs: below the crotch blend from pelvis into the thigh, then knee and ankle
    for sd, k in ((1, "L"), (-1, "R")):
        leg = torso & (side == sd)
        g_leg = 1 - _smooth((z - (m["crotch"] - 0.04)) / 0.12)          # 0 above crotch+0.08, 1 below
        zk, za = J[f"knee_{k}"][2], J[f"ankle_{k}"][2]
        w_foot = 1 - _smooth((z - (za - 0.03)) / 0.05)
        w_shin = (1 - _smooth((z - (zk - 0.04)) / 0.08)) * (1 - w_foot)
        w_thigh = 1 - w_shin - w_foot
        for n, w in ((f"thigh_{k}", w_thigh), (f"shin_{k}", w_shin), (f"foot_{k}", w_foot)):
            W[:, ix[n]] += np.where(leg, w * g_leg, 0)
        W[leg] *= 1.0
        # take the leg share out of the torso bones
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
    # hip: torso verts below the waist near the hip joint share the thigh (smooth buttock/groin)
    for sd, k in ((1, "L"), (-1, "R")):
        d = np.linalg.norm(P - J[f"hip_{k}"], axis=1)
        near = (~is_arm) & (side == sd) & (z > m["crotch"] - 0.02) & (z < m["waist"])
        w_h = np.where(near, 0.5 * (1 - _smooth((d - 0.03) / 0.10)), 0.0)
        W[:, ix[f"thigh_{k}"]] += w_h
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
    # facing direction: the bust's front surface vs the chest joint (the toe/ankle slice test picked
    # the wrong sign: thighs flexed backward, rig test 1)
    front = float(np.sign(m["front_y_bust"] - J["chest"][1]) or 1.0)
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
    md.use_deform_preserve_volume = True       # dual quaternion: no candy-wrapper at shoulders/hips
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
    if kind in ("flex", "swing", "elbow", "bend"):
        return X, front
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
    rig = bpy.data.objects[RIG]
    spec = POSES[pose]
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="POSE")
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.keyframe_insert("rotation_quaternion", frame=rest_frame)
    front = float(rig.get("bh_front_sign", 1.0))
    for bn, (kind, deg) in spec.items():
        pb = rig.pose.bones[bn]
        ax, sgn = _axis(bn, kind, front)
        ang = math.radians(deg) * sgn
        # world (armature space) axis -> bone local: q_local = R_bone^-1 * q_axis * R_bone
        # pose rotations are in the bone's rest frame; parent rotations are not composed here, so
        # world axes stay correct for one rotated bone per chain link in the rest orientation
        Rb = pb.bone.matrix_local.to_3x3()
        ax_local = (Rb.inverted() @ ax).normalized()
        from mathutils import Quaternion
        pb.rotation_quaternion = Quaternion(ax_local, ang)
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
    pb.location = (0, 0, 0)
    pb.keyframe_insert("location", frame=1)
    pb.location = R.inverted() @ Vector((0, 0, dz))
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
    bm.free()
    Mw = body_obj.matrix_world
    cov = []
    for v in body_obj.data.vertices:
        loc, nrm, idx, d = tree.find_nearest(Mw @ v.co, reach)
        if loc is not None:
            cov.append(v.index)
    vg = body_obj.vertex_groups.get("bh_shell_cover") or body_obj.vertex_groups.new(name="bh_shell_cover")
    vg.remove(list(range(len(body_obj.data.vertices))))
    vg.add(cov, 1.0, "REPLACE")
    mk = body_obj.modifiers.get("BH_ShellMask") or body_obj.modifiers.new("BH_ShellMask", "MASK")
    mk.vertex_group = "bh_shell_cover"
    mk.invert_vertex_group = True
    return len(cov)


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
    # front sign: the bust is in front of the spine
    for md in body_obj.modifiers:                 # feet are masked under shoes: unmask first
        if md.type == "MASK":
            md.show_viewport = False
    pose_rig(pose, frame=1 + frames_in)
    grounded = _ground(rig, body_obj, m, 1 + frames_in)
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
    worn = [o for o in bpy.data.objects if o.type == "MESH" and o.get("bh_garment") == body_obj.name]
    # skin-tight shells (garment(kind) fitted path: leggings, bras, swim, socks) move with the skin:
    # skinned, not simulated (a 30k-vertex shell cloth pass took > 13 min for no visible gain)
    shells = [o for o in worn if o.get("bh_kind") and CL.KIND_DEFAULTS.get(o["bh_kind"], {}).get("path") == "fitted"]
    garments = [o for o in worn if o not in shells]
    parts = [o for o in bpy.data.objects if o.type == "MESH" and o.parent in garments]
    shell_parts = [o for o in bpy.data.objects if o.type == "MESH" and o.parent in shells]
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
             and o is not body_obj and o.parent is None and (o.name.startswith(("Shoe", "Eye")))] + shells + shell_parts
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
        pin = np.maximum(pin, 0.18 * is_arm[nn].astype(float))
        pg = ob.vertex_groups.get("bh_pin") or ob.vertex_groups.new(name="bh_pin")
        for i in np.nonzero(pin > 0.02)[0]:
            pg.add([int(i)], float(pin[i]), "REPLACE")
        import json as _json
        try:
            fab = _json.loads(ob.get("bh_spec", "{}")).get("fabric") or _fabric_from_material(ob)
        except ValueError:
            fab = _fabric_from_material(ob)
        try:
            mech = PT.mech_of(fab)
        except Exception:
            mech = PT.MECH["jersey"]
        gsm, ten, comp, shear, bend, fric, damp, thick, kind = mech
        cl = ob.modifiers.new("BH_PoseCloth", "CLOTH")
        ob.modifiers.move(ob.modifiers.find("BH_PoseCloth"), 1)
        s = cl.settings
        s.quality = int(min(20, max(quality, 10 * math.sqrt(max(bend, 1e-3) / 50.0))))
        s.mass = 0.15 * gsm / 160.0
        s.tension_stiffness = s.compression_stiffness = ten
        s.shear_stiffness = shear
        s.bending_stiffness = min(bend, 50.0 * (s.quality / 10.0) ** 2)
        s.air_damping = 1.0
        s.vertex_group_mass = "bh_pin"
        s.pin_stiffness = 1.0
        cl.collision_settings.use_collision = True
        cl.collision_settings.distance_min = 0.003
        cl.collision_settings.use_self_collision = False
        cl.point_cache.frame_start, cl.point_cache.frame_end = 1, 1 + frames_in + settle
        info[ob.name] = {"fabric": fab, "bend": round(s.bending_stiffness, 1), "quality": s.quality}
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
        for o2 in [body_obj] + [g for g in garments if ranks[g.name] < r] + [p_ for p_ in parts if p_.parent and ranks.get(p_.parent.name, 9) < r]:
            if o2.name not in coll.objects:
                coll.objects.link(o2)
        ob.modifiers["BH_PoseCloth"].collision_settings.collection = coll
    for o2 in [g for g in garments if ranks[g.name] < max(ranks.values(), default=0)]:
        c2 = o2.modifiers.new("BH_PoseCollide", "COLLISION")
        o2.modifiers.move(o2.modifiers.find("BH_PoseCollide"), o2.modifiers.find("BH_PoseCloth") + 1)
        o2.collision.thickness_outer = 0.002
        o2.collision.cloth_friction = 1.5     # cloth slides over cloth (5 bunched the tee on the waistband)
    # sewn-on parts follow the cloth surface
    for pt in parts:
        sd = pt.modifiers.new("BH_Follow", "SURFACE_DEFORM")
        sd.target = pt.parent
        pt.modifiers.move(pt.modifiers.find("BH_Follow"), 0)
        if ranks.get(pt.parent.name, 9) < max(ranks.values(), default=0):
            pt.modifiers.new("BH_PoseCollide", "COLLISION")
            pt.collision.thickness_outer = 0.003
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
            inner = [g for g in garments if ranks.get(g.name, 0) < ranks[ob.name]]
            inner += [p_ for p_ in parts if p_.parent in inner]
            culled += CL._mask_covered_layers(ob, body_obj, only=inner)
    shoes_ = [o for o in rigid if o.name.startswith("Shoe")]
    if shells or shoes_:
        _remask_shells(body_obj, shells + shell_parts + shoes_)
    if body_obj.modifiers.get("Collision"):
        body_obj.modifiers.remove(body_obj.modifiers["Collision"])
    rig.hide_render = True
    return {"pose": pose, "frames": sc.frame_end, "garments": info, "frozen_modifiers": frozen,
            "pelvis_dz": round(grounded, 3), "culled_inner_verts": culled,
            "secs": round(time.time() - t0, 1)}


def _fabric_from_material(ob):
    from . import textiles as TX
    from . import patterns as PT
    nm = ob.data.materials[0].name if ob.data.materials else ""
    for k in sorted(list(TX.TEXTILES) + list(PT.MECH), key=len, reverse=True):
        if k in nm:
            return k
    return "jersey"
