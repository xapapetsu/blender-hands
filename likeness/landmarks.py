"""Measure the face in reference photos.

detect(path)  -> 478 landmarks: pixel xy + mediapipe relative depth, + blendshapes
fuse(views)   -> one metric 3D landmark set (meters, Blender axes: +X = image right /
                 subject's left, -Y = toward viewer, +Z = up), averaged over several photos
                 after removing each photo's head pose.
"""
import json
import os

import numpy as np

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "face_landmarker.task")

# useful landmark ids (mediapipe face mesh topology)
IRIS_R, IRIS_L = 468, 473          # image-left iris, image-right iris
EYE_OUT_R, EYE_OUT_L = 33, 263
EYE_IN_R, EYE_IN_L = 133, 362
CHIN, FOREHEAD, NOSE_TIP = 152, 10, 1
EYE_R = [33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246]
EYE_L = [263, 249, 390, 373, 374, 380, 381, 382, 362, 398, 384, 385, 386, 387, 388, 466]
LIPS_INNER_UP = [78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308]
LIPS_INNER_LO = [78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308]
LIPS_OUTER = [61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 375, 321, 405, 314, 17, 84, 181, 91, 146]
FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377,
             152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
BROW_R = [70, 63, 105, 66, 107, 55, 65, 52, 53, 46]
BROW_L = [300, 293, 334, 296, 336, 285, 295, 282, 283, 276]
NOSTRIL_R, NOSTRIL_L = [98, 97, 2, 326, 327], [327, 326, 2, 97, 98]
ALAR_R, ALAR_L = 129, 358   # nostril wings

IPD_M = 0.062  # assumed interpupillary distance (adult female average)

_det = None


def _detector():
    global _det
    if _det is None:
        from mediapipe.tasks.python import BaseOptions, vision
        opt = vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=MODEL),
                                           output_face_blendshapes=True,
                                           output_facial_transformation_matrixes=True, num_faces=1)
        _det = vision.FaceLandmarker.create_from_options(opt)
    return _det


def detect(path):
    import mediapipe as mp
    from PIL import Image
    w, h = Image.open(path).size
    r = _detector().detect(mp.Image.create_from_file(path))
    if not r.face_landmarks:
        return None
    lm = np.array([[p.x * w, p.y * h, p.z * w] for p in r.face_landmarks[0]])
    bs = {b.category_name: round(b.score, 3) for b in r.face_blendshapes[0]} if r.face_blendshapes else {}
    return {"path": path, "size": [w, h], "px": lm[:, :2].tolist(), "depth": lm[:, 2].tolist(),
            "blendshapes": bs}


def _to_3d(d):
    px = np.array(d["px"])
    z = np.array(d["depth"])
    # x right, y up, z toward viewer
    return np.stack([px[:, 0], -px[:, 1], -z], 1)


def _procrustes(src, dst):
    """Similarity transform mapping src -> dst (least squares)."""
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    u, s, vt = np.linalg.svd(a.T @ b)
    dfix = np.eye(3)
    dfix[2, 2] = np.sign(np.linalg.det(u @ vt))
    r = u @ dfix @ vt
    sc = (s * np.diag(dfix)).sum() / (a ** 2).sum()
    return sc, r, ms, md


def _frontalize(p):
    """Rotate so eyes are level along +x, face looks toward +z, chin->forehead is +y."""
    x = p[EYE_OUT_L] - p[EYE_OUT_R]
    x /= np.linalg.norm(x)
    up = p[FOREHEAD] - p[CHIN]
    up -= x * up.dot(x)
    up /= np.linalg.norm(up)
    fwd = np.cross(x, up)
    rot = np.stack([x, up, fwd])
    q = (p - p[[IRIS_R, IRIS_L]].mean(0)) @ rot.T
    return q


def fuse(dets, weights=None):
    """Average several views into one frontal metric landmark set (Blender coordinates, meters)."""
    shapes = [_to_3d(d) for d in dets]
    ref = _frontalize(shapes[0])
    acc = np.zeros_like(ref)
    wsum = 0.0
    weights = weights or [1.0] * len(shapes)
    aligned = []
    for s, w in zip(shapes, weights):
        sc, r, ms, md = _procrustes(s, ref)
        a = (s - ms) @ r * sc + md
        aligned.append(a)
        acc += a * w
        wsum += w
    p = acc / wsum
    p = _frontalize(p)
    ipd = np.linalg.norm(p[IRIS_L] - p[IRIS_R])
    p *= IPD_M / ipd
    spread = float(np.mean([np.linalg.norm((a - p / (IPD_M / ipd)), axis=1).mean() for a in aligned]) * IPD_M / ipd)
    # to Blender: X = x, Y = -z (toward viewer is -Y), Z = y
    out = np.stack([p[:, 0], -p[:, 2], p[:, 1]], 1)
    return out, spread


def save(path, obj):
    with open(path, "w") as fh:
        json.dump(obj, fh)
