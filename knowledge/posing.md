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
