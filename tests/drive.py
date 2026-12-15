"""Call MCP tools directly (no MCP client needed) and save any images. Used for testing.

    python tests/drive.py out_prefix tool '{"json":"kwargs"}' [tool '{...}' ...]
    python tests/drive.py out_prefix @steps.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "mcp_server"))
import blender_hands_mcp as m  # noqa: E402

prefix = sys.argv[1]
args = sys.argv[2:]
if args and args[0].startswith("@"):  # @steps.json = [["tool", {kwargs}], ...]
    steps = json.load(open(args[0][1:]))
    args = [x for name, kw in steps for x in (name, json.dumps(kw))]
for k in range(0, len(args), 2):
    name, kw = args[k], json.loads(args[k + 1])
    out = getattr(m, name)(**kw)
    items = out if isinstance(out, list) else [out]
    for j, it in enumerate(items):
        if isinstance(it, str):
            print(f"--- {name}:", it[:1500])
        else:
            path = f"{prefix}_{k // 2}_{name}.png"
            with open(path, "wb") as fh:
                fh.write(it.data)
            print(f"--- {name}: image -> {path}")
