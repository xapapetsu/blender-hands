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
from bpy.app.handlers import persistent

from . import server


def _prefs(context):
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


class BH_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    token: bpy.props.StringProperty(
        name="Token",
        description="Shared secret the MCP server must send (its BLENDER_HANDS_TOKEN). "
                    "Empty: use this Blender's BLENDER_HANDS_TOKEN environment variable, or no check",
        subtype="PASSWORD",
        default="",
    )

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "token")
        col.label(text="Set the same value as BLENDER_HANDS_TOKEN in the MCP server's environment.")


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
            prefs = _prefs(context)
            server.start(port=props.bh_port, token=(prefs.token if prefs else "") or None)
            if not bpy.app.timers.is_registered(server.timer_tick):
                bpy.app.timers.register(server.timer_tick, persistent=True)
            props.bh_running = True
            self.report({"INFO"}, f"Blender Hands listening on {props.bh_port}"
                        + (" (token required)" if server._token else " (no token set)"))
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
        if wm.bh_running:
            col.label(text="Token required" if server._token else "No token (any local app can connect)",
                      icon="LOCKED" if server._token else "UNLOCKED")


@persistent
def _on_load(_):
    """A file was opened or reset: undo steps and checkpoints point at freed meshes, and the
    panel's Running flag was reset although the server thread kept running."""
    from . import ops
    ops.forget_history()
    wm = bpy.context.window_manager
    if wm is not None:
        wm.bh_running = bool(server._server_thread and server._server_thread.is_alive()
                             and not server._stop.is_set())


def register():
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)
    bpy.types.WindowManager.bh_port = bpy.props.IntProperty(name="Port", default=9876)
    bpy.types.WindowManager.bh_running = bpy.props.BoolProperty(default=False)
    bpy.utils.register_class(BH_Preferences)
    bpy.utils.register_class(BH_OT_toggle)
    bpy.utils.register_class(BH_PT_panel)


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    server.stop()
    if bpy.app.timers.is_registered(server.timer_tick):
        bpy.app.timers.unregister(server.timer_tick)
    bpy.utils.unregister_class(BH_PT_panel)
    bpy.utils.unregister_class(BH_OT_toggle)
    bpy.utils.unregister_class(BH_Preferences)
    del bpy.types.WindowManager.bh_port
    del bpy.types.WindowManager.bh_running
