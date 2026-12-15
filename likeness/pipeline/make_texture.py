import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402,F401  (sets paths, chdir to HEAD_WORK)
import json, numpy as np, cv2
from PIL import Image
from likeness import project as PJ
pos=np.load('work/pos.npy'); nrm=np.load('work/nrm.npy'); cover=np.load('work/cover.npy')
V=np.load('work/mesh_v.npy'); T=np.load('work/mesh_t.npy'); target=np.load('work/face3d_final.npy')
lm=json.load(open('work/landmarks_2d.json'))
views=[]
for name,wt in [('closeup',3.0),('front',1.0),('tq_left',1.5),('tq_right',1.5)]:
    views.append({'name':name,'img':np.asarray(Image.open(f'ref/{name}.png').convert('RGB')),'px':lm[name]['px'],'weight':wt})
tex,hit,wsum,rep=PJ.project_views(pos,nrm,cover,V,T,target,views)
for r in rep: print({k:r[k] for k in ('view','reproj_px','focal_px','texels')})
json.dump(rep, open('work/cameras.json','w'))
# base skin tone = median of confidently projected texels
skin=np.median(tex[wsum>np.percentile(wsum[hit],60)],0); print('skin tone', skin)
out=PJ.fill(tex,hit,cover,skin)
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
