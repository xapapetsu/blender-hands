"""Rig audit (7F): joint placement, bone orientation, and signed motion directions.

1. Joints: each joint must sit inside the limb/torso cross-section at its height (distance from the
   slice centroid vs the slice radius), L/R symmetric.
2. Bones: parent chain, length, direction.
3. Motions: apply each motion type +30 deg to one bone, measure where its tail goes in body terms
   (forward = toward the bust, up, outward = away from the midline) and compare with anatomy.
Writes a JSON report."""
import bpy, sys, json, math
import numpy as np
sys.path.insert(0, '/home/claude/blender-hands/addon')
from blender_hands import ops, posing as PO

src, out = sys.argv[-2], sys.argv[-1]
bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
body = bpy.data.objects["Head"]
for md in body.modifiers:
    if md.type == "MASK":
        md.show_viewport = False
ops.dispatch('rig_body', {'body': 'Head'})
rig = bpy.data.objects[PO.RIG]
front = float(rig["bh_front_sign"])
P, m, is_arm, t_arm = PO._body_pts(body)
J = {k: np.array(v) for k, v in rig["bh_joints"].items()}
rep = {"front_sign": front, "joints": {}, "bones": {}, "motions": {}, "problems": []}

# 1. joints inside the body
def inside(name, p, arm=None):
    z = p[2]
    band = 0.012
    if arm is None:
        sel = (np.abs(P[:, 2] - z) < band) & ~is_arm
    else:
        # perpendicular slice of the arm: points within 1.2 cm of the plane through p normal to the arm
        a = m["arms"][arm]
        d = np.array(a["dir"])
        sel = is_arm & (np.abs((P - p) @ d) < band) & (np.sign(P[:, 0] - m["cx"]) == (1 if arm == "L" else -1))
    if name.startswith(("hip", "knee", "ankle", "toe")):
        sd = 1 if name.endswith("L") else -1
        sel &= np.sign(P[:, 0] - m["cx"]) == sd
    Q = P[sel]
    if len(Q) < 8:
        return {"n": int(len(Q)), "ok": None}
    c = Q.mean(0)
    r = np.percentile(np.linalg.norm((Q - c)[:, :2] if arm is None else (Q - c), axis=1), 50)
    off = float(np.linalg.norm((p - c)[:2] if arm is None else (p - c)))
    return {"pos": [round(float(x), 3) for x in p], "off_from_centre_mm": round(off * 1000, 1),
            "section_radius_mm": round(float(r) * 1000, 1), "ok": bool(off < 0.75 * r)}

for k, p in J.items():
    arm = k[-1] if k.startswith(("shoulder", "elbow", "wrist", "hand")) else None
    if k in ("head_top",):
        continue
    rep["joints"][k] = inside(k, p, arm)
    if rep["joints"][k].get("ok") is False:
        rep["problems"].append(f"joint {k} off-centre {rep['joints'][k]['off_from_centre_mm']} mm "
                               f"(section r {rep['joints'][k]['section_radius_mm']} mm)")
# symmetry
for a, b in (("hip_L", "hip_R"), ("knee_L", "knee_R"), ("ankle_L", "ankle_R"), ("shoulder_L", "shoulder_R"),
             ("elbow_L", "elbow_R"), ("wrist_L", "wrist_R")):
    pa, pb = J[a].copy(), J[b].copy()
    pb[0] = 2 * m["cx"] - pb[0]
    d = float(np.linalg.norm(pa - pb))
    rep["joints"][a + "~" + b] = {"mirror_error_mm": round(d * 1000, 1)}
    if d > 0.01:
        rep["problems"].append(f"asymmetry {a}/{b} {d*1000:.1f} mm")

# 2. bones
for b in rig.data.bones:
    v = np.array(b.tail_local) - np.array(b.head_local)
    rep["bones"][b.name] = {"parent": b.parent.name if b.parent else None, "len_mm": round(float(np.linalg.norm(v)) * 1000),
                            "dir": [round(float(x), 2) for x in v / max(np.linalg.norm(v), 1e-9)]}

# 3. motions: expected tail direction in body terms
EXPECT = {  # bone, motion: (component, sign) the tail must move in, and a second check
    ("thigh_L", "flex"): ("forward", +1), ("shin_L", "knee"): ("forward", -1),
    ("foot_L", "ankle"): ("up", +1),      # + = dorsiflexion (toe up) by our convention
    ("upper_arm_L", "swing"): ("forward", +1), ("upper_arm_L", "abduct"): ("up", +1),
    ("forearm_L", "elbow"): ("forward", +1), ("spine", "bend"): ("forward", +1),
    ("thigh_R", "flex"): ("forward", +1), ("upper_arm_R", "abduct"): ("up", +1),
    ("upper_arm_R", "swing"): ("forward", +1), ("forearm_R", "elbow"): ("forward", +1),
}
sc = bpy.context.scene
for (bn, kind), (comp, sgn) in EXPECT.items():
    PO.POSES["_audit"] = {bn: [(kind, 30)]}
    ops.dispatch('pose_rig', {'pose': '_audit', 'frame': 10})
    sc.frame_set(1)
    t0 = np.array(rig.pose.bones[bn].tail)
    sc.frame_set(10)
    t1 = np.array(rig.pose.bones[bn].tail)
    d = t1 - t0
    vals = {"forward": float(d[1] * front), "up": float(d[2]),
            "outward": float(d[0] * (1 if bn.endswith("_L") else -1 if bn.endswith("_R") else 0))}
    ok = vals[comp] * sgn > 0.005
    rep["motions"][f"{bn}:{kind}+30"] = {k: round(v * 1000, 1) for k, v in vals.items()} | {"expect": f"{comp}{'+' if sgn > 0 else '-'}", "ok": ok}
    if not ok:
        rep["problems"].append(f"motion {bn} {kind}+30 moved {comp} {vals[comp]*1000:.0f} mm (expected {'+' if sgn>0 else '-'})")
    # reset
    for pb in rig.pose.bones:
        pb.animation_data_clear() if hasattr(pb, "animation_data_clear") else None
    rig.animation_data_clear()
    for pb in rig.pose.bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
json.dump(rep, open(out, "w"), indent=1)
print("PROBLEMS", len(rep["problems"]))
for p_ in rep["problems"]:
    print(" -", p_)
