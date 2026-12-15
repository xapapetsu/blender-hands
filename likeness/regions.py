"""Hair regions without Blender dependencies (usable from plain Python)."""
import math

import numpy as np

from . import landmarks as L


def _head_frame(target):
    ear_level = target[L.EYE_OUT_R, 2]
    center = np.array([0.0, target[:468, 1].max() + 0.035, ear_level + 0.02])
    return center


def scalp_mask(P, target, center):
    """True for vertices that grow hair. Hairline: forehead top at the front, dipping
    past the temples to the top of the ears, down to the nape at the back."""
    d = P - center
    az = np.degrees(np.arctan2(d[:, 0], -d[:, 1]))     # 0 = front, +-180 = back
    el = np.degrees(np.arctan2(d[:, 2], np.hypot(d[:, 0], d[:, 1])))
    fh = target[10] - center
    el_front = math.degrees(math.atan2(fh[2], math.hypot(fh[0], fh[1]))) - 1.5
    a = np.abs(az)
    #            front      temple     above ear  behind ear  nape
    knots_a = [0, 30, 55, 80, 105, 140, 180]
    knots_e = [el_front, el_front - 2, el_front - 12, 12, 0, -30, -38]
    lim = np.interp(a, knots_a, knots_e)
    return el > lim, az, el




# ---------------------------------------------------------------- face region masks (skin v2)
FACE_REGIONS = {
    # name: (landmark ids, sigma metres)
    "r_tzone": ([10, 151, 9, 8, 168, 6, 197, 195, 5], 0.012),
    "r_nosetip": ([1, 4, 5, 45, 275, 220, 440], 0.007),
    "r_cheek": ([205, 50, 123, 187, 425, 280, 352, 411], 0.014),
    "r_lid": ([159, 158, 160, 157, 161, 27, 28, 29, 30, 56, 386, 385, 387, 384, 388, 257, 258, 259, 260, 286], 0.0045),
    "r_lashline": ([33, 246, 161, 160, 159, 158, 157, 173, 263, 466, 388, 387, 386, 385, 384, 398], 0.0018),
    "r_undereye": ([230, 231, 229, 228, 450, 451, 449, 448], 0.006),
    "r_chin": ([152, 175, 199, 200, 18], 0.01),
}
LIP_OUTER = [61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185]


def face_masks(P, target):
    """Per-vertex soft masks (0..1) from 3-D landmarks. Lips use the projected outer-lip polygon
    (sharp, makeup-ready edge, ~0.6 mm feather) gated by depth so the teeth/chin are excluded."""
    from matplotlib.path import Path
    from scipy.spatial import cKDTree
    out = {}
    for name, (ids, sig) in FACE_REGIONS.items():
        tree = cKDTree(target[ids])
        d, _ = tree.query(P, k=1)
        out[name] = np.exp(-0.5 * (d / sig) ** 2).astype(np.float32)
    lip = target[LIP_OUTER]
    poly = Path(lip[:, [0, 2]])
    inside = poly.contains_points(P[:, [0, 2]], radius=0.0)
    tree = cKDTree(lip)
    d, idx = tree.query(P, k=1)
    depth_ok = np.abs(P[:, 1] - lip[idx, 1]) < 0.012
    # feather: distance to the polygon edge (approx. by nearest landmark distance)
    soft = np.clip(1 - np.maximum(d - 0.0008, 0) / 0.0012, 0, 1)
    out["r_lips"] = np.where(depth_ok & (inside | (soft > 0)), np.where(inside, 1.0, soft), 0.0).astype(np.float32)
    return out
