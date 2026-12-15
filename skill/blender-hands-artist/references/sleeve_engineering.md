# Sleeve engineering (round 7, Phase 7A)

Status labels: **[validated]** = reproduced on a fresh build across garments with metrics;
**[supported]** = measured on the tee bench only; **[hypothesis]** = not yet tested.

## 1. Tailoring background (what the pattern room knows)

- **Cap height vs. cap width trade-off.** For a given armhole, a tall, narrow cap makes a close, elegant
  sleeve with little arm lift. A low, wide cap is roomier and more mobile but less tailored
  (Minerva pattern notes; Sew Guide). Regulation set-in caps are the tallest and carry about 1.5–2 in of
  ease notch to notch (University of Kentucky extension, FCS2-807).
- **Low caps stand away from the arm at the hem** unless the armscye is dropped off the shoulder tip. As
  the cap gets shorter, the underarm line must get longer so the sleeve still fits the armhole
  (dressmaking sleeve-drafting principles).
- **The sleeve is drafted from the trued bodice armhole.** Front and back armhole curves are measured
  separately because they differ. Change the armhole and the sleeve has to be redrafted.
- **The back armhole is longer and straighter than the front,** because the arm reaches forward. A
  bodice that is too low under the arm is a classic cause of a bad sleeve (Threads #205).
- **Pitch:** more cloth in the back of the sleeve hangs it forward, more in the front hangs it back.
  Tailors mark where the arm hangs and rotate the cap to match (bespoke fitting practice). A straight
  one-piece sleeve on a forward-pitched forearm gives an upward diagonal fold from the elbow.
- **Function sets the pattern:** garments can be fitted to an arm held forward or raised, with the
  armhole low point centred in the armpit of the raised arm (US 4,473,908). For simulation this means
  the sleeve should be drafted for the pose it is simulated in.

## 2. Our simulation situation

- The avatar is simulated in **A-pose (arms about 45° down from horizontal)**. A hanging-arm cap
  (7–10 cm) has about 4 cm of fabric too much over the deltoid in this pose. That surplus stands up as
  a puff, and sewing tension turns it into angular ridges.
- **Blender cloth collision clearance** (cloth `distance_min` + collider `thickness_outer`, about
  4.5 mm in total) removes 2π × 4.5 mm ≈ 2.8 cm of usable circumference from every tube. Narrow tubes
  (sleeves, legs, cuffs) must add it to the pattern, or they simulate stretched.

## 3. Root causes found on the bench (in the order they were peeled off)

| id | finding | evidence | status |
|---|---|---|---|
| F009 | Sleeves were narrower than the arm. The upper-arm girth estimate (0.8 × 2π × median radius = 0.247 m) under-read the true hull girth (0.277 at the armpit). | Sleeve weft strain p50 1.37–1.44 (bodice 0.99); strain map shows the whole sleeve red. | validated |
| F010 | Tubes were *laid out* stretched: cylinder radius = p90 arm radius + 1.5 cm. Jersey never recovered from that start. | Long sleeve weft 1.3–1.56 along its whole length → 1.00 after laying out at the true pattern circumference | validated |
| F009b | With correct width, a too-small armhole gives a zero-height cap that stretches over the deltoid. | Upper-sleeve warp p50 2.1 at cap 0 | validated |
| F011 | In A-pose the deltoid needs about 5–6 cm of cap (the arm root sits 5–7 cm along the arm axis from the acromion). The 2.7 cm "action" cap from round 6 left the band under the cap stretched 1.7× (p90 5×) along the arm. | s7 cap-target sweep: upper warp 1.66 (2.7 cm) → 1.49 (3.6) → 1.12 (4.9) → 1.06 (6.2) | supported (tee) |
| trade-off | Taller cap = deeper armhole. That hikes the sleeve (hem 0.11 → 0.06 m along the arm), raises the crease share (14 → 24 %) and stretches the underarm junction (p95 2.1 → 4.1). Above ~6.5 cm the cap puffs and the hem curls. | s7 | supported |

**The round-6 conclusion ("lower the cap to stop puffing") was confounded.** The puff came from F009
and F010: stretched, undersized sleeves pulled on the cap seam. The sweep-1 numbers predate those
fixes and should not be reused.

## 4. Current production rules (`draft_top`)

1. **Sleeve width** = max true arm girth over the first 12 cm + sleeve ease (fit) + 2π × 4.5 mm solver
   clearance. The width comes from the body. A sleeve is never narrowed to fit a cap.
2. **Hem opening** = arm girth at the hem position + 0.6 × ease + clearance. Long sleeves close to
   wrist girth + clearance.
3. **The armhole depth is solved** (bisection) so the cap reaches `CAP_TARGET[fit]` × height/1.65:
   fitted 5.5, regular 5.0, relaxed 4.5, oversized 3.0 cm. The armhole follows the body, not a constant.
4. **Lay out at rest length:** tubes go at exactly the pattern circumference, and the cap edge is lofted
   onto the armhole loop.
5. Cap ease 0.95 for knits. Front armhole scooped 1.2 cm (sweep4: more scoop lengthens the armhole and
   raises the crease share).
## 5. Bench (reusable)

- `full_proj/r7/sweep.sh <tag> '<params>' [kind] [fit]` builds on `head_fit.blend`, then runs
  `sleeve_metrics.py` and `sleevecam.py`. A `_strain.png` output name produces the strain heat map.
- Metrics: cap stand-off p95, sleeve body stand-off, hem gap mean/max, hem ellipse ratio, hem tilt
  vs. arm axis, hem distance along the arm (spec check), strain p5/p95, **weft/warp p50**, shoulder
  crease (> 45° dihedral share, p99), fabric height above the acromion, armpit stand-off.
- Experiment overrides: `params.draft = {armhole_drop, sleeve_ease, cap_height, cap_ease,
  shoulder_drop}`.

## 6. Open questions / next experiments

- [hypothesis] A cap shaped asymmetrically (fuller back, scooped front) plus pitch alignment of the cap
  top to the arm's hang removes the remaining front-armhole fold.
- [hypothesis] Simulating in a lowered-arm pose (needs a rig) and drafting a taller cap gives a more
  natural standing silhouette. A-pose remains the authoring pose.
- Raglan and kimono/dolman blocks are not implemented yet.
