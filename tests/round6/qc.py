import bpy,sys,json
sys.path.insert(0,'/home/claude/blender-hands/addon')
bpy.ops.wm.open_mainfile(filepath=sys.argv[-2])
from blender_hands import ops
for g in sys.argv[-1].split(','):
    r=ops.dispatch('garment_quality',{'garment':g,'body':'Head'}); r.pop('limits',None); print(json.dumps(r))
