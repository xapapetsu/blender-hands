# Pose tests for garments (round 7, phase 7F)

Garments are drafted, sewn and settled in the neutral A-pose. A static A-pose hides most of what
makes clothing read as real: folds at the joints, fabric riding up with the arms, the seat
stretching in a crouch, a hem swinging over a stride. `pose_test` checks this.

## Commands

- `rig_body(body)` builds `BH_Rig` (17 bones: pelvis, spine, chest, neck, head, and per side
  upper_arm, forearm, hand, thigh, shin, foot). Joint positions come from `measure_body`
  landmarks and body slices. Skin weights are computed from the landmark parameterisation rather
  than bone heat, because the body mesh is not manifold:
  - arms: by arc parameter, with blends at the elbow and wrist, and a shoulder cap where torso
    vertices around the joint follow the upper arm by up to 60 %;
  - legs: by side and height;
  - torso: by height.
  The Armature modifier uses dual quaternions (preserve volume).
- `pose_test(body, pose, frames_in=30, settle=20)` runs the whole test:
  1. Rigs the body if needed and keys A-pose → target pose.
  2. Grounds the pelvis so the lowest foot point stays on the floor.
  3. Disables the covered-skin Mask, because it would cut holes in the collider and was computed
     for the rest pose.
  4. Sets up each pattern garment:
     - nearest-body-vertex weights, then Armature, then Cloth, at the top of the stack;
     - pinned at its support (waistband for bottoms, shoulders and neckline for tops and dresses);
     - colliding with the body and with every garment worn under it. Ranks are bottoms 0, tops 1,
       outerwear 2. Each garment's cloth uses a collision collection, and the inner garments get
       a Collision modifier placed after their cloth.
  5. Skinned-only followers, with no cloth: shells (leggings, bras, swim, socks), shoes (laces
     converted to meshes), eyes, and the shells' parts.
  6. Sewn-on parts (bands, buttons, rivets, zips, patches) follow the simulated cloth by
     Surface Deform.
  7. Steps the frames, then **freezes** the result by applying the Armature, Cloth and Surface
     Deform modifiers. Cached cloth does not follow later object transforms: the presentation
     turntable rotated the body but left every garment facing front.

Poses: `walk`, `arm_raise`, `reach`, `sit`, `crouch`, `a_pose`. Each is a few joint rotations in
body space; sagittal motions are signed by the facing direction (the bust's front vs the chest
joint).

## Rig audit (round 7, after the "bad rigging" review)

Run `docs/round7/bench/rig_audit.py` (joints, bones, signed motion directions) and
`pose_validate.py` (contact, penetration, balance, joint angles) before any garment pose test.
Garment physics is only judged on poses that pass both.

| finding | effect | fix |
|---|---|---|
| **Facing sign inverted**: `front_y_bust` from measure_body is a distance, not a signed position, so the rig took +y as front on a body facing -y (eyes at the front of the head, toes at -y) | every forward/back motion was mirrored: hips flexed backward, knees bent forward, elbows hyperextended, arm swings ran backward | `_facing`: toes forward of the ankles, cross-checked with the eye meshes |
| trunk bend used the limb-flexion sign | +bend leaned the trunk backward (a +angle about +X swings down-pointing bones forward but up-pointing bones backward) | bend uses `-front` |
| elbow hinged about the body's left-right axis | with the abducted A-pose arm the forearm swung in the wrong plane | hinge = upper-arm direction x front, signed so flexion brings the forearm forward |
| A-pose rest has the arms 53 % forward and ~50 deg of elbow bend | fixed-angle "arms down" left the arms reaching forward with bent elbows | `aim` motions: point a bone at a body-space direction, composed parent-first through each bone's world rotation |
| measure_body ran on the posed body | arm_raise crashed measure_body; landmark steps after posing were silently skewed | `_body_pts` disables the armature while measuring |
| body-only check renders rotated the mesh but not the rig | side/back views deformed in a rotated frame: looked like broken skinning | freeze (apply the armature) before any turntable render |
| toe joint 20 cm in front of the ankle and below the sole | foot bone wrong length | ball of the foot: 70 % ankle -> toe tip, at sole height |
| hip blend by height (12 cm on the pelvis) | upper thigh stayed behind in 85-95 deg flexion | weights measured along each leg bone, asymmetric hip blend (6 cm front, 13 cm back), soft L/R split at the crotch |
| one foot floats 10-13 mm in sit/crouch, the walk's front heel 12 mm | single pelvis offset grounds only the lowest foot (the body's legs are 1-2 cm asymmetric) | `_contact_solve`: per-leg thigh correction by a secant step on the measured foot height |
| seated garments hung into empty space | no seat | `_make_seat`: a stool under the posed thighs, rising from below the floor during the ramp |

Validated poses (`pose_validate.json`): all six PASS — both feet within 4 mm of the floor (walk:
front heel 0.5 mm, back toe 4 mm), no floor penetration, centre of mass inside the support (except
sit, where the seat carries it), sit thighs 0-1 deg from horizontal and shins ~10 deg from vertical,
crouch heels down with 15 deg trunk lean, arm raise 24 deg above horizontal, reach 3 deg.
Joint placement: every joint within 2-6 mm of its limb section centre (torso joints within 50 mm of
a 100 mm section); the 18-28 mm L/R differences are the body's own asymmetric stance.

## Requirement: no simulation failures (user direction)

Poses are NOT clamped to what a garment "would allow". Stiff garments (a fitted, zipped leather
jacket) must still simulate cleanly through the full pose: no crumpled or torn-looking cloth, no
inner layers showing through, no sleeves left behind. Real-world binding (the jacket riding up, the
sleeve pulling back from the wrist) is acceptable as visible behaviour only when the cloth itself
stays clean and believable. A garment that cannot follow the motion is a simulation failure to fix,
not a reason to limit the pose.

## Re-attribution of the earlier clothing "failures" (after the rig audit)

The first pose review graded 8 garment tests (1 promising, 3 partial/incomplete, 4 fail). Re-run on
the validated poses, the causes split as follows. "Skeletal" = the body was in an anatomically
wrong pose, so the garment was being judged on an impossible motion.

| test (first verdict) | skeletal cause | clothing-pipeline cause | after the fixes |
|---|---|---|---|
| tee+jeans walk (partial) | mirrored sagittal motions: the "step" was a backward kick with the front foot in the air; arms in the A-pose | tee hem caught on the jeans rivets/button (hardware collided, friction 5) | see final table |
| tee+jeans arm raise (fail: hem, clipping) | forearms kept the rest pose's 50 deg bend and pointed forward | hem snag on hardware; rest-pose layer culling | see final table |
| tee+jeans crouch (fail: waistband, stretching) | hips flexed BACKWARD and knees bent forward: an impossible pose, which explains the "unnatural stretching" | jeans re-simulated at bending 200 instead of the build's 6 (33x stiffer); then too few solver steps (fell through); then skinny stretch jeans could not stretch over a 118 deg knee | skin-tight bottoms are skinned |
| dress walk (promising) | the same backward kick, which the free-swinging skirt hid | none | see final table |
| dress sit (incomplete, no chair) | thighs flexed backward | no seat; then the seat was built 1.2 m below the floor | see final table |
| athletic crouch (fail: breakthrough, detached shoes) | backward hip flexion | followers skinned linearly vs the body's dual quaternion; shared L/R sole mesh; soles parented to the uppers; shoe uppers tagged as garments and skinned twice (sank 19 cm); skin mask holes at the shell edges | see final table |
| hoodie+joggers walk (partial) | backward kick | hood stands as a cowl (a build issue, present in the A-pose too) | see final table |
| jacket arm raise (fail) | forearm rest bend; elbow hinge axis | stiff leather over a shirt, 3 cloth layers: sleeves ride up and crumple | see final table |

### Final results on the validated poses (docs/round7/r7_pose_tests_validated.jpg)

| test | first verdict | now | remaining cause (all clothing-side) |
|---|---|---|---|
| tee+jeans walk | partial | PASS | (after the hem fix below) |
| tee+jeans arm raise | fail | PASS | tee rides up, hem stays clean over the waistband |
| tee+jeans crouch | fail | PASS | jeans cover knees and seat; tee drapes over the seat |
| dress walk | promising | PASS | - |
| dress sit | incomplete | PASS | (seat) dress lies over the lap and seat, hem falls over the knees |
| athletic crouch | fail | PASS | small heel tab sticks out of one shoe |
| hoodie+joggers walk | partial | PARTIAL | hood stands as a cowl with front flaps (also in the A-pose build) |
| jacket+shirt+jeans arm raise | fail | FAIL | stiff leather sleeves ride up and crumple; shirt sleeves show; 3 cloth layers |

Now 6 PASS, 1 PARTIAL (hoodie: the hood is a build defect), 1 FAIL (leather jacket).

**Tee hem fix (cloth-on-cloth layering in poses).** Three causes, each confirmed by a close-up and
the jeans-through-tee measurement (layercheck.py: 25 % of the covered jeans poked through -> clean):
1. The collision margins (3 + 3 mm) exceeded the as-built layer clearance (~2-3 mm). Frame 1 shoved
   the hem off the jeans into ridges. Margins are now 1.8 mm on the cloth and 1.5 mm + half the
   cloth thickness on the collider.
2. The inner garment collided AFTER its Solidify. The outer cloth saw both faces of the denim and was
   pushed inward through it. Colliders now sit on the mid-surface (before Solidify).
3. Rest-pose layer culling exposed holes as the hem moved. Culling now leaves 6 cm around the outer
   garment's open edges (`edge_keep`), and outer layers are pre-lifted 4.2 mm off the layers under
   them before the pose sim.

Lesson: validate the skeleton (rig_audit.py, pose_validate.py) BEFORE judging garment physics.
Every one of the 8 first-pass tests had a skeletal component.

## Lessons (each from a failed run)

| Symptom | Cause | Fix |
|---|---|---|
| thighs flexed backward | facing sign from a toe/ankle slice was wrong | facing from the bust front vs the chest joint |
| deltoid left behind as a flap on arm raise | shoulder torso verts weighted only to the chest | shoulder cap weights + dual quaternion |
| body ripped into islands in the render | covered-skin Mask from the rest pose | disable the Mask for posed renders |
| garments did not rotate with the turntable | cloth cache ignores the object transform | apply the modifiers at the final frame (freeze) |
| shoe laces floating at the rest position | laces are curves (no armature) | convert to meshes, skin them |
| raised tee passed through the jeans waistband | cloth only collided with the body | ranked collision collections |
| athletic crouch > 13 min | 30k-vertex shells simulated as cloth | shells are skinned, not simulated |
| crouch floating in the air, feet toe-up | no root motion; ankle sign | ground the pelvis; ankle +20° keeps the foot flat |
| skin through leggings/bra in a crouch | followers skinned linearly, body dual-quaternion | DQ on every follower Armature |
| one shoe's soles left behind | L/R soles share one mesh: weights overwrote each other | make single-user mesh data before weighting |
| shirt band visible under a raised jacket | rest-pose LayerCull hid the shirt there | remove LayerCull before posing, re-cull on the posed geometry (inner ranks only) |
| sports bra showed skin after removing the mask | shells sit on the skin and rely on the mask | re-mask only the skin under shells and shoes, on the frozen pose |
| leather jacket sleeve left behind, arm poking out | stiff sleeve only carried by collision; 30-frame ramp | soft goal 0.18 along the arms (sleeves follow the armature loosely) |

## Limits

- No chair or floor collider: in a sit, the dress drapes over the lap and hangs. A seat collider is
  the next step.
- One rotation per joint, composed in each bone's rest frame. Combined arm moves (abduct plus
  swing) are approximate.
- Simple skinning: deep flexion (crouch above about 90°) collapses the groin and seat a little.
  Corrective shapes are not built.
- Folds come from one 50-frame motion. Real garments carry more movement history, which gives more
  folds.
