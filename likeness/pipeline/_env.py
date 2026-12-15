"""Shared setup for pipeline scripts (works under `python3` with the bpy module or
`blender -b --python script.py -- args`).

HEAD_WORK = project folder containing ref/ (cropped references) and work/ (outputs).
"""
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
WORK = os.path.abspath(os.environ.get("HEAD_WORK", os.getcwd()))
ASSETS = os.path.join(REPO, "likeness", "assets")
for p in (REPO, os.path.join(REPO, "addon")):
    if p not in sys.path:
        sys.path.insert(0, p)
os.makedirs(os.path.join(WORK, "work"), exist_ok=True)
os.chdir(WORK)
ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
