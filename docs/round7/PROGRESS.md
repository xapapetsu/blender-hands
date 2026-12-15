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

## Next
1. finish sweep4 -> choose scoop; re-check tee regular cap 0 (armhole drop 0.025 still small?)
2. regression tests for F008/F009 (tests/regression/*.py)
3. AUDIT.md ranked deficiency table
4. Then 7B textile library.
