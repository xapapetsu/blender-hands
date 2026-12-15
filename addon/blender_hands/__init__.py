bl_info = {
    "name": "Blender Hands (AI modeling bridge)",
    "author": "Claude",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > Hands",
    "description": "Lets an AI model like a person: look at views, point and select, extrude/inset/loop cut/bevel/sculpt",
    "category": "Interface",
}

import bpy

from . import server


class BH_OT_toggle(bpy.types.Operator):
    bl_idname = "blender_hands.toggle"
    bl_label = "Start / Stop Hands Server"

    def execute(self, context):
        props = context.window_manager
        if server._server_thread and server._server_thread.is_alive() and not server._stop.is_set():
            server.stop()
            props.bh_running = False
            self.report({"INFO"}, "Blender Hands stopped")
        else:
            server.start(port=props.bh_port)
            if not bpy.app.timers.is_registered(server.timer_tick):
                bpy.app.timers.register(server.timer_tick, persistent=True)
            props.bh_running = True
            self.report({"INFO"}, f"Blender Hands listening on {props.bh_port}")
        return {"FINISHED"}


class BH_PT_panel(bpy.types.Panel):
    bl_label = "Blender Hands"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Hands"

    def draw(self, context):
        wm = context.window_manager
        col = self.layout.column()
        col.prop(wm, "bh_port")
        col.operator("blender_hands.toggle", text="Stop" if wm.bh_running else "Start",
                     icon="PAUSE" if wm.bh_running else "PLAY")
        col.label(text="Running" if wm.bh_running else "Stopped")


def register():
    bpy.types.WindowManager.bh_port = bpy.props.IntProperty(name="Port", default=9876)
    bpy.types.WindowManager.bh_running = bpy.props.BoolProperty(default=False)
    bpy.utils.register_class(BH_OT_toggle)
    bpy.utils.register_class(BH_PT_panel)


def unregister():
    server.stop()
    if bpy.app.timers.is_registered(server.timer_tick):
        bpy.app.timers.unregister(server.timer_tick)
    bpy.utils.unregister_class(BH_PT_panel)
    bpy.utils.unregister_class(BH_OT_toggle)
    del bpy.types.WindowManager.bh_port
    del bpy.types.WindowManager.bh_running
