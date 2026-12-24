"""Pieces for the scrolling mock-up: python blender/render_moves.py green|layers|turn OUT_DIR SAMPLES [first last]"""
import sys,os,math
R=os.path.dirname(os.path.abspath(__file__))+'/';sys.path.insert(0,R)
mode,out,samples=sys.argv[1],sys.argv[2],int(sys.argv[3])
which={'turn':'spot','layers':'tires','green':'light'}[mode]
import bpy
from mathutils import Matrix,Vector
keep=sys.argv[:]
ns={'__file__':R+'x.py','__name__':'x'}
def load(name,stop):
    s=open(R+name).read();sys.argv=['x','--','/tmp/x'];exec(compile(s[:s.rindex(stop)],name,'exec'),ns)
aim,off,lens,res=Vector((0,0,.5)),Vector((2,3,.6)),60,(1300,1100)
if which in('spot','drone'):
    load('render_c4is.py','\nmain()')
    ns['clear']();M=ns['materials']()
    if which=='spot':
        root,head,legs=ns['build_spot'](M)
        for sx,sy,th,sh in legs:
            ns['set_leg'](th,sh,sx,sy,-0.02+(.05 if sx*sy>0 else -.05),.032-ns['HIP_Z'],lambda o:0)
        head.matrix_local=ns['at'](*ns['HEAD'])@Matrix.Rotation(.1,4,'X')
        aim,off,lens,res=(Vector((0,.06,.47)),Vector((2.5,2.6,.45)),100,(1500,1500)) if out.endswith('spot.png') else (Vector((0,.12,.46)),Vector((-.95,2.7,.22)),76,(1200,1500))
    else:
        root,props=ns['build_drone'](M)
        for k,(o,x,y,w) in enumerate(props): o.matrix_local=ns['at'](x,y,0)@Matrix.Rotation(.7*k,4,'Z')
        aim,off,lens,res=Vector((0,0,-.03)),Vector((1.5,2.0,.95)),62,(1500,900)
elif which=='tires':
    load('render_warehouse.py','\nos.makedirs(OUT')
    ns['clear']()
    sh=ns['shader'];M={"rubber":sh("rubber",(.02,.02,.022),.6,vary=.3),"paper":sh("paper",(.8,.8,.77),.6),"ink":sh("ink",(.02,.02,.02),.6),"wood":sh("wood",(.5,.33,.18),.75,noise=.28,scale=9,bump=.3)}
    t=[ns['tire_mesh'](M,False),ns['tire_mesh'](M,True)];ns['put'](ns['pallet_mesh'](M),0,0,0,.1)
    stack=[o for o in bpy.data.objects]
    for k in range(5): ns['put'](t[k!=2],.01*math.sin(k*2),.01*math.cos(k*3),.142+k*.233,1.05+.35*math.sin(k*2.3))
    aim,off,lens,res=Vector((0,0,.66)),Vector((1.9,3.3,1.3)),62,(1000,1200)
elif which=='light':
    load('render_c4is.py','\nmain()')
    ns['clear']();M=ns['materials']();real,simple=__import__('robots').real,__import__('robots').simple
    M['yel']=real('yel',(.62,.33,.02),.5,vary=.12,grain=.3,wear=(.12,.1,.08),amount=.5,dust=.1)
    G=mode=='green'
    M['offr'],M['offy'],M['offg']=(simple(n,c,.25,coat=.5) for n,c in(('offr',(.09,.006,.005)),('offy',(.12,.06,.004)),('offg',(.004,.06,.035))))
    if G: M['offg']=simple('ong',(.03,.62,.24),.3,glow=2.2,coat=.4)
    Part,lathe,T,at=ns['Part'],__import__('parts').lathe,__import__('robots').Turned,ns['at'];FF=__import__('robots').FACE_FRONT
    p=Part('light')
    with T(p,FF):
        p.box(-.3,.3,-.12,1.12,-.02,0,'molded',corner=.05)
        p.box(-.18,.18,0,1.0,-.16,.03,'yel',bevel=.012,corner=.03)
        for k,m in enumerate(('offg','offy','offr')):
            z=.18+k*.32
            with T(p,at(0,z,0)):
                lathe(p,0,0,[(.142,.03,'yel'),(.142,.05,'yel'),(.128,.052,'yel'),(.126,.036,m),(.1,.05,m),(.06,.062,m),(.001,.066,m)],n=64)
                n=40;sl=p.slot('yel')
                a0,a1=math.radians(-25),math.radians(205)
                ring=[]
                for i in range(n+1):
                    a=a0+(a1-a0)*i/n;c,s=math.cos(a),math.sin(a);d=.05+.2*max(.25,(s+.45)/1.45)
                    ring.append([p.bm.verts.new((r*c,r*s,zz)) for r,zz in((.142,.04),(.146,d),(.136,d),(.132,.045))])
                for u,v in zip(ring,ring[1:]):
                    for j in range(4): p.bm.faces.new((u[j],u[(j+1)%4],v[(j+1)%4],v[j])).material_index=sl
                for e in(ring[0],ring[-1]): p.bm.faces.new(e).material_index=sl
    p.disc(0,-.08,.03,1.0,1.35,'metal')
    ns['finish'](p,M)
    aim,off,lens,res=Vector((0,0,.55)),Vector((1.3,3.4,.1)),62,(900,1200)
sc=bpy.context.scene
def lamp(e,w,h,at,c=(1,1,1)):
    d=bpy.data.lights.new('l','AREA');d.energy,d.shape,d.size,d.size_y,d.color=e,'RECTANGLE',w,h,c
    o=bpy.data.objects.new('l',d);a=aim+Vector(at);o.matrix_world=Matrix.Translation(a)@(aim-a).to_track_quat('-Z','Y').to_matrix().to_4x4();sc.collection.objects.link(o)
lamp(230,2.4,1.8,(2.4,1.0,2.8),(1,.97,.92));lamp(90,1.2,2.4,(3.2,-1.6,.8));lamp(120,2.6,1.2,(-2.4,-1.4,2.2),(.92,.96,1));lamp(60,2,2,(-1.6,3.2,1))
sc.world=sc.world or bpy.data.worlds.new('w');sc.world.use_nodes=True
b=next(n for n in sc.world.node_tree.nodes if n.type=='BACKGROUND');b.inputs[0].default_value,b.inputs[1].default_value=(.9,.93,1,1),.45
cam=bpy.data.objects.new('c',bpy.data.cameras.new('c'));sc.collection.objects.link(cam);sc.camera=cam
e=aim+off;cam.matrix_world=Matrix.Translation(e)@(aim-e).to_track_quat('-Z','Y').to_matrix().to_4x4();cam.data.lens=lens
r=sc.render;r.engine='CYCLES';sc.cycles.samples,sc.cycles.use_denoising=samples,True;sc.cycles.max_bounces=5
r.film_transparent=True;r.resolution_x,r.resolution_y=res;r.image_settings.file_format='PNG';r.image_settings.color_mode='RGBA'
sc.view_settings.view_transform,sc.view_settings.look='AgX','AgX - Medium High Contrast';sc.view_settings.exposure=.35
def shot(n):
    r.filepath=os.path.join(os.path.abspath(out),n+'.png');bpy.ops.render.render(write_still=True)
def look(e,l):
    cam.matrix_world=Matrix.Translation(e)@(aim-e).to_track_quat('-Z','Y').to_matrix().to_4x4();cam.data.lens=l
os.makedirs(out,exist_ok=True);r.use_persistent_data=True
if mode=='green': shot('green')
elif mode=='layers':
    obs=[o for o in bpy.data.objects if o.type=='MESH'];pal=[o for o in obs if o.name.startswith('pallet')];ti=sorted((o for o in obs if not o.name.startswith('pallet')),key=lambda o:o.matrix_world.translation.z)
    for n,on in [('pallet',pal)]+[(f'tire{i}',[o]) for i,o in enumerate(ti)]:
        for o in obs: o.hide_render=o not in on
        shot(n)
else:
    aim=Vector((0,.06,.46));r.resolution_x,r.resolution_y=880,960
    a,b=int(keep[4]),int(keep[5])
    for i in range(a,b):
        u=i/19;g=math.radians(20+u*92);look(aim+Vector((math.cos(g)*3.5,math.sin(g)*3.5,.5-.2*u)),88);shot(f'{i:02d}')
