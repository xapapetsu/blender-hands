"""Cut a character reference sheet into the named views the pipeline uses.
python3 crop_refs.py sheet.png sheet_config.json      (HEAD_WORK = output project folder)

Config: {"views": {"front": [x0,y0,x1,y1], "closeup": [...], "tq_left": [...], "tq_right": [...],
          "profile": [...], "profile_facing": "left", "ortho_front": [...], ...}}
Only front, closeup (or front alone), tq_left, tq_right and profile are required.
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
from PIL import Image  # noqa: E402

sheet, cfg = _env.ARGV[0], json.load(open(_env.ARGV[1]))
os.makedirs("ref", exist_ok=True)
im = Image.open(sheet).convert("RGB")
for name, box in cfg["views"].items():
    if isinstance(box, list):
        im.crop(tuple(box)).save(f"ref/{name}.png")
json.dump(cfg, open("work/sheet_config.json", "w"), indent=1)
print("cropped", [k for k, v in cfg["views"].items() if isinstance(v, list)])
