"""Create new camera/light objects only. No resets or edits to existing setups."""
from mathutils import Vector, Matrix
import bpy


def bounds(objects, graph=None):
    """World bounding corners. Supply evaluated objects or the matching scene's graph."""
    points=[]
    for original in objects:
        obj=original.evaluated_get(graph) if graph else original
        if obj.type not in {'MESH','CURVE','FONT','SURFACE','VOLUME','META','POINTCLOUD','CURVES'}:continue
        corners=list(obj.bound_box)
        if not corners or all(tuple(v)==(-1,-1,-1) for v in corners):continue
        points.extend(obj.matrix_world@Vector(v) for v in corners)
    if not points:raise ValueError('No geometry. Pass evaluated render subjects, excluding the studio floor.')
    return points


def basis(eye,up=(0,0,1)):
    z=Vector(eye)
    if z.length<1e-8:raise ValueError('Supply a nonzero direction from subject to camera')
    z.normalize()
    x=Vector(up).cross(z)
    if x.length<1e-6:x=Vector((0,1,0) if abs(z.y)<.99 else (1,0,0)).cross(z)
    x.normalize()
    return Matrix([x,z.cross(x),z]).transposed()


def frame_camera(scene, points, eye=(.5,-1,.35), up=(0,0,1), lens=60, margin=.085, ortho=False,
                 name='相机 · 主视角', collection=None, activate=False):
    """Fit supplied WORLD points for the scene's current resolution and pixel aspect.
    margin = fraction of the frame on each side. eye points toward the observer.
    """
    if not points or not 0<=margin<.49 or lens<=0:raise ValueError('Check points, lens, margin')
    rot=basis(eye,up)
    coords=[rot.transposed()@Vector(p) for p in points]
    lows=Vector([min(c[i] for c in coords) for i in range(3)])
    highs=Vector([max(c[i] for c in coords) for i in range(3)])
    extent=(highs-lows).length
    if extent<1e-8:raise ValueError('The subject has zero size')
    mid=(lows+highs)*.5
    local=[c-mid for c in coords]
    data=bpy.data.cameras.new(name)
    data.type='ORTHO' if ortho else 'PERSP'
    data.lens=lens
    if ortho:data.ortho_scale=1.
    corners=data.view_frame(scene=scene)
    def half(i):
        return max(abs(p[i])/(1. if ortho else abs(p.z)) for p in corners)*(1-2*margin)
    w,h=half(0),half(1)
    if ortho:
        data.ortho_scale=max(max(abs(p.x)/w,abs(p.y)/h) for p in local) or extent
        dist=2*extent
    else:
        dist=max(max(abs(p.x)/w,abs(p.y)/h)+p.z for p in local)+extent*.002
    data.clip_start=max(.00001,extent*.0002)
    data.clip_end=max(10.,dist+extent*10)
    camera=bpy.data.objects.new(name,data)
    (collection or scene.collection).objects.link(camera)
    mat=rot.to_4x4()
    mat.translation=rot@(mid+Vector((0,0,dist)))
    camera.matrix_world=mat
    if activate:scene.camera=camera
    return camera


def lights(scene, target, span, style='product', eye=(0,-1,.22),up=(0,0,1),collection=None, power=1.):
    """Area light presets in camera coordinates. span is the width of the lit subject."""
    schemes={
        'product':[
          ((-.91,.85,1.03),30,(.78,.9,1),.77,1.14),
          ((1,.34,.24),16,(1,.71,.43),.29,1.04),
          ((.09,.87,-.74),29,(.83,.94,1),1.32,.28)],
        'reflective':[
          ((-.82,.54,.88),27,(.82,.92,1),.24,1.3),
          ((.9,.11,.69),15,(1,.89,.75),.19,1.36),
          ((.0,.98,-.32),25,(.82,.93,1),1.51,.32)],
        'soft':[
          ((-.64,.62,1.),27,(1,.92,.85),1.0,1.2),
          ((.84,.3,.87),10,(.78,.89,1),1.08,1.12),
          ((.68,.72,-.72),18,(1,.81,.64),.61,.91)]}
    if span<=0 or power<0:raise ValueError('Use a positive span and nonnegative power')
    rot=basis(eye,up)
    result=[]
    for title,(pos,energy,color,w,h) in zip(('主光','补光','轮廓光'),schemes[style]):
        data=bpy.data.lights.new(title,'AREA')
        data.energy=energy*span**2*power;data.color=color;data.shape='RECTANGLE'
        data.size=span*w;data.size_y=span*h
        light=bpy.data.objects.new(title,data)
        (collection or scene.collection).objects.link(light)
        delta=rot@Vector(pos)*span
        mat=basis(delta,rot@Vector((0,1,0))).to_4x4()
        mat.translation=Vector(target)+delta;light.matrix_world=mat
        result.append(light)
    return result
