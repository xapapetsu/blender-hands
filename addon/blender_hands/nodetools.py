"""Node trees of every kind (shader, geometry, compositor, world) from a JSON spec, plus
Blender's bundled node-group assets and Geometry Nodes modifiers with named inputs.

Target strings:
  material:<Name>        shader tree of a material (created if missing)
  world                  the scene world's shader tree
  geometry:<Object>/<Modifier>   GN tree of a Nodes modifier (created if missing)
  group:<Name>           a node group (create with tree_type)
  compositor             the scene compositor tree

Spec:
  {"nodes": {"tex": {"type": "ShaderNodeTexNoise", "inputs": {"Scale": 40}, "props": {...},
                     "location": [-300, 0], "group": "Clump Hair Curves"}},
   "links": [["tex:Fac", "bsdf:Roughness"], ["Group Input:Geometry", "x:Geometry"]],
   "interface": [{"name": "Geometry", "in_out": "INPUT", "socket_type": "NodeSocketGeometry"}],
   "clear": false}
Sockets may be named or numbered ("tex:0").
"""
import os

import bpy

from .api import ASSET_DIR, NODE_LIBS, _to_json
from .ops import command


def _tree(target, create=True, tree_type="GeometryNodeTree"):
    if target == "world":
        sc = bpy.context.scene
        if sc.world is None:
            sc.world = bpy.data.worlds.new("World")
        sc.world.use_nodes = True
        return sc.world.node_tree
    if target == "compositor":
        sc = bpy.context.scene
        if hasattr(sc, "compositing_node_group"):          # Blender 5.x
            if sc.compositing_node_group is None and create:
                sc.compositing_node_group = bpy.data.node_groups.new("Compositor", "CompositorNodeTree")
            return sc.compositing_node_group
        sc.use_nodes = True
        return sc.node_tree
    kind, _, rest = target.partition(":")
    if kind == "material":
        m = bpy.data.materials.get(rest) or (bpy.data.materials.new(rest) if create else None)
        if m is None:
            return None
        m.use_nodes = True
        return m.node_tree
    if kind == "geometry":
        oname, _, mname = rest.partition("/")
        obj = bpy.data.objects[oname]
        mod = obj.modifiers.get(mname or "GeometryNodes")
        if mod is None:
            mod = obj.modifiers.new(mname or "GeometryNodes", "NODES")
        if mod.node_group is None:
            g = bpy.data.node_groups.new(mname or "GeometryNodes", "GeometryNodeTree")
            g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
            g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
            gi, go = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput")
            go.location = (400, 0)
            g.links.new(gi.outputs[0], go.inputs[0])
            mod.node_group = g
        return mod.node_group
    if kind == "group":
        g = bpy.data.node_groups.get(rest)
        if g is None and create:
            g = bpy.data.node_groups.new(rest, tree_type)
        return g
    raise ValueError(f"unknown node target '{target}'")


def _sock(node, key, outputs):
    coll = node.outputs if outputs else node.inputs
    if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
        return coll[int(key)]
    for s in coll:
        if s.name == key or s.identifier == key:
            if s.enabled or not any(t.name == key and t.enabled for t in coll):
                return s
    raise KeyError(f"{node.name}: no {'output' if outputs else 'input'} socket '{key}' "
                   f"(have {[s.name for s in coll if s.enabled]})")


def _set_input(sock, value):
    if isinstance(value, str) and ":" in value and value.split(":", 1)[0] in dir(bpy.data):
        coll, name = value.split(":", 1)
        value = getattr(bpy.data, coll)[name]
    elif isinstance(value, list):
        value = tuple(value)
        if len(value) == 3 and len(sock.default_value) == 4:
            value = (*value, 1.0)
    sock.default_value = value


@command(mutates=False)
def node_tree_build(target, nodes=None, links=None, interface=None, clear=False, tree_type="GeometryNodeTree"):
    nt = _tree(target, tree_type=tree_type)
    if clear:
        keep = {"Group Input", "Group Output"} if nt.bl_idname == "GeometryNodeTree" else set()
        for n in list(nt.nodes):
            if n.name not in keep:
                nt.nodes.remove(n)
    for item in interface or []:
        if not any(i.name == item["name"] and getattr(i, "in_out", None) == item["in_out"] for i in nt.interface.items_tree):
            s = nt.interface.new_socket(item["name"], in_out=item["in_out"], socket_type=item["socket_type"])
            if "default" in item and hasattr(s, "default_value"):
                s.default_value = item["default"]
    made = {}
    for name, spec in (nodes or {}).items():
        n = nt.nodes.get(name)
        if n is None:
            n = nt.nodes.new(spec["type"])
            n.name = name
            n.label = spec.get("label", "")
        if "group" in spec:
            n.node_tree = bpy.data.node_groups[spec["group"]]
        for k, v in (spec.get("props") or {}).items():
            if isinstance(v, str) and ":" in v and v.split(":", 1)[0] in dir(bpy.data):
                c, nm = v.split(":", 1)
                v = getattr(bpy.data, c)[nm]
            setattr(n, k, v)
        for k, v in (spec.get("inputs") or {}).items():
            _set_input(_sock(n, k, False), v)
        if "location" in spec:
            n.location = spec["location"]
        made[name] = n.bl_idname
    for a, b in links or []:
        na, sa = a.rsplit(":", 1)
        nb, sb = b.rsplit(":", 1)
        nt.links.new(_sock(nt.nodes[na], sa, True), _sock(nt.nodes[nb], sb, False))
    return {"target": target, "tree": nt.name, "nodes": len(nt.nodes), "links": len(nt.links), "made": made}


@command()
def node_tree_describe(target, defaults=False):
    nt = _tree(target, create=False)
    if nt is None:
        hint = " yet: node_tree(action='build', target='compositor', ...) creates one" if target == "compositor" else ""
        raise KeyError(f"no node tree for '{target}'{hint}")
    nodes = []
    for n in nt.nodes:
        d = {"name": n.name, "type": n.bl_idname}
        if getattr(n, "node_tree", None):
            d["group"] = n.node_tree.name
        if getattr(n, "image", None):
            d["image"] = n.image.name
        ins = {}
        for s in n.inputs:
            if s.enabled and not s.is_linked and hasattr(s, "default_value"):
                v = _to_json(s.default_value, 1)
                ins[s.name] = v
        if defaults or len(ins) < 12:
            d["inputs"] = ins
        nodes.append(d)
    links = [f"{l.from_node.name}:{l.from_socket.name} -> {l.to_node.name}:{l.to_socket.name}" for l in nt.links]
    iface = [{"name": i.name, "in_out": i.in_out, "type": i.socket_type} for i in nt.interface.items_tree
             if hasattr(i, "in_out")] if hasattr(nt, "interface") else []
    return {"tree": nt.name, "type": nt.bl_idname, "nodes": nodes, "links": links, "interface": iface}


@command()
def node_types(query="", tree="shader", limit=60):
    prefix = {"shader": ("ShaderNode",), "geometry": ("GeometryNode", "FunctionNode"),
              "compositor": ("CompositorNode",), "texture": ("TextureNode",)}[tree]
    words = query.lower().split()
    out = []
    for name in dir(bpy.types):
        if name.startswith(prefix):
            t = getattr(bpy.types, name)
            label = getattr(t, "bl_label", "") or ""
            text = f"{name} {label}".lower()
            if all(w in text for w in words):
                out.append({"type": name, "label": label})
    return {"tree": tree, "count": len(out), "types": out[:limit]}


@command()
def asset_append(names, library="hair"):
    """Append Blender's bundled node-group assets (library: hair, dynamics, geometry, shading,
    compositing). Returns the appended group names."""
    path = os.path.join(ASSET_DIR, NODE_LIBS[library])
    names = [names] if isinstance(names, str) else list(names)
    need = [n for n in names if n not in bpy.data.node_groups]
    if need:
        with bpy.data.libraries.load(path, link=False, assets_only=True) as (src, dst):
            dst.node_groups = [n for n in src.node_groups if n in need]
    missing = [n for n in names if n not in bpy.data.node_groups]
    return {"appended": [n for n in names if n in bpy.data.node_groups], "missing": missing}


def _iface_inputs(group):
    return {i.name: i for i in group.interface.items_tree if getattr(i, "in_out", None) == "INPUT"}


def set_modifier_inputs(mod, inputs):
    """Set GN modifier inputs by interface name. Values: numbers/vectors/bools, menu item names,
    'objects:Name' for data-blocks, or {"attribute": "name"} to feed a field from an attribute.
    Works with both modifier APIs: 5.2+ (mod.properties.inputs.<id>.value / .type / .attribute_name)
    and older (mod["Socket_N"], mod["Socket_N_use_attribute"], ...)."""
    items = _iface_inputs(mod.node_group)
    new_api = hasattr(mod, "properties") and hasattr(mod.properties, "inputs")
    done = {}
    for name, value in (inputs or {}).items():
        it = items.get(name)
        if it is None:
            raise KeyError(f"{mod.node_group.name}: no input '{name}' (have {list(items)})")
        ident = it.identifier
        use_attr = isinstance(value, dict) and "attribute" in value
        if not use_attr:
            if isinstance(value, str) and ":" in value and value.split(":", 1)[0] in dir(bpy.data):
                c, nm = value.split(":", 1)
                value = getattr(bpy.data, c)[nm]
            elif isinstance(value, list):
                value = tuple(value)
        if new_api:
            slot = getattr(mod.properties.inputs, ident)
            if use_attr:
                slot.type = "ATTRIBUTE"
                slot.attribute_name = value["attribute"]
            else:
                if hasattr(slot, "type") and slot.type == "ATTRIBUTE":
                    slot.type = "VALUE"
                try:
                    slot.value = value
                except TypeError:
                    if isinstance(value, str):           # menu by name -> by index
                        names = [e.name for e in getattr(it, "menu_items", [])] if hasattr(it, "menu_items") else []
                        slot.value = names.index(value) if value in names else value
                    else:
                        raise
        else:
            if use_attr:
                mod[ident + "_use_attribute"] = True
                mod[ident + "_attribute_name"] = value["attribute"]
            else:
                mod[ident] = value
        done[name] = ident
    return done


@command(mutates=False)
def gn_modifier_add(object, group, inputs=None, name=None, library=None, after=None):
    """Add a Geometry Nodes modifier running `group` (append it from a bundled library first if
    `library` is given) and set its inputs by name."""
    if library:
        asset_append([group], library)
    obj = bpy.data.objects[object]
    mod = obj.modifiers.new(name or group, "NODES")
    mod.node_group = bpy.data.node_groups[group]
    done = set_modifier_inputs(mod, inputs)
    obj.data.update() if hasattr(obj.data, "update") else None
    return {"object": obj.name, "modifier": mod.name, "inputs_set": done,
            "available_inputs": list(_iface_inputs(mod.node_group))}


@command(mutates=False)
def gn_modifier_set(object, modifier, inputs):
    mod = bpy.data.objects[object].modifiers[modifier]
    return {"inputs_set": set_modifier_inputs(mod, inputs)}
