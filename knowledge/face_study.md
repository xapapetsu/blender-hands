# Face study: building semi-realistic AAA game faces

This extends `anatomy.md` (bony landmarks, norms, regions) into **construction**: how a contemporary AAA character face is sculpted, topologized, shaded and dressed, and where our generated faces fall short. Measured values marked 【user file】 come from the production character the user shared (a Genesis 9 based character with 4K UDIM maps).

---

## 1. What "semi-realistic AAA" means

Current AAA characters target **plausible human anatomy with stylized clarity**:
- Real skin optics and anatomy, but cleaned up: even tone, controlled pores, readable lids and lips.
- Slightly idealized proportions: larger eyes, smaller nose and mouth, cleaner jaw. The user's reference character measures a 42.8 mm mouth and 0.45 nasal tip projection, both below adult norms, on purpose.
- Strong silhouettes and readable shapes at game-camera distance (2–5 m), *and* hero detail for close-ups.
- **Consistency across layers**: geometry, normal detail, albedo, roughness and SSS all describe the same face. Mismatched layers are what makes CG faces read as masks.

The uncanny-valley triggers, in order of how fast people notice them:
1. Dead eyes: no wet line, white sclera, no lid shadow, a fully exposed iris, wrong highlights.
2. Plastic skin: uniform roughness, no pores, too much or too little subsurface scattering.
3. Mouth: lips without a vermilion border or texture, corners not tucked in, a gap or an absent interior.
4. Missing secondary hair: brows, lashes and fine hairline (vellus) hair.
5. Perfect symmetry.
6. Lighting that flattens forms (a frontal key with no rim or fill structure).

---

## 2. Sculpting: how the forms are built

### 2.1 Order of work (primary → secondary → tertiary)
1. **Primary (big forms, about 1–5 cm):** the cranium egg, face mask, jaw block, neck cylinder. Check them **in silhouette from all four views** before anything else.
2. **Planes:** the face is a set of planes. Front (brow → cheek → muzzle), side (temple → zygoma → jaw), the underside of the jaw, and the transitions between them (the cheekbone ridge, the jaw line, the nasolabial region). Artists block planes first (the "Asaro head" approach), then soften.
3. **Secondary (0.5–1 cm):** lids, the nose cartilages (domes, alae), lip volumes (the upper lip's three masses, the lower lip's two), the chin pad, ear folds, the brow ridge, the temporal hollow, the zygomatic arch, the masseter, the sternocleidomastoid.
4. **Tertiary (under 1 mm):** pores, fine wrinkles, lip lines, skin stretch patterns. This lives in **normal/displacement maps**, not geometry.

### 2.2 Rules sculptors use
- **Overlap:** the upper lid overlaps the lower at the outer canthus; the upper lip overlaps the lower at the corners; the ala overlaps the cheek. Overlaps give depth cues.
- **Rhythm and S-curves:** the profile is a chain of S-curves (forehead → nasion → dorsum → tip → columella → lip → chin). Straight lines read as CG.
- **Corner depth:** the mouth corners and the inner and outer eye corners are *deep*. The mouth corners sit about 1.5–2 cm behind the lip front.
- **The eye is a ball in a socket**: lids wrap the sphere. The lower lid follows the eyeball's curvature and doesn't lie flat.
- **Asymmetry:** 1–4 mm of left/right difference is normal (`anatomy_check` asymmetry). Never mirror the final sculpt.
- **Soft tissue sag:** gravity pulls the cheeks, jowls and lower lid slightly down even in youth.

### 2.3 Tool mapping (Blender)
- **Primary:** Grab / Elastic Deform / Snake Hook; Voxel Remesh to keep density even.
- **Secondary:** Clay Strips, Draw Sharp (lid creases, lip line), Crease, Pinch, Smooth, Inflate (lips, chin pad).
- **Tertiary:** Multires with displacement or normal bakes. Pores via an alpha brush or procedural textures (§4.4).
- **Headless (our pipeline):** a landmark-driven thin-plate warp of a base mesh (primary/secondary), profile-silhouette fitting, a lid carve, and procedural micro-detail in the shader.

---

## 3. Topology

| Requirement | Why |
|---|---|
| Concentric loops around the eyes and mouth | they follow orbicularis oculi/oris, so blinks and speech deform cleanly |
| A nasolabial loop (ala → mouth corner → chin) | smile fold and expression lines |
| Lid margins as clean edge rings with real thickness (inner and outer rows) | the lid edge, wet line and lash root all need their own edges |
| Poles at the temple, mid-cheek, under the jaw (never on the lids or lip corners) | poles pinch under deformation and subdivision |
| Even quads, denser at the eyes, lips, nose and ears | detail where it's needed |
| Real-time budgets | AAA hero head **20–60k triangles** at LOD0 (plus separate eyes, lashes, brows, teeth, tongue, tear film); LODs halve each step |

Measured 【user file】: the head region has **about 22k verts**, a face median edge of **1.37 mm** (0.68 mm after one Subdivision level), all quads. Our MakeHuman-based head is roughly 2–3× coarser, so detail must come from maps.

**Separate meshes a game face needs:** eyes (sclera/iris + cornea shell), tear film / meniscus, eye occlusion (a soft shadow shell), lashes (cards), brows (cards or strands), teeth, gums, tongue, and peach fuzz (optional cards).

---

## 4. Skin shading

### 4.1 Layers (texture set)
| Map | Content | Notes |
|---|---|---|
| Albedo | melanin + hemoglobin colour, freckles, moles | **no lighting, no AO** baked in (de-light photo projections) |
| Normal (tangent) | pores, fine wrinkles, lip lines | measured 【user file】: head normal XY std ≈ **0.064** (subtle); cloth normals ≈ 0.26 for comparison |
| Roughness | region map | 【user file】 median **0.71** (p10 0.68, p90 0.78); **lips 0.44**; forehead 0.75; cheek 0.71; nose 0.71; chin 0.74. That's before the dual-lobe shader combines it |
| Specular / cavity | dims specular in pores and creases | prevents the plastic sheen |
| Subsurface weight / colour | thin areas (ears, nostrils, lids) transmit more | |
| Wrinkle maps (dynamic) | expression-driven normal blends (brow raise, squint, smile) | 【user file】: separate *soft* and *dynamic* wrinkle maps |
| Detail / micro tiling | 8K or tiled micro pores blended by region | 【user file】: SkinMicro maps, 8K wet-skin height |

### 4.2 Shading model
- **Dual-lobe specular** (standard in AAA and in the user's file): a broad, rough lobe (skin surface, roughness ≈ 0.55–0.7) plus a sharp, thin lobe (sebum/oil, roughness ≈ 0.25–0.35). In Blender Principled that's base Roughness ≈ 0.55–0.65 plus **Coat** weight 0.15–0.35, Coat Roughness 0.3, Coat IOR 1.4, with the coat masked stronger on the T-zone, nose tip and lips.
- **Specular level:** skin IOR ≈ 1.4 (Specular IOR Level ≈ 0.4–0.5). Higher looks wet.
- **Subsurface:** random walk, Radius (1.0, 0.35, 0.2), **Scale about 3–6 mm** at real-world size. Too large looks wax (round 1's failure); too small looks plaster.
- **Regional colour** (hemoglobin): cheeks, nose tip, ears, knuckles and lips are redder; the forehead is yellower; the jaw and upper lip slightly grey-blue (beard shadow, faint in women); under the eyes violet-brown (thin skin over vessels).
- **Micro-detail density:** pores are densest and largest on the nose and inner cheeks, smaller on the forehead, finest on the eyelids, absent on the lips (lips have vertical lines instead).

### 4.3 Region masks (how the tool builds them)
Every texel of the head UV has a baked world position. Region masks are **distance fields to landmark polygons and curves** evaluated per texel. Masks: lips (vermilion), lip corners, nasolabial, nose (dorsum/tip/alae), T-zone, cheeks (malar), under-eye, upper lid, lower lid, brow, forehead, jaw/beard area, ears. They drive roughness, coat, redness, pore strength and cosmetics. These masks are the key reusable system (`likeness/regions_uv.py`).

### 4.4 Procedural pores (when no scan maps exist)
Multi-scale Voronoi (distance to F1) for pore pits, plus a fine noise for surface grain, plus a low-frequency noise for tone. Scale pores to real size: about **0.1–0.25 mm** pitch on the nose, 0.3–0.5 mm on the cheeks. Strength is masked by region. Feed them through Bump (distance about 0.1–0.3 mm), not displacement.

---

## 5. The eye

### 5.1 Anatomy recap (see `anatomy.md` §5.1)
The eyeball is about 24 mm, with a cornea bulge (radius about 7.8 mm, IOR 1.376) over a **recessed, slightly concave iris** (diameter about 11.7 mm) and a pupil of 2–8 mm. The limbal ring is darker, stronger in youth. Sclera, measured 【user file】 eye texture: **≈ sRGB (177, 157, 151)**, a warm off-white, never pure white, with fine red vessels toward the corners.

### 5.2 Construction (game / film)
| Layer | Mesh | Shader |
|---|---|---|
| Sclera + iris | sphere, with the iris region pushed **inward** (concave) | SSS on the sclera; iris colour and photo; dark limbal ring |
| Cornea | separate shell with a front bulge | transmission 1.0, IOR 1.376, roughness 0, glass-like |
| Tear film / meniscus | thin strip along the lower lid margin (and the upper) | transmissive, wet, slight normal; 【user file】 has a dedicated tear mesh and texture |
| Eye occlusion | a shell slightly in front, dark at the lid edges | darkens the sclera at the lids (contact shadow); essential in real time |
| Caruncle | the pink tissue at the inner corner | redder, wet, with SSS |

### 5.3 Eye lighting and reading rules
- The **upper lid shadow** on the sclera is mandatory; without it, eyes glow.
- One or two small, sharp catch-lights. Large area-light reflections read as glassy.
- The iris must be darker than you think; the measured iris in the reference was about RGB 58–112.
- Gaze: both eyes converge on a point. Parallel gaze reads as vacant.

---

## 6. Brows, lashes and fine hair

- **Brows:** hairs grow from about 5–8 mm roots. **Direction field:** at the head (medial) the hairs point up and slightly outward; in the body, up and laterally; in the tail, laterally and down. Density is highest in the body; the edges are feathered. Make them with strand curves or alpha cards (【user file】: card brows with albedo variation and normal maps, alpha ≈ 0.9). Never paint brows into the skin texture alone, or they look tattooed.
- **Lashes:** upper 90–160, 8–12 mm, clumped in 3–5s, curled up; lower 60–80, 5–7 mm, sparse. Use cards with alpha (【user file】: a 4K lash atlas) or curves. The lash line darkens the lid margin.
- **Vellus / peach fuzz:** tiny, light hairs on the cheeks, jaw and upper lip that catch rim light. Optional, but it's what sells skin in close-ups.
- **Hairline:** the scalp hairline needs graded density: sparse fine hairs in front of the dense hair. A hard edge is a dead giveaway.

---

## 7. Cosmetics

Makeup is a shading layer on top of skin. It changes albedo, roughness and specular, and sometimes adds small geometry (lashes).

| Product | Where | Shading effect |
|---|---|---|
| Foundation / concealer | whole face; heavy under the eyes and around the nose | evens albedo (low-pass the variation by 30–60%), slightly raises roughness (matte) or lowers it (dewy) |
| Powder | T-zone | raises roughness and kills the coat lobe |
| Blush | apples of the cheeks toward the temples | +red/pink albedo, soft-edged |
| Bronzer / contour | under the cheekbones, temples, jaw edge, nose sides | darker warm albedo; sculpts the planes |
| Highlighter | cheekbone tops, nose bridge, cupid's bow, brow bone | lower roughness and/or slight shimmer (sheen) |
| Eyeshadow | upper lid to crease (and the lower lash line) | colour on the lid; shimmer variants are metallic-ish with low roughness |
| Eyeliner | along the upper (and lower) lash line, sometimes winged | near-black, sharp edge, slightly glossy |
| Mascara | lashes | thicker, darker, more clumped lashes |
| Brow product | fills the gaps in the brow shape | colour between the hairs |
| Lipstick / gloss | vermilion | colour; matte (roughness 0.5) to gloss (0.1 plus coat); liner defines the border |

The **cosmetics presets** in the tool (`none`, `natural`, `glam`, `smoky`, `editorial`) are combinations of these layers driven by the region masks. Makeup must follow anatomy: blush sits on the malar fat pad, not in a circle in the cheek's middle.

---

## 8. Facial variation (to avoid "same face" and to hit a target)

| Axis | What changes |
|---|---|
| Sex | brow ridge, jaw/chin, nose size, lip fullness, eye size impression, neck; see `anatomy.md` §7 |
| Age | skin thickness and texture, fat descent (tear trough, jowls, nasolabial depth), lid hooding, lip thinning, nose drooping, ear lengthening; wrinkles accumulate in expression lines |
| Body mass | buccal and submental fat, jaw definition, neck width |
| Ancestry | lid crease and epicanthic fold, nasal bridge height and alar width, lip fullness, facial flatness/projection, skin melanin; **always from the reference, never presets** |
| Individual | asymmetry, moles and freckles, scars, ear shape, hairline shape, tooth show |
| Expression rest state | resting mouth corner height, lid aperture, brow height; these strongly affect perceived personality |

A character's identity mostly lives in the **eye region (lid shape, brow position), the nose, the mouth corners and the jaw outline**. Likeness work should spend effort there first.

---

## 9. Deficiency audit of our implementation (Dec 2026) and replacements

| Deficiency (seen in renders) | Old method | Replacement |
|---|---|---|
| Waxy, uniform skin | a single albedo, procedural roughness noise, a flat SSS radius | region masks → roughness and coat (dual lobe), hemoglobin zones, regional pores; SSS 3–6 mm |
| Glowing eyes | a single sphere with clear coat, a bright procedural iris | a cornea shell over a concave iris, a photo iris, measured warm sclera, a tear strip, lid occlusion shadow |
| No brows / lashes visible | lashes as thin curves; brows only in texture | strand brows with a direction field; denser, clumped lashes with a lash-line darkening mask |
| Flat lips | geometry from landmarks, texture only | lip region roughness (0.44 measured) + coat, vertical lip lines, vermilion border highlight |
| Mouth gap | the base mesh's inner lips | the lid-style carve for the stomion seam (planned) plus an interior mesh |
| Coarse topology | MakeHuman hm08 subdivided once | a pluggable production base; meanwhile, detail in normal maps |
| Same-looking faces | one base | variation axes driven by landmarks, a cosmetics layer, asymmetry preserved |

### 9.1 Implemented this round (validated in renders)

| Issue | Implementation | Where |
|---|---|---|
| Face got ~1 % of a full-body texture (blurry, smeared) | head UV islands scaled ×5 (linear) before packing on full-body meshes (`HEAD_UV_GAIN`); production heads get their own texture set at 2–4× body density | `pipeline/bake_maps.py` |
| Choker/necklace/strap residue on neck and chest | projection gated below the chin (`PROJ_BELOW_CHIN`, 2 cm); the body is filled with the measured skin tone plus ±5 % low-frequency variation | `pipeline/make_texture.py` |
| Waxy skin | base roughness 0.56 with regional targets (cheek 0.60, T-zone 0.47, chin 0.50, nose tip 0.42, lips 0.36, under-eye 0.50), pores rougher in the pit; coat 0.08 at roughness 0.32 as the sharp lobe; SSS weight 0.45, scale 2.8 mm, radius (1, 0.36, 0.2), anisotropy 0.8 | `lookdev.skin_material`, masks from `regions.face_masks` |
| No makeup control | `look_params.json → makeup`: lip / blush / shadow / liner colour and amount, lip roughness; masks from landmarks (lip polygon with a 0.6 mm feather) | same |
| No brows | strand brows: ~520 hairs per brow in the landmark brow polygon; head up, body lateral with converging rows, tail lateral-down; 15° off the skin; 4.5–8.5 mm; Principled Hair (melanin) | `hair.brows`, `hair.fine_hair_material` |
| Lashes missing with procedural hair | lashes were only built in the strands branch | lashes and brows are always built |
| Grey, dark sclera | sclera at measured production off-white (sRGB ~177/157/151 → linear 0.44/0.34/0.31) | `lookdev.eye_material` |

## Sources
User-supplied production character textures and scene (measured values marked 【user file】). Anatomical numbers: see `anatomy.md` sources. General practice: standard character-art workflow (primary/secondary/tertiary forms, plane-based blocking), real-time character production conventions.
