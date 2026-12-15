# Forensic audit (round 7, baseline = round-6 outfits)

Measured with `garment_audit` (`full_proj/r7/audit_<outfit>.json`), strain/directional strain
scripts and diagnostic renders. **C** = confirmed root cause (measured + A/B), **H** = hypothesis.

## Ranked by impact on realism

| # | deficiency | where | measurement | root cause | status |
|---|---|---|---|---|---|
| 1 | Inflated / angular shoulders, caps puffing, sleeves riding up | every set-in top | sleeve weft p50 1.37–1.56; upper warp p50 1.7 (p90 5×); crease share 12–16 % | C: F009 undersized sleeves, F010 stretched layout, F011 cap too low for A-pose deltoid | fixed and verified on tee and long sleeve; regression tests |
| 2 | Slit holes along seams, rims self-intersecting | skirt (12), trousers/shorts/jeans (1–5), longsleeve neck | openings with n ≤ 4; self-intersecting pairs 131 | C: F008 unconstrained Delaunay | fixed (triangle CDT); regression test |
| 3 | Stretch garments sit *inside* the skin ("painted on") | sports bra 15 % of vertices inside, swimsuit 9.6 % | signed distance < −1 mm | H: fitted shell built on the smoothed bust/crotch proxy; the skin is masked, so the shell reads as paint | 7D |
| 4 | Socks broken | socks strain p95 9.0, 7660 self-intersections, 2 islands | grain UV / shell construction | H: grain UV seam across the heel/toe; Solidify on a closed toe | 7D |
| 5 | Collar standing off the neck | tee neck opening stand-off max 30 mm, longsleeve 35 mm | boundary-loop stand-off | H: neckline width nw = neck/6 + 1.2 cm too wide for knits; rib band not stretched onto the neckline (no negative ease) | next |
| 6 | Hood lumps / standing collar | hoodie hood panels top-15 % stand-off 78 mm | per-panel stand-off | H: cone placement and stiff fleece; hood neck edge length | next |
| 7 | Wide trousers pooling and twisting on shoes | hem stand-off 38–84 mm | opening stats | H: "full" length for wide cut; shoes collide late | 7B/7F |
| 8 | Inconsistent thickness | pocket patch 4.4 mm (2× fleece), bands 1.4–2.4 mm, shells 1.2–2.4 mm | Solidify values | C: patch and band thickness use their own rules, not the fabric table | 7B library |
| 9 | Self-intersections in loose tops | tee 1364, oversized 2839, hoodie 4980 pairs (evaluated thick mesh) | BVH overlap | H: Solidify on tight folds (fold radius < thickness) plus collar band overlap | investigate with the fold hierarchy (7B) |
| 10 | Plastic / glossy stretch fabrics | swimsuit and leggings sheen | visual | H: spandex/swim shader roughness 0.58–0.62 + sheen | 7C/7D |
| 11 | Textile differentiation | all | visual | H: shader differences are mostly colour and weave scale; mechanics drive drape only partly | 7B/7C |
| 12 | Fabric colours render lighter than specified | all | visual | H: sheen and heather lift albedo; no colour management of the dye value | 7C |
| 13 | Arm axis asymmetric L/R (axis y 0.21 vs 0.07) | body measure | arm frame print | H: arm landmark detection | watch: affects sleeve lofting symmetry |

## Additional checks to add
Self-intersection split by cause (fold vs solidify vs layer), floating details (parts > 5 mm off
the parent surface), seam correspondence (sewn pairs > 2 cm apart at weld), spec deviation
(sleeve and hem end vs spec), and pose tests (requires a rig, 7F).
