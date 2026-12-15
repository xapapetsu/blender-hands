# Fabric mechanics, materials and quality criteria

## 0. Round 7: calibrated textile library (`textiles.py`) — supersedes the MECH table below

Every textile has a physical layer (gsm, thickness, construction, stretch %, Cusick drape
coefficient target), a simulation layer (tension from stretch class, shear, compression, friction,
damping, **effective bending E calibrated with a virtual Cusick drape test**) and a shader layer
(fabrics.py kind + overrides). Garments built with any library name (`fabric="silk_charmeuse"`)
or a legacy name (jersey -> cotton_jersey_light, denim -> denim_rigid, ...).

**Virtual Cusick test:** 30 cm specimen on an 18 cm disc (the standard sizes: Sanad et al. 2012),
h = 1 cm, 110 frames; DC = (shadow - disc)/(specimen - disc) by rasterising the projection.

**Why:** the legacy bending values (jersey 1.2, denim 9) gave DC ~0.15 for every fabric (chiffon-like)
because Blender vertex mass at 0.15 kg/vertex dwarfs them (F014). Calibrated E spans 0.02 (silk) to
3670 (leather).

**Solver limits (measured):** bending >= ~200 tunnels through colliders -> bend capped at 60 and mass
reduced instead (E = bend/mass). In garment sims mass < 0.25x and bend > 20 destabilise sewing and
collisions (F016) -> garments saturate at E = 80 (bend 20, mass 0.25); denim/leather therefore drape
less stiffly in garments than their calibrated DC. Skin-tight cuts use real mass and bend <= 6.
Silk cannot get below DC 0.25-0.29 at 1 cm resolution (mesh too coarse for its fold wavelength).
Compression knits are unstable in the drape test and in negative-ease pattern sims (F015).

| textile | DC target | DC simulated | calibrated E |
|---|---|---|---|
| cotton_jersey_light | 0.38 | 0.373 | 72.88 |
| cotton_jersey_heavy | 0.52 | 0.509 | 229.40 |
| french_terry | 0.60 | 0.568 | 464.87 |
| fleece_brushed | 0.66 | 0.699 | 573.50 |
| rib_knit | 0.45 | 0.443 | 144.97 |
| cotton_elastane | 0.40 | 0.302 | 193.17 |
| athletic_compression | 0.42 | unstable | 309.92 |
| swim_tricot | 0.35 | unstable | 229.40 |
| denim_rigid | 0.82 | 0.782 | 1753.13 |
| denim_stretch | 0.74 | 0.761 | 912.55 |
| cotton_poplin | 0.62 | 0.642 | 157.98 |
| chino_twill | 0.72 | 0.733 | 573.50 |
| linen | 0.68 | 0.644 | 406.64 |
| wool_suiting | 0.58 | 0.596 | 314.21 |
| polyester_plain | 0.50 | 0.48 | 107.30 |
| nylon_taffeta | 0.55 | 0.537 | 82.91 |
| silk_charmeuse | 0.24 | 0.248 | 0.02 |
| satin_poly | 0.36 | 0.356 | 22.84 |
| viscose_crepe | 0.30 | 0.296 | 14.86 |
| leather_lamb | 0.90 | 0.834 | 3670.28 |
| suede | 0.86 | 0.748 | 1761.73 |
| rubber | 0.95 | 0.699 | 1174.49 |
| shoe_mesh | 0.80 | 0.839 | 920.12 |

Evidence: the same tee pattern in silk / cotton jersey / denim / leather
(`deliver/r7_same_pattern_4_textiles_clay.jpg`): silk clings with fine flutes, jersey drapes
softly, denim stands away with broad tubes, leather is boxiest. Leather vs denim are close
(both capped at E = 80 in garments) — known limitation.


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
