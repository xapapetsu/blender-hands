"""Import the CC0 MakeHuman base mesh (hm08) as a head-and-shoulders bust in Blender.
Units: MakeHuman decimeters, Y-up, face +Z  ->  Blender meters, Z-up, face -Y.
"""
import numpy as np


def parse_obj(path):
    vs, vts, faces, groups = [], [], [], []
    g = None
    with open(path) as fh:
        for line in fh:
            if line.startswith("v "):
                vs.append([float(x) for x in line.split()[1:4]])
            elif line.startswith("vt "):
                vts.append([float(x) for x in line.split()[1:3]])
            elif line.startswith("g "):
                g = line.split(None, 1)[1].strip()
            elif line.startswith("f "):
                vi, ti = [], []
                for tok in line.split()[1:]:
                    parts = tok.split("/")
                    vi.append(int(parts[0]) - 1)
                    ti.append(int(parts[1]) - 1 if len(parts) > 1 and parts[1] else -1)
                faces.append((vi, ti))
                groups.append(g)
    v = np.array(vs) * 0.1
    v = np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1)
    return v, np.array(vts), faces, groups


def bust(path, below_top=0.34):
    v, vt, faces, groups = parse_obj(path)
    body = [f for f, g in zip(faces, groups) if g == "body"]
    top = max(v[i, 2] for f in body for i in f[0])
    cut = top - below_top
    keep = [f for f in body if min(v[i, 2] for i in f[0]) > cut]
    eyes = {}
    for side in ("l", "r"):
        ids = sorted({i for f, g in zip(faces, groups) if g == f"helper-{side}-eye" for i in f[0]})
        pts = v[ids]
        c = pts.mean(0)
        eyes[side] = {"center": c, "radius": float(np.linalg.norm(pts - c, axis=1).mean())}
    return v, vt, keep, eyes
