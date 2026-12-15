"""Project reference photos onto the head's UV texture.

For each photo: solve its camera from the measured landmarks (PnP + focal search), z-buffer
the mesh in that camera for occlusion, then blend all photos per texel weighted by
how squarely the surface faces the camera and by photo resolution.
"""
import cv2
import numpy as np

from . import landmarks as L


def solve_camera(obj3d, img2d, size, fmuls=None):
    """PnP with a focal search. Rejects mirror solutions (camera behind the face) and
    implausibly close cameras."""
    w, h = size
    best = None
    center = obj3d.mean(0)
    for fmul in (fmuls if fmuls is not None else np.geomspace(1.5, 14, 28)):
        f = fmul * max(w, h)
        K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]], float)
        for flag in (cv2.SOLVEPNP_SQPNP, cv2.SOLVEPNP_EPNP):
            try:
                ok, rv, tv = cv2.solvePnP(obj3d, img2d, K, None, flags=flag)
                if ok:
                    rv, tv = cv2.solvePnPRefineLM(obj3d, img2d, K, None, rv, tv)
            except cv2.error:
                continue
            if not ok:
                continue
            R, _ = cv2.Rodrigues(rv)
            cam = -R.T @ tv.ravel()
            if cam[1] - center[1] > -0.05 or np.linalg.norm(cam - center) < 0.4:
                continue        # behind the face or absurdly close
            pr, _ = cv2.projectPoints(obj3d, rv, tv, K, None)
            err = np.linalg.norm(pr[:, 0] - img2d, axis=1).mean()
            if best is None or err < best[0]:
                best = (err, K, rv, tv)
    return best


def project_pts(P, K, rv, tv):
    R, _ = cv2.Rodrigues(rv)
    pc = P @ R.T + tv.ravel()
    uv = pc[:, :2] / pc[:, 2:3] * np.array([K[0, 0], K[1, 1]]) + K[:2, 2]
    return uv, pc[:, 2], R


def zbuffer(V, T, K, rv, tv, size):
    w, h = size
    uv, z, _ = project_pts(V, K, rv, tv)
    zb = np.full((h, w), np.inf, np.float32)
    tz = z[T].mean(1)
    order = np.argsort(-tz)        # painter's: far first, near overwrite
    for t in order:
        poly = np.round(uv[T[t]]).astype(np.int32)
        cv2.fillConvexPoly(zb, poly, float(tz[t]))
    return zb


def skin_mask(img_rgb, feat_polys, seed):
    """Skin the photo actually shows: strict skin colour connected to the face, plus the
    facial features (eyes, brows, lips). Hair, choker, necklace, straps, earrings -> 0."""
    from .silhouette import strict_skin
    skin = strict_skin(img_rgb, seed).astype(np.uint8)
    skin = cv2.erode(skin, np.ones((3, 3), np.uint8))
    feat = np.zeros(img_rgb.shape[:2], np.uint8)
    for poly in feat_polys:
        hull = cv2.convexHull(np.round(poly).astype(np.int32))
        cv2.fillConvexPoly(feat, hull, 1)
    feat = cv2.dilate(feat, np.ones((5, 5), np.uint8))
    # outlier rejection: compare each pixel to the local skin colour (Lab); accessories,
    # stray hair strands and jewellery differ far more than freckles or blush do
    lab = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    m0 = skin.astype(np.float32)
    for _ in range(2):
        num = cv2.GaussianBlur(lab * m0[..., None], (0, 0), 9)
        den = cv2.GaussianBlur(m0, (0, 0), 9)[..., None] + 1e-4
        local = num / den
        de = np.linalg.norm((lab - local) * np.array([0.6, 1.0, 1.0]), axis=2)
        m0 = (skin > 0) & (de < 28)
        m0 = m0.astype(np.float32)
    bad = cv2.dilate(((skin > 0) & (m0 == 0)).astype(np.uint8), np.ones((5, 5), np.uint8))
    skin = (skin > 0) & (bad == 0)
    m = ((skin > 0) | (feat > 0)).astype(np.float32)
    return cv2.GaussianBlur(m, (0, 0), 1.2)


SH_C = np.array([0.282095, 0.488603, 0.488603, 0.488603, 1.092548, 1.092548, 0.315392, 1.092548, 0.546274])


def sh9(n):
    x, y, z = n[:, 0], n[:, 1], n[:, 2]
    return np.stack([np.ones_like(x), y, z, x, x * y, y * z, 3 * z * z - 1, x * z, x * x - y * y], 1) * SH_C


def delight(col, nrm, mask, strength=0.7):
    """Fit 2nd-order spherical-harmonic lighting to skin luminance, divide it out."""
    lum = col @ np.array([0.299, 0.587, 0.114])
    sel = mask & (lum > 15)
    if sel.sum() < 500:
        return col, None
    B = sh9(nrm[sel])
    c, *_ = np.linalg.lstsq(B, lum[sel], rcond=None)
    S = sh9(nrm) @ c
    S = np.clip(S / np.median(S[sel]), 0.4, 2.2)
    return col / (S[:, None] ** strength), c


def _sample(img, uv, width=2048):
    n = len(uv)
    pad = (-n) % width
    u = np.pad(uv[:, 0], (0, pad)).astype(np.float32).reshape(-1, width)
    v = np.pad(uv[:, 1], (0, pad)).astype(np.float32).reshape(-1, width)
    out = cv2.remap(img, u, v, cv2.INTER_LINEAR)
    ch = 1 if out.ndim == 2 else out.shape[2]
    return out.reshape(-1, ch)[:n]


def project_views(pos, nrm, cover, V, T, target, views, power=3.0):
    """views: list of dicts {img (RGB uint8), px (478x2 detected), weight}."""
    H, Wt = cover.shape
    acc = np.zeros((H, Wt, 3), np.float64)
    wsum = np.zeros((H, Wt), np.float64)
    P = pos[cover]
    N = nrm[cover]
    report = []
    ids = np.arange(468)
    for v in views:
        img = v["img"]
        h, w = img.shape[:2]
        err, K, rv, tv = solve_camera(target[ids].astype(np.float64), np.asarray(v["px"])[ids].astype(np.float64), (w, h))
        zb = zbuffer(V, T, K, rv, tv, (w, h))
        uv, z, R = project_pts(P, K, rv, tv)
        cam = -R.T @ tv.ravel()
        vd = cam - P
        vd /= np.linalg.norm(vd, axis=1, keepdims=True)
        facing = np.clip((N * vd).sum(1), 0, 1)
        xi, yi = np.round(uv[:, 0]).astype(int), np.round(uv[:, 1]).astype(int)
        inside = (xi >= 1) & (yi >= 1) & (xi < w - 1) & (yi < h - 1)
        vis = np.zeros(len(P), bool)
        vis[inside] = z[inside] <= zb[yi[inside], xi[inside]] + 0.004
        feats = [project_pts(target[ids_], K, rv, tv)[0] for ids_ in
                 (L.EYE_R, L.EYE_L, L.BROW_R, L.BROW_L, L.LIPS_OUTER)]
        sm = skin_mask(img, feats, np.asarray(v["px"])[L.NOSE_TIP])
        col = _sample(img.astype(np.float32), uv).reshape(-1, 3)
        skin_w = _sample(sm, uv).ravel()
        # pixels per meter at the face ~ photo resolution factor
        res = K[0, 0] / max(np.median(z[vis]) if vis.any() else 1, 1e-3) / 1000.0
        col, _sh = delight(col, N, vis & (skin_w > 0.9) & (facing > 0.3), v.get("delight", 0.7))
        wv = (facing ** power) * vis * np.where(skin_w > 0.6, skin_w, 0.0) * v.get("weight", 1.0) * res
        wv[facing < 0.15] = 0
        a = np.zeros((H, Wt, 3)); a[cover] = col * wv[:, None]
        b = np.zeros((H, Wt)); b[cover] = wv
        acc += a
        wsum += b
        report.append({"view": v["name"], "reproj_px": round(float(err), 2), "focal_px": round(float(K[0, 0]), 1),
                       "texels": int((wv > 0).sum()),
                       "K": K.tolist(), "rvec": rv.ravel().tolist(), "tvec": tv.ravel().tolist(), "size": [w, h]})
    tex = np.zeros((H, Wt, 3), np.float32)
    hit = wsum > max(1e-6, 0.15 * np.percentile(wsum[wsum > 0], 50)) if (wsum > 0).any() else wsum > 1e-6
    tex[hit] = (acc[hit] / wsum[hit, None])
    return tex, hit, wsum, report


def fill(tex, hit, cover, base_color):
    """Fill texels no photo saw: inpaint near known skin, then a flat skin tone, then dilate
    past UV island borders so mip-mapping never pulls in black."""
    t = tex.copy()
    t[~hit] = base_color
    small = cv2.resize(t, (512, 512), interpolation=cv2.INTER_AREA)
    known = cv2.resize(hit.astype(np.uint8), (512, 512), interpolation=cv2.INTER_NEAREST)
    # inpaint only near projected skin: far away (other body islands) the flat measured tone is right,
    # and long-range inpainting drags lip/cheek colours onto hands and feet
    near = cv2.distanceTransform((1 - known).astype(np.uint8), cv2.DIST_L2, 5) < 24
    mask = ((1 - known).astype(bool) & near).astype(np.uint8)
    small = cv2.inpaint(np.clip(small, 0, 255).astype(np.uint8), mask, 9, cv2.INPAINT_TELEA)
    big = cv2.resize(small, (tex.shape[1], tex.shape[0]), interpolation=cv2.INTER_CUBIC).astype(np.float32)
    # soften the boundary between projected and inpainted texels
    m = cv2.GaussianBlur(hit.astype(np.float32), (0, 0), 6)
    out = tex * m[..., None] + big * (1 - m[..., None])
    out[~hit & cover] = big[~hit & cover]
    # dilate colours past island borders
    o8 = np.clip(out, 0, 255).astype(np.uint8)
    o8 = cv2.inpaint(o8, (~cover).astype(np.uint8), 3, cv2.INPAINT_TELEA) if False else o8
    for _ in range(8):
        d = cv2.dilate(o8, np.ones((3, 3), np.uint8))
        o8 = np.where(cover[..., None], o8, d)
        cover = cv2.dilate(cover.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    return o8
