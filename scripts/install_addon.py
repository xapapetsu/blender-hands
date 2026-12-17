"""Install and enable the Blender Hands add-on in the user's Blender, and save preferences.

    blender -b --python scripts/install_addon.py   (run it without the app sandbox: from your own terminal)

Copies the token from the blender-hands MCP entry in ~/.claude.json (if there is one) into the
add-on's Token preference, so both sides agree.
"""
import json
import os

import addon_utils
import bpy

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
ZIP = os.path.join(ROOT, "blender_hands_addon.zip")
MODULE = "blender_hands"


def _token():
    try:
        d = json.load(open(os.path.expanduser("~/.claude.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for proj in d.get("projects", {}).values():
        srv = proj.get("mcpServers", {}).get("blender-hands")
        if srv:
            return srv.get("env", {}).get("BLENDER_HANDS_TOKEN")
    return d.get("mcpServers", {}).get("blender-hands", {}).get("env", {}).get("BLENDER_HANDS_TOKEN")


if bpy.app.factory_startup:
    # Saving preferences here would replace the user's own with Blender's defaults.
    raise SystemExit("[install_addon] run without --factory-startup: it would save factory "
                     "preferences over yours")
bpy.ops.preferences.addon_install(filepath=ZIP, overwrite=True)
addon_utils.modules_refresh()
bpy.ops.preferences.addon_enable(module=MODULE)
tok = _token()
if tok:
    bpy.context.preferences.addons[MODULE].preferences.token = tok
bpy.context.preferences.use_preferences_save = True
bpy.ops.wm.save_userpref()
mod = next(m for m in addon_utils.modules() if m.__name__ == MODULE)
print(f"[install_addon] installed {MODULE} from {mod.__file__}; "
      f"enabled={MODULE in bpy.context.preferences.addons}; token={'set' if tok else 'none'}")
