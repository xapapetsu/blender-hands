"""Build a textured, groomed head from a character reference sheet.

    python likeness/run_head.py --sheet sheet.png --config sheet_config.json --project ./my_head
           [--from STAGE] [--samples 48] [--hair-guides 700] [--hair-children 36] [--fit-rounds 4]

Needs (one Python 3.11+/3.13 environment):  pip install bpy mediapipe opencv-python scipy pillow numpy
then once:  python likeness/pipeline/fetch_assets.py

Stages: crop, measure, targets, fit, bake, texture, lookdev, compare.
Outputs (project/work/): head_lookdev.blend, renders r_*.png, comparison.png, score + logs.
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.join(HERE, "pipeline")
STAGES = ["crop", "measure", "targets", "fit", "bake", "texture", "eyes", "color", "lookdev", "compare"]

ap = argparse.ArgumentParser()
ap.add_argument("--sheet", required=True)
ap.add_argument("--config", required=True)
ap.add_argument("--project", required=True)
ap.add_argument("--from", dest="start", default="crop", choices=STAGES)
ap.add_argument("--samples", type=int, default=48)
ap.add_argument("--hair-guides", type=int, default=700)
ap.add_argument("--hair-children", type=int, default=36)
ap.add_argument("--fit-rounds", type=int, default=4)
ap.add_argument("--views", default="front,tq_right,profile,eyes")
a = ap.parse_args()

proj = os.path.abspath(a.project)
os.makedirs(proj, exist_ok=True)
env = dict(os.environ, HEAD_WORK=proj, FIT_ITER=str(a.fit_rounds), HAIR_GUIDES=str(a.hair_guides),
           HAIR_CHILDREN=str(a.hair_children), VIEWS=a.views)
py = sys.executable


def run(script, *args):
    t = time.time()
    cmd = [py, os.path.join(PIPE, script), *args]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    keep = [l for l in (r.stdout + r.stderr).splitlines()
            if l and not any(x in l for x in ("EGL", "W0000", "I0000", "Saved:", "Read blend", "Vulkan", "CUEW", "Fra:"))]
    print(f"== {script} ({time.time() - t:.0f}s)")
    print("\n".join("   " + l for l in keep[-12:]))
    if r.returncode != 0:
        sys.exit(f"stage {script} failed")


steps = {
    "crop": lambda: run("crop_refs.py", os.path.abspath(a.sheet), os.path.abspath(a.config)),
    "measure": lambda: run("measure.py"),
    "targets": lambda: run("make_targets.py"),
    "fit": lambda: run("fit_head.py"),
    "bake": lambda: (run("bake_maps.py", "2048"), run("export_mesh.py", "work/head_uv.blend")),
    "texture": lambda: run("make_texture.py"),
    "eyes": lambda: run("eyes.py"),
    "color": lambda: run("color_match.py", "3"),
    "lookdev": lambda: run("lookdev.py", "work/head_uv.blend", "work/r", str(a.samples)),
    "compare": lambda: run("compare.py", "work/r", "work/comparison.png"),
}
for s in STAGES[STAGES.index(a.start):]:
    steps[s]()
log = os.path.join(proj, "work", "fit_log.json")
if os.path.exists(log):
    print("likeness score:", json.load(open(log))[-1])
print("done ->", os.path.join(proj, "work"))
