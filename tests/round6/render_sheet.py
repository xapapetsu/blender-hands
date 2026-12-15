import bpy, sys, time
sys.path.insert(0,'/home/claude/blender-hands/addon')
bpy.ops.wm.open_mainfile(filepath=sys.argv[-2])
from blender_hands import ops
t=time.time()
ops.dispatch('present_views',{'height':900,'samples':40,'out':sys.argv[-1]})
print('render', round(time.time()-t), 's')
