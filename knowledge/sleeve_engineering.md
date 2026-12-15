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

## 3. Root causes found on the bench

| id | finding | evidence | status |
|---|---|---|---|
| F009 | Sleeves were narrower than the arm. The upper-arm girth estimate (0.8 × 2π × median radius = 0.247 m) under-read the true cross-section girth (0.277 at the armpit, 0.266 at 3 cm). | Directional strain: sleeve weft p50 1.37–1.44 and warp 1.14–1.18, against bodice ~0.99. Strain heat map: whole sleeve red. | root cause confirmed; fix verified on tee |
| F009b | With correct sleeve width, a too-small armhole gives a zero-height cap. The cap fabric then stretches over the deltoid (cap red, rest of sleeve white). | sweep2: cap height 0 at armhole drop 0–1.5 cm | confirmed |
| F004 | Cap puff and shoulder crease grow with armhole depth and cap height. | sweep1: cap p95 stand-off 15 → 23 mm and crease share > 45°: 9.4 → 16 % as depth and cap rise | supported |
| — | Low cap + deep armhole moves the sleeve hem *up* the arm (sleeve hiked by the underarm). | sweep1: hem distance along the arm 0.12 → 0.08 m | supported |

## 4. Current production rules (`draft_top`)

1. **Sleeve width** = max true arm girth over the first 12 cm + sleeve ease (fit) + 2π × 4.5 mm.
   The width comes from the body, and the cap height follows. A sleeve is never narrowed below this to
   fit a cap.
2. **Hem opening** = arm girth at the hem position + 0.6 × ease + clearance. Long sleeves close to
   wrist girth + clearance.
3. **Armhole depth** is set per fit so the cap that results is about 2–4 cm (scaled) in A-pose:
   fitted +3.2 cm, regular +2.5 cm, relaxed +6 cm, oversized +10 cm below the measured armpit
   (+ shoulder drop).
4. **Cap ease** is 0.95 for knits (head eased in) and 0.98 for fitted.
5. **Front armhole is scooped 1.2 cm deeper** than the back (cross-front narrower than cross-back).
6. **Lofted placement:** the cap edge starts on the armhole loop by arclength, and the sleeve body blends
   into the arm cylinder.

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
