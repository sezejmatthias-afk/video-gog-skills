"""Read a saved Blender asset in background mode. No .blend writes.
Usage: blender -b --factory-startup file.blend --python-exit-code 1 -P inspect_blend.py -- [--report new.json] [--compare before.json]
"""
import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
import bpy
import runpy
fp=runpy.run_path(str(Path(__file__).with_name('fingerprints.py')))


def coordinates(obj):
    data = obj.data
    if obj.type == "MESH":
        return [len(data.vertices), len(data.edges), len(data.polygons)]
    if obj.type == "CURVE":
        return [len(data.splines), sum(len(s.points)+len(s.bezier_points) for s in data.splines)]
    if obj.type == "ARMATURE":
        return [len(data.bones)]
    return None


def linked_name(value):
    if value is None:
        return None
    return value.name_full


def material_state(m):
    tree = m.node_tree
    state = {"nodes": 0, "output": None, "bad_links": 0}
    if tree is None:
        state["viewport_color"] = list(m.diffuse_color)
        return state
    state["nodes"] = len(tree.nodes)
    outputs = [n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output]
    state["output"] = any(s.is_linked for n in outputs for s in n.inputs)
    state["bad_links"] = sum(not x.is_valid for x in tree.links)
    state["fingerprint"] = fp["shader"](tree)
    state["viewport_color"] = list(m.diffuse_color)
    return state


def inventory():
    data = bpy.data
    result = {"scenes": {}, "objects": {}, "materials": {}, "images": {}}
    result['schema']=2
    result['actions']={a.name_full:fp['action'](a) for a in data.actions}
    shapes={}
    for sc in data.scenes:
        r = sc.render
        result["scenes"][sc.name] = {
            "camera": linked_name(sc.camera),
            "world":fp['shader'](sc.world.node_tree) if sc.world else None,
            "fps":[r.fps,r.fps_base], "color":[sc.view_settings.view_transform,sc.view_settings.look,
                sc.view_settings.exposure,sc.view_settings.gamma], "animation":fp['anim'](sc), "engine": r.engine,
            "resolution": [r.resolution_x, r.resolution_y, r.resolution_percentage],
            "transparent": r.film_transparent, "mode": r.image_settings.color_mode,
            "frames": [sc.frame_start, sc.frame_end, sc.frame_current],
            "objects": len(sc.objects), "lights": sum(o.type == 'LIGHT' for o in sc.objects)}
    for o in data.objects:
        if o.data not in shapes:
            shapes[o.data]=fp['geometry'](o)
        record = {"shape":shapes[o.data], "rig":fp['rig'](o),
            "type": o.type, "parent": linked_name(o.parent), "data": linked_name(o.data),
            "collections": sorted(c.name_full for c in o.users_collection),
            "local_matrix": [[round(x, 6) for x in row] for row in o.matrix_basis],
            "materials": [linked_name(slot.material) for slot in o.material_slots],
            "modifiers": [[m.name, m.type] for m in o.modifiers],
            "geometry_counts": coordinates(o), "hide_render": o.hide_render}
        if o.type == "LIGHT":
            record["light"] = [o.data.type, list(o.data.color), o.data.energy,
                               getattr(o.data,'size',None),getattr(o.data,'size_y',None),fp['shader'](o.data.node_tree)]
        if o.type == "CAMERA":
            record["optics"] = [o.data.type, o.data.lens, o.data.ortho_scale, o.data.shift_x, o.data.shift_y,
                                o.data.dof.use_dof,o.data.dof.focus_distance,linked_name(o.data.dof.focus_object),
                                o.data.dof.aperture_fstop,o.data.clip_start,o.data.clip_end]
        result["objects"][o.name_full] = record
    for m in data.materials:
        if m.users:
            result["materials"][m.name_full] = material_state(m)
    for image in data.images:
        if image.source not in {"FILE", "TILED", "MOVIE", "SEQUENCE"}:
            continue
        p = bpy.path.abspath(image.filepath, library=image.library)
        packed = bool(image.packed_files)
        result["images"][image.name_full] = {
            "path": image.filepath,
            "packed_sha256": [hashlib.sha256(p.packed_file.data).hexdigest() for p in image.packed_files], "packed": packed, "source": image.source,
            "missing_file": not packed and image.source in {"FILE", "MOVIE"} and not Path(p).is_file()}
    result["external"] = sorted(set(bpy.utils.blend_paths(absolute=True, packed=False)))
    return result


def compare(old, new):
    result = {}
    for key in ("scenes", "objects", "materials", "images", "actions"):
        a, b = old.get(key, {}), new[key]
        result[key] = {"added": sorted(b.keys()-a.keys()), "removed": sorted(a.keys()-b.keys()),
                       "changed": sorted(k for k in a.keys() & b.keys() if a[k] != b[k])}
    result["external_changed"] = old.get("external") != new["external"]
    return result


def check_look(old, inv, objects, materials, images):
    """Fail on changes outside an explicit list. Even target objects may only change material slots."""
    if old.get('schema')!=2:
        raise ValueError('Make the baseline with the current inspector')
    issues=[]
    if old['actions']!=inv['actions']:issues.append('actions')
    if old['scenes']!=inv['scenes']:issues.append('scenes')
    if old['external']!=inv['external']:issues.append('external paths')
    for key, allowed in [('objects',objects),('materials',materials),('images',images)]:
        a,b=old[key],inv[key]
        for name in set(a)|set(b):
            if a.get(name)==b.get(name):continue
            if name in allowed:
                if key!='objects':continue
                if name in a and name in b and all(a[name][p]==b[name].get(p) for p in a[name] if p!='materials'):
                    continue
            issues.append(key+':'+name)
    for name, obj in inv['objects'].items():
        if name in objects:continue
        if any(m in materials and old['materials'].get(m)!=inv['materials'].get(m) for m in obj['materials']):
            issues.append('shared material on '+name)
    if issues:
        raise ValueError('Outside scope: '+repr(issues[:40]))
    print('SCOPED MATERIAL CHECK PASSED')


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path)
    parser.add_argument("--compare", type=Path)
    parser.add_argument('--look-only',action='store_true')
    for kind in ('object','material','image'):
        parser.add_argument('--allow-'+kind,action='append',default=[])
    opt = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
    if not bpy.app.background or not bpy.data.filepath:
        raise RuntimeError("Open a saved file in a separate background process.")
    inv = inventory()
    print("FILE", bpy.data.filepath)
    print("SCENES", inv["scenes"])
    print("OBJECTS", dict(Counter(o["type"] for o in inv["objects"].values())))
    print("EMPTY CONTROLS", [n for n, o in inv["objects"].items() if o["type"] == "EMPTY"][:40])
    print("MATERIALS", len(inv["materials"]), "REVIEW OUTPUT OR LINKS",
          [k for k, m in inv["materials"].items() if m["output"] is False or m["bad_links"]])
    print("PACKED IMAGES", sum(i["packed"] for i in inv["images"].values()), "MISSING FILE IMAGES",
          [k for k, i in inv["images"].items() if i["missing_file"]])
    print("UNPACKED PATHS", len(inv["external"]), inv["external"][:12])
    if opt.look_only and not opt.compare:
        parser.error('--look-only needs --compare')
    if opt.compare:
        baseline=json.loads(opt.compare.read_text(encoding="utf-8"))
        changes = compare(baseline, inv)
        if opt.look_only:
            check_look(baseline,inv,set(opt.allow_object),set(opt.allow_material),set(opt.allow_image))
        print("DIFFERENCES", json.dumps(changes, ensure_ascii=False))
    if opt.report:
        opt.report.parent.mkdir(exist_ok=True, parents=True)
        with opt.report.open("x", encoding="utf-8") as f:
            json.dump(inv, f, ensure_ascii=False, indent=1)
