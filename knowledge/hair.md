# Hair: biology, growth, cuts, physics, optics and grooming in Blender

A working study for building believable hair. Each section ends in practical rules. Numbers live in `hair_data.json`; `likeness/groom_check.py` measures a groom against them.

---

## 1. The fibre

- **Structure:** the **cuticle** (overlapping scales pointing toward the tip, tilted about 2–4°), the **cortex** (keratin plus melanin granules, which give colour), and sometimes a **medulla** (core, often absent in fine hair).
- **Diameter:** scalp hair averages about **70 µm** (individuals range from under 60 to about 90 µm). 【Cottington 1976】 Populations differ: one Arab sample measured about 87 ± 5 µm. 【Alsharif & AlGhamdi 2022】 East Asian hair is typically thicker, with faster growth. 【Loussouarn 2016】
- **Cross-section:** round (straight, East Asian), oval (wavy), or flat-elliptical (tightly curled). Ellipticity drives curl.
- **Colour** comes from two melanins: **eumelanin** (brown-black) and **pheomelanin** (red-yellow). Black hair is nearly all eumelanin; red hair is pheomelanin-rich. **Dyed** colours (like this character's crimson streaks) can be saturations no melanin mix reaches. Model them with direct colour, not melanin sliders (a lesson from round 2: melanin plus red tint rendered ginger, not crimson).

## 2. Density and count

- Terminal hairs: **175–300 per cm²**, average about **223/cm²**. 【Harvard BioNumbers 116431】 Phototrichogram studies report lower means for some populations, such as 147 ± 8/cm². 【Alsharif 2022】 Density varies across the scalp and falls with age. 【Thai study, PMC7035527; Br J Dermatol 2012】
- A full head is about **100,000–150,000** fibres. Fibres grow in **follicular units** of 1–4 hairs.
- **CG rule:** you never render every fibre at real thickness. Render **N strands of radius r** chosen so the *optical coverage* matches a real head:
  `coverage_ratio = (N / scalp_area × 2r) ÷ (real_density × real_diameter)`. Real is about 223/cm² × 70 µm ≈ 156 per metre. Aim for **0.6–1.5**. Fewer, thicker strands at the same coverage render faster and read the same at portrait distance. Below about 0.5 the scalp shows (wig look); above about 2 the hair looks like a solid shell. `groom_check` reports this ratio.

## 3. Growth: scalp geography and direction

- **Hairline:** the frontal hairline curves, with **temporal peaks** (points at the temples) and **temporal recessions**. It's rarely a straight line, and the edge is soft: the first 5–10 mm are finer, sparser, shorter hairs. A hard, dense hairline edge is the number-one fake-hair tell.
- **Crown whorl:** usually one whorl, often slightly off centre and behind the vertex, and most often clockwise. Hair radiates from it, which sets the flow over the whole top.
- **Part:** the natural part follows the flow divergence; a styled part can override it. Near the part, hair lifts slightly before falling (**root lift**), so the scalp shows only in a thin line.
- **Sideburns and nape:** hair at the temples and sideburns grows **down and back**; the nape often grows **down and inward**, sometimes up at the very edge (cowlicks).
- **Rule:** every root needs a growth direction (the flow field). Style is applied **on top** of growth: combing bends hair away from its growth direction, and the bend shows near the root.

## 4. Length, growth rate and haircut geometry

- Growth is about **1 cm per month** (range 0.6–3.4 cm). 【Wikipedia, Human hair growth】 Thick hair grows faster.
- A **haircut** is defined by **length at each scalp region** plus **elevation** (the angle the hair was held at when cut):
  - **One-length / blunt:** all hair cut to the same *perimeter* line while hanging. Inner hairs are longer at the root (they travel further), so the ends stack into a heavy, solid line.
  - **Graduated:** cut at low elevation (about 45°). The ends stack into a short wedge at the back with weight above it.
  - **Uniform layers:** every hair the same length from its root, cut at 90°. The shape follows the head.
  - **Increased / long layers** (180°): short on top, long underneath, with movement and lighter ends.
- **Shag / wolf cut (this character):** short **crown and top layers**, a longer perimeter, heavy **texturizing** (point-cut, razor ends), **curtain bangs**, and face-framing pieces. It reads as **piecey clumps with tapered, feathered ends**, volume at the crown, and the ends flicked out at the jaw and nape.
- **Rule:** groom by **section** (bangs, face frame, sides, crown, back/nape), each with its own length range, flow and end behaviour. Uniform lengths create the "helmet" look (round 1's main failure).

## 5. Physics and styling

- **Gravity vs stiffness:** short hair is effectively stiff and stands off the scalp; long hair sags. The bend radius near the root grows with fibre thickness.
- **Collision and volume:** hair lies *on* the hair beneath it, not on the scalp, so each layer adds a few millimetres of offset. Total volume over the skull is typically 1–3 cm for medium hair. Too thin a shell gives the painted-on look.
- **Clumping:** fibres clump from moisture, oils, product and twist. Clumps converge toward the tips (the tip clump factor is high, 0.7–0.95, for "piecey" styles). Clump size varies, so use several scales.
- **Curl types:** 1 (straight) to 4c (coily). Curl radius and phase vary per clump; wavy hair has 2D waves that rotate along the strand.
- **Frizz and flyaways:** 2–5% of strands escape the clumps with random paths, and they're thin and lit at the edges. Without them the silhouette is too clean and CG-perfect.
- **Ends:** cut ends are blunt (unless texturized); natural or razor ends taper. The tips are thinner, giving softness at the silhouette.
- **Dynamics in Blender 5.2+:** an XPBD-based hair dynamics asset in Geometry Nodes (*Hair Dynamics*, experimental) plus Collider and Effector assets. 【Blender 5.2 release coverage】

## 6. Optics (why hair looks like hair)

- The **Marschner model** treats a fibre as a rough dielectric cylinder with tilted cuticle scales. Three lobes: **R** (surface reflection, an uncoloured primary highlight), **TT** (transmission, which is the backlit glow, strongest in light hair), and **TRT** (one internal reflection, a coloured, rougher secondary highlight). The cuticle tilt **shifts** the R and TRT highlights apart along the strand. 【Marschner et al. 2003; Pekelis/Gaukler notes】
- Dark hair is mostly **R**: a sharp white-ish sheen band, with little transmission. Too much primary sheen makes black hair read grey (a round-2 issue). Keep the primary narrow and controlled, and add a little coat at most.
- **Blender:** use *Principled Hair BSDF*.
  - **Chiang model** (physically based): parametrise by **Melanin** (0 to 1 is blond to black), **Melanin Redness** (pheomelanin share), **Tint** (dye), or by **direct colouring** for dyed or saturated hair. Set **Roughness** (longitudinal, about 0.25–0.4), **Radial Roughness** (about 0.3–0.5), **Coat** (fur-like sheen; keep about 0–0.1 for human hair), **IOR** 1.55, and **Random Color / Roughness** for per-strand variation.
  - Huang (4.0+) handles elliptical fibres.
  - Drive per-strand variation from curve attributes (`random`, `rand`, a dyed-streak mask) and use `Hair Info › Intercept` for root-to-tip gradients (ombre).
- **Render settings:** Cycles curves render as ribbons or 3D curves. Use enough **transparent bounces** if strands are semi-transparent at the tips, and denoising for fine strand noise. Tip radius tapering (to about 15–25% of root radius) gives a soft silhouette.

## 7. Grooming in Blender 5.x (the professional path)

Blender's built-in procedural hair node groups ship with Blender (*Essentials › Hair*): **Interpolate Hair Curves, Clump Hair Curves, Curl Hair Curves, Frizz Hair Curves, Hair Curves Noise, Trim Hair Curves, Set Hair Curve Profile, Braid Hair Curves, Duplicate / Generate Hair Curves, Smooth / Straighten / Rotate / Roll / Shrinkwrap / Displace / Blend Hair Curves, Attach Hair Curves to Surface, Redistribute Curve Points, Restore Curve Segment Length, Create Guide Index Map, Curve Info / Root / Segment / Tip, Attachment Info.** 【Blender manual, hair nodes; Blender Studio procedural hair nodes】

The standard pipeline:

1. A **Curves object** parented to the head, with *Surface* set to the head mesh and *Surface UV Map* set.
2. **Guides:** a few hundred to about 1,500 curves, sculpted (curve sculpt mode: Comb, Add, Density, Slide, Puff, Smooth, Snake Hook, Cut) or generated procedurally per section, as the tool does.
3. **Geometry Nodes modifier stack** on the curves object:
   `Interpolate Hair Curves` (guides → thousands of children; density mask by region) → `Clump Hair Curves` (tip clumping) → `Curl` / `Frizz` / `Hair Curves Noise` → `Trim Hair Curves` (random choppy ends) → `Set Hair Curve Profile` (root→tip radius) → optional `Hair Dynamics` (5.2+).
4. **Material:** Principled Hair BSDF driven by attributes.
5. **Check:** density/coverage, scalp show-through at the part and crown, penetration (strands inside the head), silhouette vs reference from every view.

For **game assets**, strands get converted to **hair cards**: textured strips with alpha, flow, depth and ID maps baked from a strand groom. You need card placement in layers (scalp cap → bulk → breakup → flyaways) and an anisotropic shading model. Strand-to-card baking is a separate, later stage.

## 8. Failure modes (seen in our own rounds) and fixes

| Symptom | Cause | Fix |
|---|---|---|
| Helmet / bowl look | uniform lengths, strands parallel to the scalp | sections with length ranges; layering (higher roots longer); flicked ends |
| Hair floating in front of the face | bangs/frame strands keep forward momentum after leaving the skull | drape constraint: clamp the distance to the face surface |
| Grey or brown sheen on black hair | strong R lobe plus Coat; melanin too low | Coat ≈ 0, roughness 0.35–0.4, darker base, check exposure |
| Ginger instead of crimson dye | melanin + redness can't reach saturated red | direct colouring for dyed strands; ombre by Intercept |
| Visible bald part or scalp | low coverage; roots sweeping away from the part | coverage ratio ≥ 1; dark scalp texture under the hair; root lift at the part |
| Horizontal "wings" | flare/flick too strong at the sides | per-section flick; limit radial flare |
| Clean CG silhouette | no flyaways, uniform clumps | 3–5% wisps; multi-scale clumps; tapered tips |
| Ears or face covered unlike the reference | the tuck isn't modelled | per-side asymmetry: swept back behind the ear on the tucked side |

## Sources

- Hair density 175–300/cm², mean 223 (Harvard BioNumbers 116431, from Rook/Dawber); female fibre count and 70 µm mean diameter (Cottington et al., J Soc Cosmet Chem 1977); Arab phototrichogram 147/cm², 87 µm (Alsharif & AlGhamdi, CCID 2022); Thai site variation (PMC7035527); ageing density and diameter (Br J Dermatol 2012;167:324); multi-ethnic growth and diameter (Loussouarn et al., Eur J Dermatol 2016)
- Growth rates (Wikipedia: Human hair growth, citing primary studies)
- Marschner, Jensen, Cammarano, Worley, Hanrahan, *Light Scattering from Human Hair Fibers*, SIGGRAPH 2003; d'Eon et al. 2011 (energy-conserving model)
- Blender manual: Hair node groups; Blender Studio blog: Procedural Hair Nodes; Blender 5.2 release coverage (XPBD hair and cloth dynamics)
