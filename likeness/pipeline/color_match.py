"""Match render exposure + skin tint to the reference: render the front (no hair, few samples),
sample cheek / forehead / chin patches at the same landmarks in both images, solve gains.
Writes work/look_params.json, read by lookdev.py. Iterates."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

PATCH_IDS = [50, 280, 151, 199, 117, 346]     # cheeks, forehead, chin, upper cheeks
lm = json.load(open("work/landmarks_2d.json"))["front"]["px"]
ref = np.asarray(Image.open("ref/front.png").convert("RGB")).astype(np.float64)


def lin(c):
    c = c / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def patch_mean(img, scale):
    vals = []
    for i in PATCH_IDS:
        x, y = np.array(lm[i]) * scale
        r = int(3 * scale)
        vals.append(img[int(y) - r:int(y) + r + 1, int(x) - r:int(x) + r + 1].reshape(-1, 3).mean(0))
    return lin(np.mean(vals, 0))


params = {"exposure": 1.0, "tint": [1.0, 1.0, 1.0]}
if os.path.exists("work/look_params.json"):
    params = json.load(open("work/look_params.json"))
target = patch_mean(ref, 1.0)
for it in range(int(_env.ARGV[0]) if _env.ARGV else 3):
    json.dump(params, open("work/look_params.json", "w"))
    env = dict(os.environ, HAIR_GUIDES="0", VIEWS="front")
    subprocess.run([_sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lookdev.py"),
                    "work/head_uv.blend", "work/cm", "8"], env=env, capture_output=True)
    ren = np.asarray(Image.open("work/cm_front.png").convert("RGB")).astype(np.float64)
    got = patch_mean(ren, ren.shape[1] / ref.shape[1])
    lum_t, lum_g = target @ [0.2126, 0.7152, 0.0722], got @ [0.2126, 0.7152, 0.0722]
    params["exposure"] *= float(np.clip(lum_t / lum_g, 0.5, 2.0))
    chroma = (target / lum_t) / (got / lum_g)
    params["tint"] = [float(np.clip(a * b, 0.6, 1.6)) for a, b in zip(params["tint"], chroma)]
    err = float(np.abs(lin_to := (got - target)).mean() / target.mean() * 100)
    print(f"color match {it}: render {np.round(got, 3)} vs ref {np.round(target, 3)}  error {err:.1f}%  -> {params}")
json.dump(params, open("work/look_params.json", "w"), indent=1)
