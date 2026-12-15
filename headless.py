"""Run Blender Hands without a UI:

    blender -b --factory-startup --python headless.py -- --port 9876 [--file scene.blend]

(or, with the `bpy` pip module:  python headless.py --port 9876)
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "addon"))

import bpy  # noqa: E402

from blender_hands import server  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=9876)
ap.add_argument("--file", default=None)
ap.add_argument("--keep-default-scene", action="store_true")
args = ap.parse_args(argv)

if args.file:
    bpy.ops.wm.open_mainfile(filepath=args.file)
elif not args.keep_default_scene:
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)

server.start(port=args.port)
try:
    while True:
        if server.process_jobs() == 0:
            time.sleep(0.01)
except KeyboardInterrupt:
    server.stop()
