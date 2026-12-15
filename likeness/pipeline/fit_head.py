"""Stage 1 (v2): CC0 base head, morphed to the measured face.
python3 fit_head.py  ->  work/head_fit.blend, work/fit_log.json
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402,F401  (sets paths, chdir to HEAD_WORK)

import json
import os
import sys

import bpy  # noqa: F401
import bmesh
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = _env.WORK
from blender_hands import vision  # noqa: E402
from likeness import basemesh, fit  # noqa: E402
from likeness import landmarks as L  # noqa: E402

W = f"{HERE}/work"
target = np.load(f"{W}/face3d_final.npy")
ITER = int(os.environ.get("FIT_ITER", "5"))

for ob in list(bpy.data.objects):
    bpy.data.objects.remove(ob, do_unlink=True)

# ---------------------------------------------------------------- import bust
v, vt, faces, eyes = basemesh.bust(os.path.join(_env.ASSETS, "base.obj"), below_top=float(os.environ.get("BODY_CUT", "0.34")))
bm = bmesh.new()
uvl = bm.loops.layers.uv.new("UVMap")
used = sorted({i for f in faces for i in f[0]})
vmap = {i: bm.verts.new(tuple(v[i])) for i in used}
for vi, ti in faces:
    try:
        f = bm.faces.new([vmap[i] for i in vi])
    except ValueError:
        continue
    for loop, t in zip(f.loops, ti):
        if t >= 0:
            loop[uvl].uv = vt[t]
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
me = bpy.data.meshes.new("Head")
bm.to_mesh(me)
bm.free()
head = bpy.data.objects.new("Head", me)
bpy.context.scene.collection.objects.link(head)
bpy.context.view_layer.objects.active = head
m = head.modifiers.new("sub", "SUBSURF")
m.levels = 1
with bpy.context.temp_override(object=head, active_object=head):
    bpy.ops.object.modifier_apply(modifier="sub")
me.shade_smooth()
eye_c = {k: np.array(e["center"]) for k, e in eyes.items()}
eye_r = {k: e["radius"] for k, e in eyes.items()}

eyeballs = {}
for k in ("l", "r"):
    ebm = bmesh.new()
    bmesh.ops.create_uvsphere(ebm, u_segments=32, v_segments=16, radius=eye_r[k])
    em = bpy.data.meshes.new(f"Eye_{k}")
    ebm.to_mesh(em)
    ebm.free()
    eo = bpy.data.objects.new(f"Eye_{k}", em)
    bpy.context.scene.collection.objects.link(eo)
    eo.location = eye_c[k]
    em.shade_smooth()
    eyeballs[k] = eo


def verts_np():
    a = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", a)
    return a.reshape(-1, 3)


def set_verts(p):
    me.vertices.foreach_set("co", p.ravel())
    me.update()


def sync_eyes():
    for k in ("l", "r"):
        eyeballs[k].location = eye_c[k]
        eyeballs[k].scale = (eye_r[k] / eyes[k]["radius"],) * 3


def render_desc(desc, path, silhouette=False):
    sc = bpy.context.scene
    cam = vision._camera()
    sc.camera = cam
    vision._setup_render(desc["size"], silhouette=silhouette)
    vision._apply_desc(cam, desc)
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)


def locate_landmarks(tag=""):
    """Render the front, detect landmarks on our own model, ray-cast them back to 3D."""
    bpy.context.view_layer.update()
    if tag == "0":
        P = verts_np()
        top = P[:, 2].max()
        sel = P[P[:, 2] > top - 0.24]
        center = Vector((sel[:, 0].mean(), sel[:, 1].mean(), top - 0.12))
        desc = vision.make_camera_desc("front", center, 0.11, 640)
    else:
        center = Vector(target[:468].mean(0))
        desc = vision.make_camera_desc("front", center, 0.085, 640)
    path = f"{W}/fit_front_{tag}.png"
    render_desc(desc, path)
    det = L.detect(path)
    if det is None:
        return None, None, None
    bmw = bmesh.new()
    bmw.from_mesh(me)
    bvh = BVHTree.FromBMesh(bmw)
    pts = np.full((478, 3), np.nan)
    for i, (x, y) in enumerate(det["px"][:468]):
        o, d = vision.pixel_ray(desc, x, y)
        hit = bvh.ray_cast(o, d)
        if hit[0] is not None:
            pts[i] = hit[0]
    bmw.free()
    tgt_px = np.array([vision.project(desc, Vector(p))[:2] for p in target])
    return pts, np.array(det["px"]), tgt_px


log = []


def tri_data():
    """Triangulated topology for barycentric pinning."""
    me.calc_loop_triangles()
    tris = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tris)
    return tris.reshape(-1, 3)


# --- 1) find landmarks once on the clean base head and pin them to the surface
pts, det_px, tgt_px = locate_landmarks("0")
TRI = tri_data()
P = verts_np()
from mathutils.bvhtree import BVHTree as _B
bvh_t = _B.FromPolygons([tuple(x) for x in P], [tuple(t) for t in TRI])
pins = {}
center = Vector(target[:468].mean(0))
desc0 = None
for i in range(468):
    if np.isnan(pts[i, 0]):
        continue
    loc, nrm, ti, dist = bvh_t.find_nearest(Vector(pts[i]))
    a, b, c = P[TRI[ti]]
    # barycentric of loc in triangle abc
    v0, v1, v2 = b - a, c - a, np.array(loc) - a
    d00, d01, d11 = v0 @ v0, v0 @ v1, v1 @ v1
    d20, d21 = v2 @ v0, v2 @ v1
    den = d00 * d11 - d01 * d01
    w1 = (d11 * d20 - d01 * d21) / den
    w2 = (d00 * d21 - d01 * d20) / den
    pins[i] = (ti, np.array([1 - w1 - w2, w1, w2]))
ids = np.array(sorted(pins))
print("pinned landmarks:", len(ids))


def pinned(P):
    return np.array([(P[TRI[pins[i][0]]] * pins[i][1][:, None]).sum(0) for i in ids])


# --- 2) similarity align
f = fit.procrustes(pinned(P), target[ids])
set_verts(f(P))
P_aligned = verts_np().copy()

# --- 3) deterministic warp rounds (no re-detection, so no noise is injected)
face_back = target[:468, 1].max() + 0.04
chin_z = target[L.CHIN, 2]
for it in range(ITER):
    P = verts_np()
    cur = pinned(P)
    err = np.linalg.norm(cur - target[ids], axis=1)
    print(f"round {it}: mean 3D landmark error {err.mean()*1000:.2f} mm (max {err.max()*1000:.1f})")
    far = np.nonzero((P[:, 1] > face_back) | (P[:, 2] < chin_z - 0.05))[0]
    rng = np.random.default_rng(0)
    anchors = P[rng.choice(far, size=min(250, len(far)), replace=False)]
    d = target[ids] - cur
    side = np.clip(np.abs(target[ids][:, 0]) / 0.06, 0, 1)
    d[:, 1] *= 1 - 0.5 * side
    tps = fit.TPS(np.vstack([cur, anchors]), np.vstack([d, np.zeros_like(anchors)]), reg=4e-4)
    set_verts(P + tps(P))
    log.append({"round": it, "mean_mm": float(err.mean() * 1000)})

# ---- smooth the total deformation (removes fitting noise, keeps the likeness)
import scipy.sparse as sp
P = verts_np()
D = P - P_aligned
ed = np.empty(len(me.edges) * 2, dtype=np.int64)
me.edges.foreach_get("vertices", ed)
ed = ed.reshape(-1, 2)
n = len(P)
A = sp.coo_matrix((np.ones(len(ed) * 2), (np.r_[ed[:, 0], ed[:, 1]], np.r_[ed[:, 1], ed[:, 0]])), shape=(n, n)).tocsr()
deg = np.asarray(A.sum(1)).ravel()
for _ in range(4):
    D = 0.5 * D + 0.5 * (A @ D) / deg[:, None]
set_verts(P_aligned + D)

# ---- silhouette refinement: profile edge + front jaw/neck contour, straight from the photos
from likeness import silhouette as SIL  # noqa: E402
from likeness import profile as PRF  # noqa: E402
from PIL import Image as _PILImage  # noqa: E402
_lm2d = json.load(open(f"{W}/landmarks_2d.json"))
sil_curve = SIL.profile_curve(PRF.trace("ref/profile.png"), target, rows_below_menton=int(os.environ.get("SIL_BELOW", "0")))
fview = "front" if "front" in _lm2d else "closeup"
contour = SIL.front_contour(np.asarray(_PILImage.open(f"ref/{fview}.png").convert("RGB")), _lm2d[fview]["px"], target)
SIL_ROUNDS = int(os.environ.get("SIL_ROUNDS", "6"))
for r in range(SIL_ROUNDS):
    P = verts_np()
    P, e_prof = SIL.apply_profile(P, target, sil_curve)
    e_front = float("nan")
    if os.environ.get("SIL_FRONT") == "1":   # off by default: hair hides the true cheek/neck outline
        P, e_front = SIL.apply_front(P, target, contour)
    set_verts(P)
    print(f"silhouette round {r}: profile error {e_prof*1000:.2f} mm")
    log.append({"silhouette_round": r, "profile_mm": e_prof * 1000, "front_mm": e_front * 1000})
# relax the under-chin / jaw-neck junction (no hard ledge)
P = verts_np()
chin_z = target[L.CHIN, 2]
sub = (P[:, 2] < chin_z + 0.006) & (P[:, 2] > chin_z - 0.05) & (P[:, 1] < target[:468, 1].max())
Ps = P.copy()
for _ in range(10):
    avg = (A @ Ps) / deg[:, None]
    Ps[sub] = 0.5 * Ps[sub] + 0.5 * avg[sub]
set_verts(Ps)
# light relax of the silhouette edits
P = verts_np()
D = P - P_aligned
for _ in range(2):
    D = 0.5 * D + 0.5 * (A @ D) / deg[:, None]
set_verts(P_aligned + D)

# ---- eyelids: carve the opening to the measured lid contour. Where the contour says "open",
#      skin goes behind the eyeball; elsewhere the lid rests on the eyeball surface.
EYE_RADIUS = 0.0118


def _in_poly(pts2, poly):
    x, y = pts2[:, 0], pts2[:, 1]
    inside = np.zeros(len(pts2), bool)
    for (x1, y1), (x2, y2) in zip(poly, np.roll(poly, -1, 0)):
        cond = (y1 > y) != (y2 > y)
        xi = (x2 - x1) * (y - y1) / ((y2 - y1) + 1e-12) + x1
        inside ^= cond & (x < xi)
    return inside


def eye_center(iris, lid):
    c = target[iris].copy()
    c[1] = target[lid, 1].mean() + EYE_RADIUS * 0.62
    return c


def fit_lids(iters=4):
    stats = []
    for lid, iris in ((L.EYE_R, L.IRIS_R), (L.EYE_L, L.IRIS_L)):
        c = eye_center(iris, lid)
        poly = target[lid][:, [0, 2]]
        for it in range(iters):
            P = verts_np()
            d = np.linalg.norm(P - c, axis=1)
            idx = np.nonzero((d < EYE_RADIUS + 0.007) & ((c[1] - P[:, 1]) > -0.3 * EYE_RADIUS))[0]
            Q = P[idx]
            dq = d[idx]
            dirs = (Q - c) / dq[:, None]
            inside = _in_poly(Q[:, [0, 2]], poly)
            tgt_d = np.where(inside, np.minimum(dq, EYE_RADIUS - 0.0012), np.maximum(dq, EYE_RADIUS + 0.0009))
            P[idx] = c + dirs * tgt_d[:, None]
            # one relax step on the lid skin only (not the carved interior) keeps it smooth
            avg = (A @ P) / deg[:, None]
            skin = idx[~inside]
            P[skin] = 0.7 * P[skin] + 0.3 * avg[skin]
            set_verts(P)
            if it == iters - 1:
                stats.append(int(inside.sum()))
    return stats


print("eyelid carve, verts behind each eye:", fit_lids())

# ---- eyes: centred on the measured iris, seated so the cornea sits at the lid opening
EYE_R = 0.0118
for k, iris, lid in (("r", L.IRIS_R, L.EYE_R), ("l", L.IRIS_L, L.EYE_L)):
    eye_c[k] = eye_center(iris, lid)
    eye_r[k] = EYE_R
sync_eyes()
pts, det_px, tgt_px = locate_landmarks("final")
if pts is not None:
    log.append({"iter": "final", "score_pct_iod": fit.score(det_px[:468], tgt_px[:468])})
    print("final landmark error", round(log[-1]["score_pct_iod"], 2), "% of eye distance")
json.dump(log, open(f"{W}/fit_log.json", "w"), indent=1)
bpy.ops.wm.save_as_mainfile(filepath=f"{W}/head_fit.blend")
print("verts", len(me.vertices))
