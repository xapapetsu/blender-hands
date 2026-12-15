"""Measure the face: landmarks on every usable view, fuse to metric 3D, then calibrate the
detector's depth against the profile photo's silhouette.  -> work/face3d_cal.npy"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import numpy as np  # noqa: E402
from scipy.optimize import least_squares  # noqa: E402
from likeness import landmarks as L  # noqa: E402
from likeness import profile as PR  # noqa: E402

dets = {}
for k in ("closeup", "front", "tq_left", "tq_right"):
    if os.path.exists(f"ref/{k}.png"):
        d = L.detect(f"ref/{k}.png")
        print(k, "face found" if d else "no face")
        if d:
            dets[k] = d
json.dump(dets, open("work/landmarks_2d.json", "w"))
order = [k for k in ("closeup", "front", "tq_left", "tq_right") if k in dets]
pts, spread = L.fuse([dets[k] for k in order], [2.0 if k == "closeup" else 1.0 for k in order])
np.save("work/face3d.npy", pts)
print(f"fused {len(order)} views, spread {spread*1000:.2f} mm")

sil = PR.trace("ref/profile.png")
nas_r, tip_r, men_r = PR.anchors(sil)
P = pts[PR.MIDLINE]
H = len(sil)


def res(p):
    s, k, ox, oy = p
    rows = oy - s * P[:, 2]
    xs = np.interp(rows, np.arange(H), np.nan_to_num(sil, nan=np.nanmax(sil)))
    return np.concatenate([xs - (ox + s * k * P[:, 1]), [(oy - s * pts[PR.MENTON, 2]) - men_r,
                                                          (oy - s * pts[PR.NOSE_TIP, 2]) - tip_r]])


best = None
for s0 in (800, 1000, 1200):
    for k0 in (0.6, 0.8, 1.0):
        for oy0 in (tip_r - 40, tip_r - 20, tip_r):
            f = least_squares(res, [s0, k0, np.nanmin(sil) + 30, oy0])
            c = np.abs(f.fun[:-2]).mean() + 10 * (abs(f.fun[-1]) + abs(f.fun[-2]))
            if 0.4 < f.x[1] < 1.3 and (best is None or c < best[0]):
                best = (c, f)
fit = best[1]
k = float(fit.x[1])
cal = pts.copy()
cal[:, 1] *= k
np.save("work/face3d_cal.npy", cal)
json.dump({"depth_scale": k, "profile_fit_err_px": float(np.abs(fit.fun[:-2]).mean())},
          open("work/measure_log.json", "w"), indent=1)
print(f"depth scale from profile: {k:.3f} (fit error {np.abs(fit.fun[:-2]).mean():.1f}px)")
