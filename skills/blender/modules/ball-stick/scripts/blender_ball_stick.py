"""Blender helpers for the user's soft, transparent ball-and-stick style.

Run inside Blender's Python environment. These helpers draw supplied geometry;
they do not infer atoms, bonds, chemical identity, or camera orientation.
They create new datablocks and never clear the user's existing scenes.
"""

import itertools
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector


# Linear Blender color values from the user's Si3N4 example, not universal colors.
EXAMPLE_COLORS = {
    "si_blue": (0.035, 0.17, 0.72),
    "nitrogen_green": (0.035, 0.46, 0.11),
    "tetrahedral_si_purple": (0.36, 0.075, 0.58),
    "bond_gold": (0.72, 0.40, 0.075),
    "cell_gray": (0.25, 0.27, 0.31),
}


def material(name, color, roughness=0.30, metallic=0.0):
    """Create a softly glossy opaque material from linear RGB values."""
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    mat.use_nodes = True
    shader = next(node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (*color, 1.0)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    return mat


def translucent_material(name, color, opacity=0.24):
    """Create a translucent illustrative face, not a new atom or bond."""
    if not 0 <= opacity <= 1:
        raise ValueError("Opacity must be between zero and one")
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, opacity)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    mix = nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = opacity
    transparent = nodes.new("ShaderNodeBsdfTransparent")
    surface = nodes.new("ShaderNodeBsdfPrincipled")
    surface.inputs["Base Color"].default_value = (*color, 1.0)
    surface.inputs["Roughness"].default_value = 0.42
    links = mat.node_tree.links
    links.new(transparent.outputs[0], mix.inputs[1])
    links.new(surface.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], output.inputs["Surface"])
    return mat


def shared_mesh(kind, mat, sphere_segments=40, sphere_rings=20, rod_segments=20):
    """Create one reusable unit sphere or unit-height cylinder mesh."""
    bm = bmesh.new()
    try:
        if kind == "sphere":
            bmesh.ops.create_uvsphere(bm, u_segments=sphere_segments,
                                     v_segments=sphere_rings, radius=1.0)
        elif kind == "cylinder":
            bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False,
                                  segments=rod_segments, radius1=1.0,
                                  radius2=1.0, depth=1.0)
        else:
            raise ValueError("kind must be sphere or cylinder")
        mesh = bpy.data.meshes.new(f"{kind}_{mat.name}")
        bm.to_mesh(mesh)
    finally:
        bm.free()
    mesh.materials.append(mat)
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    return mesh


def _put(scene, mesh, name, position):
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = Vector(position)
    return obj


def atom(scene, sphere_mesh, position, radius, name="Atom"):
    if radius <= 0:
        raise ValueError("Atom radius must be positive")
    obj = _put(scene, sphere_mesh, name, position)
    obj.scale = (radius, radius, radius)
    return obj


def rod(scene, cylinder_mesh, start, end, radius, name="Bond"):
    """Draw a straight cylinder between two distinct known positions."""
    start, end = Vector(start), Vector(end)
    direction = end - start
    if direction.length < 1e-8 or radius <= 0:
        raise ValueError("A rod needs distinct endpoints and a positive radius")
    obj = _put(scene, cylinder_mesh, name, (start + end) / 2)
    obj.scale = (radius, radius, direction.length)
    obj.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
    return obj


def coordination_surface(scene, vertices, faces, mat, name="Coordination"):
    """Draw explicitly supplied faces whose vertices come from real atoms."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(v) for v in vertices], [], [tuple(f) for f in faces])
    mesh.materials.append(mat)
    mesh.update()
    return _put(scene, mesh, name, (0, 0, 0))


def cell_frame(scene, cylinder_mesh, origin, vectors, radius, prefix="Cell"):
    """Draw the 12 edges of a supplied parallelepiped without changing it."""
    origin, vectors = Vector(origin), [Vector(v) for v in vectors]
    if len(vectors) != 3:
        raise ValueError("Cell must have three basis vectors")
    result = []
    for axis in range(3):
        other = [i for i in range(3) if i != axis]
        for u, v in itertools.product((0, 1), repeat=2):
            start = origin + u * vectors[other[0]] + v * vectors[other[1]]
            result.append(rod(scene, cylinder_mesh, start, start + vectors[axis],
                              radius, f"{prefix}_{axis}_{u}_{v}"))
    return result


def new_scene(name, resolution=(2400, 2400), samples=80):
    """Make a new scene with transparent RGBA output and a neutral world."""
    if min(resolution) <= 0 or samples <= 0:
        raise ValueError("Resolution and samples must be positive")
    scene = bpy.data.scenes.new(name)
    try:
        scene.render.engine = "CYCLES"
    except TypeError:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    if scene.render.engine == "CYCLES":
        scene.cycles.samples = samples
        scene.cycles.use_denoising = True
        scene.cycles.transparent_max_bounces = 16
    scene.render.resolution_x, scene.render.resolution_y = resolution
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    try:
        scene.view_settings.view_transform = "AgX"
    except TypeError:
        pass
    world = bpy.data.worlds.new(f"{name}_world")
    world.use_nodes = True
    background = next(node for node in world.node_tree.nodes if node.type == "BACKGROUND")
    background.inputs["Strength"].default_value = 0.38
    scene.world = world
    return scene


def camera(scene, target, direction, ortho_scale, distance=None):
    """Point an orthographic camera along the user-matched direction."""
    target, direction = Vector(target), Vector(direction)
    if direction.length < 1e-8 or ortho_scale <= 0:
        raise ValueError("Camera direction and scale must be nonzero")
    data = bpy.data.cameras.new(f"{scene.name}_camera")
    data.type = "ORTHO"
    data.ortho_scale = ortho_scale
    data.clip_end = max(1000.0, ortho_scale * 50.0)
    obj = bpy.data.objects.new(data.name, data)
    scene.collection.objects.link(obj)
    obj.location = target + direction.normalized() * (distance or 4 * ortho_scale)
    obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = obj
    return obj


def soft_lights(scene, target, model_span=8.0):
    """Add broad, scale-adjusted key, fill and rim lights to the new scene."""
    if model_span <= 0:
        raise ValueError("model_span must be positive")
    target = Vector(target)
    factor = model_span / 8.0
    settings = [
        ("Key", (-7, -10, 17), 1700, 12),
        ("Fill", (12, -1, 9), 950, 10),
        ("Rim", (-2, 11, 14), 1300, 10),
    ]
    result = []
    for label, offset, power, size in settings:
        data = bpy.data.lights.new(f"{scene.name}_{label}", "AREA")
        data.energy = power * factor * factor
        data.shape = "DISK"
        data.size = size * factor
        obj = bpy.data.objects.new(data.name, data)
        scene.collection.objects.link(obj)
        obj.location = target + Vector(offset) * factor
        obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()
        result.append(obj)
    return result


def render_png(scene, path):
    """Render this scene without switching or deleting other scenes."""
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(path)
    bpy.ops.render.render(scene=scene.name, write_still=True)
    return path
