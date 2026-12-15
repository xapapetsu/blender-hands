# Case study: a production-quality character in Blender (user-supplied "Tasha" scene)

Studied December 2026 from a Blender 5.2 file the user shared. The textures were external and not included, so geometry, rig, shader networks and render setup were studied, plus clay and wireframe renders. The character is built on a **DAZ Genesis 9** figure; hair and accessories carry Unreal-style asset naming (`SK_…`, `T_…`, UE5 shader groups). Licensed third-party assets: study the techniques, never copy the assets into our tools.

## What it contains, and why it matters

| Area | What the artist's scene does | Ours (round 2) | Lesson |
|---|---|---|---|
| Base mesh | 37k-vert all-quad body; about 22k verts in the head; face edges ≈ 1.4 mm (≈ 0.7 mm after Subdivision ×1) | MakeHuman bust, face edges ≈ 3–4 mm | Start from a production-density base; let the user plug in their own licensed base (Genesis, MetaHuman export, a scan) |
| Eyes | separate mesh: sclera/iris with SSS **plus a cornea "moisture" shell** (transmission, IOR 1.38), normal maps | single sphere with clear coat | cornea shell + iris depth gives real refraction and highlights |
| Tear film | dedicated tear / meniscus mesh along the lid margins (transmissive, normal-mapped) | none | the wet line is a large part of "alive" eyes |
| Mouth | separate mouth mesh: teeth, gums, tongue; lips meet | none, so a dark gap shows in profile | model the mouth interior; close the lips with a proper seam |
| Lashes / brows | **alpha-mapped cards** with normal maps and albedo variation, rigged and shape-keyed | strand curves | cards are the production approach for lashes and brows (and for real-time hair) |
| Hair | **32k-triangle alpha-card hair**, colour + alpha textures, rigged with a 120-bone hair armature | strand curves | AAA real-time hair = cards baked from strands; film = strands. Support both |
| Shape keys | **627**: FACS expressions (`facs_*`), body shaping, joint correctives (`cbs`) | none | a character is posable and expressive; neutral-only heads read lifeless in motion |
| Rig | 579-bone body armature + face control widgets (`GZM_*`) + accessory armatures | none | rigging is part of "done" for a game character |
| Skin shader | a layered node group: colour, normal, **two roughness lobes (dual-lobe specular)**, detail-normal mix, bump, coat, tan, subsurface factor, wetness; UDIM textures; separate lip specular/roughness and makeup maps | one albedo, a procedural roughness, a micro bump | dual-lobe specular plus region maps (lips, T-zone) plus a tiling detail normal is the standard skin recipe |
| Render | Cycles, 1500 samples, no denoiser, AgX Medium High Contrast, two point lights, 2160×5760 portrait | Cycles 32–64 samples + OIDN, four area lights | final beauty frames use high samples; lighting can be simple when the materials are right |

## Anatomy-check calibration

Running `anatomy_check` on this head (landmarks from a clay render, ray-cast back to the mesh):
- **13 typical, 8 unusual, 1 implausible, 5 missing.** The missing ones are lid landmarks whose rays went through the eye holes (the checker now flags these rather than mis-measuring them).
- The unusual and implausible values are **stylistic**: a small mouth (42.8 mm), a low nasal tip projection (0.45), an obtuse nasofrontal angle (151°). These are the "anime-realistic" proportions of the character design.
- **Takeaway:** norms flag and explain; they must never auto-correct a deliberate design. Our subject shares the small-mouth trait (42.4 mm).

## Changes this drives in Blender Hands

1. A **pluggable base mesh** (`--base file.blend:Object`), so a user's licensed production base can replace MakeHuman.
2. **Feature meshes:** cornea shell, tear meniscus strip, lid-margin thickness, mouth interior with closed lips.
3. **Cards:** brow and lash cards; a strand-to-hair-card bake for real-time targets.
4. A **skin shader v2**: dual-lobe specular, region roughness maps, a tiling detail normal.
5. **FACS expression shape keys** (later): needed before calling a character game-ready.
6. **`scene_audit`**: the inventory and shader analysis used for this study, as a tool command, so any professional file can be studied the same way.
