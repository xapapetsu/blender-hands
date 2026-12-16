import bpy, sys
sys.path.insert(0,'/home/claude/blender-hands/addon')
from blender_hands import ops
bpy.ops.wm.open_mainfile(filepath=sys.argv[-2], load_ui=False, use_scripts=False)
ops.dispatch('present_views',{'height':500,'samples':10,'mode':'studio','out':sys.argv[-1]})
