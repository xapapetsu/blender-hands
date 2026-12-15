# Clothing study: construction, fit, fabric, folds, and how to build each garment in Blender

The goal is game-ready clothing at semi-realistic AAA quality: correct construction, believable fit and folds, real thickness and edges, and fabric-specific shading. Measured values marked 【user file】 come from the production game textures the user shared.

---

## 1. Why our first clothes failed (the render the user flagged)

| Symptom | Cause | Rule |
|---|---|---|
| Torn, jagged hems at the neckline, sleeves and ankles | the garment was the body's faces copied along a face boundary | hems are **smooth cut curves** with a finished edge (§4.3) |
| Black inner faces at the openings | single-sided shells with backface culling | every garment has **thickness** (Solidify 0.5–2 mm) plus a hem turn-back |
| No folds, a "painted on" look | an offset-only shell | fitted garments get tension folds in a normal map; loose garments get **simulated drape** |
| Denim reads as cloudy noise | noise-texture colour | real weave structure (twill diagonal), wash fade at stress points, seams and topstitching |
| Shoe blobs | the foot shell, offset | shoes are **built**: outsole, midsole, upper, toe box, heel counter, collar |
| T-shirt hugs like spandex | zero ease | each garment type has an **ease** (§3) |

---

## 2. Construction basics

- **Patterns:** garments are flat 2D panels (front, back, sleeves, yoke, gussets, waistband) sewn along seams. The **grainline** (warp direction) controls how the fabric hangs: straight grain is stable; **bias** (45°) stretches and drapes (bias skirts cling).
- **Seams:** plain seam, flat-felled (jeans inseam, double topstitch), overlock (inside knits), coverstitch (knit hems: two parallel stitch rows), French seam (sheer fabrics). Seams are visible as **slight ridges plus stitch lines** and drive tension folds.
- **Hems and edges:** turned and stitched (woven hems, 1.5–4 cm), coverstitch (tees, 1.5–2.5 cm), bound or ribbed (necklines, cuffs: rib 1–2 cm, stretchier), raw or cut (distressed), elastic-encased (underwear, swimwear legs), picot or lace trim (lingerie).
- **Closures:** buttons and buttonholes, zippers (teeth plus tape plus slider), snaps, drawstrings, hooks (bra backs), elastic, laces.
- **Darts and shaping:** bust, waist and back darts; princess seams; yokes. They remove fullness where the body curves. A fitted woven top without shaping cannot hug the waist.

## 3. Fit and ease

Ease is the garment circumference minus the body circumference.

| Fit class | Ease at bust/chest | Ease at hip | Examples |
|---|---|---|---|
| Compression (negative ease) | −5 to −15% | −5 to −15% | leggings, tights, swimwear, sports bras, shapewear |
| Fitted | 0–5 cm | 0–5 cm | fitted tees, bodycon dresses, skinny jeans (with stretch) |
| Regular | 8–12 cm | 5–10 cm | standard tees and shirts, straight jeans |
| Relaxed | 15–20 cm | 10–15 cm | boyfriend jeans, relaxed shirts |
| Oversized | 25 cm and up | 20 cm and up | hoodies, oversized tees, baggy pants |

**Where fabric touches the body** (support points): shoulders (tops), bust apex, shoulder blades, hips and seat (bottoms), knees (when seated), waist (if belted or elasticated). Everything else hangs from them, and the folds radiate from support points toward gravity.

## 4. Folds: the seven classic types (Hogarth) and where they appear

| Fold | Looks like | Appears at |
|---|---|---|
| **Pipe** | parallel tubes hanging down | skirts, curtains, hanging sleeves; from one support line |
| **Zigzag** | sharp alternating folds | compressed tubes: jeans at the ankle (stacking), bent elbows and knees |
| **Spiral** | folds wrapping around a tube | sleeves on raised or twisted arms; leggings around the calf |
| **Half-lock** | a fold that turns back on itself | at a bend: the inside of the elbow, behind the knee, the hip crease |
| **Diaper** | U-shaped sags between two support points | between the shoulders (the back of a loose tee), a cowl neck, between hip bones |
| **Drop** | folds falling from one point | a shirt hanging from the bust, a fabric pinned at a point |
| **Inert** | fabric at rest on the ground or a surface | puddled hems, fabric on a seat |

Also: **tension folds** (radiating from a stretched point: buttons pulling, bust to armpit), **compression folds** (bunched: waist under a belt, ankle stacking), **stress lines** (straight creases along the stretch direction in fitted knits).

**Fold size scales with fabric thickness and stiffness:** silk makes many small soft folds, denim few large crisp folds, leather few broad rounded folds, knits soft rounded folds.

## 5. Fabrics

| Fabric | Weight / thickness | Drape and behaviour | Shading |
|---|---|---|---|
| Cotton jersey (tees) | 140–200 gsm, about 0.5–0.8 mm | soft, clingy, stretches, curls at raw edges | matte (roughness about 0.8), knit micro-structure (vertical V columns), slight sheen 0.1–0.2 |
| Rib knit (cuffs, tanks) | about 1 mm | stretchy, vertical ribs | rib normal pattern |
| Denim | 10–14 oz (340–475 gsm), about 1.0–1.5 mm | stiff, large crisp folds, stacking | **2/1 or 3/1 twill diagonal**, indigo warp over white weft; **wash fade** at the thighs, knees, seat and whiskers; seams with orange-gold topstitch; rivets |
| Chino / twill | about 0.6–0.9 mm | medium | fine twill, matte |
| Poplin / shirting | about 0.2–0.3 mm | crisp, small sharp folds | fine plain weave, slight sheen |
| Wool knit (sweaters) | 2–5 mm | bulky, soft, round folds | visible stitch pattern (stockinette, cable, rib), fuzzy sheen (Sheen 0.3–0.6), fibre fuzz |
| Fleece / sweatshirt | 1.5–3 mm | soft, thick | very matte, fleece fuzz, ribbed cuffs |
| Silk / satin | 0.1–0.2 mm | fluid, many small folds, clings | **anisotropic** highlights along the grain; satin roughness 0.2–0.3 |
| Spandex / nylon blends (activewear, swim) | 0.3–0.6 mm | compression, stretch lines | smooth, semi-gloss (roughness 0.35–0.5), slight sheen; colour shifts at stretch |
| Leather | 0.8–1.5 mm | stiff, broad folds, creases at bends | grain (Voronoi + noise), roughness 0.35–0.6, wrinkles at the joints, edge paint |
| Lace / mesh | about 0.3 mm | sheer | alpha pattern (transparent), thread normal; often over a lining |
| Canvas (sneakers) | about 1 mm | stiff | coarse plain weave |
| Rubber (soles) | | | roughness 0.6–0.8, darker in the grooves |

Game texture convention 【user file】: **C** (base colour), **N** (normal, with sculpted folds baked in: XY std ≈ **0.26**, four times stronger than skin), and **MRO** packed (Metal, Roughness, AO). Cloth roughness median ≈ **0.89**, AO median ≈ 0.93, metal 0 except on hardware.

## 6. Garment categories: construction notes and how to build each

The tool has two construction paths. **A: fitted** (body-offset shell with smooth cut hems, thickness, seams, tension detail). **B: draped** (a looser shell simulated with Blender Cloth over the body collider, so folds come from physics). Shoes are a separate generator.

### Tops
- **T-shirt:** front, back, two sleeves, rib neckband. Set-in sleeve at the shoulder point; coverstitched sleeve and body hems. Regular ease is B (drape); fitted tee is A. Folds: diaper below the shoulder blades and armpits, tension from the bust, compression at the waist if tucked.
- **Tank / camisole:** A. Thin straps (bound edges) or a racer back; neck and armholes bound.
- **Button shirt / blouse:** collar, stand, placket with buttons, yoke, cuffs, darts. B for regular fit; tension folds radiate from the buttons over the bust.
- **Sweater / hoodie:** thick knit, ribbed hem, cuffs and neck; hood with a drawstring; kangaroo pocket. B (relaxed or oversized), thicker Solidify (2–4 mm).
- **Jacket / coat:** structured, with lining, lapels, pockets, zipper or buttons, interfacing (stiffer). B with high stiffness, plus modelled details.

### Bottoms
- **Jeans:** waistband, belt loops, front scoop pockets, coin pocket, back yoke and patch pockets, fly with button and rivets, flat-felled seams, hem 1.5–2 cm. Skinny = A with tension; straight/relaxed = B with stacking at the ankle. Wash fade on the thighs and knees, whiskers at the hip crease, honeycombs behind the knee.
- **Leggings / tights:** A, compression (−8 to −12%); a wide elastic waistband; seams on the inner leg; stretch shading (lighter where stretched for sheer tights).
- **Trousers / chinos:** pressed crease (a front sharp fold), B.
- **Skirts** (pencil, A-line, pleated, circle): pencil = A with a vent; A-line and circle = B (pipe folds); pleats = modelled folds plus sim.
- **Shorts:** like the pants above, cut at mid-thigh; hem turn-up.

### One-pieces
- **Dress:** a bodice (fitted, A) plus a skirt (B), joined at the waist seam; or a sheath (A) or a slip (bias, B). Necklines: crew, V, scoop, square, sweetheart, halter, off-shoulder (needs elastic or a boned edge).
- **Jumpsuit / overalls:** a top and bottom combined; crotch depth matters; often relaxed (B).
- **Bodysuit / leotard:** A (compression), snap crotch closure; leg-opening height defines the style.
- **One-piece swimsuit:** A, −10% compression, lined; leg openings and neckline elasticated with smooth curved hems; optional cut-outs and straps.

### Swimwear and underwear
- **Bikini top** (triangle, bandeau, bralette, underwire): cups as separate panels following the bust, with ties or straps (thin cord geometry). A, built from the body region plus offset, with clean edges and a slight gap or lift at the cup edges. Strings are swept tubes.
- **Bikini bottom / briefs:** waistband line and leg lines as smooth curves; coverage styles (full, hipster, brazilian, high-leg). A with elastic edge rolls.
- **Bra:** cups (moulded or seamed), band, wire channel, straps with sliders, hook-and-eye back. Cups stand slightly **off** the body at the upper edge.
- **Boxers / briefs (men):** waistband plus pouch seams; boxers are B (loose).
- **Socks / stockings:** A; ribbed cuff; heel and toe seams; sheer stockings use a transparency gradient with stretch.
- Keep these garments **non-sexualized** in presentation: neutral A-pose, consistent lighting, the same treatment as any other garment.

### Shoes (built, not shrinkwrapped)
| Part | Notes |
|---|---|
| Last | the shoe's inner shape: foot plus allowance (length +10–15 mm, toe box room) |
| Outsole | rubber; outline = foot outline + 5–8 mm; tread pattern; **toe spring** 10–15 mm |
| Midsole | foam (sneakers) 15–35 mm, **heel drop** 6–12 mm; rounded sidewalls |
| Upper | vamp, quarters, toe cap, eyestay with lace holes, tongue, collar (padded), heel counter |
| Laces | swept tubes in a crisscross pattern |
| Heels / boots | heel block or stiletto geometry, a shank angle following the arch; boot shaft is A or B |
| Sandals / flats | thin sole (5–15 mm), straps as swept profiles |

## 7. Blender methods (and when to use which)

| Method | Use for | Settings |
|---|---|---|
| **Body-offset shell + level-set trims** (tool path A) | fitted and compression garments, swimwear, underwear, socks, bodysuits | select a body region by a scalar field (height, angle, distance to a curve) → cut **along the field's zero line** (smooth hem, not face edges) → offset along normals by thickness/ease → Solidify 0.5–1.5 mm → hem roll (bevelled boundary loop) → Subdivision |
| **Cloth simulation drape** (tool path B) | regular, relaxed and oversized tops, skirts, dresses, loose pants | the shell inflated by ease → Cloth (quality 8–10, mass, stiffness by fabric; pin group at the support lines) over a Collision body (thickness outer 2–5 mm) → bake 40–80 frames → apply → Solidify → Subdivision |
| Pattern-based sewing (cloth sewing springs) | hero garments, Marvelous-style | 2D panels around the body, loose edges as sewing springs, Cloth with "Sewing" force, shrink to fit |
| Normal-map folds | real-time LOD0 | bake high-res sim or sculpt folds onto the low-poly garment (【user file】 cloth normals contain baked folds) |
| Geometry Nodes details | stitches (instances along seam curves), buttons, rivets, lace holes | Curve to Points + Instance on Points |
| Shoe generator | sneakers, flats, boots | built from the foot measurements (length, width, ankle height) |

**Collision and layering:** inner layers first (underwear → base → outer). Each layer collides with the body *and* the previous layers. Leave 1–2 mm gaps between layers.

## 8. Quality checks (tool: `garment_check`)
- no body penetration (sample points inside the body < 0.5%)
- the hem boundary is smooth: curvature along the hem loop has no jagged turns (max angle change per segment < 25°)
- thickness present (Solidify or a closed shell)
- ease within the fit-class range at the measured girths
- render from **front, back, side and quarter** with the same lighting

## 9. What the implementation taught us (validated in renders, Dec 2026)

Each lesson below came from a FRONT / BACK / SIDE / QUARTER render that failed, and the fix is now in the tool.

| Failure seen in the render | Root cause | Fix (in `clothing.py` / `fabrics.py` / `shoes.py`) |
|---|---|---|
| Bra top cut flat across the chest, cups uncovered | front/back side was measured against the **global** median depth (A-pose arms and feet skew it) and vertex density (nipple rings) skews a per-slice median | front/back = depth relative to the **mid-depth (min+max)/2 of the torso slice** at each height |
| Bust landmark 6 cm too low | "most forward point" picks the belly or ribcage on slight or leaning bodies | bust = height of **maximum chest depth** (back to front) in the band below the armpit |
| Garment fragments on the forearms | arm = straight axis + radius test; a bent elbow leaves the forearm outside the cylinder | arm **centreline from binned centroids** (stops when a centroid jumps > 7 cm: another limb); t = arc length |
| 3 m spike out of a hem | the level-set cut made sliver edges (t ≈ 0 or 1) that Solidify's even-offset exploded | nudge \|f\| < 0.4 mm off the isoline, weld (1.2 mm), dissolve degenerates, Solidify **without** even offset; `garment_check.max_stray_mm` flags any vertex > 8 cm from the body |
| Leggings read as latex | spandex roughness 0.42 + coat | spandex roughness 0.62, sheen 0.45, no coat; swim 0.5 + coat 0.04 |
| T-shirt sucked into the crotch / navel / between the breasts | an offset shell keeps every concavity | **bridge concavities**: Laplacian relax (hem loops relax only along themselves) + push back to body + ease, 90–170 iterations by fit class |
| T-shirt sleeves hug the arm | uniform ease | **sleeve flare**: extra ease grows toward the opening (12/20/30 mm regular/relaxed/oversized) |
| No folds after the drape | the sim starts at its rest shape, so there is no surplus fabric; coarse mesh | subdivide to ~6 mm before the sim; **negative shrink** (−3/−5/−7 %) = fabric surplus that buckles; compression stiffness = 0.1 × tension |
| Hem at the hip pulled the tee between the legs | hem height from the "hip" landmark (3 cm above the crotch) | hem = crotch + 0.36 × (waist − crotch) |
| Denim wash moved with the turntable | world-space normals in the shader | object-space normals (Texture Coordinate ▸ Normal) for any wear mask |
| Jeans looked like blue leggings | no construction | per-vertex **signed** distance fields for seams (side/in-seams, centre seams, J-fly, pentagon back pockets, yoke) + waistband distance → groove + dashed golden topstitch in the shader. Signed fields interpolate to an exact zero crossing across faces |
| No collar | the neckline was a bare cut | sewn-on **rib neckband**: the 18 mm strip next to the neck loop, duplicated 1.2 mm proud in rib knit |
| Laces left behind at the heel on the back view, camera framed 3 m of empty space | Bezier points given AUTO handles stay at the origin until an update; present_views only rotated meshes | lace splines are POLY; presentation rotates every renderable object type |

| Nipples/anatomy read through a sports bra and swimsuit | the shell followed the skin exactly; push-out to the real skin re-creates every bump | **moulded garments** (bras, bikini tops, swimsuits, bodysuits) fit a *Gaussian-smoothed bust proxy* (σ 1.4 cm, chest zone only) and the body underneath is **masked** |
| Skin poking through clothes, wasted shading under garments | the body is always rendered | production **body masking**: body vertices whose covering garment point is ≥ 2 cm (surface distance) from any hem go to vertex group `BH_covered`; an inverted Mask modifier hides them; shoes mask the feet. `garment_check` doesn't count penetration into hidden skin |
| Black holes at the shoulder after masking | the garment field isn't metric on slopes (trapezius) | mask by the garment's own hem distance (Dijkstra), not by the field value |
| Tee sank into the torso on the second garment | the first garment's Mask hid the collider; toggling `show_viewport` did not stop cloth/BVH from reading the masked mesh | the mask is **removed** during measuring/fitting/simulating and re-created afterwards |
| Toes read through sneakers | a body-offset upper keeps toe bumps; Laplacian bridging can't remove convex bumps | forefoot snapped onto the **convex hull** of the forefoot (blend 50→65 % of foot length), then relaxed |
| Black hair rendered pink under the studio lights | Principled Hair COLOR mode on near-black colours tints the TRT lobe | MELANIN parametrisation (0.96, redness 0.12); dyed strands = bleached melanin 0.78 + crimson tint, only on ~60 % of masked clumps |

### Shoe generator (`shoes`)
Built as last → sole unit → upper → laces:
- **Last:** the body's foot region, cut along a collar line that rises over the instep, offset 4 mm, subdivided, concavities bridged 60× (toes become a toe box), toe extended 8 mm.
- **Sole unit:** convex footprint outline (angle-resampled, smoothed, grown 6 mm) extruded into an outsole (6 mm, tread bump) and a midsole with **heel-to-toe drop** and **toe spring**; bevelled sidewalls.
- **Laces:** eyelet pairs ray-cast onto the upper at 42–70 % of foot length, criss-cross arcs, top bar, bow loops.
- Styles: sneaker, runner, boot, flat, slide.

### Layering order used for outfits
Underwear/swim → base (leggings, tee_fitted, bodysuit) → bottoms (jeans) → tops (tshirt drapes over the jeans' waistband) → shoes last.

## 10. Folds, thickness, seams, fabrics, construction (round 5)

Implemented in `addon/blender_hands/construction.py` (new) and `fabrics.py` v2; validated in front/back/side/quarter renders.

**Grain.** (Per-slice centres and radii must be smoothed along the height, ~4 cm Gaussian. Raw per-slice values jitter, and every texture on the grain ripples like wood grain. Smooth noise passed through a threshold draws contour lines; per-cell white noise gives crisp heather flecks and slub streaks.) Every garment gets a `grain` UV in metres: u = arc length around the body (from centre front; wrap at centre back), around each leg, or around the sleeve (from the sleeve top; wrap at the underarm seam); v = length along it. Knit wales, twill, slub streaks, stitch dashes and satin anisotropy all follow it.

**Folds** (three physical sources, never random lumps):
- *Drape (slack) folds*: amplitude ∝ stand-off from the body (0 at 4 mm, full at 29 mm) × how vertical the surface is; profile = rounded sine across the grain (wavelength by fabric: jersey 45 mm, denim 70 mm), phase meanders slowly and amplitude starts/stops with low-frequency noise. Torso folds use one fixed vertical axis (per-slice centres follow the shoulder blades and turn folds into horizontal ripples). Faded out above the armpit: shoulders and neckline carry the garment.
- *Tension folds*: radiating from stress points (armpits, on the side panel and sleeve only), bust-to-armpit drag lines on fitted tops, crotch whiskers on woven bottoms only (on knits they read as scratches).
- *Compression folds*: honeycombs behind the knee, stacking above the jeans hem, elbow and wrist bunching on long sleeves.
- *Hang envelope*: below the armpit a loose top may not sit inside the vertical extrusion of the cross-sections above it, so it falls from the bust and shoulder blades instead of wrapping the waist. Ramp it in over 7 cm and keep 2–7 cm clear of the sleeves (moving torso fabric through the armscye folds triangles over and the cloth solver explodes).
- Cloth sim: jersey bending 1.0, quality 8, small surplus (−0.4 % regular, −2 % oversized). Large surplus crumples into paper-like clusters. Sims are checked against a bounding box, retried once, and dropped if unstable (the procedural folds still apply).

**Thickness.** Real values: jersey 0.8 mm, denim 1.1 mm, spandex 0.6 mm. Turned hems are double fabric: a `hem_band` vertex group scales Solidify from ×1 to ×2 and the band stands 0.4 mm proud. Sewn-on parts are separate pieces with their own thickness: rib collar 1.4 mm, jeans waistband 2.6 mm (four plies), leggings waistband 1.2 mm, elastic underband on sports bras, rib sock cuffs. Band seam edges are level-set cuts relaxed along themselves; whole-face strips leave notches.

**Seams and stitching** (signed fields → true displacement, `displacement_method = BOTH`, plus bump):
- Tees: side and shoulder seams (θ = ±90° on the torso), set-in armscye (a plane through the shoulder point along the arm, shifted 2.5–5 cm down the arm for dropped shoulders), underarm sleeve seam, all overlocked (a gutter plus seam-allowance ridges). Hems: twin-needle coverstitch.
- Jeans: felled inseam (gutter + double golden topstitch at 3.5/9.5 mm + seam fade), plain overlocked outseam, centre rises, J-fly, scoop front pockets, pentagon back pockets, yoke, waistband with edge stitching. Hardware: 5 belt loops, shank button and 4 rivets. Loops and button must sit on the *waistband* (lift + thickness) or they disappear inside it.
- Activewear: flatlock seams (a flat raised stitch band both sides). Swimwear: bound edges with zig-zag.
- Stitch dashes = sin(u·k)·sin(v·k) on the grain (3.3 mm stitch length) so they dash along any seam direction.

**Fabric identity at distance:** heather mottling (jersey), warp slub streaks + abraded ridges + seam/hem fade + front-thigh wash (denim), stretch whitening over curvature (spandex, swim), cavity darkening in fold valleys from a per-vertex `convex` attribute (all). Regular twill bands alias into moiré at full-body scale: weft shows as a fine noise speckle; the bands are bump only.

**Layering.** The new garment is resolved against everything already on the body *with* thickness and sewn-on parts: rays are cast inward along the body normal from 3 cm outside, so the first lower-layer surface hit is the outermost one under that point. Thin parts like belt loops are caught, and the ray never snags on a lower garment's rim. The lift feathers over 2–4 cm (more above the obstacle) so the tee rides over the waistband instead of forming a shelf.

**Tops are worn over a bra.** Every top drapes over a smoothed-bust proxy (area-fair Gaussian: the densely meshed areola would otherwise dominate the average). The proxy is also the cloth collider. The skin underneath is masked.

## Sources
Standard garment-construction and pattern-making practice, Hogarth's seven fold types (*Dynamic Wrinkles and Drapery*), common fabric weights. Production texture conventions and measured values from the user's game-asset textures (【user file】).
