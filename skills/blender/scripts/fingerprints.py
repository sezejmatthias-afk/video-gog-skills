"""Data-level signatures used by inspect_blend.py, independent of Blender's UI selection."""
import bpy
import numpy as np
import hashlib


def digest(value):
    return hashlib.sha256(repr(value).encode("utf-8")).hexdigest()[:24]


def idname(block):
    return getattr(block,'name_full',None)


def sample(value):
    if isinstance(value,bpy.types.ID):
        return value.name_full
    if isinstance(value, (int,str,float,bool,type(None))):
        return value
    if isinstance(value,set):
        return sorted(value)
    try:
        return [sample(x) for x in value]
    except TypeError:
        return type(value).__name__


def properties(record):
    """Simple editable numeric, enum and target properties, omitting UI display state."""
    discard={'rna_type','show_expanded','show_in_editmode','name','is_active','execution_time',
             'show_on_cage','is_override_data','is_valid','persistent_uid','error_rotation','error_location'}
    return {k:sample(getattr(record,k)) for k,p in record.bl_rna.properties.items()
            if not p.is_readonly and k not in discard and p.type!='COLLECTION'}


def geometry(obj):
    block=obj.data
    h=hashlib.sha256()
    def feed(val):
        h.update(repr(val).encode('utf8'))
    def field(group,key,width=1,kind=np.float32):
        feed([len(group),key,width])
        if not group:return
        buf=np.empty(len(group)*width,dtype=kind)
        group.foreach_get(key,buf)
        h.update(buf)
    if obj.type=='MESH':
        field(block.vertices,'co',3)
        field(block.edges,'vertices',2,np.int32)
        field(block.loops,'vertex_index',1,np.int32)
        for key in ['loop_start','material_index']:
            field(block.polygons,key,1,np.int32)
        field(block.polygons,'use_smooth',1,np.bool_)
        for uv in block.uv_layers:
            feed(uv.name)
            field(uv.uv,'vector',2)
    elif obj.type in {'CURVE','SURFACE'}:
        feed((block.bevel_depth,block.bevel_resolution,block.resolution_u,block.extrude,
              idname(block.bevel_object),idname(block.taper_object)))
        for s in block.splines:
            feed((s.type,s.use_cyclic_u,s.material_index,s.resolution_u))
            if s.type=='BEZIER':
                pts=s.bezier_points
                for name in ('co','handle_left','handle_right'):field(pts,name,3)
                feed([(p.handle_left_type,p.handle_right_type) for p in pts])
            else:
                pts=s.points
                field(pts,'co',4)
            for key in ('tilt','radius'):field(pts,key)
    elif obj.type=='ARMATURE':
        for bone in block.bones:
            feed((bone.name, getattr(bone.parent,'name',None),sample(bone.head_local),
                  sample(bone.tail_local),sample(bone.matrix_local),bone.use_deform,bone.use_connect))
    elif obj.type=='FONT':
        feed((block.body,idname(block.font),block.size,block.extrude,block.bevel_depth,block.align_x,block.align_y))
    else:
        return None
    keys=getattr(block,'shape_keys',None)
    if keys:
        for k in keys.key_blocks:
            feed((k.name,k.value,k.mute))
            field(k.data,'co',3)
    return h.hexdigest()[:24]


def fcurve(fc):
    return (fc.data_path,fc.array_index,fc.extrapolation,fc.mute,
            [(list(k.co),k.interpolation,k.easing,list(k.handle_left),list(k.handle_right),
              k.handle_left_type,k.handle_right_type) for k in fc.keyframe_points],
            [list(k.co) for k in fc.sampled_points],
            [(m.type,properties(m)) for m in fc.modifiers])


def action(a):
    if getattr(a,'is_action_layered',False):
        frame_data=[(layer.name,[(s.type,[(bag.slot_handle,[fcurve(fc) for fc in bag.fcurves])
                                          for bag in getattr(s,'channelbags',[])]) for s in layer.strips])
                    for layer in a.layers]
    else:
        frame_data=[fcurve(fc) for fc in getattr(a,'fcurves',[])]
    return digest((frame_data,[(m.name,m.frame) for m in a.pose_markers]))


def anim(block):
    data=getattr(block,'animation_data',None)
    if not data:return None
    drivers=[]
    for fc in data.drivers:
        drv=fc.driver
        vars_=[(v.name,v.type,[(idname(t.id),t.data_path,t.bone_target,t.transform_type,t.transform_space)
                              for t in v.targets]) for v in drv.variables]
        drivers.append((fcurve(fc),drv.expression,drv.type,vars_))
    tracks=[(t.name,t.mute,[(s.name,idname(s.action),s.frame_start,s.frame_end,s.scale,s.repeat,s.mute,s.influence)
                            for s in t.strips]) for t in data.nla_tracks]
    return digest((idname(data.action),getattr(data,'action_slot_handle',0),drivers,tracks))


def rig(obj):
    def constraints(o):
        return [(c.name,c.type,properties(c)) for c in o.constraints]
    pose=[(b.name,sample(b.matrix_basis),constraints(b)) for b in obj.pose.bones] if obj.pose else []
    modifiers=[(m.type,m.name,properties(m)) for m in obj.modifiers]
    return digest((constraints(obj),pose,modifiers,anim(obj),anim(obj.data),anim(getattr(obj.data,'shape_keys',None)),
                   obj.parent_type,obj.parent_bone,sample(obj.matrix_parent_inverse)))


def shader(tree, cache=None):
    if not tree:return None
    if cache is None:cache={}
    if tree in cache:return cache[tree]
    cache[tree]='nested'
    rows=[]
    for n in tree.nodes:
        sockets=[(s.identifier,sample(s.default_value)) for s in n.inputs if not s.is_linked and hasattr(s,'default_value')]
        if n.type in {'VALUE','RGB'}:
            sockets.append(('value',sample(n.outputs[0].default_value)))
        ramp=None
        if n.type=='VALTORGB':
            ramp=(n.color_ramp.interpolation,[(e.position,list(e.color)) for e in n.color_ramp.elements])
        attr=[(k,sample(getattr(n,k))) for k in ('operation','blend_type','vector_type','data_type',
              'space','noise_dimensions','interpolation','attribute_name','uv_map','image','object') if hasattr(n,k)]
        rows.append((n.name,n.bl_idname,sockets,ramp,attr,n.mute,shader(getattr(n,'node_tree',None),cache)))
    links=sorted((l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier) for l in tree.links)
    cache[tree]=digest((sorted(rows),links,anim(tree)))
    return cache[tree]
