"""Render a single scene to a new PNG in a background Blender process. Do not save scene changes."""
import argparse
import sys
from pathlib import Path
import bpy
import numpy as np


def choose_cycles_device(scene, request):
    if scene.render.engine != 'CYCLES' or request == 'keep':
        return
    scene.cycles.device = 'CPU'
    if request == 'cpu':
        return
    addon = bpy.context.preferences.addons.get('cycles')
    if not addon:
        return
    cp = addon.preferences
    allowed = {i[0] for i in cp.get_device_types(bpy.context)}
    for backend in ('OPTIX','CUDA','METAL','HIP','ONEAPI'):
        if backend not in allowed:
            continue
        try:
            cp.compute_device_type = backend
            cp.refresh_devices()
            if any(d.type == backend for d in cp.devices):
                for d in cp.devices:
                    d.use = d.type == backend
                scene.cycles.device = 'GPU'
                print("GPU", backend, [d.name for d in cp.devices if d.use])
                return
        except (RuntimeError, TypeError) as err:
            print("Device probe", str(err))
    print("Using CPU")


def render(opt):
    if not bpy.app.background or not bpy.data.filepath:
        raise RuntimeError("Use a saved file in Blender background mode.")
    out = opt.out.resolve()
    if out.suffix.lower() != '.png' or out.exists():
        raise ValueError("Use a new .png output path")
    out.parent.mkdir(parents=True, exist_ok=True)
    scene = bpy.data.scenes[opt.scene] if opt.scene else bpy.context.scene
    # Blender can also write other files via File Output nodes, including through nested groups.
    seen=set()
    def check_compositor(tree):
        if tree is None or tree in seen:return
        seen.add(tree)
        for node in tree.nodes:
            if node.mute:continue
            if node.type=='OUTPUT_FILE':
                raise ValueError('Active File Output node: review destinations and use a dedicated render copy')
            if node.type=='GROUP':check_compositor(node.node_tree)
    if scene.render.use_compositing:
        if hasattr(scene,'compositor_effects'):
            for fx in scene.compositor_effects:
                if fx.enable_for_render:check_compositor(fx.node_group)
        else:
            check_compositor(getattr(scene,'compositing_node_group',None) or getattr(scene,'node_tree',None))
    if opt.min_margin is not None and (opt.min_margin<0 or not opt.alpha):
        raise ValueError('--min-margin requires --alpha and a nonnegative pixel count')
    if opt.frame is not None:
        scene.frame_set(opt.frame)
    if not scene.camera:
        raise ValueError("Scene needs a camera")
    r = scene.render
    if r.use_multiview:
        raise ValueError("Use the project's multiview export workflow")
    if opt.percent is not None:
        if not 1 <= opt.percent <= 100:
            raise ValueError("Percent must be 1 to 100")
        r.resolution_percentage = opt.percent
    if opt.samples is not None and scene.render.engine == "CYCLES":
        if opt.samples <= 0:
            raise ValueError("Sample count must be positive")
        scene.cycles.samples = opt.samples
        scene.cycles.adaptive_min_samples = min(scene.cycles.adaptive_min_samples, opt.samples)
    choose_cycles_device(scene, opt.device)
    r.filepath = str(out)
    r.image_settings.file_format = 'PNG'
    if opt.alpha:
        r.film_transparent = True
        r.image_settings.color_mode = 'RGBA'
    elif r.film_transparent:
        r.image_settings.color_mode = 'RGBA'
    bpy.ops.render.render(scene=scene.name, write_still=True)
    if not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError("Blender did not create a PNG")
    im = bpy.data.images.load(str(out), check_existing=False)
    w,h = im.size
    if not w or not h:
        raise RuntimeError("Cannot decode output PNG")
    with out.open('rb') as handle:
        header = handle.read(26)
    print("OUTPUT", out, w, h, "bits", header[24], "RGBA", header[25] == 6)
    if opt.expect and tuple(opt.expect)!=(w,h):
        raise ValueError(f'Actual image is {w} x {h}, expected {opt.expect}')
    if opt.alpha:
        if header[25] != 6:
            raise RuntimeError("Expected PNG color type 6 (RGBA)")
        buf = np.empty(len(im.pixels), dtype=np.float32)
        im.pixels.foreach_get(buf)
        alpha = buf.reshape((h,w,-1))[:,:,3]
        rows = np.flatnonzero(np.any(alpha>0, axis=1))
        cols = np.flatnonzero(np.any(alpha>0, axis=0))
        if not len(rows) or not np.any(alpha==0):
            raise RuntimeError("No visible content or no fully transparent pixels")
        margins=(int(cols[0]),int(h-1-rows[-1]),int(w-1-cols[-1]),int(rows[0]))
        print("ALPHA RANGE", float(alpha.min()), float(alpha.max()), "PADDING left,top,right,bottom",margins)
        if opt.min_margin is not None and min(margins)<opt.min_margin:
            raise ValueError('Insufficient transparent border: '+str(margins))
    return im


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--scene')
    p.add_argument('--frame', type=int)
    p.add_argument('--expect', type=int,nargs=2,metavar=('WIDTH','HEIGHT'))
    p.add_argument('--min-margin', type=int)
    p.add_argument('--percent', type=int)
    p.add_argument('--samples', type=int)
    p.add_argument('--alpha', action='store_true')
    p.add_argument('--device', choices=['auto','keep','cpu'], default='auto')
    render(p.parse_args(sys.argv[sys.argv.index('--')+1:]))
