"""Use the profile photo as the authority for midline depth (forehead, nose, lips, chin).

The photo's face edge is traced row by row; two anchor landmarks (nasion, chin) fix the
vertical scale, then every midline landmark gets its depth read off the photo.
"""
import numpy as np
from PIL import Image

MIDLINE = [151, 9, 8, 168, 6, 197, 195, 5, 4, 1, 19, 94, 2, 164, 0, 11, 12, 13, 14, 15, 16, 17, 18,
           200, 199, 175, 152]
NASION, MENTON, NOSE_TIP = 168, 152, 1


def trace(path, bg=(50, 49, 50), x0=22, x1=170, thresh=70):
    im = np.asarray(Image.open(path).convert("RGB")).astype(int)
    diff = np.abs(im - np.array(bg)).sum(2)
    sil = np.full(im.shape[0], np.nan)
    for y in range(im.shape[0]):
        xs = np.nonzero(diff[y, x0:x1] > thresh)[0]
        if len(xs):
            sil[y] = xs[0] + x0
    return sil


def anchors(sil, row_lo=150, row_hi=300):
    """nasion = deepest point above the nose; nose tip = most forward; menton = last row before
    the under-chin jump."""
    rows = np.arange(len(sil))
    r = rows[(rows >= row_lo) & (rows < row_hi) & ~np.isnan(sil)]
    tip = r[np.argmin(sil[r])]
    up = r[r < tip]
    nasion = up[np.argmax(sil[up])]
    lo = r[r > tip]
    jump = lo[np.nonzero(np.diff(sil[lo]) > 15)[0][0]]
    return int(nasion), int(tip), int(jump)


def midline_depths(face, sil, facing="left"):
    """Return {landmark: new_y} for midline landmarks, read from the photo silhouette.
    A 2D similarity (scale + head pitch + offset) maps photo (col,row) to model (y,z),
    fitted on nasion / nose tip / menton."""
    nas_r, tip_r, men_r = anchors(sil)
    sign = 1 if facing == "left" else -1
    src = np.array([[sil[nas_r], nas_r], [sil[tip_r], tip_r], [sil[men_r], men_r]], float)
    src[:, 0] *= sign
    src[:, 1] *= -1                                  # rows grow downward
    dst = face[[NASION, NOSE_TIP, MENTON]][:, [1, 2]]
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    u, sv, vt = np.linalg.svd(a.T @ b)
    r = u @ vt
    if np.linalg.det(r) < 0:
        u[:, -1] *= -1
        r = u @ vt
    sc = sv.sum() / (a ** 2).sum()
    rows = np.arange(len(sil))
    okr = (rows > nas_r - 40) & (rows <= men_r) & ~np.isnan(sil)
    pts = np.stack([sign * sil[okr], -rows[okr]], 1)
    yz = (pts - ms) @ r * sc + md                    # silhouette in model (y, z)
    order = np.argsort(yz[:, 1])
    out = {i: float(np.interp(face[i, 2], yz[order, 1], yz[order, 0])) for i in MIDLINE}
    pitch = float(np.degrees(np.arctan2(r[0, 1], r[0, 0])))
    return out, {"nasion_row": nas_r, "tip_row": tip_r, "menton_row": men_r,
                 "px_per_m": 1 / sc, "pitch_deg": pitch}


def _old_midline_depths(face, sil, facing="left"):
    nas_r, tip_r, men_r = anchors(sil)
    s = (men_r - nas_r) / (face[NASION, 2] - face[MENTON, 2])      # px per meter (vertical)
    sign = 1 if facing == "left" else -1                           # toward viewer = -Y
    out = {}
    for i in MIDLINE:
        row = nas_r + (face[NASION, 2] - face[i, 2]) * s
        x = np.interp(row, np.arange(len(sil)), np.nan_to_num(sil, nan=np.nanmax(sil)))
        x_nas = sil[nas_r]
        out[i] = face[NASION, 1] + sign * (x - x_nas) / s
    return out, {"nasion_row": nas_r, "tip_row": tip_r, "menton_row": men_r, "px_per_m": s}
