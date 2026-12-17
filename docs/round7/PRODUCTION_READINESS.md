# Round 7: production readiness

These notes describe the state at the end of round 7 (2026-12-16). They are written to be judged
against, not as a sales sheet.
- Evidence: `docs/round7/final/*_first_vs_refined.jpg` (same studio, same body), the pose sheet
  `docs/round7/final/r7_final_poses.jpg`, and the regression suite (9/9 PASS).
- Every failure referenced below is in `knowledge/failure_db.json`.

## Reading the first-pass vs refined sheets honestly
At full-body distance most refined outfits look close to their first pass: silhouettes and fit
were largely settled before this benchmark set was made. Round 7's gains are where those sheets
cannot show them:
- in poses: the sleeve carry and the rig audit;
- in close-ups: shaders, denim wear and manufacturing details;
- in the hood and the collar points.

The close-up sheets are listed below.

## Per outfit

Ratings: A = usable in a production render as is; B = usable with the noted caveat in shot;
C = not production ready.

| # | outfit | A-pose | poses | notes |
|---|---|---|---|---|
| 1 | tee + jeans | A | walk, arm raise, crouch: clean | denim wear and whiskers (F030); tee hem layering fixed (session 10) |
| 2 | oversized tee + denim shorts | B | not pose-tested | whiskers on the shorts read slightly strong at full-body scale |
| 3 | sweatshirt + A-line skirt | B | not pose-tested | sweatshirt shoulders slightly boxy; skirt clean |
| 4 | hoodie + joggers | C | walk: hood tilts to one side, shoulder peaks (F027), a tucked cord pokes through the pocket (cords are parts, not colliders) | hood folds down symmetrically (F026); joggers have eyelets and drawcords tucked under the hoodie. Hood neckline is not yet right (no CF V, too low and flat): parked until it is rebuilt against the user's reference photos (knowledge/hoodie_reference.md). Shoulder peaks in walk (F027) |
| 5 | leggings + sports bra + socks | B | crouch: clean | little change this round; heel tab of the runner sticks out in the crouch |
| 6 | one-piece swimsuit | B | not pose-tested | little change this round |
| 7 | tailored shirt + wool trousers | B | not pose-tested | buttonholes, label, pressed crease. The shirt collar still stands a little off the neck (F025), and one collar point lifts ~2 cm in profile (F031) |
| 8 | leather jacket + shirt + jeans | B | arm raise clean (after F032); walk: shoulder peaks (F027) | arm raise simulates cleanly (F028/F029); satin-matte leather (7C). Shoulder peaks in walk (F027); jeans hems bunch on the boots |
| 9 | summer dress | A | walk clean; sit: seat bunching | sit: some bunching at the seat (it predates this round's posing changes, verified pixel-identical) |

## Per capability
| capability | state | evidence |
|---|---|---|
| pattern drafting and sewing (7A) | production for tees, jeans, trousers, shorts, skirt, dress, shirt, jacket; hood and shirt collar need work | regression 9/9 |
| textile mechanics (7B) | calibrated library (virtual Cusick); stiff textiles ~3x slower | textile_calibration.json |
| shaders (7C) | swatch rig over the whole library; no pixel-grid noise, no cloudy tone, synthetics/satin/leather de-plasticised, real-world pitch table | r7_shaders_before_after.jpg, r7_leather_jacket_shader.jpg, r7_denim_wear.jpg |
| stretch garments (7D) | fitted shells usable; little visual change this round | b5, b6 sheets |
| manufacturing details (7E) | buttonholes, bartacks, neck labels, eyelets and drawcords, zip, rivets, belt loops. Missing: hood drawcords, jeans back patch | r7_finishing.jpg |
| posing and validation (7F) | 17-bone landmark rig, audited; pose re-sim with sleeve carry; layer-check metric; regression suite | posing.md, r7_final_poses.jpg |

## Found and fixed in the final pass
- **F032:** a sewn-on part whose Surface Deform bind failed (concave target polygons) floated in
  poses; the shirt cuff was left at the hip. Garments are now triangulated while binding,
  unbound parts are reported, and drawcords are converted to meshes so they follow.
- Joggers' drawcords hung over the hoodie: cords are now tucked under any top built over them.

## Open issues, highest impact first
1. **F027 (arms-down shoulder peaks):** every top shows them in the walk. The cause is narrowed to
   the arm-down motion (the A-pose re-sim control is clean); four fixes were ruled out. Next: build
   or pre-settle tops with the arms nearer the body.
2. **Hoodie neckline:** rebuild against the reference photos. The hood should stand around the neck
   to ear height, with the face edges overlapping in a V at the throat and hood drawcords.
3. **F025 / F031 shirt collar:** the stand sits off the neck, and one point lifts in profile.
4. **Jeans hem on boots:** puddling looks messy at the ankle (n8).
5. **Performance:** a full outfit with a stiff textile takes 20-35 min to build on 2 cores; renders
   of the athletic outfit can run out of memory at default settings (use height <= 450).

## How a fresh session should use this
- Read `skill/blender-hands-artist/SKILL.md`, then `references/garment_engineering.md`,
  `textile_shaders.md`, `posing.md` and `hoodie_reference.md`.
- Search `failure_db.json` before debugging.
- Before committing:
  - run `tests/regression/run_regression.py`;
  - run `fabric_swatches` after any shader change;
  - run `pose_test` on a saved copy for anything that moves.
