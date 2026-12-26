"""Read-only mesh/pose checks using evaluated geometry, in a separate Blender process."""
import argparse
import sys
import json
from pathlib import Path
import bpy, bmesh
from mathutils.bvhtree import BVHTree


def vec(co):
    return [round(float(v),7) for v in co]


def analyse(obj, deps, need_tree, epsilon, sample):
    eo=obj.evaluated_get(deps)
    state={'origin':vec(eo.matrix_world.translation)}
    if eo.type not in {'MESH','CURVE','SURFACE','FONT','META'}:
        if eo.type=='ARMATURE':
            state['joints']={b.name:[vec(eo.matrix_world@b.head),vec(eo.matrix_world@b.tail)] for b in eo.pose.bones}
        return state,None
    geom=eo.to_mesh()
    if geom is None:
        return state,None
    bm=bmesh.new()
    try:
        bm.from_mesh(geom)
        bm.transform(eo.matrix_world)
        bm.normal_update()
        bm.verts.ensure_lookup_table()
        if bm.verts:
            idx=sample if sample is not None else 0
            if not 0<=idx<len(bm.verts):raise IndexError(obj.name+' invalid evaluated vertex index')
            state['point_world']=vec(bm.verts[idx].co)
        boundary=sum(e.is_boundary for e in bm.edges)
        fan=sum(len(e.link_faces)>2 for e in bm.edges)
        flipped=sum(e.is_manifold and not e.is_contiguous for e in bm.edges)
        loose=sum(e.is_wire for e in bm.edges)
        state.update(vertices=len(bm.verts), faces=len(bm.faces), open_edges=boundary,
                     loose_edges=loose, extra_faces_on_edges=fan, inconsistent_edges=flipped,
                     isolated_vertices=sum(not v.link_edges for v in bm.verts),
                     tiny_faces=sum(f.calc_area()<=epsilon**2 for f in bm.faces),
                     tiny_edges=sum(e.calc_length()<=epsilon for e in bm.edges))
        if bm.faces and not any([boundary,fan,loose,flipped]):
            state['signed_volume']=round(bm.calc_volume(signed=True),9)
        tree=BVHTree.FromBMesh(bm) if need_tree and bm.faces else None
        return state,tree
    finally:
        bm.free()
        eo.to_mesh_clear()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scene')
    p.add_argument('--object',action='append',default=[])
    p.add_argument('--pair',nargs=2,action='append',default=[])
    p.add_argument('--frames',nargs='+',type=int)
    p.add_argument('--vertex',type=int)
    p.add_argument('--epsilon',type=float,default=1e-6)
    p.add_argument('--report',type=Path)
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    if not bpy.app.background or not bpy.data.filepath:
        raise RuntimeError('Run on a saved file in background mode')
    if a.epsilon<0:raise ValueError('Specify a nonnegative tolerance in world units')
    s=bpy.data.scenes[a.scene] if a.scene else bpy.context.scene
    bpy.context.window.scene=s
    targets=set(a.object)
    pair_names={key for pair in a.pair for key in pair}
    targets.update(pair_names)
    if not targets:
        targets={o.name for o in s.objects if o.type=='MESH' and o.name in bpy.context.view_layer.objects}
    if not targets:raise ValueError('No meshes in active view layer. Use --object for other object types')
    report={'scene':s.name,'frames':{}}
    for fr in a.frames or [s.frame_current]:
        s.frame_set(fr)
        deps=bpy.context.evaluated_depsgraph_get()
        info={}; trees={}; pairs=[]
        for name in sorted(targets):
            if name not in bpy.context.view_layer.objects:raise ValueError(name+' not in active view layer')
            info[name],tree=analyse(s.objects[name],deps,name in pair_names,a.epsilon,a.vertex)
            if tree is not None:trees[name]=tree
        for left,right in a.pair:
            if left==right or left not in trees or right not in trees:
                raise ValueError('Each pair requires distinct evaluated surfaces')
            pairs.append([left,right,len(trees[left].overlap(trees[right]))])
        report['frames'][fr]={'objects':info,'surface_pairs':pairs}
        flagged=[name for name,row in info.items() if any(row.get(k,0)>0 for k in
                    ['extra_faces_on_edges','isolated_vertices','inconsistent_edges','tiny_faces',
                     'loose_edges','tiny_edges','open_edges']) or row.get('signed_volume',0)<0]
        print('FRAME',fr,'objects',len(info),'review',len(flagged),flagged[:12],'possible contact',pairs)
        if len(info)<=5:print(json.dumps(info,ensure_ascii=False))
    if a.report:
        a.report.parent.mkdir(parents=True,exist_ok=True)
        with a.report.open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=1)


if __name__=='__main__':
    main()
