"""MCP bridge: exposes Blender Hands to an AI client (Claude Desktop, Claude Code, ...).

Run:  python blender_hands_mcp.py            (talks to Blender on 127.0.0.1:9876)
Env:  BLENDER_HANDS_HOST, BLENDER_HANDS_PORT,
      BLENDER_HANDS_TOKEN (shared secret; must match Blender's), BLENDER_HANDS_TIMEOUT (s, default 1800)

The loop it is built for:  look -> point (pick / box_select) -> act -> look again.
"""
import base64
import functools
import io
import json
import os
import socket
import threading
from typing import Optional

import numpy as np
from PIL import Image as PILImage
from PIL import ImageDraw, ImageFont

try:  # mcp >= 2
    from mcp.server.mcpserver import Image, MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server, Image
    from mcp.server.fastmcp.exceptions import ToolError

HOST = os.environ.get("BLENDER_HANDS_HOST", "127.0.0.1")
PORT = int(os.environ.get("BLENDER_HANDS_PORT", "9876"))
TOKEN = os.environ.get("BLENDER_HANDS_TOKEN") or None   # must match the token Blender's server uses
CONNECT_TIMEOUT = 10.0
REPLY_TIMEOUT = float(os.environ.get("BLENDER_HANDS_TIMEOUT", "1800"))  # seconds to wait for one command

INSTRUCTIONS = """You are modeling in a live Blender scene the way a person does in Edit Mode.
Work in a loop: LOOK at the model, POINT at what you want (pick a pixel / drag a box in a view
image, or describe it: side/normal/loop), ACT (extrude, inset, loop_cut, bevel, transform, sculpt),
then LOOK again before the next step. Selected geometry is drawn orange.
Pixel coordinates are per view tile, origin top-left, as shown on the rulers.
Blender is Z-up; the front view looks toward +Y (so +X is to the right, +Z up).
Block out big forms first, then refine. Use checkpoint before risky steps, undo freely,
and mesh_report to keep topology clean. Use compare_to_reference when you have a reference image."""

mcp = _Server("blender-hands", instructions=INSTRUCTIONS)


def _tool(*args, **kwargs):
    """mcp.tool() that lets the model read why a call failed.

    mcp 2.x passes on the text of a ToolError only: any other exception reaches the client as a
    bare "Error executing tool <name>". Blender's replies explain what went wrong (a missing
    object, the inputs a node group really has), so every other exception becomes a ToolError
    carrying its text."""
    register = mcp.tool(*args, **kwargs)

    def wrap(fn):
        @functools.wraps(fn)
        def tool_fn(*a, **kw):
            try:
                return fn(*a, **kw)
            except ToolError:
                raise
            except Exception as e:
                raise ToolError(str(e) or type(e).__name__) from e
        return register(tool_fn)
    return wrap


_lock = threading.Lock()
_sock = None
_buf = b""
_next_id = 0


def _drop_socket():
    global _sock, _buf
    if _sock is not None:
        try:
            _sock.close()
        except OSError:
            pass
    _sock, _buf = None, b""


def _call(cmd, **params):
    """Send one command and wait for its reply.

    A command is re-sent only when it cannot have run: the reused connection had gone stale
    (Blender restarted, or the server was stopped and started) and failed before any reply
    arrived. A timeout is never retried, because Blender is most likely still working on the
    command, and sending it again would run it twice.
    """
    global _sock, _buf, _next_id
    params = {k: v for k, v in params.items() if v is not None}
    with _lock:
        _next_id += 1
        req = {"id": _next_id, "cmd": cmd, "params": params}
        if TOKEN:
            req["token"] = TOKEN
        payload = (json.dumps(req) + "\n").encode()
        for attempt in range(2):
            fresh = _sock is None
            if fresh:
                try:
                    _sock = socket.create_connection((HOST, PORT), timeout=CONNECT_TIMEOUT)
                except OSError:
                    _drop_socket()
                    raise RuntimeError(f"Can't reach Blender on {HOST}:{PORT}. Start the add-on server "
                                       "(View3D sidebar > Hands > Start) or run headless.py.") from None
                _sock.settimeout(REPLY_TIMEOUT)
                _buf = b""
            try:
                _sock.sendall(payload)
                while b"\n" not in _buf:
                    chunk = _sock.recv(1 << 20)
                    if not chunk:
                        raise ConnectionError("Blender closed the connection")
                    _buf += chunk
                line, _buf = _buf.split(b"\n", 1)
                break
            except socket.timeout:
                # Don't resend: the command is probably still running. Drop the connection so
                # its late reply can't be read as the answer to a later command.
                _drop_socket()
                raise RuntimeError(
                    f"'{cmd}' got no reply from Blender within {REPLY_TIMEOUT:.0f} s. It may still be "
                    "running; later commands will wait behind it. It was not sent again. For long "
                    "renders or simulations, raise BLENDER_HANDS_TIMEOUT.") from None
            except (OSError, ConnectionError) as e:
                _drop_socket()
                if fresh or attempt == 1:
                    raise RuntimeError(f"Lost the connection to Blender on {HOST}:{PORT} while running "
                                       f"'{cmd}' ({e}). Check whether the command took effect before "
                                       "retrying.") from None
                # stale reused connection: reconnect and send once more
    resp = json.loads(line)
    if not resp.get("ok"):
        raise RuntimeError(resp.get("error", "unknown error"))
    return resp["result"]


def _txt(obj):
    return json.dumps(obj, indent=1)


# ------------------------------------------------------------------ image helpers
def _font(size=13):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/System/Library/Fonts/Menlo.ttc",
              "C:/Windows/Fonts/consola.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _decorate(img, title, step=64, margin=30):
    """Add pixel rulers + faint grid so a pixel can be aimed at precisely."""
    s = img.width
    out = PILImage.new("RGB", (s + margin, s + margin + 20), (24, 24, 27))
    grid = img.convert("RGBA")
    ov = PILImage.new("RGBA", grid.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for v in range(step, s, step):
        d.line([(v, 0), (v, s)], fill=(255, 255, 255, 34))
        d.line([(0, v), (s, v)], fill=(255, 255, 255, 34))
    grid = PILImage.alpha_composite(grid, ov).convert("RGB")
    out.paste(grid, (margin, margin + 20))
    d = ImageDraw.Draw(out)
    f = _font(11)
    d.text((margin, 3), title, fill=(235, 235, 235), font=_font(13))
    for v in range(0, s + 1, step):
        d.line([(margin + v, margin + 14), (margin + v, margin + 20)], fill=(200, 200, 200))
        d.text((margin + v - 8, margin + 2), str(v), fill=(170, 170, 170), font=f)
        d.line([(margin - 6, margin + 20 + v), (margin, margin + 20 + v)], fill=(200, 200, 200))
        d.text((1, margin + 20 + v - 6), str(v), fill=(170, 170, 170), font=f)
    return out


def _composite(images):
    tiles = []
    for im in images:
        pil = PILImage.open(io.BytesIO(base64.b64decode(im["png_b64"]))).convert("RGB")
        ax = im.get("axes", {})
        title = f"{im['view']}  ({'ortho' if im.get('ortho') else 'persp'};  right={ax.get('right')}  up={ax.get('up')})"
        tiles.append(_decorate(pil, title))
    cols = 1 if len(tiles) == 1 else 2
    rows = (len(tiles) + cols - 1) // cols
    w, h = tiles[0].size
    sheet = PILImage.new("RGB", (w * cols, h * rows), (24, 24, 27))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * w, (i // cols) * h))
    buf = io.BytesIO()
    sheet.save(buf, "PNG")
    return Image(data=buf.getvalue(), format="png")


# ------------------------------------------------------------------ seeing
@_tool()
def look(views: list[str] = ["front", "right", "top", "persp"], size: int = 448, wire: bool = True,
         xray: bool = False, focus: Optional[str] = None):
    """Render the scene from views (front, back, left, right, top, bottom, persp, persp_back) with
    wireframe and the current selection in orange. Each tile has pixel rulers; use those coordinates
    with pick/box_select for the same view. xray=True lets you see hidden edges."""
    r = _call("look", views=views, size=size, wire=wire, xray=xray, focus=focus)
    return [_composite(r["images"]), _txt(r["info"])]


@_tool()
def compare_to_reference(reference_path: str, view: str = "front", size: int = 448,
                         focus: Optional[str] = None, align: str = "bbox"):
    """Compare the model's silhouette in `view` with a reference image (concept art, photo on a plain
    background, blueprint). Returns overlap score (IoU) and a diff image: GREEN = reference has shape
    the model lacks (add/pull out here), RED = model sticks out past the reference (cut/push in here).
    align='bbox' matches the reference's height and center to the model's; 'none' uses it as-is."""
    r = _call("silhouette", views=[view], size=size, focus=focus)
    sil = PILImage.open(io.BytesIO(base64.b64decode(r["images"][0]["png_b64"]))).convert("L")
    model = np.array(sil) > 127
    ref_img = PILImage.open(reference_path)
    if ref_img.mode in ("RGBA", "LA") and np.array(ref_img.getchannel("A")).min() < 250:
        ref = np.array(ref_img.getchannel("A")) > 128
    else:
        g = np.asarray(ref_img.convert("L"), dtype=np.int16)
        corners = np.concatenate([g[:5, :5].ravel(), g[:5, -5:].ravel(), g[-5:, :5].ravel(), g[-5:, -5:].ravel()])
        ref = np.abs(g - np.median(corners)) > 40
    ref_pil = PILImage.fromarray((ref * 255).astype(np.uint8))

    def bbox(m):
        ys, xs = np.nonzero(m)
        return (xs.min(), ys.min(), xs.max(), ys.max()) if len(xs) else None

    mb = bbox(model)
    if mb is None:
        raise RuntimeError("model silhouette is empty in that view")
    if align == "bbox":
        rb = bbox(ref)
        crop = ref_pil.crop((rb[0], rb[1], rb[2] + 1, rb[3] + 1))
        mh = mb[3] - mb[1] + 1
        sc = mh / crop.height
        crop = crop.resize((max(1, round(crop.width * sc)), mh), PILImage.LANCZOS)
        canvas = PILImage.new("L", (size, size), 0)
        cx = (mb[0] + mb[2]) // 2 - crop.width // 2
        canvas.paste(crop, (cx, mb[1]))
        ref = np.array(canvas) > 127
    else:
        ref = np.array(ref_pil.resize((size, size))) > 127
    inter = (model & ref).sum()
    union = (model | ref).sum()
    diff = np.zeros((size, size, 3), np.uint8)
    diff[model & ref] = (200, 200, 200)
    diff[ref & ~model] = (40, 220, 80)
    diff[model & ~ref] = (235, 60, 50)
    rbx = bbox(ref)
    stats = {
        "iou": round(float(inter / max(union, 1)), 4),
        "missing_px (green)": int((ref & ~model).sum()),
        "extra_px (red)": int((model & ~ref).sum()),
        "model_bbox_px": [int(x) for x in mb],
        "reference_bbox_px": [int(x) for x in rbx] if rbx else None,
        "width_ratio model/ref": round((mb[2] - mb[0] + 1) / max(1, (rbx[2] - rbx[0] + 1)), 3) if rbx else None,
        "note": "Pixel coords match look(views=[view], size=size) when nothing else in the scene changed.",
    }
    pil = PILImage.fromarray(diff)
    buf = io.BytesIO()
    _decorate(pil, f"{view} silhouette diff  IoU={stats['iou']}  green=add  red=remove").save(buf, "PNG")
    return [Image(data=buf.getvalue(), format="png"), _txt(stats)]


# ------------------------------------------------------------------ pointing
@_tool()
def pick(view: str, x: float, y: float, elem: str = "face", mode: str = "set", object: Optional[str] = None):
    """Click at pixel (x, y) of the last `look` tile for `view`. elem = face | edge | vert.
    mode = set | add | subtract. Returns the picked element, the 3D surface point and normal."""
    return _txt(_call("pick", view=view, x=x, y=y, elem=elem, mode=mode, object=object))


@_tool()
def box_select(view: str, x0: float, y0: float, x1: float, y1: float, elem: str = "face",
               mode: str = "set", visible_only: bool = True, object: Optional[str] = None):
    """Drag a rectangle over the `view` tile (pixel coords). visible_only=False selects through
    the mesh like X-ray."""
    return _txt(_call("box_select", view=view, x0=x0, y0=y0, x1=x1, y1=y1, elem=elem, mode=mode,
                      visible_only=visible_only, object=object))


@_tool()
def select(method: str, elem: str = "face", mode: str = "set", object: Optional[str] = None,
           axis: Optional[str] = None, op: str = ">", value: float = 0.0,
           center: Optional[list[float]] = None, radius: Optional[float] = None,
           direction: Optional[list[float]] = None, max_angle: float = 30.0,
           point: Optional[list[float]] = None, plane_normal: Optional[list[float]] = None,
           count: int = 1, indices: Optional[list[int]] = None, steps: int = 1):
    """Select by description. method:
    all | none | invert;
    side (axis='z', op='>', value=0.5: everything above z=0.5);
    plane (point, plane_normal: elements lying on that plane);
    sphere (center, radius); normal (direction=[0,0,1], max_angle: faces facing up);
    nearest (point, count); loop / ring / face_loop (extend selected edge — pick an edge first);
    grow / shrink (steps); linked; indices;
    boundary / non_manifold (open hole borders; optional center+radius to limit);
    sharp (edges whose faces meet at more than max_angle degrees: hard-surface edges, seams)."""
    if method == "sharp":
        return _txt(_call("select_sharp_edges", angle=max_angle, object=object, mode=mode))
    return _txt(_call("select", method=method, elem=elem, mode=mode, object=object, axis=axis, op=op,
                      value=value, center=center, radius=radius, direction=direction,
                      max_angle=max_angle, point=point, plane_normal=plane_normal, count=count,
                      indices=indices, steps=steps))


@_tool()
def inspect(object: Optional[str] = None, limit: int = 40):
    """Exact world coordinates of selected verts and selected face centers/normals."""
    return _txt(_call("inspect", object=object, limit=limit))


# ------------------------------------------------------------------ acting
@_tool()
def extrude(distance: Optional[float] = None, vector: Optional[list[float]] = None,
            individual: bool = False, object: Optional[str] = None):
    """E: extrude selected faces along their average normal by `distance` (or by world `vector`).
    For selected edges/verts, give `vector`. New geometry stays selected."""
    return _txt(_call("extrude", distance=distance, vector=vector, individual=individual, object=object))


@_tool()
def inset(thickness: float = 0.1, depth: float = 0.0, individual: bool = False, object: Optional[str] = None):
    """I: inset selected faces. Inner faces remain selected (inset then extrude = panels, buttons, windows)."""
    return _txt(_call("inset", thickness=thickness, depth=depth, individual=individual, object=object))


@_tool()
def loop_cut(cuts: int = 1, slide: float = 0.0, object: Optional[str] = None):
    """Ctrl+R: pick an EDGE first; the new loop runs across it (perpendicular to that edge).
    slide -1..1 shifts a single cut. New loop is selected (as edges) so you can scale/move it."""
    return _txt(_call("loop_cut", cuts=cuts, slide=slide, object=object))


@_tool()
def bevel(width: float = 0.05, segments: int = 2, profile: float = 0.5, affect: str = "edges",
          object: Optional[str] = None):
    """Ctrl+B on selected edges (affect='verts' for vertex bevel)."""
    return _txt(_call("bevel", width=width, segments=segments, profile=profile, affect=affect, object=object))


@_tool()
def transform(translate: Optional[list[float]] = None, rotate_deg: Optional[list[float]] = None,
              scale: Optional[list[float]] = None, pivot: str | list[float] = "median",
              proportional_radius: float = 0.0, falloff: str = "smooth",
              axis_constraint: Optional[str] = None, object: Optional[str] = None):
    """G/R/S the selection in world space. scale may be [sx,sy,sz]. pivot: median | origin | [x,y,z].
    proportional_radius > 0 = proportional editing (soft selection); falloff smooth|linear|sharp|sphere|constant."""
    return _txt(_call("transform", translate=translate, rotate_deg=rotate_deg, scale=scale, pivot=pivot,
                      proportional_radius=proportional_radius, falloff=falloff,
                      axis_constraint=axis_constraint, object=object))


@_tool()
def set_position(x: Optional[float] = None, y: Optional[float] = None, z: Optional[float] = None,
                 object: Optional[str] = None):
    """Snap selected verts to exact world coordinates on given axes (flatten/align, e.g. z=0)."""
    return _txt(_call("set_position", x=x, y=y, z=z, object=object))


@_tool()
def knife(point: list[float], normal: list[float], selected_only: bool = False, clear: str = "none",
          object: Optional[str] = None):
    """Cut the mesh along a world plane (bisect). clear='outer' deletes the side the normal points to,
    'inner' the other side. Cut edges become selected."""
    return _txt(_call("knife", point=point, normal=normal, selected_only=selected_only, clear=clear, object=object))


@_tool()
def edit(action: str, object: Optional[str] = None, what: Optional[str] = None, cuts: Optional[int] = None,
         smooth: Optional[float] = None, iterations: Optional[int] = None, factor: Optional[float] = None,
         method: Optional[str] = None, at: Optional[str] = None, distance: Optional[float] = None,
         axis: Optional[str] = None, direction: Optional[str] = None, twist: Optional[int] = None,
         crease: Optional[float] = None, sharp: Optional[bool] = None, seam: Optional[bool] = None):
    """Other mesh tools on the selection:
    delete (what=verts|edges|faces|only_faces) · dissolve (what=verts|edges|faces) ·
    merge (at=center|distance, distance) · subdivide (cuts, smooth) · smooth (iterations, factor) ·
    fill (method=face|grid|triangle_fan) · bridge (cuts, twist) · normals (what=recalc|flip) ·
    symmetrize (axis=x, direction=positive|negative) ·
    flag (selected edges: crease 0..1 holds them under Subdivision, sharp True/False = hard shading
    edge, seam True/False = UV cut; select(method='sharp') finds hard edges)."""
    if action == "flag":
        if crease is None and sharp is None and seam is None:
            raise ValueError("flag needs crease, sharp and/or seam")
        return _txt(_call("edge_flags", crease=crease, sharp=sharp, seam=seam, object=object))
    p = {"object": object}
    if action in ("delete", "dissolve"):
        p["what"] = what
    elif action == "merge":
        p.update(at=at, distance=distance)
    elif action == "subdivide":
        p.update(cuts=cuts, smooth=smooth)
    elif action == "smooth":
        p.update(iterations=iterations, factor=factor)
    elif action == "fill":
        p["method"] = method
    elif action == "bridge":
        p.update(cuts=cuts, twist=twist)
    elif action == "normals":
        p["action"] = what
    elif action == "symmetrize":
        p.update(axis=axis, direction=direction)
    else:
        raise ValueError(f"unknown action {action}")
    return _txt(_call(action, **p))


@_tool()
def sculpt(stroke: list[list[float]], brush: str = "draw", radius: float = 0.2, strength: float = 0.5,
           falloff: str = "smooth", grab_delta: Optional[list[float]] = None, symmetry: Optional[str] = None,
           only_selected: bool = False, object: Optional[str] = None):
    """Drag a brush along world-space points (use surface_point values from pick to stay on the
    surface). brush: draw (negative strength carves), inflate, grab (grab_delta), smooth, flatten, pinch.
    symmetry='x' mirrors. Needs dense geometry: subdivide or REMESH first."""
    return _txt(_call("sculpt", stroke=stroke, brush=brush, radius=radius, strength=strength,
                      falloff=falloff, grab_delta=grab_delta, symmetry=symmetry,
                      only_selected=only_selected, object=object))


# ------------------------------------------------------------------ objects & modifiers
@_tool()
def add_object(primitive: str = "cube", name: Optional[str] = None, location: list[float] = [0, 0, 0],
               rotation_deg: list[float] = [0, 0, 0], scale: list[float] = [1, 1, 1], size: float = 1.0,
               segments: int = 32, rings: int = 16, subdivisions: int = 2, depth: float = 2.0,
               radius2: Optional[float] = None, target: Optional[list[float]] = None,
               energy: Optional[float] = None, color: Optional[list[float]] = None,
               lens: Optional[float] = None, text: Optional[str] = None, display: Optional[str] = None):
    """Add an object (becomes active). Meshes to block out from: cube, plane, grid, circle,
    uv_sphere, ico_sphere, cylinder, cone, torus, monkey (`size` = half-extent / radius).
    Scene objects: camera (lens mm; becomes the scene camera if there is none) · point_light,
    sun_light, spot_light, area_light (energy W, sun W/m²; color [r,g,b]; size = soft radius /
    area edge) · empty (display plain_axes|arrows|cube|sphere|circle|cone|single_arrow; size) ·
    text (text, size). target [x,y,z] aims a camera or light at that point."""
    return _txt(_call("add_object", primitive=primitive, name=name, location=location,
                      rotation_deg=rotation_deg, scale=scale, size=size, segments=segments, rings=rings,
                      subdivisions=subdivisions, depth=depth, radius2=radius2, target=target,
                      energy=energy, color=color, lens=lens, text=text, display=display))


@_tool()
def object_op(action: str, object: Optional[str] = None, name: Optional[str] = None,
              location: Optional[list[float]] = None, rotation_deg: Optional[list[float]] = None,
              scale: Optional[list[float]] = None, apply: bool = False, linked: bool = False,
              objects: Optional[list[str]] = None, color: Optional[list[float]] = None,
              smooth: Optional[bool] = None):
    """Object-level actions: set_active · transform (location/rotation_deg/scale, apply) ·
    duplicate (name, linked) · delete · join (objects into `object`) · look (color [r,g,b], smooth)."""
    if action == "set_active":
        return _txt(_call("set_active", object=object))
    if action == "transform":
        return _txt(_call("object_transform", object=object, location=location, rotation_deg=rotation_deg,
                          scale=scale, apply=apply))
    if action == "duplicate":
        return _txt(_call("duplicate_object", object=object, name=name, linked=linked))
    if action == "delete":
        return _txt(_call("delete_object", object=object))
    if action == "join":
        return _txt(_call("join_objects", objects=objects, into=object))
    if action == "look":
        return _txt(_call("set_look", object=object, color=color, smooth=smooth))
    raise ValueError(f"unknown action {action}")


@_tool()
def modifier(action: str, type: Optional[str] = None, name: Optional[str] = None,
             settings: Optional[dict] = None, object: Optional[str] = None):
    """action add|edit|apply|remove. Examples:
    add MIRROR {use_axis:[true,false,false], use_clip:true} · add SUBSURF {levels:2} ·
    add SOLIDIFY {thickness:0.05} · add BOOLEAN {operation:'DIFFERENCE', object:'Cutter'} ·
    add REMESH {mode:'VOXEL', voxel_size:0.03} then apply (good before sculpting)."""
    cmd = {"add": "add_modifier", "edit": "edit_modifier", "apply": "apply_modifier",
           "remove": "remove_modifier"}[action]
    return _txt(_call(cmd, type=type, name=name, settings=settings, object=object))


# ------------------------------------------------------------------ bookkeeping
@_tool()
def scene_info():
    """Objects, transforms, dimensions, modifiers, active object, checkpoints."""
    return _txt(_call("scene_info"))


@_tool()
def mesh_report(object: Optional[str] = None):
    """Topology check: quads/tris/ngons, poles, non-manifold & boundary edges, separate parts,
    dimensions, surface area (m²) and, for a closed mesh, volume (m³), all in world space."""
    return _txt(_call("mesh_report", object=object))


@_tool()
def history(action: str, name: Optional[str] = None, steps: int = 1):
    """Two kinds of going back.
    Mesh edits: undo (steps) · checkpoint (name) · restore (name): fast, but only mesh shapes of
    objects that still exist.
    Whole scene: snapshot (name) · snapshots · revert (name): saves the entire scene to a temporary
    .blend, so deleted objects, imports, materials, transforms and settings all come back. Take one
    before anything risky; revert replaces the scene (save(path=...) to write it to your own file)."""
    if action == "undo":
        return _txt(_call("undo", steps=steps))
    if action == "snapshots":
        return _txt(_call("snapshots"))
    if action in ("snapshot", "revert") and not name:
        raise ValueError(f"{action} needs name")
    return _txt(_call(action, name=name))


@_tool()
def save(path: Optional[str] = None, export_object: Optional[object] = None, action: str = "save",
         kind: str = "objects", names: Optional[list[str]] = None, link: bool = False, keep: bool = False,
         options: Optional[dict] = None):
    """Files. action:
    save (default): .blend saves a copy; .glb/.gltf/.fbx/.obj/.stl/.ply/.usd(z)/.abc exports
    (export_object: a name or a list of names = only those). options = the exporter's own settings,
    e.g. glTF {"export_yup": true, "export_apply": true, "export_animation_mode": "ACTIONS" (each
    clip a separate animation) | "NLA_TRACKS" | "ACTIVE_ACTIONS", "export_morph": true,
    "export_draco_mesh_compression_enable": true}, FBX {"bake_anim_use_all_actions": true,
    "apply_scale_options": "FBX_SCALE_ALL", "axis_forward": "-Z"}; a .glb reply lists what the
    file holds (meshes, skins, animations by name, morph targets) ·
    export_options: the settings the exporter for path's extension takes ·
    import: add a model to the scene (.obj .fbx .glb .gltf .stl .ply .usd/.usda/.usdc/.usdz .abc .svg .bvh) ·
    open: open a .blend, replacing the scene · new: empty scene (keep=True: Blender's default cube,
    camera, light) · append: bring data in from another .blend (kind objects|collections|materials|
    node_groups|meshes|worlds|images|actions|brushes|texts; names=None lists what it has; link=True
    references instead of copying). open and new discard unsaved changes and undo checkpoints."""
    if action == "new":
        return _txt(_call("new_file", keep=keep))
    if not path:
        raise ValueError(f"{action} needs path")
    if action == "export_options":
        return _txt(_call("export_options", fmt=path.rsplit(".", 1)[-1]))
    if action == "save":
        if path.endswith(".blend"):
            if options:
                raise ValueError("options are for exports, not .blend saves")
            return _txt(_call("save_file", path=path))
        return _txt(_call("export", path=path, object=export_object, options=options))
    if action == "import":
        return _txt(_call("import_file", path=path))
    if action == "open":
        return _txt(_call("open_file", path=path))
    if action == "append":
        return _txt(_call("append_from", path=path, kind=kind, names=names, link=link))
    raise ValueError(f"unknown action {action}: save | export_options | import | open | new | append")


@_tool()
def uv(action: str = "report", object: Optional[str] = None, method: str = "smart",
       seams_from_angle: Optional[float] = None, clear_seams: bool = False, selected_only: bool = False,
       angle_limit: float = 66.0, island_margin: float = 0.005, pack: bool = True, uv_map: Optional[str] = None,
       texture_size: int = 1024):
    """UVs. action:
    unwrap: method smart (no seams needed) | angle_based | conformal | minimum_stretch (these cut at
    seams: seams_from_angle=60 marks hard edges, or pick edges and edit(action='flag', seam=True)) |
    cube | cylinder | sphere | lightmap | follow_quads; selected_only = just the selected faces;
    pack = pack islands into the 0-1 tile. Returns the report.
    report: islands, seams, stretch (faces off the mesh's average texel density by 2x), flipped and
    overlapping UVs, texel density at texture_size, UVs outside 0-1, plus a picture of the layout
    (islands grey, overlaps red, flipped blue, 1/8 grid)."""
    if action == "unwrap":
        return _txt(_call("uv_unwrap", object=object, method=method, seams_from_angle=seams_from_angle,
                          clear_seams=clear_seams, selected_only=selected_only, angle_limit=angle_limit,
                          island_margin=island_margin, pack=pack, uv_map=uv_map))
    if action != "report":
        raise ValueError(f"unknown action {action}: unwrap | report")
    r = _call("uv_report", object=object, uv_map=uv_map, texture_size=texture_size)
    png = r.pop("png_b64", None)
    return [Image(data=base64.b64decode(png), format="png"), _txt(r)] if png else _txt(r)


@_tool()
def bake(object: Optional[str] = None, type: str = "NORMAL", size: int = 1024, path: Optional[str] = None,
         sources: Optional[list[str]] = None, samples: Optional[int] = None, margin: int = 16,
         cage_extrusion: float = 0.02, max_ray_distance: float = 0.0, normal_space: str = "TANGENT",
         pass_filter: Optional[list[str]] = None, uv_map: Optional[str] = None, connect: bool = False):
    """Bake a texture with Cycles onto `object`'s UVs and save it.
    type: NORMAL | AO | COMBINED | DIFFUSE | GLOSSY | TRANSMISSION | ROUGHNESS | EMIT | SHADOW |
    POSITION | UV | ENVIRONMENT.
    sources: high-poly objects to bake FROM onto this one (selected-to-active), e.g. a normal map
    from a sculpt onto its low-poly version; cage_extrusion pushes the rays out past the high-poly
    surface, max_ray_distance caps them. pass_filter for DIFFUSE/GLOSSY/TRANSMISSION/COMBINED
    (default ["COLOR"] = albedo for the first three). path: .png | .exr | .jpg | .tif (default: a PNG
    in the temp folder). connect=True wires the result into the material (Base Color, Normal via
    a Normal Map node, Roughness, Emission). Needs UVs first (uv action=unwrap). The scene's
    render settings are restored afterwards. Returns the path, coverage and mean colour."""
    return _txt(_call("bake", object=object, type=type, size=size, path=path, sources=sources,
                      samples=samples, margin=margin, cage_extrusion=cage_extrusion,
                      max_ray_distance=max_ray_distance, normal_space=normal_space,
                      pass_filter=pass_filter, uv_map=uv_map, connect=connect))


@_tool()
def shape_key(action: str = "list", object: Optional[str] = None, name: Optional[str] = None,
              from_mix: bool = False, value: Optional[float] = None, min: Optional[float] = None,
              max: Optional[float] = None, vertex_group: Optional[str] = None,
              relative_to: Optional[str] = None, mute: Optional[bool] = None, topology: bool = False):
    """Shape keys (blendshapes, expressions, correctives). While a key other than Basis is active,
    EVERY mesh tool (transform, sculpt, select by position, set_position...) edits that key and
    leaves the Basis alone, as Edit Mode does; topology changes are refused until you activate
    Basis again. action: list (each key's value, range, vertex group, moved vertex count) ·
    add (name; creates Basis first; the new key becomes active) · activate (name; 'Basis' = edit the
    mesh itself) · set (name; value, min, max, vertex_group, relative_to, mute) · remove (name) ·
    mirror (name: flip across X; topology=True for asymmetric meshes) · reset (name: back to Basis).
    Animate a key's value with animate(action='key', shape_key=..., value=...)."""
    return _txt(_call("shape_key", action=action, object=object, name=name, from_mix=from_mix, value=value,
                      min=min, max=max, vertex_group=vertex_group, relative_to=relative_to, mute=mute,
                      topology=topology))


@_tool()
def armature(action: str = "info", name: str = "Armature", bones: Optional[object] = None,
             location: Optional[list[float]] = None, remove: Optional[list[str]] = None,
             frame: Optional[int] = None, reset: bool = False, meshes: Optional[list[str]] = None,
             method: str = "auto"):
    """Rigs. action:
    build: create or extend armature `name`. bones=[{name, head:[x,y,z], tail:[x,y,z] (world space),
    parent, connect, roll_deg, deform}]; existing bones are updated; remove=[bone names].
    info: bones in world space (head, tail, parent, deform) and their pose.
    pose: bones={bone: {rotation_deg:[x,y,z] (the bone's own axes), location, scale}}; frame= also
    keys them; reset=True clears the pose first.
    skin: bind meshes=[...] with method auto (bone heat weights) | envelope | empty (empty groups);
    reports vertices left without weights.
    For the body rig built from landmarks use rig_body / pose_rig instead."""
    if action == "build":
        return _txt(_call("armature_build", name=name, bones=bones, location=location, remove=remove))
    if action == "info":
        return _txt(_call("armature_info", name=name))
    if action == "pose":
        return _txt(_call("armature_pose", name=name, bones=bones, frame=frame, reset=reset))
    if action == "skin":
        return _txt(_call("armature_skin", name=name, meshes=meshes, method=method))
    raise ValueError(f"unknown action {action}: build | info | pose | skin")


@_tool()
def animate(action: str = "list", object: Optional[str] = None, frame: Optional[int] = None,
            location: Optional[list[float]] = None, rotation_deg: Optional[list[float]] = None,
            scale: Optional[list[float]] = None, bone: Optional[str] = None, shape_key: Optional[str] = None,
            value: Optional[float] = None, interpolation: Optional[str] = None, easing: Optional[str] = None,
            frames: Optional[list[int]] = None, path: Optional[str] = None, start: Optional[int] = None,
            end: Optional[int] = None, fps: Optional[int] = None, format: str = "mp4",
            camera: Optional[str] = None, engine: Optional[str] = None, samples: Optional[int] = None,
            resolution_percentage: Optional[int] = None):
    """Animation. action:
    key: at `frame`, set and key the object's location / rotation_deg / scale, or a pose bone's
    (bone=), or a shape key's value (shape_key=, value=); interpolation for the new keys.
    list: every animated channel of the object and its shape keys, with keys [frame, value, interp].
    interpolation: CONSTANT | LINEAR | BEZIER | SINE | QUAD | CUBIC | EXPO | BACK | BOUNCE | ELASTIC
    (+ easing AUTO | EASE_IN | EASE_OUT | EASE_IN_OUT) on its keys; frames=[a, b] and path='rotation'
    narrow it down. clear: delete keys (path= narrows). range: start, end, fps, frame (moves the
    playhead and evaluates the scene there). render: render start..end to path, format mp4 (H.264)
    or png frames, through camera; output settings are restored afterwards.
    Any other property: rna(action='keyframe', path=...)."""
    if action == "key":
        return _txt(_call("animate_key", object=object, frame=frame, location=location, rotation_deg=rotation_deg,
                          scale=scale, bone=bone, shape_key=shape_key, value=value, interpolation=interpolation))
    if action == "list":
        return _txt(_call("animate_list", object=object))
    if action == "interpolation":
        return _txt(_call("animate_interpolation", object=object, interpolation=interpolation or "BEZIER",
                          easing=easing, frames=frames, path=path))
    if action == "clear":
        return _txt(_call("animate_clear", object=object, path=path))
    if action == "range":
        return _txt(_call("animate_range", start=start, end=end, fps=fps, frame=frame))
    if action == "render":
        if not path:
            raise ValueError("render needs path (a .mp4 file, or a prefix for png frames)")
        return _txt(_call("animate_render", path=path, format=format, start=start, end=end, camera=camera,
                          engine=engine, samples=samples, resolution_percentage=resolution_percentage))
    raise ValueError(f"unknown action {action}: key | list | interpolation | clear | range | render")


@_tool()
def viewport(shading: Optional[str] = None, view: Optional[str] = None, frame_object: Optional[str] = None,
             max_size: int = 1600):
    """See the user's own Blender window: a screenshot of their 3D View exactly as they see it
    (their shading, overlays, selection, edit mode). Optionally first set shading (WIREFRAME |
    SOLID | MATERIAL | RENDERED), view (front | back | left | right | top | bottom | camera) or
    frame_object, which changes the user's view too. Needs a GUI Blender; use look otherwise."""
    r = _call("viewport_capture", shading=shading, view=view, frame_object=frame_object, max_size=max_size)
    png = base64.b64decode(r.pop("png_b64"))
    im = PILImage.open(io.BytesIO(png))
    if max(im.size) > max_size:
        im.thumbnail((max_size, max_size))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "PNG")
        png = buf.getvalue()
        r["sent_size"] = list(im.size)
    return [Image(data=png, format="png"), _txt(r)]


@_tool()
def brush(action: str = "stroke", object: Optional[str] = None, mode: str = "SCULPT", name: str = "Draw",
          points: Optional[list[list[float]]] = None, radius: float = 0.05, strength: Optional[float] = None,
          invert: bool = False, smooth: bool = False, color: Optional[list[float]] = None,
          weight: Optional[float] = None, vertex_group: Optional[str] = None, view: str = "auto",
          spacing: float = 0.25, mirror: Optional[str] = None):
    """Blender's REAL sculpt and paint brushes (needs Blender with a window), stroked along
    world-space points on the surface (pick gives surface points; one point = one dab).
    action: list (mode: brush names) · stroke.
    mode SCULPT (Clay Strips, Crease Sharp, Draw Sharp, Inflate/Deflate, Pinch/Magnify, Grab, Snake
    Hook, Flatten/Contrast, Smooth, Mask, Face Set Paint, Layer, Blob...) · TEXTURE_PAINT (Paint Hard,
    Paint Soft, Airbrush, Erase..., needs an image on the material) · VERTEX_PAINT (Paint Hard, Blur,
    Average...) · WEIGHT_PAINT (Add Weight, Set Weight, Blur, Average, Smear).
    radius in metres; strength 0-1; invert = dig / subtract; smooth = the stroke smooths; color
    [r,g,b]; weight 0-1 with vertex_group (made if missing); mirror 'X' = symmetric; view 'auto'
    turns the 3D View to face the stroke and puts it back. Reports what moved or changed.
    For the add-on's own simple brushes without a window, use sculpt."""
    return _txt(_call("brush", action=action, object=object, mode=mode, name=name, points=points, radius=radius,
                      strength=strength, invert=invert, smooth=smooth, color=color, weight=weight,
                      vertex_group=vertex_group, view=view, spacing=spacing, mirror=mirror))


@_tool()
def attribute(action: str = "list", object: Optional[str] = None, name: Optional[str] = None,
              type: str = "FLOAT_COLOR", domain: str = "CORNER", value: Optional[object] = None,
              selected_only: bool = True):
    """Mesh attributes and vertex colours (masks, material IDs, game-engine data).
    action: list · add (name, type FLOAT | INT | BOOLEAN | FLOAT_VECTOR | FLOAT2 | FLOAT_COLOR |
    BYTE_COLOR, domain POINT | EDGE | FACE | CORNER, value = fill for all) · set (name, value on the
    SELECTED elements: select first; selected_only=False for all) · remove (name) · active (name:
    the colour attribute shown and exported). Colours are [r,g,b] or [r,g,b,a]."""
    return _txt(_call("attribute", action=action, object=object, name=name, type=type, domain=domain,
                      value=value, selected_only=selected_only))


@_tool()
def driver(action: str = "list", path: Optional[str] = None, expression: Optional[str] = None,
           variables: Optional[list[dict]] = None, index: int = -1, object: Optional[str] = None):
    """Drivers: a property follows others through an expression (corrective shape keys, gears,
    rig controls). action: add · list (object=: its and its shape keys' drivers) · remove (path, index).
    path = the property driven: 'objects["Body"].data.shape_keys.key_blocks["Elbow_fix"].value',
    'objects["Gear2"].rotation_euler' with index 2 for Z (-1 = every component).
    expression e.g. 'var', '-var * 0.5', 'max(0, var) / 1.57'.
    variables: [{name, type: TRANSFORMS | SINGLE_PROP | ROTATION_DIFF | LOC_DIFF, id: object name,
    bone (armature bone), transform: LOC_X.. ROT_X.. SCALE_X.. (TRANSFORMS), space: WORLD_SPACE |
    LOCAL_SPACE | TRANSFORM_SPACE, data_path + id_type OBJECT | KEY | MESH | SCENE | MATERIAL
    (SINGLE_PROP); ids / bones lists for the two-target DIFF types}]. Rotations are radians."""
    return _txt(_call("driver", action=action, path=path, expression=expression, variables=variables,
                      index=index, object=object))


@_tool()
def collection(action: str = "list", name: Optional[str] = None, objects: Optional[list[str]] = None,
               parent: Optional[str] = None, hide_viewport: Optional[bool] = None,
               hide_render: Optional[bool] = None, exclude: Optional[bool] = None,
               location: Optional[list[float]] = None):
    """Collections (scene organisation, export groups, instancing). action: list (tree with objects
    and visibility) · new (name, parent) · move (objects into name, out of every other) · link
    (objects also into name) · unlink (objects out of name) · set (name: hide_viewport, hide_render,
    exclude from the view layer) · instance (name: an empty showing the collection at location) ·
    remove (name; its objects and children go to the parent). 'Scene Collection' is the root."""
    return _txt(_call("collection", action=action, name=name, objects=objects, parent=parent,
                      hide_viewport=hide_viewport, hide_render=hide_render, exclude=exclude, location=location))


@_tool()
def image(action: str = "list", name: Optional[str] = None, path: Optional[str] = None, width: int = 1024,
          height: int = 1024, color: Optional[list[float]] = None, colorspace: Optional[str] = None,
          float_buffer: bool = False):
    """Images and textures. action: list · load (path) · new (name, width, height, color [r,g,b,a],
    float_buffer) · save (name to path; format from the extension: .png .jpg .exr .tif .tga .bmp
    .webp .hdr; without path, to its own file) · pack (name, or every image when omitted: stored
    inside the .blend for sharing) · unpack (name) · reload (name) · set (name: colorspace,
    'Non-Color' for normal/roughness maps) · remove (name)."""
    return _txt(_call("image", action=action, name=name, path=path, width=width, height=height, color=color,
                      colorspace=colorspace, float_buffer=float_buffer))


@_tool()
def constraint(action: str = "list", object: Optional[str] = None, bone: Optional[str] = None,
               type: Optional[str] = None, name: Optional[str] = None, target: Optional[str] = None,
               subtarget: Optional[str] = None, settings: Optional[dict] = None,
               influence: Optional[float] = None, mute: Optional[bool] = None):
    """Constraints on an object, or on a bone with bone= (IK, aiming, limits).
    action: list (the object's and every bone's) · add · edit (name) · remove (name).
    type: IK | DAMPED_TRACK | TRACK_TO | COPY_ROTATION | COPY_LOCATION | COPY_TRANSFORMS |
    LIMIT_ROTATION | LIMIT_LOCATION | STRETCH_TO | CHILD_OF | FLOOR | SHRINKWRAP | ...
    target = object; subtarget = a bone of that armature (or a vertex group of a mesh).
    settings: any of the constraint's own, e.g. IK {chain_count: 2, pole_target: "Arm",
    pole_subtarget: "knee_pole", pole_angle_deg: -90, use_tail: true}; LIMIT_ROTATION
    {use_limit_x: true, min_x_deg: 0, max_x_deg: 150, owner_space: "LOCAL"}. Angles take *_deg.
    The reply gives the bones' world positions afterwards, so you can check the solve."""
    return _txt(_call("constraint", action=action, object=object, bone=bone, type=type, name=name,
                      target=target, subtarget=subtarget, settings=settings, influence=influence, mute=mute))


@_tool()
def clip(action: str = "list", object: Optional[str] = None, name: Optional[str] = None,
         new_name: Optional[str] = None, start: Optional[int] = None):
    """Animation clips (actions): idle, walk, run... on one object or rig.
    action: list (clips, the active one, NLA tracks) · new (name: an empty clip becomes active and
    animate(action='key') keys go into it; the previous clip is kept) · use (name: make it active)
    · rename (name, new_name) · push (name or the active clip: onto its own NLA track at start)
    · remove (name). Clips are kept with a fake user so saving never drops them. Export them with
    save(path='x.glb', options={"export_animation_mode": "ACTIONS"}): one animation per clip."""
    return _txt(_call("clip", action=action, object=object, name=name, new_name=new_name, start=start))


@_tool()
def marker(action: str = "list", name: Optional[str] = None, frame: Optional[int] = None,
           camera: Optional[str] = None, new_name: Optional[str] = None):
    """Timeline markers. action: list · add (name, frame; camera = cut to that camera at the marker)
    · edit (name: frame, camera, new_name) · remove (name)."""
    return _txt(_call("marker", action=action, name=name, frame=frame, camera=camera, new_name=new_name))


@_tool()
def character(action: str = "new", name: str = "Character", object: Optional[str] = None,
              body: Optional[dict] = None, sliders: Optional[dict] = None, height_m: Optional[float] = None,
              location: Optional[list] = None, eye_color: Optional[str] = None, skin_color: Optional[str] = None,
              hair_color: Optional[str] = None, reset: bool = False, filter: Optional[str] = None):
    """Game-character base bodies: the CC0 MakeHuman body (13k quads, UVs, A-pose, feet on the ground),
    shaped by MakeHuman's own targets, with eyes (iris, pupil, clear cornea), teeth, tongue and
    alpha-card lashes and brows that refit whenever the shape changes. Needs the repo's assets:
    python likeness/pipeline/fetch_body.py.
    action: new (name, body, sliders, height_m, location, eye_color/skin_color/hair_color as hex
    like '3d6b8a') · shape (object: the body or any part; body/sliders merge into the current values,
    a slider at 0 is removed, reset=True starts from the defaults; every shape key moves by the same
    offset, so sculpts and expressions survive) · info (object) · sliders (filter: a word such as
    'nose' or a group: lists the 255 detail sliders).
    body: gender 0 female..1 male, age (0.5 = 25 y, 1 = 90 y, 0.1875 = 11 y), muscle, weight, height,
    proportions (1 = idealised), breast_size, breast_firmness (all 0..1, 0.5 average), african / asian /
    caucasian (blend). sliders: name -> -1..1, e.g. {"measure-waist-circ-decr|incr": -0.4,
    "nose-scale-horiz": -0.3}; short names work when they're unambiguous. height_m scales to an exact
    height. Snapshot first (history(action='snapshot')) if you may want to undo a new character."""
    if action == "new":
        return _txt(_call("character_new", name=name, body=body, sliders=sliders, height_m=height_m,
                          location=location or [0, 0, 0], eye_color=eye_color or "5a3b22",
                          skin_color=skin_color or "c69c84", hair_color=hair_color or "241811"))
    if action == "shape":
        return _txt(_call("character_shape", object=object, body=body, sliders=sliders, height_m=height_m,
                          reset=reset, eye_color=eye_color, hair_color=hair_color))
    if action == "info":
        return _txt(_call("character_info", object=object))
    if action == "sliders":
        return _txt(_call("character_sliders", filter=filter))
    raise ValueError(f"unknown action {action!r}: use new, shape, info or sliders")


@_tool()
def measure(a: list[float], b: list[float]):
    """Distance and delta between two world points (e.g. surface_point values from pick, or
    selection_center values)."""
    return _txt(_call("measure", a=a, b=b))


@_tool()
def run_python(code: str):
    """Escape hatch: run bpy code inside Blender (set `result` to return a value). Prefer the tools."""
    return _txt(_call("run_python", code=code))


# ------------------------------------------------------------------ likeness pipeline
@_tool()
def build_head_from_reference(sheet_path: str, config_path: str, project_dir: str, from_stage: str = "crop",
                              samples: int = 48, hair_guides: int = 700, hair_children: int = 36,
                              fit_rounds: int = 4, views: str = "front,tq_right,profile"):
    """Build a likeness head from a character reference sheet: measure the face (478 landmarks,
    depth calibrated on the profile), morph a CC0 base head to it, project the photos into a UV
    texture from solved cameras, add skin/eye shaders and groomed strand hair, render from the
    reference cameras. Returns the model-vs-reference comparison and the likeness score.
    from_stage (crop|measure|targets|fit|bake|texture|lookdev|compare) re-runs only later stages.
    Afterwards open project_dir/work/head_lookdev.blend in Blender to keep polishing with the
    other tools."""
    import subprocess
    import sys as _sys
    here = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(here, "..", "likeness", "run_head.py")
    cmd = [_sys.executable, script, "--sheet", sheet_path, "--config", config_path, "--project", project_dir,
           "--from", from_stage, "--samples", str(samples), "--hair-guides", str(hair_guides),
           "--hair-children", str(hair_children), "--fit-rounds", str(fit_rounds), "--views", views]
    r = subprocess.run(cmd, capture_output=True, text=True)
    log = (r.stdout + r.stderr)[-4000:]
    if r.returncode != 0:
        raise RuntimeError("pipeline failed:\n" + log)
    cmp_path = os.path.join(project_dir, "work", "comparison.png")
    with open(cmp_path, "rb") as fh:
        return [Image(data=fh.read(), format="png"), log]


# ------------------------------------------------------------------ form tools
@_tool()
def lathe(profile: list[list[float]], segments: int = 48, name: str = "Lathe", location: list[float] = [0, 0, 0],
          closed: bool = False, smooth_angle: float = 40.0, profile_resolution: int = 1):
    """Revolve a side profile [[radius, z], ...] around Z (mugs, bottles, lamps, wheels, columns).
    Points with radius 0 become poles. profile_resolution > 1 rounds the profile through the points.
    Writes clean quads and cylindrical UVs."""
    return _txt(_call("lathe", profile=profile, segments=segments, name=name, location=location,
                      closed=closed, smooth_angle=smooth_angle, profile_resolution=profile_resolution))


@_tool()
def sweep(path: list[list[float]], radius: float = 0.01, radius_xy: Optional[list[float]] = None,
          profile: Optional[list[list[float]]] = None, sides: int = 16, name: str = "Sweep", closed: bool = False,
          resolution: int = 6, taper: Optional[list[float]] = None, twist_deg: float = 0.0, caps: bool = True):
    """Sweep a cross-section along a 3D path (handles, pipes, cables, straps, horns, frames).
    radius_xy=[w, h]: w sideways, h along the bend. taper=[start, end] scale. Writes tube UVs."""
    return _txt(_call("sweep", path=path, radius=radius, radius_xy=radius_xy, profile=profile, sides=sides,
                      name=name, closed=closed, resolution=resolution, taper=taper, twist_deg=twist_deg, caps=caps))


@_tool()
def assign_material(material: str, object: Optional[str] = None, selected_only: bool = False):
    """Assign a material (created if missing; build it with node_tree) to an object or its selected faces."""
    return _txt(_call("assign_material", material=material, object=object, selected_only=selected_only))


# ------------------------------------------------------------------ full Blender access
@_tool()
def blender_info():
    """Blender version, render engines, Cycles devices, bundled node-group assets (hair, dynamics,
    geometry, shading, compositing), add-ons. Start here in a new session."""
    return _txt(_call("blender_info"))


@_tool()
def ops_search(query: str, limit: int = 30):
    """Find any Blender operator by words, e.g. 'smart uv', 'bake normal', 'rigify generate',
    'decimate', 'remesh voxel', 'grease pencil fill'. Then ops_describe / ops_call."""
    return _txt(_call("ops_search", query=query, limit=limit))


@_tool()
def ops_describe(op: str):
    """Parameters of an operator (types, defaults, enum choices), e.g. 'mesh.bevel'."""
    return _txt(_call("ops_describe", op=op))


@_tool()
def ops_call(op: str, props: Optional[dict] = None, mode: Optional[str] = None, object: Optional[str] = None,
             area_type: str = "VIEW_3D", select_all_in_edit: bool = False,
             selected: Optional[list[str]] = None):
    """Run ANY operator (bpy.ops.<op>) with props, optionally entering a mode on `object` first
    (EDIT, SCULPT, WEIGHT_PAINT, TEXTURE_PAINT, SCULPT_CURVES...). In a GUI Blender the call is
    routed into a 3D View so view-dependent operators work.
    `object` is the active object; `selected` adds other selected objects, for operators that work
    from the selection onto the active one: object.parent_set (children in selected, parent as
    object; type ARMATURE_AUTO for automatic weights), object.make_links_data (copy materials /
    modifiers to selected), object.data_transfer, object.join, constraint_add_with_targets.
    The reply lists the objects the operator created or removed (Blender picks their names) and
    the active object."""
    return _txt(_call("ops_call", op=op, props=props, mode=mode, object=object, area_type=area_type,
                      select_all_in_edit=select_all_in_edit, selected=selected))


@_tool()
def rna(action: str, path: str, value: Optional[object] = None, frame: Optional[int] = None):
    """Read / write / introspect ANY property. action: get | set | describe | keyframe.
    Paths: 'scene.render.engine', 'objects["Head"].modifiers["Subsurf"].levels',
    'materials["Skin"].node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value',
    'scene.cycles.samples', 'C.preferences.edit.undo_steps'. Data-blocks as 'objects:Name'."""
    if action == "get":
        return _txt(_call("rna_get", path=path))
    if action == "set":
        return _txt(_call("rna_set", path=path, value=value))
    if action == "describe":
        return _txt(_call("rna_describe", path=path))
    if action == "keyframe":
        return _txt(_call("keyframe", path=path, frame=frame, value=value))
    raise ValueError("action must be get|set|describe|keyframe")


@_tool()
def node_tree(action: str, target: str, nodes: Optional[dict] = None, links: Optional[list] = None,
              interface: Optional[list] = None, clear: bool = False, query: str = "", tree: str = "shader"):
    """Build or inspect node trees of every kind. action: build | describe | types.
    target: 'material:Skin' | 'world' | 'geometry:Object/Modifier' | 'group:Name' | 'compositor'.
    build: nodes={"n": {"type": "ShaderNodeTexNoise", "inputs": {"Scale": 40}, "props": {}, "location": [x, y],
    "group": "NodeGroupName"}}, links=[["n:Fac", "bsdf:Roughness"]]. types: search node types (tree=shader|geometry|compositor)."""
    if action == "build":
        return _txt(_call("node_tree_build", target=target, nodes=nodes, links=links, interface=interface, clear=clear))
    if action == "describe":
        return _txt(_call("node_tree_describe", target=target))
    if action == "types":
        return _txt(_call("node_types", query=query, tree=tree))
    raise ValueError("action must be build|describe|types")


@_tool()
def geometry_nodes(action: str, object: Optional[str] = None, group: Optional[str] = None,
                   inputs: Optional[dict] = None, library: Optional[str] = None, modifier: Optional[str] = None,
                   names: Optional[list] = None):
    """Bundled node assets + GN modifiers. action: append (names, library=hair|dynamics|geometry|shading|compositing)
    | add (object, group, inputs, library) | set (object, modifier, inputs). Inputs by interface name;
    {"attribute": "name"} feeds a field from an attribute; 'objects:Name' for data-blocks."""
    if action == "append":
        return _txt(_call("asset_append", names=names or [group], library=library or "hair"))
    if action == "add":
        return _txt(_call("gn_modifier_add", object=object, group=group, inputs=inputs, library=library))
    if action == "set":
        return _txt(_call("gn_modifier_set", object=object, modifier=modifier, inputs=inputs))
    raise ValueError("action must be append|add|set")


@_tool()
def hair(action: str, surface: Optional[str] = None, object: Optional[str] = None, name: str = "Hair",
         strands: Optional[list] = None, steps: Optional[list] = None, landmarks_npy: Optional[str] = None,
         guides: int = 900, density: float = 1.0e6, dynamics: bool = False):
    """Hair, Blender 5.x style. action:
    new (surface, name, strands?) - surface-bound Curves object;
    stack (object, steps=[{"group": "Clump Hair Curves", "inputs": {...}}]) - procedural hair-node modifiers;
    groom (surface, landmarks_npy, guides, density, dynamics) - sectioned shag guides + Interpolate/Clump/Frizz/Trim/Profile;
    check (object, surface) - coverage, length variety, penetration, volume shell vs real-hair numbers."""
    if action == "new":
        return _txt(_call("hair_new", surface=surface, name=name, strands=strands))
    if action == "stack":
        return _txt(_call("hair_stack", object=object, steps=steps))
    if action == "groom":
        return _txt(_call("hair_groom_procedural", surface=surface, landmarks_npy=landmarks_npy, name=name,
                          guides=guides, density=density, dynamics=dynamics))
    if action == "check":
        return _txt(_call("hair_check", object=object, surface=surface))
    raise ValueError("action must be new|stack|groom|check")


@_tool()
def render_image(camera: Optional[str] = None, engine: Optional[str] = None, samples: Optional[int] = None,
                 width: Optional[int] = None, height: Optional[int] = None):
    """Final render through a scene camera (CYCLES / BLENDER_EEVEE / BLENDER_WORKBENCH)."""
    r = _call("render_image", camera=camera, engine=engine, samples=samples, width=width, height=height)
    return Image(data=base64.b64decode(r["png_b64"]), format="png")


@_tool()
def scene_audit():
    """Study the open file like a senior artist: topology per object, shape keys, rigs, modifiers,
    material node networks, textures (and which are missing), render setup, embedded scripts."""
    return _txt(_call("scene_audit"))


@_tool()
def anatomy_check(landmarks_npy: str, sex: str = "female"):
    """Measure a head's 478 landmarks (metric .npy from the likeness pipeline) against adult
    anthropometric norms: eye/nose/mouth widths, canthal tilt, profile angles, lid coverage of the
    iris, facial thirds, asymmetry. Flags unusual/implausible values with what they mean."""
    import numpy as _np
    import sys as _sys
    _sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from likeness import anatomy as _A
    res = _A.check(_np.load(landmarks_npy), sex=sex)
    return _A.report_text(res)


# ---------------------------------------------------------------- presentation & clothing
@_tool()
def present_views(objects: Optional[list] = None, views: Optional[list] = None, height: int = 900,
                  samples: int = 48, exposure: float = 1.0, lens: float = 85.0, mode: str = "studio",
                  frame: Optional[list] = None):
    """Turntable presentation sheet: FRONT, BACK, SIDE, QUARTER of the subject in a fixed studio
    (cyclorama, 4 area lights, camera fixed; the subject rotates). Use for every review render.
    mode: studio | clay (grey override: form only) | grazing (raking light: folds, seams, stucco)
    | silhouette (black on white: outline/proportion) | sunset | overcast (lighting environments).
    frame: [zmin, zmax] world heights for a close-up band (e.g. [-0.4, -0.1] for shoulders)."""
    r = _call("present_views", objects=objects, views=views or ["front", "back", "side", "quarter"],
              height=height, samples=samples, exposure=exposure, lens=lens, mode=mode, frame=frame)
    return Image(data=base64.b64decode(r["png_b64"]), format="png")


@_tool()
def body_measure(object: str):
    """Measure a body mesh: floor, crotch, hip, waist, underbust, bust, armpit, shoulder, neck, knee,
    ankle heights, torso half-widths and arm centrelines (used to place garment hems)."""
    r = _call("body_measure", object=object)
    for a in r.get("arms", {}).values():
        for k in ("centerline", "radius", "arc"):
            a.pop(k, None)
    return _txt(r)


@_tool()
def garment(body: str, kind: str, name: Optional[str] = None, fit: Optional[str] = None,
            fabric: Optional[str] = None, color: Optional[list] = None, path: Optional[str] = None,
            params: Optional[dict] = None):
    """Build a garment on a body. kind: tshirt, tee_fitted, longsleeve, tank, leggings, tights,
    jeans_skinny, pants_fitted, shorts, swimsuit, briefs, bikini_top, bikini_bottom, sports_bra, bra,
    socks, bodysuit. fit: compression|fitted|regular|relaxed|oversized. path: fitted (offset shell,
    level-set hems) | drape (cloth sim with fabric surplus). fabric: jersey, rib, cotton_knit, spandex,
    swim, sheer, denim, twill, satin, canvas, leather, lace, rubber. params: hem/sleeve/neck_front/
    rise/inseam/leg_rise/extra_ease/bridge_iters/shrink/collar/hem_width/drop_shoulder/hang/folds/
    hardware/proxy/features (waistband, fly, front_pockets, back_pockets, true_displacement).
    Built with grain UVs, seams for the garment type, physical folds, real thickness (double at
    hems), sewn-on bands and hardware; resolved against garments already worn."""
    return _txt(_call("garment", body=body, kind=kind, name=name, fit=fit, fabric=fabric, color=color,
                      path=path, params=params))


@_tool()
def garment_check(garment: str, body: str):
    """Validate a garment: body penetration %, gap to the body, hem smoothness (turn angles),
    thickness present, stray geometry (spikes)."""
    return _txt(_call("garment_check", garment=garment, body=body))


@_tool()
def garment_audit(garment: str, body: str = "Head", self_isect: bool = True):
    """Forensic numbers for one garment and its sewn-on parts: body penetration, self-intersections
    of the thickened mesh, inverted faces, islands, openings (stand-off, perimeter), stand-off per
    panel (sleeve cap zone), strain, solidify thickness. Deeper than garment_check; slower with
    self_isect=True."""
    return _txt(_call("garment_audit", garment=garment, body=body, self_isect=self_isect))


@_tool()
def textiles(action: str = "list", textile: Optional[str] = None, bend: Optional[float] = None,
             keep: bool = False):
    """Textile library. action: list (every preset with physical targets, simulation parameters and
    shader kind) · drape_test (virtual Cusick drape test of `textile`: 30 cm specimen on an 18 cm
    disc; drape coefficient and fold count; bend overrides bending stiffness to calibrate a preset;
    keep=True leaves the specimen in the scene)."""
    if action == "list":
        return _txt(_call("textile_library"))
    if action == "drape_test":
        if not textile:
            raise ValueError("drape_test needs textile (see action='list')")
        return _txt(_call("textile_drape_test", textile=textile, bend=bend, keep=keep))
    raise ValueError(f"unknown action {action}: list | drape_test")


@_tool()
def pose_rig(pose: str = "walk", frame: int = 30, rest_frame: int = 1):
    """Keyframe the body rig (BH_Rig, from rig_body): rest pose at rest_frame, `pose` (walk |
    arm_raise | reach | sit | crouch | a_pose) at frame. Unlike pose_test it does not re-simulate
    garments: use it to animate or inspect the rig itself."""
    return _txt(_call("pose_rig", pose=pose, frame=frame, rest_frame=rest_frame))


@_tool()
def hands_command(name: str = "list", params: Optional[dict] = None):
    """Call any Blender Hands add-on command by name with params (the add-on's own operations,
    with its undo step). name='list' lists every command with its one-line description; use it
    to reach a command no other tool exposes."""
    if name == "list":
        return _txt(_call("list_commands"))
    return _txt(_call(name, **(params or {})))


@_tool()
def shoes(body: str, style: str = "sneaker", color: Optional[list] = None, sole_color: Optional[list] = None):
    """Generate a fitted pair of shoes: sneaker | runner | boot | flat | slide. Built from the foot:
    upper (bridged toe box), midsole with heel drop and toe spring, treaded outsole, laces."""
    return _txt(_call("shoes", body=body, style=style, color=color, sole_color=sole_color))


@_tool()
def pattern_garment(body: str, kind: str, fit: str = "regular", fabric: Optional[str] = None,
                    color: Optional[list] = None, name: Optional[str] = None, params: Optional[dict] = None):
    """Sew a garment from 2-D pattern panels (Marvelous/CLO method on Blender cloth): draft panels
    from body measurements + ease, mesh them isotropically, wrap around the body, connect seams
    with sewing springs, simulate (gravity off while sewing), weld, press seams, add thickness,
    bands, pockets and hardware. kind: tee | longsleeve | sweatshirt | hoodie | shirt | jacket |
    dress | jeans | trousers | shorts | skirt. fit (tops): fitted | regular | relaxed | oversized.
    fabric: jersey, heavy_jersey, rib, fleece, denim, stretch_denim, twill, poplin, viscose, satin,
    canvas, nylon, or any textile_library name (wool_suiting, leather_lamb, viscose_crepe, ...).
    Jackets layer over worn tops by push layering; fleece trousers become joggers (rib cuffs).
    params: h (mesh size m), frames, cut (skinny|slim|straight|relaxed|wide), length (full|crop|
    knee|shorts / skirt: mini|knee|midi|maxi), shape (pencil|aline|full), sleeve, neck, hood,
    hood_down, pocket, hardware, jeans_details, layer. Garments already worn are layered under."""
    return _txt(_call("pattern_garment", body=body, kind=kind, fit=fit, fabric=fabric, color=color,
                      name=name, params=params))


@_tool()
def rig_body(body: str = "Head"):
    """Build an armature (BH_Rig) from the body's landmarks with region-aware skin weights."""
    return _txt(_call("rig_body", body=body))


@_tool()
def pose_test(body: str = "Head", pose: str = "walk", frames_in: int = 30, settle: int = 20):
    """Pose the body (walk | arm_raise | reach | sit | crouch | a_pose) and re-simulate every worn
    garment from its finished state: pinned at its support, colliding with the body and with the
    garments under it; shells, shoes and sewn-on parts follow. The posed result is frozen into the
    meshes (render with present_views). Use it to judge folds at joints and how garments move."""
    return _txt(_call("pose_test", body=body, pose=pose, frames_in=frames_in, settle=settle))


@_tool()
def fabric_swatches(textiles: list[str] | None = None, out_dir: str = "/tmp/bh_swatches", height: int = 420,
                    samples: int = 24):
    """Render textiles (default: the whole library) on one folded 24 cm swatch at full-body scale,
    medium, grazing light and a 4 cm macro with a 1 cm ruler. Use after any shader change to catch
    pixel-grid noise, cloudy tone, plastic gloss and wrong texture scale. Returns PNG paths."""
    return _txt(_call("fabric_swatches", textiles=textiles, out_dir=out_dir, height=height, samples=samples))


@_tool()
def garment_quality(garment: str, body: str = "Head"):
    """Measurable quality report: strain vs pattern (pulling / crushing), stucco (crumple) share,
    symmetry and periodicity of the drape (procedural-looking folds), stand-off, seam closure,
    with the limits used and a root-cause hint for every failure."""
    return _txt(_call("garment_quality", garment=garment, body=body))


@_tool()
def garment_export(garments: list, body: str = "Head", out_dir: str = "/tmp/blender_hands/export",
                   lods: Optional[list] = None, bake: bool = False, bake_size: int = 1024):
    """Game-ready pathway: LOD0 (thickness+subdivision applied), decimated LODs, optional tangent
    normal bake LOD0->lowest, skin weights from a rigged body, one .glb per LOD. Sources stay editable."""
    return _txt(_call("garment_export", garments=garments, body=body, out_dir=out_dir,
                      lods=lods or [1.0, 0.5, 0.2], bake=bake, bake_size=bake_size))


@_tool()
def fabric_material(name: str, kind: str, color: Optional[list] = None):
    """Create a fabric material (weave/knit structure, sheen, wash, hem stitch groove)."""
    return _txt(_call("fabric_material", name=name, kind=kind, color=color))


if __name__ == "__main__":
    mcp.run()
