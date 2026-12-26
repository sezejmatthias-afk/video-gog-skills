"""Render named scenes sequentially, optionally publish a split-view master and single-scene copies.
Run in a disposable Blender background process. No writes to the input file.
"""
import argparse
import hashlib
from pathlib import Path
import re
import runpy
import sys
import tempfile
from types import SimpleNamespace
import bpy

scripts = Path(__file__).resolve().parent
render = runpy.run_path(str(scripts / "render_still.py"))["render"]
show_preview = runpy.run_path(str(scripts / "review_layout.py"))["show_preview"]


def stem(name):
    if (not name.strip() or name != name.strip() or name.endswith('.')
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])', name.split('.')[0])
            or name.lower().endswith(('.blend', '.png'))):
        raise ValueError("Use a plain filename without path or suffix: " + repr(name))
    return name


def signature(scene):
    return (scene.camera.name, scene.render.resolution_x, scene.render.resolution_y,
            scene.render.film_transparent, sorted(o.name_full for o in scene.objects))


def publish(target, frames, first):
    data, ctx = bpy.data, bpy.context
    if target.exists():
        raise FileExistsError(target)
    if data.libraries:
        raise ValueError("Review linked libraries before exporting standalone projects")
    ctx.window.scene = data.scenes[first]
    entries = {}
    for name, (png, settings) in frames.items():
        scene = data.scenes[name]
        if signature(scene) != settings:
            raise RuntimeError("Scene changed during extraction: " + name)
        im = data.images.load(str(png), check_existing=False)
        im.name = '预览 · ' + name
        im.use_fake_user = True
        im.pack()
        im.filepath = '//' + png.name
        for ref in im.packed_files:
            ref.filepath = im.filepath
        scene.render.filepath = im.filepath
        entries[name] = (im.name, hashlib.sha256(png.read_bytes()).digest())
        if name == first:
            show_preview(im, frame_camera=True)
    bpy.ops.file.pack_all()
    if any(i.source == 'FILE' and i.filepath and not i.packed_file for i in data.images):
        raise RuntimeError("Check unpacked images before publishing")
    status = bpy.ops.wm.save_as_mainfile(filepath=str(target), compress=True, relative_remap=False)
    if 'FINISHED' not in status or not target.is_file():
        raise RuntimeError("No saved project: " + str(target))
    bpy.ops.wm.open_mainfile(filepath=str(target))
    for name, (im_name, digest) in entries.items():
        im = data.images[im_name]
        if (signature(data.scenes[name]) != frames[name][1] or not im.packed_file
                or hashlib.sha256(im.packed_file.data).digest() != digest):
            raise RuntimeError("Saved scene or packed PNG differs: " + name)
    panes = ctx.screen.areas
    if (ctx.scene.name != first or not any(a.type == 'VIEW_3D' for a in panes)
            or not any(a.type == 'IMAGE_EDITOR' and a.spaces.active.image == data.images[entries[first][0]]
                       for a in panes)):
        raise RuntimeError("Verify saved layout in " + str(target))
    print("VERIFIED", target, "packed previews", len(entries), flush=True)


def load_subset(path, names):
    # A library stream has no UI. Use a clean layout, then verify what actually loaded.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    loaded = set(bpy.data.scenes.keys())
    if loaded != set(names):
        raise RuntimeError(f"Check scene dependencies. Requested {list(names)}, loaded {sorted(loaded)}")
    for scene in bpy.data.scenes:
        scene.use_fake_user = True


def main(args):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dir', type=Path, required=True)
    parser.add_argument('--master', metavar='STEM')
    parser.add_argument('--selected-only', action='store_true',
                        help="Keep just the requested scenes and their dependencies in the new master")
    for opt in ('--view', '--single'):
        parser.add_argument(opt, action='append', nargs=2, default=[], metavar=('SCENE', 'STEM'))
    parser.add_argument('--min-margin', type=int, default=1)
    parser.add_argument('--device', choices=['auto', 'cpu', 'keep'], default='auto')
    opt = parser.parse_args(args)
    if not bpy.app.background or not bpy.data.filepath:
        raise RuntimeError("Run on a saved .blend in an independent background process")
    jobs = opt.view + opt.single
    if not jobs or opt.min_margin < 0:
        parser.error("Select at least one scene and use a nonnegative margin")
    if opt.selected_only and not opt.master:
        parser.error("--selected-only requires --master")
    directory = opt.dir.resolve()
    if directory.exists() and (not directory.is_dir() or any(directory.iterdir())):
        raise FileExistsError("Use a new or empty output directory: " + str(directory))
    stems = [stem(value).casefold() for _, value in jobs]
    if opt.master is not None:
        stems.append(stem(opt.master).casefold())
    if len(stems) != len(set(stems)) or len({s for s, _ in jobs}) != len(jobs):
        raise ValueError("Use distinct scene names and distinct output stems")
    for name, _ in jobs:
        scene = bpy.data.scenes[name]
        if not scene.camera or scene.render.use_border or scene.render.use_multiview:
            raise ValueError("Check active camera, render border and multiview: " + name)
    directory.mkdir(parents=True, exist_ok=True)
    frames = {}
    for name, filename in jobs:
        scene = bpy.data.scenes[name]
        bpy.context.window.scene = scene
        r = scene.render
        out = directory / (filename + ".png")
        im = render(SimpleNamespace(scene=name, frame=None, out=out, percent=100, samples=None,
                                    device=opt.device, expect=(r.resolution_x, r.resolution_y),
                                    alpha=r.film_transparent,
                                    min_margin=opt.min_margin if r.film_transparent else None))
        frames[name] = (out, signature(scene))
        bpy.data.images.remove(im)
        print("RENDERED", name, out, flush=True)
    with tempfile.TemporaryDirectory(dir=directory, prefix="transfer-") as temp:
        for i, (name, _) in enumerate(opt.single):
            bpy.data.libraries.write(str(Path(temp) / f"{i}.blend"), {bpy.data.scenes[name]},
                                     path_remap='ABSOLUTE')
        if opt.master:
            if opt.selected_only:
                subset = Path(temp) / "selected.blend"
                bpy.data.libraries.write(str(subset), {bpy.data.scenes[n] for n in frames},
                                         path_remap='ABSOLUTE')
                load_subset(subset, frames)
            publish(directory / (opt.master + '.blend'), frames, jobs[0][0])
        for i, (name, filename) in enumerate(opt.single):
            load_subset(Path(temp) / f"{i}.blend", [name])
            publish(directory / (filename + '.blend'), {name: frames[name]}, name)


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--')+1:])
