import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _env  # noqa: E402,F401  (sets paths, chdir to HEAD_WORK)
import bpy, numpy as np, sys
bpy.ops.wm.open_mainfile(filepath=_env.ARGV[0])
me = bpy.data.objects["Head"].data
me.calc_loop_triangles()
v = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", v)
t = np.empty(len(me.loop_triangles) * 3, dtype=np.int64); me.loop_triangles.foreach_get("vertices", t)
np.save("work/mesh_v.npy", v.reshape(-1, 3)); np.save("work/mesh_t.npy", t.reshape(-1, 3))
print(len(v)//3, len(t)//3)
