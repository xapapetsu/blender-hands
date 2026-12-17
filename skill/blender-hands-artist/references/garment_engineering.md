# Garment engineering: sewn-pattern construction in Blender

This is how the `pattern_garment` tool (modules `patterns.py`, `pattern_drafts.py`, `pattern_bottoms.py`)
builds clothing, why each step exists, and the defects each step prevents. It replaces the earlier
"offset the body and add procedural folds" method for everything except compression garments
(leggings, swimwear, sports bras, socks), which stay on the fitted-shell path in `clothing.py`.

## 1. The professional workflow it reproduces

| Industry step (Marvelous Designer / CLO3D / a pattern room) | Blender Hands equivalent |
|---|---|
| Measure the body (girths, heights, surface lengths) | `_measures(B)`: girths from convex body slices, acromion, side-neck point, shoulder slope, front/back surface profiles |
| Draft blocks with ease (bodice, sleeve, trouser, skirt) | `draft_top`, `draft_trousers`, `make_skirt` → `Panel` objects in metres, CCW, named seam segments |
| Cut panels with grain | `mesh_panel`: isotropic Delaunay mesh of a jittered triangular lattice; pattern coordinates kept as `grain` UV and `pu`/`pv` attributes |
| Arrange panels around the avatar | rings around body slices (`ring_param`, `fit_ring`), arm cylinders for sleeves, cone around the neck for hoods |
| Sew (seam pairs) | loose edges between partner vertices + `use_sewing_springs`, gravity keyframed off while sewing |
| Simulate | Blender cloth, ANGULAR bending, self-collision, proxy collider (smoothed bust/crotch bridge) |
| Press seams, finish | weld pairs, relax seam zig-zag (`press`), Solidify with doubled hem allowance, rib bands, pockets, hardware |
| Layer over worn garments | worn garments join the slice hulls (arrangement clears them), light stand-ins collide during drape, `_resolve_layers` clears exact parts afterwards |

## 2. Drafting rules that matter (each learned from a visible defect)

**Measure, don't assume.**
- Side-neck point is the top of the trapezius at `x = neck/6 + 1.2 cm`. Using "neck height" put the panel
  top 4 cm above the shoulder, which made a standing flap at the shoulder seam.
- Shoulder slope is the measured height difference side-neck → acromion. An assumed 4.5 cm on a flat
  shoulder left excess that folded from the neck down to the armhole.
- Front and back panel lengths are measured **over the surface** (bust, shoulder blades), not as a
  vertical drop. Vertical drop made panels short and the hem rode up.

**Ease is per fit and per zone** (`TOP_EASE`, `BOTTOM_EASE`).
- Tops: bust ease 4 / 10 / 18 / 30 cm (fitted / regular / relaxed / oversized). Hem width clears the
  hips plus 3–20 cm, or the tee rides up and bunches at the side seams.
- Set-in sleeves sit at the acromion (drop −0.4 cm regular). Dropped shoulders (+3 / +6 cm) belong
  only to relaxed and oversized fits. A 1 cm drop on a regular tee in A-pose folds over the shoulder point.
- Cross-front is narrower than cross-back: the front armhole is scooped 1.2 cm deeper than the back.
  Equal armholes leave a pleat from the shoulder to the front underarm.
- Knit sleeve caps are eased *in*: cap length = 0.95 × armhole. Woven caps take +2–4 % ease.
  Cap height is solved by bisection. If the cap would be too low or too tall for the fit, the sleeve
  width is solved instead.
- **Cap height is chosen for the simulation pose.** With arms raised about 45° (A-pose), the deltoid
  needs far less cap than a hanging arm. A 7 cm cap stood up as a puff sleeve. A 4–4.7 cm "action"
  cap with a wider sleeve lies smooth.
- Trousers: front/back quarter hip ± 1 cm balance. The crotch extension is hip/16 at the front and
  hip/9.5 at the back. The back rise climbs 3 cm and is angled 2.8 cm for the seat.
  The waist is measured along the tilted band line (back about 2 cm higher). Measuring it at one
  height gave a waistband 5 cm too big and flaps.
- Leg openings come from the girth *at the hem height* plus part of the ease. A shorts opening wider
  than the crotch-level width made the inner hems meet under the crotch, so the shorts looked like
  bloomers with a dropped crotch.

## 3. Arrangement rules (most "simulation" defects are really arrangement defects)

1. **Never start compressed.** The ring around each row is sized to the *combined* width of all
   panels at that height (`fit_ring`), plus a few mm. Fabric that starts compressed freezes into
   stucco micro-buckles that no amount of settling removes.
2. **Smooth the stand-off over height.** Per-row fitting creates ledges. The ring offset is computed on
   a 5 mm grid, then passed through a moving max and a box blur.
3. **Start rings on the mid-sagittal line, not at min/max y.** A flat belly or the buttocks put min/max y
   off-centre. That shifted whole panels sideways, overlapped front and back by 5 cm at one side
   seam, and caused 9 cm "wings".
4. **Panels must face outward, right side out.** A panel drafted as seen from the front and wrapped onto
   the back is mirrored from outside. Its winding is flipped and its grain u mirrored. Mixed normals
   tore holes along welded seams once Solidify was applied.
5. **Crotch extensions fold under the body.** The extension beyond the straight centre line drops
   (max to 1.5 cm below the crotch) and moves inward. It is never wrapped around the hip ring, which
   gathered 6 cm of excess at the centre back.
6. **Loft set-in sleeves onto the armhole.** The cap edge is laid exactly on the armhole loop by
   arclength (front underarm → shoulder → back underarm). The sleeve body then blends from that loop
   into the arm cylinder over about 7 cm. Two earlier methods failed:
   - A plain cylinder raised the cap into the shoulder.
   - Moving the cap edge onto the armhole (`attach`) while the interior lagged created a strip
     stretched 3–5× that became a pleat. `garment_quality` exposed it as sleeve strain p95 = 5.6.

   `attach` (Shepard-spread pre-sewing) is still used for hood neck edges.
7. **Hood down** is placed on a cone around the neck. The angle runs CF → CB along the neck edge, and
   the face edge wraps over the shoulder to the hood tip at the centre back. A hood placed up stays up
   (stiff fleece funnel).

## 4. Seams, hems, thickness

- Seam pairs get equal vertex counts. A longer partner gathers its excess as ease, for example the
  front side seam is 1.2 cm longer for the bust.
- Seam closure is measured before welding: mean gap < 3 mm and p95 < 2 cm means closed.
- Seams are pressed after welding: the seam line and its one-ring are relaxed, which removes the
  zig-zag between two triangulations.
- Thickness uses Solidify with the `hem_band` vertex group, so hems are double (turned allowance).
  Bands (collar, waistband, cuffs, hem rib) are separate sewn-on strips with their own fabric and
  stitches. Patches (kangaroo pocket) are cut from pattern space via `CN.patch`.
- Construction lines (pocket bags, fly J-stitch, yoke, back pockets) are SDFs in **pattern space**
  (`jeans_details`), where a cutter marks them, so they follow the drape exactly.

## 5. Layering

1. Bottoms first, then tops.
2. Worn garments are added to the slice hulls, so arrangement rings clear them and hem clearance
   includes them.
3. During the drape, only the worn garment's **body** collides, through a stand-in copy of its base
   mesh (collision shell 3 mm, friction 0.6). Colliding with the subdivided, solidified mesh was 5×
   slower. Bands, belt loops and buttons snagged the tee hem into a crumpled ring, so they are left to
   step 4.
4. After welding, `_resolve_layers` ray-casts against every evaluated worn part and feathers the push
   (4 cm above an obstacle, 2 cm below).

5. **Outer / stiff garments (jackets): "push" layering (F022).** Never sew a stiff textile while it is
   sandwiched between the body and a stand-in: the seams cannot close and it crumples. Instead
   (default for `kind="jacket"`, or `params.layer_collide=False`):
   - arrange and sew on the **bare body** (not the layered hulls: those widen the starting seam gaps),
     against a body collider thickened by `layer_gap` (5 mm);
   - `CL._conform_under` presses the worn layers in under the new garment along the body normal
     (once after welding, once against the final solidified + subdivided surface, since subdivision
     pulls coarse tubes inward);
   - `_resolve_layers` lifts the outer layer with a stiffness-scaled feather (`_layer_span`: knit 1 →
     leather 2.5) so it bridges the shirt's folds instead of copying them as lumps;
   - `CL._mask_covered_layers` hides fully covered inner faces with a non-destructive `LayerCull`
     Mask modifier (a 1.5 cm band stays visible at every outer edge, unless it pokes through).
     Sewn-on bands are sheets (have Solidify) and are culled too; buttons and rivets are not.
   - Check with a material-ID render (one flat colour per garment): any inner colour inside the outer
     silhouette is a poke-through.
6. Worn sleeves are tagged as arm in `Body.add_layers`; otherwise a shirt's sleeves hanging beside
   the hips enter the torso hulls (+22 cm "waist girth").

## 6. Drafting additions from round 7

- **Flared skirts and dresses:** square the hem to the side seam (raise the side corner by the side
  seam's excess length). A straight hem on a flared panel drops at the sides and curls into a bell.
- **Strapped bodices:** the neckline starts at the strap's inner edge (`nw = sw - strap_w`).
- **Tailored trousers:** taper the outseam inward below the hip (`thigh_taper`: straight 0.3,
  relaxed 0.2; never for shorts). A pressed crease is a stiff bending strip on the grain line before
  the sim (bend group `crease` ×15), plus a post-drape ridge and a shader line. The cloth solver cannot
  hold a pressed fold any other way. Woven tailoring fabrics only (no denim, no knits).
- **Shirt collars:** the stand is an annular sector whose top edge is ~3 cm shorter than the neckline;
  a rectangular stand opens into a cowl. The leaf's neck edge matches the shorter stand top.
- **Colours are linear.** Navy suiting ≈ (0.02, 0.025, 0.05); a white shirt ≈ 0.6–0.7, since 0.85
  blows out in the studio.

- **Hood down (F026).** Arrange the hood halves on a cone round the neck where the angle from CF
  is `phi = pi*(x + 1.6y)/(x_crown(y) + 1.6y)`: normalising by the crown seam's position puts the
  whole crown on the centre back so the two halves start together. A constant denominator left the
  crowns ~10 cm apart and sewing dragged one half across the back (a shoulder flap). The back of the
  cone hangs near-vertical (up to 82 deg) just clear of the shoulder blades. Check per-half x extents
  after the sim: each half must stay on its own side of the CB.

## 7. Known limits / next steps

- The tee sleeve head still shows a soft fold over the shoulder in A-pose. A shaped (asymmetric) cap
  front/back and posing the arm down before sewing are the next fixes.
- Hood down: the neck/collar region of the hood lumps on the shoulders. More frames or a lower-bend
  fleece would help.
- Posing: garments are simulated in the neutral A-pose. The pathway for poses is: rig the body
  (auto armature from landmarks), animate A-pose → target pose over 30 frames, and run the cloth with
  the sewn garment as the start state.

## 8. Manufacturing details (7E, finishing.py)
Every detail is a real-scale part parented to its garment and placed by pattern coordinates
(pu/pv/panel), so it lands on the same construction point whatever the drape.
- **Buttonholes:** 14 x 3 mm satin-stitched, vertical on the placket, ON TOP of the placket patch
  (lift = 2.5 x fabric thickness + 1.1 mm; measured from the shirt they were buried).
- **Bartacks** (jeans): back pocket top corners, front pocket end at the side seam, fly J bottom.
- **Woven neck label:** 45 x 20 mm inside the CB, 2 cm below the neck, on tees, longsleeves,
  sweatshirts, hoodies and shirts. Banded ground, no lettering.
- **Joggers:** metal eyelets 2.2 cm either side of the CF on the waistband, and cords 24 cm long
  with 18 mm tips. A cord bows out over the band, drifts toward the other cord, and has a slight
  wave; a straight drop reads as a rigid rod.
- **Collar points (F031):** arrange the leaf overshoot down the chest and back toward its own side.
