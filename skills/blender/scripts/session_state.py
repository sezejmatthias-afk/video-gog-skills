"""Read-only identity check for execution via MCP. Do not use a background process to infer an interactive state."""
import bpy
import json


def summary():
    c, data=bpy.context,bpy.data
    wm=c.window_manager
    active=c.view_layer.objects.active
    return {'mode':'background' if bpy.app.background else 'interactive',
            'version':bpy.app.version_string, 'file':data.filepath or None,
            'dirty':bool(data.is_dirty), 'scene':c.scene.name,'layer':c.view_layer.name,
            'frame':c.scene.frame_current,'object_mode':c.mode,
            'active':active.name_full if active else None,
            'selected':[o.name_full for o in getattr(c,'selected_objects',[])][:50],
            'windows':[{'scene':w.scene.name,'workspace':w.workspace.name} for w in wm.windows] if wm else []}


if __name__=='__main__':
    print(json.dumps(summary(),ensure_ascii=False))
