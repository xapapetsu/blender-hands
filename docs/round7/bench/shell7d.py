import bpy, sys, json, time
sys.path.insert(0,'/home/claude/blender-hands/addon')
from blender_hands import ops
bpy.ops.wm.open_mainfile(filepath="/home/claude/full_proj/work/head_fit.blend", load_ui=False, use_scripts=False)
which=sys.argv[-2]; out=sys.argv[-1]
t=time.time()
if which=="athletic":
    specs=[("leggings",dict(color=[0.03,0.03,0.035])),
           ("tee_fitted",dict(fabric="spandex",color=[0.02,0.16,0.18])),
           ("socks",dict(color=[0.7,0.7,0.7]))]
else:
    specs=[("swim_top",dict(color=[0.01,0.035,0.09],name="Swim_top")),
           ("swim_shorts",dict(color=[0.01,0.035,0.09],name="Swim_shorts",
                          ))]
for k,a in specs:
    r=ops.dispatch("garment",dict(body="Head",kind=k,**a))
    print(k, json.dumps({x:r[x] for x in r if isinstance(r[x],(int,float,str,bool))})[:300], flush=True)
print("secs",round(time.time()-t,1))
bpy.ops.wm.save_as_mainfile(filepath=out)
