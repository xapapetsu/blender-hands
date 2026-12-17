"""Shape the CC0 MakeHuman hm08 base body from its targets (pure numpy, no bpy).

Macro values follow MakeHuman's own weighting (apps/human.py): gender 0 = female, 1 = male; age 0..1 with
0.1875 = 11 y, 0.5 = 25 y, 1 = 90 y; muscle, weight, height, proportions, breast size and firmness 0..1 with
0.5 neutral; african / asian / caucasian blend to 1. Detail sliders are MakeHuman's modelling and measurement
modifiers, -1..1 (or 0..1 for one-sided ones such as head-oval).

Assets come from likeness/pipeline/fetch_body.py.
"""
import json
import os
from collections import defaultdict

import numpy as np

from .basemesh import parse_obj

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
MACRO_DEFAULTS = {"gender": 0.0, "age": 0.5, "muscle": 0.5, "weight": 0.5, "height": 0.5, "proportions": 0.5,
                  "breast_size": 0.5, "breast_firmness": 0.5, "african": 1 / 3, "asian": 1 / 3, "caucasian": 1 / 3}
RACES = ("african", "asian", "caucasian")
_cache = {}


def _need(path):
    if not os.path.exists(path):
        raise FileNotFoundError(f"{os.path.basename(path)} is missing; run `python likeness/pipeline/fetch_body.py` "
                                "in the blender-hands repo first")
    return path


def base():
    """(verts Nx3 metres Z-up, uvs, faces [(vids, tids)], groups) of the full hm08 mesh, helpers included."""
    if "base" not in _cache:
        _cache["base"] = parse_obj(_need(os.path.join(ASSETS, "base.obj")))
    return _cache["base"]


def targets():
    if "targets" not in _cache:
        _cache["targets"] = np.load(_need(os.path.join(ASSETS, "makehuman_targets.npz")))
        _cache["names"] = {k[:-2] for k in _cache["targets"].files}
    return _cache["targets"]


def has(name):
    targets()
    return name in _cache["names"]


def target(name):
    t = targets()
    return t[name + "/i"], t[name + "/d"]


def group_faces(group):
    _, _, faces, groups = base()
    return [f for f, g in zip(faces, groups) if g == group]


def group_verts(group):
    return np.array(sorted({i for vi, _ in group_faces(group) for i in vi}), np.int64)


# ---------------------------------------------------------------- macro weighting (MakeHuman A8 system)

def _tri(x):
    """MakeHuman's (min, average, max) split of a 0..1 value."""
    mx, mn = max(0.0, x * 2 - 1), max(0.0, 1 - x * 2)
    return mn, 1 - (mx + mn), mx


def _tri_avg_max(x):
    """Same split as _tri, but the average weight follows the larger side (height, cup, firmness, proportions)."""
    mx, mn = max(0.0, x * 2 - 1), max(0.0, 1 - x * 2)
    return mn, (1 - mx) if mx > mn else (1 - mn), mx


def normalize_macro(m):
    out = dict(MACRO_DEFAULTS)
    given = {k: float(v) for k, v in (m or {}).items() if v is not None}
    unknown = set(given) - set(MACRO_DEFAULTS)
    if unknown:
        raise KeyError(f"unknown body values {sorted(unknown)}; use {sorted(MACRO_DEFAULTS)}")
    out.update({k: min(1.0, max(0.0, v)) for k, v in given.items()})
    set_r = [r for r in RACES if r in given]
    if set_r:  # the races the caller gave keep their value; the others share what is left
        rest = [r for r in RACES if r not in given]
        left = max(0.0, 1.0 - sum(out[r] for r in set_r))
        for r in rest:
            out[r] = left / len(rest)
        tot = sum(out[r] for r in RACES) or 1.0
        for r in RACES:
            out[r] /= tot
    return out


def macro_weights(m):
    """{target name: weight} for the macro targets, exactly as MakeHuman mixes them."""
    m = normalize_macro(m)
    g = {"female": 1 - m["gender"], "male": m["gender"]}
    a = m["age"]
    if a < 0.5:
        young = max(0.0, (a - 0.1875) * 3.2)
        ages = {"baby": max(0.0, 1 - a * 5.333), "child": max(0.0, min(1.0, 5.333 * a) - young), "young": young,
                "old": 0.0}
    else:
        old = max(0.0, a * 2 - 1)
        ages = {"baby": 0.0, "child": 0.0, "young": 1 - old, "old": old}
    mu = dict(zip(("minmuscle", "averagemuscle", "maxmuscle"), _tri(m["muscle"])))
    we = dict(zip(("minweight", "averageweight", "maxweight"), _tri(m["weight"])))
    he = dict(zip(("minheight", "averageheight", "maxheight"), _tri_avg_max(m["height"])))
    pr = dict(zip(("uncommonproportions", "regularproportions", "idealproportions"), _tri_avg_max(m["proportions"])))
    cu = dict(zip(("mincup", "averagecup", "maxcup"), _tri_avg_max(m["breast_size"])))
    fi = dict(zip(("minfirmness", "averagefirmness", "maxfirmness"), _tri_avg_max(m["breast_firmness"])))
    w = defaultdict(float)
    for gk, gv in g.items():
        for ak, av in ages.items():
            ga = gv * av
            if ga <= 1e-6:
                continue
            for r in RACES:
                w[f"macrodetails/{r}-{gk}-{ak}"] += ga * m[r]
            for mk, mv in mu.items():
                for wk, wv in we.items():
                    base_w = ga * mv * wv
                    if base_w <= 1e-6:
                        continue
                    combo = f"{gk}-{ak}-{mk}-{wk}"
                    w[f"macrodetails/universal-{combo}"] += base_w
                    for hk in ("minheight", "maxheight"):
                        w[f"macrodetails/height/{combo}-{hk}"] += base_w * he[hk]
                    for pk in ("uncommonproportions", "idealproportions"):
                        w[f"macrodetails/proportions/{combo}-{pk}"] += base_w * pr[pk]
                    for ck, cv in cu.items():
                        for fk, fv in fi.items():
                            if ck == "averagecup" and fk == "averagefirmness":
                                continue
                            w[f"breast/{combo}-{ck}-{fk}"] += base_w * cv * fv
    missing = [k for k, v in w.items() if v > 1e-4 and not has(k)]
    if missing:  # baby targets are not downloaded; everything an adult needs is
        raise ValueError(f"no target for {missing[:3]}... (ages under 11 aren't supported)")
    return {k: v for k, v in w.items() if v > 1e-6 and has(k)}


# ---------------------------------------------------------------- detail sliders

def sliders():
    """{slider name: {"group", "neg", "pos"}} from MakeHuman's modelling and measurement modifiers."""
    if "sliders" in _cache:
        return _cache["sliders"]
    with open(_need(os.path.join(ASSETS, "makehuman_modifiers.json"))) as fh:
        mods = json.load(fh)
    out = {}
    for kind in ("modeling", "measurement"):
        for grp in mods[kind]:
            gname = grp["group"]
            for md in grp["modifiers"]:
                if "target" not in md:
                    continue  # macro variables are handled by macro_weights
                t = md["target"]
                if "min" in md:
                    name = f"{t}-{md['min']}|{md['max']}"
                    neg, pos = f"{gname}/{t}-{md['min']}", f"{gname}/{t}-{md['max']}"
                else:
                    name, neg, pos = t, None, f"{gname}/{t}"
                if (neg is None or has(neg)) and has(pos):
                    out[name] = {"group": gname, "neg": neg, "pos": pos}
    _cache["sliders"] = out
    return out


def find_slider(name):
    s = sliders()
    if name in s:
        return name
    key = name.split("/")[-1].lower().replace(" ", "-").replace("_", "-")
    if key in s:
        return key
    for test in (lambda k: k.startswith(key),
                 lambda k: all(t in k.replace("|", "-").split("-") for t in key.split("-")),
                 lambda k: key in k):
        hits = [k for k in s if test(k)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            break
    raise KeyError(f"no body slider {name!r}" + (f"; did you mean one of {hits[:8]}?" if hits else
                                                  "; character(action='sliders') lists them"))


def slider_weights(values):
    w = defaultdict(float)
    s = sliders()
    for name, v in (values or {}).items():
        d = s[find_slider(name)]
        v = float(v)
        if d["neg"] is None:
            v = min(1.0, max(0.0, v))
            w[d["pos"]] += v
        else:
            v = min(1.0, max(-1.0, v))
            w[d["pos" if v > 0 else "neg"]] += abs(v)
    return {k: v for k, v in w.items() if v > 1e-6}


def offsets(weights, n=None):
    n = n or len(base()[0])
    out = np.zeros((n, 3), np.float64)
    for name, wt in weights.items():
        i, d = target(name)
        np.add.at(out, i, d.astype(np.float64) * wt)
    return out


def shaped(macro, slider_values=None, height_m=None):
    """Full vertex positions (helpers included) with feet on the ground (z = 0) and the body centred on x/y = 0.
    Returns (verts, info) where info has the body's height and the uniform scale used for height_m."""
    v0 = base()[0]
    P = v0 + offsets(macro_weights(macro)) + offsets(slider_weights(slider_values))
    body = group_verts("body")
    lo = P[body].min(0)
    hi = P[body].max(0)
    ground = P[group_verts("joint-ground")].mean(0)  # MakeHuman's root joint, between the feet
    P = P - np.array([ground[0], ground[1], lo[2]])
    h = float(hi[2] - lo[2])
    scale = 1.0
    if height_m:
        scale = float(height_m) / h
        P = P * scale
    return P, {"height_m": round(h * scale, 4), "scale": round(scale, 4)}


# ---------------------------------------------------------------- topology helpers

def body_mesh():
    """(vertex ids into the full mesh, faces as local ids, per-corner uvs) of the body group."""
    if "body_mesh" in _cache:
        return _cache["body_mesh"]
    _, vt, faces, groups = base()
    ids = group_verts("body")
    remap = {int(g): k for k, g in enumerate(ids)}
    F, UV = [], []
    for (vi, ti), g in zip(faces, groups):
        if g == "body":
            F.append([remap[i] for i in vi])
            UV.append([tuple(vt[t]) if t >= 0 else (0.0, 0.0) for t in ti])
    _cache["body_mesh"] = (ids, F, UV)
    return _cache["body_mesh"]


def helper_mesh(group):
    """(vertex ids into the full mesh, faces as local ids, per-corner uvs) of a helper group."""
    _, vt, faces, groups = base()
    ids = group_verts(group)
    remap = {int(g): k for k, g in enumerate(ids)}
    F, UV = [], []
    for (vi, ti), g in zip(faces, groups):
        if g == group:
            F.append([remap[i] for i in vi])
            UV.append([tuple(vt[t]) if t >= 0 else (0.0, 0.0) for t in ti])
    return ids, F, UV


def boundary_loops(F):
    """Closed boundary loops (lists of local vertex ids) of a quad/poly face list."""
    cnt = defaultdict(int)
    for f in F:
        for k in range(len(f)):
            cnt[tuple(sorted((f[k], f[(k + 1) % len(f)])))] += 1
    nxt = defaultdict(list)
    for (a, b), c in cnt.items():
        if c == 1:
            nxt[a].append(b)
            nxt[b].append(a)
    seen, loops = set(), []
    for s in list(nxt):
        if s in seen:
            continue
        loop, prev, cur = [s], None, s
        seen.add(s)
        while True:
            cand = [x for x in nxt[cur] if x != prev and x not in seen]
            if not cand:
                break
            prev, cur = cur, cand[0]
            seen.add(cur)
            loop.append(cur)
        loops.append(loop)
    return loops
