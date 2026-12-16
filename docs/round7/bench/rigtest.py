"""Body-only pose check: rig, pose, ground, clay front + side + quarter for each pose."""
import bpy, sys, json
sys.path.insert(0,'/home/claude/blender-hands/addon')
from blender_hands import ops, posing as PO
src, out = sys.argv[-2], sys.argv[-1]
for pose in sys.argv[-3].split(","):
    bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
    for o in list(bpy.data.objects):
        if o.type=="MESH" and o.name!="Head" and not o.name.startswith("Eye"): bpy.data.objects.remove(o)
    h=bpy.data.objects["Head"]
    for m in h.modifiers:
        if m.type=="MASK": m.show_viewport=m.show_render=False
    ops.dispatch('rig_body',{'body':'Head'})
    ops.dispatch('pose_rig',{'pose':pose,'frame':10})
    P,m,ia,ta=PO._body_pts(h)
    dz=PO._ground(bpy.data.objects[PO.RIG],h,m,10)
    bpy.context.scene.frame_set(10)
    # freeze: the turntable rotates the mesh but not the rig; a live armature then deforms the
    # body in a rotated frame and the side/back views are garbage (rig audit)
    for o in [h] + [o for o in bpy.data.objects if o.name.startswith("Eye")]:
        if o.modifiers.get("BH_Armature"):
            with bpy.context.temp_override(object=o, active_object=o, selected_objects=[o]):
                bpy.ops.object.modifier_apply(modifier="BH_Armature")
    ops.dispatch('present_views',{'height':360,'samples':4,'mode':'clay','out':f"{out}_{pose}.png",'views':['front','side','quarter']})
    print("ok",pose,round(dz,3),flush=True)
