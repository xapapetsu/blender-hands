"""Download the MakeHuman (CC0 1.0) body targets and pack them for the `character` tool.

Writes into likeness/assets/:
  base.obj                 the hm08 base mesh (also fetched by fetch_assets.py)
  makehuman_targets.npz    every target as  <name>/i (int32 vertex ids) + <name>/d (float32 deltas, metres, Blender Z-up)
  makehuman_modifiers.json MakeHuman's slider definitions (modeling + measurement)
  makehuman_source.json    the commit the files came from, and their licence

The raw .target files are cached in likeness/assets/makehuman/ so a re-run only fetches what is missing.
Run:  python likeness/pipeline/fetch_body.py
"""
import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

REPO = "makehumancommunity/makehuman"
A = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))
RAW = os.path.join(A, "makehuman")
HDR = {"User-Agent": "blender-hands-fetch"}
# Folders of data/targets/ the character tool uses. Baby macro targets are skipped (adult characters only;
# ages from 11 up still blend child and young targets, so child stays).
FOLDERS = ("macrodetails", "measure", "breast", "buttocks", "cheek", "chin", "ears", "expression", "eyebrows",
           "eyes", "forehead", "head", "hip", "mouth", "neck", "nose", "pelvis", "stomach", "torso", "armslegs")


def _get(url):
    req = urllib.request.Request(url, headers=HDR)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def main():
    os.makedirs(RAW, exist_ok=True)
    sha = json.loads(_get(f"https://api.github.com/repos/{REPO}/commits/master"))["sha"]
    tree = json.loads(_get(f"https://api.github.com/repos/{REPO}/git/trees/{sha}?recursive=1"))
    if tree.get("truncated"):
        sys.exit("GitHub returned a truncated file list; try again later")
    prefix = "makehuman/data/targets/"
    want = [t["path"] for t in tree["tree"] if t["type"] == "blob" and t["path"].startswith(prefix)
            and t["path"].endswith(".target") and t["path"][len(prefix):].split("/")[0] in FOLDERS
            and "-baby" not in t["path"]]
    raw_url = f"https://raw.githubusercontent.com/{REPO}/{sha}/"

    def fetch(path):
        dst = os.path.join(RAW, path[len(prefix):])
        if not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            data = _get(raw_url + path)
            with open(dst + ".part", "wb") as fh:
                fh.write(data)
            os.replace(dst + ".part", dst)
        return path

    print(f"{len(want)} targets at {REPO}@{sha[:10]}")
    with ThreadPoolExecutor(12) as ex:
        for n, _ in enumerate(ex.map(fetch, want), 1):
            if n % 100 == 0:
                print(f"  {n}/{len(want)}")
    for name, src in (("base.obj", "makehuman/data/3dobjs/base.obj"),):
        dst = os.path.join(A, name)
        if not os.path.exists(dst):
            with open(dst, "wb") as fh:
                fh.write(_get(raw_url + src))
    mods = {}
    for kind in ("modeling", "measurement"):
        mods[kind] = json.loads(_get(raw_url + f"makehuman/data/modifiers/{kind}_modifiers.json"))
    with open(os.path.join(A, "makehuman_modifiers.json"), "w") as fh:
        json.dump(mods, fh)

    arrays = {}
    for path in want:
        name = path[len(prefix):-len(".target")]
        ids, ds = [], []
        with open(os.path.join(RAW, path[len(prefix):])) as fh:
            for line in fh:
                p = line.split()
                if len(p) == 4 and not line.startswith("#"):
                    ids.append(int(p[0]))
                    ds.append((float(p[1]), float(p[2]), float(p[3])))
        d = np.asarray(ds, np.float64).reshape(-1, 3) * 0.1          # decimetres -> metres
        arrays[name + "/i"] = np.asarray(ids, np.int32)
        arrays[name + "/d"] = np.stack([d[:, 0], -d[:, 2], d[:, 1]], 1).astype(np.float32)  # Y-up -> Z-up
    out = os.path.join(A, "makehuman_targets.npz")
    np.savez_compressed(out, **arrays)
    with open(os.path.join(A, "makehuman_source.json"), "w") as fh:
        json.dump({"repo": REPO, "commit": sha, "license": "CC0 1.0 (MakeHuman assets)",
                   "targets": len(want)}, fh, indent=1)
    print(f"packed {len(want)} targets into {out} ({os.path.getsize(out) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
