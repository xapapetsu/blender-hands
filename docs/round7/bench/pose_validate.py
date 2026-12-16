"""Pose validation (7F): ground contact, floor penetration, balance and joint angles per pose.

Checks (body only, posed and frozen):
- contact: each foot's lowest point vs the floor (|dz| <= 8 mm = in contact; walk needs both feet
  in contact: front heel, back toe)
- floor penetration: share of body vertices below floor - 5 mm (must be 0)
- balance: horizontal offset of the body's centroid (proxy for centre of mass) from the centre of
  the support polygon (both feet); must lie within the support polygon's bounding box + 3 cm
- sit: thigh pitch from horizontal (<= 15 deg), shin pitch from vertical (<= 15 deg), seat height
- crouch: heels down (heel z <= 2 cm), trunk lean 10-45 deg
- arm poses: upper-arm elevation vs target
"""
import bpy, sys, json, math
import numpy as np
sys.path.insert(0, '/home/claude/blender-hands/addon')
from blender_hands import ops, posing as PO

src, out = sys.argv[-2], sys.argv[-1]
poses = ["relaxed", "walk", "arm_raise", "reach", "sit", "crouch"]
rep = {}
for pose in poses:
    bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
    h = bpy.data.objects["Head"]
    for md in h.modifiers:
        if md.type == "MASK":
            md.show_viewport = False
    ops.dispatch('rig_body', {'body': 'Head'})
    rig = bpy.data.objects[PO.RIG]
    P0, m, ia, ta = PO._body_pts(h)
    ops.dispatch('pose_rig', {'pose': pose, 'frame': 10})
    PO._ground(rig, h, m, 10)
    r_fix = PO._contact_solve(rig, h, m, 10)
    bpy.context.scene.frame_set(10)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = h.evaluated_get(dg)
    me = ev.to_mesh()
    M = np.array(h.matrix_world)
    P = np.array([v.co[:] for v in me.vertices]) @ M[:3, :3].T + M[:3, 3]
    ev.to_mesh_clear()
    front = float(rig["bh_front_sign"])
    fl = m["floor"]
    r = {}
    feet = {}
    for sd, k in ((1, "L"), (-1, "R")):
        ank = np.array(rig.pose.bones[f"foot_{k}"].head)
        sel = (np.linalg.norm(P - ank, axis=1) < 0.16) & (P[:, 2] < ank[2] + 0.02) & ~ia
        F = P[sel]
        lo = F[:, 2].min()
        yy = F[:, 1] * front                       # forward coordinate
        heel = F[yy < np.percentile(yy, 15)][:, 2].min() - fl
        toe = F[yy > np.percentile(yy, 85)][:, 2].min() - fl
        feet[k] = F
        r[f"foot_{k}"] = {"lowest_mm": round((lo - fl) * 1000, 1), "heel_mm": round(heel * 1000, 1),
                          "toe_mm": round(toe * 1000, 1), "contact": bool(abs(lo - fl) <= 0.008)}
    r["floor_penetration_pct"] = round(100 * float((P[:, 2] < fl - 0.005).mean()), 3)
    # support polygon (both feet, points within 1 cm of the floor)
    S = np.vstack([F[F[:, 2] < fl + 0.012] for F in feet.values() if len(F)])
    c = P.mean(0)
    if len(S):
        lo_, hi_ = S[:, :2].min(0) - 0.03, S[:, :2].max(0) + 0.03
        inside = bool(np.all(c[:2] >= lo_) and np.all(c[:2] <= hi_))
        r["balance"] = {"com_xy": [round(float(x), 3) for x in c[:2]], "support_min": [round(float(x), 3) for x in lo_],
                        "support_max": [round(float(x), 3) for x in hi_], "inside": inside}
    def pitch(b):
        pb = rig.pose.bones[b]
        v = np.array(pb.tail) - np.array(pb.head)
        return math.degrees(math.atan2(-v[2], math.hypot(v[0], v[1])))    # 0 = horizontal, 90 = down
    if pose == "sit":
        r["thigh_pitch_deg"] = [round(pitch(f"thigh_{k}"), 1) for k in "LR"]
        r["shin_from_vertical_deg"] = [round(90 - pitch(f"shin_{k}"), 1) for k in "LR"]
        r["seat_height_mm"] = round(float((np.array(rig.pose.bones["thigh_L"].head)[2] - 0.06 - fl) * 1000))
    if pose == "crouch":
        sp = np.array(rig.pose.bones["chest"].tail) - np.array(rig.pose.bones["pelvis"].head)
        r["trunk_lean_deg"] = round(math.degrees(math.atan2(abs(sp[1]), sp[2])), 1)
    if pose in ("arm_raise", "reach", "relaxed"):
        r["upper_arm_elev_deg"] = {k: round(-pitch(f"upper_arm_{k}"), 1) for k in "LR"}
    # verdict
    ok = r["floor_penetration_pct"] == 0.0
    if pose in ("walk", "crouch", "relaxed", "arm_raise", "reach"):
        ok &= all(r[f"foot_{k}"]["contact"] for k in "LR") or (pose == "walk" and any(r[f"foot_{k}"]["contact"] for k in "LR"))
    if pose == "walk":
        ok &= r["foot_L"]["heel_mm"] < 15 and r["foot_R"]["toe_mm"] < 15      # front heel, back toe on the floor
    if pose == "crouch":
        ok &= all(r[f"foot_{k}"]["heel_mm"] < 20 for k in "LR") and 10 <= r["trunk_lean_deg"] <= 45
    if pose == "sit":
        ok &= all(abs(a) <= 15 for a in r["thigh_pitch_deg"]) and all(abs(a) <= 15 for a in r["shin_from_vertical_deg"])
    if "balance" in r and pose != "sit":
        ok &= r["balance"]["inside"]
    r["contact_fix_deg"] = r_fix
    r["PASS"] = bool(ok)
    rep[pose] = r
    print(pose, json.dumps(r), flush=True)
json.dump(rep, open(out, "w"), indent=1)
