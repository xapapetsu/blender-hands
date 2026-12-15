"""Anatomy check: measure a head's landmarks against adult anthropometric norms.

Input: 478 MediaPipe-topology landmarks in metric 3D (Blender axes: +X subject's left,
-Y forward, +Z up), e.g. work/face3d_final.npy or landmarks pinned on a fitted mesh.
Output: each measure with value, typical range, plausible range, status and a hint.
Norms: knowledge/anatomy.md (sources cited there). Female adult defaults; pass sex="male"
for the male table.
"""
import json
import math

import numpy as np

IRIS_RADIUS_MM = 5.85

NORMS = {
    # name: (unit, typical_lo, typical_hi, plausible_lo, plausible_hi, hint)
    "interpupillary": ("mm", 60, 66, 56, 70, "eye spacing; the pipeline fixes scale with this"),
    "intercanthal": ("mm", 30, 35, 27, 39, "inner-corner spacing"),
    "fissure_width_r": ("mm", 27, 31, 24, 34, "right eye opening width"),
    "fissure_width_l": ("mm", 27, 31, 24, 34, "left eye opening width"),
    "fissure_height_r": ("mm", 9, 12, 7.5, 13.5, "right eye opening height"),
    "fissure_height_l": ("mm", 9, 12, 7.5, 13.5, "left eye opening height"),
    "canthal_tilt_r": ("deg", 3, 8, -3, 13, "outer corner above inner corner (+ = upturned)"),
    "canthal_tilt_l": ("deg", 3, 8, -3, 13, "outer corner above inner corner (+ = upturned)"),
    "outercanthal": ("mm", 86, 95, 80, 102, "outer-corner spacing"),
    "nose_width": ("mm", 30, 36, 26, 42, "alar width"),
    "alar_to_intercanthal": ("ratio", 1.0, 1.25, 0.85, 1.4, "alar base is usually a little wider than eye spacing"),
    "mouth_width": ("mm", 45, 53, 39, 59, "commissure to commissure"),
    "mouth_to_nose": ("ratio", 1.35, 1.7, 1.15, 1.95, "mouth is usually ~1.5x the nose width"),
    "face_width": ("mm", 120, 138, 110, 150, "cheekbone (zygion) width"),
    "jaw_width": ("mm", 95, 118, 85, 130, "jaw angle (gonion) width"),
    "jaw_to_face": ("ratio", 0.72, 0.88, 0.65, 0.95, "lower vs upper face width; female faces taper more"),
    "philtrum": ("mm", 11, 16, 9, 19, "subnasale to upper lip border"),
    "lip_ratio": ("ratio", 1.2, 1.8, 0.9, 2.3, "lower / upper vermilion height"),
    "nasofrontal": ("deg", 125, 142, 112, 150, "brow-nasion-tip angle (profile)"),
    "nasolabial": ("deg", 95, 112, 85, 125, "columella-subnasale-lip angle (profile)"),
    "tip_projection": ("ratio", 0.5, 0.65, 0.42, 0.72, "Goode ratio: tip projection / nasal length"),
    "lower_to_middle_third": ("ratio", 1.0, 1.25, 0.85, 1.4, "subnasale-menton vs nasion-subnasale"),
    "upper_lid_iris_cover_r": ("mm", 0.3, 2.5, -1.0, 4.0, "how much of the iris top the right lid hides (neg = sclera shows above iris)"),
    "upper_lid_iris_cover_l": ("mm", 0.3, 2.5, -1.0, 4.0, "how much of the iris top the left lid hides"),
    "lower_lid_iris_gap_r": ("mm", -1.0, 1.0, -2.5, 2.5, "lower lid to iris bottom (+ = sclera shows below iris)"),
    "lower_lid_iris_gap_l": ("mm", -1.0, 1.0, -2.5, 2.5, "lower lid to iris bottom"),
    "asymmetry": ("mm", 0.8, 3.5, 0.4, 6.0, "mean left/right mismatch; real faces are never perfect (<0.4 looks mirrored)"),
}
MALE_OVERRIDES = {
    "interpupillary": (62, 70, 58, 74), "intercanthal": (31, 36, 28, 40), "outercanthal": (90, 100, 84, 106),
    "nose_width": (33, 40, 29, 46), "mouth_width": (48, 56, 42, 62), "face_width": (130, 148, 118, 160),
    "jaw_width": (105, 128, 92, 140), "jaw_to_face": (0.78, 0.92, 0.7, 0.98), "nasofrontal": (120, 138, 110, 148),
    "nasolabial": (90, 108, 80, 120), "canthal_tilt_r": (1, 6, -4, 11), "canthal_tilt_l": (1, 6, -4, 11),
}


def _d(p, a, b):
    return float(np.linalg.norm(p[a] - p[b]) * 1000)


def _angle_yz(p, a, v, b):
    """Profile-plane angle at vertex v (degrees), using (y, z)."""
    u = p[a][[1, 2]] - p[v][[1, 2]]
    w = p[b][[1, 2]] - p[v][[1, 2]]
    c = np.dot(u, w) / (np.linalg.norm(u) * np.linalg.norm(w) + 1e-12)
    return float(math.degrees(math.acos(np.clip(c, -1, 1))))


def measure(p):
    p = np.asarray(p, float)
    m = {}
    m["interpupillary"] = _d(p, 468, 473)
    m["intercanthal"] = _d(p, 133, 362)
    m["fissure_width_r"] = _d(p, 33, 133)
    m["fissure_width_l"] = _d(p, 263, 362)
    m["fissure_height_r"] = _d(p, 159, 145)
    m["fissure_height_l"] = _d(p, 386, 374)
    m["canthal_tilt_r"] = math.degrees(math.atan2(p[33, 2] - p[133, 2], abs(p[33, 0] - p[133, 0])))
    m["canthal_tilt_l"] = math.degrees(math.atan2(p[263, 2] - p[362, 2], abs(p[263, 0] - p[362, 0])))
    m["outercanthal"] = _d(p, 33, 263)
    m["nose_width"] = _d(p, 129, 358)
    m["alar_to_intercanthal"] = m["nose_width"] / m["intercanthal"]
    m["mouth_width"] = _d(p, 61, 291)
    m["mouth_to_nose"] = m["mouth_width"] / m["nose_width"]
    m["face_width"] = _d(p, 234, 454)
    m["jaw_width"] = _d(p, 172, 397)
    m["jaw_to_face"] = m["jaw_width"] / m["face_width"]
    m["philtrum"] = _d(p, 2, 0)
    up, lo = abs(p[0, 2] - p[13, 2]), abs(p[14, 2] - p[17, 2])
    m["lip_ratio"] = float(lo / max(up, 1e-6))
    m["nasofrontal"] = _angle_yz(p, 9, 168, 1)
    m["nasolabial"] = _angle_yz(p, 19, 2, 0)
    nasal_len = np.linalg.norm((p[168] - p[1])[[1, 2]])
    alar_y = (p[129, 1] + p[358, 1]) / 2
    m["tip_projection"] = float(abs(alar_y - p[1, 1]) / max(nasal_len, 1e-6))
    m["lower_to_middle_third"] = abs(p[2, 2] - p[152, 2]) / max(abs(p[168, 2] - p[2, 2]), 1e-6)
    for side, iris, up_lid, lo_lid in (("r", 468, 159, 145), ("l", 473, 386, 374)):
        top = p[iris, 2] + IRIS_RADIUS_MM / 1000
        bot = p[iris, 2] - IRIS_RADIUS_MM / 1000
        m[f"upper_lid_iris_cover_{side}"] = float((top - p[up_lid, 2]) * 1000)
        m[f"lower_lid_iris_gap_{side}"] = float((bot - p[lo_lid, 2]) * 1000)
    # asymmetry about the face's own best-fit midline (mirror, then rigid ICP back onto itself)
    q = p[:468][~np.isnan(p[:468, 0])]
    mir = q * np.array([-1, 1, 1])
    for _ in range(12):
        nn = np.linalg.norm(mir[:, None, :] - q[None], axis=2).argmin(1)
        tgt = q[nn]
        ms, mt = mir.mean(0), tgt.mean(0)
        u, _, vt = np.linalg.svd((mir - ms).T @ (tgt - mt))
        r = u @ vt
        if np.linalg.det(r) < 0:
            u[:, -1] *= -1
            r = u @ vt
        mir = (mir - ms) @ r + mt
    dd = np.linalg.norm(mir[:, None, :] - q[None], axis=2).min(1)
    m["asymmetry"] = float(dd.mean() * 1000)
    return m


def check(p, sex="female"):
    """Landmarks may contain NaN (not found / ray missed); measures that need them are skipped."""
    p = np.array(p, float)
    y = p[:468, 1]
    med = np.nanmedian(y)
    p[np.abs(p[:, 1] - med) > 0.07] = np.nan      # rays that went through an eye/mouth hole
    vals = measure(p)
    rows = []
    for k, v in vals.items():
        if v is None or not np.isfinite(v):
            rows.append({"measure": k, "value": None, "status": "missing", "hint": "landmark not found"})
            continue
        unit, tl, th, pl, ph, hint = NORMS[k]
        if sex == "male" and k in MALE_OVERRIDES:
            tl, th, pl, ph = MALE_OVERRIDES[k]
        if tl <= v <= th:
            status = "typical"
        elif pl <= v <= ph:
            status = "unusual"
        else:
            status = "implausible"
        rows.append({"measure": k, "value": round(v, 2), "unit": unit, "typical": [tl, th],
                     "plausible": [pl, ph], "status": status, "hint": hint})
    summary = {s: sum(r["status"] == s for r in rows) for s in ("typical", "unusual", "implausible", "missing")}
    return {"sex": sex, "summary": summary, "checks": rows}


def report_text(res):
    lines = [f"anatomy check ({res['sex']}): {res['summary']}"]
    for r in res["checks"]:
        if r["status"] == "missing":
            lines.append(f"? {r['measure']:<24} (landmark not found)")
            continue
        flag = {"typical": "  ", "unusual": "~ ", "implausible": "!!"}[r["status"]]
        lines.append(f"{flag}{r['measure']:<24} {r['value']:>8} {r['unit']:<5} typical {r['typical']}  ({r['hint']})")
    return "\n".join(lines)


def export_norms(path):
    json.dump({"female": {k: {"unit": v[0], "typical": v[1:3], "plausible": v[3:5], "hint": v[5]} for k, v in NORMS.items()},
               "male_overrides": {k: {"typical": v[:2], "plausible": v[2:]} for k, v in MALE_OVERRIDES.items()}},
              open(path, "w"), indent=1)
