# Textile shaders: rules from the 7C swatch study (round 7)

Tool: `fabric_swatches` (addon `textile_macro.py`, MCP-callable). It renders every textile on the
same folded 24 x 24 cm swatch, which carries garment attributes (grain UV in metres, convex, a seam,
a hem). Four panels:
- **full:** 127 px, i.e. full-body scale. Look for aliasing, cloudy tone and plastic gloss.
- **medium:** studio light.
- **grazing:** relief and directional gloss.
- **macro:** a 4 cm frame with a 1 cm ruler, to check weave, knit or grain scale.

Run it after ANY change to fabrics.py or textiles.py shader values, and compare with the previous
sheet. Sheets: docs/round7/r7_swatches_before.jpg and r7_swatches_after.jpg.

## Rules learned
1. **No grid-aligned random cells.** Per-cell white noise on a FLOOR grid reads as rectangular
   pixel blocks at macro distance: heather, slub and linen looked digital. Use a jittered Voronoi
   cell value shaped to a soft lens (`cells(su, sv, fill)`). Never use a smooth-noise threshold:
   it draws contour lines like wood grain.
2. **Dye-lot / tone variation stays at or below 3 % overlay** (`dye_var`). At 8 % the full-body
   swatch showed cloudy blotches. Leather may use about 6 %, since hides vary.
3. **Gloss.** These read as wet plastic on the rig:
   - Plain synthetic weaves with roughness below 0.55. Use nylon/polyester at 0.6 with sheen 0.35.
   - Isotropic low-roughness satin.

   Satin's highlight comes from long warp floats: give it anisotropic 0.85 along the grain
   tangent, roughness about 0.32, and a specular tint toward the dye colour (`spec_tint`).
4. **Leather** is satin-matte:
   - roughness 0.6, coat at most 0.03;
   - pores duller than plateaus (`rough_grain` drives roughness from the grain Voronoi);
   - spec tint 0.2.

   A uniform roughness reads as vinyl however it is tuned.
5. **Crepe** has no regular weave: an irregular fine crinkle (distorted noise, pitch 0.9 mm,
   `bump_dist` 0.9). With a plain checker it read as smooth paper.
6. **Engineered mesh** (shoe uppers) is a regular staggered grid of round holes (cos u x cos v),
   with the dark lining showing through. Voronoi cells read as terrazzo.
7. **Real-world scale** (pitch = repeat of the visible structure). Too coarse reads as a costume
   fabric; too fine vanishes. The values now in the library:

| textile | structure | pitch | real reference |
|---|---|---|---|
| cotton jersey | knit wales | 0.8 mm | 12-16 wales/cm |
| rib 1x1 | rib | 2.4 mm | 1.5-2.5 mm per rib pair |
| spandex / swim | knit | 0.5-0.55 mm | fine tricot / jersey |
| denim | 3/1 twill lines | 1.3 mm | ~7-8 twill lines/cm (12-14 oz) |
| chino / wool suiting | 2/1 twill | 0.9 mm | 0.6-1.0 mm |
| poplin | plain | 0.3 mm | ~40+ threads/cm, invisible at full-body scale |
| linen | plain + slub | 0.6 mm | ~18-22 threads/cm |
| canvas | plain | 0.9 mm | 0.8-1.2 mm |
| crepe | crinkle | 0.9 mm | pebble ~0.5-1 mm |
| nylon taffeta | plain | 0.4 mm | fine |
| leather | grain (pores) | 1.5 mm | lamb nappa pebble 1-2 mm |
| shoe mesh | holes | 2.8 mm | 2-4 mm engineered mesh |

## Wear and fading (already in the shader; check on the swatch and on garments)
- **Fine marks go in the shader (F030).** Store only linear coordinates per vertex. A mark finer
  than ~3 edge lengths (whiskers, stitches, cracks) cannot be stored per vertex on a 1 cm mesh: it
  renders as blotches.
- Jeans placed wear (`_denim_wear`):
  - fade on the front thigh, strongest above the knee;
  - knee and seat fades;
  - 6 whisker streaks fanning from the inseam up toward the hip.

  All are broken up by fibre noise so they read as fibre loss, not paint.
- Denim:
  - wash: lighter on forward-facing areas (thighs, seat);
  - abrasion: ridges lighten (`abrade`);
  - seam fade: lighter along seams (`seam_fade`).
- Leather: edge wear on strong convexity only (`edge_from` 0.65). Lower thresholds lifted the whole
  jacket to mid-brown (F023).
- Stretch knits: grin-through whitening driven by measured stretch (`bh_stretch`) and convexity.
