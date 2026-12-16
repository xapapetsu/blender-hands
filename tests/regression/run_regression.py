"""Garment regression suite (round 7). Builds garments fresh on a test body and asserts measured
criteria for every failure in knowledge/failure_db.json that has a 'validated' fix.

usage: python3 run_regression.py <body.blend> [case ...]   (Blender as pip bpy; ~2 min per case)
exit code 0 = all pass.
"""
import json, math, os, sys, time
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "addon"))
import bpy  # noqa: E402

CASES = {
    # case: (kind, fit, params, checks)
    "tee_regular": ("tee", "regular", {"h": 0.01}, ["openings", "seams", "sleeve_weft", "inside", "orient"]),
    "longsleeve_fitted": ("longsleeve", "fitted", {"h": 0.011}, ["openings", "seams", "sleeve_weft_fitted", "inside"]),
    "skirt_aline": ("skirt", "regular", {"length": "midi", "shape": "aline"}, ["openings", "seams", "inside"]),
    "jeans": ("jeans", "regular", {"h": 0.011}, ["openings", "seams", "inside", "orient"]),
    # loose wovens on the calibrated library (stiff -> high solver quality path, F017)
    "shorts_relaxed": ("shorts", "regular", {"h": 0.011}, ["openings", "seams", "inside", "orient"]),
    "trousers_wide": ("trousers", "regular", {"h": 0.012, "cut": "wide"}, ["openings", "seams", "inside", "orient"]),
    # round 7: dress (straps + squared flared hem), tailored wool trousers (crease strip, thigh taper)
    "dress_midi": ("dress", "regular", {}, ["openings", "seams", "inside"]),
    "trousers_tailored": ("trousers", "regular", {"cut": "straight"}, ["openings", "seams", "inside", "orient"],
                          "wool_suiting"),
    # F026: hood down lies symmetric on the back (each half stays on its own side of the CB)
    "hoodie_relaxed": ("hoodie", "relaxed", {}, ["seams", "inside", "hood_sym"]),
}
EXPECTED_OPENINGS = {"tee": 4, "longsleeve": 4, "skirt": 2, "jeans": 3, "shorts": 3, "trousers": 3, "dress": 4}


def sleeve_weft(me, k):
    from mathutils import Vector
    lay = me.uv_layers["grain"]
    pid = np.array([d.value for d in me.attributes["panel"].data])
    weft = []
    for poly in me.polygons:
        if int(np.bincount(pid[list(poly.vertices)]).argmax()) != k:
            continue
        li = list(poly.loop_indices)
        for a, b in zip(li, li[1:] + li[:1]):
            du = abs(lay.data[a].uv[0] - lay.data[b].uv[0]); dv = abs(lay.data[a].uv[1] - lay.data[b].uv[1])
            l2 = math.hypot(du, dv)
            if l2 > 1e-5 and du > dv:
                weft.append((me.vertices[me.loops[a].vertex_index].co - me.vertices[me.loops[b].vertex_index].co).length / l2)
    return float(np.median(weft))


def run(body_blend, case):
    kind, fit, params, checks = CASES[case][:4]
    fabric = CASES[case][4] if len(CASES[case]) > 4 else None
    bpy.ops.wm.open_mainfile(filepath=body_blend, load_ui=False, use_scripts=False)
    from blender_hands import ops
    t = time.time()
    args_ = {"body": "Head", "kind": kind, "fit": fit, "params": params}
    if fabric:
        args_["fabric"] = fabric
    r = ops.dispatch("pattern_garment", args_)
    ob = bpy.data.objects[r["object"]]
    aud = ops.dispatch("garment_audit", {"garment": ob.name, "body": "Head", "self_isect": False})
    res, ok = {"secs": round(time.time() - t, 1)}, True

    def check(name, cond, val):
        nonlocal ok
        res[name] = {"pass": bool(cond), "value": val}
        ok &= bool(cond)
    if "openings" in checks:   # F008: no seam slit holes
        small = [o for o in aud["openings"] if o["n"] <= 4]
        check("F008_no_seam_holes", not small and len(aud["openings"]) == EXPECTED_OPENINGS[kind],
              [o["n"] for o in aud["openings"]])
    if "seams" in checks:
        check("seams_closed", r.get("seams_closed") and r.get("seam_gap_mean_mm", 99) < 3.0, r.get("seam_gap_mean_mm"))
    if "inside" in checks:
        check("body_penetration", aud["base_inside_body_pct"] < 0.5, aud["base_inside_body_pct"])
    if "orient" in checks:    # F002: right side out
        check("F002_inverted_faces", aud["inverted_face_pct"] < 6.0, aud["inverted_face_pct"])
    if "sleeve_weft" in checks or "sleeve_weft_fitted" in checks:   # F009: sleeves not stretched
        lim = 1.18 if "sleeve_weft" in checks else 1.35
        w = [sleeve_weft(ob.data, 2), sleeve_weft(ob.data, 3)]
        check("F009_sleeve_weft_p50", max(w) <= lim, [round(x, 3) for x in w])
    if "hood_sym" in checks:
        dg = bpy.context.evaluated_depsgraph_get()
        M = np.array(ob.matrix_world)
        X = np.array([v.co[:] for v in ob.data.vertices]) @ M[:3, :3].T + M[:3, 3]
        pid = np.array([d.value for d in ob.data.attributes["panel"].data])
        cx = float(np.median(X[pid == 0][:, 0]))
        hp, hn = X[pid == pid.max() - 1][:, 0] - cx, X[pid == pid.max()][:, 0] - cx
        cross = max(-hp.min(), hn.max()) if hp.mean() > 0 else max(hp.max(), -hn.min())
        check("F026_hood_halves_own_side", cross < 0.035, round(float(cross), 3))
    return ok, res


if __name__ == "__main__":
    args = [a for a in sys.argv[1:]]
    body = args[0]
    cases = args[1:] or list(CASES)
    allok = True
    report = {}
    for c in cases:
        ok, res = run(body, c)
        report[c] = res
        allok &= ok
        print(("PASS " if ok else "FAIL ") + c, json.dumps(res), flush=True)
    json.dump(report, open(os.path.join(HERE, "last_report.json"), "w"), indent=1)
    sys.exit(0 if allok else 1)
