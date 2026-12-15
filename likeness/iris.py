"""Unwrap each iris from the close-up photo into a clean disk texture.
Lid-occluded and highlight pixels are replaced from the same radius (polar fill)."""
import cv2
import numpy as np

from . import landmarks as L

CONTOUR = {"r": (468, [469, 470, 471, 472], L.EYE_R), "l": (473, [474, 475, 476, 477], L.EYE_L)}


def extract(img, px, side, size=512, scale=4):
    c_i, cont, lid = CONTOUR[side]
    px = np.asarray(px)
    ctr = px[c_i]
    r = np.mean([np.linalg.norm(px[i] - ctr) for i in cont])
    big = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC).astype(np.float32)
    ctr_s, r_s = ctr * scale, r * scale
    lidmask = np.zeros(big.shape[:2], np.uint8)
    cv2.fillPoly(lidmask, [np.round(px[lid] * scale).astype(np.int32)], 1)
    lidmask = cv2.erode(lidmask, np.ones((5, 5), np.uint8))
    # polar unwrap: rows = radius 0..1.08 r, cols = angle
    nr, na = 128, 360
    rr = np.linspace(0, 1.08, nr)[:, None] * r_s
    aa = np.linspace(0, 2 * np.pi, na, endpoint=False)[None]
    mx = (ctr_s[0] + rr * np.cos(aa)).astype(np.float32)
    my = (ctr_s[1] - rr * np.sin(aa)).astype(np.float32)
    polar = cv2.remap(big, mx, my, cv2.INTER_LINEAR)
    valid = cv2.remap(lidmask.astype(np.float32), mx, my, cv2.INTER_NEAREST) > 0.5
    lum = polar.mean(2)
    # highlights: much brighter than the ring median
    ring_med = np.array([np.median(lum[i][valid[i]]) if valid[i].any() else 0 for i in range(nr)])
    hi = cv2.dilate((lum > (ring_med[:, None] * 1.3 + 10)).astype(np.uint8), np.ones((5, 9), np.uint8)) > 0
    shadow = (lum < ring_med[:, None] * 0.6) & (np.arange(nr)[:, None] > nr * 0.42)
    valid &= ~hi & ~shadow
    fill = polar.copy()
    for i in range(nr):
        ok = valid[i]
        if ok.sum() >= 8:
            # circular interpolation across occluded angles
            ang = np.nonzero(ok)[0]
            for ch in range(3):
                vals = polar[i, ang, ch]
                fill[i, :, ch] = np.interp(np.arange(na), np.r_[ang - na, ang, ang + na], np.r_[vals, vals, vals])
        else:
            fill[i] = fill[i - 1] if i else 0
    # re-introduce fibre detail in filled areas by borrowing the opposite angle's variation
    detail = fill - cv2.GaussianBlur(fill, (0, 0), 3)
    fill = np.where(valid[..., None], polar, fill + np.roll(detail, na // 2, axis=1) * 0.6)
    # back to a disk
    yy, xx = np.mgrid[0:size, 0:size]
    u = (xx - size / 2 + 0.5) / (size / 2)
    v = -(yy - size / 2 + 0.5) / (size / 2)
    rad = np.hypot(u, v) / 1.0 * (nr - 1) / 1.08
    ang = (np.arctan2(v, u) % (2 * np.pi)) / (2 * np.pi) * na
    disk = cv2.remap(fill.astype(np.float32), ang.astype(np.float32), rad.astype(np.float32), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_WRAP)
    alpha = np.clip((1.0 - np.hypot(u, v)) / 0.04, 0, 1)
    out = np.dstack([np.clip(disk, 0, 255), alpha * 255]).astype(np.uint8)
    return out, float(r / np.linalg.norm(px[473] - px[468]) * L.IPD_M)
