"""Likeness fitting: find landmarks on renders of the mesh, then warp the mesh so its
landmarks land on the measured ones (similarity align + thin-plate RBF), iterated.
Also provides the likeness score used to judge every round.
"""
import numpy as np


def procrustes(src, dst):
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    u, s, vt = np.linalg.svd(a.T @ b)
    d = np.eye(3)
    d[2, 2] = np.sign(np.linalg.det(u @ vt))
    r = u @ d @ vt
    sc = (s * np.diag(d)).sum() / (a ** 2).sum()
    return lambda p: (p - ms) @ r * sc + md


class TPS:
    """3D thin-plate (biharmonic, phi=r) interpolation of displacements."""

    def __init__(self, centers, disp, reg=1e-6):
        self.c = centers
        n = len(centers)
        K = np.linalg.norm(centers[:, None] - centers[None], axis=2)
        P = np.hstack([np.ones((n, 1)), centers])
        A = np.zeros((n + 4, n + 4))
        A[:n, :n] = K + reg * np.eye(n)
        A[:n, n:] = P
        A[n:, :n] = P.T
        b = np.zeros((n + 4, 3))
        b[:n] = disp
        sol = np.linalg.solve(A, b)
        self.w, self.a = sol[:n], sol[n:]

    def __call__(self, pts, chunk=20000):
        out = np.empty_like(pts)
        for i in range(0, len(pts), chunk):
            p = pts[i:i + chunk]
            K = np.linalg.norm(p[:, None] - self.c[None], axis=2)
            out[i:i + chunk] = K @ self.w + np.hstack([np.ones((len(p), 1)), p]) @ self.a
        return out


def score(det_px, tgt_px, ids=None):
    """Mean landmark distance in % of inter-ocular distance (lower is better)."""
    a, b = np.asarray(det_px), np.asarray(tgt_px)
    if ids is not None:
        a, b = a[ids], b[ids]
    iod = np.linalg.norm(np.asarray(tgt_px)[263] - np.asarray(tgt_px)[33])
    return float(np.linalg.norm(a - b, axis=1).mean() / iod * 100)
