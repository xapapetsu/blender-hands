import bpy, sys, json
sys.path.insert(0,'/home/claude/blender-hands/addon')
from blender_hands import ops
src, pose, out = sys.argv[-3], sys.argv[-2], sys.argv[-1]
bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
print(json.dumps(ops.dispatch('rig_body',{'body':'Head'})))
print(json.dumps(ops.dispatch('pose_rig',{'pose':pose,'frame':10})))
bpy.context.scene.frame_set(10)
ops.dispatch('present_views',{'height':400,'samples':4,'mode':'clay','out':out,'views':['front','side']})
