"""Shape-from-silhouette refinement: make the head's outline match the photos.

profile: the face edge in the profile photo (forehead -> nose -> lips -> chin -> under-chin ->
         neck) drives midline depth.
front:   the jaw / neck contour in the front photo drives width below the mouth corners.
Both are mapped into model space with a similarity fitted on landmarks, and applied as smooth,
localized displacement fields (so the nose moves as a nose, the chin as a chin).
"""
import cv2
import numpy as np

from . import landmarks as L
from . import profile as PR


def strict_skin(img, seed_xy):
    hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0].astype(int), hsv[..., 1] / 255.0, hsv[..., 2] / 255.0
    m = (((h >= 2) & (h <= 16)) & (s > 0.18) & (s < 0.72) & (v > 0.30)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab = cv2.connectedComponents(m)
    sx, sy = int(seed_xy[0]), int(seed_xy[1])
    k = lab[sy, sx]
    if k == 0:  # seed fell in a hole: take the component nearest the seed
        ys, xs = np.nonzero(lab)
        i = np.argmin((xs - sx) ** 2 + (ys - sy) ** 2)
        k = lab[ys[i], xs[i]]
    m = (lab == k).astype(np.uint8)
    return cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8)) > 0


def _sim2d(src, dst):
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    u, s, vt = np.linalg.svd(a.T @ b)
    r = u @ vt
    if np.linalg.det(r) < 0:
        u[:, -1] *= -1
        r = u @ vt
    sc = s.sum() / (a ** 2).sum()
    return lambda p: (np.asarray(p, float) - ms) @ r * sc + md, sc


def front_contour(img, px, target):
    """Rows from the mouth corners down the neck: (z, x_left, x_right) in model space."""
    px = np.asarray(px)[:468]
    to_model, sc = _sim2d(np.stack([px[:, 0], -px[:, 1]], 1), target[:468][:, [0, 2]])
    mask = strict_skin(img, px[L.NOSE_TIP])
    r0 = int(px[[61, 291], 1].mean())
    chin_r = int(px[L.CHIN, 1])
    out = []
    prev_w = None
    for r in range(r0, min(mask.shape[0], chin_r + int((chin_r - r0) * 1.6))):
        xs = np.nonzero(mask[r])[0]
        if len(xs) < 4:
            break
        w = xs[-1] - xs[0]
        if prev_w is not None and r > chin_r and w > prev_w * 1.25:
            break                     # reached the shoulders / choker edge
        prev_w = w
        (xl, z), (xr, _) = to_model([[xs[0], -r], [xs[-1], -r]])
        out.append((z, xl, xr))
    return np.array(out)


def profile_curve(sil, face, facing="left", rows_below_menton=45):
    """Photo face edge mapped to model (y, z); same similarity as PR.midline_depths."""
    nas_r, tip_r, men_r = PR.anchors(sil)
    sign = 1 if facing == "left" else -1
    src = np.array([[sil[nas_r], nas_r], [sil[tip_r], tip_r], [sil[men_r], men_r]], float)
    src[:, 0] *= sign
    src[:, 1] *= -1
    dst = face[[PR.NASION, PR.NOSE_TIP, PR.MENTON]][:, [1, 2]]
    to_model, _ = _sim2d(src, dst)
    rows = np.arange(len(sil))
    ok = (rows > nas_r - 25) & (rows <= men_r + rows_below_menton) & ~np.isnan(sil)
    yz = to_model(np.stack([sign * sil[ok], -rows[ok]], 1))
    return yz[np.argsort(yz[:, 1])]


def _sigma_profile(z, face):
    tip, nasion, mouth = face[L.NOSE_TIP, 2], face[168, 2], face[13, 2]
    if face[2, 2] - 0.004 < z < nasion:     # nose
        return 0.010
    if mouth - 0.01 < z <= face[2, 2] - 0.004:  # lips
        return 0.016
    return 0.028                            # forehead, chin, neck


def apply_profile(P, face, curve, damp=0.8, bin_m=0.002):
    """Move the front midline to the photo's profile, with lateral falloff."""
    ear_y = face[:468, 1].max()
    front = P[:, 1] < ear_y
    mid = front & (np.abs(P[:, 0]) < 0.005)
    zs = np.arange(curve[:, 1].min(), curve[:, 1].max(), bin_m)
    D = np.full(len(zs), np.nan)
    for i, z in enumerate(zs):
        sel = mid & (np.abs(P[:, 2] - z) < bin_m)
        if sel.sum() == 0:
            continue
        ym = P[sel, 1].min()
        yt = np.interp(z, curve[:, 1], curve[:, 0])
        D[i] = yt - ym
    ok = ~np.isnan(D)
    if ok.sum() < 3:
        return P, float("nan")
    zs, D = zs[ok], D[ok]
    D = np.convolve(np.pad(D, 2, mode="edge"), np.ones(5) / 5, "valid")
    err = float(np.abs(D).mean())
    dz = np.interp(P[:, 2], zs, D, left=0, right=0)
    edge = np.clip(np.minimum((P[:, 2] - zs[0]) / 0.018, (zs[-1] - P[:, 2]) / 0.008), 0, 1)
    sig = np.array([_sigma_profile(z, face) for z in P[:, 2]])
    w = np.exp(-(P[:, 0] / sig) ** 2) * front * edge
    Q = P.copy()
    Q[:, 1] += dz * w * damp
    return Q, err


def apply_front(P, face, contour, damp=0.8, bin_m=0.002):
    """Match the jaw / neck width seen from the front."""
    if len(contour) < 5:
        return P, float("nan")
    ear_y = face[:468, 1].max() + 0.02
    front = P[:, 1] < ear_y
    zs = contour[:, 0]
    Q = P.copy()
    errs = []
    for side, col in ((-1, 1), (1, 2)):
        tgt = contour[:, col] * side          # positive distance from midline
        D = np.full(len(zs), np.nan)
        for i, z in enumerate(zs):
            sel = front & (np.abs(P[:, 2] - z) < bin_m) & (P[:, 0] * side > 0)
            if sel.sum() == 0:
                continue
            D[i] = tgt[i] - (P[sel, 0] * side).max()
        ok = ~np.isnan(D)
        if ok.sum() < 3:
            continue
        z2, D2 = zs[ok], D[ok]
        order = np.argsort(z2)
        z2, D2 = z2[order], D2[order]
        D2 = np.convolve(np.pad(D2, 3, mode="edge"), np.ones(7) / 7, "valid")
        errs.append(np.abs(D2).mean())
        dx = np.interp(P[:, 2], z2, D2, left=0, right=0)
        edge = np.clip(np.minimum(P[:, 2] - z2[0], z2[-1] - P[:, 2]) / 0.01, 0, 1)
        # strongest at the outline, fading toward the centre of the face
        xr = np.clip(P[:, 0] * side, 0, None)
        reach = np.array([(P[(np.abs(P[:, 2] - z) < bin_m) & front & (P[:, 0] * side > 0), 0] * side).max()
                          if ((np.abs(P[:, 2] - z) < bin_m) & front & (P[:, 0] * side > 0)).any() else 1.0
                          for z in z2])
        rz = np.interp(P[:, 2], z2, reach)
        w = np.clip(xr / np.maximum(rz, 1e-3), 0, 1) ** 2 * edge * (P[:, 0] * side > 0)
        Q[:, 0] += side * dx * w * damp
    return Q, float(np.mean(errs)) if errs else float("nan")
