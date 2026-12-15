---
name: blender-hands-artist
description: Use when modeling, sculpting, texturing, grooming hair, rigging or rendering in Blender through the Blender Hands tools (MCP server + add-on), especially likeness heads from reference photos. Covers the look-point-act loop, full Blender API access, anatomy and hair knowledge, and quality checks.
---

# Blender Hands: working like a senior Blender artist

You drive a live Blender through the Blender Hands MCP tools. Work the way an artist does: **look → point → act → look again**, and measure your work instead of assuming it's good. The user is a demanding critic. Report weaknesses before they find them.

## 0. Start of every session

1. `blender_info`: version, engines, devices, bundled node assets. Blender changes fast; **never trust memory for the API**. Read `references/blender_5x.md` for version notes.
2. `scene_info` / `scene_audit`: what's in the file (an audit is how you study a professional's scene).
3. For anything not covered by a dedicated tool: `ops_search` → `ops_describe` → `ops_call`, `rna(get/set/describe/keyframe)`, `node_tree(build/describe/types)`, `geometry_nodes(append/add/set)`.

## 1. The core loop (modeling)

- `look` (views with pixel rulers, selection in orange) → `pick` / `box_select` / `select(...)` → act (`extrude`, `inset`, `loop_cut`, `bevel`, `transform` with proportional editing, `knife`, `edit`, `sculpt`, modifiers) → `look` again.
- `history(checkpoint)` before risky steps; `mesh_report` for topology; `compare_to_reference` for silhouettes.
- Block out big forms first, then refine. Prefer lathe/sweep/modifiers over vertex pushing when the form allows it.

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

## 3. Knowledge (read when relevant)

- `references/anatomy.md`: bony framework, measured norms with ranges, eyes/nose/lips/ear/neck details, muscles, fat pads, skin optics, topology, a "something is off" checklist. Numeric norms are checked by `anatomy_check`.
- `references/hair.md`: fibre, density/coverage math, growth/whorls/hairlines, haircut geometry (layers, shag), physics, Marschner optics → Principled Hair settings, the Blender 5.x grooming pipeline, failure table.
- `references/case_study_production_character.md`: what a production character (Genesis 9 based) contains that ours doesn't yet: cornea shell, tear meniscus, mouth interior, lash/brow cards, card hair + hair rig, 600+ FACS/corrective shape keys, dual-lobe skin shader.
- `references/blender_5x.md`: release highlights 5.0–5.3, API changes, bundled node assets, expert workflow map.

## 4. Hair (Blender 5.x)

`hair groom` builds sectioned guides (bangs, frame, side, crown, back) and a live modifier stack: Attach → Interpolate (density mask = `scalp` attribute) → Clump (own guide map, ~6 mm radius, preserve length) → Frizz → Trim (random offset **in metres**, ~3.5 cm) → Set Hair Curve Profile. Then run `hair check` and fix what it flags. For real-time / game targets, plan hair cards baked from strands.

## 5. Reporting

Lead with the result and the numbers, show the comparison image, then a frank, ranked list of what's still wrong and what you'll do next. Never call something done because it rendered.
