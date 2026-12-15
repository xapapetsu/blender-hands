import bpy, sys, json, time
sys.path.insert(0,'/home/claude/blender-hands/addon'); sys.path.insert(0,'/home/claude/blender-hands')
src=sys.argv[-3]; spec=json.loads(sys.argv[-2]); out=sys.argv[-1]
bpy.ops.wm.open_mainfile(filepath=src)
from blender_hands import ops
D=ops.dispatch
# lookdev rig off: the presentation studio is the only light
for o in bpy.data.objects:
    if o.type=='LIGHT': o.hide_render=True
    if o.name.startswith('Cornea'): o.hide_render=True
w=bpy.context.scene.world
if w and w.node_tree:
    for n in w.node_tree.nodes:
        if n.type=='BACKGROUND': n.inputs['Color'].default_value=(0.05,0.05,0.055,1); n.inputs['Strength'].default_value=0.6
# refresh hair + skin look from the current library (no lookdev rerun needed)
from likeness import hair as HAIR
if 'Hair' in bpy.data.objects:
    hd=bpy.data.objects['Hair'].data; hd.materials.clear(); hd.materials.append(HAIR.material())
sk=bpy.data.materials.get('Skin')
if sk:
    b=sk.node_tree.nodes.get('BH_Principled')
    if b: b.inputs['Subsurface Weight'].default_value=0.3; b.inputs['Subsurface Scale'].default_value=0.002
for g in spec:
    t=time.time()
    if 'style' in g:
        r=D('shoes',{'body':'Head',**g}); print('shoes',g['style'],round(time.time()-t,1),'s',flush=True); continue
    if g.pop("pattern",False):
        r=D("pattern_garment",{"body":"Head",**g}); print(g["kind"],round(time.time()-t,1),"s",{k:r.get(k) for k in ("seams_closed","seam_gap_mean_mm","stable","layered_over")},flush=True); continue
    r=D("garment",{"body":"Head",**g}); c=D("garment_check",{"garment":r["object"],"body":"Head"})
    print(g['kind'], round(time.time()-t,1),'s pen',c['penetration_pct'],'hem',c['hem_turn_deg'],'stray',c['max_stray_mm'],c['warnings'],flush=True)
bpy.ops.wm.save_as_mainfile(filepath=out.replace('.png','.blend'))
import subprocess
sys.exit(0)
t=time.time()
r=D('present_views',{'height':int(sys.argv[-4]) if len(sys.argv)>5 and sys.argv[-4].isdigit() else 900,'samples':40,'out':out})
print('render',round(time.time()-t),'s')
