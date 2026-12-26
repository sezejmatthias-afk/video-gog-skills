"""Editable PBR starting points. Import in Blender with runpy, then call make('jade').
The surface scale is in local object coordinates. Set scale to the inverse of object size.
"""
import bpy

# Hex palette values are sRGB, node values are linear.
PRESETS={
    'steel': ('01 拉丝钢',('374956','8396A3','DEEAEE'),.94,.265),
    'bronze': ('02 陈铜',('25675B','8F5931','F0BE70'),.83,.38),
    'jade': ('03 青玉',('054039','23A88C','D6F3D8'),.055,.226),
    'glass': ('04 浅青玻璃',('54898E','C4F3F4','FFFFFF'),0,.049),
    'fabric': ('05 靛蓝织物',('0D1D34','234574','5981AB'),0,.69),
    'wood': ('06 胡桃木',('341A10','854426','CA8B56'),0,.42),
    'skin': ('07 暖调皮肤基底',('874331','C68262','F2B991'),0,.49),
    'lacquer': ('08 朱红大漆',('440703','8D100E','D52F13'),.035,.28),
}


def linear(hexstr):
    s=hexstr.strip().lstrip('#')
    if len(s)!=6:raise ValueError('Use a 6-digit sRGB hex string')
    def norm(x):
        f=int(x,16)/255
        return f/12.92 if f<=.04045 else ((f+.055)/1.055)**2.4
    return tuple(norm(s[i:i+2]) for i in (0,2,4))+(1.,)


def make(kind, name=None, palette=None, scale=1.0):
    title,defaults,metal,rough=PRESETS[kind]
    if scale<=0:raise ValueError('Positive texture scale required')
    colors=[linear(c) for c in (palette or defaults)]
    if len(colors)!=3:raise ValueError('Give three colors for low, medium and high values')
    mat=bpy.data.materials.new(name or title)
    if not mat.node_tree:mat.use_nodes=True
    mat.diffuse_color=colors[1];mat.metallic=metal;mat.roughness=rough
    tree=mat.node_tree
    tree.nodes.clear()
    link=tree.links.new

    def node(kind,x,y,label,w=180):
        n=tree.nodes.new('ShaderNode'+kind)
        n.location=(x,y);n.label=label;n.width=w
        return n

    def connect(node,key,v):
        if isinstance(v,bpy.types.NodeSocket):link(v,node.inputs[key])
        else:node.inputs[key].default_value=v

    def noise(x,y,label,size,detail,warp=0,factor=(1,1,1)):
        vec=node('VectorMath',x-240,y,'局部比例')
        vec.operation='MULTIPLY'
        connect(vec,0,coords)
        connect(vec,1,tuple(i*scale for i in factor))
        tex=node('TexNoise',x,y,label)
        connect(tex,'Vector',vec.outputs[0])
        for key,v in [('Scale',size),('Detail',detail),('Roughness',.55),('Distortion',warp)]:
            connect(tex,key,v)
        return tex.outputs[0]

    def blend(a,b,f,x,y,label,mode='MIX'):
        n=node('MixRGB',x,y,label);n.blend_type=mode
        for j,v in enumerate((f,a,b)):connect(n,j,v)
        return n.outputs[0]

    def gradient(src,stops,x,y,label):
        n=node('ValToRGB',x,y,label,255)
        cr=n.color_ramp
        cr.elements.remove(cr.elements[1])
        for i,(t,c) in enumerate(stops):
            e=cr.elements.new(t) if i else cr.elements[0]
            e.position=t
            e.color=(c,c,c,1) if isinstance(c,(float,int)) else c
        connect(n,0,src)
        return n.outputs[0]

    surface=node('BsdfPrincipled',540,515,title,250)
    out=node('OutputMaterial',905,515,'表面输出')
    link(surface.outputs[0],out.inputs['Surface'])
    def setin(key,val):
        if surface.inputs.get(key) is not None:connect(surface,key,val)
    setin('Metallic',metal);setin('Roughness',rough)
    setin('Base Color',colors[1])
    if kind=='glass':
        setin('Transmission Weight',1.)
        setin('IOR',1.48)
        setin('Base Color',colors[2])
        absorb=node('VolumeAbsorption',535,-380,'玻璃厚度与吸色')
        connect(absorb,'Color',colors[1]);connect(absorb,'Density',.85*scale)
        link(absorb.outputs[0],out.inputs['Volume'])
        return mat
    coords=node('TexCoord',-1560,320,'物体局部坐标').outputs['Object']
    # Macro color, microstructure and bump distance are independent.
    params={
        'steel':(4,0.7,(1,.6,1),114,(.023,1,1),.003,.24),
        'bronze':(3.3,.43,(1,1,1),64,(1,1,1),.008,.34),
        'jade':(2,.68,(1,.73,1),10,(1,.45,1),.0012,.08),
        'fabric':(3.8,.27,(1,1,1),107,(1,1,1),.01,.47),
        'wood':(3.7,.9,(.23,1,1),56,(.048,1,1),.006,.28),
        'skin':(4,.24,(1,1,1),91,(1,1,1),.004,.24),
        'lacquer':(2.5,.85,(1,1,.38),136,(1.0,.25,.21),.002,.105)
    }
    size,warp,direction,micro,fine,distance,strength=params[kind]
    macro=noise(-1040,735,'底色变化',size,5,warp,direction)
    microtex=noise(-1040,196,'纤维或颗粒',micro,2,.14,fine)
    weights={'bronze':.29,'jade':.33,'steel':.73,'wood':.45}
    tone=blend(macro,microtex,weights.get(kind,.28),-650,680,'色调层次')
    height=microtex
    levels=[.23,.5,.78]
    if kind=='steel':
        setin('Anisotropic',.52)
        tangent=node('VectorTransform',61,-535,'拉丝轴')
        tangent.vector_type='VECTOR'
        tangent.convert_from='OBJECT';tangent.convert_to='WORLD'
        connect(tangent,'Vector',(1,0,0));setin('Tangent',tangent.outputs['Vector'])
    elif kind=='bronze':
        levels=[.333,.46,.691]
        setin('Coat Weight',.09)
        height=blend(microtex,macro,.43,-509,-198,'表面侵蚀')
    elif kind=='jade':
        setin('Subsurface Weight',.33);setin('Subsurface Scale',.127/scale)
        setin('Subsurface Radius',(.39,1,.68));setin('IOR',1.54)
        setin('Coat Weight',.56);setin('Coat Roughness',.116)
        levels=[.309,.512,.667]
    elif kind=='fabric':
        waves=[]
        for axis,x in [('X',-1240),('Z',-972)]:
            n=node('TexWave',x,-281,'经线' if axis=='X' else '纬线')
            n.wave_type='BANDS';n.bands_direction=axis
            connect(n,'Vector',coords);connect(n,'Scale',11.5*scale)
            connect(n,'Distortion',.29);connect(n,'Detail',2.)
            waves.append(n.outputs['Fac'])
        weave=blend(*waves,1.,-675,-288,'经纬起伏','MULTIPLY')
        height=blend(weave,microtex,.32,-410,-266,'捻纱')
        tone=blend(tone,height,.43,-408,680,'丝线重叠')
        levels=[.14,.402,.74]
        setin('Sheen Weight',.46);setin('Sheen Tint',colors[2]);setin('Specular IOR Level',.23)
    elif kind=='wood':
        n=node('TexWave',-951,-266,'弯曲年轮')
        n.wave_type='RINGS';n.rings_direction='X'
        connect(n,'Vector',coords);connect(n,'Scale',4.25*scale)
        connect(n,'Distortion',7.5);connect(n,'Detail Scale',1.28);connect(n,'Detail',4.)
        tone=blend(tone,n.outputs['Fac'],.295,-403,655,'年轮与导管')
        height=blend(microtex,n.outputs['Fac'],.22,-424,-268,'木纹压痕')
        setin('Coat Weight',.2);setin('Coat Roughness',.295)
    elif kind=='skin':
        setin('Subsurface Weight',.39)
        setin('Subsurface Radius',(1.,.4,.23));setin('Subsurface Scale',.046/scale)
        setin('Specular IOR Level',.32)
        levels=[.11,.5,.89]
    elif kind=='lacquer':
        setin('Coat Weight',.88);setin('Coat Roughness',.103)
    base=gradient(tone,list(zip(levels,colors)),-79,676,'色板 · 阴影 / 主色 / 亮部')
    setin('Base Color',base)
    gloss=gradient(tone,[(.29,rough+.114),(.57,rough),(.75,max(.09,rough-.061))],-79,326,'粗糙变化')
    setin('Roughness',gloss)
    bump=node('Bump',95,-111,'微表面')
    connect(bump,'Strength',strength);connect(bump,'Distance',distance/scale);connect(bump,'Height',height)
    setin('Normal',bump.outputs[0])
    return mat
