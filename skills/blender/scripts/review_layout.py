"""Create a presentation copy of a .blend with a packed image beside the model.
Only run in background on a saved file using --image render.png --out new.blend.
"""
import argparse
import sys
from pathlib import Path
import bpy


def show_preview(img, *, frame_camera=False):
    """Reuse or split a review pane, optionally frame the current camera."""
    if not bpy.app.background:
        raise RuntimeError("Use a separate background build.")
    ctx = bpy.context
    screen = ctx.screen
    if not screen:
        raise RuntimeError("No saved screen is available.")
    views = [a for a in screen.areas if a.type == "VIEW_3D"]
    if not views:
        raise ValueError("Select a workspace with a 3D view before preparing the copy.")
    view = max(views, key=lambda a:a.width*a.height)
    candidates = [a for a in screen.areas if a.type == "IMAGE_EDITOR" and a.spaces.active.mode == 'VIEW']
    if candidates:
        area = max(candidates, key=lambda a:a.width*a.height)
    else:
        seen = {a.as_pointer() for a in screen.areas}
        with ctx.temp_override(window=ctx.window, screen=screen, area=view):
            status = bpy.ops.screen.area_split(direction='VERTICAL', factor=.5)
        if 'FINISHED' not in status:
            raise RuntimeError("Cannot split this screen")
        area = next(a for a in screen.areas if a.as_pointer() not in seen)
        area.type = 'IMAGE_EDITOR'
    if frame_camera:
        if ctx.scene.camera is None:
            raise ValueError("The review scene needs a camera")
        viewport = view.spaces.active
        viewport.region_3d.view_perspective = 'CAMERA'
        viewport.region_3d.view_camera_zoom = 18
        viewport.shading.type = 'SOLID'
        viewport.shading.color_type = 'MATERIAL'
        viewport.overlay.show_overlays = False
    sp = area.spaces.active
    sp.mode = 'VIEW'
    sp.show_region_ui = False
    sp.show_region_toolbar = False
    sp.image = img
    sp.use_image_pin = True
    if hasattr(sp, 'zoom_percentage'):
        width = area.width or view.width*.5
        height = area.height or view.height
        sp.zoom_percentage = max(1, min(100, round(88*min(width/img.size[0], height/img.size[1]))))
    return area


def arrange(image_path, out):
    if not bpy.app.background or not bpy.data.filepath:
        raise RuntimeError("Use only on a saved .blend in a separate background process.")
    if out.exists() or out.suffix.lower() != ".blend":
        raise ValueError("Choose a new .blend output path")
    if not image_path.is_file():
        raise FileNotFoundError(image_path)
    img = bpy.data.images.load(str(image_path), check_existing=False)
    img.pack()
    if not img.packed_file:
        raise RuntimeError("Could not pack the preview")
    img.filepath = bpy.path.relpath(str(image_path))
    for pf in img.packed_files:
        pf.filepath = bpy.path.relpath(str(image_path),start=str(out.parent))
    show_preview(img)
    out.parent.mkdir(parents=True, exist_ok=True)
    status = bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True, copy=True, relative_remap=True)
    if 'FINISHED' not in status or not out.is_file():
        raise RuntimeError("Could not save the comparison .blend")
    print("REVIEW COPY", out, "preview", img.name, "packed", img.packed_file.size)


if __name__ == "__main__":
    opt = argparse.ArgumentParser()
    opt.add_argument('--image', type=Path, required=True)
    opt.add_argument('--out', type=Path, required=True)
    a = opt.parse_args(sys.argv[sys.argv.index("--")+1:])
    arrange(a.image.resolve(), a.out.resolve())
