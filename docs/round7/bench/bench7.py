"""Round-7 benchmark: build one outfit from a spec list with the CURRENT skill, fixed studio.
spec items: {"pg": {...pattern_garment args}} | {"g": {...garment (shell) args}} | {"shoes": {...}}"""
import bpy, sys, json, time
sys.path.insert(0,'/home/claude/blender-hands/addon')
from blender_hands import ops
D=ops.dispatch
spec=json.loads(sys.argv[-2]); out=sys.argv[-1]
bpy.ops.wm.open_mainfile(filepath='/home/claude/full_proj/work/head_fit.blend', load_ui=False, use_scripts=False)
log=[]
T=time.time()
for it in spec:
    t=time.time()
    if "pg" in it: r=D('pattern_garment',{'body':'Head',**it["pg"]})
    elif "g" in it: r=D('garment',{'body':'Head',**it["g"]})
    else: r=D('shoes',{'body':'Head',**it["shoes"]})
    keep={k:r[k] for k in ("object","seams_closed","seam_gap_mean_mm","layer_pushed") if isinstance(r,dict) and k in r}
    keep["secs"]=round(time.time()-t,1); log.append(keep); print(json.dumps(keep),flush=True)
bpy.ops.wm.save_as_mainfile(filepath=out+'.blend')
json.dump({"items":log,"build_secs":round(time.time()-T,1)},open(out+'.json','w'),indent=1)
D('present_views',{'height':700,'samples':20,'mode':'studio','out':out+'.png'})
print("DONE",flush=True)
