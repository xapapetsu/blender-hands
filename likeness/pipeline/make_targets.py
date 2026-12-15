"""Final measured targets = detector landmarks with midline depth corrected from the profile photo."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402,F401  (sets paths, chdir to HEAD_WORK)

import json
import numpy as np
from likeness import profile as PR

face = np.load("work/face3d_cal.npy")
sil = PR.trace("ref/profile.png")
d, info = PR.midline_depths(face, sil)
corr = {}
# the profile outline is ambiguous where the surface is nearly horizontal: under the nose
# (columella / subnasale) and between the lips. Those depths stay with the detector.
SKIP = {19, 94, 2, 13, 14, 15}
for i, y in d.items():
    if i in SKIP:
        continue
    cap = 0.004 if i in (13, 14, 15, 12, 11) else 0.006
    corr[i] = float(np.clip(y - face[i, 1], -cap, cap))
mids = sorted(corr, key=lambda i: face[i, 2])
zs = np.array([face[i, 2] for i in mids])
cs = np.array([corr[i] for i in mids])
out = face.copy()
for j in range(len(face)):
    if j in corr:
        out[j, 1] += corr[j]
        continue
    w = max(0.0, 1 - abs(face[j, 0]) / 0.025) ** 1.5
    if w > 0 and zs.min() - 0.005 < face[j, 2] < zs.max() + 0.005:
        out[j, 1] += w * np.interp(face[j, 2], zs, cs)
np.save("work/face3d_final.npy", out)
json.dump({"profile_fit": {k: float(v) for k, v in info.items()}, "corrections_mm": {str(k): round(v * 1000, 2) for k, v in corr.items()}},
          open("work/targets_log.json", "w"), indent=1)
print("saved targets; profile pitch", round(info["pitch_deg"], 2), "deg")
