"""7C: one outfit, quarter view, under each lighting environment -> work/lg_<tag>_<mode>.png"""
import bpy, sys, shutil
sys.path.insert(0,'/home/claude/blender-hands/addon')
from blender_hands import ops
src, tag, fr = sys.argv[-3], sys.argv[-2], eval(sys.argv[-1])
for mode in ("studio", "overcast", "sunset"):
    bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
    out=f"/home/claude/full_proj/work/lg_{tag}_{mode}.png"
    ops.dispatch('present_views',{'height':420,'samples':12,'mode':mode,'frame':fr,'out':out,'views':['quarter']})
    print("ok",mode,flush=True)
