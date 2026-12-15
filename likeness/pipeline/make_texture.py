import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402,F401  (sets paths, chdir to HEAD_WORK)
import json, os, numpy as np, cv2
from PIL import Image
from likeness import project as PJ
pos=np.load('work/pos.npy'); nrm=np.load('work/nrm.npy'); cover=np.load('work/cover.npy')
V=np.load('work/mesh_v.npy'); T=np.load('work/mesh_t.npy'); target=np.load('work/face3d_final.npy')
lm=json.load(open('work/landmarks_2d.json'))
views=[]
for name,wt in [('closeup',3.0),('front',1.0),('tq_left',1.5),('tq_right',1.5)]:
    views.append({'name':name,'img':np.asarray(Image.open(f'ref/{name}.png').convert('RGB')),'px':lm[name]['px'],'weight':wt})
tex,hit,wsum,rep=PJ.project_views(pos,nrm,cover,V,T,target,views)
# neck and below: the reference shows jewellery/clothing there (choker, necklace, straps) and the
# texture would carry it onto the body. Keep projection to the face and jaw; the rest is filled.
_gate = pos[..., 2] < target[152, 2] - float(os.environ.get("PROJ_BELOW_CHIN", "0.02"))
hit = hit & ~_gate
wsum = np.where(_gate, 0, wsum)
for r in rep: print({k:r[k] for k in ('view','reproj_px','focal_px','texels')})
json.dump(rep, open('work/cameras.json','w'))
# hair strands and hair shadows projected onto the forehead/temples/cheeks: texels much darker than the
# local skin, away from the features that are legitimately dark (eyes, brows, lash line, nostrils, lips)
if os.environ.get("REJECT_HAIR_SHADOW", "1") == "1":
    from scipy.spatial import cKDTree
    lum = tex.astype(np.float32).mean(2)
    wl = np.where(hit, lum, 0).astype(np.float32)
    wn = hit.astype(np.float32)
    loc = cv2.GaussianBlur(wl, (0, 0), 30) / np.maximum(cv2.GaussianBlur(wn, (0, 0), 30), 1e-3)
    dark = hit & (lum < float(os.environ.get('HAIR_DARK', '0.74')) * loc)
    keep_ids = {0.0065: list(range(46, 56)) + [63, 65, 66, 70, 105, 107, 276, 282, 283, 285, 293, 295, 296, 300, 334, 336]
                ,
                0.009: [33, 7, 163, 144, 145, 153, 154, 155, 133, 173, 157, 158, 159, 160, 161, 246,
                        263, 249, 390, 373, 374, 380, 381, 382, 362, 398, 384, 385, 386, 387, 388, 466],
                0.007: [61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185,
                        78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308, 415, 310, 311, 312, 13, 82, 81, 80, 191],
                0.006: [98, 327, 64, 294, 2, 97, 326, 240, 460]}
    feat = np.zeros(cover.shape, bool)
    pc = pos[cover]
    fm = np.zeros(len(pc), bool)
    for rad, ids in keep_ids.items():
        d, _ = cKDTree(target[ids]).query(pc)
        fm |= d < rad
    feat[cover] = fm
    rej = dark & ~feat
    rej = cv2.dilate(rej.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    rej &= ~feat
    print("hair/shadow texels rejected:", int(rej.sum()))
    hit = hit & ~rej
    # symmetry consistency: a projected texel much darker than its mirror twin (hair shadow on one
    # side only) takes the twin's colour. Mirror plane = the face midline (landmarks 1, 9, 152).
    cxm = float(np.median(target[[1, 4, 6, 9, 152, 168], 0]))
    idx = np.argwhere(hit & ~feat)
    P1 = pos[idx[:, 0], idx[:, 1]]
    tree = cKDTree(P1)
    Pm = P1.copy()
    Pm[:, 0] = 2 * cxm - Pm[:, 0]
    dd, j = tree.query(Pm)
    ok = dd < 0.003
    L1 = lum[idx[:, 0], idx[:, 1]]
    L2 = L1[j]
    swap = ok & (L1 < 0.8 * L2)
    src = idx[j[swap]]
    dst = idx[swap]
    tex[dst[:, 0], dst[:, 1]] = tex[src[:, 0], src[:, 1]]
    print("symmetry-repaired texels:", int(swap.sum()))
# base skin tone = median of confidently projected texels
skin=np.median(tex[wsum>np.percentile(wsum[hit],60)],0); print('skin tone', skin)
out=PJ.fill(tex,hit,cover,skin)
# body skin away from the projected face: low-frequency tone variation so it never reads as plastic
_n1 = cv2.GaussianBlur(np.random.default_rng(1).normal(0, 1, cover.shape).astype(np.float32), (0, 0), 40)
_n1 /= (np.abs(_n1).max() + 1e-6)
out = np.clip(out.astype(np.float32) * (1 + 0.05 * _n1[..., None] * (~hit)[..., None]), 0, 255).astype(np.uint8)
# scalp under the hair: dark, so gaps between strands read as hair, not skin
from likeness import regions as RG
H_, W_ = cover.shape
sc_mask = np.zeros((H_, W_), np.float32)
pc = pos[cover]
m, _, _ = RG.scalp_mask(pc, target, RG._head_frame(target))
sc_mask[cover] = m.astype(np.float32)
sc_mask = cv2.GaussianBlur(sc_mask, (0, 0), 10)
dark = np.array([30, 20, 19], np.float32)
out = (out.astype(np.float32) * (1 - sc_mask[..., None]) + dark * sc_mask[..., None]).astype(np.uint8)
Image.fromarray((np.clip(wsum / np.percentile(wsum[hit], 95), 0, 1) * 255).astype(np.uint8)).save('work/coverage.png')
Image.fromarray(out).save('work/albedo_proj.png')
Image.fromarray(out).resize((1024,1024)).save('work/albedo_preview.png')

# micro detail height from the photo: high-pass of luminance (pores, freckle edges, lip lines)
lum = cv2.cvtColor(out, cv2.COLOR_RGB2GRAY).astype(np.float32)
hp = lum - cv2.GaussianBlur(lum, (0, 0), 2.5)
hp = np.clip(hp / 25.0 * 0.5 + 0.5, 0, 1)
hp[~cover] = 0.5
Image.fromarray((hp * 255).astype(np.uint8)).save('work/micro.png')
