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


