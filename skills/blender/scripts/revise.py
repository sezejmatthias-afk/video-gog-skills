"""Helpers for scoped edits. CLI refreshes named packed previews in a NEW background copy."""
import argparse
import hashlib
import sys
from pathlib import Path
import bpy


def isolate_material(objects, slot=0, name=None, nested=False):
    """Copy a material to object-level slots. Do not change the underlying shared mesh."""
    objects = list(dict.fromkeys(objects))
    if not objects or slot < 0 or any(slot >= len(o.material_slots) or not o.is_editable for o in objects):
        raise ValueError("Select editable objects and one valid slot")
    slots = [o.material_slots[slot] for o in objects]
    src = slots[0].material
    if not src or any(s.material != src for s in slots):
        raise ValueError("Group targets by original material and slot")
    new = src.copy()
    if name:
        new.name = name
    copies = {}
    def copy_groups(tree):
        for n in tree.nodes:
            if n.type != 'GROUP' or n.node_tree is None:
                continue
            original = n.node_tree
            if original not in copies:
                copies[original] = original.copy()
                copy_groups(copies[original])
            n.node_tree = copies[original]
    if nested and new.node_tree:
        copy_groups(new.node_tree)
    for target in slots:
        target.link = 'OBJECT'
        target.material = new
    return new


def save_copy(out, baseline_sha256=None):
    """Do not switch the source document. Optional guard detects a newer disk version."""
    out=Path(out).resolve()
    if out.suffix.lower() != '.blend' or out.exists():
        raise FileExistsError('Choose a new .blend: '+str(out))
    if baseline_sha256:
        h=hashlib.sha256()
        with Path(bpy.data.filepath).open('rb') as stream:
            for buf in iter(lambda:stream.read(1024*1024),b''):
                h.update(buf)
        if h.hexdigest().lower()!=baseline_sha256.lower():
            raise RuntimeError("Source changed on disk. Recheck the active version")
    out.parent.mkdir(exist_ok=True,parents=True)
    result=bpy.ops.wm.save_as_mainfile(filepath=str(out),copy=True,relative_remap=True,compress=True)
    if 'FINISHED' not in result or not out.is_file():
        raise RuntimeError("Failed to save revision")
    return out


def refresh_previews(pairs, allow_resize=False, dest_folder=None):
    """Replace only explicit preview images, never remap an image used by artwork."""
    data = bpy.data
    if len({name for name,_ in pairs})!=len(pairs):
        raise ValueError('Duplicate preview targets')
    ready=[]
    for name, candidate in pairs:
        source=data.images[name]
        if source.library or source.source!='FILE' or source.is_dirty or not source.packed_file:
            raise ValueError('Expected an unmodified, local packed preview: '+name)
        owners=data.user_map(subset={source}).get(source,set())
        unsafe=[o.name_full for o in owners if not isinstance(o,(bpy.types.Screen,bpy.types.WorkSpace))]
        if unsafe:
            raise ValueError('Image has content users, not just previews: '+repr(unsafe))
        path=Path(candidate).resolve(strict=True)
        if path.suffix.lower()!='.png':
            raise ValueError("Preview requires PNG")
        new=data.images.load(str(path),check_existing=False)
        if not all(new.size) or (not allow_resize and tuple(source.size)!=tuple(new.size)):
            raise ValueError('Check image size: '+name)
        if source.depth in (32,64,128) and new.depth in (24,48,96):
            raise ValueError("A transparent preview may not lose its alpha channel")
        new.pack()
        if not new.packed_file or hashlib.sha256(new.packed_file.data).digest()!=hashlib.sha256(path.read_bytes()).digest():
            raise IOError('Packed image mismatch: '+name)
        new.filepath=bpy.path.relpath(str(path))
        for pf in new.packed_files:
            pf.filepath=bpy.path.relpath(str(path),start=str(dest_folder)) if dest_folder else new.filepath
        ready.append((source,new,name))
    for old,new,name in ready:
        new.use_fake_user = old.use_fake_user
        new.colorspace_settings.name = old.colorspace_settings.name
        new.alpha_mode = old.alpha_mode
        for screen in data.screens:
            for area in screen.areas:
                for space in area.spaces:
                    if space.type == 'IMAGE_EDITOR' and space.image == old:
                        space.image = new
        old.user_remap(new)
        old.use_fake_user = False
        data.images.remove(old,do_unlink=True)
        new.name=name
        print('UPDATED PREVIEW',name,new.filepath,new.packed_file.size)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--sha256')
    p.add_argument('--preview',nargs=2,action='append',default=[],metavar=('OLD_IMAGE_NAME','NEW_PNG'))
    p.add_argument('--scene-output',nargs=2,action='append',default=[],metavar=('SCENE','NEW_PATH'))
    p.add_argument('--allow-resize',action='store_true')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not bpy.app.background or not bpy.data.filepath:
        raise RuntimeError('Open a saved file in the background')
    if a.out.exists():
        raise FileExistsError(a.out)
    refresh_previews(a.preview,a.allow_resize,a.out.resolve().parent)
    for sc,path in a.scene_output:
        # Store a path relative to the new project after Blender's relative remapping.
        bpy.data.scenes[sc].render.filepath=bpy.path.relpath(str(Path(path).resolve()))
    print('SAVED COPY',save_copy(a.out,a.sha256))


if __name__=='__main__':
    main()
