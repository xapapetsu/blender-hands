# Blender Hands

**What it does:** Claude can model in Blender the way a person works in Edit Mode, instead of writing one long script and hoping it comes out right.

The problem with writing assets as code is that it's done blind. The script describes the whole object up front, so it can't respond to what's actually on screen. A person modeling works in short steps: **look at the model → point at a part → apply one operation → look again.** Blender Hands makes each of those steps a tool call.

| Human habit | Blender Hands tool |
|---|---|
| Orbit and look at the model | `look`: front/right/top/persp renders with wireframe, selection highlighted in orange, and pixel rulers on each view |
| Click on a face, edge or vertex | `pick(view, x, y)`: casts a ray through that pixel of the last render |
| Drag a selection box | `box_select(view, x0,y0,x1,y1)`, either solid (visible geometry only) or X-ray |
| "Select everything above the waist", "the faces pointing up", "this edge loop" | `select(method=side / normal / loop / ring / face_loop / grow / linked / boundary ...)` |
| E, I, Ctrl+R, Ctrl+B, G/R/S, K, F, M, X | `extrude`, `inset`, `loop_cut`, `bevel`, `transform` (with proportional editing), `knife`, `edit(fill/merge/delete/bridge/dissolve/subdivide/smooth/symmetrize)` |
| Sculpt brushes | `sculpt(stroke=[points], brush=draw/grab/inflate/smooth/flatten/pinch)`. Stroke points come from the `surface_point` values that `pick` returns |
| Hold a reference image next to the model | `compare_to_reference`: silhouette IoU plus a diff image (green = add material here, red = remove) |
| Ctrl+Z, saving versions | `history(undo / checkpoint / restore)`; every edit makes an undo snapshot automatically |
| "Is my topology clean?" | `mesh_report`: counts of quads/tris/ngons, poles, non-manifold edges, separate parts |

For anything the tools don't cover, `run_python` runs arbitrary bpy code.

## Architecture

```
Claude ──MCP (stdio)──> mcp_server/blender_hands_mcp.py ──TCP JSON lines :9876──> Blender
                         • composites views, adds rulers      addon/blender_hands/
                         • silhouette vs reference diff        server.py  socket thread → main-thread queue
                                                               ops.py     bmesh modeling commands
                                                               vision.py  cameras, overlays, ray picking
```

Design choices:
- **Everything runs on the selection, in world space.** Every operation acts on the current selection, the same as in Blender, so the model only has to keep track of *what's selected* and never has to manage vertex indices.
- **The selection is stored in the .blend.** If you open Edit Mode while it's working, you see what Claude has selected.
- **Edits go through bmesh, not `bpy.ops`.** That avoids context and area errors and works the same with or without a UI.
- **Renders double as click targets.** Each `look` saves the exact camera it used, so a pixel in an image maps to the same ray `pick` casts. The ortho views make picking predictable.
- **Overlays are real geometry.** The wireframe and orange selection are thin tube meshes drawn with Workbench, so they show up in headless renders too. The wireframe shows the edit cage, so with a Subdivision modifier you see the cage over the smooth surface, as in Blender.

## Install

1. **Add-on:** Blender → Edit → Preferences → Add-ons → *Install from Disk* → `blender_hands_addon.zip`. Then View3D sidebar (N) → **Hands** → **Start**.
   Without a UI: `blender -b --factory-startup --python headless.py -- --port 9876`
2. **MCP server:** `pip install "mcp" pillow numpy` (works with mcp 1.x or 2.x).
3. **Hook it up to Claude.**
   Claude Code: `claude mcp add blender-hands -- python /path/to/mcp_server/blender_hands_mcp.py`
   Claude Desktop (`claude_desktop_config.json`):
   ```json
   {"mcpServers": {"blender-hands": {"command": "python", "args": ["/path/to/mcp_server/blender_hands_mcp.py"]}}}
   ```
4. **Optional but recommended: set a token.** Blender's server runs any command it receives, `run_python` included, from any program on the machine. With a token it refuses requests that don't carry it. Pick a random string and set it on both sides:
   - Blender: Preferences → Add-ons → Blender Hands → **Token** (or `headless.py --token SECRET`, or `BLENDER_HANDS_TOKEN` in Blender's environment).
   - MCP server: `BLENDER_HANDS_TOKEN=SECRET` in its environment, e.g. `claude mcp add blender-hands -e BLENDER_HANDS_TOKEN=SECRET -- python ...`, or an `"env"` block in `claude_desktop_config.json`.

   The sidebar panel shows whether the running server requires a token.

**Long commands.** The MCP server waits up to 30 minutes for a reply (`BLENDER_HANDS_TIMEOUT`, in seconds). If a command runs longer it reports a timeout and does **not** send the command again, because Blender is most likely still working on it.

**Hair grooming from the add-on zip.** `hair(action="groom")` and `hair(action="check")` use the repo's `likeness` package, which the zip doesn't include. They work when Blender runs `headless.py` from a checkout, or when `BLENDER_HANDS_REPO` points at the checkout; otherwise they say so. `groom` also needs scipy and matplotlib, which Blender's Python doesn't bundle. Blender ignores Python's user site-packages but loads modules from its user `scripts/modules` folder, so install them there with Blender's own Python, pinning numpy to Blender's version, then delete that numpy copy so Blender keeps its own. On Windows, with Blender 5.3's bundled numpy 2.3.4:
```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\5.3\python\bin\python.exe" -m pip install --target "$env:APPDATA\Blender Foundation\Blender\5.3\scripts\modules" "numpy==2.3.4" scipy matplotlib
Remove-Item "$env:APPDATA\Blender Foundation\Blender\5.3\scripts\modules\numpy*" -Recurse -Force
```

**Rebuilding the add-on zip.** `blender_hands_addon.zip` is built from `addon/blender_hands/`. After changing the add-on, run `python scripts/build_addon.py`; `python scripts/build_addon.py --check` fails if the committed zip is out of date.

## Example session (`tests/mug_steps.json` builds the mug in `tests/mug_result.png`)

Every step is a real MCP tool call:

```
lathe(profile=[[r, z], ...])            # body: foot ring, 3.5 mm wall, rounded rim, inner floor
modifier(add SUBSURF)
sweep(path=C-curve, radius_xy=[6.2, 4] mm, taper)          # oval-section handle
node_tree(build material:Glaze)         # cobalt glaze: noise-pooled colour, clear coat, micro bump
node_tree(build material:Clay)          # unglazed foot ring
select(side z<4 mm) - select(sphere)    -> assign_material(Clay, selected_only)
add_object(plane) + node_tree(material:Table)
ops_call(object.light_add x3) + rna(set energy/size)      # key, rim, fill
ops_call(object.camera_add) + rna(set scene.camera)
render_image(CYCLES, 96 samples, denoised)
```

Run any step list without an MCP client: `python tests/drive.py /tmp/out @tests/mug_steps.json`

## Known limits and next steps
- Picking uses the base mesh (the cage), not the modifier result. That matches Blender's default but can feel off when Subdivision is high.
- `loop_cut` places evenly spaced cuts. `slide` only works for a single cut, and there's no edge slide yet.
- The sculpt brushes are simple vertex-falloff brushes, not Blender's sculpt engine. Use Remesh first so there's enough geometry.
- Ideas for later: spin/screw/curve tools, a "draw a stroke in screen space" variant of sculpt and knife, and depth/normal passes from `look` for finer judgement.

---

# Likeness heads from a reference sheet (`likeness/`)

`build_head_from_reference` (MCP tool) / `python likeness/run_head.py` turns a character sheet into a textured, groomed head. Each stage can be re-run on its own (`--from STAGE`), so polishing rounds are reproducible.

| Stage | What it does |
|---|---|
| crop | Cuts the sheet into front / ¾ / profile / close-up crops using a small JSON config (`likeness/examples_sheet_config.json`) |
| measure | Finds 478 facial landmarks on every face view, fuses them into one metric 3D face (scaled by a 62 mm interpupillary distance), and calibrates the detector's depth against the profile photo's silhouette |
| targets | Takes midline depth (forehead, nose, lips, chin) directly from the profile silhouette, with fitted head pitch, and blends it out to the nose wings and lips |
| fit | Imports the CC0 MakeHuman base head, detects landmarks on it once and pins them to the surface (barycentric), then applies a similarity align plus thin-plate RBF warp rounds to the measured points. Smooths the deformation field, seats the eyeballs on the measured irises, and scores the fit by re-detecting landmarks on a render |
| bake | Packs UVs and bakes per-texel world position and normal maps |
| texture | Solves each photo's camera (PnP with focal-length search, rejecting mirror solutions), z-buffers for occlusion, and blends the photos per texel by facing angle × resolution × skin mask. Fills unseen areas with inpainting and derives a micro-detail height map from the photo |
| lookdev | Skin shader (subsurface, pores, roughness variation, micro bump), procedural eyes with clear coat, groomed strand hair (scalp mask from the hairline, flow field with part line and bangs, skull-hugging then gravity, clumps, choppy ends, red-dyed strands), lashes, 4-light studio. Renders from the solved reference cameras |
| compare | Builds the side-by-side sheet of model vs reference for each view |

Setup: `pip install bpy mediapipe opencv-python scipy pillow numpy`, then `python likeness/pipeline/fetch_assets.py`. The base mesh is MakeHuman hm08 (CC0) and the landmark model is MediaPipe (Apache-2.0).

---

# Full-Blender access (round 3)

The modeling commands are no longer the limit. The tool can reach **anything** the running Blender offers:

| Tool | Purpose |
|---|---|
| `blender_info` | version, engines, devices, bundled node assets (26 hair, 6 dynamics, 28 geometry, ...) |
| `ops_search` / `ops_describe` / `ops_call` | find and run *any* operator, with mode switching and a 3D View context override in GUI sessions |
| `rna` (get / set / describe / keyframe) | read, write, introspect and animate any property path |
| `node_tree` (build / describe / types) | shader, geometry, compositor and world trees from a JSON spec |
| `geometry_nodes` (append / add / set) | bundled node assets and GN modifiers with named inputs (handles both the pre-5.2 and 5.2+ modifier APIs) |
| `hair` (new / stack / groom / check) | surface-bound Curves + Blender's procedural hair nodes, XPBD dynamics, groom validation |
| `render_image`, `scene_audit` | final renders; study any professional file |
| `anatomy_check` | landmark head vs anthropometric norms |

Knowledge base (`knowledge/`): anatomy study, hair study, production-character case study, and Blender 5.x feature/API notes. These ship as the **blender-hands-artist** skill so future sessions load them.

# Characters: face v2, clothing, shoes, presentation (round 4)

| Tool | Purpose |
|---|---|
| `present_views` | review sheet in the fixed format **FRONT, BACK, SIDE, QUARTER**: turntable subject, fixed camera, cyclorama, 4 area lights |
| `body_measure` | crotch, hip, waist, underbust, bust, armpit, shoulder, neck, knee, ankle heights; arm centrelines |
| `garment` | 17 garment kinds (tees, tank, longsleeve, leggings, tights, jeans, pants, shorts, swimsuit, briefs, bikini, bras, socks, bodysuit) with fit classes and two build paths: fitted shell with level-set hems, or cloth drape with fabric surplus |
| `garment_check` | penetration, gap, hem smoothness, thickness, stray geometry |
| `shoes` | sneaker, runner, boot, flat, slide built from the foot: last, midsole with drop/toe spring, treaded outsole, laces |
| `fabric_material` | jersey, rib, cotton knit, spandex, swim, sheer, denim (twill + wash + topstitch), twill, satin, canvas, leather, lace, rubber |

Face v2 (likeness pipeline): landmark region masks drive regional skin roughness, a coat lobe and cosmetics (`look_params.json → makeup`); strand brows; clumped multi-row lashes; measured sclera; on full bodies the head's UVs get 5× density, projection stops at the chin and one-sided hair shadows are repaired from the mirrored side.

Studies: `knowledge/face_study.md`, `knowledge/clothing_study.md` (with a table of every failure the renders exposed and its fix).

# Files, UVs, baking and scene objects

| Tool | Purpose |
|---|---|
| `save` (save / import / open / new / append) | save or export; import .obj .fbx .glb/.gltf .stl .ply .usd* .abc .svg .bvh; open a .blend; start an empty or default scene; append or link objects, collections, materials, node groups and more from another .blend (`names=None` lists what it has). Opening or resetting clears undo checkpoints, which would otherwise point at freed meshes |
| `uv` (unwrap / report) | unwrap (smart, angle_based, conformal, minimum_stretch, cube/cylinder/sphere projection, lightmap, follow_quads), optional seams from an edge angle, packing. Says so when Blender couldn't unwrap (a closed surface with no seams). The report gives islands, seams, stretch, flipped and overlapping UVs, texel density, UVs outside 0-1, and a layout picture (overlaps red, flipped blue) |
| `bake` | Cycles bake of NORMAL, AO, COMBINED, DIFFUSE, GLOSSY, ROUGHNESS, EMIT, POSITION and more into a saved image; `sources` bakes from high-poly objects onto this one; `connect` wires the result into the material. Render settings and selection are restored |
| `add_object` | also camera, point/sun/spot/area light, empty and text; `target` aims a camera or light at a point |
| `ops_call(selected=[...])` | other selected objects alongside the active one, for parenting, armature auto weights, copying materials/modifiers, data transfer, join |
| `edit(action='flag')`, `select(method='sharp')` | crease, sharp and seam flags on edges; select edges sharper than an angle |
| `measure`, `garment_audit`, `textiles` (list / drape_test), `pose_rig` | point distances, deep garment forensics, the textile library and its virtual drape test, keyframing the body rig |
| `hands_command` | call any add-on command by name; `name='list'` lists them all |

# Shape keys, rigs, animation and the live viewport

| Tool | Purpose |
|---|---|
| `shape_key` (list / add / activate / set / remove / mirror / reset) | blendshapes, expressions, correctives. While a key other than Basis is active, every mesh tool (transform, sculpt, select by position...) edits that key and leaves the Basis alone, as Edit Mode does; topology changes are refused until Basis is active again |
| `armature` (build / info / pose / skin) | bones from world-space head/tail points with parents, connect, roll and deform flags; pose and key bones in degrees; bind meshes with automatic, envelope or empty weights and report vertices left unweighted |
| `animate` (key / list / interpolation / clear / range / render) | key transforms, pose bones and shape-key values; list keys from Blender 5's layered actions; interpolation and easing; frame range, fps and playhead; render the range to an H.264 .mp4 or PNG frames with the output settings restored |
| `viewport` | screenshot of the user's own 3D View as they see it (shading, overlays, selection), optionally after setting shading, a view or framing an object |
| `ops_call` | now reports the objects an operator created or removed, with the names Blender gave them |

# Real brushes, scene snapshots and scene data

| Tool | Purpose |
|---|---|
| `brush` (list / stroke) | Blender's own sculpt, texture-paint, vertex-paint and weight-paint brushes (Clay Strips, Crease Sharp, Grab, Mask, Paint Hard, Add Weight... 92 in all), stroked along world-space points on the surface with a radius in metres. The 3D View is turned to face the stroke and put back afterwards, and the reply says what moved or changed. Needs Blender with a window; the add-on's own `sculpt` works without one |
| `history` snapshot / snapshots / revert | saves the whole scene to a temporary .blend and goes back to it, so deleted objects, imports, materials, transforms and settings all come back (undo and checkpoints only cover mesh shapes) |
| `attribute` (list / add / set / remove / active) | vertex colours and other mesh attributes, set on the selected elements: masks, material IDs, game-engine data |
| `driver` (add / list / remove) | make a property follow others through an expression, e.g. a corrective shape key driven by a bone's rotation |
| `collection` (list / new / move / link / unlink / set / instance / remove) | organise the scene: nest collections, move objects between them, hide or exclude them, instance them |
| `image` (list / load / new / save / pack / unpack / reload / set / remove) | load, create and save textures in any common format, pack them into the .blend for sharing, set data maps to Non-Color |

# Rig constraints, animation clips and game export

| Tool | Purpose |
|---|---|
| `constraint` (list / add / edit / remove) | constraints on objects and on bones: IK with chain length and pole, Damped Track, Copy Rotation, rotation limits in degrees... The reply gives the bones' world positions, so the solve can be checked |
| `clip` (list / new / use / rename / push / remove) | several animation clips (idle, walk, run) per object or rig; clips are kept with a fake user, and `push` moves one onto its own NLA track |
| `marker` (list / add / edit / remove) | timeline markers, optionally switching the scene camera at each |
| `save` options / export_options | pass the exporter's own settings (Y-up, apply modifiers, one animation per clip, morph targets, Draco, FBX axes...) and list them; exports also cover .ply, .usd(z) and .abc, and a .glb reply lists what the file holds |
| `mesh_report` | now also gives surface area and, for closed meshes, volume, in world space |
| `rna` | list items now show their settings, not just their type; credentials (tokens, passwords) are never echoed |

# Game characters, stage 1: the base body

The goal is new characters at the standard of current game characters: an all-quad body, a full rig, expression shape keys, hair cards, layered skin and fitted outfits. Stage 1 is the body.

Setup, once: `python likeness/pipeline/fetch_body.py` downloads MakeHuman's CC0 base mesh and 1,130 of its shape targets and packs them into `likeness/assets/makehuman_targets.npz` (28 MB; the raw files and the pack are git-ignored). Blender needs `BLENDER_HANDS_REPO` set to the checkout, as for the hair tools.

| Tool | Purpose |
|---|---|
| `character` new | the MakeHuman hm08 body (13,380 vertices, all quads, UVs, A-pose, feet on the ground, Subdivision) shaped with MakeHuman's own weighting of its macro targets: gender, age, muscle, weight, height, proportions, breast size and firmness, and an african / asian / caucasian blend. Comes with eyeballs (procedural iris and pupil under a clear cornea), teeth, tongue, and alpha-card lashes and brows, each its own object parented to the body, in a collection of its own. `height_m` sets an exact height |
| `character` shape | change the macro values or any of the 255 detail sliders (MakeHuman's modelling and measurement modifiers: nose, mouth, eyes, ears, chin, cheeks, head, torso, hips, bust, waist, limbs...). Values merge; a slider at 0 is removed. Every shape key moves by the same offset, so sculpts and expressions survive, and the parts refit |
| `character` info / sliders | the current values, and the slider list by group |

The shape is stored on the body as JSON (`["bh_character"]`), so it can be changed later. Next stages: the rig (Rigify fitted to MakeHuman's joint helpers), expression and corrective shape keys, hair cards, skin and eye shading, fitted outfits.
