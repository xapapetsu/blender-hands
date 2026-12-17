"""Hair the way Blender 5.x artists groom it: a surface-attached Curves object holding guide
strands, and a live stack of Blender's own procedural hair node groups
(Interpolate -> Clump -> Frizz/Noise/Curl -> Trim -> Set Hair Curve Profile), optionally
XPBD Hair Dynamics (5.2+). Everything stays editable in Blender afterwards.
"""
import os
import sys

import bpy
import numpy as np

from .nodetools import asset_append, set_modifier_inputs
from .ops import _obj, command

# hair_groom_procedural and hair_check use the repo's `likeness` package, which is not part of
# the installable add-on (it needs numpy, scipy and matplotlib, which Blender doesn't bundle).
# It is found when Blender runs the add-on straight from a repo checkout (headless.py), or
# through BLENDER_HANDS_REPO pointing at the checkout.
_REPOS = [p for p in (os.environ.get("BLENDER_HANDS_REPO"),
                      os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))) if p]


def _likeness(module):
    """Import likeness.<module>, or explain how to make it available."""
    import importlib
    for repo in _REPOS:
        if os.path.isdir(os.path.join(repo, "likeness")) and repo not in sys.path:
            sys.path.insert(0, repo)
            break
    try:
        return importlib.import_module(f"likeness.{module}")
    except ModuleNotFoundError as e:
        if e.name and e.name.split(".")[0] == "likeness":
            raise RuntimeError(
                "this command needs the blender-hands repo's `likeness` package, which the add-on "
                "zip doesn't include. Run Blender with headless.py from a checkout of the repo, or "
                "set BLENDER_HANDS_REPO to the checkout's folder before starting Blender.") from None
        raise RuntimeError(
            f"likeness.{module} needs the Python package '{e.name}', which this Blender's Python "
            f"doesn't have. Install it into Blender's Python (python -m pip install {e.name}).") from None


def _write_strands(curves, strands, radius=None, attrs=None):
    sizes = [len(s) for s in strands]
    curves.add_curves(sizes)
    curves.position_data.foreach_set("vector", np.concatenate(strands).astype(np.float32).ravel())
    if radius is not None:
        rad = curves.attributes.get("radius") or curves.attributes.new("radius", "FLOAT", "POINT")
        rad.data.foreach_set("value", np.concatenate([np.linspace(radius, radius * 0.2, n) for n in sizes]).astype(np.float32))
    for name, vals in (attrs or {}).items():
        a = curves.attributes.get(name) or curves.attributes.new(name, "FLOAT", "CURVE")
        a.data.foreach_set("value", np.asarray(vals, np.float32))


@command()
def hair_new(surface, name="Hair", strands=None, radius=0.00008, follow_surface=False):
    """Create a Curves object bound to `surface` (mesh with a UV map), optionally filled with
    strands [[x,y,z],...] (world space). follow_surface: parent the hair to the surface with no
    offset, as Blender's Add Empty Hair does, so it shares the surface's transform and moves with it."""
    surf = _obj(surface)
    curves = bpy.data.hair_curves.new(name)
    if strands:
        strands = [np.asarray(s, float) for s in strands]
        if follow_surface:  # the curves' own space is then the surface's local space
            inv = np.array(surf.matrix_world.inverted())
            strands = [s @ inv[:3, :3].T + inv[:3, 3] for s in strands]
        _write_strands(curves, strands, radius)
    ob = bpy.data.objects.new(name, curves)
    bpy.context.scene.collection.objects.link(ob)
    if follow_surface:
        ob.parent = surf      # identity parent inverse + identity local transform: ob.matrix_world == surface's
    curves.surface = surf
    if surf.data.uv_layers:
        curves.surface_uv_map = surf.data.uv_layers.active.name
    return {"object": ob.name, "curves": len(curves.curves), "surface": surf.name}


@command()
def hair_stack(object, steps, library="hair"):
    """Append a stack of hair node groups as Geometry Nodes modifiers, in order.
    steps: [{"group": "Clump Hair Curves", "inputs": {"Factor": 0.8}}, ...]."""
    ob = bpy.data.objects[object]
    out = []
    for st in steps:
        lib = st.get("library", library)
        asset_append([st["group"]], lib)
        mod = ob.modifiers.new(st.get("name", st["group"]), "NODES")
        mod.node_group = bpy.data.node_groups[st["group"]]
        out.append({"modifier": mod.name, "inputs": set_modifier_inputs(mod, st.get("inputs"))})
    return {"object": ob.name, "stack": out}


def _evaluated_counts(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    return len(ev.data.curves), len(ev.data.points), sorted(a.name for a in ev.data.attributes)


@command()
def hair_groom_procedural(surface, landmarks_npy, name="Hair", guides=900, density=1.2e6,
                          clump=0.82, clump_shape=0.45, clump_radius=0.006, frizz=0.0015, trim_random=0.035,
                          root_radius=0.00008, profile_shape=0.35, dynamics=False, seed=7):
    """Sectioned shag guides from the likeness groom, interpolated and styled with Blender's
    procedural hair nodes. density: children per square metre of scalp."""
    HG = _likeness("hair")
    RG = _likeness("regions")
    head = _obj(surface)
    target = np.load(landmarks_npy)
    # scalp mask on the surface drives where children may grow (soft edge at the hairline)
    P = np.array([v.co[:] for v in head.data.vertices])
    m, _, _ = RG.scalp_mask(P, target, RG._head_frame(target))
    attr = head.data.attributes.get("scalp") or head.data.attributes.new("scalp", "FLOAT", "POINT")
    attr.data.foreach_set("value", m.astype(np.float32))
    head.add_rest_position_attribute = True
    gs, info = HG.build(head, target, n_guides=guides, guides_only=True, seed=seed)
    # The landmarks are in the head mesh's own frame (the likeness fit shapes the mesh to them), and
    # the guides are grown there, against the mesh's local vertices. Hand them over in world space
    # and parent the hair to the head, so a head anywhere in the scene, rotated or scaled, gets its
    # hair on it rather than at the origin, and keeps it when moved later.
    M = np.array(head.matrix_world)
    gs_world = [g @ M[:3, :3].T + M[:3, 3] for g in gs]
    res = hair_new(surface, name, strands=gs_world, radius=root_radius, follow_surface=True)
    ob = bpy.data.objects[res["object"]]
    red = [i["red"] for i in info]
    a = ob.data.attributes.new("red", "FLOAT", "CURVE")
    a.data.foreach_set("value", np.asarray(red, np.float32))
    steps = [
        {"group": "Attach Hair Curves to Surface", "inputs": {"Surface Object": f"objects:{head.name}",
                                                              "Surface UV Map": {"attribute": ob.data.surface_uv_map or "UVMap"}}},
        {"group": "Interpolate Hair Curves", "inputs": {"Density": float(density), "Interpolation Guides": 3, "Seed": seed,
                                                        "Density Mask": {"attribute": "scalp"}, "Resting Surface": False}},
        {"group": "Clump Hair Curves", "inputs": {"Factor": float(clump), "Shape": float(clump_shape), "Seed": seed,
                                                  "Existing Guide Map": False, "Guide Distance": float(clump_radius),
                                                  "Preserve Length": True}},
        {"group": "Frizz Hair Curves", "inputs": {"Distance": float(frizz), "Factor": 0.6, "Seed": seed}},
        {"group": "Trim Hair Curves", "inputs": {"Replace Length": False, "Length Factor": 1.0,
                                                 "Random Offset": float(trim_random), "Seed": seed}},   # metres
        {"group": "Set Hair Curve Profile", "inputs": {"Radius": float(root_radius), "Shape": float(profile_shape)}},
    ]
    stack = hair_stack(ob.name, steps)
    if dynamics:
        hair_stack(ob.name, [{"group": "Hair Dynamics", "library": "dynamics"}])
    n, pts, attrs = _evaluated_counts(ob)
    return {"object": ob.name, "guides": len(gs), "evaluated_strands": n, "evaluated_points": pts,
            "attributes": attrs, "stack": [s["modifier"] for s in stack["stack"]]}


@command()
def hair_check(object, surface):
    return _likeness("groom_check").check(bpy.data.objects[object], _obj(surface))
