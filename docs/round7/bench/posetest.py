import bpy, sys, json, time
sys.path.insert(0,'/home/claude/blender-hands/addon')
from blender_hands import ops
src, pose, out = sys.argv[-3], sys.argv[-2], sys.argv[-1]
bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
r=ops.dispatch('pose_test',{'body':'Head','pose':pose,'frames_in':30,'settle':20})
print(json.dumps(r),flush=True)
bpy.ops.wm.save_as_mainfile(filepath=out+'.blend')
ops.dispatch('present_views',{'height':500,'samples':10,'mode':'studio','out':out+'.png'})
print("DONE")
