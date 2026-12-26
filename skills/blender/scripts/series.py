"""Collection variants and linked studio shots for local Blender assets. Use via runpy."""
from pathlib import Path
import runpy
import tempfile
import bpy
from mathutils import Vector

studio = runpy.run_path(str(Path(__file__).with_name("studio.py")))


def dependencies(collection):
    """Walk actual ID references, including nested shader groups, data, animation and rigs."""
    edges = {}
    for block, owners in bpy.data.user_map().items():
        for owner in owners:
            edges.setdefault(owner, set()).add(block)
    found = {collection}
    stack = [collection]
    while stack:
        for block in edges.get(stack.pop(), ()):
            if block not in found:
                found.add(block)
                stack.append(block)
    return found


def check_independent(collections):
    """Report ID sharing across collections. Disk files and simulation caches are separate checks."""
    owners = {}
    for collection in collections:
        for block in dependencies(collection):
            owners.setdefault(block, set()).add(collection.name_full)
    return sorted((block.bl_rna.identifier, block.name_full, sorted(names))
                  for block, names in owners.items() if len(names) > 1)


def variant(source, name, destination, offset=(0, 0, 0)):
    """Make a local editable copy including internal references. Return the new collection.
    Run in an isolated background build. Input is a self-contained collection, not a scene.
    """
    if not bpy.app.background:
        raise ValueError("Use a background build or saved working copy")
    if not name.strip() or name in bpy.data.collections or not source.all_objects:
        raise ValueError("Choose a populated source and unused collection name")
    data = dependencies(source)
    if any(b.library or isinstance(b, bpy.types.Scene) for b in data):
        raise ValueError("Localize linked dependencies or adapt scene-driven assets separately")
    if destination in data:
        raise ValueError("Link the variant outside the original collection")
    external = [o.name for o in data if isinstance(o, bpy.types.Object) and o.name not in source.all_objects]
    if external:
        raise ValueError("External targets need explicit treatment: " + repr(external[:10]))
    delta = Vector(offset)
    roots = [o for o in source.all_objects if not o.parent]
    if len(delta) != 3 or not roots:
        raise ValueError("Check root objects and offset")
    if delta.length and any(o.constraints or o.animation_data for o in roots):
        raise ValueError("Use zero offset for animated or constrained roots and place with their rig")
    previous = set(bpy.data.user_map())
    with tempfile.TemporaryDirectory(prefix="blender-variant-") as temp:
        temp_file = str(Path(temp) / "asset.blend")
        bpy.data.libraries.write(temp_file, {source}, path_remap='ABSOLUTE')
        with bpy.data.libraries.load(temp_file, link=False, relative=False) as (available, selected):
            if source.name not in available.collections:
                raise RuntimeError("Source collection missing from transfer")
            selected.collections = [source.name]
        result = selected.collections[0]
        # Appending leaves weak reuse paths to the transient library. Make local copies
        # of those new IDs, remap their users, and discard only the transfer IDs.
        refs = [b for b in dependencies(result) if b not in previous and b.library_weak_reference]
        for block in refs:
            copy = block.copy()
            if block.asset_data and not copy.asset_data:
                copy.asset_mark()
            block.user_remap(copy)
            if block == result:
                result = copy
        if refs:
            bpy.data.batch_remove(ids=refs)
        for library in list(bpy.data.libraries):
            if (library not in previous and Path(library.filepath) == Path(temp_file)
                    and not bpy.data.user_map(subset={library}).get(library)):
                bpy.data.libraries.remove(library)
    if not result or result == source or len(result.all_objects) != len(source.all_objects):
        raise RuntimeError("Unexpected collection copy; discard this build")
    if any(b.library or b.library_weak_reference for b in dependencies(result)):
        raise RuntimeError("Review transfer references before continuing")
    result.name = name
    if result.name != name:
        raise ValueError("Blender shortened the requested name; use a shorter one")
    shared = check_independent([source, result])
    if shared:
        raise RuntimeError("Unexpected shared data; discard this build: " + repr(shared[:8]))
    if delta.length:
        for obj in result.all_objects:
            if not obj.parent:
                obj.location += delta
        result.instance_offset += delta
    destination.children.link(result)
    return result


def shot(name, collections, *, size, eye=(.5, -1, .32), up=(0, 0, 1),
         focus=None, stage=(), preset=None, ortho=True, margin=.085,
         transparent=False, samples=48, reference=None):
    """Create a fresh, saved Cycles scene; link existing assets without moving them.
    focus is the list of objects to frame. stage supplies optional lights and backdrop.
    """
    ctx = bpy.context
    source = reference or ctx.scene
    units = list(collections)
    layers = list(dict.fromkeys(units + list(stage)))
    if not units or not name.strip() or name in bpy.data.scenes:
        raise ValueError("Supply a new scene name and at least one collection")
    if len(size) != 2 or any(not isinstance(v, int) or v < 4 for v in size) or samples < 1:
        raise ValueError("Check pixel dimensions and sample count")
    members = set(obj for unit in units for obj in unit.all_objects)
    objects = list(focus) if focus is not None else [o for o in members if not o.hide_render]
    if not objects or not set(objects) <= members:
        raise ValueError("Specify focus objects from the subject collections")
    if preset and any(o.type == 'LIGHT' for c in layers for o in c.all_objects):
        raise ValueError("Choose an existing light rig or a preset")
    s = bpy.data.scenes.new(name)
    previous = ctx.window.scene
    try:
        if s.name != name:
            raise ValueError("Scene name too long")
        s.use_fake_user = True
        s.world = source.world
        s.render.engine = 'CYCLES'
        s.cycles.samples = samples
        s.cycles.use_denoising = True
        for attr in ("view_transform", "look", "exposure", "gamma"):
            setattr(s.view_settings, attr, getattr(source.view_settings, attr))
        s.unit_settings.system = source.unit_settings.system
        s.unit_settings.scale_length = source.unit_settings.scale_length
        r = s.render
        r.resolution_x, r.resolution_y = size
        r.resolution_percentage = 100
        r.film_transparent = transparent
        r.image_settings.file_format = 'PNG'
        r.image_settings.color_mode = 'RGBA' if transparent else 'RGB'
        for c in layers:
            s.collection.children.link(c)
        ctx.window.scene = s
        s.frame_set(source.frame_current, subframe=source.frame_subframe)
        ctx.view_layer.update()
        points = studio["bounds"](objects, ctx.evaluated_depsgraph_get())
        studio["frame_camera"](s, points, eye=eye, up=up, margin=margin, ortho=ortho,
                               activate=True, name=name + " · 相机")
        if preset:
            low = Vector([min(p[i] for p in points) for i in range(3)])
            high = Vector([max(p[i] for p in points) for i in range(3)])
            studio["lights"](s, (low+high)*.5, max(high-low), style=preset, eye=eye, up=up)
        ctx.view_layer.update()
        return s
    except Exception:
        ctx.window.scene = previous
        bpy.data.scenes.remove(s, do_unlink=True)
        raise
    finally:
        ctx.window.scene = previous
