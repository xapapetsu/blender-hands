"""Side-by-side: render vs reference for each view. python3 compare.py work/r1 work/cmp1.png"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402,F401  (sets paths, chdir to HEAD_WORK)

import sys
from PIL import Image, ImageDraw
pre, out = _env.ARGV[0], _env.ARGV[1]
pairs = [("front", "ref/front.png"), ("tq_right", "ref/tq_right.png"), ("profile", "ref/profile.png")]
H = 520
tiles = []
for v, r in pairs:
    try:
        a = Image.open(f"{pre}_{v}.png").convert("RGB")
    except FileNotFoundError:
        continue
    b = Image.open(r).convert("RGB")
    a = a.resize((int(a.width * H / a.height), H)); b = b.resize((int(b.width * H / b.height), H))
    t = Image.new("RGB", (a.width + b.width + 6, H + 22), (20, 20, 22))
    t.paste(a, (0, 22)); t.paste(b, (a.width + 6, 22))
    d = ImageDraw.Draw(t); d.text((4, 4), f"{v}: model", fill=(230, 230, 230)); d.text((a.width + 10, 4), "reference", fill=(230, 230, 230))
    tiles.append(t)
Wd = sum(t.width for t in tiles) + 8 * (len(tiles) - 1)
s = Image.new("RGB", (Wd, H + 22), (20, 20, 22)); x = 0
for t in tiles:
    s.paste(t, (x, 0)); x += t.width + 8
s.save(out); print(out)


# ---- objective hair/head shape score: silhouette IoU above the jaw line
import json as _json
import numpy as _np


def _fg(img):
    """Outline = everything not connected to the border through background-coloured pixels."""
    import cv2
    a = _np.asarray(img.convert("RGB")).astype(int)
    bg = _np.median(_np.concatenate([a[:6, :6].reshape(-1, 3), a[:6, -6:].reshape(-1, 3)]), 0)
    fg = (_np.abs(a - bg).sum(2) > 24).astype(_np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, _np.ones((5, 5), _np.uint8))
    n, lab = cv2.connectedComponents(1 - fg)
    border = set(_np.unique(_np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]]).tolist())
    bgm = _np.isin(lab, list(border)) & (fg == 0)
    return ~bgm


scores = {}
for v, r in pairs:
    try:
        a = Image.open(f"{pre}_{v}.png")
    except FileNotFoundError:
        continue
    b = Image.open(r)
    a = a.resize(b.size)
    fa, fb = _fg(a), _fg(b)
    cut = int(b.size[1] * 0.62)         # above the shoulders / choker
    fa, fb = fa[:cut], fb[:cut]
    scores[v] = round(float((fa & fb).sum() / max((fa | fb).sum(), 1)), 3)
print("silhouette IoU (head+hair, above jaw):", scores)
_json.dump(scores, open("work/silhouette_scores.json", "w"))
