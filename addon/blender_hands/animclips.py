"""Constraints on objects and bones (IK and the rest), animation clips (several actions per object,
NLA tracks) and timeline markers.

Bone constraints need an active bone for the operators, which nothing outside the UI can set, so
these go through the data API directly.
"""
import math

import bpy

from .animrig import _any_obj
from .ops import _r, command


def _ctypes():
    return [e.identifier for e in bpy.types.Constraint.bl_rna.properties["type"].enum_items]


def _owner(obj, bone):
    if bone is None:
        return obj
    if obj.type != "ARMATURE":
        raise ValueError(f"'{obj.name}' is a {obj.type}: bone= needs an armature")
    pb = obj.pose.bones.get(bone)
    if pb is None:
        raise KeyError(f"no bone '{bone}' in {obj.name} (has {[b.name for b in obj.pose.bones][:60]})")
    return pb


def _set(c, key, value):
    """Set a constraint property; object pointers take an object name, angles in *_deg keys."""
    if key.endswith("_deg"):
        key, value = key[:-4], math.radians(value)
    if not hasattr(c, key):
        props = [p.identifier for p in c.bl_rna.properties if not p.is_readonly and p.identifier != "rna_type"]
        raise ValueError(f"{c.type} has no setting '{key}' (has {props})")
    prop = c.bl_rna.properties[key]
    if prop.type == "POINTER" and isinstance(value, str):
        coll = {"Object": bpy.data.objects, "Action": bpy.data.actions, "Text": bpy.data.texts}.get(
            prop.fixed_type.identifier)
        if coll is None or value not in coll:
            raise KeyError(f"{key}: no {prop.fixed_type.identifier.lower()} '{value}'")
        value = coll[value]
    elif isinstance(value, list):
        value = tuple(value)
    setattr(c, key, value)


def _cinfo(c):
    d = {"name": c.name, "type": c.type, "influence": round(c.influence, 3), "mute": c.mute,
         "valid": c.is_valid}
    if getattr(c, "target", None) is not None:
        d["target"] = c.target.name
    if getattr(c, "subtarget", ""):
        d["subtarget"] = c.subtarget
    if c.type == "IK":
        d.update(chain_count=c.chain_count, pole_target=c.pole_target.name if c.pole_target else None,
                 pole_subtarget=c.pole_subtarget or None, pole_angle_deg=round(math.degrees(c.pole_angle), 2))
    return d


def _pose_world(obj, names=None):
    mw = obj.matrix_world
    return {pb.name: {"head": _r(mw @ pb.head), "tail": _r(mw @ pb.tail)}
            for pb in obj.pose.bones if names is None or pb.name in names}


@command()
def constraint(action="list", object=None, bone=None, type=None, name=None, target=None, subtarget=None,
               settings=None, influence=None, mute=None):
    """Constraints on an object or (bone=) a pose bone. action: list (all on the object and its
    bones) · add (type IK | DAMPED_TRACK | COPY_ROTATION | COPY_LOCATION | LIMIT_ROTATION | TRACK_TO |
    CHILD_OF | STRETCH_TO | ...; target object, subtarget = bone of a target armature or vertex
    group; settings {chain_count, pole_target, pole_subtarget, pole_angle_deg, use_tail, owner_space,
    min_x_deg...}) · edit (name: settings, influence, mute) · remove (name). Reports the bones' world
    positions after the constraint so you can see what it did."""
    obj = _any_obj(object)
    if action == "list":
        out = {"object": obj.name, "constraints": [_cinfo(c) for c in obj.constraints]}
        if obj.type == "ARMATURE":
            out["bones"] = {pb.name: [_cinfo(c) for c in pb.constraints] for pb in obj.pose.bones if pb.constraints}
        return out
    owner = _owner(obj, bone)
    if action == "add":
        if not type:
            raise ValueError("add needs type")
        t = type.upper()
        if t not in _ctypes():
            raise ValueError(f"unknown constraint type {type}: {_ctypes()}")
        tobj = None
        if target is not None:
            tobj = bpy.data.objects.get(target)
            if tobj is None:
                raise KeyError(f"no target object '{target}'")
            if subtarget and tobj.type == "ARMATURE" and subtarget not in tobj.data.bones:
                raise KeyError(f"no bone '{subtarget}' in {tobj.name}")
            if subtarget and tobj.type == "MESH" and subtarget not in tobj.vertex_groups:
                raise KeyError(f"no vertex group '{subtarget}' on {tobj.name}")
        c = owner.constraints.new(t)
        try:
            if name:
                c.name = name
            if tobj is not None:
                if not hasattr(c, "target"):
                    raise ValueError(f"{t} takes no target")
                c.target = tobj
                if subtarget:
                    c.subtarget = subtarget
            for k, v in (settings or {}).items():
                _set(c, k, v)
            if influence is not None:
                c.influence = influence
        except Exception:
            owner.constraints.remove(c)
            raise
    else:
        if not name:
            raise ValueError(f"{action} needs name (constraint names: {[x.name for x in owner.constraints]})")
        c = owner.constraints.get(name)
        if c is None:
            raise KeyError(f"no constraint '{name}' on {owner.name} (has {[x.name for x in owner.constraints]})")
        if action == "remove":
            owner.constraints.remove(c)
            bpy.context.view_layer.update()
            return {"removed": name, "owner": owner.name}
        if action != "edit":
            raise ValueError(f"unknown action {action}: list | add | edit | remove")
        for k, v in (settings or {}).items():
            _set(c, k, v)
        if influence is not None:
            c.influence = influence
        if mute is not None:
            c.mute = mute
    bpy.context.view_layer.update()
    out = {"owner": owner.name, "constraint": _cinfo(c)}
    if not c.is_valid:
        out["warning"] = "constraint is invalid: check its target/subtarget"
    if obj.type == "ARMATURE":
        out["pose_world"] = _pose_world(obj)
    else:
        out["location_world"] = _r(obj.matrix_world.translation)
    return out


# ---------------------------------------------------------------- animation clips (actions)
def _ad(obj, create=False):
    if obj.animation_data is None and create:
        obj.animation_data_create()
    return obj.animation_data


def _assign(ad, act):
    ad.action = act
    if hasattr(ad, "action_slot") and ad.action_slot is None and act is not None and len(act.slots):
        suitable = list(getattr(ad, "action_suitable_slots", [])) or list(act.slots)
        ad.action_slot = suitable[0]


def _clips(obj):
    ad = obj.animation_data
    active = ad.action.name if ad and ad.action else None
    tracks = []
    for t in (ad.nla_tracks if ad else []):
        tracks.append({"track": t.name, "mute": t.mute,
                       "strips": [{"name": s.name, "action": s.action.name if s.action else None,
                                   "start": s.frame_start, "end": s.frame_end} for s in t.strips]})
    acts = [{"name": a.name, "frames": [round(f, 2) for f in a.frame_range], "users": a.users,
             "fake_user": a.use_fake_user} for a in bpy.data.actions]
    return {"object": obj.name, "active": active, "nla_tracks": tracks, "actions": acts}


@command()
def clip(action="list", object=None, name=None, new_name=None, start=None):
    """Animation clips: one action per clip (idle, walk, run...). action: list · new (name: a new
    empty action becomes the object's active clip; keys from animate go into it; the clip it
    replaces is kept) · use (name: make an existing clip active) · rename (name, new_name) · push
    (name or the active clip: onto its own NLA track starting at `start`, so exporters see every
    clip and the next one starts clean) · remove (name). Every clip is kept with a fake user so a
    save never drops it; glTF/FBX export each clip as a separate animation."""
    obj = _any_obj(object)
    if action == "list":
        return _clips(obj)
    ad = _ad(obj, create=True)
    if action == "new":
        if not name:
            raise ValueError("new needs name")
        if ad.action is not None:
            ad.action.use_fake_user = True
        act = bpy.data.actions.new(name)
        act.use_fake_user = True
        _assign(ad, act)
        return _clips(obj)
    if action == "push":
        act = bpy.data.actions.get(name) if name else ad.action
        if act is None:
            raise ValueError("push needs name, or an active clip on the object")
        slot = ad.action_slot if ad.action == act and hasattr(ad, "action_slot") else None
        track = ad.nla_tracks.new()
        track.name = act.name
        s0 = int(act.frame_range[0]) if start is None else int(start)
        strip = track.strips.new(act.name, s0, act)
        if hasattr(strip, "action_slot") and strip.action_slot is None:
            strip.action_slot = slot or (list(act.slots)[0] if len(act.slots) else None)
        act.use_fake_user = True
        if ad.action == act:
            ad.action = None
        return _clips(obj)
    if not name:
        raise ValueError(f"{action} needs name")
    act = bpy.data.actions.get(name)
    if act is None:
        raise KeyError(f"no clip '{name}' (have {[a.name for a in bpy.data.actions]})")
    if action == "use":
        if ad.action is not None:
            ad.action.use_fake_user = True
        _assign(ad, act)
    elif action == "rename":
        if not new_name:
            raise ValueError("rename needs new_name")
        act.name = new_name
        for t in ad.nla_tracks:
            if t.name == name:
                t.name = act.name
    elif action == "remove":
        for t in list(ad.nla_tracks):
            if any(s.action == act for s in t.strips):
                ad.nla_tracks.remove(t)
        bpy.data.actions.remove(act)
    else:
        raise ValueError(f"unknown action {action}: list | new | use | rename | push | remove")
    return _clips(obj)


# ---------------------------------------------------------------- timeline markers
def _markers():
    return [{"name": m.name, "frame": m.frame, "camera": m.camera.name if m.camera else None}
            for m in sorted(bpy.context.scene.timeline_markers, key=lambda m: m.frame)]


@command()
def marker(action="list", name=None, frame=None, camera=None, new_name=None):
    """Timeline markers. action: list · add (name, frame; camera = switch the scene camera there) ·
    edit (name: frame, camera, new_name) · remove (name)."""
    ms = bpy.context.scene.timeline_markers
    if action == "list":
        return {"markers": _markers()}
    if not name:
        raise ValueError(f"{action} needs name")
    cam = None
    if camera is not None:
        cam = bpy.data.objects.get(camera)
        if cam is None or cam.type != "CAMERA":
            raise KeyError(f"no camera object '{camera}'")
    if action == "add":
        m = ms.new(name, frame=bpy.context.scene.frame_current if frame is None else int(frame))
        if cam is not None:
            m.camera = cam
        return {"markers": _markers()}
    m = ms.get(name)
    if m is None:
        raise KeyError(f"no marker '{name}' (have {[x.name for x in ms]})")
    if action == "remove":
        ms.remove(m)
    elif action == "edit":
        if frame is not None:
            m.frame = int(frame)
        if cam is not None:
            m.camera = cam
        if new_name:
            m.name = new_name
    else:
        raise ValueError(f"unknown action {action}: list | add | edit | remove")
    return {"markers": _markers()}
