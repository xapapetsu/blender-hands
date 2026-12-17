---
name: blender-hands-artist
description: Use when modeling, sculpting, texturing, grooming hair, dressing characters, rigging or rendering in Blender through the Blender Hands tools (MCP server + add-on), especially likeness heads from reference photos and clothed full-body characters. Covers the look-point-act loop, full Blender API access, anatomy, face, hair and clothing knowledge, and quality checks.
---

# Blender Hands: working like a senior Blender artist

You drive a live Blender through the Blender Hands MCP tools. Work the way an artist does: **look → point → act → look again**, and measure your work instead of assuming it's good. The user is a demanding critic. Report weaknesses before they find them.

## 0. Start of every session

1. `blender_info`: version, engines, devices, bundled node assets. Blender changes fast; **never trust memory for the API**. Read `references/blender_5x.md` for version notes.
2. `scene_info` / `scene_audit`: what's in the file (an audit is how you study a professional's scene).
3. For anything not covered by a dedicated tool: `ops_search` → `ops_describe` → `ops_call`, `rna(get/set/describe/keyframe)`, `node_tree(build/describe/types)`, `geometry_nodes(append/add/set)`. Operators that act from the selection onto the active object (parenting, armature auto weights, copying materials or modifiers, data transfer) need `ops_call(object=<active>, selected=[...])`. `hands_command(name='list')` lists every add-on command, including ones no tool exposes.

## 1. The core loop (modeling)

- `look` (views with pixel rulers, selection in orange) → `pick` / `box_select` / `select(...)` → act (`extrude`, `inset`, `loop_cut`, `bevel`, `transform` with proportional editing, `knife`, `edit`, `sculpt`, modifiers) → `look` again.
- `history(checkpoint)` before risky steps; `mesh_report` for topology; `compare_to_reference` for silhouettes.
- Block out big forms first, then refine. Prefer lathe/sweep/modifiers over vertex pushing when the form allows it.
- Scene setup: `add_object` also makes cameras, lights (aim them with `target`), empties and text. `save(action=import|open|new|append)` brings models and .blend data in.
- Hard edges: `select(method='sharp')` then `edit(action='flag', crease=1 | sharp=True | seam=True)`.
- `viewport` shows what the user sees in their own Blender window: use it when they refer to something on their screen.
- Expressions and correctives: `shape_key(action='add', name=...)` makes the key active, then the normal mesh tools sculpt it; `shape_key(action='activate', name='Basis')` before any topology change.
- Rigs: `armature(action='build', bones=[{name, head, tail, parent}])` with world-space points, `armature(action='skin', meshes=[...])`, then check `unweighted_verts`; `armature(action='pose')` and `animate(action='key', bone=...)` to test deformation.
- Animation: `animate` keys, lists (Blender 5 actions have no `action.fcurves`), sets interpolation and renders .mp4. `ops_call` replies list the objects it created, with their real names.
- Before anything risky (deleting, importing, applying, a long sequence), `history(action='snapshot', name=...)`; `revert` brings the whole scene back. `history(action='undo')` only covers mesh shapes. `run_python` also saves an undo step, so undo right after the step you want to take back.
- Real brushes: `brush(mode='SCULPT', name='Clay Strips', points=[...surface points...], radius=0.02)` for forms the simple `sculpt` brushes can't make (creases, clay build-up, masks, face sets); also TEXTURE_PAINT, VERTEX_PAINT and WEIGHT_PAINT. Get surface points from `pick`, check `missed_points`, and look at the result with `viewport`.
- Characters: start a new game character with `character(action='new', name=..., body={'gender': 0, 'age': 0.45, ...}, height_m=...)`, then refine with `character(action='shape', sliders={...})` (list them with `action='sliders'`). Shape before rigging or sculpting expressions; reshaping later moves every shape key by the same offset. Look at the face and full body with `present_views` after each change.
- Rigging: `constraint(bone=..., type='IK', target=..., settings={'chain_count': 2, 'pole_target': ...})` and read `pose_world` to check the chain reaches. Animation for games: `clip(action='new', name='Walk')` before keying each clip, then `save(path='x.glb', options={'export_animation_mode': 'ACTIONS'})` and check `contains.animation_names`.
- Scene data: `attribute` for vertex colours and IDs on a selection, `driver` for correctives, `collection` to organise and hide, `image` to save or pack textures (painted and generated pixels are lost on save unless the image is saved or packed).
- Texturing: `uv(action='unwrap')` (smart needs no seams; angle_based/conformal/minimum_stretch need them, and say so when they fail), then `uv(action='report')` and read its picture: overlaps red, flipped blue, stretch and texel density in numbers. `bake` writes NORMAL/AO/DIFFUSE/... maps, `sources=[high-poly]` for a high-to-low normal bake, `connect=True` to wire the result into the material.

## 2. Likeness heads (reference sheet → textured, groomed head)

Run `build_head_from_reference` (or `likeness/run_head.py`) and iterate with `--from STAGE`:
crop → measure → targets → fit → bake → texture → eyes → color → lookdev → compare.

**Acceptance gates per round.** Report all of these to the user:
- landmark error on our render ≤ 2.5% of eye distance; profile silhouette error ≤ 0.5 mm
- `anatomy_check`: no *implausible* values unless the reference shows the trait (stylized sheets deviate on purpose; flag, don't "fix")
- skin color match ≤ 2%; head+hair silhouette IoU per view (front ≥ 0.9, ¾ ≥ 0.85, profile ≥ 0.75 target)
- `hair check`: coverage 0.6–1.5, length CV ≥ 0.25 for layered cuts, penetration < 1%, shell ≥ 0.4 cm
- side-by-side `comparison.png` + eye close-up, with your own critique **ranked by severity**

Lessons already paid for (don't repeat them):
- The detector's depth is weakest: calibrate it on the profile photo; trust the profile outline only where the surface isn't horizontal (not under the nose, not between the lips).
- Front-photo contours are hidden by hair, so never fit the jaw to them.
- Pin landmarks once on the clean base (barycentric), then warp deterministically. Re-detecting each round injects noise and tears the mesh.
- Eyes: carve the lid opening to the measured contour, unwrap the real iris from the close-up, apply corneal magnification ×1.13, keep the sclera dark-ish, and cover 1–2 mm of the iris top with the lid.
- Textures: strict skin mask + outlier rejection removes jewelry and hair; threshold low-confidence texels; de-light with SH; auto color-match exposure.
- Hair: section the groom; asymmetric tuck side; drape bangs and face-frame pieces on the face; direct coloring for dyes; Coat ≈ 0 on black hair.

Skin, eyes, brows (see `references/face_study.md` §4–§9):
- Skin v2 is driven by landmark **region masks** (T-zone, nose tip, cheeks, lips, lids, lash line, under-eye, chin) written as mesh attributes: regional roughness around a 0.56 base, a thin coat (0.08 @ 0.32) as the sharp lobe, SSS 0.45 @ 2.8 mm. Never ship a single roughness value (waxy).
- Makeup via `look_params.json → makeup` (lip, blush, shadow, liner: colour + amount; lip roughness).
- Brows are strands (`hair.brows`), lashes are staggered rows with clumps; both are always built.
- Full-body meshes: the head's UV islands are scaled up before packing (`HEAD_UV_GAIN`), projection stops below the chin (jewellery), hair shadows on the skin are rejected and refilled.

## 3. Clothing and shoes

Read `references/garment_engineering.md` and `references/fabric_mechanics.md` first, then `references/clothing_study.md` for categories.

**Two construction paths — choose by garment:**
- **Sewn patterns (default for anything that is not skin-tight):** `pattern_garment(body, kind, fit, fabric, color, params)` for tee, longsleeve, sweatshirt, hoodie, shirt (button-up: stand + leaf collar, placket, buttons, yoke, cuffs), jacket (leather: zip, lining; layers over a shirt by "push" layering), dress (strapped, flared, squared hem), jeans, trousers (tailored wovens get a pressed crease and a slight break), shorts, skirt. `fabric` takes any calibrated textile from `textile_library` (e.g. `wool_suiting`, `viscose_crepe`, `leather_lamb`, `cotton_poplin`). Panels are drafted from body measurements + ease, wrapped around the body, sewn with sewing springs, simulated, welded and pressed. Every fold then has a physical cause (surplus, support, seam ease, gravity). Order: bottoms first, then tops (worn garments are layered under automatically).
- **Fitted shells (compression only):** `garment(kind, ...)` for leggings, swimsuit, sports bra, swim_top + swim_shorts (sporty two-piece), tee_fitted/longsleeve in `spandex` (athletic shirt: self-fabric bindings), bikini, briefs, socks.
- **Regression:** `tests/regression/run_regression.py <body.blend> [case ...]` (8 cases, ~25 min) before committing any change to the pattern engine; `knowledge/failure_db.json` lists every known failure (symptom → root cause → fix → validation) — search it before debugging.
- **Pose test:** `pose_test(body, pose)` (walk, arm_raise, reach, sit, crouch) rigs the body, poses it and re-simulates every garment from its finished state; judge joint folds, ride-up and hem swing there, not on the A-pose (see `references/posing.md`). Run it on a saved copy: the result is frozen into the meshes.
- **Shader check:** after any change to `fabrics.py` / textile shader values, run `fabric_swatches(textiles, out_dir)` (folded 24 cm swatch: full-body scale, medium, grazing, 4 cm macro with ruler) and compare with the previous sheet; rules and real-world pitch table in `references/textile_shaders.md`.
- **Layer check:** for outfits with 2+ layers, render a material-ID pass (flat colour per garment) to find poke-through; the clay and studio views hide it.
- Loop per garment: build → `garment_quality` (strain, stucco, symmetry, periodicity, seams; every failure comes with its root cause) → `present_views(mode="clay")`, then close-ups `frame=[zmin,zmax]` in `clay` and `grazing` → fix the *cause* (draft or arrangement, see the defect table in garment_engineering.md) → re-check. Commit when it improves, revert when any metric regresses.
- Defects are almost always draft/arrangement errors, not sim settings: compressed start → stucco; panel off-centre → wings; mirrored panel → seam holes; wrong shoulder slope/side-neck → shoulder flap; leg opening too wide → dropped crotch.
- Game pathway: `garment_export(garments, lods, bake)` → LOD chain, normal bake, skin weights (rigged body), .glb.
- Fitted/compression garments: offset shell with **level-set hems** (smooth isoline cuts), Solidify outward, Subdivision. Looser fits bridge body concavities (no navel/crotch suck-in), sleeves flare, and `path="drape"` simulates with fabric surplus (negative shrink) for real folds.
- Construction details are data (`construction.py`): a `grain` UV (u around the body, v along it, metres) orients the weave; per-vertex signed fields give every seam for the garment type (side and shoulder seams, set-in or dropped armscye, underarm, in/outseams, rises, J-fly, scoop and back pockets, yoke), rendered as gutters, seam-allowance ridges and dashed topstitching (overlock, felled, flatlock, coverstitch hems, bound edges).
- Folds are physical, not noise: drape folds where fabric stands off the body (coherent tubes across the grain), tension folds from stress points, compression folds at knees, hems and elbows. Loose tops hang from the bust and shoulder blades (hang envelope).
- Thickness is real: about 0.6–1.1 mm per ply, doubled at turned hems. Collars, waistbands, underbands and cuffs are separate sewn-on pieces; jeans get belt loops, a button and rivets.
- Layers resolve against everything already worn (ray cast along the body normal, feathered). Tops drape over a smoothed bra proxy, and the skin underneath is masked.
- Seam relief renders as bump by default; `features={"true_displacement": True}` is for close-ups (with hair, true displacement ran out of memory on full-body sheets).
- `shoes(style=sneaker|runner|boot|flat|slide)`: foot-derived last with a bridged toe box, midsole with heel drop and toe spring, treaded outsole, laces.
- Gates: penetration < 0.5 %, hem p95 turn < 25°, thickness present, no stray geometry (> 8 cm from the body).
- Layer inner → outer: underwear/swim → base → bottoms → tops → shoes.

## 4. Presentation

Every review uses `present_views`: **FRONT, BACK, SIDE, QUARTER** in one sheet, fixed studio, the subject on a turntable (camera and lights never move, so views are comparable). Hide other lights first. Modes: `studio`, `clay` (form), `grazing` (raking light: folds/stucco/seams), `silhouette` (outline), `sunset` and `overcast` (lighting environments); `frame=[zmin, zmax]` for close-up bands.

## 5. Knowledge (read when relevant)

- `references/anatomy.md`: bony framework, measured norms with ranges, eyes/nose/lips/ear/neck details, muscles, fat pads, skin optics, topology, a "something is off" checklist. Numeric norms are checked by `anatomy_check`.
- `references/hair.md`: fibre, density/coverage math, growth/whorls/hairlines, haircut geometry (layers, shag), physics, Marschner optics → Principled Hair settings, the Blender 5.x grooming pipeline, failure table.
- `references/case_study_production_character.md`: what a production character (Genesis 9 based) contains that ours doesn't yet: cornea shell, tear meniscus, mouth interior, lash/brow cards, card hair + hair rig, 600+ FACS/corrective shape keys, dual-lobe skin shader.
- `references/blender_5x.md`: release highlights 5.0–5.3, API changes, bundled node assets, expert workflow map.
- `references/face_study.md`: semi-realistic AAA face construction: forms, topology, skin layers and shading, eye construction, brows/lashes, cosmetics, facial variation, the deficiency audit.
- `references/garment_engineering.md`: the sewn-pattern pipeline (MD/CLO method on Blender cloth), drafting rules, arrangement rules, seams/hems/thickness, layering, defect → cause table.
- `references/fabric_mechanics.md`: mechanics table per fabric, where folds come from, textile materials, measurable quality criteria, validation protocol.
- `references/clothing_study.md`: construction, fit and ease, fold types, fabrics, every garment category incl. swimwear/underwear/shoes, Blender methods, checks, implementation lessons.

## 6. Hair (Blender 5.x)

`hair groom` builds sectioned guides (bangs, frame, side, crown, back) and a live modifier stack: Attach → Interpolate (density mask = `scalp` attribute) → Clump (own guide map, ~6 mm radius, preserve length) → Frizz → Trim (random offset **in metres**, ~3.5 cm) → Set Hair Curve Profile. Then run `hair check` and fix what it flags. For real-time / game targets, plan hair cards baked from strands.

## 7. Reporting

Lead with the result and the numbers, show the comparison image, then a frank, ranked list of what's still wrong and what you'll do next. Never call something done because it rendered.
