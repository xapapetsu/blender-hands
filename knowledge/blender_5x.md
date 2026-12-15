# Blender 4.x → 5.3: what an expert uses today, and how the tool reaches it

Versions move fast (5.0 Nov 2025, 5.1 Mar 2026, 5.2 LTS Jul 2026, 5.3 Nov 2026). **Never rely on memory for the API.** Start every session with `blender_info`, then discover with `ops_search`, `ops_describe`, `rna(describe)` and `node_tree(types)`. Everything below can be driven through those generic tools even without a dedicated command.

## Release highlights that matter for character and asset work

| Version | Highlights | Source |
|---|---|---|
| **5.0** (Nov 2025) | HDR / wide-gamut and ACES 1.3/2.0 workflows; per-file working colour space; AgX HDR view; **Geometry-Nodes-based modifiers** (new Array with circular arrays, randomization, gizmos; Scatter on Surface); 27 new volume-grid nodes + volume grid sockets (SDF modelling); revamped Curves drawing; Geometry Attribute constraint; compositor inside the sequencer; **breaking file compatibility** (5.x files may not open before 4.5) and Python API changes | cgcookie, CG Channel, 9to5linux, Renderosity |
| **5.1** (Mar 2026) | Performance: shape keys 2.3–4× faster on 1M-vert meshes, faster actions and rigs; **Raycast node**; Gaussian Smooth F-curve modifier; *Apply to Basis* for shape keys; Blur brush in Sculpt; EEVEE memory −30–40%; AMD HIP-RT on by default | CG Channel, cgcookie, Phoronix |
| **5.2 LTS** (Jul 2026, supported to Jul 2028) | **Experimental node-based physics: XPBD Solver**, with *Hair Dynamics* / *Cloth Dynamics* / Collider / Effector assets; Geometry Bundles (Get/Set Geometry Bundle), Lists, GN modifiers on Empties, **Mesh Bevel** node; Cycles **Texture Cache** (.tx tiles, up to −80% memory); Principled **Thin Wall**; online asset libraries; overhauled EEVEE screen-space ray tracing; **GN modifier Python API changed** | Digital Production, gamefromscratch, Phoronix, CG Channel |
| **5.3** (Nov 2026) | **Native Gaussian Splats** (PLY/SPZ/glTF import, Workbench/EEVEE/Cycles rendering, GN access); EEVEE **Material Lighting** nodes (per-light shading control for stylized looks); Principled BSDF **dispersion**; DLSS 4.5 Ray Reconstruction denoiser; **Vulkan default** on Windows/Linux; optional **Blender Projects** (multi-file); Sculpt *Transform Only Pivot* | CG Channel, Phoronix, Digital Production, release notes |

## API changes that bite (handled inside the tool)

- **GN modifier inputs (5.2+):** use `mod.properties.inputs.<Socket_N>.value`, `.type` (`VALUE` / `ATTRIBUTE`) and `.attribute_name`. Older versions use `mod["Socket_N"]`, `mod["Socket_N_use_attribute"]` and `mod["Socket_N_attribute_name"]`. `geometry_nodes(add/set)` supports both.
- `Material.use_nodes` / `World.use_nodes` are deprecated (to be removed in 6.0); node trees exist by default.
- Auto smooth (4.1+) is `mesh.set_sharp_from_angle()` or the *Smooth by Angle* GN modifier, not `use_auto_smooth`.
- The 5.x compositor is a node group: `scene.compositing_node_group`.
- Hair: the old particle hair is superseded by **Curves objects** (`bpy.data.hair_curves`) bound to a surface (`curves.surface`, `surface_uv_map`) and the bundled procedural hair node groups.
- Some operators need a 3D View region and fail their poll headless. `ops_call` routes into a 3D View in a GUI session; headless, use the bmesh commands.

## Bundled node-group assets (no download needed)

- **Hair (26):** Interpolate, Clump, Curl, Frizz, Noise, Trim, Set Hair Curve Profile, Braid, Duplicate, Generate, Smooth, Straighten, Rotate, Roll, Shrinkwrap, Displace, Blend, Attach to Surface, Redistribute Curve Points, Restore Segment Length, Create Guide Index Map, Curve Info/Root/Segment/Tip, Attachment Info.
- **Dynamics (5.2+):** Hair Dynamics, Cloth Dynamics (Experimental), Collider, Custom Effector, Custom Force, Set Effector.
- **Geometry (28):** Array, Scatter on Surface, Smooth Geometry, Smooth by Angle, Randomize Transforms, Instance on Elements, Curve to Tube, Displace Geometry, Capture Rest Geometry, Box/Sphere/Normal Selection, screen/3D projections, edge/UV utilities.
- Also shading and compositing essentials, and Essentials brush libraries for mesh sculpt, curve sculpt (hair), texture/vertex/weight paint and Grease Pencil.

## Expert workflow map: what to reach for

| Task | Tool path |
|---|---|
| Block-out / hard surface | modeling commands (extrude, inset, bevel, loop_cut, knife, booleans via modifiers), the 5.0 GN Array, **Mesh Bevel** node (5.2) |
| Organic sculpt | `ops_call` with `mode=SCULPT` + sculpt operators in a GUI session; bmesh `sculpt` headless; remesh via the Remesh modifier or `object.voxel_remesh` |
| Retopology | Shrinkwrap + Quad remesh, or the likeness base-mesh fit |
| UVs | `ops_call uv.smart_project / uv.unwrap / uv.pack_islands` (with `mode=EDIT`, `select_all_in_edit=True`) |
| Materials | `node_tree build` on `material:Name`; Principled BSDF (dispersion 5.3, thin wall 5.2), Principled Hair BSDF |
| Baking | `ops_call object.bake` (EMIT / NORMAL / AO / ROUGHNESS), selected-to-active for high→low |
| Hair | `hair groom` / `hair stack` (bundled hair nodes), `hair check`; XPBD Hair Dynamics (5.2+) |
| Rigging | `ops_call` with `object.armature_add`, Rigify (`pose.rigify_generate` once the add-on is enabled), automatic weights via `object.parent_set` type=ARMATURE_AUTO |
| Shape keys / FACS | `ops_call object.shape_key_add`, `rna set` on key_blocks values, *Apply to Basis* (5.1) |
| Animation | `rna keyframe` on any property; Graph Editor Gaussian Smooth (5.1) |
| Lighting / render | `rna set` on scene.render / scene.cycles / scene.eevee / view_settings (AgX, ACES in 5.0); `render_image` |
| Study a file | `scene_audit` |
| Game export | glTF / FBX export (`save`), LOD via the Decimate modifier, hair cards baked from strands |
