import bpy, sys
sys.path.insert(0,'/home/claude/blender-hands/addon')
from blender_hands import ops
bpy.ops.wm.open_mainfile(filepath=sys.argv[-2], load_ui=False, use_scripts=False)
ops.dispatch('present_views',{'height':700,'samples':20,'mode':'studio','out':sys.argv[-1]})
