"""Measure iris size/colour from the close-up and unwrap each iris into a texture."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402
import json  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from likeness import iris  # noqa: E402

lm = json.load(open("work/landmarks_2d.json"))
view = "closeup" if "closeup" in lm else "front"
img = np.asarray(Image.open(f"ref/{view}.png").convert("RGB"))
out = {}
for s in ("r", "l"):
    disk, r_m = iris.extract(img, lm[view]["px"], s)
    Image.fromarray(disk).save(f"work/iris_{s}.png")
    rgb = disk[..., :3][disk[..., 3] > 200].reshape(-1, 3).astype(float)
    lum = rgb.mean(1)
    ring = rgb[(lum > 20)]
    out[s] = {"iris_radius_mm": r_m * 1000,
              "iris_dark": np.percentile(ring, 20, axis=0).tolist(),
              "iris_mid": np.median(ring, 0).tolist(),
              "iris_light": np.percentile(ring, 85, axis=0).tolist()}
json.dump(out, open("work/eye_measure.json", "w"), indent=1)
print({k: round(v["iris_radius_mm"], 2) for k, v in out.items()}, "mm iris radius")
