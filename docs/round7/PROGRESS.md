# Round 7 progress (resumable)

Brief: `docs/round7/BRIEF.md` (user's 14-section brief). Phases 7A sleeves 25 %, 7B mechanics 20 %,
7C shaders 20 %, 7D stretch 15 %, 7E finishing 10 %, 7F validation/production 10 %.
Rule: the product is the *skill*; a one-off render is not evidence. Every fix must hold in a fresh build.

## Environment facts
- Blender 5.3.1 as pip `bpy`, 2 CPU, ~7 GB RAM (OOM kills > ~6 GB). Build and render in separate processes.
- Test body: `full_proj/work/head_fit.blend` (no hair, fast). Benchmark body: `work/char_base.blend` (hair).
- Scripts: `full_proj/ptest.py`, `vq.py` (sheet), `vc.py` (close-up band), `qc.py` (garment_quality), `batch.sh`.
- Round-6 outfit builder: `tests/round6/run_p6.sh` (final2.py + render_sheet.py).

## Status log
| date | milestone | result | commit |
|---|---|---|---|
| 12-15 | round 6 pattern engine | tee/jeans/shorts/skirt/hoodie sewn; 6 outfits | b4548d3 |
| 12-15 | F022 push layering | leather jacket over shirt builds, seams closed | (this commit) |

## Current step
(see bottom of file; update before every long job)

## Session 1 (12-15) — Phase 7A start
- Forensic audit tool `garment_audit` (penetration, self-intersection of evaluated mesh, inverted
  faces, islands, openings w/ stand-off, per-panel stand-off, part thickness). Baseline JSONs:
  `full_proj/r7/audit_<outfit>.json`.
- Audit findings (ranked, see AUDIT.md): F008 seam slit holes (fixed), F009 undersized sleeves
  (fixed on bench), stretch garments inside skin (sports bra 15 %, swimsuit 9.6 % verts inside body),
  socks strain p95 9.0 + 7660 self-intersections, collar stand-off up to 30-35 mm, hood lumps.
- Sleeve bench (`r7/sweep.sh`, `sleeve_metrics.py`, `sleevecam.py` incl. strain heat map).
- sweep1 (armhole depth x cap height), sweep2 (true-girth sleeves x armhole depth), sweep3 (new
  defaults across tee/longsleeve/sweatshirt/oversized/hoodie), sweep4 (front scoop, running).
- Dependency: `pip install triangle` (constrained Delaunay) — falls back to scipy if missing.

## Session 1 result (7A checkpoint, commit after 96d5a75)
- Defaults now: true-girth sleeve width, rest-length tube layout, armhole solved for CAP_TARGET
  (fitted 5.5 / regular 5.0 / relaxed 4.5 / oversized 3.0 cm x s). Regression suite 4/4 PASS.
- sweep8 (all tops, final defaults): sleeve weft p50 1.00 everywhere; long-sleeve hem gap 1.2 mm.
- Evidence sheet: full_proj/deliver/r7_sleeves_before_after.jpg

## Next (in order)
1. Remaining sleeve defects: soft front-shoulder fold on the regular tee (side view); upper-sleeve
   warp 1.3 on tee/longsleeve; hoodie hood lumps + neck gap. Try asymmetric cap (fuller back),
   pitch-aligned cap top, cap ease per fabric; then raglan + kimono blocks.
2. Collar stand-off (audit #5): rib band with negative ease (85-90 % of neckline).
3. 7B textile library: 20 materials (sim + shader presets), same-pattern shirt in silk/cotton/denim/
   leather clay test.
4. 7D stretch garments (audit #3, #4), 7E finishing, 7C shaders, rig + pose tests, 9 outfits.

## Session 2 (12-15)
- 7A: sewn rib collar + neck-base neckline (F013), pitched cap (F012, low impact), cap targets 5.6 cm.
- 7B: textiles.py — 23 textiles, virtual Cusick drape calibration (textile_calibration.json),
  garments use library mechanics; stiff-textile sewing ramps; per-seam gap report in weld.
- Solver limits found: bend>=200 tunnels (E002); low mass breaks tight garments (F016); garment cap
  E=80 -> denim and leather now look alike in garments (limitation, see fabric_mechanics.md §0).
- 7D first attempt: pattern-sewn compression leggings rejected (F015) -> stretch stays on shell path.
- Regression: tee, longsleeve, skirt, jeans PASS with library mechanics.

## Next
1. 7B: separate denim vs leather in garments within the stable range: use compression stiffness
   (buckling resistance) and shear as the differentiators instead of bending; per-region thickness.
2. Add loose-woven regression cases (shorts relaxed, wide trousers) with library mechanics.
3. 7D on the shell path: flatlock panel seams, bound edges, strain-from-girth shading, joint wrinkles.
4. 7C shaders, 7E finishing (button-up shirt, zipper, buttons), rig + pose tests, 9 outfits.

## Session 3 (12-15)
- F017: the stiffness ceiling was a timestep limit -> solver quality scales with bending; real
  mass kept up to bend 1000. Denim vs leather now separate in clay. Stiff garments ~3x slower.
- Regression suite now 6 cases incl. shorts_relaxed, trousers_wide: all PASS.
- F020: compression/swim knit shader (matte knit, wales, stretch whitening). Activewear re-shaded.
- 7E: woven button-up shirt (kind="shirt"): stand + fan-shaped leaf collar with interfacing
  bend group (F018), CF placket patch, 4-hole buttons placed on the simulated surface, back yoke
  (felled), barrel cuffs, curved shirt-tail hem; neck mask fix (F019).
- Open on the shirt: collar bulky/ruffled at the points; body tents forward from the bust (stiff
  poplin + ease) -> investigate front dart/bust ease distribution and chest ease 0.11.

## Next
1. Shirt body silhouette (tenting), collar points; buttonholes; then leather jacket (zip, lining,
   2-piece sleeve) and summer dress (bias/flare, straps).
2. 7D shell-path geometry: bound edges, joint compression wrinkles; two-piece swimsuit.
3. 7C: macro renders + lighting environments for every textile; texture-scale consistency check.
4. Rig + pose tests; regenerate 6 benchmark outfits + 3 new ones; production pathway checks.

## Session 4 (12-15)
- Shirt: waist suppression fixed the tenting (F021); collar annular-sector leaf + interfacing.
- Leather jacket over the shirt (kind="jacket"): failed 3 ways before working (F022). Fix =
  "push" layering for outer/stiff garments: sew on the bare body against a thickened collider,
  press worn layers under it (CL._conform_under, twice), lift with a stiffness-scaled feather,
  cull covered inner faces (LayerCull mask). jacket9: seams closed, 350 s build.
  Repro: `TMO=1500 SRC=work/pt_shirt_sec.blend ./batch.sh jacket9 '{"kind":"jacket","fit":"fitted",
  "params":{"h":0.014,"max_quality":28}}' -0.7 0.0` (in /home/claude/full_proj).
- Open on the jacket: leather reads as smooth/glossy vinyl with pillowy volume (roughness is
  node-driven: default_value edits had no effect -> fix in fabrics "leather" graph); stand collar
  tall and flared; one small shirt patch at a forearm; colour param appears ignored (renders mid brown).
- `vc.py`, `r7/audit.py` now open .blend files with scripts off.

- Summer dress first pass (kind="dress", viscose crepe, 75 s): seams closed (mean 0.26 mm) but
  it reads as a stiff tank-shaped A-line: straps ~4 cm wide, not 1.2 cm; skirt is a lantern, not
  flowing. Refinement 1 (flare 0.6, waist_shaping 0.95): back waist defined, hem fuller but bell-
  shaped and curling inward. Diagnosis: flare is added only at the side seams, so the extra
  width bunches at the sides; a flowing skirt needs flare spread around the hem (circle/gored
  panels or slash-and-spread at CF/CB) so it falls in vertical godets. Strap: check how the
  neckline and armhole cut meet the strap_w shoulder in _draft_top.

## Session 5 (12-15)
- Dress refined: straps now start the neckline at the strap's inner edge (true 1.2 cm straps);
  flared hem squared to the side seam (rise = side-seam excess) -> clean A-line, no inward curl.
  Defaults flare 0.6, waist_shaping 0.95. Finer mesh (h 0.009) or flare 0.8 curl the hem into a
  balloon (open: hem field at fine resolution). 79 s build.
- Jacket: no shirt visible through it in any view (bands are sheets; pokes never kept); leather
  shader toned down (F023).

- Tailored trousers (wool_suiting, straight): first pass read as sweatpants (soft tube, puddled
  hem). Added: length "break" (default for non-denim trousers), pressed crease = stiff bending strip
  on the grain line before the sim (bend_group "crease" x15) + post-drape ridge + shader line
  (feature "crease", attribute bh_crease_mask). Creases now mostly straight.
- Outfit 7 (shirt over trousers) builds in 130 s, layered, seams closed.
- Colours are LINEAR: navy suiting = (0.02, 0.025, 0.05); white shirt 0.85 blows out -> use ~0.7.
- Open: trouser outer-hip bulge (front view, both builds); shirt collar reads as a funnel stand at
  full-body scale (needs pointed leaf + lower stand); leather has no crease lines.

## Session 6 (12-15)
- F024 trouser hip bulge fixed (outseam thigh taper). F025 collar: curved stand stops the cowl;
  points still rounded.
- Outfit 8 chain: /tmp/o8.sh (jeans straight -> shirt -> jacket), outputs work/pt_o8_*.

## Session 7 (12-16)
- Regression suite 8 cases (added dress_midi, trousers_tailored): 8/8 PASS.
- 7D: shell tops in spandex/swim get self-fabric neck binding + cuff bindings (not a rib collar).
  New kinds swim_top / swim_shorts (sporty full-coverage two-piece, no denim hardware). Builds in
  under 20 s. Bench script: /tmp/shell7d.py (copy in r7 if needed).
- E003: shader compression wrinkles rejected (opt-in only).

## Session 8 (12-16) — benchmark regeneration
- Lighting sheet (studio/overcast/sunset) for the 5 new round-7 outfits: materials hold up; leather
  reads best in overcast, glossy under the studio key.
- Drop-shoulder fix: past the acromion the shoulder line follows the arm (drop_slope 0.75) - the
  oversized tee's shoulder "horns" are gone (bench b2 -> b2r).
- Crease limited to tailoring wovens (fleece sweatpants had none to get).
- Benchmark (r7/bench, scripts + timings in docs/round7/bench/): all 9 outfits build with seams
  closed, fixed studio 700 px / 20 spp, clay mannequin body.

| outfit | build | notes |
|---|---|---|
| b1 grey tee + fitted jeans | 447 s | tee boxy/stiff vs round 6 drape-path tee |
| b2 oversized tee + shorts | 528 s | horns fixed; still boxy; dark smudge on chest |
| b3 sweatshirt + skirt | 495 s | rib collar reads as a mock-neck; skirt good |
| b4 hoodie + sweatpants | 702 s | hood front edges lie as flaps on the shoulders; no ankle cuffs |
| b5 athletic (shell) | 86 s | unchanged from round 6 |
| b6 swimsuit (shell) | 25 s | unchanged |
| n7 shirt + trousers | 533 s | creases, break; collar points rounded |
| n8 jacket + shirt + jeans | 1221 s | push layering; leather glossy in studio |
| n9 summer dress | 88 s | clean A-line, thin straps; hem curls at fine mesh |

- HONEST FINDING: pattern-built knit tees (b1, b2) read stiffer and boxier than the round-6
  drape-path tees, although every measured metric improved (sleeve weft 1.0, seams closed, collar
  stand-off). Likely the library jersey bending/compression and the straight hem clearance.
  Top priority next.
- Round-6 sheets used the full character (skin, hair); round-7 sheets use the clay mannequin
  (hair on full sheets risks OOM). Same studio, different body shading.
- Concurrent renders share /tmp/blender_hands/*.png and OOM: never render two sheets at once.

## Session 9 (12-16, unattended overnight)
- E004: tee "stiffness" is not bending (bend 73 / 15 / 3 look the same). A tube hanging from the
  bust does not buckle in a static A-pose; folds come from motion. Kept the calibration.
- 7F pose tests: posing.py (rig_body, pose_rig, pose_test; MCP tools rig_body, pose_test).
  Landmark rig + region weights (dual quaternion), grounding, ranked layered cloth re-sim, shells
  skinned, sewn-on parts by Surface Deform, freeze, re-cull inner layers + re-mask skin under
  shells on the posed geometry. knowledge/posing.md has the failure table (8 failures, each fixed).
  Scripts: r7/posetest.py, r7/rigtest.py. Results r7/bench/pose*_*.png.
- Joggers: fleece/terry trousers default to a narrowed leg + rib ankle cuffs (crop length).
- Sweatshirt: lower crew (7.5 cm), narrower and tighter rib (1.8 cm at 0.84).

- Pose results (docs/round7/r7_pose_tests.jpg): tee+jeans walk / arm raise / crouch, dress walk /
  sit, athletic crouch, hoodie+joggers walk work; jacket+shirt+jeans arm raise is PARTIAL (sleeves
  now follow the arm with the soft goal, but the leather crumples into messy creases and the zip
  disorders). Pose run 3-8 min per outfit (jacket outfit ~10 min).
- Finishing (docs/round7/r7_finishing_fixes.jpg): hoodie bend 40 (hood folds down the back;
  front edges still lie as small flaps), joggers end at the ankle with rib cuffs, sweatshirt crew
  lower and narrower (reads right in clay; on the white full-body studio sheet over a skirt it
  still stands a little high).
- Regression: 8/8 PASS after all changes.
- present_views temp files are per process now (concurrent renders corrupted sheets).

## Production readiness (end of session 9)
| area | status |
|---|---|
| sewn tops/bottoms/dress/shirt/jacket in A-pose | ready: seams close, layering resolved, regression-guarded |
| stretch shells (athletic, swim) | ready for static and skinned poses |
| poses | usable for walk/arm raise/crouch/sit on 1-2 layer outfits; 3-layer stiff outfits partial |
| realtime export | garment_export (LOD + glb) unchanged; posed frozen meshes export the same way |
| known visual gaps | leather creasing, collar points, hood front flaps, no chair collider for sit, white garments blow out in studio |

## Next
1. Pose: chair/seat collider for sit; slower ramp (60 frames) or substeps for stiff 3-layer outfits.
2. Collar points; leather crease geometry; hood front edge.
3. Close-up (macro) renders per textile; final first-pass vs refined sheet for all 9.
2. Leather look (grain-driven roughness, crease lines), jacket collar height.
3. 7D shell-path; 7C macro + lighting; rig/pose; benchmark regeneration.

## Session 10 (12-16) — skeletal audit before garment physics
- Rig audit found the facing sign inverted (every sagittal motion mirrored), a wrong trunk-bend
  sign, a body-axis elbow hinge, A-pose-relative arm motions, posed-body measuring, a misplaced toe
  joint, height-band hip weights. All fixed; motion directions verified numerically
  (bench/rig_audit3.json), contact/balance/angles validated for 6 poses (bench/pose_validate.json, 6/6).
- Body-only check renders were themselves misleading (turntable rotates the mesh, not the rig).
- Pose-test pipeline bugs found while re-running: build mechanics not reused (jeans posed 33x
  stiffer), seat built 1.2 m low, shoes double-skinned, parented soles, shell-edge holes, hardware
  snagging hems. Skin-tight pattern garments and shoes now follow the body rigidly/skinned.
- Re-attribution and final results: knowledge/posing.md. 3 PASS, 4 PARTIAL, 1 FAIL (jacket).

## Session 11 — item 2, hood (F026 fixed, F027 opened)
- Root cause (measured): the hood-down cone put the crown tip at 0.78*pi instead of the centre
  back, so the two halves' crown seams started ~10 cm apart and sewing dragged one half across the
  back (hood_P x -0.10..+0.15) while the other stood up as a shoulder flap. Fix in
  `arrange_hood`: phi normalised by the crown's x at each height, steeper back slope, longer drop.
  Halves now x[-0.024, 0.160] / x[-0.182, -0.020]. Rejected: hood up + backward lean (stays up).
- Verified: A-pose studio views (b4h3) and walk (pose16): symmetric pouch on the upper back, no
  front flaps. New regression case `hoodie_relaxed` with check F026_hood_halves_own_side: PASS (0.025 m).
- Still to do on the hoodie: the front reads as a crew neck; the hood's face edges should meet
  at the CF as a shallow V (drawstring/eyelets go there in 7E).
- F027 (open): in walk the shoulders look squared. Measured: the garment sits only 1.4-2.3 cm off
  the skin, so this comes from the posed body's flat-topped shoulders, not the cloth. Sleeve-goal
  ramp, shoulder bending relief and a shoulder-cap weight change all had no visible effect and
  were reverted (the validated rig stays as it is).
- Sheet: docs/round7/r7_hood_fix.jpg. Next: item 3, leather jacket in poses.
- 2026-12-16: user parked the hoodie. They will supply reference photos of real hoodies; inspect
  those before any further hood/neckline work (V neckline, drawstring, F027 shoulders).
- 2026-12-16 13:31: user sent 5 hoodie reference photos. Observations are in
  knowledge/hoodie_reference.md (photos not committed). Main corrections for the next hoodie
  attempt: the hood stands around the neck to ear height, its face edges overlap in a V at the CF
  throat, add drawcords/eyelets, and the shoulders slope smoothly.

## Session 12 — item 3, leather jacket in poses
- Arm raise FIXED. F028: a constant 0.18 sleeve goal let the arm tunnel out of the stiff sleeve. Now
  carry-then-release, sleeved garments only: goal 0.7 while the pose is keyed in, pin_stiffness
  keyed down to 0.26 over the settle (same final holding force). F029: sharp armhole fins and
  lining specks. Bending drops to 35 % at the sides around the shoulder joints (tops with
  bend > 60). Rejected: a posed outer-layer lift (it opened a slit at the yoke line) and relief
  across the chest (it made a yoke crease).
- Verified with the final code: jacket arm raise (pose27), athletic crouch, dress sit (identical to
  the pre-change code), tee+jeans arm raise and crouch. layercheck jacket/shirt 0.66 %, at the
  collar by design.
- OPEN F027: arms-down poses (walk) give pointed shoulder peaks on the hoodie and the jacket. The
  A-pose re-sim control is clean, so the cause is the arm-down motion. Ruled out: sleeve-goal ramp,
  shoulder bending relief, soft goal over the shoulder point, garment weight change above the
  pivot. Next idea: build or pre-settle tops with the arms nearer the body.
- Sheet: docs/round7/r7_jacket_poses.jpg

## Session 13 — item 4 (7C shaders), in progress
- New tool `fabric_swatches` (textile_macro.py, MCP tool): every textile on one folded 24 cm
  swatch (full-body scale / medium / grazing / 4 cm macro with ruler).
- Fixed from the library review:
  - grid-block heather/slub replaced by jittered Voronoi lens flecks;
  - cloudy dye overlay cut 8 % -> 3 %;
  - nylon/polyester gloss lowered (rough 0.6);
  - satin anisotropic 0.85 with dye-tinted specular;
  - leather satin-matte (rough 0.6, coat 0.03, duller pores, spec tint);
  - crepe crinkle;
  - regular shoe mesh holes;
  - real-world pitch audit: jersey 0.8, denim 1.3, linen 0.6, poplin 0.3, canvas 0.9 mm.
- Rules and pitch table: knowledge/textile_shaders.md. Sheets: r7_swatches_before.jpg / _after.jpg.
- Next: verify on the rebuilt jacket outfit (r7/bench/n8c), close-ups under studio/overcast/sunset.
- Verified on a rebuilt outfit (r7/bench/n8c): the leather jacket reads satin-matte in studio and
  natural under overcast and sunset (r7_leather_jacket_shader.jpg); jeans/shirt unchanged in
  character. Compact textile sheet: r7_shaders_before_after.jpg.
- Not shader issues, left for later: lumpy chest surface on the jacket (drape), zip teeth read as a
  bright zigzag (hardware material, 7E).
- Denim wear (F030): placed thigh/knee/seat fade plus per-pixel fanned whiskers. Sheet:
  r7_denim_wear.jpg. Rule: marks finer than ~3 edge lengths go in the shader.

## Session 14 — item 5 (7E finishing)
- finishing.py: buttonholes (shirt), bartacks (jeans), woven neck labels (tops, shirt), eyelets +
  drawcords (joggers). Collar points fixed (F031): no more curled flap, symmetric; one point
  still lifts ~2 cm in profile.
- Bug found and fixed: a shirt built without a colour crashed in the buttonhole code.
- Regression: tee_regular, hoodie_relaxed, jeans, trousers_tailored PASS.
- Not done: hood drawcords (hoodie parked), jeans back leather patch.
- Sheet: docs/round7/r7_finishing.jpg. Next: item 6 final pass.

## Session 15 — item 6 final pass
- Rebuilt all 9 outfits (r7/final). Regression 9/9 PASS (incl. hoodie_relaxed).
- First-pass vs refined sheets: docs/round7/final/*_first_vs_refined.jpg. Honest reading: little
  silhouette change at full-body scale; the gains are in poses, close-ups, shaders and details.
- Pose suite on the final files: docs/round7/final/r7_final_poses.jpg.
- Found and fixed:
  - F032: unbound parts floated (shirt cuff) -> triangulated bind target, unbound parts reported;
  - drawcords were curves and did not follow -> converted to meshes;
  - joggers' drawcords hung over the hoodie -> tuck_cords_under.
- Buttonholes verified at macro on the final n7 shirt (slot visible below each button).
- Production-readiness notes: docs/round7/PRODUCTION_READINESS.md.
