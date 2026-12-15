# Fabric mechanics, materials and quality criteria

## 1. Mechanics table (`patterns.MECH`)

Values are Blender cloth parameters calibrated at a ~1 cm mesh. Mass scales with areal density
(`mass = 0.15 kg × gsm/160` per vertex).

| fabric | gsm | tension | compression | shear | bend | friction | damping | thickness | kind |
|---|---|---|---|---|---|---|---|---|---|
| jersey | 160 | 12 | 1 | 3 | 1.2 | 6 | 5 | 0.7 mm | knit |
| heavy_jersey | 320 | 18 | 2 | 5 | 2.5 | 7 | 5 | 1.2 mm | knit |
| rib | 220 | 6 | 1 | 2 | 0.4 | 7 | 6 | 1.2 mm | knit |
| fleece | 300 | 15 | 2 | 4 | 3.0 | 8 | 6 | 2.2 mm | knit |
| denim | 400 | 60 | 6 | 18 | 9.0 | 5 | 4 | 1.0 mm | woven |
| stretch_denim | 340 | 25 | 4 | 10 | 6.0 | 5 | 4 | 0.9 mm | woven |
| twill (chino) | 260 | 45 | 4 | 12 | 4.0 | 4 | 4 | 0.7 mm | woven |
| poplin | 110 | 40 | 3 | 10 | 1.2 | 3 | 3 | 0.3 mm | woven |
| viscose | 120 | 20 | 1 | 3 | 0.15 | 2.5 | 2 | 0.3 mm | woven |
| satin | 100 | 25 | 1 | 4 | 0.2 | 1.5 | 2 | 0.3 mm | woven |
| canvas | 380 | 80 | 8 | 25 | 14 | 5 | 4 | 0.8 mm | woven |
| nylon | 70 | 30 | 1 | 5 | 0.4 | 2 | 2 | 0.2 mm | woven |

**What each parameter does to folds**

- **Bend** sets the fold wavelength. Low bend (viscose, satin) gives many narrow flutes. High bend
  (denim, canvas) gives few broad tubes and stacked breaks at the hem.
- **Tension and shear**: wovens resist stretch and drape on the bias through shear. Knits stretch, so
  jersey hugs and recovers.
- **Compression** is kept low. Fabric shortens by *buckling* (folding), not by shrinking edges.
- **Friction**: high values (fleece, rib) hold folds where they land. Low values (satin, nylon) slide.
- **Damping**: heavier fabrics settle faster. Light ones need longer settles.

## 2. Where folds come from (every significant fold needs one of these causes)

| cause | example | produced by |
|---|---|---|
| surplus width hanging under gravity | A-line skirt flutes, oversized tee | draft ease + gravity |
| support points (tension lines) | drag folds from the crotch, under the bust, from the shoulder to the underarm | collision + sewing tension |
| compression at joints | elbow / knee bunching (needs posing) | body pose |
| seam ease | sleeve head, bust ease at side seams | unequal seam lengths |
| accumulation at a stop | jeans stacking on the shoe, sleeve on the cuff | length > distance |

Procedural fold generators (sinusoids, noise displacement) are not used on pattern garments.
`garment_quality` flags their signature: symmetry > 0.97 or periodicity > 0.6.

## 3. Materials (fabrics.py v2)

- Grain-aligned: the `grain` UV holds the cut pattern in **metres**, so every garment shares one
  physical texture scale. Twill lines, wales and weave cells all have their real size.
- Weave structure: twill diagonal (denim 45°, about 3 mm pitch), plain weave, knit wales (jersey about
  1.2 mm), rib channels. Heather and slub use cell-based white noise, not smooth noise (smooth noise
  reads as wood grain).
- Sheen: wovens get grazing-angle sheen. Knits and fleece get fuzz.
- Roughness is varied per cell. Wear (denim wash) uses the convexity attribute, so ridges and fold
  crests fade first.
- Stitching: seam SDF attributes drive the gutter, ridge and dashed topstitch. Styles: overlock
  (knit), felled (denim and twill, double topstitch), flatlock (activewear), coverstitch (knit hems),
  blind (woven hems).
- Bump by default; true displacement is optional (memory).

## 4. Measurable quality criteria (`garment_quality`)

| metric | pass | failure means |
|---|---|---|
| strain p95 (3D / pattern edge length) | physical: ≤ 1.06 woven, ≤ 1.12 knit; current gate 1.40 / 1.45 (Blender cloth over-stretches at affordable steps) | panel too small: add ease |
| strain p5 | ≥ 0.80 (physical 0.90) | crushed: placement compressed or bend too low |
| stucco % (fold radius smaller than one edge) | ≤ 12 % (accepted tee ~10 %; seam creases count) | crumple: compressed start or collision fighting |
| symmetry (stand-off field vs its mirror) | ≤ 0.97 | procedural or mirrored folds |
| periodicity (ring FFT peak share) | ≤ 0.6 | evenly spaced artificial wrinkles |
| seam gap mean (before weld) | ≤ 3 mm, p95 < 2 cm | seam not sewn: placement too far apart |
| boundary loops | only hems and openings | open seam |
| poke-through | ≤ 0.5 % of covered skin | clearance or masking failure |

## 5. Validation protocol

1. **clay** at full body, then close-ups (`frame=[zmin, zmax]`) of the shoulders, waist and crotch, hems.
2. **grazing** close-ups: these expose stucco, seam ridges and pressing.
3. **silhouette**: proportion and fit (no flaps or wings).
4. **lighting environments** (`studio`, `sunset`, `overcast`): the material must hold up.
5. Run `garment_quality`. Record the numbers next to the render.
6. Keep a checkpoint (commit) when a defect is fixed. Reject a change if an earlier metric regresses.

Use the same camera, light and height for every before/after comparison (`present_views`).
