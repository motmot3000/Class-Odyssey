"""Modular Noa/Mila wardrobe on the game's base bodies.

The first build imported the credited source archives (neutral_link.py, then
characters() below for the faces and hair). Those archives are not part of the
repository, so assets/wardrobe/wardrobe.blend is the source scene. Running this
script on it poses the source rig like the game (arms lowered 82° from T,
elbows 8°, fingers 10°), gives Mila the game's female torso (refit_female_base),
refits every garment and accessory to each body and exports one static scene:

    flatpak run --cwd="$PWD" org.blender.Blender -b "$PWD/assets/wardrobe/wardrobe.blend" \
        --factory-startup --python-exit-code 1 --python "$PWD/tools/blender/wardrobe.py"

WARDROBE_OUT writes elsewhere; SKIP_WARDROBE_PORTRAITS skips the Cycles portraits.
Visible meshes carry wardrobe_slot / wardrobe_variant ('|' separates several
variants). wardrobe_persona marks a piece fitted to one body only;
wardrobe_outfit limits a backpack fit to the outfits it rests on.
"""
import bpy
import bmesh
import hashlib
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from mathutils import Vector, Matrix, Quaternion
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import neutral_link as neutral
from refit_female_base import rebuild_torso, torso_point, upper_body_balance

OUT=Path(os.environ.get('WARDROBE_OUT',neutral.ROOT/'assets'/'wardrobe'))
SCENE='Class Odyssey • Noa & Mila wardrobe'
TAGGED='Wardrobe • tagged modular pieces'
FITTING='Wardrobe • fitting surfaces'
OUTFITS='base|explorer|traveller'
BACK_FITS={'close':'base|traveller','vest':'explorer'}
ARM_GROUPS=('Arm_','Elbow_','Wrist','Finger_')
EXPORTED=('wardrobe_slot','wardrobe_variant','wardrobe_persona','wardrobe_outfit','wardrobe_outfit_tints','source_credit')
TINTS={'explorer':{'name':'Explorer • cream undershirt','color':'#D2CDBC','roughness':.92},
       'traveller':{'name':'Traveller • clay jacket','color':'#8B6952','roughness':.88}}
SHIRT_HALF=.0015
VEST=(.0065,.004)
Z_HEM=.982
BELT=(.936,.962)
PACK=(.120,.060,.135,1.170)
STRAP_PATH=[(.078,.10,1.335),(.100,.07,1.395),(.118,.02,1.43),(.124,-.04,1.41),(.124,-.10,1.34),(.125,-.13,1.24),(.130,-.118,1.105),(.156,-.035,1.058),(.125,.06,1.05)]
collection=None
materials={}


def tag(obj,slot,value):
    obj['wardrobe_slot']=slot;obj['wardrobe_variant']=value
    for c in list(obj.users_collection): c.objects.unlink(obj)
    collection.objects.link(obj)
    return obj


def mat(name,color,rough=.8,metal=0):
    m=bpy.data.materials.get(name) or neutral.material(name,color=color,roughness=rough)
    shader=m.node_tree.nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value=(*neutral.linear(color),1);m.diffuse_color=(*neutral.linear(color),1)
    shader.inputs['Roughness'].default_value=rough;shader.inputs['Metallic'].default_value=metal
    materials[name]=m
    return m


def mesh(name,vertices,faces,material,slot,value,sub=0):
    data=bpy.data.meshes.new(name);data.from_pydata(vertices,[],faces);data.update()
    obj=bpy.data.objects.new(name,data);collection.objects.link(obj);obj.data.materials.append(material)
    for p in data.polygons:p.use_smooth=True
    if sub:
        modifier=obj.modifiers.new('Soft sculpted surface','SUBSURF');modifier.levels=modifier.render_levels=sub
    return tag(obj,slot,value)


def ell(name,loc,size,material,slot,value):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24,ring_count=16,location=loc)
    obj=bpy.context.object;obj.name=name;obj.scale=size;obj.data.materials.append(material)
    for p in obj.data.polygons:p.use_smooth=True
    return tag(obj,slot,value)


def lock(name,points,widths,depths,material,value):
    pts=[Vector(p) for p in points];vertices=[];count=16
    for j,p in enumerate(pts):
        tangent=(pts[min(j+1,len(pts)-1)]-pts[max(0,j-1)]).normalized()
        side=tangent.cross(Vector((0,-1,0))).normalized();depth=tangent.cross(side).normalized()
        for i in range(count):
            a=i*math.tau/count
            vertices.append(p+side*math.cos(a)*widths[j]+depth*math.sin(a)*depths[j])
    faces=[tuple(reversed(range(count)))]
    faces +=[(j*count+i,j*count+(i+1)%count,(j+1)*count+(i+1)%count,(j+1)*count+i) for j in range(len(pts)-1) for i in range(count)]
    faces.append(tuple((len(pts)-1)*count+i for i in range(count)))
    return mesh(name,vertices,faces,material,'gender',value,2)


def bob_back(hairmat):
    rows=[(1.679,.100,.111),(1.61,.117,.141),(1.53,.127,.142),(1.455,.123,.131),(1.40,.109,.112),(1.385,.090,.095)]
    vertices=[];n=25
    for j,(z,rx,ry) in enumerate(rows):
        for i in range(n):
            a=i*math.pi/(n-1)
            wave=.0015*math.sin(a*6)*j/(len(rows)-1)
            vertices.append(((rx+wave)*math.cos(a),.004+(ry+wave)*math.sin(a),z+.006*math.cos(a*2)*j/(len(rows)-1)))
    obj=mesh('Mila • smooth bob back',vertices,[(j*n+i,(j+1)*n+i,(j+1)*n+i+1,j*n+i+1) for j in range(len(rows)-1) for i in range(n-1)],hairmat,'gender','female',2)
    solid=obj.modifiers.new('Hair shell thickness','SOLIDIFY');solid.thickness=.010
    return obj


def characters():
    """Historical first pass on the imported source: faces, ears and hair."""
    global collection
    scene=bpy.context.scene;scene.name=SCENE
    OUT.mkdir(parents=True,exist_ok=True)
    collection=bpy.data.collections.new(TAGGED);scene.collection.children.link(collection)
    for obj in list(neutral.character.objects):
        if obj.name in ['Hair_1__Mt_Hair','Hairband__Mt_Hairband']:
            bpy.data.objects.remove(obj,do_unlink=True)
        elif obj.type=='ARMATURE':
            tag(obj,'core','all')
        elif obj.name.startswith(('Face__','Eye_','Eyelashes__')):
            tag(obj,'gender','male')
        elif obj.name.startswith('Plain shirt'):
            tag(obj,'outfit','base')
        else:
            tag(obj,'core','all')
    heads=[obj for obj in collection.objects if obj.get('wardrobe_slot')=='gender']
    for original in heads:
        female=original.copy();female.data=original.data.copy();female.name='Mila • '+original.name;collection.objects.link(female);tag(female,'gender','female')
        for obj,gender in [(original,'male'),(female,'female')]:
            matrix=obj.matrix_world.copy();inverse=matrix.inverted()
            for vertex in obj.data.vertices:
                co=matrix @ vertex.co
                if abs(co.x)>.105 and co.z<1.66:
                    sign=1 if co.x>0 else -1
                    co.x=sign*(.105+(abs(co.x)-.105)*.55)
                co.x*=1.04 if gender=='male' else .98
                if co.z<1.56:
                    co.z+=(.010 if gender=='male' else .012)*max(0,min(1,(1.56-co.z)/.10))
                vertex.co=inverse @ co
            obj.data.update()
            if obj.name.startswith('Eye_') or 'Eye_' in obj.name:
                side='left' if 'Eye_L' in obj.name else 'right'
                persona='noa' if gender=='male' else 'mila'
                obj.data.materials.clear();obj.data.materials.append(neutral.material(persona+' • '+side+' iris',texture='eye-'+side+'-'+persona,roughness=.42))
            elif obj.name.startswith('Face__') or 'Face__' in obj.name:
                persona='noa' if gender=='male' else 'mila'
                obj.data.materials.clear();obj.data.materials.append(neutral.material(persona+' • facial palette',texture='head-'+persona,roughness=.82))
    brown=mat('Noa • chestnut hair','#594432',.72)
    auburn=mat('Mila • warm auburn hair','#734938',.73)
    for gender,hairmat in [('male',brown),('female',auburn)]:
        neckmat=materials.get('Face • soft neck transition') or mat('Face • soft neck transition','#BB916F',.86)
        ell(gender+' • jaw to neck transition',(0,-.043,1.49),(.063 if gender=='male' else .059,.050,.026),neckmat,'gender',gender)
        vertices=[];n=48;rows=13
        for j in range(rows):
            t=j/(rows-1)
            for i in range(n):
                a=i*math.tau/n
                end=1.64+(.49 if gender=='male' else .67)*math.sin(a)
                theta=.005+(end-.005)*t
                vertices.append((.111*math.sin(theta)*math.cos(a),-.019+.146*math.sin(theta)*math.sin(a),1.63+.138*math.cos(theta)))
        mesh(gender+' • fitted hair crown',vertices,[(j*n+i,(j+1)*n+i,(j+1)*n+(i+1)%n,j*n+(i+1)%n) for j in range(rows-1) for i in range(n)],hairmat,'gender',gender,1)
        if gender=='male':
            for i in range(6):
                u=i/5
                lock('Noa • swept lock '+str(i),[(.059-u*.012,-.013,1.743),(.025-u*.025,-.100,1.754),(-.025-u*.044,-.143,1.690),(-.077-u*.015,-.126,1.635+u*.012)],[.01,.024,.025,.001],[.008,.014,.015,.001],hairmat,gender)
            for sign in (-1,1):
                lock('Noa • short temple '+str(sign),[(sign*.094,-.044,1.678),(sign*.105,-.083,1.615),(sign*.089,-.096,1.565)],[.021,.026,.001],[.014,.013,.001],hairmat,gender)
        else:
            for sign in (-1,1):
                lock('Mila • cheek framing lock '+str(sign),[(sign*.069,-.017,1.743),(sign*.096,-.102,1.694),(sign*.113,-.112,1.567),(sign*.116,-.047,1.458),(sign*.094,-.022,1.414)],[.015,.034,.029,.023,.001],[.013,.018,.018,.015,.001],hairmat,gender)
            bob_back(hairmat)
            for i in range(4):
                u=i/3
                lock('Mila • parted fringe '+str(i),[(.027-u*.026,-.02,1.754),(-.010-u*.037,-.118,1.733),(-.065-u*.02,-.144,1.643+u*.016)],[.013,.027,.001],[.009,.014,.001],hairmat,gender)
    print('Distinct faces and authored hairstyles ready.')


# Game pose and fitting surfaces ------------------------------------------------

def game_pose(rig):
    """The characters-base contract: arms 82° from T, elbows 8°, fingers 10°/9°."""
    def turn(name,axis,angle):
        bone=rig.pose.bones[name]
        frame=rig.matrix_world.to_3x3() @ bone.matrix.to_3x3()
        bone.rotation_mode='QUATERNION';bone.rotation_quaternion=Quaternion((frame.inverted() @ Vector(axis)).normalized(),angle)
        bpy.context.view_layer.update()
    for bone in rig.pose.bones:
        bone.rotation_mode='QUATERNION';bone.rotation_quaternion=Quaternion((1,0,0,0))
    bpy.context.view_layer.update()
    for suffix,sign in [('L',1),('R',-1)]:
        turn('Arm_1_'+suffix,(0,1,0),math.radians(82)*sign)
        turn('Arm_2_'+suffix,(1,0,0),math.radians(-8))
        wrist=rig.matrix_world @ rig.pose.bones['Wrist_'+suffix].head
        knuckle=rig.matrix_world @ rig.pose.bones['Finger_C_1_'+suffix].head
        axis=(knuckle-wrist).normalized().cross(Vector((-sign,0,0))).normalized()
        for letter in 'BCDE':
            for joint,amount in [('1',10),('2',9)]:
                turn('Finger_'+letter+'_'+joint+'_'+suffix,axis,math.radians(amount))


def generated(obj,persona=None):
    obj['wardrobe_generated']=True
    if persona:obj['wardrobe_persona']=persona
    return obj


def world_mesh(obj,name=None):
    """Evaluated mesh of obj, in world coordinates."""
    deps=bpy.context.evaluated_depsgraph_get()
    data=bpy.data.meshes.new_from_object(obj.evaluated_get(deps),preserve_all_data_layers=True,depsgraph=deps)
    data.transform(obj.matrix_world)
    if name:data.name=name
    return data


def baked(obj,name):
    """Static copy of an evaluated object, transform applied."""
    clone=bpy.data.objects.new(name,world_mesh(obj,name))
    for key in obj.keys():
        if key.startswith('wardrobe_') or key=='source_credit':clone[key]=obj[key]
    return clone


class Surface:
    """World-space BVH of static meshes, queried with rays."""

    def __init__(self,*meshes):
        vertices=[];polygons=[]
        for data in meshes:
            base=len(vertices)
            vertices+=[v.co.copy() for v in data.vertices]
            polygons+=[tuple(base+i for i in p.vertices) for p in data.polygons]
        self.tree=BVHTree.FromPolygons(vertices,polygons)

    def ray(self,origin,direction,distance=3.0):
        direction=Vector(direction).normalized()
        hit,normal,_,_=self.tree.ray_cast(Vector(origin),direction,distance)
        if hit is None:return None,None
        return hit,(normal if normal.dot(direction)>0 else -normal)

    def axis(self,z):
        front,_=self.ray((0,-1,z),(0,1,0));back,_=self.ray((0,1,z),(0,-1,0))
        return Vector((0,(front.y+back.y)/2,z))

    def around(self,a,z):
        return self.ray(self.axis(z),(math.cos(a),math.sin(a),0))

    def front(self,x,z):
        hit,normal=self.ray((x,-1,z),(0,1,0))
        return hit,-normal


class ShellMap:
    """Carries a piece worn by Noa onto Mila through two fitting surfaces of
    identical topology: same triangle, same barycentric point, same height
    along the surface normal."""

    def __init__(self,source,target):
        self.source=[v.co.copy() for v in source.vertices];self.target=[v.co.copy() for v in target.vertices]
        self.tris=[]
        for polygon in source.polygons:
            vs=list(polygon.vertices)
            self.tris+=[(vs[0],vs[i],vs[i+1]) for i in range(1,len(vs)-1)]
        self.tree=BVHTree.FromPolygons(self.source,self.tris)

    def __call__(self,q):
        loc,_,index,_=self.tree.find_nearest(q)
        a,b,c=(self.source[i] for i in self.tris[index]);A,B,C=(self.target[i] for i in self.tris[index])
        n0=(b-a).cross(c-a);area=n0.length;n0.normalize()
        wa=(b-loc).cross(c-loc).dot(n0)/area;wb=(c-loc).cross(a-loc).dot(n0)/area
        n1=(B-A).cross(C-A).normalized()
        offset=q-loc;height=offset.dot(n0)
        return A*wa+B*wb+C*(1-wa-wb)+n1*height+(offset-n0*height)


def transfer(obj,shell,name):
    """Mila's copy of one of Noa's fitted pieces; one shared piece where both bodies agree."""
    data=world_mesh(obj,name);moved=0.0
    for vertex in data.vertices:
        q=shell(vertex.co);moved=max(moved,(q-vertex.co).length);vertex.co=q
    if moved<1e-6:
        bpy.data.meshes.remove(data)
        if 'wardrobe_persona' in obj:del obj['wardrobe_persona']
        return obj
    data.update()
    clone=bpy.data.objects.new(name,data)
    for key in obj.keys():
        if key.startswith('wardrobe_'):clone[key]=obj[key]
    if any(m.type=='WEIGHTED_NORMAL' for m in obj.modifiers):clone.modifiers.new('Weighted normals','WEIGHTED_NORMAL')
    return generated(tag(clone,obj['wardrobe_slot'],obj['wardrobe_variant']),'female')


def female_layer(data,reference):
    """The game's torso field (refit_female_base) applied to a layer worn over
    Noa's shirt, keeping its signed depth in front of that shirt."""
    for vertex in data.vertices:
        p=vertex.co.copy();depth=0.0
        if 1.01<p.z<1.445 and abs(p.x)<.205 and p.y<-.018:
            hit,_=reference.ray((p.x,-.5,p.z),(0,1,0),1.0)
            if hit is not None:depth=p.y-hit.y
        vertex.co=upper_body_balance(torso_point(p,True,depth))
    data.update()


def female_shirt(obj):
    """Mila's shirt: the game's garment torso field, as in rebuild_torso(garment=True),
    on a lighter subdivision of the torso (1.6 cm instead of 1 cm)."""
    bm=bmesh.new();bm.from_mesh(obj.data)
    for _ in range(2):
        edges=[e for e in bm.edges if e.calc_length()>.016 and all(1.005<v.co.z<1.445 and abs(v.co.x)<.205 for v in e.verts)]
        if not edges:break
        bmesh.ops.subdivide_edges(bm,edges=edges,cuts=1,use_grid_fill=True)
    bm.to_mesh(obj.data);bm.free()
    female_layer(obj.data,Surface(obj.data))
    for polygon in obj.data.polygons:polygon.use_smooth=True
    obj['female_torso_revision']='continuous-surface-v1'


def prepare_scene():
    """Keep the wardrobe scene only and drop pieces from earlier fits."""
    global collection
    scene=next(s for s in bpy.data.scenes if any(c.name==TAGGED for c in s.collection.children))
    if bpy.context.window:bpy.context.window.scene=scene
    for other in [s for s in bpy.data.scenes if s!=scene]:bpy.data.scenes.remove(other)
    scene.name=SCENE
    collection=bpy.data.collections[TAGGED]
    legacy=('explorer • shirt layer','traveller • shirt layer','Explorer •','Traveller •','satchel •','lantern •','Satchel •','Lantern •','Backpack •')
    for obj in list(bpy.data.objects):
        if obj.get('wardrobe_generated') or obj.name.startswith(legacy):
            bpy.data.objects.remove(obj,do_unlink=True)
    for old in [c for c in bpy.data.collections if c.name in (FITTING,'Temporary wardrobe web export')]:
        bpy.data.collections.remove(old)
    bpy.data.orphans_purge(do_local_ids=True,do_linked_ids=True,do_recursive=True)
    fitting=bpy.data.collections.new(FITTING);scene.collection.children.link(fitting)
    return fitting


def bodies(fitting):
    rig=bpy.data.objects['Armature']
    game_pose(rig)
    skin=bpy.data.objects['Skin__Mt_Upper_Skin'];shirt=bpy.data.objects['Plain shirt • neutral sage']
    # The fit surface is the shirt's own mid-surface: same cage, same subdivision.
    helper=bpy.data.objects['Wardrobe • outer cotton fit surface']
    helper.modifiers['Soft plain cotton silhouette'].levels=shirt.modifiers['Soft plain cotton silhouette'].levels
    tag(skin,'gender','male')
    shirt.data.materials[0].name='Dye • Base cotton'
    tag(shirt,'outfit',OUTFITS);shirt['wardrobe_persona']='male';shirt['wardrobe_outfit_tints']=TINTS
    mila=baked(skin,'Mila • Skin__Mt_Upper_Skin');rebuild_torso(mila,garment=False)
    generated(tag(mila,'gender','female'))
    mila_shirt=baked(shirt,'Mila • Plain shirt • neutral sage');female_shirt(mila_shirt)
    generated(tag(mila_shirt,'outfit',OUTFITS),'female')
    noa_shirt=world_mesh(shirt,'Noa • posed shirt (fitting)')
    fits=[]
    for name in ('Noa • cotton fit surface','Mila • cotton fit surface'):
        obj=baked(helper,name)
        for key in list(obj.keys()):del obj[key]
        # Denser, same surface: the female field is sampled finely enough for the bust.
        bm=bmesh.new();bm.from_mesh(obj.data)
        bmesh.ops.subdivide_edges(bm,edges=bm.edges[:],cuts=2,use_grid_fill=True)
        bm.to_mesh(obj.data);bm.free()
        fitting.objects.link(generated(obj));fits.append(obj)
    female_layer(fits[1].data,Surface(noa_shirt))
    fitting.hide_render=True
    print('Game pose, Mila torso and fitting surfaces ready:',len(mila.data.polygons),'skin faces,',len(mila_shirt.data.polygons),'shirt faces')
    return {'rig':rig,'skin':skin,'helper':helper,'shirt':shirt,'noa_shirt':noa_shirt,'mila_shirt':mila_shirt,
            'noa_fit':fits[0],'mila_fit':fits[1],'shell':ShellMap(fits[0].data,fits[1].data)}


# Piece builders ------------------------------------------------------------------

def piece(name,vertices,faces,material,slot,value,persona=None,sharp=()):
    data=bpy.data.meshes.new(name);data.from_pydata([tuple(v) for v in vertices],[],faces)
    bm=bmesh.new();bm.from_mesh(data)
    bmesh.ops.recalc_face_normals(bm,faces=bm.faces[:])
    bm.to_mesh(data);bm.free();data.update()
    for polygon in data.polygons:polygon.use_smooth=True
    if sharp:
        keys={tuple(sorted(edge)) for edge in sharp}
        for edge in data.edges:
            if tuple(sorted(edge.vertices)) in keys:edge.use_edge_sharp=True
    data.materials.append(material)
    return generated(tag(bpy.data.objects.new(name,data),slot,value),persona)


def tangents(points,cyclic):
    n=len(points);result=[]
    for i in range(n):
        a,b=(points[i-1],points[(i+1)%n]) if cyclic else (points[max(i-1,0)],points[min(i+1,n-1)])
        result.append((b-a).normalized())
    return result


def clean_path(points,cyclic=False,spacing=0.0):
    pts=[]
    for p in points:
        p=Vector(p)
        if not pts or (p-pts[-1]).length>max(spacing,1e-5):pts.append(p)
    if cyclic and len(pts)>2 and (pts[0]-pts[-1]).length<max(spacing,1e-5):pts.pop()
    return pts


def tube_mesh(points,radius,cyclic=False,sides=8):
    """Untwisted tube (parallel transport) with closed, slightly domed ends."""
    pts=clean_path(points,cyclic);n=len(pts);ts=tangents(pts,cyclic)
    seed=Vector((0,0,1)) if abs(ts[0].z)<.9 else Vector((1,0,0))
    normal=(seed-ts[0]*seed.dot(ts[0])).normalized();frames=[]
    for i,t in enumerate(ts):
        if i:
            normal=ts[i-1].rotation_difference(t) @ normal
            normal=(normal-t*normal.dot(t)).normalized()
        frames.append(normal)
    if cyclic:
        closing=ts[-1].rotation_difference(ts[0]) @ frames[-1]
        twist=math.atan2(closing.cross(frames[0]).dot(ts[0]),closing.dot(frames[0]))
        frames=[Quaternion(ts[i],twist*i/n) @ frames[i] for i in range(n)]
    vertices=[];faces=[]
    for p,t,nrm in zip(pts,ts,frames):
        bi=t.cross(nrm)
        vertices+=[p+(nrm*math.cos(k*math.tau/sides)+bi*math.sin(k*math.tau/sides))*radius for k in range(sides)]
    for i in range(n if cyclic else n-1):
        j=(i+1)%n
        faces+=[(i*sides+k,i*sides+(k+1)%sides,j*sides+(k+1)%sides,j*sides+k) for k in range(sides)]
    if not cyclic:
        start=len(vertices);vertices.append(pts[0]-ts[0]*radius*.45)
        end=len(vertices);vertices.append(pts[-1]+ts[-1]*radius*.45)
        faces+=[(start,(k+1)%sides,k) for k in range(sides)]
        faces+=[(end,(n-1)*sides+k,(n-1)*sides+(k+1)%sides) for k in range(sides)]
    return vertices,faces


def tube(name,points,radius,material,slot,value,persona=None,cyclic=False,sides=8):
    vertices,faces=tube_mesh(points,radius,cyclic,sides)
    return piece(name,vertices,faces,material,slot,value,persona)


def tubes(name,paths,radius,material,slot,value,persona=None,sides=8):
    vertices=[];faces=[]
    for points,cyclic in paths:
        v,f=tube_mesh(points,radius,cyclic,sides);base=len(vertices)
        vertices+=v;faces+=[tuple(base+i for i in face) for face in f]
    return piece(name,vertices,faces,material,slot,value,persona)


def band(name,centres,normals,width,thickness,material,slot,value,persona=None,cyclic=False):
    """Flat strap of rectangular section; its inner face lies on `centres`."""
    pts=list(centres);rows=[]
    for p,t,normal in zip(pts,tangents(pts,cyclic),normals):
        side=t.cross(normal).normalized();up=side.cross(t).normalized()
        rows.append([(p-side*width/2,up),(p+side*width/2,up)])
    return band_rows(name,rows,thickness,material,slot,value,persona,cyclic)


def band_rows(name,rows,thickness,material,slot,value,persona=None,cyclic=False):
    """Strap whose inner face runs through rows of (point, normal) across its
    width; the section is the inner row and the same row lifted by `thickness`."""
    n=len(rows);k=len(rows[0]);ring=2*k;vertices=[]
    for row in rows:
        vertices+=[p for p,_ in row]+[p+normal*thickness for p,normal in reversed(row)]
    faces=[];sharp=[]
    for i in range(n if cyclic else n-1):
        a=i*ring;b=((i+1)%n)*ring
        faces+=[(a+m,a+(m+1)%ring,b+(m+1)%ring,b+m) for m in range(ring)]
        sharp+=[(a+m,b+m) for m in (0,k-1,k,ring-1)]
    if not cyclic:
        for a in (0,(n-1)*ring):
            faces+=[(a+m,a+m+1,a+ring-2-m,a+ring-1-m) for m in range(k-1)]
            sharp+=[(a+m,a+(m+1)%ring) for m in range(ring)]
    return piece(name,vertices,faces,material,slot,value,persona,sharp)


def rounded_box(name,centre,frame,half,radius,material,slot,value,persona=None,segments=3):
    """Bevelled box; the bevel stays below the smallest half size (no collapsed faces)."""
    bm=bmesh.new();bmesh.ops.create_cube(bm,size=2)
    for v in bm.verts:v.co=Vector((v.co.x*half[0],v.co.y*half[1],v.co.z*half[2]))
    bmesh.ops.bevel(bm,geom=bm.verts[:]+bm.edges[:],offset=min(radius,.8*min(half)),offset_type='OFFSET',segments=segments,profile=.5,affect='EDGES',clamp_overlap=True)
    bm.transform(Matrix.Translation(centre) @ frame.to_4x4())
    data=bpy.data.meshes.new(name);bm.to_mesh(data);bm.free()
    for polygon in data.polygons:polygon.use_smooth=True
    data.materials.append(material)
    obj=bpy.data.objects.new(name,data)
    obj.modifiers.new('Weighted normals','WEIGHTED_NORMAL')
    return generated(tag(obj,slot,value),persona)


def oriented_ell(name,centre,frame,size,material,slot,value,persona=None):
    obj=ell(name,centre,size,material,slot,value)
    obj.matrix_world=Matrix.LocRotScale(Vector(centre),frame.to_quaternion(),Vector(size))
    return generated(obj,persona)


def columns(u,n,w):
    return Matrix((u,n,w)).transposed()


def surface_frame(n):
    """Right-handed frame: local y along the outward normal n, local z up."""
    u=n.cross(Vector((0,0,1))).normalized()
    return columns(u,n,u.cross(n).normalized())


def smooth_ring(points,passes=3):
    for _ in range(passes):
        points=[(points[i-1]+points[i]*2+points[(i+1)%len(points)])/4 for i in range(len(points))]
    return points


def catmull(points,step,cyclic=False):
    """Uniform Catmull-Rom through the points, sampled about every `step` metres."""
    pts=[Vector(p) for p in points];out=[];n=len(pts)
    for i in range(n if cyclic else n-1):
        if cyclic:a,b,c,d=pts[i-1],pts[i],pts[(i+1)%n],pts[(i+2)%n]
        else:a,b,c,d=pts[max(i-1,0)],pts[i],pts[i+1],pts[min(i+2,n-1)]
        count=max(1,round((c-b).length/step)) if cyclic else max(2,int((c-b).length/step))
        for k in range(count):
            t=k/count
            out.append(.5*((2*b)+(-a+c)*t+(2*a-5*b+4*c-d)*t*t+(-a+3*b-3*c+d)*t*t*t))
    if not cyclic:out.append(pts[-1])
    return out


def boundary_loops(data):
    bm=bmesh.new();bm.from_mesh(data);bm.normal_update()
    edges=[e for e in bm.edges if e.is_boundary];links={}
    for e in edges:
        for v in e.verts:links.setdefault(v.index,[]).append(e)
    seen=set();loops=[]
    for e in edges:
        if e.index in seen:continue
        start=e.verts[0];v=start;edge=e;loop=[]
        while True:
            seen.add(edge.index);loop.append((v.co.copy(),v.normal.copy()))
            v=edge.other_vert(v)
            following=[x for x in links[v.index] if x.index not in seen]
            if v==start or not following:break
            edge=following[0]
        loops.append(loop)
    bm.free()
    return loops


# Explorer ---------------------------------------------------------------------------

def arm_weight(groups,arm):
    return sum(g.weight for g in groups if g.group in arm)


def waistcoat(fit,teal):
    """Sleeveless open-front waistcoat cut from Noa's shirt cage. The armholes
    drop every face the arms deform or the hanging arm comes close to."""
    rig,shirt,helper=fit['rig'],fit['shirt'],fit['helper']
    data=shirt.data.copy();data.name='Explorer • open waistcoat'
    vest=bpy.data.objects.new(data.name,data)
    for group in shirt.vertex_groups:vest.vertex_groups.new(name=group.name)
    arm={i for i,g in enumerate(shirt.vertex_groups) if g.name.startswith(ARM_GROUPS)}
    for modifier in shirt.modifiers:modifier.show_viewport=modifier.type=='ARMATURE'
    cage=world_mesh(shirt,'Noa • posed shirt cage (fitting)')
    for modifier in shirt.modifiers:modifier.show_viewport=True
    sleeve=world_mesh(helper,'Noa • sleeves (fitting)')
    sleeve_tree=BVHTree.FromPolygons([v.co for v in sleeve.vertices],[tuple(p.vertices) for p in sleeve.polygons
                                     if min(arm_weight(sleeve.vertices[i].groups,arm) for i in p.vertices)>.5])
    crowded=set()
    for polygon in cage.polygons:
        weights=[arm_weight(cage.vertices[i].groups,arm) for i in polygon.vertices]
        near=min(sleeve_tree.find_nearest(cage.vertices[i].co)[3] for i in polygon.vertices)
        if max(weights)>.25 or near<.016:crowded.add(polygon.index)
    matrix=shirt.matrix_world.copy()
    bm=bmesh.new();bm.from_mesh(data);bm.transform(matrix);bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm,geom=[bm.faces[i] for i in crowded],context='FACES')
    bmesh.ops.bisect_plane(bm,geom=bm.verts[:]+bm.edges[:]+bm.faces[:],dist=1e-5,plane_co=(0,0,Z_HEM),plane_no=(0,0,1),clear_inner=True)
    # The neckline stays below the shirt collar, so the binding never meets it.
    bmesh.ops.bisect_plane(bm,geom=bm.verts[:]+bm.edges[:]+bm.faces[:],dist=1e-5,plane_co=(0,0,1.412),plane_no=(0,0,1),clear_outer=True)
    # V opening: 4.4 cm half-width at the hem, 7.5 cm at the collar.
    w0,k=.044,(.075-.044)/(1.40-Z_HEM)
    for sign in (1,-1):
        bmesh.ops.bisect_plane(bm,geom=bm.verts[:]+bm.edges[:]+bm.faces[:],dist=1e-5,plane_co=(sign*w0,0,Z_HEM),plane_no=Vector((sign,0,-k)).normalized())
    opening=[f for f in bm.faces if (c:=f.calc_center_median()).y<-.02 and abs(c.x)<w0+k*(c.z-Z_HEM)]
    bmesh.ops.delete(bm,geom=opening,context='FACES')
    bmesh.ops.delete(bm,geom=[v for v in bm.verts if not v.link_faces],context='VERTS')
    bm.transform(matrix.inverted());bm.to_mesh(data);bm.free();data.update()
    data.materials.clear();data.materials.append(teal)
    vest.parent=rig;vest.matrix_world=matrix
    vest.modifiers.new('Armature','ARMATURE').object=rig
    sub=vest.modifiers.new('Soft woven surface','SUBSURF');sub.levels=sub.render_levels=1
    rest=vest.modifiers.new('Rest on the cotton','SHRINKWRAP')
    rest.target=helper;rest.wrap_method='NEAREST_SURFACEPOINT';rest.wrap_mode='ABOVE_SURFACE';rest.offset=VEST[0]
    solid=vest.modifiers.new('Woven vest thickness','SOLIDIFY');solid.thickness=VEST[1];solid.offset=1;solid.use_even_offset=True
    generated(tag(vest,'outfit','explorer'),'male')
    solid.show_viewport=False
    inner=world_mesh(vest,'Noa • waistcoat inner surface (fitting)')
    solid.show_viewport=True
    return vest,inner


def explorer_trims(inner,trim):
    """Bound edges on the waistcoat rim: hem, front opening with collar, armholes."""
    paths={'hem':[],'opening':[],'armholes':[]}
    for loop in boundary_loops(inner):
        centre=[p+n*VEST[1]/2 for p,n in loop];count=len(loop)
        low=[p.z<Z_HEM+.004 for p,_ in loop]
        if not any(low):
            paths['armholes'].append((catmull(clean_path(centre,True,.008),.005,True),True));continue
        start=next(i for i in range(count) if low[i] and not low[i-1])
        order=[centre[(start+i)%count] for i in range(count)];flags=[low[(start+i)%count] for i in range(count)]
        run=next((i for i,f in enumerate(flags) if not f),count)
        paths['hem'].append((catmull(clean_path(order[:run],False,.008),.005),False))
        paths['opening'].append((catmull(clean_path(order[run-1:]+order[:1],False,.008),.005),False))
    return [tubes(label,paths[key],.0026,trim,'outfit','explorer','male')
            for key,label in [('hem','Explorer • bound hem'),('opening','Explorer • bound opening'),('armholes','Explorer • bound armholes')] if paths[key]]


# Traveller ------------------------------------------------------------------------

def traveller(fit,mats):
    surface=Surface(fit['noa_shirt']);pieces=[]
    for sign in (-1,1):
        hit,n=surface.front(sign*.078,1.060);frame=surface_frame(n);w=frame.col[2]
        pocket=hit+n*(.003+.005)
        pieces.append(rounded_box('Traveller • patch pocket '+str(sign),pocket,frame,(.031,.005,.040),.004,mats['leather'],'outfit','traveller','male'))
        flap=pocket+n*.0085+w*.030
        pieces.append(rounded_box('Traveller • pocket flap '+str(sign),flap,frame,(.033,.0035,.0135),.0032,mats['rust'],'outfit','traveller','male'))
        pieces.append(oriented_ell('Traveller • pocket stud '+str(sign),flap+n*.0045-w*.002,frame,(.004,.002,.004),mats['brass'],'outfit','traveller','male'))
    line=[]
    for i in range(46):
        hit,n=surface.front(0,.966+i*.01);line.append(hit+n*.0045)
    pieces.append(tube('Traveller • front placket',line,.003,mats['dark'],'outfit','traveller','male'))
    for i,z in enumerate([1.00,1.12,1.24,1.36]):
        hit,n=surface.front(0,z)
        pieces.append(oriented_ell('Traveller • simple button '+str(i+1),hit+n*.0085,surface_frame(n),(.0045,.0025,.0045),mats['brass'],'outfit','traveller','male'))
    pieces.append(neckerchief(fit,mats['coral']))
    hit,n=surface.front(-.040,1.405)
    pieces.append(oriented_ell('Traveller • scarf knot',hit+n*.016,surface_frame(n),(.015,.011,.014),mats['coral'],'outfit','traveller','male'))
    hit,n=surface.front(-.046,1.362)
    pieces.append(oriented_ell('Traveller • short scarf end',hit+n*.0085,surface_frame(n) @ Matrix.Rotation(-.14,3,'Y'),(.019,.006,.039),mats['coral'],'outfit','traveller','male'))
    return pieces


def neckerchief(fit,coral,radius=.0105,gap=.0012):
    """A rolled scarf resting on the collar. For each direction around the neck
    its section stays outside the neck and above the shirt and chest below it."""
    skin=world_mesh(fit['skin'],'Noa • neck (fitting)')
    neck=Surface(skin);shirt=Surface(fit['noa_shirt']);chest=Surface(fit['noa_shirt'],skin)
    collar=max(boundary_loops(world_mesh(fit['helper'],'Noa • collar (fitting)')),key=lambda loop:sum(p.z for p,_ in loop)/len(loop))
    centre=sum((p for p,_ in collar),Vector())/len(collar);middle=Vector((centre.x,centre.y,0))

    def settle(radial,reach,z):
        for _ in range(4):
            for degrees in range(-80,90,20):
                a=math.radians(degrees);h=z+radius*math.sin(a)
                hit,_=neck.ray((centre.x,centre.y,h),radial,.5)
                if hit is not None:reach=max(reach,(hit-Vector((centre.x,centre.y,h))).length+radius*math.cos(a)+gap)
            # The collar under the whole section; the chest skin under its outer half.
            for k in range(-4,5):
                o=radius*k/4;q=middle+radial*(reach+o)
                hit,_=(chest if k>=0 else shirt).ray((q.x,q.y,z+radius+.005),(0,0,-1),.3)
                if hit is not None:z=max(z,hit.z+math.sqrt(max(radius*radius-o*o,0))+gap)
        return reach,z
    rows=[]
    for p,_ in collar[::2]:
        radial=Vector((p.x-centre.x,p.y-centre.y,0)).normalized()
        rows.append((radial,*settle(radial,(Vector((p.x,p.y,0))-middle).length,p.z+radius)))
    count=len(rows)
    for _ in range(3):
        rows=[(rows[i][0],(rows[i-1][1]+2*rows[i][1]+rows[(i+1)%count][1])/4,(rows[i-1][2]+2*rows[i][2]+rows[(i+1)%count][2])/4) for i in range(count)]
    rows=[(radial,*settle(radial,reach,z)) for radial,reach,z in rows]
    ring=clean_path([Vector((centre.x,centre.y,z))+radial*reach for radial,reach,z in rows],True,.004)
    return tube('Traveller • soft neckerchief',ring,radius,coral,'outfit','traveller','male',cyclic=True,sides=10)


# Belt items ------------------------------------------------------------------------

def belt(fit,leather):
    """One waist belt for the satchel and the lantern."""
    surface=Surface(world_mesh(fit['helper'],'Noa • belt line (fitting)'))
    count=96;rows=[[surface.around(i*math.tau/count,z) for i in range(count)] for z in BELT]
    gap=SHIRT_HALF+.0015;thickness=.0042;vertices=[];faces=[];sharp=[]
    for (p0,n0),(p1,n1) in zip(*rows):
        vertices+=[p0+n0*gap,p1+n1*gap,p1+n1*(gap+thickness),p0+n0*(gap+thickness)]
    for i in range(count):
        j=(i+1)%count;a=i*4;b=j*4
        faces+=[(a,a+1,b+1,b),(a+1,a+2,b+2,b+1),(a+2,a+3,b+3,b+2),(a+3,a,b,b+3)]
        sharp+=[(a+k,b+k) for k in range(4)]
    piece('Belt items • waist strap',vertices,faces,leather,'item','satchel|lantern',sharp=sharp)
    return surface,gap+thickness


def rest_plane(surface,origin,frame,half_u,half_w,tilts=(0,)):
    """Tilt (about the frame's horizontal axis) and height of the flattest face
    of size 2u×2w that rests on the worn layers without entering them."""
    best=None
    for degrees in tilts:
        tilted=frame @ Matrix.Rotation(math.radians(-degrees),3,'X')
        u,n,w=tilted.col[0],tilted.col[1],tilted.col[2];heights=[]
        for i in range(11):
            for j in range(11):
                q=origin+u*(-half_u+2*half_u*i/10)+w*(-half_w+2*half_w*j/10)+n*.25
                hit,_=surface.ray(q,-n,.5)
                if hit is not None:heights.append((hit-origin).dot(n))
        top=max(heights);gap=sum(top-h for h in heights)/len(heights)
        if best is None or gap<best[0]:best=(gap,tilted,top)
    return best[1],best[2]


def hip_frame(belt_surface,degrees):
    hit,normal=belt_surface.around(math.radians(degrees),sum(BELT)/2)
    n=Vector((normal.x,normal.y,0)).normalized()
    return hit,surface_frame(n)


def satchel(belt_surface,belt_depth,wear,mats):
    """Front-left of the hip, clear of the hanging hand, leaning on the hem and thigh."""
    hit,level=hip_frame(belt_surface,-58)
    half=(.052,.026,.062)
    origin=Vector((hit.x,hit.y,BELT[0]-.010-half[2]))
    frame,height=rest_plane(wear,origin,level,half[0],half[2],tilts=range(0,22,2))
    u,n,w=frame.col[0],frame.col[1],frame.col[2]
    body=origin+n*(height+.0015+half[1])
    rounded_box('Satchel • body',body,frame,half,.010,mats['leather'],'item','satchel')
    flap=body+n*(half[1]+.0035)+w*(half[2]-.034)
    rounded_box('Satchel • overlapping flap',flap,frame,(half[0]+.003,.0035,.036),.0032,mats['dark'],'item','satchel')
    oriented_ell('Satchel • clasp',flap+n*.0045-w*.022,frame,(.008,.004,.008),mats['brass'],'item','satchel')
    seam=[flap+n*.0042+u*x+w*z for x,z in [(-.049,.030),(-.049,-.020),(-.030,-.033),(0,-.035),(.030,-.033),(.049,-.020),(.049,.030)]]
    tube('Satchel • seam',catmull(seam,.004),.0014,mats['cream'],'item','satchel',sides=6)
    # The loop rises from under the flap and folds over the belt (level frame: belt heights).
    out=level.col[1];outside=Vector((hit.x,hit.y,0))+out*(belt_depth+.0015);up=Vector((0,0,1))
    loop=catmull([body+n*(half[1]-.012)+w*(half[2]-.004),body+n*(half[1]-.006)+w*(half[2]+.006),
                  outside+up*(BELT[0]-.002),outside+up*BELT[1],outside-out*(belt_depth*.5)+up*(BELT[1]+.0035)],.004)
    band('Satchel • belt loop',loop,[out]*len(loop),.024,.003,mats['leather'],'item','satchel')


def lantern(belt_surface,belt_depth,wear,mats):
    """Front-right of the hip, hanging plumb from a brass bail."""
    hit,frame=hip_frame(belt_surface,-122);u,n,w=frame.col[0],frame.col[1],frame.col[2]
    top,bottom=.865,.726
    origin=Vector((hit.x,hit.y,(top+bottom)/2))
    centre=origin+n*(rest_plane(wear,origin,frame,.047,(top-bottom)/2)[1]+.003+.043)
    glass=mat('Lantern • honey glass','#EFC06A',.3)
    shader=glass.node_tree.nodes.get('Principled BSDF');shader.inputs['Emission Color'].default_value=(*neutral.linear('#E5A64C'),1);shader.inputs['Emission Strength'].default_value=.7
    rounded_box('Lantern • warm core',centre,frame,(.0325,.0315,.055),.009,glass,'item','lantern')
    for label,z in [('top',top-.009),('base',bottom+.009)]:
        rounded_box('Lantern • '+label,Vector((centre.x,centre.y,z)),frame,(.047,.043,.009),.006,mats['brass'],'item','lantern')
    oriented_ell('Lantern • finial',Vector((centre.x,centre.y,top+.006)),frame,(.020,.018,.016),mats['brass'],'item','lantern')
    posts=[]
    for du in (-.037,.037):
        for dn in (-.034,.034):
            base=centre+u*du+n*dn
            posts.append(([Vector((base.x,base.y,bottom+.017)),Vector((base.x,base.y,top-.017))],False))
    tubes('Lantern • corner posts',posts,.003,mats['brass'],'item','lantern')
    outside=Vector((hit.x,hit.y,0))+n*(belt_depth+.0065)
    bail=[Vector((centre.x,centre.y,top+.010))-u*.024,outside-u*.024+w*(BELT[0]+.002),outside-u*.016+w*(BELT[1]+.006),
          outside+w*(BELT[1]+.010),outside+u*.016+w*(BELT[1]+.006),outside+u*.024+w*(BELT[0]+.002),Vector((centre.x,centre.y,top+.010))+u*.024]
    tube('Lantern • belt hook',catmull(bail,.004),.005,mats['brass'],'item','lantern')


# Backpack ----------------------------------------------------------------------------

def backpack(key,layers,mats):
    """Rigid pack resting on the outermost back layer (`layers`, world meshes)
    of the outfits of `key`."""
    hx,hy,hz,zc=PACK;frame=Matrix.Identity(3)
    best=max(v.co.y for data in layers for v in data.vertices if abs(v.co.x)<hx+.01 and zc-hz-.01<v.co.z<zc+hz+.01 and v.co.y>0)
    front=best+.0015;body=Vector((0,front+hy,zc));label=' ('+key+')';pieces=[]
    pieces.append(rounded_box('Backpack • canvas body'+label,body,frame,(hx,hy,hz),.022,mats['leather'],'pack','on'))
    flap=body+Vector((0,hy+.007,hz-.056))
    pieces.append(rounded_box('Backpack • curved flap'+label,flap,frame,(hx+.002,.007,.058),.006,mats['dark'],'pack','on'))
    pieces.append(rounded_box('Backpack • front pocket'+label,body+Vector((0,hy+.016,-.075)),frame,(.075,.016,.0385),.010,mats['leather'],'pack','on'))
    loop=[body+Vector((-.045,0,hz-.004)),body+Vector((-.045,0,hz+.045)),body+Vector((0,0,hz+.062)),body+Vector((.045,0,hz+.045)),body+Vector((.045,0,hz-.004))]
    pieces.append(tube('Backpack • hanging loop'+label,catmull(loop,.006),.008,mats['leather'],'pack','on'))
    for sign in (-1,1):
        pieces.append(oriented_ell('Backpack • flap stud '+str(sign)+label,flap+Vector((sign*.062,.009,-.027)),frame,(.006,.004,.006),mats['brass'],'pack','on'))
    for obj in pieces:obj['wardrobe_outfit']=BACK_FITS[key]
    return front


def straps(key,layers,front,mats):
    """Flat shoulder straps: out of the pack top, over the shoulder, down the
    chest, under the arm and back into the pack bottom. `layers` lists
    (surface, lift) from the preferred resting layer to its fallback."""
    hx,hy,hz,zc=PACK;centre=Vector((0,-.02,1.22));result=[]

    def rest(q):
        for surface,lift in layers:
            hit,n=surface.ray(centre,q-centre)
            if hit is not None:return hit+n*lift,n
        raise RuntimeError('strap path misses the body at '+str(q))
    def inside(q):
        return q.y>front-.002 and abs(q.x)<hx and zc-hz<q.z<zc+hz+.004
    width=.026
    for sign in (1,-1):
        controls=[Vector((sign*.070,front+.020,zc+hz-.030))]
        controls+=[rest(Vector((sign*x,y,z)))[0] for x,y,z in STRAP_PATH]
        controls.append(Vector((sign*.085,front+.020,zc-hz+.025)))
        samples=catmull(controls,.006)
        rested=[(q,Vector((0,1,0))) if inside(q) else rest(q) for q in samples]
        centres=[p for p,_ in rested]
        centres=[centres[0]]+[(centres[i-1]+centres[i]*2+centres[i+1])/4 for i in range(1,len(centres)-1)]+[centres[-1]]
        rows=[]
        for q,c,t,(_,n) in zip(samples,centres,tangents(centres,False),rested):
            side=t.cross(n).normalized()
            if inside(q):
                up=side.cross(t).normalized();rows.append([(c+side*width*s,up) for s in (-.5,0,.5)])
            else:
                # Each point across rests on the body on its own: the strap bends with the shoulder.
                rows.append([rest(c+side*width*s) for s in (-.5,0,.5)])
        obj=band_rows('Backpack • shoulder strap '+str(sign)+' ('+key+')',rows,.004,mats['leather'],'pack','on','male')
        obj['wardrobe_outfit']=BACK_FITS[key]
        result.append(obj)
    return result


# Build --------------------------------------------------------------------------------

def outfits_and_accessories(fit):
    mats={'leather':mat('Equipment • tobacco leather','#796044',.8),'dark':mat('Equipment • dark seam','#4E4433',.84),
          'brass':mat('Equipment • brushed brass','#B39962',.44,.55),'rust':mat('Traveller • clay jacket','#8B6952',.88),
          'coral':mat('Traveller • rust scarf','#B7795E',.93),'cream':mat('Tailoring • flax thread','#BBAA7B',.88)}
    shell=fit['shell']
    vest,inner=waistcoat(fit,mat('Explorer • teal woven vest','#296C67',.88))
    noa=explorer_trims(inner,mats['cream'])+traveller(fit,mats)
    mila_vest=transfer(vest,shell,'Mila • Explorer • open waistcoat')
    for obj in noa:transfer(obj,shell,'Mila • '+obj.name)
    belt_surface,belt_depth=belt(fit,mats['leather'])
    trousers=world_mesh(bpy.data.objects['Pant_043__Mt_Lower_043'],'Wardrobe • trousers (fitting)')
    wear=Surface(fit['noa_shirt'],fit['mila_shirt'].data,trousers)
    satchel(belt_surface,belt_depth,wear,mats)
    lantern(belt_surface,belt_depth,wear,mats)
    shirts=[fit['noa_shirt'],fit['mila_shirt'].data]
    vests=[world_mesh(vest,'Noa • waistcoat (fitting)'),mila_vest.data]
    helper=Surface(world_mesh(fit['helper'],'Noa • torso (fitting)'))
    lifts={'close':[(helper,SHIRT_HALF+.002)],'vest':[(Surface(inner),VEST[1]+.0035),(helper,VEST[0]+VEST[1]+.0035)]}
    for key,backs in [('close',shirts),('vest',vests+shirts)]:
        front=backpack(key,backs,mats)
        for obj in straps(key,lifts[key],front,mats):transfer(obj,shell,'Mila • '+obj.name)
    print('Outfits, belt items and backpack fits ready.')


def set_look(gender='male',outfit='base',item='none',pack=False):
    state={'gender':gender,'outfit':outfit,'item':item}
    for obj in collection.objects:
        slot=obj.get('wardrobe_slot');values=str(obj.get('wardrobe_variant','')).split('|')
        visible=obj.type=='ARMATURE' or slot=='core' or (pack and 'on' in values if slot=='pack' else state.get(slot) in values)
        if obj.get('wardrobe_persona') and obj['wardrobe_persona']!=gender:visible=False
        if obj.get('wardrobe_outfit') and outfit not in str(obj['wardrobe_outfit']).split('|'):visible=False
        obj.hide_render=not visible
        obj.hide_set(not visible)


def untangle(data):
    """Split the few quads whose fixed diagonal yields a zero-area triangle."""
    data.calc_loop_triangles()
    bad={tri.polygon_index for tri in data.loop_triangles if tri.area<1e-10}
    if not bad:return
    bm=bmesh.new();bm.from_mesh(data);bm.faces.ensure_lookup_table()
    bmesh.ops.triangulate(bm,faces=[bm.faces[i] for i in bad],quad_method='BEAUTY',ngon_method='BEAUTY')
    # Faces that stay flat after that cover no area: dropping them changes nothing visible.
    bmesh.ops.delete(bm,geom=[f for f in bm.faces if f.calc_area()<1e-10],context='FACES_ONLY')
    bm.to_mesh(data);bm.free()


def export():
    scene=bpy.context.scene
    for obj in collection.objects:obj.hide_set(False);obj.hide_render=False
    temporary=bpy.data.collections.new('Temporary wardrobe web export')
    scene.collection.children.link(temporary)
    deps=bpy.context.evaluated_depsgraph_get();clones=[]
    for obj in collection.objects:
        if obj.type!='MESH':continue
        data=bpy.data.meshes.new_from_object(obj.evaluated_get(deps),preserve_all_data_layers=True,depsgraph=deps)
        if obj.get('wardrobe_generated'):untangle(data)
        clone=bpy.data.objects.new(obj.name+' • web',data);temporary.objects.link(clone);clone.matrix_world=obj.matrix_world.copy()
        for key in EXPORTED:
            if key in obj:clone[key]=obj[key]
        clones.append(clone)
    bpy.ops.object.select_all(action='DESELECT')
    for obj in clones:obj.select_set(True)
    bpy.context.view_layer.objects.active=clones[0]
    bpy.ops.export_scene.gltf(filepath=str(OUT/'wardrobe.glb'),export_format='GLB',use_selection=True,use_active_scene=True,export_apply=True,export_yup=True,export_animations=False,export_extras=True)
    for obj in clones:
        data=obj.data;bpy.data.objects.remove(obj,do_unlink=True)
        if not data.users:bpy.data.meshes.remove(data)
    bpy.data.collections.remove(temporary)
    for data in [m for m in bpy.data.meshes if not m.users]:bpy.data.meshes.remove(data)
    set_look()
    bpy.data.collections[FITTING].hide_viewport=True
    bpy.ops.file.pack_all();bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'wardrobe.blend'),compress=True)
    print('Single-scene GLB and packed scene saved.')


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def record_build(source):
    """Fingerprints of this build in provenance.json; the rest of the record is curated by hand."""
    path=OUT/'provenance.json'
    record=json.loads(path.read_text()) if path.exists() else {}
    record['build']={'script':'tools/blender/wardrobe.py','blender':bpy.app.version_string,
                     'sourceScene':{'file':'assets/wardrobe/wardrobe.blend (before this build)','sha256':source},
                     'femaleTorsoRefit':{'file':'tools/blender/refit_female_base.py','sha256':sha256(Path(__file__).resolve().parent/'refit_female_base.py')},
                     'model':{'file':'wardrobe.glb','bytes':(OUT/'wardrobe.glb').stat().st_size,'sha256':sha256(OUT/'wardrobe.glb')},
                     'scene':{'file':'wardrobe.blend','bytes':(OUT/'wardrobe.blend').stat().st_size,'sha256':sha256(OUT/'wardrobe.blend')}}
    path.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')


def portraits():
    scene=bpy.context.scene;settings=scene.render.image_settings
    scene.render.resolution_x=1100;scene.render.resolution_y=1400
    sidecar=json.dumps({'prompt':(OUT/'provenance.json').read_text(),'createdAt':datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')},ensure_ascii=False,indent=2)+'\n'
    for gender,name in [('male','noa'),('female','mila')]:
        set_look(gender);settings.file_format='PNG';scene.render.filepath=str(OUT/(name+'-portrait.png'))
        bpy.ops.render.render(write_still=True)
        settings.file_format='WEBP';settings.color_mode='RGBA';settings.quality=82
        bpy.data.images['Render Result'].save_render(filepath=str(OUT/(name+'-portrait.webp')),scene=scene)
        (OUT/(name+'-portrait.webp.json')).write_text(sidecar)
    settings.file_format='PNG'
    set_look()


def rebuild():
    source=sha256(bpy.data.filepath)
    fit=bodies(prepare_scene())
    outfits_and_accessories(fit)
    export()
    record_build(source)
    if not os.environ.get('SKIP_WARDROBE_PORTRAITS'):portraits()


if __name__=='__main__':
    rebuild()
