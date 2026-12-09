"""Build the current wearable catalogue on the delivered base-v2 characters.

Blender 4.5, metres, Z up, front at -Y. Source body is a static evaluated
character snapshot; authored equipment uses the game's stable item identifiers.
Run: blender -b --factory-startup --python tools/build-items-3d.py
"""
import bpy
import bmesh
import hashlib
import json
import math
import os
import struct
import sys
import tempfile
import numpy as np
from pathlib import Path
from mathutils import Matrix, Quaternion, Vector, noise
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[1]
# STYLIZED=1 builds an isolated review catalogue from the delivered characters
# and their own materials: a natural, semi-realistic stylized look without the
# previous face reshaping, eye swap or body deformation. It never overwrites
# assets/items-3d, so the proposal can be inspected before any integration.
STYLIZED = bool(os.environ.get('STYLIZED'))
# STYLIZED_OUT lets a review build go to its own folder so the atelier can
# show it before anything is integrated into the live base; ITEMS_OUT does the
# same for the authoring catalogue.
OUT = ROOT / 'assets' / (os.environ.get('STYLIZED_OUT', 'character-stylized') if STYLIZED
                         else os.environ.get('ITEMS_OUT', 'items-3d'))
SOURCES = ROOT / 'assets' / 'items-3d' / 'sources'
# The welded bodies and their anchor contract are read in place from the
# delivered base characters; sources/provenance.json pins their SHA-256.
BODIES = ROOT / 'assets' / 'characters-base'
BODY_PINS = json.loads((SOURCES / 'provenance.json').read_text())['sha256']


def body_source(name):
    path = BODIES / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != BODY_PINS[name]:
        raise RuntimeError(f'{path} no longer matches the SHA-256 pinned in {SOURCES / "provenance.json"}')
    return path


CONTRACT = json.loads(body_source('manifest.json').read_text())
OUT.mkdir(parents=True, exist_ok=True)
C = Matrix(((1,0,0,0),(0,0,1,0),(0,-1,0,0),(0,0,0,1)))
CHARACTERS = {'male': 'boy', 'female': 'girl'}
TAU = math.tau
objects = []
slot = 'core'
item = 'base'
persona = None
# Authored equipment space. Geometry is retargeted from this frame to each
# delivered character's measured head frame, never by moving the base skin.
HEAD_FIT = {'center_y': -.012, 'hair_center_z': 1.625, 'hat_seat_z': 1.692,
            'hat_inner_x': .118, 'hat_inner_y': .143, 'under_hat_z': 1.700}
HEAD_FITS = {}
# Eyewear accessories are fitted on the hat seat like hats; the ear
# accessories are split from each character's own skin (split_ears).
EYEWEAR = {'explorer-cap', 'sunglasses', 'pirate-eyepatch'}
APPEARANCE_REVISION = 'stylized-v19' if STYLIZED else 'catalogue-v22-outfits'
# Haircuts are being signed off one family at a time. HAIR_ITEMS restricts the
# build to a comma-separated subset; an empty value ships a shaved head only.
# Unset keeps every authored cut for studio experiments.
HAIR_ITEMS = ['short', 'long', 'medium-cut', 'curly', 'spiky', 'bun', 'ponytail']
if 'HAIR_ITEMS' in os.environ:
    _wanted = {name.strip() for name in os.environ['HAIR_ITEMS'].split(',') if name.strip()}
    HAIR_ITEMS = [name for name in HAIR_ITEMS if name in _wanted]
# Delivered cuts (source file, item id), fitted to every head. Authored-in-
# Blender families are sculpted per item id. The previous delivered `short`
# (boy source) is now the `spiky` unlock; the new delivered `short` is the
# sculpted straight cut grown on the measured skulls by
# tools/blender/sculpt_straight_short.py.
SUPPLIED_HAIR = [('girl', 'long'), ('boy', 'spiky'), ('medium-cut', 'medium-cut'),
                 ('curly', 'curly'), ('straight-short', 'short'),
                 ('bun', 'bun'), ('ponytail', 'ponytail')]
# The sculpted short cut already stops on the measured ear contour, so the
# generic ear clearance (which squeezes locks toward the skull and crumpled
# the first supplied plates) is skipped; it is still conformed to the skin.
CONFORMED_HAIR = {'short'}
# Cuts that carry a per-vertex shade (darker roots, per-strand tone). Their
# material multiplies it into the shop hair colour, and glTF exports it as
# COLOR_0, which the viewer multiplies by the colour it sets on `Hair /`.
SHADED_HAIR = {'short'}
SCULPTED_HAIR = []
REFINED = ROOT / 'assets' / 'characters-refit' / 'textures'
HAIR_REFIT = ROOT / 'assets' / 'characters-refit' / 'hair'
# Validated face, eye and expression maps. The frozen snapshots in
# assets/characters-approved/faces-v1 are the reference those maps were
# approved with; they are produced by the study tools documented in
# docs/characters-refit/README.md.
STUDY = ROOT / 'assets' / 'character-detail-study'
FACE_TEXTURES = STUDY / 'expressions' / 'textures'
WARM_EYES = STUDY / 'warm-eyes'
# Single source of truth for the validated body silhouettes.
sys.path.insert(0, str(ROOT / 'tools' / 'blender'))
from refit_body_shapes import apply_body_shape
from refit_female_base import rebuild_torso, clear_ear_space, ear_weight, swept_temple_locks, fit_posterior_hair
from human_ears import ear_islands, skull_tree, cap_openings, human_ear_matrix, side_outline, skull_x
from human_ear_model import ear_mesh as human_ear_mesh
from hair_fill import hair_tree, ear_attachment, ear_zone_shell, append_geometry
import headwear
import footwear
import fist_model
import held_items
import arm_pose
import outfits_extra
import hair_drape
import triangle_budget
import catalogue_hygiene


def texture_node(mat, filename):
    node = mat.node_tree.nodes.new('ShaderNodeTexImage')
    node.image = bpy.data.images.load(str(filename), check_existing=True)
    return node


def surface_maps(mat, normal_path, rough_path, strength=.4):
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    shader = nodes.get('Principled BSDF')
    normal = texture_node(mat, normal_path)
    normal.image.colorspace_settings.name = 'Non-Color'
    mapping = nodes.new('ShaderNodeNormalMap')
    mapping.inputs['Strength'].default_value = strength
    links.new(normal.outputs['Color'], mapping.inputs['Color'])
    links.new(mapping.outputs['Normal'], shader.inputs['Normal'])
    rough = texture_node(mat, rough_path)
    rough.image.colorspace_settings.name = 'Non-Color'
    links.new(rough.outputs['Color'], shader.inputs['Roughness'])


def base_color_image_node(mat):
    """Albedo image node, whether it feeds Base Color directly or through the
    vertex-colour Mix that the glTF importer inserts for toned skin."""
    if not mat or not mat.use_nodes: return None
    shader = mat.node_tree.nodes.get('Principled BSDF')
    if not shader: return None
    for node in mat.node_tree.nodes:
        if node.type != 'TEX_IMAGE' or not node.image: continue
        for link in node.outputs['Color'].links:
            if link.to_node is shader: return node
            if link.to_node.type in {'MIX_RGB', 'MIX'} and any(
                    out.links and out.links[0].to_socket == shader.inputs['Base Color'] for out in link.to_node.outputs):
                return node
    return None


def refine_source_materials(obj, gender):
    """Swap in the refit skin, face and eye maps and set a matte, non-plastic
    response. The delivered body geometry and UV islands are untouched."""
    for mat in obj.data.materials:
        if not mat or not mat.use_nodes: continue
        shader = mat.node_tree.nodes.get('Principled BSDF')
        if not shader or mat.get('catalogue_surface_revision'): continue
        key = mat.get('base_skin_map')
        if key:
            node = base_color_image_node(mat)
            if key == 'head':
                # Approved expression maps: subtle lower-eyelid crease, lip and
                # cheek variation, and a stronger face normal for the creases.
                if node: node.image = bpy.data.images.load(str(FACE_TEXTURES / f'{gender}-face.png'), check_existing=True)
                surface_maps(mat, FACE_TEXTURES/'face-normal.png', REFINED/'rough-head.png', .70)
                shader.inputs['Specular IOR Level'].default_value = .30
            else:
                if node: node.image = bpy.data.images.load(str(REFINED / 'skin-medium.png'), check_existing=True)
                surface_maps(mat, REFINED/'normal-skin.png', REFINED/'rough-skin.png', .26)
                shader.inputs['Specular IOR Level'].default_value = .26
            shader.inputs['Subsurface Weight'].default_value = .02
            shader.inputs['Subsurface Radius'].default_value = (1, .42, .24)
            shader.inputs['Subsurface Scale'].default_value = .02
            shader.inputs['Coat Weight'].default_value = 0
        elif 'Eye_L' in obj.name or 'Eye_R' in obj.name:
            # Validated Link eye maps, applied to both characters.
            side = 'left' if 'Eye_L' in obj.name else 'right'
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image:
                    node.image = bpy.data.images.load(str(WARM_EYES/f'{gender}-{side}.png'), check_existing=True)
            shader.inputs['Roughness'].default_value = .27
            shader.inputs['Coat Weight'].default_value = .10
            shader.inputs['Coat Roughness'].default_value = .19
        elif 'Eyelash' in obj.name:
            shader.inputs['Roughness'].default_value = .62
            shader.inputs['Specular IOR Level'].default_value = .18
        elif 'Pant_' in obj.name:
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image:
                    node.image = bpy.data.images.load(str(REFINED/'trousers.png'), check_existing=True)
            surface_maps(mat, REFINED/'normal-trousers.png', REFINED/'rough-trousers.png', .45)
        mat['catalogue_surface_revision'] = APPEARANCE_REVISION


def sculpt_head(obj, gender):
    """Refine the delivered head into a calmer, less doll-like face.

    Only the frontal face bowl is touched (z 1.49–1.665, in front of the ears),
    so the hairline, hat seat, ears and neck weld stay exactly as delivered.
    Skin, eyelids and eyeballs share one smooth field and move together.
    """
    feminine = gender == 'girl'
    center_x = .046 if feminine else .049
    for vertex in obj.data.vertices:
        x, y, z = vertex.co
        if z < 1.49 or z > 1.665 or y > -.055: continue
        def ease(t):
            t=max(0,min(1,t))
            return t*t*(3-2*t)
        mask=ease((z-1.49)/.025)*ease((1.665-z)/.020)*ease((-.055-y)/.035)
        original=vertex.co.copy()
        side = 1 if x >= 0 else -1
        dx, dz = x - side*center_x, z - 1.588
        weight = math.exp(-((dx/.037)**4 + (dz/.038)**4))
        # Smaller, better-proportioned eyes raised into a natural eye line.
        vertex.co.x -= dx * (.17 if feminine else .13) * weight
        vertex.co.z -= dz * (.28 if feminine else .25) * weight
        vertex.co.z += .006 * math.exp(-((dx/.046)**4 + (dz/.058)**4))
        # Calmer brow ridge, softer still on the girl.
        brow = math.exp(-((abs(x)-.042)/.036)**4 - ((z-1.628)/.018)**4)
        vertex.co.z += ((.008 if feminine else .004) - (.016 if feminine else .010) * min(1, abs(x)/.08)) * brow
        # A slightly fuller, better-defined mouth.
        vertex.co.y -= (.0018 if feminine else .0012) * math.exp(-((x/.030)**4 + ((z-1.512)/.010)**2))
        # Narrower jaw and a softer chin for the girl.
        if feminine and z < 1.545:
            jaw = math.exp(-((abs(x)-.055)/.045)**4) * max(0, min(1, (1.545-z)/.045))
            vertex.co.x -= (x - side*.055) * .30 * jaw
        vertex.co=original.lerp(vertex.co,mask)
    obj.data.normals_split_custom_set([(0,0,0)] * len(obj.data.loops))
    for polygon in obj.data.polygons: polygon.use_smooth = True


def soften_face(obj, gender):
    """Approved 'Douce' expression: relaxed inner brow and a gentle smile.

    Applied after sculpt_head so it works on the same approved frontal bowl.
    Hair, silhouette and provided textures stay untouched.
    """
    config = {'inner': .017, 'outer': -.008, 'smile': .0025, 'cheek': .0007}
    if obj.get('part') not in ['skin', 'eyes']: return
    matrix = obj.matrix_world.copy(); inverse = matrix.inverted()
    for vertex in obj.data.vertices:
        p = matrix @ vertex.co; x, y, z = p
        if y > -.065 or not 1.49 < z < 1.67: continue
        # Raise the inner brow and lower its outer end: remove the angry V.
        t = max(0, min(1, (abs(x)-.014)/.058))
        brow = math.exp(-((z-1.628)/.023)**4) * math.exp(-((abs(x)-.043)/.049)**6)
        p.z += (config['inner']*(1-t) + config['outer']*t) * brow
        # Gentle smile from the mouth corners, not a large painted grin.
        corners = min(1, (abs(x)/.037)**2) * math.exp(-((abs(x)/.055)**6) - ((z-1.515)/.018)**2)
        p.z += config['smile'] * corners
        cheek = math.exp(-((abs(x)-.053)/.025)**2 - ((z-1.567)/.024)**2)
        p.z += config['cheek'] * cheek
        vertex.co = inverse @ p
    obj.data.normals_split_custom_set([(0, 0, 0)] * len(obj.data.loops))
    for face in obj.data.polygons: face.use_smooth = True


def refine_eyelids(obj, gender):
    """Follow the validated reference aperture without deforming the globe."""
    if obj.get('part') not in ['skin', 'eyes']: return
    if 'Eye_L' in obj.name or 'Eye_R' in obj.name: return
    matrix = obj.matrix_world.copy(); inverse = matrix.inverted()
    center_x = .046 if gender == 'girl' else .049
    for vertex in obj.data.vertices:
        p = matrix @ vertex.co; x, y, z = p
        if y > -.082 or not 1.574 < z < 1.619: continue
        dx, dz = abs(x) - center_x, z - 1.596
        width = math.exp(-((dx/.030)**4))
        edge = max(0, min(1, (1.619-z)/.008)) * max(0, min(1, (z-1.574)/.008))
        p.z += -dz * .09 * width * edge
        vertex.co = inverse @ p
    obj.data.normals_split_custom_set([(0, 0, 0)] * len(obj.data.loops))


def stylize_face(obj, gender):
    """Gentle, natural expression on the delivered face.

    The delivered head is already clean and semi-realistic; this only relaxes
    the angled brows into a calm arch, lifts the mouth corners into a soft
    smile and fills the cheeks a touch. Eyes, lids and gaze are left alone so
    the character never stares.
    """
    if obj.get('part') not in ['skin', 'eyes']: return
    matrix = obj.matrix_world.copy(); inverse = matrix.inverted()
    for vertex in obj.data.vertices:
        p = matrix @ vertex.co; x, y, z = p
        if y > -.060 or not 1.49 < z < 1.69: continue
        # Calm arch: raise the inner brow, let the outer end fall.
        t = max(0, min(1, (abs(x)-.014)/.058))
        brow = math.exp(-((z-1.630)/.021)**4) * math.exp(-((abs(x)-.045)/.052)**6)
        p.z += (.0026*(1-t) - .0018*t) * brow
        # Soft smile from the mouth corners, not a painted grin.
        corners = min(1, (abs(x)/.037)**2) * math.exp(-((abs(x)/.055)**6) - ((z-1.512)/.017)**2)
        p.z += .0022 * corners
        # Slightly fuller cheeks read younger and friendlier.
        cheek = math.exp(-((abs(x)-.052)/.026)**2 - ((z-1.566)/.024)**2)
        p.z += .0007 * cheek
        # A gently narrower jaw keeps Mila clearly feminine without reshaping
        # the skull, so the supplied hairstyles and hats still seat correctly.
        if gender == 'girl' and z < 1.552:
            jaw = math.exp(-((abs(x)-.055)/.045)**4) * max(0, min(1, (1.552-z)/.05))
            p.x -= (x - (1 if x >= 0 else -1)*.055) * .18 * jaw
        vertex.co = inverse @ p
    obj.data.normals_split_custom_set([(0, 0, 0)] * len(obj.data.loops))
    for face in obj.data.polygons: face.use_smooth = True


def stylize_materials(obj):
    """A matte, graphic response while keeping the delivered painted textures."""
    for mat in obj.data.materials:
        if not mat or not mat.use_nodes: continue
        shader = mat.node_tree.nodes.get('Principled BSDF')
        if not shader: continue
        shader.inputs['Specular IOR Level'].default_value = .20
        shader.inputs['Coat Weight'].default_value = 0
        if 'Sheen Weight' in shader.inputs: shader.inputs['Sheen Weight'].default_value = 0


def make_surface_textures():
    """Small, portable tangent-space PBR textures: fibres instead of clay."""
    directory = OUT/'textures'
    directory.mkdir(exist_ok=True)
    size = 512
    v, u = np.mgrid[0:size, 0:size].astype(np.float32) / size
    for kind in ['hair', 'cloth']:
        if kind == 'hair':
            flow = u*143 + .23*np.sin(v*TAU*2+u*8) + .065*np.sin(v*TAU*9+u*19)
            nx = .15*np.cos(flow*TAU) + .045*np.cos((u*231+v*.13)*TAU)
            ny = .025*np.sin(v*TAU*7+u*TAU)
            rough = .43 + .055*np.sin(flow*TAU) + .045*np.sin(v*TAU*3+u*11)
        else:
            nx = .055*np.sin(u*TAU*26)*np.cos(v*TAU*26)
            ny = .055*np.cos(u*TAU*26)*np.sin(v*TAU*26)
            rough = .85+.035*np.sin(u*TAU*23)*np.cos(v*TAU*27)
        nz = np.sqrt(1-nx*nx-ny*ny)
        normal = np.stack((nx*.5+.5, ny*.5+.5, nz*.5+.5, np.ones_like(u)), axis=-1)
        roughness = np.stack((rough,rough,rough,np.ones_like(u)),axis=-1)
        for channel, pixels in [('normal',normal),('roughness',roughness)]:
            image = bpy.data.images.new(f'{kind} fine {channel}', width=size,height=size,alpha=False)
            image.colorspace_settings.name='Non-Color'
            image.pixels.foreach_set(pixels.ravel())
            image.filepath_raw = str(directory/f'{kind}-{channel}.png')
            image.file_format='PNG'; image.save()


def grid_uv(obj, columns, rows):
    uv = obj.data.uv_layers.new(name='FibreFlow')
    for polygon in obj.data.polygons:
        indices = [obj.data.loops[index].vertex_index for index in polygon.loop_indices]
        wrap = any(index % columns == 0 for index in indices) and any(index % columns == columns-1 for index in indices)
        for index in polygon.loop_indices:
            vertex = obj.data.loops[index].vertex_index
            across = vertex % columns
            if wrap and across == 0: across = columns
            uv.data[index].uv = (across/columns, (vertex//columns)/max(1,rows-1))


def cloth_uv(obj):
    uv = obj.data.uv_layers.new(name='WovenSurface')
    for loop in obj.data.loops:
        p = obj.data.vertices[loop.vertex_index].co
        uv.data[loop.index].uv = (p.x*3+p.y, p.z*3)


def trim_under_belt(obj):
    # Split at the waist, then remove only the lower component crossing the
    # body's centreline. Below this plane the two sleeves are separate islands.
    # This avoids both the retained hip flap and holes in the lowered sleeves.
    bm = bmesh.new(); bm.from_mesh(obj.data)
    bmesh.ops.bisect_plane(bm,geom=list(bm.faces)+list(bm.edges)+list(bm.verts),plane_co=(0,0,1.030),plane_no=(0,0,1),dist=.000001)
    remaining={f for f in bm.faces if all(v.co.z<=1.030001 for v in f.verts)}
    removed=[]
    while remaining:
        first=remaining.pop();group={first};pending=[first]
        while pending:
            for edge in pending.pop().edges:
                for face in edge.link_faces:
                    if face in remaining: remaining.remove(face);group.add(face);pending.append(face)
        xs=[v.co.x for f in group for v in f.verts]
        if min(xs)<-.03 and max(xs)>.03: removed.extend(group)
    if not removed: raise ValueError('Cannot identify the original tunic tail')
    bmesh.ops.delete(bm,geom=removed,context='FACES')
    bm.to_mesh(obj.data); bm.free(); obj.data.update()


def anchor(name, who=None):
    return CONTRACT['characters'][CHARACTERS[who or persona]]['anchors'][name]['world']


def anchor_position(name, who=None):
    p = anchor(name, who)['position']
    return Vector((p[0], -p[2], p[1]))


def anchor_matrix(name, who=None):
    transform = anchor(name, who)
    x,y,z,w = transform['quaternion']
    gltf = Matrix.LocRotScale(Vector(transform['position']), Quaternion((w,x,y,z)), Vector((1,1,1)))
    return C.inverted() @ gltf @ C


def column_major(matrix):
    return [round(matrix[row][column], 9) for column in range(4) for row in range(4)]


def import_character(path):
    # Blender 4.5 also instantiates unused nodes from earlier source scenes.
    # Import only the selected, static character scene, retaining mesh/material
    # indices and every geometry/texture byte of the immutable source snapshot.
    data = path.read_bytes()
    json_size = struct.unpack_from('<I', data, 12)[0]
    document = json.loads(data[20:20+json_size])
    active = document['scenes'][document.get('scene',0)]
    reachable = set()
    def visit(index):
        if index in reachable: return
        reachable.add(index)
        for child in document['nodes'][index].get('children',[]): visit(child)
    for root in active.get('nodes',[]): visit(root)
    if not reachable: raise ValueError(f'Empty character scene: {path.name}')
    order = sorted(reachable); remap = {old:new for new,old in enumerate(order)}
    nodes = [dict(document['nodes'][index]) for index in order]
    if any('skin' in node for node in nodes): raise ValueError('Equipment fitting expects evaluated static character geometry')
    for node in nodes:
        if 'children' in node: node['children'] = [remap[index] for index in node['children']]
    document['nodes'] = nodes
    document['scenes'] = [{**active,'nodes':[remap[index] for index in active.get('nodes',[])]}]
    document['scene'] = 0
    document.pop('skins',None); document.pop('animations',None)
    text = json.dumps(document, separators=(',',':'), ensure_ascii=False).encode('utf-8')
    text += b' ' * ((-len(text)) % 4)
    chunks = struct.pack('<I4s', len(text), b'JSON') + text + data[20+json_size:]
    normalized = struct.pack('<4sII', b'glTF', 2, 12+len(chunks)) + chunks
    with tempfile.TemporaryDirectory(prefix='items-gltf-import-') as directory:
        temporary = Path(directory)/path.name
        temporary.write_bytes(normalized)
        bpy.ops.import_scene.gltf(filepath=str(temporary))


def linear(hex_color):
    values = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(c / 12.92 if c < .04045 else ((c + .055) / 1.055) ** 2.4 for c in values)


def material(name, color, roughness=.8, metal=0, glow=0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value = (*linear(color), 1)
    shader.inputs['Roughness'].default_value = roughness
    shader.inputs['Metallic'].default_value = metal
    if glow:
        shader.inputs['Emission Color'].default_value = (*linear(color), 1)
        shader.inputs['Emission Strength'].default_value = glow
    mat.diffuse_color = (*linear(color), 1)
    return mat


def tag(obj, name, mat=None):
    obj.name = f'{item} / {name}'
    obj['shop_slot'] = slot
    obj['shop_id'] = item
    if persona: obj['fit_persona'] = persona
    if slot in ['hair', 'hat'] or (slot == 'accessory' and item in EYEWEAR):
        obj['attachment'] = 'hat-seat'
        obj['attachment_origin'] = [0, HEAD_FIT['hat_seat_z'], -HEAD_FIT['center_y']]
        obj['attachment_axes'] = 'glTF: +Y up, +Z front, metres'
    if mat:
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    objects.append(obj)
    return obj


def mesh(name, vertices, faces, mat, smooth=True):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    data.update()
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    for polygon in data.polygons:
        polygon.use_smooth = smooth
    return tag(obj, name, mat)


def ell(name, center, size, mat, segments=20):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=12, location=center)
    obj = bpy.context.object
    obj.scale = size
    for polygon in obj.data.polygons:
        polygon.use_smooth = True
    return tag(obj, name, mat)


def box(name, center, size, mat, bevel=.008):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center)
    obj = bpy.context.object
    obj.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    mod = obj.modifiers.new('Rounded crafted edges', 'BEVEL')
    mod.width = bevel
    mod.segments = 3
    obj.modifiers.new('Weighted normals', 'WEIGHTED_NORMAL')
    return tag(obj, name, mat)


def line(name, points, radius, mat, closed=False):
    data = bpy.data.curves.new(name, 'CURVE')
    data.dimensions = '3D'
    data.resolution_u = 5
    data.bevel_depth = radius
    data.bevel_resolution = 2
    curve = data.splines.new('BEZIER')
    curve.bezier_points.add(len(points) - 1)
    for point, co in zip(curve.bezier_points, points):
        point.co = co
        point.handle_left_type = point.handle_right_type = 'AUTO'
    curve.use_cyclic_u = closed
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return tag(obj, name, mat)


def ring(name, x, y, z, rx, ry, radius, mat):
    return line(name, [(x + rx * math.cos(a), y + ry * math.sin(a), z)
                      for a in [i * TAU / 32 for i in range(32)]], radius, mat, True)


def shell(name, rows, mat, start=0, arc=TAU, thickness=.006):
    n = 40
    vertices = [(rx * math.cos(a), cy + ry * math.sin(a), z)
                for z, rx, ry, cy in rows
                for a in [start + arc * i / n for i in range(n + 1)]]
    faces = [(j * (n + 1) + i, j * (n + 1) + i + 1,
              (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i)
             for j in range(len(rows) - 1) for i in range(n)]
    obj = mesh(name, vertices, faces, mat)
    solid = obj.modifiers.new('Real fabric thickness', 'SOLIDIFY')
    solid.thickness = thickness
    return obj


def prism(name, outline, center, depth, mat):
    x, y, z = center
    n = len(outline)
    vertices = [(x + px, y + dy, z + pz) for dy in [-depth / 2, depth / 2] for px, pz in outline]
    faces = [tuple(reversed(range(n))), tuple(range(n, n * 2))]
    faces += [(i, (i + 1) % n, (i + 1) % n + n, i + n) for i in range(n)]
    obj = mesh(name, vertices, faces, mat, False)
    bevel = obj.modifiers.new('Fine finished rim', 'BEVEL')
    bevel.width = .002
    bevel.segments = 2
    obj.modifiers.new('Weighted normals', 'WEIGHTED_NORMAL')
    return obj


def star(name, center, radius, mat, points=5):
    outline = [(math.sin(i * math.pi / points) * radius * (1 if i % 2 == 0 else .43),
                math.cos(i * math.pi / points) * radius * (1 if i % 2 == 0 else .43)) for i in range(points * 2)]
    return prism(name, outline, center, .006, mat)


def duplicate(source, name, mat=None):
    obj = source.copy()
    obj.data = source.data.copy()
    bpy.context.scene.collection.objects.link(obj)
    return tag(obj, name, mat)


def fitted_ring(shirt, z, offset=.012):
    points = []
    for i in range(48):
        a = i * TAU / 48
        radial = Vector((math.cos(a), math.sin(a), 0))
        origin = radial * .29 + Vector((0,0,z))
        co = None
        # With lowered arms the first intersection can be a sleeve. Follow
        # the positive ray intersections to the torso, before crossing its axis.
        for attempt in range(12):
            hit, point, normal, index = shirt.ray_cast(origin, -radial)
            if not hit or point.dot(radial) < .035: break
            co = point.copy(); origin = point - radial*.0001
        if co is None:
            co = Vector((.175 * math.cos(a), .155 * math.sin(a) - .015, z))
        points.append(tuple(co + radial * offset))
    return points


def fitted_skirt(shirt, hem, rx, ry, cloth, flare=0, hem_wave=None, seamless=False, waist_src=None):
    """The upper edge follows the actual waist and sits INSIDE the belt.

    The previous independent ellipse projected beyond it as a second rim.
    Preserve the lower silhouette while blending from the real waist contour.
    Long robes (`flare`) open into an A-line towards the ankle; `hem_wave`
    shapes the bottom edge per angle, for dagged or pointed hems.
    """
    src = waist_src or shirt
    waist = [Vector(p) for p in fitted_ring(src, 1.038 if seamless else 1.035, .0002 if seamless else -.001)]
    n = len(waist)
    heights = [hem, .92, .96, 1.00, 1.025, 1.045 if seamless else 1.04]
    if flare:
        heights = [hem + (.92-hem)*k/8 for k in range(8)] + heights[1:]
    elif hem < .82:
        heights = [hem, (hem + .92) * .5, .92, .96, 1.00, 1.025, 1.04]
    rows = []
    for j, z in enumerate(heights):
        if seamless:
            contour = waist
            t = smooth01((1.035 - z) / max(.001, min(.15, 1.035 - hem)))
        else:
            contour = [Vector(p) for p in fitted_ring(shirt, z, -.001 if z >= 1.03 else .004)] if z >= .96 else waist
            t = max(0,min(1,(1.025-z)/.105)); t = t*t*(3-2*t)
        lower_t = max(0,min(1,(.92-z)/max(.001,.92-hem)))
        grow = 1 + flare*lower_t**1.6
        row=[]
        for i, p in enumerate(contour):
            a=i*TAU/n
            lower = Vector((rx*grow*(.94+.06*lower_t)*math.cos(a), -.020+.005*lower_t+ry*grow*(.98+.02*lower_t)*math.sin(a), z))
            if hem_wave and j == 0: lower.z += hem_wave(a)
            fitted=Vector((p.x,p.y,z))
            row.append(tuple(fitted.lerp(lower,t)))
        rows.append(row)
    obj=mesh('continuous waist-fitted tunic skirt',[p for row in rows for p in row],
             [(j*n+i,j*n+(i+1)%n,(j+1)*n+(i+1)%n,(j+1)*n+i) for j in range(len(rows)-1) for i in range(n)],cloth)
    obj.modifiers.new('Inward cloth thickness','SOLIDIFY').thickness=.003
    obj['waist_top_inset_metres']=.007
    obj['waist_profile']='same anatomical contour as the belt'
    cloth_uv(obj)
    return obj, [Vector(p) for p in rows[0]]


CONTOUR_CACHE = {}

def contour_point(shirt,z,a,offset=.009):
    key=(shirt.as_pointer(),z,offset)
    if key not in CONTOUR_CACHE: CONTOUR_CACHE[key]=fitted_ring(shirt,z,offset)
    ring_points=CONTOUR_CACHE[key]
    index=(a%TAU)/TAU*len(ring_points)
    base=int(index)
    return Vector(ring_points[base]).lerp(Vector(ring_points[(base+1)%len(ring_points)]),index-base)


# ---------------------------------------------------------------------------
# Tailoring. Every trim, clasp and plate is measured on the garment it sits
# on (ray casts against the evaluated cloth), never placed at fixed
# coordinates, so nothing floats or sinks on either character.
# ---------------------------------------------------------------------------
# Full outfits replace the delivered trousers from the waist to inside the
# boots; the boots themselves are never touched. Keep in sync with
# `coversLegs` in src/domain.mjs.
# One outfit per level, from a simple colour (Bard) to the Horse Keeper's
# ornate plate. Scout and Bard/Ranger keep the delivered trousers.
FULL_BODY = {'grammar-mage', 'black-mage', 'story-keeper', 'honor-knight',
             'cartographer', 'healer', 'alchemist', 'horse-keeper', 'soccer-kit'} | outfits_extra.EXTRA_OUTFIT_IDS
MAGES = {'grammar-mage', 'black-mage'}
ARMOURED = {'story-keeper', 'honor-knight', 'horse-keeper', 'realm-sovereign'}
# Robes and coats open into an A-line towards the hem.
FLARE = {'grammar-mage': .20, 'black-mage': .20, 'healer': .22, 'alchemist': .17, 'cartographer': .10,
         **{s[0]: s[3] for s in outfits_extra.EXTRA_OUTFIT_SPECS if s[3] > 0}}
FRONT = 1.5*math.pi
CY = -.015


def smooth01(t):
    t = max(0., min(1., t))
    return t*t*(3-2*t)


def radial(a):
    return Vector((math.cos(a), math.sin(a), 0))


def surface_tree(objs, keep=None):
    """World-space BVH of the evaluated meshes (modifiers included)."""
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    verts, polys = [], []
    for entry in objs:
        obj, pred = entry if isinstance(entry, tuple) else (entry, keep)
        evaluated = obj.evaluated_get(depsgraph)
        data = evaluated.to_mesh()
        base = len(verts)
        verts += [obj.matrix_world @ v.co for v in data.vertices]
        for polygon in data.polygons:
            indices = [base+i for i in polygon.vertices]
            if pred is None or pred(sum((verts[i] for i in indices), Vector())/len(indices)):
                polys.append(indices)
        evaluated.to_mesh_clear()
    return BVHTree.FromPolygons(verts, polys)


def outer_hit(tree, z, a, cy=CY, reach=.6):
    """First surface met by a horizontal ray coming from outside the body."""
    d = radial(a)
    hit, normal, _index, _distance = tree.ray_cast(Vector((0, cy, z)) + d*reach, -d, reach)
    if hit is None: return None, None
    return hit, (normal if normal.dot(d) >= 0 else -normal)


def on_surface(tree, z, a, offset, cy=CY):
    hit, normal = outer_hit(tree, z, a, cy)
    if hit is None: raise ValueError(f'{item}/{persona}: nothing to fit at z={z:.3f}, a={a:.2f}')
    return hit + radial(a)*offset, normal


def flat(normal):
    n = Vector((normal.x, normal.y, 0))
    return n.normalized() if n.length > 1e-6 else Vector((0, -1, 0))


def smooth_ring(values, passes=1, closed=True):
    for _ in range(passes):
        n = len(values)
        values = [(values[(i-1) % n if closed else max(i-1, 0)] + 2*values[i] + values[(i+1) % n if closed else min(i+1, n-1)])/4 for i in range(n)]
    return values


def loft(name, rows, mat, closed=False, thickness=None):
    n = len(rows[0])
    span = n if closed else n-1
    faces = [(j*n+i, j*n+(i+1) % n, (j+1)*n+(i+1) % n, (j+1)*n+i) for j in range(len(rows)-1) for i in range(span)]
    obj = mesh(name, [tuple(p) for row in rows for p in row], faces, mat)
    if thickness: obj.modifiers.new('Material thickness', 'SOLIDIFY').thickness = thickness
    return obj


def outline(rows):
    """Closed border of an open loft, for rolled edges and piping."""
    return rows[0] + [r[-1] for r in rows[1:]] + list(reversed(rows[-1][:-1])) + [r[0] for r in reversed(rows[1:-1])]


def rim(name, points, radius, mat, closed=False):
    return line(name, [tuple(p) for p in points], radius, mat, closed)


def ribbon(name, points, normals, width, mat, thickness=.0025):
    """Flat strap lying on a surface: belts, baldrics, embroidered bands."""
    vertices = []
    for i, (p, n) in enumerate(zip(points, normals)):
        tangent = (points[min(i+1, len(points)-1)] - points[max(i-1, 0)]).normalized()
        side = tangent.cross(n).normalized()
        vertices += [tuple(p - side*width/2), tuple(p + side*width/2)]
    obj = mesh(name, vertices, [(2*i, 2*i+1, 2*i+3, 2*i+2) for i in range(len(points)-1)], mat)
    obj.modifiers.new('Strap thickness', 'SOLIDIFY').thickness = thickness
    return obj


def dome(name, centre, axis, radius, mat, spread=1.2, thickness=.0025, n=24, rows=7):
    """Spherical cap around `axis`: knee cops, couters, clasps, bosses."""
    axis = axis.normalized()
    u = axis.cross(Vector((0, 0, 1)))
    if u.length < .1: u = axis.cross(Vector((1, 0, 0)))
    u.normalize(); v = axis.cross(u).normalized()
    ring_rows = [[centre + (axis*math.cos(t) + (u*math.cos(p) + v*math.sin(p))*math.sin(t))*radius
                  for p in [k*TAU/n for k in range(n)]] for t in [spread*j/rows for j in range(1, rows+1)]]
    vertices = [tuple(centre + axis*radius)] + [tuple(p) for row in ring_rows for p in row]
    faces = [(0, 1+k, 1+(k+1) % n) for k in range(n)]
    faces += [(1+j*n+k, 1+(j+1)*n+k, 1+(j+1)*n+(k+1) % n, 1+j*n+(k+1) % n) for j in range(rows-1) for k in range(n)]
    obj = mesh(name, vertices, faces, mat)
    if thickness: obj.modifiers.new('Plate thickness', 'SOLIDIFY').thickness = thickness
    return obj, ring_rows[-1]


def stud(name, point, normal, radius, mat):
    """Small domed rivet or button seated on the surface along its normal."""
    return dome(name, point - normal*radius*.45, normal, radius, mat, 1.35, None, 12, 4)[0]


def facing_box(name, centre, normal, size, mat, bevel):
    obj = box(name, centre, size, mat, bevel)
    n = flat(normal)
    obj.rotation_euler.z = math.atan2(n.x, -n.y)
    return obj


class LegFit:
    """Measured leg volume for hose that replace the delivered trousers.

    The delivered body has no skin under the trousers, so full outfits need
    their own legs. Above the knee the hose follow the trousers slightly
    slimmer; on the bare shin they follow the skin, down inside the boots.
    """
    ZS = [.085, .112, .140, .165, .19, .22, .25, .28, .31, .34, .37, .40, .43, .46, .49, .52,
          .55, .58, .61, .64, .67, .70, .73, .76]
    N = 36

    def __init__(self, trousers, skin):
        self.trousers = surface_tree([trousers], lambda c: c.z > .29)
        self.skin = surface_tree([skin], lambda c: c.z < .47 and abs(c.x) < .21)
        self.rows = {side: self.measure(side) for side in (-1, 1)}

    def cast(self, tree, centre, n, reach=.16):
        out = []
        for i in range(n):
            hit, _n, _i, distance = tree.ray_cast(centre, radial(i*TAU/n), reach)
            out.append(distance if hit is not None else None)
        return out

    def measure(self, side):
        rows, centre = [], Vector((side*.11, -.01, 0))
        for z in self.ZS:
            weight = smooth01((z-.40)/.06)
            c = Vector((centre.x, centre.y, z))
            for _ in range(3):
                for tree in ([self.trousers, self.skin] if weight >= .5 else [self.skin, self.trousers]):
                    hits = [c + radial(i*TAU/16)*r for i, r in enumerate(self.cast(tree, c, 16)) if r]
                    if len(hits) >= 10: break
                if len(hits) >= 10:
                    c = sum(hits, Vector())/len(hits); c.z = z
            cloth, bare = self.cast(self.trousers, c, self.N), self.cast(self.skin, c, self.N)
            radii = []
            for i in range(self.N):
                rt = cloth[i]-.004 if cloth[i] else None
                rs = bare[i]+.0045 if bare[i] else None
                r = rs if rt is None else rt if rs is None else rs*(1-weight)+rt*weight
                d = radial(i*TAU/self.N)
                # Above the crotch an inward ray crosses to the other leg.
                if r is not None and d.x*side < 0:
                    r = min(r, (abs(c.x)-.004)/max(.05, -d.x*side))
                radii.append(r)
            known = [r for r in radii if r]
            radii = [r if r else sum(known)/len(known) for r in radii]
            rows.append([c, radii]); centre = c
        for _ in range(3):
            for j in range(1, len(rows)-1):
                rows[j][1] = [(a+2*b+c)/4 for a, b, c in zip(rows[j-1][1], rows[j][1], rows[j+1][1])]
                rows[j][0] = (rows[j-1][0]+rows[j][0]*2+rows[j+1][0])/4
        for row in rows: row[1] = smooth_ring(row[1], 2)
        return rows

    def sample(self, side, z):
        rows = self.rows[side]
        zs = self.ZS
        j = max(0, min(len(zs)-2, next((k for k in range(len(zs)-1) if zs[k+1] >= z), len(zs)-2)))
        t = max(0, min(1, (z-zs[j])/(zs[j+1]-zs[j])))
        c = rows[j][0].lerp(rows[j+1][0], t); c.z = z
        return c, [a*(1-t)+b*t for a, b in zip(rows[j][1], rows[j+1][1])]

    def centre(self, side, z):
        return self.sample(side, z)[0]

    def point(self, side, z, a, offset=0):
        c, radii = self.sample(side, z)
        f = (a % TAU)/TAU*self.N
        k = int(f) % self.N
        r = radii[k]*(1-(f-int(f))) + radii[(k+1) % self.N]*(f-int(f))
        return c + radial(a)*(r+offset)


def fitted_hose(legs, trousers, mat):
    """Hose from inside the boots up to the waist, under every full outfit."""
    for side in (-1, 1):
        rows = [[legs.point(side, z, i*TAU/48, .0042 * (1.0 - smooth01((z - .36) / .10))) for i in range(48)] for z in legs.ZS]
        obj = loft('fitted hose leg', rows, mat, True, .002)
        cloth_uv(obj)
    seat = duplicate(trousers, 'fitted hose seat', mat)
    for key in ['core_part', 'reference_file', 'part']:
        if key in seat: del seat[key]
    bm = bmesh.new(); bm.from_mesh(seat.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_center_median().z < .70], context='FACES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bm.normal_update()
    for v in bm.verts: v.co -= v.normal*.004
    bm.to_mesh(seat.data); bm.free(); seat.data.update()
    for uv in list(seat.data.uv_layers): seat.data.uv_layers.remove(uv)
    cloth_uv(seat)


def drape(name, tree, mat, span_top, span_bottom, hem, z_top=1.425, clearance=.009, flare=.03,
          n=48, m=24, thickness=.005, wave=None):
    """Cloth hung from the collar: each column falls from the neck and can
    only widen as it meets the shoulders, arms or back, like real cloth.
    The angular span can narrow from the shoulders to the hem, so a cape
    wraps the shoulders but hangs behind the arms."""
    columns = []
    for i in range(n+1):
        f = i/n
        a_bottom = span_bottom[0] + (span_bottom[1]-span_bottom[0])*f
        z_hem = hem(a_bottom)
        column, reach = [], 0
        for j in range(m+1):
            u = (j/m)**1.35
            s = smooth01(u*2.2)
            a0 = span_top[0] + (span_bottom[0]-span_top[0])*s
            a1 = span_top[1] + (span_bottom[1]-span_top[1])*s
            a = a0 + (a1-a0)*f
            z = z_top + (z_hem - z_top)*u
            hit, _normal = outer_hit(tree, z, a)
            if hit is not None:
                reach = max(reach, (hit - Vector((0, CY, z))).dot(radial(a)) + clearance)
            column.append([a, z, reach + flare*u*u])
        columns.append(column)
    # Soften the folds so the cloth never hugs every bump: down each column
    # below the shoulders, then sideways.
    for column in columns:
        radii = [r for _a, _z, r in column]
        for _ in range(4):
            # Only ever widen: the cloth bridges hollows, never sinks into them.
            radii = [radii[0]] + [max(radii[j], (radii[j-1]+2*radii[j]+radii[j+1])/4)
                                  for j in range(1, len(radii)-1)] + [radii[-1]]
        for j, r in enumerate(radii): column[j][2] = r
    for j in range(m+1):
        before = [columns[i][j][2] for i in range(n+1)]
        radii = smooth_ring(before, 3, closed=False)
        for i in range(n+1): columns[i][j][2] = max(radii[i], before[i] - .004)
    rows = [[Vector((0, CY, z)) + radial(a)*r for a, z, r in (columns[i][j] for i in range(n+1))] for j in range(m+1)]
    obj = loft(name, rows, mat, thickness=thickness)
    obj['drape'] = 'hung from the collar, clear of the seat'
    cloth_uv(obj)
    return rows


def limb_rings(tree, side, ts, offset, n=28, start='elbow', end='wrist'):
    """Rings fitted around an arm segment, measured from inside the sleeve."""
    a, b = anchor_position(f'{start}_{side}'), anchor_position(f'{end}_{side}')
    axis = (b-a).normalized()
    forward = Vector((0, -1, 0)); forward = (forward - axis*forward.dot(axis)).normalized()
    outward = axis.cross(forward).normalized()
    if outward.x*(1 if side == 'left' else -1) < 0: outward = -outward
    rows = []
    for t in ts:
        c = a.lerp(b, t)
        dirs = [forward*math.cos(k*TAU/n) + outward*math.sin(k*TAU/n) for k in range(n)]
        dist = []
        for d in dirs:
            hit, _n, _i, distance = tree.ray_cast(c, d, .12)
            dist.append(distance if hit is not None else None)
        known = [r for r in dist if r]
        dist = smooth_ring([r if r else sum(known)/len(known) for r in dist], 2)
        rows.append((c, [c + d*(r+offset) for d, r in zip(dirs, dist)]))
    return rows, axis, forward, outward


def cape_clasps(rows, mat, gem=None, chain=None, tree=None):
    ends = []
    for point in [rows[2][0], rows[2][-1]]:
        n = flat(point - Vector((0, CY, point.z)))
        dome('cape clasp', point - n*.008, n, .016, mat, 1.25)
        if gem: stud('clasp jewel', point + n*.006, n, .006, gem)
        ends.append(point)
    if chain and tree:
        a, b = ends
        path = []
        for k in range(9):
            t = k/8
            p = a.lerp(b, t)
            angle = math.atan2(p.y-CY, p.x)
            q, _n = on_surface(tree, p.z - .028*math.sin(math.pi*t), angle, .014)
            path.append(q)
        rim('clasp chain', path, .0024, chain)


def dagged(depth, points):
    def wave(a):
        t = (points*a/TAU) % 1
        return -depth*(1-abs(2*t-1))**1.4
    return wave


# ---------------------------------------------------------------------------
# Ranger: green tunic over the delivered trousers, brown traveller's capelet.
# ---------------------------------------------------------------------------
def ranger_gear(torso, drape_tree, arms, skin_neck):
    capelet = drape('brown adventurer capelet', drape_tree, CAPE_BROWN,
                    (-math.pi/2+.34, 1.5*math.pi-.34), (-math.pi/2+.30, 1.5*math.pi-.30),
                    lambda a: 1.14 - .075*math.sin(a) + .010*math.sin(7*a), clearance=.010, flare=.022, n=64)
    rim('capelet leather hem', [p + flat(p-Vector((0, CY, p.z)))*.002 for p in capelet[-1]], .0028, LEATHER)
    for column in (0, -1):
        rim('capelet front edge', [row[column] for row in capelet], .0026, LEATHER)
    hood_tree = surface_tree([o for o in objects if o.get('fit_persona') == persona and o.get('shop_id') == item
                              and o.type == 'MESH' and ('tunic' in o.name or 'capelet' in o.name)] + [skin_neck],
                             lambda c: c.z > 1.0)
    hood = drape('folded travelling hood', hood_tree, CAPE_BROWN, (math.pi/2-1.05, math.pi/2+1.05),
                 (math.pi/2-.85, math.pi/2+.85), lambda a: 1.20 + .10*(abs(a-math.pi/2)/.85)**1.6,
                 z_top=1.44, clearance=.007, flare=.012, n=36, m=12)
    rim('hood rolled opening', hood[0], .010, CAPE_BROWN)
    rim('hood centre seam', [row[len(row)//2] for row in hood], .0018, LEATHER_DARK)
    # Toggle clasp: two leather buttons and a cord, seated on the capelet.
    left, right = capelet[3][0], capelet[3][-1]
    for p in (left, right):
        stud('capelet toggle button', p, flat(p-Vector((0, CY, p.z))), .009, LEATHER_DARK)
    mid = (left+right)/2 + Vector((0, -.006, -.004))
    rim('capelet toggle cord', [left + Vector((0, -.004, 0)), mid, right + Vector((0, -.004, 0))], .0018, CORD)
    ell('carved toggle', mid + Vector((0, -.004, 0)), (.014, .005, .005), IVORY, 12)
    # Baldric across the chest and back, with a brass badge.
    for name, z0, z1, a0, a1 in [('leather baldric', 1.33, 1.05, FRONT-.62, FRONT+.70),
                                 ('leather baldric back', 1.30, 1.05, math.pi/2+.62, math.pi/2-.70)]:
        pts, nrms = [], []
        for k in range(26):
            s = k/25
            p, n = on_surface(torso, z0+(z1-z0)*s, a0+(a1-a0)*s, .004)
            pts.append(p); nrms.append(n)
        ribbon(name, pts, nrms, .022, LEATHER_DARK, .003)
        if 'back' not in name:
            stud('baldric brass badge', pts[9] + nrms[9]*.003, nrms[9], .013, GOLD)
            for k in (4, 15, 21):
                stud('baldric rivet', pts[k] + nrms[k]*.002, nrms[k], .0035, GOLD)
    # Two belt pouches hanging just under the belt.
    for a, size in [(FRONT+.95, (.052, .030, .060)), (FRONT-1.02, (.042, .026, .050))]:
        p, n = on_surface(torso, .985, a, 0)
        n = flat(n)
        centre = p + n*(size[1]/2+.004)
        facing_box('leather belt pouch', centre, n, size, LEATHER, .006)
        facing_box('pouch flap', centre + n*(size[1]/2+.001) + Vector((0, 0, size[2]*.22)), n,
                   (size[0]*1.06, .005, size[2]*.52), LEATHER_DARK, .002)
        stud('pouch brass stud', centre + n*(size[1]/2+.004), n, .005, GOLD)
    # Laced leather bracers on the forearms.
    for side in ('left', 'right'):
        rings, axis, forward, outward = limb_rings(arms, side, [.40, .50, .60, .70, .80, .90, .95], .006)
        loft('leather bracer', [row for _c, row in rings], LEATHER, True, .002)
        for k in (0, -1): rim('bracer rim', rings[k][1], .0022, LEATHER_DARK, True)
        out = 7  # outward direction index on a 28-point ring
        lace = []
        for j, (_c, row) in enumerate(rings[1:-1]):
            lace.append(row[out + (2 if j % 2 else -2)] + outward*.0015)
        rim('bracer lacing', lace, .0012, CORD)
    # A small laced opening at the tunic collar front.
    for k in range(3):
        z = 1.395 - k*.022
        a, _ = on_surface(torso, z, FRONT-.10, .003)
        b, _ = on_surface(torso, z-.011, FRONT+.10, .003)
        rim('collar lacing', [a, b], .0011, CORD)


# ---------------------------------------------------------------------------
# Mages: ankle-length robe, bell cuffs, cape. Black Mage is the stylized red
# variant with a dagged hem, pointed mantle and glowing runes.
# ---------------------------------------------------------------------------
def mage_gear(black, robe, torso, drape_tree, arms, hem_row, cloth, legs_hem):
    trim = GOLD
    bands = {}
    for sign in (-1, 1):
        pts, nrms = [], []
        for k in range(44):
            z = 1.385 - (1.385-legs_hem-.018)*k/43
            spread = .19 + .15*smooth01((1.0-z)/.75)
            p, n = on_surface(robe, z, FRONT+sign*spread, .0022)
            pts.append(p); nrms.append(n)
        bands[sign] = (pts, nrms)
        ribbon('robe front gold band', pts, nrms, .015 if black else .011, trim, .0015)
    if black:
        panel = []
        for k in range(44):
            z = bands[1][0][k].z
            spread = .19 + .15*smooth01((1.0-z)/.75)
            panel.append([on_surface(robe, z, FRONT+spread*(2*i/10-1), .0014)[0] for i in range(11)])
        loft('black embroidered front panel', panel, BLACK_CLOTH)
        for z in [.92, .78, .64, .50, .36]:
            p, n = on_surface(robe, z, FRONT, .004)
            prism('glowing ember rune', [(0, .022), (.011, 0), (0, -.022), (-.011, 0)], p, .003, EMBER)
            for dx in (-.018, .018):
                q, m_ = on_surface(robe, z, FRONT+dx/.2, .003)
                stud('rune gold dot', q, m_, .003, trim)
    else:
        for z in [.84, .64, .44]:
            p, _n = on_surface(robe, z, FRONT, .004)
            star('embroidered gold star', p, .017, trim, 4)
    # Gold hem band following the real hem, plus a second band above it.
    rim('robe hem gold band', [p + flat(p-Vector((0, CY, p.z)))*.002 for p in hem_row], .003, trim, True)
    upper = []
    for i in range(64):
        a = i*TAU/64
        z = max(p.z for p in hem_row) + (.06 if black else .045)
        upper.append(on_surface(robe, z, a, .0015)[0])
    rim('robe upper hem band', upper, .0022, trim, True)
    # Chest jewel in a gold setting, seated on the robe.
    p, n = on_surface(torso, 1.262, FRONT, .006)
    prism('arcane chest crystal', [(0, .036), (.022, 0), (0, -.036), (-.022, 0)], p, .014, RUBY if black else GEM)
    rim('chest crystal gold setting', [p + Vector((.030*math.cos(t), .004, .046*math.sin(t))) for t in [k*TAU/24 for k in range(24)]], .0022, trim, True)
    # Bell cuffs opening at the wrist, flared away from the hips.
    bell_cuffs(arms, BLACK_CLOTH if black else cloth, trim)
    # Cape.
    cape = drape('draped travelling cape', drape_tree, BLACK_CLOTH if black else MAGE_CAPE,
                 (-.48, math.pi+.48), (.32, math.pi-.32), lambda a: .34 + .05*abs(math.cos(a)),
                 clearance=.008, flare=.05, n=44, m=28)
    rim('cape gold edge', [row[0] for row in cape] + cape[-1] + [row[-1] for row in reversed(cape)], .0028, trim)
    if black:
        mantle_tree = surface_tree([o for o in objects if o.get('fit_persona') == persona and o.get('shop_id') == item
                                    and o.type == 'MESH' and ('tunic' in o.name or 'cape' in o.name)], lambda c: c.z > 1.0)
        wave = dagged(.05, 9)
        mantle = drape('pointed shoulder mantle', mantle_tree, BLACK_CLOTH, (-math.pi/2+.26, 1.5*math.pi-.26),
                       (-math.pi/2+.22, 1.5*math.pi-.22), lambda a: 1.19 - .05*math.sin(a) + wave(a),
                       clearance=.008, flare=.03, n=90, m=12)
        rim('mantle gold edge', mantle[-1], .0024, trim)
        for column in (0, -1): rim('mantle front edge', [row[column] for row in mantle], .0024, trim)
        left, right = mantle[3][0], mantle[3][-1]
        for p in (left, right):
            stud('mantle ruby clasp', p, flat(p-Vector((0, CY, p.z))), .011, RUBY)
        rim('mantle clasp chain', [left, (left+right)/2 + Vector((0, -.006, -.022)), right], .0022, trim)
        # Sash tails from the belt, with dagged ends.
        for a, z_end in [(FRONT+.40, .70), (FRONT+.58, .74)]:
            pts, nrms = [], []
            for k in range(14):
                z = 1.012 - (1.012-z_end)*k/13
                p, n = on_surface(robe, z, a + .03*math.sin(k*.5), .006)
                pts.append(p); nrms.append(n)
            ribbon('black sash tail', pts, nrms, .034, BLACK_CLOTH, .002)
            stud('sash gold weight', pts[-1] + nrms[-1]*.002, nrms[-1], .007, trim)
    else:
        cape_clasps(cape, GOLD, GEM, GOLD, torso)


# ---------------------------------------------------------------------------
# Shared tailoring pieces for the level 7-10 outfits.
# ---------------------------------------------------------------------------
def surface_path(tree, z0, z1, a0, a1, offset, count=26, wobble=0):
    pts, nrms = [], []
    for k in range(count):
        s = k/(count-1)
        p, n = on_surface(tree, z0+(z1-z0)*s, a0+(a1-a0)*s + wobble*math.sin(s*TAU*2), offset)
        pts.append(p); nrms.append(n)
    return pts, nrms


def body_panel(name, tree, z_top, z_bottom, centre, half, mat, offset=.003, rows=34, cols=10):
    """Cloth panel lying on the robe: tabards, aprons, embroidered fronts.
    `half(z)` is the half-width in radians at each height."""
    grid = []
    for j in range(rows):
        z = z_top + (z_bottom-z_top)*j/(rows-1)
        w = half(z)
        grid.append([on_surface(tree, z, centre + w*(2*i/cols-1), offset)[0] for i in range(cols+1)])
    loft(name, grid, mat)
    return grid


def bell_cuffs(arms, mat, trim, growth=(1.0, 1.06, 1.18, 1.34, 1.52), seam=True):
    # Flared, but within reach of the bent weapon arm (arm_pose.CUFF_FLARE):
    # a cuff opening wider or running further over the hand would be left
    # hanging when the forearm bends.
    for side in ('left', 'right'):
        rings, axis, forward, outward = limb_rings(arms, side, [.62, .70, .78, .86, .93], .005)
        rows = []
        for k, (c, row) in enumerate(rings):
            grow = growth[k]
            rows.append([c + (p-c)*(1 + (grow-1)*max(.15, .6 + .4*(p-c).normalized().dot(outward))) + axis*(.002*k*k)
                         for p in row])
        loft('flared bell cuff', rows, mat, True, .0025)
        rim('bell cuff gold trim', rows[-1], .0026, trim, True)
        if seam: rim('bell cuff seam', rows[0], .0016, trim, True)


def hem_bands(tree, hem_row, trim, gap, second=True):
    rim('robe hem gold band', [p + flat(p-Vector((0, CY, p.z)))*.002 for p in hem_row], .003, trim, True)
    if second:
        z = max(p.z for p in hem_row) + gap
        rim('robe upper hem band', [on_surface(tree, z, i*TAU/64, .0015)[0] for i in range(64)], .0022, trim, True)


def hooded(tree_parts, mat, trim=None, depth=1.20):
    tree = surface_tree(tree_parts, lambda c: c.z > 1.0)
    hood = drape('folded travelling hood', tree, mat, (math.pi/2-1.05, math.pi/2+1.05),
                 (math.pi/2-.85, math.pi/2+.85), lambda a: depth + .10*(abs(a-math.pi/2)/.85)**1.6,
                 z_top=1.44, clearance=.007, flare=.012, n=36, m=12)
    rim('hood rolled opening', hood[0], .010, mat)
    if trim: rim('hood gold edge', [p + Vector((0, 0, -.004)) for p in hood[0]], .0022, trim)
    return hood


def mine(*words):
    return [o for o in objects if o.get('fit_persona') == persona and o.get('shop_id') == item
            and o.type == 'MESH' and any(w in o.name for w in words)]


def vial(name, base, normal, glass, liquid, height=.034, radius=.008):
    """Small corked potion bottle standing on a strap or belt."""
    n = flat(normal)
    centre = base + n*(radius+.002)
    ell(name+' glass bulb', centre + Vector((0, 0, height*.30)), (radius, radius, radius*1.15), glass, 14)
    ell(name+' glowing draught', centre + Vector((0, 0, height*.24)), (radius*.78, radius*.78, radius*.8), liquid, 12)
    rim(name+' glass neck', [centre + Vector((0, 0, height*.55)), centre + Vector((0, 0, height*.80))], radius*.38, glass)
    rim(name+' cork', [centre + Vector((0, 0, height*.80)), centre + Vector((0, 0, height*.95))], radius*.42, LEATHER)


def horseshoe(name, centre, normal, radius, mat, nails=None, thickness=.0028, tree=None):
    """Lucky horseshoe, open at the top, lying on a surface. With `tree`
    every point is projected onto that curved surface, so it never sinks."""
    n = flat(normal) if abs(normal.z) < .9 else normal.normalized()
    side = Vector((0, 0, 1)).cross(n).normalized()
    up = n.cross(side).normalized()
    arc = [centre + n*thickness + side*math.cos(t)*radius + up*math.sin(t)*radius*1.12
           for t in [math.pi/2 + .62 + (TAU-1.24)*k/30 for k in range(31)]]
    if tree:
        projected = []
        for p in arc:
            hit, hn, _i, _d = tree.ray_cast(p + n*.08, -n, .2)
            projected.append(hit + (hn if hn.dot(n) > 0 else -hn)*thickness*1.3 if hit is not None else p)
        arc = projected
    rim(name, arc, thickness, mat)
    for k in (4, 9, 21, 26):
        stud(name+' nail', arc[k] + n*thickness*.8, n, thickness*.75, nails or mat)
    for k in (0, -1):
        stud(name+' heel', arc[k], n, thickness*1.15, mat)
    return arc


# ---------------------------------------------------------------------------
# Level 1 - Bard: only a colour, a sash and a pin over the base trousers.
# ---------------------------------------------------------------------------
def bard_gear(torso):
    """A baldric: one silk strap from the left hip over the right shoulder
    seam and down the back, both ends tucked under the belt.

    Horizontal rays (surface_path) lay it on the chest and back; over the
    shoulder, where they cannot reach, it follows the section of the tunic by
    the plane through the shoulder apex. The whole width is then laid on the
    tunic's outer surface, met by a ray from outside, so it neither floats
    nor sinks between the two sides of the cloth.
    """
    width, outer, thickness = .026, .0032, .0018

    def laid(p, lift=outer):
        d = (p - Vector((0, CY, min(p.z - .06, 1.30)))).normalized()
        hit, normal, _index, _distance = torso.ray_cast(p + d*.05, -d, .1)
        if hit is None: raise ValueError(f'bard/{persona}: the baldric left the tunic at {tuple(p)}')
        if normal.dot(d) < 0: normal = -normal
        return hit + normal*lift, normal

    pts, nrms = surface_path(torso, 1.34, 1.05, FRONT-.60, FRONT+.66, .004)
    front = surface_path(torso, 1.34, 1.04, FRONT-.60, FRONT+.703, .004, 40)[0]
    back = surface_path(torso, 1.31, 1.04, math.pi/2+.60, math.pi/2-.703, .004, 37)[0]
    top_f, top_b = front[0], back[0]
    middle = (top_f + top_b)/2
    hit = torso.ray_cast(Vector((middle.x - .028, middle.y, 1.75)), Vector((0, 0, -1)), .6)[0]
    if hit is None: raise ValueError(f'bard/{persona}: no shoulder under the baldric')
    plane = (hit - top_f).cross(top_b - top_f).normalized()
    centre = middle - Vector((0, 0, .06))
    centre -= plane*(centre - top_f).dot(plane)
    u = (top_f - centre).normalized()
    w = plane.cross(u)
    if (hit - centre).dot(w) < 0: w = -w
    end = math.atan2((top_b - centre).dot(w), (top_b - centre).dot(u)) % TAU
    bridge = []
    for k in range(1, 36):
        d = u*math.cos(end*k/36) + w*math.sin(end*k/36)
        point = torso.ray_cast(centre + d*.4, -d, .4)[0]
        if point is None or (bridge and (point - bridge[-1]).length > .03) or point.z < min(top_f.z, top_b.z) - .01:
            raise ValueError(f'bard/{persona}: the baldric lost the shoulder at step {k}')
        bridge.append(point)
    path = list(reversed(front)) + bridge + back
    lengths = [0.]
    for a, b in zip(path, path[1:]): lengths.append(lengths[-1] + (b - a).length)
    count = int(lengths[-1]/.005)
    line_pts, j = [], 0
    for k in range(count + 1):
        s = lengths[-1]*k/count
        while j < len(lengths) - 2 and lengths[j + 1] < s: j += 1
        t = (s - lengths[j])/max(1e-9, lengths[j + 1] - lengths[j])
        line_pts.append(laid(path[j].lerp(path[j + 1], t))[0])

    def blurred(values, sigma):
        """Gaussian along the strap; the window shrinks so both ends stay put."""
        reach, out = int(3*sigma), []
        for i in range(len(values)):
            r = min(reach, i, len(values) - 1 - i)
            weights = [math.exp(-.5*(k/sigma)**2) for k in range(-r, r + 1)]
            out.append(sum((values[i + k]*wk for k, wk in zip(range(-r, r + 1), weights)), values[i]*0)/sum(weights))
        return out
    # A strap under tension: no kink where the chest and back paths meet the
    # shoulder, still laid on the tunic.
    for sigma in (9, 6, 4):
        line_pts = [laid(p)[0] for p in blurred(line_pts, sigma)]
    normals = [n.normalized() for n in blurred([laid(p)[1] for p in line_pts], 4)]

    def on_cloth(p, normal, lift=outer):
        hit = torso.ray_cast(p + normal*.03, -normal, .06)[0]
        return hit + normal*lift if hit is not None else laid(p, lift)[0]
    rows = []
    for i, (p, normal) in enumerate(zip(line_pts, normals)):
        tangent = (line_pts[min(i + 2, len(line_pts) - 1)] - line_pts[max(i - 2, 0)]).normalized()
        side = tangent.cross(normal).normalized()
        rows.append([on_cloth(p + side*width*.5*s, normal) for s in (-1, -.5, 0, .5, 1)])
    # Silk spans the small folds of the tunic instead of tracing them; no point
    # ends up closer to the cloth than its thickness allows.
    for k in range(5):
        column = blurred([row[k] for row in rows], 2)
        for row, p, normal in zip(rows, column, normals):
            hit = torso.ray_cast(p + normal*.03, -normal, .06)[0]
            row[k] = p if hit is None or (p - hit).dot(normal) >= outer - .0004 else hit + normal*outer
    n = len(rows[0])
    faces = [(i*n + k, i*n + k + 1, (i + 1)*n + k + 1, (i + 1)*n + k) for i in range(len(rows) - 1) for k in range(n - 1)]
    sash = mesh('rose silk sash', [tuple(p) for row in rows for p in row], faces, BARD_SASH)
    facing = sum((sash.data.polygons[f].normal.dot(normals[f//(n - 1)]) for f in range(0, len(faces), 7)), 0.)
    if facing < 0: sash.data.flip_normals()
    sash.modifiers.new('Strap thickness', 'SOLIDIFY').thickness = thickness
    # The music pin stays on the chest, seated on the strap.
    near = min(range(len(line_pts)), key=lambda i: (line_pts[i] - pts[8]).length)
    star('small music pin', line_pts[near] + normals[near]*.0024, .012, GOLD, 5)


# ---------------------------------------------------------------------------
# Level 7 - Cartographer: knee-length explorer coat, map satchel, compass,
# spyglass and a short capelet.
# ---------------------------------------------------------------------------
def cartographer_gear(coat, torso, drape_tree, arms, hem_row, legs_hem):
    trim, brass = GOLD, GOLD
    # Leather plackets and a row of brass buttons down the coat front.
    for sign in (-1, 1):
        pts, nrms = surface_path(coat, 1.37, legs_hem+.02, FRONT+sign*.16, FRONT+sign*.24, .0022, 40)
        ribbon('coat leather placket', pts, nrms, .016, LEATHER, .0018)
    for k in range(6):
        z = 1.32 - k*.052
        p, n = on_surface(torso, z, FRONT, .004)
        stud('brass coat button', p, n, .0055, brass)
    hem_bands(coat, hem_row, LEATHER, .035)
    # Turned-back cuffs, leather edged.
    for side in ('left', 'right'):
        rings, axis, _f, _o = limb_rings(arms, side, [.80, .88, .96], .006)
        loft('turned-back coat cuff', [row for _c, row in rings], CARTO_DARK, True, .0022)
        for k in (0, -1): rim('coat cuff leather edge', rings[k][1], .0022, LEATHER, True)
        stud('cuff brass button', rings[1][1][7] + _o*.004, _o, .0045, brass)
    # Short shoulder capelet with a gold edge and a compass-rose clasp.
    capelet = drape('explorer shoulder capelet', drape_tree, CARTO_DARK,
                    (-math.pi/2+.30, 1.5*math.pi-.30), (-math.pi/2+.27, 1.5*math.pi-.27),
                    lambda a: 1.17 - .06*math.sin(a), clearance=.010, flare=.02, n=64)
    rim('capelet gold hem', [p + flat(p-Vector((0, CY, p.z)))*.002 for p in capelet[-1]], .0024, trim)
    for column in (0, -1): rim('capelet front edge', [row[column] for row in capelet], .0024, trim)
    left, right = capelet[3][0], capelet[3][-1]
    for q in (left, right): stud('capelet brass clasp', q, flat(q-Vector((0, CY, q.z))), .008, brass)
    clasp_chain(left, right, .010, brass)
    mid = (left+right)/2 + Vector((0, 0, -.022))
    n = flat(mid - Vector((0, CY, mid.z)))
    prism('compass rose clasp', star_shape(.016, 4, .36), mid + n*.009, .003, brass)
    # Satchel strap across the chest to a flat leather map satchel on the
    # right hip, its rolled maps peeking out under the flap.
    pts, nrms = surface_path(torso, 1.34, 1.00, FRONT+.62, FRONT-.98, .005, 30)
    ribbon('map satchel strap', pts, nrms, .022, LEATHER_DARK, .003)
    for k in (6, 14): stud('strap brass rivet', pts[k] + nrms[k]*.0025, nrms[k], .0034, brass)
    q, n = on_surface(coat, .92, FRONT-1.06, 0)
    n = flat(n); side_t = Vector((0, 0, 1)).cross(n).normalized()
    bag = q + n*.020
    facing_box('leather map satchel', bag, n, (.092, .030, .086), LEATHER, .009)
    facing_box('map satchel flap', bag + n*.016 + Vector((0, 0, .018)), n, (.096, .006, .050), LEATHER_DARK, .004)
    stud('map satchel brass clasp', bag + n*.021 + Vector((0, 0, -.004)), n, .0055, brass)
    for k, (dx, r) in enumerate(((-.024, .0085), (-.008, .0075), (.010, .0070))):
        base = bag + side_t*dx - n*.002 + Vector((0, 0, .036))
        rim('rolled parchment map', [base, base + Vector((0, 0, .030 - .006*k))], r, IVORY)
        rim('map ribbon tie', [base + Vector((0, 0, .012)), base + Vector((0, 0, .016))], r + .0008, RED)
    # Brass compass on the belt and a spyglass hanging at the left hip.
    p, n = on_surface(torso, .985, FRONT+.70, 0)
    n = flat(n)
    _c, ring_edge = dome('brass compass case', p + n*.004, n, .022, brass, .95)
    rim('compass rim', ring_edge, .0022, brass, True)
    dome('compass glass', p + n*.010, n, .018, GLASS, .55, None)
    rim('compass needle', [p + n*.025 + Vector((0, 0, .012)), p + n*.025 + Vector((0, 0, -.012))], .0016, RUBY)
    rim('compass chain', [on_surface(torso, 1.035, FRONT+.62, .010)[0], p + n*.004 + Vector((0, 0, .022))], .0014, brass)
    p, n = on_surface(coat, .96, FRONT+1.22, .018)
    n = flat(n)
    rim('spyglass leather body', [p, p + Vector((0, 0, -.13))], .012, LEATHER)
    rim('spyglass brass tube', [p + Vector((0, 0, -.13)), p + Vector((0, 0, -.18))], .0095, brass)
    for z in (0, -.06, -.13): rim('spyglass brass ring', [p + Vector((.013*math.cos(t), .013*math.sin(t), z)) for t in [k*TAU/16 for k in range(16)]], .0020, brass, True)
    rim('spyglass strap', [on_surface(torso, 1.02, FRONT+1.16, .004)[0], p], .003, LEATHER_DARK)
    # Leather bracers on the forearms, laced on their outer side.
    for side in ('left', 'right'):
        rings, _a, _f, outward = limb_rings(arms, side, [.46, .54, .62, .70, .76], .006)
        loft('leather bracer', [row for _c, row in rings], LEATHER, True, .002)
        for k in (0, -1): rim('bracer rim', rings[k][1], .0020, LEATHER_DARK, True)
        lace = []
        for k, (c, row) in enumerate(rings):
            for idx in ((5, 9) if k % 2 == 0 else (9, 5)):
                lace.append(row[idx] + (row[idx]-c).normalized()*.0022)
        rim('bracer lacing', lace, .0010, CORD)


# ---------------------------------------------------------------------------
# Level 8 - Healer: ivory robe, teal tabard with a gold leaf-and-cup sigil,
# hood, bell cuffs, remedy satchel and belt vials.
# ---------------------------------------------------------------------------
def healer_gear(robe, torso, drape_tree, arms, hem_row, legs_hem, skin):
    half = lambda z: .30 + .06*smooth01((1.0-z)/.6)
    front = body_panel('teal healer tabard', robe, 1.36, legs_hem+.07, FRONT, half, HEALER_TEAL)
    back = body_panel('teal healer tabard back', robe, 1.33, legs_hem+.07, math.pi/2, half, HEALER_TEAL)
    for grid in (front, back):
        rim('tabard gold edge', outline(grid), .0022, GOLD, True)
        # A gold band where the tunic meets the robe skirt, just under the belt.
        row = min(grid, key=lambda r: abs(r[0].z - .995))
        rim('tabard waist gold band', [p + flat(p-Vector((0, CY, p.z)))*.002 for p in row], .0040, GOLD)
        rim('tabard inner gold line', [row[1] for row in grid[1:-1]] + [row[-2] for row in reversed(grid[1:-1])], .0012, GOLD)
    # Leaf-and-cup sigil, embroidered on the tabard: a gold cup between two
    # leaves, and a column of small stars below.
    tabard = surface_tree(mine('teal healer tabard'))
    cup = [(-.020, .014), (.020, .014), (.013, -.006), (.004, -.012), (.004, -.022),
           (.012, -.027), (-.012, -.027), (-.004, -.022), (-.004, -.012), (-.013, -.006)]
    cup = [(x*1.3, z*1.3) for x, z in cup]
    surface_badge(tabard, 'healer cup', cup, GOLD, .0018, FRONT, 1.218, .0009)
    for s in (-1, 1):
        phi = -.65*s
        leaf = [(s*.013 + x*math.cos(phi) - z*math.sin(phi), -.013 + x*math.sin(phi) + z*math.cos(phi))
                for x, z in leaf_shape(.039, .011)]
        surface_badge(tabard, 'healer leaf', leaf, GOLD, .0016, FRONT, 1.218, .0004)
    for z in (.90, .78, .66):
        surface_badge(tabard, 'embroidered healer star', star_shape(.011, 4, .38), GOLD, .0014, FRONT, z, .0004)
    hem_bands(robe, hem_row, GOLD, .05)
    bell_cuffs(arms, HEALER_TEAL, GOLD)
    # Short ivory mantle over the shoulders.
    mantle_tree = surface_tree(mine('tunic', 'tabard'), lambda c: c.z > 1.0)
    mantle = drape('ivory shoulder mantle', mantle_tree, HEALER_IVORY,
                   (-math.pi/2+.30, 1.5*math.pi-.30), (-math.pi/2+.27, 1.5*math.pi-.27),
                   lambda a: 1.215 - .045*math.sin(a) + .012*math.cos(6*a), clearance=.008, flare=.018, n=72, m=10)
    rim('mantle gold edge', mantle[-1], .0022, GOLD)
    for column in (0, -1): rim('mantle front edge', [row[column] for row in mantle], .0022, GOLD)
    left, right = mantle[2][0], mantle[2][-1]
    for q in (left, right): stud('mantle pearl clasp', q, flat(q-Vector((0, CY, q.z))), .009, IVORY)
    clasp_chain(left, right, .018, GOLD)
    hooded(mine('tunic', 'mantle') + [skin], HEALER_TEAL, GOLD, 1.25)
    # Remedy satchel on a strap, and vials on the belt.
    pts, nrms = surface_path(torso, 1.31, .99, FRONT-.75, FRONT+.92, .006)
    ribbon('satchel strap', pts, nrms, .018, LEATHER, .0025)
    q, n = on_surface(robe, .93, FRONT+1.02, 0)
    n = flat(n)
    centre = q + n*.022
    facing_box('remedy satchel', centre, n, (.075, .036, .070), LEATHER, .008)
    facing_box('satchel flap', centre + n*.019 + Vector((0, 0, .016)), n, (.078, .005, .040), LEATHER_DARK, .003)
    stud('satchel gold leaf clasp', centre + n*.022, n, .006, GOLD)
    for k, a in enumerate((FRONT-.55, FRONT-.78, FRONT-1.00)):
        q, n = on_surface(torso, 1.00, a, .006)
        vial('belt remedy vial', q + Vector((0, 0, -.045)), n, GLASS_CLEAR, [HEAL_GLOW, GEM, HEAL_GLOW][k])


# ---------------------------------------------------------------------------
# Level 9 - Alchemist: amber coat-robe, charcoal leather apron, bandolier of
# glowing vials, gauntlets, belt goggles and a mantle with glowing sigils.
# ---------------------------------------------------------------------------
def alchemist_gear(robe, torso, drape_tree, arms, hem_row, legs_hem):
    half = lambda z: .40 + .10*smooth01((1.0-z)/.55)
    apron = body_panel('charcoal leather apron', robe, 1.30, legs_hem+.10, FRONT, half, ALCH_APRON, .0022)
    rim('apron stitched edge', outline(apron), .0020, GOLD, True)
    for s in (0, -1):
        top = apron[0][s]
        neck = on_surface(torso, 1.40, FRONT+(.55 if s else -.55), .006)[0]
        rim('apron neck strap', [top, neck], .0030, LEATHER_DARK)
    apron_tree = surface_tree(mine('charcoal leather apron'))
    pocket = headwear.rrect(.058, .060, .008)
    for a in (FRONT-.20, FRONT+.20):
        surface_badge(apron_tree, 'apron tool pocket', pocket, LEATHER_DARK, .0030, a, .865, .0004)
        for s in (-1, 1):
            q, n = on_surface(apron_tree, .893, a + s*.026/.165, .0034)
            stud('pocket brass rivet', q, n, .0030, GOLD)
    hem_bands(robe, hem_row, GOLD, .045)
    # Scorched, darker band at the hem of the robe.
    rim('scorched hem', [on_surface(robe, max(p.z for p in hem_row)+.018, i*TAU/64, .001)[0] for i in range(64)], .004, ALCH_SCORCH, True)
    # Bandolier of glowing vials.
    pts, nrms = surface_path(torso, 1.34, 1.02, FRONT-.64, FRONT+.74, .012)
    ribbon('vial bandolier', pts, nrms, .026, LEATHER_DARK, .004)
    for k, idx in enumerate((6, 10, 14, 18)):
        vial('bandolier potion', pts[idx] + nrms[idx]*.004 - Vector((0, 0, .016)), nrms[idx], GLASS_CLEAR,
             [ALCH_GREEN, ALCH_VIOLET, AMBER, ALCH_GREEN][k], .038, .0085)
        rim('vial loop', [pts[idx] + nrms[idx]*.004 + Vector((s*.010, 0, .006)) for s in (-1, 1)], .0022, LEATHER)
    # Leather gauntlets with brass cuffs.
    for side in ('left', 'right'):
        rings, _a, _f, outward = limb_rings(arms, side, [.62, .72, .82, .92, .98], .007)
        rows = [[c + (p-c)*(1 + .10*k) for p in row] for k, (c, row) in enumerate(rings)]
        loft('leather alchemist gauntlet', rows, ALCH_APRON, True, .0025)
        rim('gauntlet brass cuff', rows[0], .0030, GOLD, True)
        rim('gauntlet brass trim', rows[-1], .0022, GOLD, True)
        for k in (1, 3): stud('gauntlet rivet', rows[k][7] + outward*.003, outward, .0035, GOLD)
    # Brass goggles hanging from the belt.
    p, n = on_surface(robe, .955, FRONT+.95, .012)
    n = flat(n); side = Vector((0, 0, 1)).cross(n).normalized()
    for s in (-1, 1):
        c = p + side*s*.022
        _o, edge = dome('goggle brass frame', c, n, .016, GOLD, .9)
        rim('goggle frame rim', edge, .0020, GOLD, True)
        dome('goggle green lens', c + n*.004, n, .013, ALCH_GREEN, .5, None)
    rim('goggle strap', [p + side*.038, on_surface(torso, 1.00, FRONT+1.20, .004)[0]], .0030, LEATHER_DARK)
    # A long charcoal cape completes the silhouette.
    cape = drape('draped travelling cape', drape_tree, ALCH_MANTLE, (-.48, math.pi+.48), (.32, math.pi-.32),
                 lambda a: .30 + .05*abs(math.cos(a)), clearance=.010, flare=.05, n=44, m=28)
    rim('cape gold edge', [row[0] for row in cape] + cape[-1] + [row[-1] for row in reversed(cape)], .0028, GOLD)
    # Mantle with glowing alchemical sigils, over the cape.
    mantle_tree = surface_tree(mine('tunic', 'apron', 'bandolier', 'cape'), lambda c: c.z > 1.0)
    mantle = drape('alchemist mantle', mantle_tree, ALCH_MANTLE,
                   (-math.pi/2+.28, 1.5*math.pi-.28), (-math.pi/2+.24, 1.5*math.pi-.24),
                   lambda a: 1.20 - .05*math.sin(a) + dagged(.022, 14)(a), clearance=.012, flare=.022, n=96, m=11)
    rim('mantle gold edge', mantle[-1], .0024, GOLD)
    for column in (0, -1): rim('mantle front edge', [row[column] for row in mantle], .0024, GOLD)
    # Glowing alchemical signs embroidered on the mantle: fire, water and air.
    mantle_surface = surface_tree(mine('alchemist mantle'))
    up = [(0, .017), (.0150, -.0090), (-.0150, -.0090)]
    down = [(x, -z) for x, z in reversed(up)]
    for k, (column, shape) in enumerate(((len(mantle[0])//2, up), (len(mantle[0])//2 - 18, down), (len(mantle[0])//2 + 18, up))):
        q = mantle[6][column]
        heading = math.atan2(q.y-CY, q.x)
        surface_badge(mantle_surface, 'glowing alchemical sign', shape, ALCH_GREEN if k != 1 else ALCH_VIOLET, .0016, heading, q.z, .0006)
        if k == 2:
            surface_badge(mantle_surface, 'alchemical air bar', headwear.rrect(.026, .0034, .0012), ALCH_GREEN, .0018, heading, q.z, .0012)
    left, right = mantle[3][0], mantle[3][-1]
    for q in (left, right): stud('mantle brass clasp', q, flat(q-Vector((0, CY, q.z))), .010, GOLD)
    clasp_chain(left, right, .012, GOLD)
    # The philosopher's stone hangs from the chain in a gold bezel.
    q = (left+right)/2 + Vector((0, 0, -.034))
    n = flat(q - Vector((0, CY, q.z)))
    q = q + n*.010
    tag(headwear.gem('philosopher stone', q, n, .0115, .010, 10, 1.25, hint=(1, 0, 0)), 'philosopher stone', ALCH_GREEN)
    rim('stone gold bezel', [q - n*.002 + (Vector((0, 0, 1))*math.sin(t)*1.25 + Vector((0, 0, 1)).cross(n).normalized()*math.cos(t))*.0122
                             for t in [k*TAU/24 for k in range(24)]], .0019, GOLD, True)


# ---------------------------------------------------------------------------
# Warrior, Knight, Horse Keeper and the King of Class Odyssey share one plate
# harness in four finishes. Each plate is forged in one piece and measured on
# the hero: a smooth swell and a medial ridge give it volume, never a ball.
# Articulated pieces overlap like real lames: breastplate over the fauld,
# fauld over the tassets, knee and elbow cops over their lames, with a fan on
# the outer side of each joint.
# ---------------------------------------------------------------------------
_FLEUR = [(0, .052), (.004, .046), (.0075, .036), (.0078, .026), (.006, .019), (.009, .022), (.014, .031),
          (.020, .036), (.0245, .033), (.0252, .026), (.0215, .019), (.016, .0145), (.0125, .0118),
          (.0135, .0060), (.0105, .0020), (.0105, -.002)]
FLEUR_DE_LIS = [(x*.62, (z-.025)*.62) for x, z in _FLEUR + [(-x, z) for x, z in reversed(_FLEUR)]]
ARMOUR_TIERS = {'story-keeper': ('#9A8A70', .30, .80), 'honor-knight': ('#8A9AA8', .30, .80),
                'horse-keeper': ('#C2CBD1', .26, .85), 'realm-sovereign': ('#C9993A', .28, .92)}


def plate(name, rows, mat, edge, kind, edge_radius=.0018, thickness=.003):
    """A plate lofted through `rows`, its border rolled in `edge` (none if None)."""
    obj = loft(name, rows, mat, thickness=thickness)
    obj['armour_construction'] = kind
    if edge is not None:
        # The King's gilded plates are framed by bolder blued-steel rolls.
        rim(name+' rolled edge', outline(rows), edge_radius*(1.45 if item == 'realm-sovereign' else 1), edge, True)
    return obj


def join_parts(parts):
    """Merge parts sharing one material and modifier stack into a single mesh,
    so repeated details (lacing, knots) cost one draw call."""
    parts = [p for p in parts if p is not None and p.type == 'MESH']
    if len(parts) < 2:
        return parts[0] if parts else None
    keep = parts[0]
    with bpy.context.temp_override(active_object=keep, object=keep, selected_objects=parts,
                                   selected_editable_objects=parts):
        bpy.ops.object.join()
    gone = {id(p) for p in parts[1:]}
    objects[:] = [o for o in objects if id(o) not in gone]
    return keep


def outwards(p):
    return flat(p - Vector((0, CY, p.z)))


def torso_point(shirt, z, a):
    """The shirt surface at height z and heading a (contours cached every 2 mm)."""
    k = math.floor(z/.002)
    z0, z1 = round(k*.002, 6), round((k+1)*.002, 6)
    p = contour_point(shirt, z0, a, 0).lerp(contour_point(shirt, z1, a, 0), (z-z0)/.002)
    p.z = z
    return p


def heading_gap(a, centre):
    return abs((a-centre+math.pi) % TAU - math.pi)


def plate_offset(a, z, z_lo, z_hi, base, swell=0., ridge=0., centre=FRONT):
    """Distance of a body plate from the shirt: `base` on its border, plus a
    swell that lifts it off the body's small bumps and a medial ridge."""
    lo, hi = z_lo(a), z_hi(a)
    lift = math.sin(math.pi*min(1., max(0., (z-lo)/max(1e-6, hi-lo))))**.5
    d = heading_gap(a, centre)
    return base + swell*math.cos(min(1., d/1.45)*math.pi/2)**2*lift + ridge*max(0., 1-d/.07)*(.4+.6*lift)


def body_plate(shirt, name, mat, edge, span, z_lo, z_hi, base, swell=0., ridge=0., centre=FRONT,
               n=40, m=16, kind='anatomical fitted plate', roll=.0022):
    """A plate forged around the torso between two headings, its medial ridge
    down `centre` (see plate_offset)."""
    rows = []
    for j in range(m+1):
        row = []
        for i in range(n+1):
            a = span[0]+(span[1]-span[0])*i/n
            z = z_lo(a)+(z_hi(a)-z_lo(a))*j/m
            row.append(torso_point(shirt, z, a) + radial(a)*plate_offset(a, z, z_lo, z_hi, base, swell, ridge, centre))
        rows.append(row)
    plate(name, rows, mat, edge, kind, roll)
    return rows


def plate_badge(shirt, name, shape, mat, thickness, centre_a, centre_z, z_lo, z_hi, base, swell=0.,
                lift=-.0003, radius=.165):
    """A flat 2D shape (metres) moulded onto a body plate: its back follows the
    plate (`lift` above it), so no edge lifts off the curved surface."""
    def place(s, t):
        a, z = centre_a + s/radius, centre_z + t
        p = torso_point(shirt, z, a) + radial(a)*(plate_offset(a, z, z_lo, z_hi, base, swell, 0., centre_a) + lift)
        return p, outwards(p)
    return tag(headwear.plate(name, shape, place, thickness), name, mat)


def surface_badge(tree, name, shape, mat, thickness, centre_a, centre_z, offset, radius=.165):
    """A flat 2D shape (metres) laid on any garment, measured on its surface
    (`tree`) point by point, so it bends with the cloth instead of floating."""
    def place(s, t):
        p, n = on_surface(tree, centre_z + t, centre_a + s/radius, offset)
        return p, n
    return tag(headwear.plate(name, shape, place, thickness), name, mat)


def clasp_chain(a, b, sag, mat, links=None):
    """Chain of interlocking gold links hanging between two clasps."""
    links = links or max(5, int((b-a).length/.011))
    tangent = (b-a).normalized()
    for k in range(links):
        t = (k+.5)/links
        q = a.lerp(b, t) + Vector((0, 0, -sag*math.sin(math.pi*t)))
        out = flat(q - Vector((0, CY, q.z)))
        torus('clasp chain link', q + out*.004, tangent*1.45, out if k % 2 == 0 else Vector((0, 0, 1)), .0048, .0012, mat, 20, 8)


def leaf_shape(length, width, n=12):
    """Pointed leaf outline, stem at the origin, tip at +length."""
    side = [(width*math.sin(math.pi*k/n)**.9*(1-.15*k/n), length*k/n) for k in range(1, n)]
    return [(0, 0)] + side + [(0, length)] + [(-x, z) for x, z in reversed(side)]


def star_shape(radius, points, inner=.43):
    return [(math.sin(i*math.pi/points)*radius*(1 if i % 2 == 0 else inner),
             math.cos(i*math.pi/points)*radius*(1 if i % 2 == 0 else inner)) for i in range(points*2)]


def leg_plate(legs, side, name, mat, edge, zs, half, base, turn, bump=None, ridge=0., n=16,
              kind='leg plate', roll=.0018):
    """A plate wrapped round the front of one leg, `half(z)` radians either side
    of its front; `bump(z, u)` adds a moulded lift (u runs -1..1 across)."""
    rows = []
    for z in zs:
        row = []
        for i in range(n+1):
            u = 2*i/n-1
            off = base + (bump(z, u) if bump else 0.) + ridge*max(0., 1-abs(u)*n/2)
            row.append(legs.point(side, z, FRONT+turn+half(z)*u, off))
        rows.append(row)
    plate(name, rows, mat, edge, kind, roll)
    return rows


def stretch(obj, origin, axis, factor):
    """Lengthen a mesh along `axis` through `origin` (world-space vertices)."""
    for v in obj.data.vertices:
        v.co = v.co + axis*((v.co-origin).dot(axis)*(factor-1))
    obj.data.update()


def heart_rows(place, n=8):
    """Grid of a pointed, heart-shaped wing: place(t, u, lift) with t from its
    point (-1) to its broad top (+1), u across and lift for the convex face."""
    rows = []
    for j in range(n+1):
        t = 2*j/n-1
        c = math.cos(math.pi*t/2)
        w = max(.05, c**.75*(.80+.30*t))
        rows.append([place(t, u*w, (1-u*u)*c) for u in [2*i/n-1 for i in range(n+1)]])
    return rows


def articulated_armour(shirt, torso, skirt_tree, arms, legs, drape_parts):
    """Gorget, breast and back plates, fauld, pauldrons, arm and leg harness,
    tassets and cape."""
    royal = item == 'horse-keeper'
    king = item == 'realm-sovereign'
    knight = item in ('honor-knight', 'horse-keeper', 'realm-sovereign')
    steel = material(item+' / tempered plate', *ARMOUR_TIERS[item])
    edge = ROYAL_STEEL if king else GOLD if knight else STEEL
    rivet = steel if king else GOLD if knight else STEEL
    gilt = KING_ENAMEL if king else GOLD
    # Breastplate: one piece with a medial ridge, scooped at the armholes and
    # dipping to a point over the fauld.
    breast_lo = lambda a: 1.132 - .014*max(0., 1-heading_gap(a, FRONT)/.7)
    breast_hi = lambda a: 1.382 - .092*smooth01((heading_gap(a, FRONT)-.50)/.80)
    breast = body_plate(shirt, 'forged breastplate', steel, edge, (FRONT-1.48, FRONT+1.48), breast_lo, breast_hi,
                        .016, swell=.009, ridge=.0045, n=44, m=18, roll=.0024)
    mid = len(breast[0])//2
    rim('breastplate roped neck', [p + outwards(p)*.0012 for p in breast[-1]], .0030, edge)
    if knight:
        rim('gilded breast ridge', [row[mid] + outwards(row[mid])*.0018 for row in breast[2:-2]], .0014, gilt)
    for k in (-9, 9):
        rim('engraved breast flute', [row[mid+k] + outwards(row[mid+k])*.0016 for row in breast[3:-3]],
            .0012 if knight else .0009, gilt if knight else edge)
    back = body_plate(shirt, 'forged back plate', steel, edge, (math.pi/2-1.48, math.pi/2+1.48),
                      lambda a: 1.140, lambda a: 1.372 - .080*smooth01((heading_gap(a, math.pi/2)-.55)/.75),
                      .015, swell=.005, ridge=.002, centre=math.pi/2, n=44, m=14)
    rim('back plate roped neck', [p + outwards(p)*.0012 for p in back[-1]], .0028, edge)
    # Fauld under the breastplate, culet under the back plate: each lower lame
    # laps over the one above.
    for k, (lo, hi) in enumerate([(1.112, 1.150), (1.084, 1.122), (1.056, 1.094)]):
        rows = body_plate(shirt, f'fauld lame {k+1}', steel, edge, (FRONT-1.42, FRONT+1.42),
                          lambda a, z=lo: z - .008*max(0., 1-heading_gap(a, FRONT)/.8),
                          lambda a, z=hi: z - .006*max(0., 1-heading_gap(a, FRONT)/.8),
                          .0140+.0018*k, swell=.005, n=36, m=4, kind='fauld lame', roll=.0017)
        for p in (rows[2][2], rows[2][-3]):
            stud('fauld rivet', p, outwards(p), .0026, rivet)
    for k, (lo, hi) in enumerate([(1.098, 1.146), (1.062, 1.106)]):
        body_plate(shirt, f'culet lame {k+1}', steel, edge, (math.pi/2-1.40, math.pi/2+1.40),
                   lambda a, z=lo: z, lambda a, z=hi: z, .0135+.0018*k, swell=.004, centre=math.pi/2,
                   n=36, m=4, kind='culet lame', roll=.0017)
    # Buckled leather straps close the breast and back plates under each arm.
    for s in (-1, 1):
        for z in (1.19, 1.29):
            heads = [FRONT + s*(1.40 + .36*i/6) for i in range(7)]
            pts = [torso_point(shirt, z, a) + radial(a)*.0195 for a in heads]
            ribbon('side armour strap', pts, [outwards(p) for p in pts], .011, LEATHER_DARK, .002)
            box_centre = pts[3] + outwards(pts[3])*.002
            facing_box('strap buckle', box_centre, outwards(pts[3]), (.006, .004, .013), rivet, .0012)
    # Heraldry moulded onto the breastplate's swell, thick enough to cover the
    # ridge.
    def badge(name, shape, lift, thickness, mat):
        return plate_badge(shirt, name, shape, mat, thickness, FRONT, 1.272, breast_lo, breast_hi, .016, .009, lift)

    def on_breast(s, t, lift):
        a, z = FRONT + s/.165, 1.272 + t
        p = torso_point(shirt, z, a) + radial(a)*(plate_offset(a, z, breast_lo, breast_hi, .016, .009) + lift)
        return p, outwards(p)
    if king:
        badge('royal enamel roundel', [(.031*math.cos(k*TAU/40), .031*math.sin(k*TAU/40)) for k in range(40)],
              -.0004, .0062, KING_ENAMEL)
        badge('royal gold sunburst', star_shape(.026, 8), .0056, .0022, steel)
        p, n = on_breast(0, 0, .0078)
        dome('royal sunburst ruby', p - n*.003, n, .0078, RUBY, .95)
    else:
        shield_outline = [(-.026, .034), (.026, .034), (.024, -.011), (0, -.037), (-.024, -.011)]
        if knight: shield_outline = [(x*1.25, z*1.25) for x, z in shield_outline]
        badge('heraldic shield surround', shield_outline, -.0004, .0062, GOLD)
        badge('inlaid heraldic enamel', [(x*.78, z*.78) for x, z in shield_outline], .0056, .0012,
              HK_ENAMEL if royal else ENAMEL if knight else RED)
        if royal:
            p, n = on_breast(0, .002, .0070)
            horseshoe('heraldic gold horseshoe', p, n, .014, GOLD, GOLD, .0024)
            for k in (-15, 15):
                q = breast[len(breast)//3][mid+k]
                horseshoe('breast gold horseshoe', q + outwards(q)*.0015, outwards(q), .010, GOLD, GOLD, .0018)
        elif knight:
            badge('heraldic gold star', star_shape(.022, 5), .0066, .0016, GOLD)
        else:
            rim('engraved heraldic chevron', [on_breast(s, t, .0072)[0] for s, t in ((-.013, .008), (0, -.009), (.013, .008))],
                .0013, IVORY)
    # Gorget: two lames rolled at the throat, over the breastplate.
    gorget = {}
    for name, levels in (('gorget lower lame', [(1.386, .0222), (1.399, .0200), (1.413, .0182)]),
                         ('gorget upper lame', [(1.408, .0178), (1.420, .0152), (1.433, .0124)])):
        rows = [[contour_point(shirt, z, i*TAU/48, off) for i in range(48)] for z, off in levels]
        loft(name, rows, steel, True, .003)['armour_construction'] = 'gorget'
        rim(name+' rim', rows[0], .0019, edge, True)
        gorget[name] = rows
    rim('gorget top roll', gorget['gorget upper lame'][-1], .0026, edge, True)
    if not king:
        for s in (-1, 1):
            p = contour_point(shirt, 1.392, FRONT+s*.62, .026)
            n = flat(p - Vector((0, CY, p.z)))
            dome('cape clasp', p - n*.009, n, .017, GOLD, 1.2)
            if knight: stud('clasp jewel', p + n*.007, n, .007, RUBY if royal else ENAMEL)
        if knight:
            chain = [contour_point(shirt, 1.392 - .045*math.sin(math.pi*k/10), FRONT-.62+1.24*k/10, .029) for k in range(11)]
            rim('clasp chain', chain, .0024, GOLD)
        # The cape drapes over the back plate and gorget, under the pauldrons.
        drape_tree = surface_tree(drape_parts + mine('back plate', 'gorget'),
                                  lambda c: c.z > .25 and (c.z > 1.33 or abs(c.x) < .30))
        cape = drape('draped travelling cape', drape_tree, HK_CAPE if royal else KNIGHT_CAPE if knight else WARRIOR_CAPE,
                     (-.50, math.pi+.50), (.34, math.pi-.34), lambda a: .36 + .04*abs(math.cos(a)),
                     clearance=.007, flare=.05, n=44, m=28)
        rim('cape edge', [row[0] for row in cape] + cape[-1] + [row[-1] for row in reversed(cape)],
            .0035 if knight else .003, GOLD if knight else LEATHER)
        if knight:
            rim('cape inner gold trim', [p + Vector((0, 0, .03)) for p in cape[-1]], .0018, GOLD)
        if royal:
            rim('cape second gold trim', [p + Vector((0, 0, .05)) for p in cape[-1]], .0014, GOLD)
            for column in (2, -3):
                rim('cape side gold trim', [row[column] for row in cape[3:]], .0014, GOLD)
            cape_tree = surface_tree(mine('draped travelling cape'))
            centre_column = cape[len(cape)*2//5][len(cape[0])//2]
            horseshoe('cape embroidered horseshoe', centre_column, outwards(centre_column), .060, GOLD, GOLD, .0048, cape_tree)
            for k in (-9, 9):
                q = cape[len(cape)*7//10][len(cape[0])//2 + k]
                hit, _hn, _i, _d = cape_tree.ray_cast(q + outwards(q)*.08, -outwards(q), .2)
                if hit is not None:
                    star('cape embroidered star', hit + outwards(q)*.004, .018, GOLD, 4)
    cape_fit = None if king else surface_tree(mine('draped travelling cape'))

    def plate_reach(origin, d, limit, fallback, lift, over=.011):
        """(distance, floor) of a shoulder plate along `d`: off the arm and,
        where the cape rides the shoulder, `over` past the cape's inner face
        (the cape goes under the pauldrons). A cape hanging free behind the
        arm does not push it out."""
        hit, _n, _i, distance = arms.ray_cast(origin, d, limit)
        r = (distance if hit is not None else fallback) + lift
        if cape_fit is not None:
            hit, _n, _i, cloth = cape_fit.ray_cast(origin, d, limit)
            if hit is not None and cloth < r + .025:
                return max(r, cloth + over), cloth + over
        return r, 0.
    for side in ['left', 'right']:
        # Pauldron: a cap fitted over the shoulder and three lames below it.
        shoulder = anchor_position('shoulder_'+side); elbow = anchor_position('elbow_'+side)
        wrist = anchor_position('wrist_'+side)
        axis = (elbow-shoulder).normalized()
        forward = Vector((0, -1, 0)); forward = (forward-axis*forward.dot(axis)).normalized()
        outward = axis.cross(forward).normalized()
        if outward.x*(1 if side == 'left' else -1) < 0: outward = -outward
        centre = shoulder+axis*.012
        up = -axis
        lams = [-.55+(2.05+.55)*j/9 for j in range(10)]
        psis = [-1.15+2.30*i/20 for i in range(21)]
        grid = []
        for lam in lams:
            row = []
            for psi in psis:
                d = (forward*math.sin(psi)+math.cos(psi)*(up*math.cos(lam)+outward*math.sin(lam))).normalized()
                row.append([d, *plate_reach(centre, d, .16, .075, .013)])
            grid.append(row)
        for _ in range(3):
            for j in range(len(lams)):
                radii = smooth_ring([r for _d, r, _f in grid[j]], 1, False)
                for i in range(len(psis)): grid[j][i][1] = max(radii[i], grid[j][i][2])
            for i in range(len(psis)):
                radii = smooth_ring([grid[j][i][1] for j in range(len(lams))], 1, False)
                for j in range(len(lams)): grid[j][i][1] = max(radii[j], grid[j][i][2])
        # A raised ridge runs over the cap from the neck to its lower rim.
        rows = [[centre+d*(r+.0035*max(0., 1-abs(i-10)/1.5)*math.sin(math.pi*j/(len(lams)-1)))
                 for i, (d, r, _f) in enumerate(row)] for j, row in enumerate(grid)]
        cap = loft(f'{side} articulated shoulder lame 1', rows, steel, thickness=.003)
        cap['armour_construction'] = 'articulated shoulder'
        rim(side+' shoulder rolled rim', rows[-1], .0024, edge)
        rim(side+' pauldron neck ridge', rows[0], .0034 if knight else .0028, edge)
        rim(side+' pauldron front edge', [row[0] for row in rows], .0017, edge)
        rim(side+' pauldron back edge', [row[-1] for row in rows], .0017, edge)
        if knight:
            rim(side+' gilded pauldron flute', [row[10]+(row[10]-centre).normalized()*.0022 for row in rows[1:-1]], .0014, gilt)
        if royal:
            q = rows[len(rows)//2][6]
            horseshoe(side+' pauldron gold horseshoe', q+(q-centre).normalized()*.001, (q-centre).normalized(), .012, GOLD, GOLD, .0019)
        if king:
            q = rows[len(rows)//2][10]
            stud(side+' pauldron ruby', q+(q-centre).normalized()*.004, (q-centre).normalized(), .0075, RUBY)
        bottom = max((p-shoulder).dot(axis) for p in rows[-1])
        for layer in range(3):
            along = bottom-.020+layer*.024
            lame = []
            for k, extra in enumerate([0, .002, .004]):
                c = shoulder+axis*(along+.014*k)
                ring_row = []
                for i in range(21):
                    phi = -.25+(math.pi+.5)*i/20
                    d = forward*math.cos(phi)+outward*math.sin(phi)
                    ring_row.append(c+d*plate_reach(c, d, .14, .06, .0105+layer*.0035+extra, .011+layer*.0035+extra)[0])
                lame.append(ring_row)
            obj = loft(f'{side} articulated shoulder lame {layer+2}', lame, steel, thickness=.0025)
            obj['armour_construction'] = 'articulated shoulder'
            rim(side+' shoulder lame rim', outline(lame), .0016, edge, True)
            for p in [lame[1][1], lame[1][-2]]: stud('shoulder hinge rivet', p, (p-c).normalized(), .0026, rivet)
        # Rerebrace on the upper arm, open on the side that rests on the body.
        upper, _axis_u, _fwd_u, _out_u = limb_rings(arms, side, [.52, .61, .70, .79, .87], .0064, start='shoulder', end='elbow')
        keep = [k % 28 for k in range(-4, 19)]
        plate('upper arm rerebrace', [[row[k] for k in keep] for _c, row in upper], steel, edge, 'rerebrace', .0016, .0025)
        # Couter: a cup drawn over the elbow point, longer than wide, with a
        # fan on its outer side.
        along = (wrist-shoulder).normalized()
        side_out = (outward - along*outward.dot(along)).normalized()
        back_dir = along.cross(side_out).normalized()
        if back_dir.y < 0: back_dir = -back_dir
        tip = (back_dir*.62+side_out*.78).normalized()
        hit, _n, _i, distance = arms.ray_cast(elbow, tip, .12)
        r = (distance if hit is not None else .045)+.009
        cup, cup_ring = dome('elbow couter', elbow, tip, r, steel, 1.10)
        cup['armour_construction'] = 'couter'
        stretch(cup, elbow, along, 1.25)
        rim('couter rim', [p + along*((p-elbow).dot(along)*.25) for p in cup_ring], .0017, edge, True)
        hit, _n, _i, arm_r = arms.ray_cast(elbow, side_out, .12)
        arm_r = arm_r if hit is not None else .04
        fan = heart_rows(lambda t, u, cup_lift: elbow + along*(-t*.031)
                         + (side_out*math.cos(.50*u)-back_dir*math.sin(.50*u))*(arm_r+.0140+.0035*cup_lift))
        plate('elbow couter fan', fan, steel, edge, 'couter fan', .0015, .0022)
        stud('couter rivet', elbow+tip*(r+.002), tip, .0036, RUBY if king else rivet)
        # Vambrace: tapered, with a ridge on its outer face and a flared cuff.
        rings, axis_f, fwd_f, out_f = limb_rings(arms, side, [.13, .25, .38, .50, .62, .74, .84, .93], .0068)
        rows = []
        for k, (c, row) in enumerate(rings):
            flare = .0042*smooth01((k-5.5)/1.5)
            rows.append([p + (p-c).normalized()*(flare + .0028*max(0., 1-abs((i-7+14) % 28-14)/1.2))
                         for i, p in enumerate(row)])
        vam = loft('fitted vambrace', rows, steel, True, .0025)
        vam['armour_construction'] = 'vambrace'
        for k in (0, -1): rim('vambrace rolled rim', rows[k], .0019, edge, True)
        if knight:
            rim('gilded vambrace filigree', [row[7]+out_f*.002 for row in rows[1:-1]], .0012, gilt)
        else:
            for k in (3, 5): rim('vambrace leather strap', [p+(p-c).normalized()*.003 for p in rings[k][1] for c in [rings[k][0]]], .0024, LEATHER_DARK, True)
    # Tassets: four lames each, hanging from the belt over the skirt, every
    # lame a little wider and lapping over the one above.
    specs = [(FRONT-.40, .42), (FRONT+.40, .42), (FRONT-.98, .40), (FRONT+.98, .40)] if knight else [(FRONT-.44, .50), (FRONT+.44, .50)]
    if royal or king: specs += [(FRONT-1.52, .36), (FRONT+1.52, .36)]
    bands = [(1.014, .962), (.970, .918), (.926, .874), (.882, .826)]
    for ac, w in specs:
        for k, (z0, z1) in enumerate(bands):
            rows = []
            for j in range(6):
                row = []
                for i in range(11):
                    u = 2*i/10-1
                    z = z0+(z1-z0)*j/5 + (((.010 if k == len(bands)-1 else .004)*u**4) if j == 5 else 0)
                    row.append(on_surface(skirt_tree, z, ac+u*w*(1+.05*k)/2, .007+.0034*k)[0])
                rows.append(row)
            plate('articulated tasset lame', rows, steel, edge, 'tasset', .0016)
            if k == 0:
                for p in (rows[1][2], rows[1][-3]):
                    stud('tasset rivet', p, outwards(p), .0028, rivet)
                    rim('tasset hanging strap', [p + Vector((0, 0, .030)) + outwards(p)*.0005, p + outwards(p)*.002], .0026, LEATHER_DARK)
            if royal and k == 1:
                rim('gilded tasset filigree', [p+outwards(p)*.0035 for p in rows[3][1:-1]], .0011, GOLD)
            if king and k == 1 and abs(heading_gap(ac, FRONT)) < .6:
                def on_lame(s_, t_, ac=ac, z=(z0+z1)/2, off=.007+.0034*k):
                    p = on_surface(skirt_tree, z+t_, ac+s_/.205, off+.0030)[0]
                    return p, outwards(p)
                tag(headwear.plate('tasset fleur-de-lis', FLEUR_DE_LIS, on_lame, .0016), 'tasset fleur-de-lis', KING_ENAMEL)
    # Legs: cuisse, knee cop between two lames with a side fan, and greave.
    for s in (-1, 1):
        turn = s*.12
        cuisse = leg_plate(legs, s, 'thigh cuisse', steel, edge, [.535+(.705-.535)*j/9 for j in range(10)],
                           lambda z: 1.25, .0094, turn, bump=lambda z, u: .0035*(1-u*u), kind='cuisse')
        rim('cuisse top flange', [p+(p-legs.centre(s, p.z)).normalized()*.0016 for p in cuisse[-1]], .0026, edge)
        leg_plate(legs, s, 'poleyn upper lame', steel, edge, [.502, .516, .530, .544], lambda z: 1.16, .0114, turn,
                  kind='poleyn lame')
        knee = lambda z, u: .0115*math.cos(min(1., abs(z-.474)/.046)*math.pi/2)**2*max(0., 1-u*u)**1.4
        cop = leg_plate(legs, s, 'knee cop', steel, edge, [.430+(.520-.430)*j/10 for j in range(11)],
                        lambda z: 1.02, .0126, turn, bump=knee, ridge=.0024, kind='poleyn', roll=.0019)
        leg_plate(legs, s, 'poleyn lower lame', steel, edge, [.396, .410, .424, .438], lambda z: 1.10, .0112, turn,
                  kind='poleyn lame')
        out_a = 0. if s > 0 else math.pi
        fan = heart_rows(lambda t, u, cup_lift: legs.point(s, .470+t*.040, out_a+.40*u, .0150+.0035*cup_lift))
        plate('knee side fan', fan, steel, edge, 'poleyn wing', .0015, .0022)
        peak = cop[5][8]
        knob = (peak-legs.centre(s, peak.z)).normalized()
        if royal:
            star('poleyn gold rosette', peak+knob*.003, .011, GOLD, 6)
            for da in (-.35, .35):
                rim('gilded cuisse filigree', [legs.point(s, z, FRONT+turn+da, .0128) for z in [.55+(.70-.55)*j/6 for j in range(7)]], .0012, GOLD)
        elif king:
            stud('knee cop ruby', peak+knob*.002, knob, .0052, RUBY)
        else:
            stud('poleyn rivet', peak+knob*.001, knob, .0036, rivet)
        greave = leg_plate(legs, s, 'contoured greave', steel, edge, [.188+(.402-.188)*j/12 for j in range(13)],
                           lambda z: 1.50+.10*smooth01((.30-z)/.10), .0078, turn, ridge=.0026,
                           bump=lambda z, u: .0045*smooth01((.232-z)/.044), kind='contoured greave')
        if knight:
            for off in (-4, 4):
                rim('gilded greave filigree', [row[8+off]+(row[8+off]-legs.centre(s, row[8+off].z)).normalized()*.0018
                                               for row in greave[2:-2]], .001, gilt)
        for z in (.252, .362):
            rim('greave calf strap', [legs.point(s, z, FRONT+turn+1.50+(TAU-3.0)*i/16, .0086) for i in range(17)], .0026, LEATHER_DARK)
    if knight and not king:
        # Gold plaques on the belt.
        for a in [FRONT+k*.33 for k in (-3, -2, -1, 1, 2, 3)]:
            p = contour_point(shirt, 1.035, a, .010)
            stud('gold belt plaque', p, flat(p-Vector((0, CY, p.z))), .0075, GOLD)


def split_footwear(trousers, name):
    """The delivered lower garment welds boots and trousers into one mesh.

    The boot islands all sit below the ankle, the trouser islands above it.
    Splitting them lets full outfits hide the trousers while every outfit
    keeps exactly the same delivered boots.
    """
    bm = bmesh.new(); bm.from_mesh(trousers.data); bm.faces.ensure_lookup_table()
    seen, boots = set(), set()
    for face in bm.faces:
        if face in seen: continue
        group, pending = [face], [face]; seen.add(face)
        while pending:
            for edge in pending.pop().edges:
                for other in edge.link_faces:
                    if other not in seen: seen.add(other); group.append(other); pending.append(other)
        if max((trousers.matrix_world @ v.co).z for f in group for v in f.verts) < .20:
            boots.update(f.index for f in group)
    bm.free()
    if not boots: raise ValueError(f'{trousers.name}: no boot islands found')
    shoes = duplicate(trousers, name)
    for obj, keep_boots in [(shoes, True), (trousers, False)]:
        bm = bmesh.new(); bm.from_mesh(obj.data); bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if (f.index in boots) != keep_boots], context='FACES')
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bm.to_mesh(obj.data); bm.free(); obj.data.update()
    shoes['shop_slot'] = 'shoes'
    shoes['shop_id'] = 'classic-shoes'
    for key in ('core_part', 'part'):
        if key in shoes:
            del shoes[key]
    trousers['core_part'] = 'trousers'
    return shoes


def prepare():
    global slot, item, persona
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bases = {}
    for persona, gender in CHARACTERS.items():
        before = set(bpy.context.scene.objects)
        import_character(body_source(f'{gender}-medium.glb'))
        imported = list(set(bpy.context.scene.objects)-before)
        shirts, trousers, skins = [], [], []
        for obj in imported:
            if obj.type != 'MESH': continue
            matrix = obj.matrix_world.copy()
            obj.parent = None
            obj.data.transform(matrix); obj.matrix_world = Matrix.Identity(4)
        for obj in imported:
            if obj.type != 'MESH' or obj.get('cosmetic_slot') == 'hair' or obj.get('part') == 'hair':
                bpy.data.objects.remove(obj, do_unlink=True)
                continue
            part = obj.get('part')
            if STYLIZED:
                stylize_materials(obj)
                if swap_clean_skin_maps(obj, gender):
                    repair_skin_vertex_colours(obj)
            else:
                refine_source_materials(obj, gender)
            # Skin, eyelids and eyeballs share the same facial field, so the
            # refined eye and mouth openings keep matching their surfaces.
            if part in ['skin', 'eyes']:
                if STYLIZED:
                    stylize_face(obj, gender)
                else:
                    sculpt_head(obj, gender)
                    soften_face(obj, gender)
                    refine_eyelids(obj, gender)
            is_shirt = part == 'clothes' and 'shirt' in obj.name.lower()
            if STYLIZED and gender == 'girl' and (part == 'skin' or is_shirt):
                rebuild_torso(obj, garment=is_shirt)
            if is_shirt:
                shirts.append(obj); continue
            if part not in ['skin','eyes','clothes']:
                raise ValueError(f'Unclassified character source mesh: {obj.name}')
            slot, item = ('persona', persona) if part in ['skin','eyes'] else ('core','base')
            obj['reference_file'] = f'{gender}-medium.glb'
            obj['base_revision'] = CONTRACT['revision']
            if part == 'skin':
                # The welded body remains whole. Head framing uses only the
                # recorded head region, rather than the body's full bounds.
                pts = [C.to_3x3() @ v.co for v in obj.data.vertices if v.co.z >= anchor_position('neck').z]
                obj['head_bounds_min'] = [min(p[i] for p in pts) for i in range(3)]
                obj['head_bounds_max'] = [max(p[i] for p in pts) for i in range(3)]
                obj['reference_skin_triangles'] = sum(len(p.vertices)-2 for p in obj.data.polygons)
            tag(obj, obj.name)
            if part == 'clothes':
                split_footwear(obj, f'{gender} • delivered boots')
                trousers.append(obj)
            elif part == 'skin':
                skins.append(obj)
        if len(shirts) != 1: raise ValueError(f'{gender}: expected one fitted shirt, got {len(shirts)}')
        if len(trousers) != 1 or len(skins) != 1: raise ValueError(f'{gender}: expected one trousers and one skin mesh')
        bases[persona] = {'shirt': shirts[0], 'trousers': trousers[0], 'skin': skins[0],
                          'surfaces':[obj for obj in objects if obj.get('fit_persona')==persona and obj.get('part') in ['skin','clothes']]}
    persona = None
    bpy.context.scene['character_revision'] = CONTRACT['revision']
    bpy.context.scene['character_source_credit'] = CONTRACT['sourceCredit']
    return bases


def trim_short_sleeves(obj, ratio=.56):
    """Trim both sleeves cleanly above the elbow without touching the torso.

    Bisects the sleeve tube at `ratio` between shoulder and elbow, then floods
    upward from the wrist cuff so only the lower sleeve is removed, never the
    adjacent ribcage.
    """
    bm = bmesh.new(); bm.from_mesh(obj.data)
    for side, sign in (('left', 1), ('right', -1)):
        a = anchor_position('shoulder_' + side)
        b = anchor_position('elbow_' + side)
        w = anchor_position('wrist_' + side)
        axis = (b - a).normalized()
        cut = a.lerp(b, ratio)
        # Seed only vertices genuinely on this arm below the elbow (well clear of torso).
        def arm_dist(p):
            ab = w - a
            t = max(0.0, min(1.0, (p - a).dot(ab) / max(ab.length_squared, 1e-8)))
            return (p - (a + ab * t)).length

        near = [f for f in bm.faces if any(v.co.x * sign > .14 and arm_dist(v.co) < .085 and abs((v.co - cut).dot(axis)) < .07 for v in f.verts)]
        if near:
            geom = list({v for f in near for v in f.verts}) + list({e for f in near for e in f.edges}) + near
            bmesh.ops.bisect_plane(bm, geom=geom, plane_co=cut, plane_no=axis, dist=1e-6)
        # Flood upward from wrist-side vertices staying strictly on the distal side of `cut`.
        seeds = [v for v in bm.verts if v.co.x * sign > .18 and (v.co - b).dot(axis) > .02 and arm_dist(v.co) < .075]
        visited = set(seeds)
        stack = list(seeds)
        while stack:
            v = stack.pop()
            for e in v.link_edges:
                o = e.other_vert(v)
                if o not in visited and (o.co - cut).dot(axis) >= -5e-4 and o.co.x * sign > .14:
                    visited.add(o); stack.append(o)
        drop = [f for f in bm.faces if all(v in visited for v in f.verts) and (f.calc_center_median() - cut).dot(axis) > 1e-4]
        if drop:
            bmesh.ops.delete(bm, geom=drop, context='FACES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bm.to_mesh(obj.data); bm.free(); obj.data.update()


def relax_jersey_top(obj):
    """Give the football jersey a relaxed, straight athletic hang instead of a tight waist pinch."""
    arms = [(1 if side == 'left' else -1, anchor_position('shoulder_' + side), anchor_position('elbow_' + side))
            for side in ('left', 'right')]
    bm = bmesh.new(); bm.from_mesh(obj.data)
    for v in bm.verts:
        if v.co.z >= 1.385:
            continue
        is_sleeve = False
        for sign, a, b in arms:
            if v.co.x * sign > .162 and v.co.z > 1.18:
                ab = b - a
                t_arm = max(0.0, min(1.0, (v.co - a).dot(ab) / max(ab.length_squared, 1e-8)))
                proj = a + ab * t_arm
                rad = v.co - proj
                if rad.length < .088 and t_arm > .08:
                    if rad.length > 1e-5:
                        v.co += rad.normalized() * (.011 * smooth01((t_arm - .08) / .38))
                    is_sleeve = True
                    break
        if is_sleeve:
            continue
        t_top = smooth01((1.385 - v.co.z) / .14)
        t_waist = smooth01((1.26 - v.co.z) / .21)
        dx, dy = v.co.x, v.co.y - CY
        r = math.hypot(dx, dy)
        if r > .01:
            ex = .008 * t_top + .018 * t_waist
            ey = .008 * t_top + .015 * t_waist
            # Taper the very bottom cut edge inward 0.5mm so `skirt` meets it with no shadow ridge.
            edge_tuck = .0006 * smooth01((1.036 - v.co.z) / .006)
            v.co.x += (dx / r) * (ex - edge_tuck)
            v.co.y += (dy / r) * (ey - edge_tuck)
    interior = [v for v in bm.verts if not v.is_boundary and 1.04 < v.co.z < 1.35 and abs(v.co.x) < .18]
    for _ in range(2):
        bmesh.ops.smooth_vert(bm, verts=interior, factor=.25, use_axis_x=True, use_axis_y=True, use_axis_z=False)
    bm.to_mesh(obj.data); bm.free(); obj.data.update()
    bpy.context.view_layer.update()


def body_skin_texel(skin):
    """(material index, UV) of a plain bare-arm texel for tone-matched skin."""
    uv = skin.data.uv_layers.active
    world = skin.matrix_world
    loops = [(p.material_index, l) for p in skin.data.polygons
             if abs((world @ p.center).x) > .17 and 1.08 < (world @ p.center).z < 1.28
             for l in p.loop_indices]
    if not loops:
        loops = [(p.material_index, l) for p in skin.data.polygons
                 if 0.20 < (world @ p.center).z < 0.36 for l in p.loop_indices]
    index = max({m for m, _l in loops}, key=lambda m: sum(1 for k, _l in loops if k == m))
    mat = skin.data.materials[index]
    samples = [uv.data[l].uv.copy() for m, l in loops if m == index]
    node = base_color_image_node(mat)
    if not node or not node.image:
        return index, tuple(samples[0])
    w, h = node.image.size
    pixels = np.empty(w * h * 4, np.float32); node.image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(h, w, 4)[..., :3]
    rgb = np.array([pixels[min(h - 1, int((s.y % 1) * h)), min(w - 1, int((s.x % 1) * w))] for s in samples])
    best = int(np.argmin(((rgb - np.median(rgb, axis=0)) ** 2).sum(1)))
    return index, tuple(samples[best])


def dress_as_body_skin(obj, skin, texel):
    """Assign the hero's body skin material so knees tint with every skin tone."""
    index, uv = texel
    data = obj.data
    data.materials.clear(); data.materials.append(skin.data.materials[index])
    for layer in list(data.uv_layers):
        data.uv_layers.remove(layer)
    uv_layer = data.uv_layers.new(name=skin.data.uv_layers.active.name)
    for entry in uv_layer.data:
        entry.uv = uv
    for src_attr in skin.data.color_attributes:
        if src_attr.domain == 'CORNER':
            attr = data.color_attributes.new(src_attr.name, 'BYTE_COLOR', 'CORNER')
            for entry in attr.data:
                entry.color = (1.0, 1.0, 1.0, 1.0)
    if 'Color' in data.color_attributes:
        data.color_attributes.active_color_name = 'Color'
        data.color_attributes.default_color_name = 'Color'
    return obj


def _back_project(torso, x, z, offset=.0042):
    """Project a back-of-jersey coordinate (x, z) onto `torso` along -Y."""
    hit, normal, _i, _d = torso.ray_cast(Vector((x, .45, z)), Vector((0.0, -1.0, 0.0)), .7)
    if hit is None:
        return on_surface(torso, z, math.pi / 2, offset)
    n = normal if normal.y >= 0 else -normal
    return hit + n * offset, n


def _back_quad_grid(name, torso, corners, mat, nu=4, nv=6, offset=.0034):
    """Flat bilinear patch projected cleanly onto the jersey back along -Y.
    `corners` = (bl, br, tr, tl) in (x, z) metres, viewed from +Y (+X is left)."""
    bl, br, tr, tl = corners
    verts = []
    for iv in range(nv + 1):
        v = iv / nv
        lx = bl[0] + (tl[0] - bl[0]) * v; lz = bl[1] + (tl[1] - bl[1]) * v
        rx = br[0] + (tr[0] - br[0]) * v; rz = br[1] + (tr[1] - br[1]) * v
        for iu in range(nu + 1):
            u = iu / nu
            p, _n = _back_project(torso, lx + (rx - lx) * u, lz + (rz - lz) * u, offset)
            verts.append(tuple(p))
    stride = nu + 1
    faces = [(iv * stride + iu, iv * stride + iu + 1, (iv + 1) * stride + iu + 1, (iv + 1) * stride + iu)
             for iv in range(nv) for iu in range(nu)]
    obj = mesh(name, verts, faces, mat, False)
    sol = obj.modifiers.new('Print thickness', 'SOLIDIFY')
    sol.thickness = .0022
    sol.offset = -1.0
    return obj


def _back_zero_loop(name, torso, x_l, x_r, zb, zt, stroke, ch, mat, offset=.0034):
    """Single continuous mitered varsity '0' projected flush onto the jersey back."""
    ich = ch * .55
    outer = [
        (x_l - ch, zt), (x_r + ch, zt),
        (x_r, zt - ch), (x_r, zb + ch),
        (x_r + ch, zb), (x_l - ch, zb),
        (x_l, zb + ch), (x_l, zt - ch),
    ]
    inner = [
        (x_l - stroke - ich, zt - stroke), (x_r + stroke + ich, zt - stroke),
        (x_r + stroke, zt - stroke - ich), (x_r + stroke, zb + stroke + ich),
        (x_r + stroke + ich, zb + stroke), (x_l - stroke - ich, zb + stroke),
        (x_l - stroke, zb + stroke + ich), (x_l - stroke, zt - stroke - ich),
    ]
    steps = 4
    out_ring, in_ring = [], []
    for k in range(len(outer)):
        o0, o1 = outer[k], outer[(k + 1) % len(outer)]
        i0, i1 = inner[k], inner[(k + 1) % len(inner)]
        for s in range(steps):
            t = s / steps
            out_ring.append(_back_project(torso, o0[0] + (o1[0] - o0[0]) * t, o0[1] + (o1[1] - o0[1]) * t, offset)[0])
            in_ring.append(_back_project(torso, i0[0] + (i1[0] - i0[0]) * t, i0[1] + (i1[1] - i0[1]) * t, offset)[0])
    m = len(out_ring)
    verts = [tuple(p) for p in out_ring] + [tuple(p) for p in in_ring]
    faces = [(k, m + k, m + (k + 1) % m, (k + 1) % m) for k in range(m)]
    obj = mesh(name, verts, faces, mat, False)
    sol = obj.modifiers.new('Print thickness', 'SOLIDIFY')
    sol.thickness = .0022
    sol.offset = -1.0
    return obj


def _extract_z_boundary_loops(bm, z_target, tol=.006):
    """Extract ordered closed boundary vertex loops lying on `z ≈ z_target`."""
    adj = {}
    for e in bm.edges:
        if not e.is_boundary:
            continue
        v0, v1 = e.verts
        if abs(v0.co.z - z_target) <= tol and abs(v1.co.z - z_target) <= tol:
            adj.setdefault(v0, []).append(v1)
            adj.setdefault(v1, []).append(v0)
    visited, loops = set(), []
    for start in list(adj):
        if start in visited:
            continue
        loop = []
        cur, prev = start, None
        while cur is not None and cur not in visited:
            visited.add(cur)
            loop.append(cur.co.copy())
            nxt = [nb for nb in adj.get(cur, []) if nb is not prev and nb not in visited]
            prev, cur = cur, (nxt[0] if nxt else None)
        if len(loop) >= 8:
            loops.append(loop)
    return loops


def soccer_kit_gear(torso, top, full_arms, legs, trousers, skin, hem_row):
    """Level 7 - Soccer Kit: short-sleeve royal blue #10 jersey, seamless athletic
    white shorts with blue side stripes, tone-matched bare knees, and knee-high
    striped football socks."""
    # 1. White ribbed short-sleeve cuffs clearly wrapping the relaxed mid-bicep sleeve trim.
    top_tree = surface_tree([top])
    for side, sign in (('left', 1), ('right', -1)):
        rings, _a, _f, _o = limb_rings(full_arms, side, [.465, .515, .570], .0155, start='shoulder', end='elbow')
        inner_cuff, _a, _f, _o = limb_rings(full_arms, side, [.565], .0095, start='shoulder', end='elbow')
        loft('jersey sleeve cuff', [row for _c, row in rings] + [inner_cuff[0][1]], SOCCER_WHITE, True, .0030)
        rim('sleeve cuff navy trim', rings[-1][1], .0024, SOCCER_NAVY, True)
        # Triple white athletic shoulder stripes starting cleanly outside the collar seam.
        a_sh = anchor_position('shoulder_' + side)
        a_el = anchor_position('elbow_' + side)
        cuff_top = a_sh.lerp(a_el, .48)
        for dy in (-.013, 0.0, .013):
            stripe_pts = []
            for k in range(11):
                u = k / 10
                px = sign * (.084 + (abs(cuff_top.x) - .084) * u)
                py = -.012 + dy
                pz = 1.425 - (1.425 - cuff_top.z) * (u ** 1.55)
                origin = Vector((px + sign * .06 * u, py, pz + .10 * (1 - u * .6)))
                direction = Vector((-sign * .55 * u, 0.0, -(1 - .35 * u))).normalized()
                hit, _n, _i, _d = top_tree.ray_cast(origin, direction, .25)
                if hit is not None:
                    stripe_pts.append(hit + (-direction) * .0026)
            if len(stripe_pts) >= 4:
                rim('shoulder athletic stripe', stripe_pts, .0027, SOCCER_WHITE)

    # 2. Tight athletic V-neck ribbed collar hugging the real neck ring (z~1.425)
    #    and dipping into a clean front V at z=1.350 without spreading onto shoulders.
    neck_tree = surface_tree([top, skin], lambda c: c.z > 1.31 and abs(c.x) < .115)
    raw_collar, raw_inner = [], []
    n_col = 48
    for i in range(n_col):
        a = i * TAU / n_col
        da = ((a - FRONT + math.pi) % TAU) - math.pi
        v_drop = max(0.0, 1.0 - abs(da) / .58)
        z = 1.425 - .075 * (v_drop ** 1.18)
        p, _n = on_surface(neck_tree, z, a, .0042)
        raw_collar.append((abs(da), p))
        q, _n = on_surface(neck_tree, z - .007, a, .0045)
        raw_inner.append((abs(da), q))
    collar_pts, inner_pts = [], []
    for i in range(n_col):
        da, p = raw_collar[i]
        if da < .08:
            collar_pts.append(p)
            inner_pts.append(raw_inner[i][1])
        else:
            collar_pts.append((raw_collar[(i - 1) % n_col][1] + p * 2 + raw_collar[(i + 1) % n_col][1]) * .25)
            inner_pts.append((raw_inner[(i - 1) % n_col][1] + raw_inner[i][1] * 2 + raw_inner[(i + 1) % n_col][1]) * .25)
    rim('jersey v-neck collar', collar_pts, .0052, SOCCER_WHITE, True)
    rim('jersey v-neck navy trim', inner_pts, .0023, SOCCER_NAVY, True)
    v_rows = []
    for j in range(6):
        t = j / 5
        z = 1.423 - .072 * t
        half_a = .40 * (1 - t) + .02
        v_rows.append([on_surface(neck_tree, z, FRONT + half_a * (2 * i / 6 - 1), .0022)[0] for i in range(7)])
    loft('jersey v-neck insert', v_rows, SOCCER_NAVY)

    # 3. Full-width athletic white chest band wrapping cleanly into the navy flanks.
    chest_span = 1.28
    body_panel('jersey white chest band', torso, 1.240, 1.186, FRONT, lambda z: chest_span, SOCCER_WHITE, .0028, rows=10, cols=28)
    for z_line, mat_line, rad in ((1.243, SOCCER_NAVY, .0024), (1.183, SOCCER_NAVY, .0024),
                                  (1.250, SOCCER_GOLD, .0016), (1.176, SOCCER_GOLD, .0016)):
        line_pts = [on_surface(torso, z_line, FRONT + chest_span * (2 * i / 28 - 1), .0034)[0] for i in range(29)]
        rim('chest band stripe', line_pts, rad, mat_line)
    for side_angle in (0.0, math.pi):
        flank = body_panel('jersey flank panel', torso, 1.205, .890, side_angle, lambda z: .20, SOCCER_NAVY, .0026, rows=14, cols=6)
        for col in (0, -1):
            rim('jersey flank piping', [row[col] for row in flank], .0018, SOCCER_WHITE)
    rim('jersey white hem trim', [p + flat(p - Vector((0, CY, p.z))) * .002 for p in hem_row], .0028, SOCCER_WHITE, True)

    # 4. Left-chest gold-trimmed club shield crest + champion star; right-chest athletic chevron.
    crest_p, crest_n = on_surface(torso, 1.298, FRONT + .38, .0045)
    crest_n = flat(crest_n)
    crest_side = Vector((0, 0, 1)).cross(crest_n).normalized()
    crest_up = crest_n.cross(crest_side).normalized()
    shield_out = [(-.015, .017), (.015, .017), (.015, -.002), (0, -.019), (-.015, -.002)]
    rim('club crest gold frame', [crest_p + crest_n * .003 + crest_side * u + crest_up * v for u, v in shield_out], .0024, SOCCER_GOLD, True)
    crest_verts = [tuple(crest_p + crest_n * (.0015 + d) + crest_side * (u * .86) + crest_up * (v * .86))
                   for d in (0.0, .0025) for u, v in shield_out]
    crest_faces = [(0, 4, 3, 2, 1), (5, 6, 7, 8, 9)] + [(i, (i + 1) % 5, 5 + (i + 1) % 5, 5 + i) for i in range(5)]
    mesh('club crest shield', crest_verts, crest_faces, SOCCER_NAVY, False)
    star_p, _sn = on_surface(torso, 1.330, FRONT + .38, .0055)
    star('champion crest star', star_p, .0090, SOCCER_GOLD, 5)
    chev_p, chev_n = on_surface(torso, 1.298, FRONT - .38, .0045)
    chev_n = flat(chev_n)
    chev_side = Vector((0, 0, 1)).cross(chev_n).normalized()
    chev_up = chev_n.cross(chev_side).normalized()
    for dz in (-.005, .005):
        chev = [chev_p + chev_n * .002 + chev_side * u + chev_up * (v + dz)
                for u, v in ((-.014, -.004), (0.0, .004), (.014, -.004))]
        rim('chest athletic chevron', chev, .0022, SOCCER_WHITE)

    # 5. Crisp screen-printed flat varsity block number "10" on the jersey back.
    #    Looking at the back (+Y): viewer-left is +X, viewer-right is -X.
    zt, zb = 1.270, 1.100
    # Digit "1" (flush non-overlapping stem, base serif and top angled flag)
    _back_quad_grid('jersey number 1 stem', torso, ((.063, zb + .018), (.041, zb + .018), (.041, zt), (.063, zt)), SOCCER_WHITE, nu=3, nv=8)
    _back_quad_grid('jersey number 1 base', torso, ((.080, zb), (.024, zb), (.024, zb + .018), (.080, zb + .018)), SOCCER_WHITE, nu=4, nv=2)
    _back_quad_grid('jersey number 1 flag', torso, ((.084, zt - .044), (.063, zt - .021), (.063, zt), (.084, zt - .025)), SOCCER_WHITE, nu=3, nv=3)
    # Digit "0" (single continuous mitered octagonal varsity loop)
    _back_zero_loop('jersey number 0', torso, -.006, -.088, zb, zt, .019, .024, SOCCER_WHITE)

    # 6. Tone-matched bare skin knees & lower thighs (`fitted hose leg` x 2, tapering cleanly inside shorts).
    skin_texel = body_skin_texel(skin)
    bare_zs = [z for z in legs.ZS if z <= .60]
    if bare_zs[-1] < .59:
        bare_zs.append(.60)
    for side in (-1, 1):
        rows = [[legs.point(side, z, i * TAU / 48, -.001 - .005 * smooth01((z - .555) / .035)) for i in range(48)] for z in bare_zs]
        bare_leg = loft('fitted hose leg', rows, skin.data.materials[skin_texel[0]], True, .002)
        dress_as_body_skin(bare_leg, skin, skin_texel)

    # 7. Classic straight-cut athletic white football shorts (`fitted hose seat`),
    #    built procedurally from clean geometric cross-sections (zero body molding).
    lc_l = legs.sample(1, .555)[0]
    lc_r = legs.sample(-1, .555)[0]
    leg_cx = max(.096, (lc_l.x - lc_r.x) * .5)
    leg_cy = (lc_l.y + lc_r.y) * .5
    tube_cx = leg_cx + .007
    leg_rx = min(.096 if persona == 'male' else .091, tube_cx - .012)
    leg_ry = .124 if persona == 'male' else .116
    hip_rx = tube_cx + leg_rx - .008
    hip_ry = .144 if persona == 'male' else .136

    n_waist = 48
    half_n = n_waist // 2
    trunk_specs = [
        (.905, hip_rx * .84, hip_ry * .84),
        (.875, hip_rx * .94, hip_ry * .95),
        (.835, hip_rx * .99, hip_ry * 1.00),
        (.790, hip_rx * 1.00, hip_ry * 1.00),
        (.750, hip_rx * 1.01, hip_ry * .99),
        (.718, hip_rx * 1.01, hip_ry * .98),
    ]

    def _squircle(a, rx, ry, cy, z):
        sa, ca = math.sin(a), -math.cos(a)
        sx = math.copysign(abs(sa) ** .88, sa)
        sy = math.copysign(abs(ca) ** .88, ca)
        return Vector((rx * sx, cy + ry * sy, z))

    verts = []
    faces = []
    trunk_rows = []
    for z, rx, ry in trunk_specs:
        row_idx = []
        for i in range(n_waist):
            row_idx.append(len(verts))
            verts.append(_squircle(i * TAU / n_waist, rx, ry, leg_cy, z))
        trunk_rows.append(row_idx)
    for j in range(len(trunk_rows) - 1):
        r0, r1 = trunk_rows[j], trunk_rows[j + 1]
        for i in range(n_waist):
            ni = (i + 1) % n_waist
            faces.append((r0[i], r1[i], r1[ni], r0[ni]))

    # Flat relaxed fabric crotch saddle connecting front-center (0) to back-center (half_n).
    bot = trunk_rows[-1]
    p_front, p_back = verts[bot[0]], verts[bot[half_n]]
    bridge_idx = []
    for k in (1, 2, 3):
        u = k / 4.0
        bridge_idx.append(len(verts))
        verts.append(Vector((0.0, p_front.y + (p_back.y - p_front.y) * u, .712 - .004 * math.sin(math.pi * u))))

    left_base = [bot[i] for i in range(half_n + 1)] + list(reversed(bridge_idx))
    right_base = [bot[i % n_waist] for i in range(half_n, n_waist + 1)] + bridge_idx
    leg_zs = [.692, .662, .628, .592, .555]
    hem_loops = []
    for side, base_loop in ((1, left_base), (-1, right_base)):
        cx = side * tube_cx
        base_pts = [verts[idx] for idx in base_loop]
        m = len(base_loop)
        # Distribute angles cleanly around the leg cylinder preserving order.
        angles = [math.atan2(p.y - leg_cy, p.x - cx) for p in base_pts]
        prev_ring = base_loop
        last_pts = None
        for z in leg_zs:
            t = smooth01((.718 - z) / .115)
            flare = 1.0 + .035 * smooth01((.718 - z) / .163)
            cur_ring = []
            cur_pts = []
            for k in range(m):
                p0 = base_pts[k]
                target = Vector((cx + leg_rx * flare * math.cos(angles[k]), leg_cy + leg_ry * flare * math.sin(angles[k]), z))
                p = Vector((p0.x + (target.x - p0.x) * t, p0.y + (target.y - p0.y) * t, z))
                if side > 0 and p.x < .010 * t: p.x = .010 * t
                if side < 0 and p.x > -.010 * t: p.x = -.010 * t
                cur_ring.append(len(verts))
                verts.append(p)
                cur_pts.append(p)
            for k in range(m):
                nk = (k + 1) % m
                faces.append((prev_ring[k], cur_ring[k], cur_ring[nk], prev_ring[nk]))
            prev_ring = cur_ring
            last_pts = cur_pts
        hem_loops.append(last_pts)

    shorts = mesh('fitted hose seat', [tuple(p) for p in verts], faces, SOCCER_WHITE, True)
    bm = bmesh.new(); bm.from_mesh(shorts.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mid_verts = [v for v in bm.verts if not v.is_boundary and .58 < v.co.z < .74]
    for _ in range(2):
        bmesh.ops.smooth_vert(bm, verts=mid_verts, factor=.28, use_axis_x=True, use_axis_y=True, use_axis_z=False)
    bm.to_mesh(shorts.data); bm.free(); shorts.data.update()
    cloth_uv(shorts)
    sol = shorts.modifiers.new('Shorts cloth thickness', 'SOLIDIFY')
    sol.thickness = .0045
    sol.offset = -1.0
    for loop_pts in hem_loops:
        rim('shorts blue hem piping', loop_pts, .0030, SOCCER_BLUE, True)
    shorts_tree = surface_tree([shorts])
    for sign in (-1, 1):
        for dy in (-.013, .013):
            stripe = []
            for k in range(13):
                z = .880 - (.880 - .558) * (k / 12)
                hit, n, _i, _d = shorts_tree.ray_cast(Vector((sign * .45, leg_cy + dy, z)), Vector((-sign, 0.0, 0.0)), .6)
                if hit is not None:
                    stripe.append(hit + (n if n.x * sign > 0 else -n) * .0024)
            if len(stripe) >= 4:
                rim('shorts blue side stripe', stripe, .0038, SOCCER_BLUE)

    # 8. Knee-high royal blue football socks (clear of the calf skin) with folded white striped cuffs.
    sock_zs = [z for z in legs.ZS if z <= .435]
    if sock_zs[-1] < .430:
        sock_zs.append(.435)
    for side in (-1, 1):
        sock_rows = [[legs.point(side, z, i * TAU / 48, .0078) for i in range(48)] for z in sock_zs]
        sock = loft('football knee sock', sock_rows, SOCCER_BLUE, True, .0025)
        cloth_uv(sock)
        cuff_rows = [[legs.point(side, z, i * TAU / 48, .0108) for i in range(48)] for z in (.382, .398, .416, .436)]
        cuff = loft('football sock cuff', cuff_rows, SOCCER_WHITE, True, .0025)
        cloth_uv(cuff)
        rim('sock top blue stripe', [legs.point(side, .424, i * TAU / 48, .0128) for i in range(48)], .0028, SOCCER_BLUE, True)
        rim('sock lower navy stripe', [legs.point(side, .403, i * TAU / 48, .0128) for i in range(48)], .0026, SOCCER_NAVY, True)


OUTFITS = [('starter', '#536776'), ('bard', '#A4566B'), ('vocab-ranger', '#38634D'), ('grammar-mage', '#604571'),
           ('story-keeper', '#913E37'), ('black-mage', '#8E2A2F'), ('honor-knight', '#375B80'),
           ('cartographer', '#2D6468'), ('soccer-kit', '#1D52B3'), ('healer', '#E2DBCA'), ('alchemist', '#7A4B27'),
           ('horse-keeper', '#6B2336')] + [(s[0], s[1]) for s in outfits_extra.EXTRA_OUTFIT_SPECS]
if 'OUTFIT_ITEMS' in os.environ:
    _wanted_outfits = {name.strip() for name in os.environ['OUTFIT_ITEMS'].split(',') if name.strip()}
    OUTFITS = [entry for entry in OUTFITS if entry[0] in _wanted_outfits]
HEMS = {'starter': .83, 'bard': .83, 'vocab-ranger': .83, 'grammar-mage': .205, 'black-mage': .235,
        'story-keeper': .67, 'honor-knight': .67, 'cartographer': .47, 'soccer-kit': .885, 'healer': .205,
        'alchemist': .26, 'horse-keeper': .67,
        **{s[0]: s[2] for s in outfits_extra.EXTRA_OUTFIT_SPECS}}


def garments(base):
    global slot, item
    shirt, trousers, skin = base['shirt'], base['trousers'], base['skin']
    slot = 'outfit'
    legs = None
    neck = lambda c: c.z > 1.33 and abs(c.x) < .12
    sh_l = anchor_position('shoulder_left')
    sh_r = anchor_position('shoulder_right')
    def _top_ribcage_only(c):
        return c.z >= 1.030 and sh_r.x + .012 < c.x < sh_l.x - .012

    def _extra_ctx(torso, ribcage, arms, full_arms, drape_tree, legs_fit, cloth_mat, hem_pts):
        return {
            'torso': torso, 'ribcage': ribcage, 'arms': arms, 'full_arms': full_arms, 'drape_tree': drape_tree,
            'legs': legs_fit, 'trousers': trousers, 'skin': skin, 'shirt': shirt,
            'cloth': cloth_mat, 'hem_row': hem_pts, 'anchor_position': anchor_position,
            'fitted_ring': fitted_ring, 'loft': loft, 'cloth_uv': cloth_uv,
            'duplicate': duplicate, 'rim': rim, 'smooth01': smooth01,
            'body_skin_texel': body_skin_texel, 'dress_as_body_skin': dress_as_body_skin,
            'body_panel': body_panel, 'surface_path': surface_path, 'ribbon': ribbon,
            'on_surface': on_surface, 'limb_rings': limb_rings, 'stud': stud,
            'star': star, 'facing_box': facing_box, 'hem_bands': hem_bands,
            'flat': flat, 'box': box, 'drape': drape, 'prism': prism, 'ell': ell,
            'hooded': hooded, 'mine': mine, 'dome': dome, 'bell_cuffs': bell_cuffs,
            'outline': outline, 'skirt': skirt, 'top': top, 'tag': tag, 'radial': radial,
            'contour_point': contour_point, 'torso_point': torso_point, 'heading_gap': heading_gap,
            'plate': plate, 'body_plate': body_plate, 'plate_offset': plate_offset, 'plate_badge': plate_badge,
            'leg_plate': leg_plate, 'heart_rows': heart_rows, 'outwards': outwards, 'star_shape': star_shape,
            'torus': torus, 'stretch': stretch, 'surface_tree': surface_tree,
            'surface_badge': surface_badge, 'leaf_shape': leaf_shape, 'clasp_chain': clasp_chain,
            'join_parts': join_parts,
        }

    for item, color in OUTFITS:
        cloth = material(f'{item} / woven cloth', color, .92)
        surface_maps(cloth, OUT/'textures/cloth-normal.png', OUT/'textures/cloth-roughness.png', .28)
        top = duplicate(shirt, 'fitted long-sleeve tunic', cloth)
        trim_under_belt(top)
        if item == 'soccer-kit':
            trim_short_sleeves(top)
            relax_jersey_top(top)
        elif item in outfits_extra.EXTRA_SHORT_SLEEVES:
            trim_short_sleeves(top, outfits_extra.EXTRA_SHORT_SLEEVES[item])
        cloth_uv(top)
        hem = HEMS[item]
        # A close-cut tunic below the waist, not the previous rigid flared skirt.
        rx = (.194 if persona == 'male' else .184) if item == 'soccer-kit' else (.204 if persona == 'male' else .194)
        ry = (.162 if persona == 'male' else .154) if item == 'soccer-kit' else (.169 if persona == 'male' else .160)
        robe = item in FLARE
        skirt, hem_row = fitted_skirt(shirt, hem, rx, ry, cloth, FLARE.get(item, 0),
                                      dagged(.045, 11) if item == 'black-mage' else None,
                                      seamless=(item == 'soccer-kit'),
                                      waist_src=(top if item == 'soccer-kit' else None))
        if item == 'soccer-kit':
            torso = surface_tree([top, skirt])
            full_arms = surface_tree([shirt])
            if legs is None: legs = LegFit(trousers, skin)
            soccer_kit_gear(torso, top, full_arms, legs, trousers, skin, hem_row)
            continue
        if item in outfits_extra.EXTRA_CUSTOM_WAIST:
            torso = surface_tree([top, skirt])
            ribcage = surface_tree([(top, _top_ribcage_only), skirt])
            arms = surface_tree([top])
            full_arms = surface_tree([shirt])
            drape_tree = surface_tree([top, skirt, skin], lambda c: c.z > .25 and (c.z > 1.33 or abs(c.x) < .30))
            if legs is None: legs = LegFit(trousers, skin)
            if item != 'tuxedo':
                fitted_hose(legs, trousers, HOSE[item])
            outfits_extra.build(item, _extra_ctx(torso, ribcage, arms, full_arms, drape_tree, legs, cloth, hem_row), EXTRA_OUTFIT_MATERIALS)
            continue
        if item in ['starter', 'bard', 'vocab-ranger']:
            ring('bound hem', 0, -.015, hem, rx, ry, .002, LEATHER if item == 'starter' else GOLD)
        elif not robe:
            rim('bound hem', hem_row, .0022, GOLD, True)
        belt_points = fitted_ring(shirt, 1.035, .006)
        lower = fitted_ring(shirt, 1.018, .006)
        upper = fitted_ring(shirt, 1.052, .006)
        n = len(lower)
        belt = mesh('flat fitted leather waist belt', lower+upper,
                    [(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)], BELTS.get(item, LEATHER))
        belt.modifiers.new('Leather band thickness','SOLIDIFY').thickness=.003
        line('belt upper stitching', upper, .00065, GOLD, True)
        if STYLIZED and persona == 'female':
            # Seat the buckle on the actual band midpoint, including its slope.
            # Its back embeds in the leather instead of hovering in front.
            lo, hi = Vector(lower[3*n//4]), Vector(upper[3*n//4])
            center = (lo+hi)*.5
            angle = math.atan2(-(hi.y-lo.y), hi.z-lo.z)
            normal = Vector((0,-math.cos(angle),-math.sin(angle)))
            buckle = box('belt buckle', center+normal*.001, (.044,.007,.035), GOLD,.0015)
            inset = box('buckle inset', center+normal*.004, (.030,.002,.023), LEATHER,.0007)
            buckle.rotation_euler.x = inset.rotation_euler.x = angle
        else:
            front = min(y for x, y, z in belt_points)
            box('belt buckle', (0, front - .007, 1.035), (.044, .009, .035), GOLD, .003)
            box('buckle inset', (0, front - .013, 1.035), (.030, .003, .023), LEATHER, .001)
        if item == 'starter':
            # The base outfit stays plain: no neckerchief, scarf or pendant.
            continue
        torso = surface_tree([top, skirt])
        arms = surface_tree([top])
        drape_tree = surface_tree([top, skirt, skin], lambda c: c.z > .25 and (c.z > 1.33 or abs(c.x) < .30))
        if item == 'bard':
            bard_gear(torso)
            continue
        if item == 'vocab-ranger':
            ranger_gear(torso, drape_tree, arms, skin)
            continue
        if legs is None: legs = LegFit(trousers, skin)
        fitted_hose(legs, trousers, HOSE[item])
        if item in MAGES:
            mage_gear(item == 'black-mage', torso, torso, drape_tree, arms, hem_row, cloth, hem)
        elif item == 'cartographer':
            cartographer_gear(torso, torso, drape_tree, arms, hem_row, hem)
        elif item == 'healer':
            healer_gear(torso, torso, drape_tree, arms, hem_row, hem, skin)
        elif item == 'alchemist':
            alchemist_gear(torso, torso, drape_tree, arms, hem_row, hem)
        elif item in ARMOURED:
            articulated_armour(shirt, torso, surface_tree([skirt]), arms, legs, [top, skirt, skin])
            if item in outfits_extra.EXTRA_OUTFIT_IDS:
                # The King's regalia (ermine cape and collar) hang over the plate.
                drape_tree = surface_tree([top, skirt, skin] + mine('back plate', 'gorget', 'shoulder lame'),
                                          lambda c: c.z > .25 and (c.z > 1.33 or abs(c.x) < .30))
                outfits_extra.build(item, _extra_ctx(torso, surface_tree([(top, _top_ribcage_only), skirt]), arms,
                                                     surface_tree([shirt]), drape_tree, legs, cloth, hem_row), EXTRA_OUTFIT_MATERIALS)
        else:
            ribcage = surface_tree([(top, _top_ribcage_only), skirt])
            full_arms = surface_tree([shirt])
            outfits_extra.build(item, _extra_ctx(torso, ribcage, arms, full_arms, drape_tree, legs, cloth, hem_row), EXTRA_OUTFIT_MATERIALS)
    bpy.data.objects.remove(shirt, do_unlink=True)


def tress(name, control, widths, depths, mat, detail=False):
    """Sculpted ribbon-like lock, smooth along its length and tapered at its tip."""
    control = [Vector(point) for point in control]
    if slot == 'hair': depths = [depth*.58 for depth in depths]
    centers, ws, ds = [], [], []
    for j in range(len(control) - 1):
        p0, p1 = control[max(0, j - 1)], control[j]
        p2, p3 = control[j + 1], control[min(j + 2, len(control) - 1)]
        for k in range(7):
            t = k / 7
            centers.append(.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t*t + (-p0 + 3 * p1 - 3 * p2 + p3) * t*t*t))
            ws.append(widths[j] * (1-t) + widths[j+1] * t)
            ds.append(depths[j] * (1-t) + depths[j+1] * t)
    centers.append(control[-1]); ws.append(widths[-1]); ds.append(depths[-1])
    vertices, ridges = [], [[], [], [], [], []]
    n = 12
    for j, center in enumerate(centers):
        tangent = (centers[min(j+1, len(centers)-1)] - centers[max(0, j-1)]).normalized()
        side = tangent.cross(Vector((0, -1, 0)))
        if side.length < .01: side = Vector((1, 0, 0))
        side.normalize(); depth = tangent.cross(side).normalized()
        if depth.y > 0: depth = -depth
        for i in range(n):
            a = i * TAU / n
            vertices.append(center + side * math.cos(a) * ws[j] + depth * math.sin(a) * ds[j])
        for r,(ridge, fraction) in enumerate(zip(ridges, [-.66,-.35,-.08,.26,.57])):
            offset=fraction+.035*math.sin(j*.29+r*1.7)
            ridge.append(center + side * ws[j] * offset + depth * ds[j] * math.sqrt(max(.1,1-offset*offset)))
    faces = [tuple(reversed(range(n)))]
    faces += [(j*n+i, j*n+(i+1)%n, (j+1)*n+(i+1)%n, (j+1)*n+i) for j in range(len(centers)-1) for i in range(n)]
    faces.append(tuple((len(centers)-1)*n+i for i in range(n)))
    result = mesh(name, vertices, faces, mat)
    grid_uv(result,n,len(centers))
    if detail:
        for i, points in enumerate(ridges):
            line(name + ' / fine strand ' + str(i), [tuple(p) for p in points[3+i%3:-4:3]], .00022, HAIR_LIGHT if i%3 else HAIR_DARK)
    return result


def scalp_point(a, theta, afro=False):
    rx, ry, rz = (.156, .171, .171) if afro else (.115, .151, .151)
    zc = 1.65 if afro else HEAD_FIT['hair_center_z']
    direction = Vector((math.sin(theta)*math.cos(a), math.sin(theta)*math.sin(a), math.cos(theta)))
    ripple = .009*noise.noise_vector(direction*13).x + .0035*noise.noise_vector(direction*37).y if afro else 0
    return Vector(((rx+ripple) * math.sin(theta) * math.cos(a),
                   HEAD_FIT['center_y'] + (ry+ripple) * math.sin(theta) * math.sin(a),
                   zc + (rz+ripple) * math.cos(theta)))


def scalp(afro=False):
    n, rows = (128, 64) if afro else (64, 24)
    vertices = []
    for j in range(rows):
        for i in range(n):
            a = i * TAU / n
            # Follow forehead and temples, covering the baked root patch but
            # leaving eyebrows and the silhouette of both ears visible.
            end = (1.89 + .28*math.sin(a)) if afro else (1.69 + .28*math.sin(a))
            if afro: end += .023*math.sin(a*13)+.015*math.cos(a*21)
            else: end += .009*math.sin(a*23)+.006*math.sin(a*43+.7)
            theta = .002 + (end - .002) * j / (rows-1)
            vertices.append(scalp_point(a, theta, afro))
    obj = mesh('sculpted afro silhouette' if afro else 'fitted continuous hairline', vertices,
          [(j*n+i, (j+1)*n+i, (j+1)*n+(i+1)%n, j*n+(i+1)%n) for j in range(rows-1) for i in range(n)], HAIR)
    grid_uv(obj,n,rows)
    if not afro:
        for i in range(18):
            a=i*TAU/18+.04*math.sin(i*2.1)
            end=1.67+.28*math.sin(a)
            points=[tuple(scalp_point(a+.07*math.sin(j*.24+i),.16+(end-.18)*j/20)+Vector((0,0,.0005))) for j in range(21)]
            line('separate crown fibre '+str(i),points,.00024,HAIR_LIGHT if i%3 else HAIR_DARK)


def parted_fringe(short=False):
    # Side part with overlapping, finely tapered layers; no thick forehead slab.
    for i in range(6):
        u = i/5
        tress('combed side-part layer', [(.044-u*.014,.012+u*.009,1.767-u*.007),
              (.022-u*.036,-.089,1.755-u*.006),(-.040-u*.049,-.145+u*.012,1.690-u*.018),
              (-.087-u*.015,-.106+u*.013,1.630-u*.010)],
              [.010,.019,.018,.0006],[.004,.008,.006,.0004], HAIR, True)
    for i in range(3):
        tress('light right temple sweep', [(.050+i*.006,.005,1.764-i*.006),(.088+i*.006,-.070,1.733-i*.008),
              (.109,-.097+i*.010,1.674-i*.017),(.104,-.068+i*.012,1.617-i*.008)],
              [.008,.016,.013,.0005],[.004,.007,.006,.0004], HAIR, True)
    if short:
        for sign in [-1, 1]:
            tress('tapered temple', [(sign*.101, -.032, 1.688), (sign*.113, -.068, 1.629), (sign*.104, -.058, 1.575)],
                  [.019, .016, .001], [.009, .007, .001], HAIR, True)


def swap_clean_skin_maps(obj, gender):
    """Stylized keeps the delivered art but swaps in the speck-free palettes."""
    touched = False
    for mat in obj.data.materials:
        if not mat or not mat.use_nodes: continue
        key = mat.get('base_skin_map')
        if not key: continue
        shader = mat.node_tree.nodes.get('Principled BSDF')
        if not shader: continue
        filename = f'head-{gender}-medium.png' if key == 'head' else 'skin-medium.png'
        stem = filename[:-4]
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image and stem in node.image.name:
                node.image = bpy.data.images.load(str(REFINED / filename), check_existing=False)
                node.image.name = f'clean / {filename}'
                mat['clean_skin_before'] = filename
                touched = True
        if not touched:
            print('SKIN_SWAP_MISS', obj.name[:30], mat.name[:26], flush=True)
        mat['clean_skin_revision'] = 'characters-refit-v1-clean'
    return touched


def repair_skin_vertex_colours(obj):
    """Stray black corners on the delivered skin read as dotted scars."""
    fixed = 0
    for layer in obj.data.color_attributes:
        for entry in layer.data:
            if sum(entry.color[:3])/3 < .5:
                entry.color = (1.0, 1.0, 1.0, entry.color[3]); fixed += 1
    if fixed: print('VCOL_REPAIR', obj.name[:34], fixed, flush=True)


def complete_back_hair(hair):
    """A fitted, combed underlayer behind the approved outer locks.

    The supplied cut leaves the occiput exposed at the nape. This smooth
    underlayer closes it while every validated outer strand keeps its place.
    """
    vertices, faces = [], []
    cols, rows = 64, 30
    for j in range(rows):
        theta = .92 + (2.23-.92)*j/(rows-1)
        for i in range(cols+1):
            a = math.pi*i/cols
            ripple = .0009*math.sin(a*44 + theta*3)
            # Keep the side edge inside the scalp, under the supplied locks.
            # The old .118 side radius exposed a rectangular plate at the ear.
            vertices.append(((.095+ripple)*math.sin(theta)*math.cos(a),
                             -.012+(.128+ripple)*math.sin(theta)*math.sin(a),
                             1.625+.147*math.cos(theta)))
    for j in range(rows-1):
        for i in range(cols):
            p = j*(cols+1)+i
            faces.append((p, p+cols+1, p+cols+2, p+1))
    material_node = hair.data.materials[0] if hair.data.materials else None
    cap = mesh('filled posterior hair', vertices, faces, material_node)
    if hair.get('template_persona'): cap['template_persona'] = hair['template_persona']
    cap['hair_repair'] = 'Fitted underlayer closes the exposed occiput without changing approved outer locks'
    return cap


def hairstyles(source):
    global slot, item
    for pieces in source.values():
        for obj in pieces: bpy.data.objects.remove(obj, do_unlink=True)
    slot = 'hair'
    # Only the authored-in-Blender families are sculpted here. Short and Long
    # come from the delivered cuts below, so both characters share one styling.
    for item in [name for name in HAIR_ITEMS if name in SCULPTED_HAIR]:
        scalp(item == 'curly')
        if item == 'curly':
            # Continuous fine irregular curl volume, without repeated stamped
            # spirals or disconnected spheres on the surface.
            continue
        parted_fringe(item == 'short')
        if item == 'short': continue
        if item in ['long', 'royal-hair']:
            royal = item == 'royal-hair'
            # Layered back curtain fans gently across the shoulders.
            for i in range(7):
                a = .18 + (math.pi-.36)*i/6
                x, y = .104*math.cos(a), HEAD_FIT['center_y'] + .128*math.sin(a)
                tress('layered back lengths', [(x*.83, y*.78, 1.722), (x*1.10, y*1.10, 1.60),
                      (x*1.27, y*1.12+.012, 1.455), (x*1.19, y*1.08+.035, 1.33),
                      (x*.93, y*1.03+.043, (1.25 if not royal else 1.20)+.035*math.sin(i*1.7))],
                      [.018,.031,.030,.020,.001], [.011,.017,.013,.008,.001], HAIR, True)
            for sign in [-1, 1]:
                for k in range(2 if not royal else 3):
                    phase = k*.014
                    points = [(sign*(.090+phase),-.072+phase,1.681),
                              (sign*(.118+phase),-.101+phase,1.555),
                              (sign*(.126 if royal else .142)+sign*phase,-.076+phase,1.44),
                              (sign*(.158 if royal else .121),-.020+phase,1.33),
                              (sign*(.100 if royal else .081),.035+phase,(1.20 if royal else 1.28)+k*.019)]
                    tress('flowing face-framing lock', points, [.019,.025,.026,.017,.001], [.008,.011,.011,.007,.001], HAIR, True)
                if royal:
                    tress('swept royal side braid', [(sign*.047, .082, 1.751), (sign*.112, .106, 1.683), (sign*.132, .046, 1.614)],
                          [.015, .018, .004], [.008, .012, .003], HAIR, True)
                    ell('small royal hair jewel', (sign*.131, -.089, 1.574), (.009, .005, .013), GEM, 12)
        else:
            for sign in [-1, 1]:
                tress('gathered hair behind ear', [(sign*.078, .083, 1.722), (sign*.118, .104, 1.621), (sign*.122, .073, 1.539)],
                      [.028, .034, .019], [.015, .020, .010], HAIR, True)
                for strand in range(3):
                    pts = []
                    for j in range(49):
                        t = j/48
                        phase = t*TAU*5 + strand*TAU/3
                        taper = 1-.34*t
                        pts.append((sign*(.122+.013*math.sin(phase)*taper), .064+.010*math.cos(phase)*taper, 1.554-.305*t))
                    line('continuous interwoven braid', pts, .0085, HAIR if strand != 1 else HAIR_DARK)
                ring('slim braid tie', sign*.122, .064, 1.248, .015, .015, .003, GOLD)
                tress('tapered braid end', [(sign*.122, .064, 1.248), (sign*.123, .064, 1.222), (sign*.115, .067, 1.203)],
                      [.012, .015, .001], [.009, .009, .001], HAIR)
    bpy.context.view_layer.update()
    # The delivered cuts are shared by both personas: no `template_persona`, so
    # `fit_equipment` fits the same Long (girl source) and Short (boy source) to
    # each head through that character's hat-seat transform. A boy wearing Long
    # gets the girl's default cut adapted to his head, and vice versa.
    use_supplied_hair = os.environ.get('HAIR_SUPPLIED', '1') != '0'
    supplied = [entry for entry in SUPPLIED_HAIR if entry[1] in HAIR_ITEMS] if use_supplied_hair else []
    # A cut sculpted around the ear comes in one version per ear shape: the
    # `-human-ear` file is grown around the default human ear (`ear_fit`).
    variants = []
    for gender, hair_id in supplied:
        variants.append((gender, hair_id, 'elf' if (HAIR_REFIT / f'{gender}-human-ear.glb').exists() else None))
        if variants[-1][2]:
            variants.append((f'{gender}-human-ear', hair_id, 'human'))
    for gender, hair_id, ear_fit in variants:
        item = hair_id
        before = set(bpy.context.scene.objects)
        bpy.ops.import_scene.gltf(filepath=str(HAIR_REFIT / f'{gender}.glb'))
        imported = list(set(bpy.context.scene.objects) - before)
        if ear_fit:
            for obj in imported:
                obj['ear_fit'] = ear_fit
        # The delivered cuts wear the app hair material: the shared normal and
        # roughness maps keep the strands readable, and the viewer recolours
        # every 'Hair /' material from the shop palette.
        hair_material = HAIR_SHADED if hair_id in SHADED_HAIR else HAIR
        for obj in imported:
            if obj.type != 'MESH': continue
            matrix = obj.matrix_world.copy()
            obj.parent = None
            obj.data.transform(matrix)
            obj.matrix_world = Matrix.Identity(4)
            if hair_id in SHADED_HAIR:
                # The importer names COLOR_0 'Color'; the shaded material reads it.
                obj.data.color_attributes[0].name = 'HairShade'
            # The Bun's pin is jewellery, not hair: it keeps its gold whatever
            # hair colour the shop applies; so do pearls and stones set in a cut.
            jewel = (GOLD if 'hair pin' in obj.name else HEADWEAR_MATERIALS['pearl'] if 'hair pearl' in obj.name
                     else HEADWEAR_MATERIALS['sapphire'] if 'hair gem' in obj.name else None)
            tag(obj, f'{gender} / supplied hairstyle', jewel or hair_material)
        for obj in imported:
            if obj.type != 'MESH': bpy.data.objects.remove(obj, do_unlink=True)
    # Close the exposed occiput behind the approved outer locks with a fitted,
    # combed underlayer. The validated outer strands stay untouched.
    if use_supplied_hair and 'long' in HAIR_ITEMS:
        slot, item = 'hair', 'long'
        complete_back_hair(next(obj for obj in objects if obj.get('shop_slot') == 'hair'
                                and obj.get('shop_id') == 'long'))
    bpy.context.view_layer.update()
    # Hats compress and cover the crown; open crowns preserve the coiffure.
    for original in [o for o in objects if o.get('shop_slot') == 'hair']:
        item = original['shop_id']
        if original.type != 'MESH':
            bpy.ops.object.select_all(action='DESELECT'); original.select_set(True)
            bpy.context.view_layer.objects.active = original; bpy.ops.object.convert(target='MESH')
        original['hat_fit'] = 'open'
        crowned = duplicate(original, original.name + ' / fitted crown')
        crowned['hat_fit'] = 'crowned'
        matrix, inverse = crowned.matrix_world.copy(), crowned.matrix_world.inverted()
        for v in crowned.data.vertices:
            co = matrix @ v.co
            # The ported cuts keep their locks: only the crown volume tucks in
            # under the band. Squeezing the whole head used to pull the fringe
            # through the forehead, which is exactly the clipping we measure.
            # The ported cuts (Braid, Bun) only tuck from the band up, so the
            # Bun's chignon, entirely below 1.69 m, stays whole under a crown.
            ported = item in ('curly', 'bun', 'ponytail')
            entry = max(0, min(1, (co.z-(1.712 if ported else 1.650))/(.020 if ported else .029)))
            exit = max(0, min(1, (1.831-co.z)/.031))
            weight = (entry*entry*(3-2*entry)) * (exit*exit*(3-2*exit))
            radial = math.hypot(co.x/.108, (co.y-HEAD_FIT['center_y'])/.132)
            if radial > 1:
                scale = 1+(1/radial-1)*weight
                co.x *= scale
                co.y = HEAD_FIT['center_y']+(co.y-HEAD_FIT['center_y'])*scale
            v.co = inverse @ co
        crowned.data.update()
        clipped = duplicate(original, original.name + ' / beneath hat')
        clipped['hat_fit'] = 'covered'
        bm = bmesh.new(); bm.from_mesh(clipped.data); bm.transform(clipped.matrix_world)
        bmesh.ops.bisect_plane(bm, geom=list(bm.verts)+list(bm.edges)+list(bm.faces),
                              plane_co=(0,0,HEAD_FIT['under_hat_z']), plane_no=(0,0,1), clear_outer=True, dist=.00001)
        bm.transform(clipped.matrix_world.inverted()); bm.to_mesh(clipped.data); bm.free()
        headwear.tuck_under_opening(clipped)


def hat_seat_matrix(who):
    """Authored hat space -> the character's measured head (hat seat)."""
    seat = CONTRACT['characters'][CHARACTERS[who]]['anchors']['hat_seat']
    scale = Vector(((seat['ellipse']['rx']+.008)/HEAD_FIT['hat_inner_x'],
                    (seat['ellipse']['rz']+.018)/HEAD_FIT['hat_inner_y'], 1))
    return anchor_matrix('hat_seat', who) @ Matrix.Translation((0,0,.012)) @ Matrix.Diagonal((*scale,1)) @ Matrix.Translation((0,-HEAD_FIT['center_y'],-HEAD_FIT['hat_seat_z']))


def hats():
    """Hats and eyewear, modelled in tools/blender/headwear.py.

    Eyewear belongs to the accessory slot but rides the same hat-seat fit:
    it is drawn on Noa's measured face, moved into hat space with the inverse
    of his fit, and the shared fit then places it on each character.
    """
    global slot, item

    def emit(obj, item_id, name, key):
        global slot, item
        slot, item = ('accessory' if item_id in EYEWEAR else 'hat'), item_id
        tag(obj, name, HEADWEAR_MATERIALS[key])
    headwear.build(emit, hat_seat_matrix('male').inverted(), HEADWEAR_MATERIALS)
    slot, item = 'core', 'base'


def sword(x, y, z, length=.61, name='sword'):
    line(name + ' leather grip', [(x,y,z-.065),(x,y,z+.065)], .011, LEATHER)
    for j in range(6): ring(name + ' grip binding', x, y, z - .055 + j * .021, .0115, .0115, .0012, GOLD)
    ell(name + ' pommel', (x, y, z - .083), (.026, .023, .026), GOLD)
    prism(name + ' curved crossguard', [(-.101, -.017), (-.098, .012), (-.035, .027), (0, .009), (.035, .027), (.098, .012), (.101, -.017), (.035, -.007), (0, -.014), (-.035, -.007)], (x, y, z + .082), .028, GOLD)
    start = z + .095
    width = .037 if length > .4 else .025
    vertices = [(x - width, y, start), (x, y - .014, start), (x + width, y, start), (x, y + .014, start), (x - width * .7, y, start + length * .73), (x, y - .012, start + length * .73), (x + width * .7, y, start + length * .73), (x, y + .012, start + length * .73), (x, y, start + length)]
    mesh(name + ' faceted steel blade', vertices, [(i, (i + 1) % 4, (i + 1) % 4 + 4, i + 4) for i in range(4)] + [(i + 4, (i + 1) % 4 + 4, 8) for i in range(4)], STEEL, False)


def shield(x, y, z, royal=False):
    outline = [(-.145, .19), (0, .213), (.145, .19), (.146, .005), (.097, -.14), (0, -.218), (-.097, -.14), (-.146, .005)]
    prism('shield metal rim', outline, (x, y, z), .045, GOLD if royal else STEEL)
    prism('blue shield enamel', [(a * .88, b * .9) for a, b in outline], (x, y - .029, z), .022, ENAMEL)
    star('shield raised star', (x, y - .048, z), .09, GOLD)
    for dx, dz in [(-.12, .163), (.12, .163), (-.10, -.05), (.10, -.05)]: ell('shield rivet', (x + dx, y - .044, z + dz), (.009, .006, .009), GOLD)
    box('shield wrist bracket', (x, y + .064, z), (.032, .11, .081), LEATHER)


def mounted(start, name, source_origin, kind):
    for obj in objects[start:]:
        obj['mount_anchor'] = name
        obj['mount_source_origin'] = list(source_origin)
        obj['mount_kind'] = kind


def weapons():
    global slot, item
    slot = 'weapon'
    item = 'star-shield'; start = len(objects); shield(-.575, -.115, .982)
    mounted(start, 'wrist_left', (-.575,-.004,.982), 'shield')
    item = 'pencil-sword'; start = len(objects); sword(.582, -.023, .886)
    mounted(start, 'grip_right', (.582,-.023,.886), 'blade')
    item = 'dual-daggers'
    for sign, side in [(-1,'left'),(1,'right')]:
        start = len(objects); sword(sign*.582, -.023, .886, .28, 'dagger')
        mounted(start, 'grip_'+side, (sign*.582,-.023,.886), 'blade')
    item = 'swords-and-shield'; start = len(objects); shield(-.575, -.115, .982, True)
    mounted(start, 'wrist_left', (-.575,-.004,.982), 'shield')
    start = len(objects); sword(.582, -.023, .886, .66, 'royal sword')
    mounted(start, 'grip_right', (.582,-.023,.886), 'blade')
    before = len(objects); sword(0, .252, 1.38, .56, 'back sword')
    # The second sword rests diagonally outside the cloak.
    bpy.context.view_layer.update()
    transform = Matrix.Translation((.11, .252, 1.30)) @ Matrix.Rotation(math.radians(155), 4, 'Y') @ Matrix.Translation((0, -.252, -1.38))
    for obj in objects[before:]: obj.matrix_world = transform @ obj.matrix_world
    mounted(before, 'back', (0,.135,1.19), 'back')
    item = 'lore-lantern'
    start = len(objects)
    x, y = .582, -.023
    line('lantern carrying handle', [(x - .039, y, .79), (x - .037, y, .855), (x, y, .886), (x + .037, y, .855), (x + .039, y, .79)], .0045, GOLD)
    box('lantern glowing panes', (x, y, .7), (.078, .076, .151), AMBER)
    for z in [.612, .787]: box('lantern brass cap', (x, y, z), (.119, .112, .024), GOLD)
    for dx in [-.046, .046]:
        for dy in [-.043, .043]: line('lantern corner post', [(x + dx, y + dy, .622), (x + dx, y + dy, .779)], .0045, GOLD)
    ell('lantern vent', (x, y, .811), (.024, .022, .026), GOLD)
    mounted(start, 'grip_right', (.582,-.023,.886), 'lantern')
    item = 'spell-grimoire'
    start = len(objects)
    x, y, z = .591, -.042, .89
    box('parchment pages', (x, y, z), (.145, .032, .206), IVORY)
    for dy in [-.022, .022]: box('leather book cover', (x, y+dy, z), (.165, .009, .226), PURPLE)
    box('rounded book spine', (x-.074, y, z), (.025, .053, .226), LEATHER)
    for dz in [-.073,.073]: box('gold spine band', (x-.081,y,z+dz), (.013,.058,.015), GOLD)
    star('book cover sigil', (x,y-.031,z), .048, GOLD, 4)
    for dz in [-.073,.073]: line('page layers', [(x-.048,y-.019,z+dz),(x+.069,y-.019,z+dz)], .0015, LEATHER)
    mounted(start, 'grip_right', (.582,-.023,.886), 'book')
    item = 'word-wand'
    start = len(objects)
    line('wooden staff', [(.582, -.023, .74), (.582, -.023, 1.44)], .011, LEATHER)
    for z in [.79, .93, 1.405]: ring('staff metal band', .582, -.023, z, .017, .017, .005, GOLD)
    for sign in [-1, 1]: line('crystal cradle', [(.582, -.023, 1.435), (.582 + sign * .068, -.023, 1.518), (.582 + sign * .052, -.023, 1.582)], .009, GOLD)
    prism('wand crystal', [(0, .101), (.043, 0), (0, -.093), (-.043, 0)], (.582, -.023, 1.539), .052, GEM)
    mounted(start, 'grip_right', (.582,-.023,.886), 'wand')


def hand_mount(name, kind):
    """Mount orientation relative to the delivered anatomical anchor frame."""
    frame = anchor_matrix(name)
    position = frame.translation.copy()
    if kind in ['blade','back']:
        # The hand +Y axis points toward the relaxed fingers: blades point
        # down naturally and their guard follows the knuckle-row axis.
        return frame
    if kind == 'book':
        # Offset the book's edge into the palm rather than its thick centre.
        return frame @ Matrix.Translation((.045,0,0))
    side = 1 if name.endswith('left') else -1
    if kind == 'shield':
        elbow = anchor_position('elbow_left')
        up = (elbow-position).normalized()
        position = position.lerp(elbow, .30)
        outward = Vector((side,0,0))
        outward = (outward-up*up.dot(outward)).normalized()
    else:
        # Clear the thighs/upper arms while retaining the exact grip centre.
        up = Vector((side*(.20 if kind == 'wand' else -.20),0,.98)).normalized()
        outward = Vector((0,-1,0))
    right = up.cross(outward).normalized()
    outward = right.cross(up).normalized()
    # Authored item axes in Blender are +X right, +Z up, -Y front.
    basis = Matrix((right, -outward, up)).transposed().to_4x4()
    basis.translation = position
    return basis


def fit_equipment():
    global slot, item, persona
    bpy.context.view_layer.update()
    templates = [obj for obj in objects if obj.get('shop_slot') in ['hair','hat','weapon']
                 or (obj.get('shop_slot') == 'accessory' and obj.get('shop_id') in EYEWEAR)]
    for persona, gender in CHARACTERS.items():
        head_matrix = hat_seat_matrix(persona)
        HEAD_FITS[persona] = {'anchor': CONTRACT['characters'][gender]['anchors']['hat_seat']['world'], 'clearance': [0,.012,0],
                             'templateToCharacter': column_major(C @ head_matrix @ C.inverted())}
        for original in templates:
            if original.get('template_persona', persona) != persona:
                continue
            slot, item = original['shop_slot'], original['shop_id']
            fitted = duplicate(original, gender+' / '+original.name)
            if slot in ['hair','hat','accessory']:
                transform, name = head_matrix, 'hat_seat'
            else:
                name = original['mount_anchor']
                transform = hand_mount(name, original['mount_kind']) @ Matrix.Translation(-Vector(original['mount_source_origin']))
            fitted.matrix_world = transform @ original.matrix_world
            reference = anchor(name)
            fitted['attachment'] = name
            fitted['attachment_origin'] = reference['position']
            fitted['attachment_quaternion'] = reference['quaternion']
            fitted['attachment_axes'] = 'glTF: +Y up, +Z front, metres; anatomical left/right'
            fitted['template_to_character'] = column_major(C @ transform @ C.inverted())
            fitted['base_revision'] = CONTRACT['revision']
        bpy.context.view_layer.update()
    for original in templates:
        objects.remove(original); bpy.data.objects.remove(original, do_unlink=True)
    persona = None


SKULL_TREES = {}


def conform_hair_to_head(hair, skin, clearance=.002, floor_z=1.50, max_distance=.09):
    """Lift the strands that would sit inside that character's own head.

    A delivered cut is authored once, then fitted to Noa and Mila by the
    hat-seat transform. The two heads differ, so a strand that clears Mila's
    brow can still be buried in Noa's temple. Measuring the signed distance to
    each character's skin gives every head its own correction instead of one
    approximate global fit, and guarantees a visible hairline everywhere.
    """
    tree = SKULL_TREES.get(skin.name)
    if tree is None:
        # The ears are loose shells worn in several shapes (human by default,
        # elf or pierced as accessories), so hair is fitted to the skull
        # alone: it lies under whichever ear is worn, with one contour for
        # all of them, instead of wrapping the pointed elf ear.
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated = skin.evaluated_get(depsgraph)
        bm = bmesh.new(); bm.from_mesh(evaluated.to_mesh()); bm.transform(skin.matrix_world)
        evaluated.to_mesh_clear()
        ears = {v.index for shells in ear_islands(bm).values() for shell in shells for v in shell}
        tree = SKULL_TREES[skin.name] = skull_tree(bm, ears)
        bm.free()
    hair_matrix = hair.matrix_world
    inverse = hair_matrix.inverted()
    # Cuts tucked behind the ear by clear_ear_space keep those locks inside
    # the skull: lifting them would press them flat on the skull, where the
    # smaller human ear no longer hides them. Only the contour's shoulder is
    # lifted; the skull under the ear is capped, so the tucked locks vanish.
    tucked = hair.get('ear_clearance_vertices') is not None
    weight = HUMAN_EAR_WEIGHT.get(skin.name) if hair.get('ear_fit') == 'human' else ear_weight
    lifted = 0
    for vertex in hair.data.vertices:
        world = hair_matrix @ vertex.co
        if world.z < floor_z: continue
        if (tucked and abs(world.x) > .06 and -.05 < world.y < .075 and 1.50 < world.z < 1.635
                and weight(world.y, world.z) > .5):
            continue
        location, normal, _index, _distance = tree.find_nearest(world, max_distance)
        if location is None: continue
        if (world - location).dot(normal) < clearance:
            vertex.co = inverse @ (location + normal * clearance)
            lifted += 1
    hair.data.update()
    return lifted


def refine_seat_silhouette(selected):
    """Reduce the posterior hip volume slightly, including every fitted outfit.

    Apply once to evaluated meshes, after tailoring. The smooth field leaves
    the waist anchors, front pelvis, legs and arms unchanged.
    """
    for obj in selected:
        if obj.type != 'MESH' or obj.get('shop_slot') not in ['core','persona','outfit']:
            continue
        # Capes hang free behind the seat: pulling them in would push the
        # belt and skirt through the cloth.
        if obj.get('drape'):
            continue
        matrix=obj.matrix_world.copy();inverse=matrix.inverted()
        for vertex in obj.data.vertices:
            p=matrix @ vertex.co
            if not (.68<p.z<1.025 and p.y>0 and abs(p.x)<.24):
                continue
            height=math.sin(math.pi*(p.z-.68)/.345)**2
            rear=min(1,p.y/.08);rear=rear*rear*(3-2*rear)
            side=min(1,(.24-abs(p.x))/.05);side=side*side*(3-2*side)
            weight=height*rear*side
            p.y*=1-.18*weight
            p.x*=1-.035*weight
            vertex.co=inverse @ p
        obj.data.update()


def torus(name, center, u, v, radius, wire, mat, segments=28, sides=10):
    """Closed ring of the circle center + radius*(cos t*u + sin t*v)."""
    w = u.cross(v).normalized()
    vertices = []
    for i in range(segments):
        t = TAU * i / segments
        axis = u * math.cos(t) + v * math.sin(t)
        for j in range(sides):
            s = TAU * j / sides
            vertices.append(tuple(center + axis * (radius + wire * math.cos(s)) + w * (wire * math.sin(s))))
    faces = [(i * sides + j, i * sides + (j + 1) % sides,
              ((i + 1) % segments) * sides + (j + 1) % sides, ((i + 1) % segments) * sides + j)
             for i in range(segments) for j in range(sides)]
    return mesh(name, vertices, faces, mat)


def ear_copy(skin, name, ear_ids, positions=None):
    """Copy of the skin keeping only the ear shells (materials, UVs, colours).

    `positions` (vertex index -> world position) reshapes the copy; its
    normals are then recomputed, shell by shell, from the new surface.
    """
    obj = skin.copy()
    obj.data = skin.data.copy()
    bpy.context.scene.collection.objects.link(obj)
    for key in ['head_bounds_min', 'head_bounds_max', 'reference_skin_triangles']:
        if key in obj: del obj[key]
    inverse = obj.matrix_world.inverted()
    bm = bmesh.new(); bm.from_mesh(obj.data); bm.verts.ensure_lookup_table()
    for index, position in (positions or {}).items():
        bm.verts[index].co = inverse @ position
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.index not in ear_ids], context='VERTS')
    bm.to_mesh(obj.data); bm.free()
    if positions:
        obj.data.normals_split_custom_set([(0, 0, 0)] * len(obj.data.loops))
        for polygon in obj.data.polygons: polygon.use_smooth = True
    obj.data.update()
    obj['part'] = 'ears'
    return tag(obj, name)


HUMAN_EAR = {}
PRE_HAIR = {}


def human_ear_base():
    """Sculpted ear mesh in its local frame, built once per run."""
    if 'mesh' not in HUMAN_EAR:
        obj = human_ear_mesh('sculpted human ear')
        HUMAN_EAR['mesh'] = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
    return HUMAN_EAR['mesh']


def plain_skin_texel(skin, ear_ids):
    """(material index, UV) of a representative skin texel of the painted ear.

    The sculpted ear carries its own relief, so it takes one plain texel of the
    head map the elf ear was painted with (the median ear colour): the viewer
    then tints it with the chosen skin tone like the rest of the head.
    """
    import numpy as np
    uv = skin.data.uv_layers.active
    loops = [(poly.material_index, loop) for poly in skin.data.polygons
             if all(v in ear_ids for v in poly.vertices) for loop in poly.loop_indices]
    index = max({m for m, _l in loops}, key=lambda m: sum(1 for k, _l in loops if k == m))
    material = skin.data.materials[index]
    node = base_color_image_node(material)
    samples = [uv.data[loop].uv.copy() for m, loop in loops if m == index]
    if not node:
        return index, samples[0]
    image = node.image
    w, h = image.size
    pixels = np.empty(w * h * 4, np.float32); image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(h, w, 4)[..., :3]
    colours = np.array([pixels[min(h - 1, int((s.y % 1) * h)), min(w - 1, int((s.x % 1) * w))] for s in samples])
    median = np.median(colours, axis=0)
    best = int(np.argmin(((colours - median) ** 2).sum(1)))
    return index, samples[best]


def human_ear_object(skin, name, tree, texel):
    """Both sculpted human ears of one character, in world space, skin material."""
    base = human_ear_base()
    vertices, faces = [], []
    for side in (1, -1):
        matrix = human_ear_matrix(tree, side)
        offset = len(vertices)
        vertices += [tuple(matrix @ v.co) for v in base.vertices]
        for poly in base.polygons:
            indices = [offset + i for i in poly.vertices]
            faces.append(tuple(indices if side > 0 else reversed(indices)))
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    material_index, uv = texel
    data.materials.append(skin.data.materials[material_index])
    layer = data.uv_layers.new(name=skin.data.uv_layers.active.name)
    for entry in layer.data:
        entry.uv = uv
    for src_attr in skin.data.color_attributes:
        if src_attr.domain == 'CORNER':
            attr = data.color_attributes.new(src_attr.name, 'BYTE_COLOR', 'CORNER')
            for entry in attr.data:
                entry.color = (1.0, 1.0, 1.0, 1.0)
    if 'Color' in data.color_attributes:
        data.color_attributes.active_color_name = 'Color'
        data.color_attributes.default_color_name = 'Color'
    for poly in data.polygons:
        poly.use_smooth = True
    data.update()
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj['part'] = 'ears'
    obj['ear_model'] = 'sculpted human ear (SDF, human_ear_model.py)'
    return tag(obj, name)


HUMAN_EAR_PAD = .0008     # locks clear the human ear by this much
HUMAN_EAR_BAND = .0045    # ...and turn inward over this band around it
HUMAN_EAR_WEIGHT = {}
# Cuts whose locks pass over the top of the human ear before tucking behind
# it, instead of stopping on its contour.
DRAPED_HAIR = {'long', 'curly'}
DRAPE_DEPTH = {'long': .042, 'curly': .030}   # the top of the ear the locks lie over
DRAPE_CLEARANCE = .0022   # above the ear surface
DRAPE_SLOPE = .85         # how fast the lift fades away from the ear
# Cuts that leave the skull bare where the elf ear stood: the human variant
# gets a hair underlayer there (hair_fill, elf window only).
UNDERLAYER_HAIR = {'spiky', 'curly'}
# ...and the spiky locks just above that window are copied down over it.
CLONED_HAIR = {'spiky'}
# Underlayer shade: under cloned locks it must read as depth, not as a plane.
UNDERLAYER_SHADE = {'spiky': .5}
# Braid: its side sweeps back high above the ear. With the human ear, one
# combed lock runs from the temple over the top of the ear into the braid
# (world frame after fitting, +X side; mirrored).
EAR_LOCK_PATHS = {'curly': [
    ([(.086, -.046, 1.636), (.101, -.026, 1.604), (.108, -.008, 1.589), (.108, .014, 1.581),
      (.098, .042, 1.568), (.082, .068, 1.554)],
     [.002, .010, .013, .013, .011, .002], [.002, .0035, .0042, .0042, .0035, .0008]),
]}


def human_ear_weight(skin):
    """ear_weight stencil of the sculpted human ear seated on this head."""
    if skin.name not in HUMAN_EAR_WEIGHT:
        bm = bmesh.new(); bm.from_mesh(skin.data); bm.transform(skin.matrix_world)
        ids = {v.index for shells in ear_islands(bm).values() for shell in shells for v in shell}
        cap_openings(bm, ids)
        tree = skull_tree(bm, ids)
        bm.free()
        base = human_ear_base()
        points = [human_ear_matrix(tree, side) @ v.co for side in (1, -1) for v in base.vertices]
        outline = side_outline(points, HUMAN_EAR_PAD)
        HUMAN_EAR_WEIGHT[skin.name] = lambda y, z: ear_weight(y, z, outline, HUMAN_EAR_BAND)
        HUMAN_EAR_WEIGHT[skin.name + ' outline'] = outline
        # Outer surface of each ear seen from the side: highest |x| per 2 mm cell.
        surface = {}
        for side in (1, -1):
            cells = {}
            for p in points:
                if p.x * side <= 0:
                    continue
                key = (round(p.y / .002), round(p.z / .002))
                if abs(p.x) > cells.get(key, (0,))[0]:
                    cells[key] = (abs(p.x), p.y, p.z)
            surface[side] = np.array(list(cells.values()))
        HUMAN_EAR_WEIGHT[skin.name + ' surface'] = surface
    return HUMAN_EAR_WEIGHT[skin.name]


def drape_human_ear(obj, skin, depth=.030):
    """Lay the locks over the top of the human ear, tucked behind it below.

    Over the top DRAPE_DEPTH of the ear, lock vertices are lifted onto a tent
    over the ear surface (DRAPE_CLEARANCE above it, fading at DRAPE_SLOPE), so
    the locks run over the ear. Below, they are tucked like `clear_ear_space`,
    which reads as hair slipped behind the ear.
    """
    weight = human_ear_weight(skin)
    surface = HUMAN_EAR_WEIGHT[skin.name + ' surface']
    matrix = obj.matrix_world.copy(); inverse = matrix.inverted()
    moved = 0
    for side in (1, -1):
        ear = surface[side]
        top = ear[:, 2].max()
        cut = top - depth
        for vertex in obj.data.vertices:
            p = matrix @ vertex.co
            if p.x * side < .06 or not -.06 < p.y < .09 or not 1.49 < p.z < 1.66:
                continue
            high = max(0.0, min(1.0, (p.z - cut) / .008))
            high = high * high * (3 - 2 * high)
            x = abs(p.x)
            w = weight(p.y, p.z) * (1 - high)
            if w > 0:
                inner = .077 + .001 * math.tanh((x - .077) / .025)
                x = x * (1 - w) + inner * w
            if high > 0:
                d = np.hypot(ear[:, 1] - p.y, ear[:, 2] - p.z)
                tent = float((ear[:, 0] + DRAPE_CLEARANCE - DRAPE_SLOPE * d).max())
                if tent > x:
                    x += (tent - x) * high
            if x != abs(p.x):
                p.x = side * x
                vertex.co = inverse @ p
                moved += 1
    obj.data.update()
    obj['ear_fit'] = 'human'
    obj['ear_clearance_revision'] = 'human-ear-drape-v1'
    obj['ear_clearance_vertices'] = moved
    return moved


def human_ear_twin(obj, skin):
    """Copy of an unclear haircut piece, to be cleared around the human ear."""
    twin = obj.copy(); twin.data = obj.data.copy()
    for collection in obj.users_collection:
        collection.objects.link(twin)
    twin['ear_fit'] = 'human'
    obj['ear_fit'] = 'elf'
    return twin


def clear_human_ear(obj, skin):
    obj['ear_fit'] = 'human'
    return clear_ear_space(obj, human_ear_weight(skin), 'human-ear-outline-v1')


def keep_faces(obj, mask):
    """Delete the faces of obj where mask is False, and the loose vertices."""
    bm = bmesh.new(); bm.from_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if not mask[f.index]], context='FACES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bm.to_mesh(obj.data); bm.free(); obj.data.update()


def split_ear_variants(elf, human):
    """Share what the two clearances leave identical; keep one piece per ear.

    `elf` and `human` are the same haircut piece, cleared around the elf ear
    and around the human ear. Only faces touching a vertex that differs go to
    the per-ear pieces (`ear_fit`); the rest stays in the shared piece, so the
    catalogue carries the locks near the ear twice, not the whole cut. The
    pieces meet on unmoved vertices, without a seam.
    Returns the new elf piece (or None when nothing differs).
    """
    count = len(elf.data.vertices)
    a = np.empty(count * 3); b = np.empty(count * 3)
    elf.data.vertices.foreach_get('co', a); human.data.vertices.foreach_get('co', b)
    moved = np.abs((a - b).reshape(-1, 3)).max(1) > 1e-7
    loops = np.empty(len(elf.data.loops), np.int64); elf.data.loops.foreach_get('vertex_index', loops)
    starts = np.empty(len(elf.data.polygons), np.int64); elf.data.polygons.foreach_get('loop_start', starts)
    ear = np.logical_or.reduceat(moved[loops], starts) if len(starts) else np.zeros(0, bool)
    for key in ('ear_fit',):
        if key in elf: del elf[key]
    if not ear.any():
        return None
    piece = elf.copy(); piece.data = elf.data.copy()
    for collection in elf.users_collection:
        collection.objects.link(piece)
    piece.name = elf.name + ' / elf ear locks'
    human.name = elf.name + ' / human ear locks'
    piece['ear_fit'] = 'elf'; human['ear_fit'] = 'human'
    keep_faces(piece, ear); keep_faces(human, ear); keep_faces(elf, ~ear)
    elf['ear_fit_shared'] = int((~ear).sum())
    return piece


def clone_locks_down(sources, shell, skull, avoid):
    """bmesh of the cut's own locks, copied down over the hole `shell` covers.

    Per side, the locks just above the hole (as tall as the hole) are copied
    and lowered by its height, keeping their height above the skull, their
    UVs and their shade, so the hole is filled with the same hair. Faces over
    the human ear (`avoid`(y, z) > .3) are dropped.
    """
    out = bmesh.new()
    uv_out = out.loops.layers.uv.new('UVMap')
    shade_out = out.verts.layers.float.new('shade')
    for side in (1, -1):
        points = [v.co for v in shell.verts if v.co.x * side > 0]
        if len(points) < 3:
            continue
        y0, y1 = min(p.y for p in points), max(p.y for p in points)
        z0, z1 = min(p.z for p in points), max(p.z for p in points)
        height = z1 - z0
        for obj in sources:
            mesh, matrix = obj.data, obj.matrix_world
            uv = mesh.uv_layers.active.data if mesh.uv_layers else None
            colour = mesh.color_attributes[0] if mesh.color_attributes else None
            loop_colour = colour and colour.domain == 'CORNER'
            coords = [matrix @ v.co for v in mesh.vertices]
            moved, made = {}, {}
            for poly in mesh.polygons:
                c = matrix @ poly.center
                if c.x * side < .065 or not (y0 - .006 < c.y < y1 + .006) or not (z1 - .002 < c.z < z1 + height):
                    continue
                target = []
                for index in poly.vertices:
                    if index not in moved:
                        # Rigid drop, plus the skull's own change of width
                        # between the two heights: the lock keeps its volume.
                        p = coords[index]
                        q = p - Vector((0, 0, height * .9))
                        shift = skull_x(skull, side, q.y, q.z) - skull_x(skull, side, p.y, p.z)
                        moved[index] = q + Vector((side * shift, 0, 0))
                    target.append(moved[index])
                centre = sum(target, Vector()) / len(target)
                if centre.z < z0 - .004 or abs(centre.x) < .06:
                    continue
                verts = []
                for index, q in zip(poly.vertices, target):
                    # Shared vertices keep the locks welded (smooth shading).
                    v = made.get(index)
                    if v is None:
                        v = made[index] = out.verts.new(q)
                        value = 1.0
                        if colour and not loop_colour:
                            value = colour.data[index].color[0]
                        v[shade_out] = value
                    verts.append(v)
                try:
                    face = out.faces.new(verts)
                except ValueError:
                    continue
                for loop, index in zip(face.loops, poly.loop_indices):
                    if uv:
                        loop[uv_out].uv = uv[index].uv
                    if loop_colour:
                        loop.vert[shade_out] = colour.data[index].color[0]
    # Whole locks only, behind the ear: a lock touching the ear or reaching
    # in front of it is dropped entirely rather than cut into a ragged edge.
    seen = set()
    for start in list(out.verts):
        if start in seen:
            continue
        island, stack = [], [start]
        seen.add(start)
        while stack:
            v = stack.pop(); island.append(v)
            for e in v.link_edges:
                o = e.other_vert(v)
                if o not in seen:
                    seen.add(o); stack.append(o)
        if any(v.co.y < -.004 or avoid(v.co.y, v.co.z) > .05 for v in island):
            bmesh.ops.delete(out, geom=island, context='VERTS')
    return out


def split_ears(selected):
    """Human ears by default; the delivered elf ears become an accessory.

    The delivered ears are loose shells plugging an opening in the skin; the
    opening is capped, so any ear sits on a closed skull. Per character this makes:
      * `persona / human ears` — a sculpted anatomical ear (human_ear_model.py);
      * `elf-ears / pointed elf ears` — the delivered ears, untouched.
    Hair was fitted around the elf ears (the larger ones); the bare skull that
    leaves around the human ear is then covered by a hair shell (hair_fill.py).
    """
    global slot, item, persona
    created = []
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for skin in [obj for obj in selected if obj.get('part') == 'skin' and obj.get('fit_persona')]:
        persona = skin['fit_persona']; gender = CHARACTERS[persona]
        bm = bmesh.new(); bm.from_mesh(skin.data); bm.transform(skin.matrix_world)
        sides = ear_islands(bm)
        ear_ids = {v.index for shells in sides.values() for shell in shells for v in shell}
        texel = plain_skin_texel(skin, ear_ids)
        slot, item = 'accessory', 'elf-ears'
        elf = ear_copy(skin, f'{gender} / pointed elf ears', ear_ids)
        elf['ear_style'] = 'elf'
        original_ids = set(ear_ids)
        # Cap the skin openings first: the skull is then measured, and the
        # sculpted ear seated, on the closed surface.
        cap_openings(bm, ear_ids)
        tree = skull_tree(bm, ear_ids)
        slot, item = 'persona', persona
        default = human_ear_object(skin, f'{gender} • human ears', tree, texel)
        default['ear_style'] = 'human'
        created += [default, elf]
        ear_points = [default.matrix_world @ v.co for v in default.data.vertices]
        # Hair: cover the skull the elf-ear clearance left bare around the ear.
        attachments = {side: ear_attachment(ear_points, tree, side) for side in (1, -1)}
        elf_tree = hair_tree(elf, bpy.context.evaluated_depsgraph_get())
        # One shell per cut (and hat fit), on its largest hair-material piece,
        # under the cover of all its pieces.
        cuts = {}
        for obj in selected:
            if obj.get('shop_slot') == 'hair' and obj.get('fit_persona') == persona and obj.name in PRE_HAIR:
                cuts.setdefault((obj.get('shop_id'), obj.get('hat_fit', 'open')), []).append(obj)
        for pieces in cuts.values():
            fitted = [obj for obj in selected if obj.get('ear_fit') and obj.get('fit_persona') == persona
                      and obj.get('shop_slot') == 'hair' and (obj.get('shop_id'), obj.get('hat_fit', 'open'))
                      == (pieces[0].get('shop_id'), pieces[0].get('hat_fit', 'open'))]
            if fitted:
                # Cuts cleared per ear shape need no filler, except where the
                # cut itself stops at the elf ear: the human variant gets an
                # underlayer on that window only.
                human = [obj for obj in fitted if obj['ear_fit'] == 'human' and obj.data.materials
                         and 'hair' in obj.data.materials[0].name.lower()]
                if pieces[0].get('shop_id') in UNDERLAYER_HAIR and human:
                    cut_id = pieces[0].get('shop_id')
                    host = max(human, key=lambda obj: len(obj.data.polygons))
                    shell = ear_zone_shell(bm, ear_ids, tree, [], attachments, elf_tree)
                    top = max((obj.matrix_world @ v.co).z for obj in pieces for v in obj.data.vertices)
                    bmesh.ops.delete(shell, geom=[f for f in shell.faces if any(v.co.z > top - .0005 for v in f.verts)], context='FACES')
                    cut_pieces = [obj for obj in selected if obj.get('fit_persona') == persona
                                  and obj.get('shop_slot') == 'hair' and obj.get('ear_fit') != 'elf'
                                  and (obj.get('shop_id'), obj.get('hat_fit', 'open'))
                                  == (pieces[0].get('shop_id'), pieces[0].get('hat_fit', 'open'))
                                  and obj.data.materials and 'hair' in obj.data.materials[0].name.lower()]
                    clones = (clone_locks_down(cut_pieces, shell, tree, human_ear_weight(skin))
                              if cut_id in CLONED_HAIR else bmesh.new())
                    bmesh.ops.delete(clones, geom=[f for f in clones.faces if any(v.co.z > top - .0005 for v in f.verts)], context='FACES')
                    host['ear_zone_fill_faces'] = append_geometry(host, shell, UNDERLAYER_SHADE.get(cut_id, 1.0)) + append_geometry(host, clones)
                    host['ear_zone_cloned_faces'] = len(clones.faces)
                    shell.free(); clones.free()
                continue
            carriers = [obj for obj in pieces if obj.data.materials and 'hair' in obj.data.materials[0].name.lower()]
            if not carriers:
                continue
            host = max(carriers, key=lambda obj: len(obj.data.polygons))
            shell = ear_zone_shell(bm, ear_ids, tree, [PRE_HAIR[obj.name] for obj in pieces], attachments, elf_tree)
            # A cut trimmed under a hat keeps its trim: no shell above its top.
            top = max((obj.matrix_world @ v.co).z for obj in pieces for v in obj.data.vertices)
            bmesh.ops.delete(shell, geom=[f for f in shell.faces if any(v.co.z > top - .0005 for v in f.verts)], context='FACES')
            bmesh.ops.delete(shell, geom=[v for v in shell.verts if not v.link_faces], context='VERTS')
            host['ear_zone_fill_faces'] = append_geometry(host, shell)
            shell.free()
        bm.free()
        bm = bmesh.new(); bm.from_mesh(skin.data)
        # Close the openings the delivered ears plugged: every ear sits on the skull.
        ids = set(original_ids)
        cap_openings(bm, ids)
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.index in ids], context='VERTS')
        bm.to_mesh(skin.data); bm.free(); skin.data.update()
        skin['ears'] = 'separate: persona human ears, accessory elf-ears'
    slot, item, persona = 'core', 'base', None
    for obj in created: obj.select_set(True)
    return created


HELD_SIDES = {'weapon': ('right', 'ready'), 'shield': ('left', 'shield')}


def held_item_object(name, pieces, matrix):
    """One mesh per item: every piece bevelled as authored, then joined."""
    finishes = []
    bm = bmesh.new()
    for piece in pieces:
        data = bpy.data.meshes.new(piece.name)
        data.from_pydata(piece.verts, [], piece.faces)
        data.update()
        scratch = bpy.data.objects.new(piece.name, data)
        bpy.context.scene.collection.objects.link(scratch)
        if piece.bevel:
            bevel = scratch.modifiers.new('bevel', 'BEVEL')
            bevel.width, bevel.segments, bevel.limit_method = piece.bevel, 2, 'ANGLE'
        evaluated = bpy.data.meshes.new_from_object(scratch.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        if piece.finish not in finishes:
            finishes.append(piece.finish)
        index = finishes.index(piece.finish)
        part = bmesh.new(); part.from_mesh(evaluated)
        bmesh.ops.triangulate(part, faces=[f for f in part.faces if len(f.verts) > 4])
        bmesh.ops.recalc_face_normals(part, faces=part.faces)
        for face in part.faces:
            face.material_index = index
            face.smooth = piece.smooth
        part.to_mesh(evaluated); part.free()
        bm.from_mesh(evaluated)
        bpy.data.objects.remove(scratch, do_unlink=True)
        bpy.data.meshes.remove(data); bpy.data.meshes.remove(evaluated)
    data = bpy.data.meshes.new(name)
    bm.transform(matrix); bm.to_mesh(data); bm.free()
    for finish in finishes:
        data.materials.append(FINISHES[finish])
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return tag(obj, name)


SOURCED_MESHES = {}


def sourced_board(item, matrix):
    """A supplied shield board (held_items.SOURCED), placed in world space."""
    spec = held_items.SOURCED[item]
    if item not in SOURCED_MESHES:
        selection = list(bpy.context.selected_objects)
        active = bpy.context.view_layer.objects.active
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(SOURCES / 'held' / spec['file']))
        imported = [obj for obj in bpy.data.objects if obj not in before]
        mesh = next(obj.data for obj in imported if obj.type == 'MESH')
        for obj in imported:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.ops.object.select_all(action='DESELECT')
        for obj in selection:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = active
        lo = Vector([min(v.co[i] for v in mesh.vertices) for i in range(3)])
        hi = Vector([max(v.co[i] for v in mesh.vertices) for i in range(3)])
        cx, cz = (lo.x + hi.x) / 2, (lo.z + hi.z) / 2
        if spec.get('anchor_center'):
            center_ys = [v.co.y for v in mesh.vertices if abs(v.co.x - cx) < .065 and abs(v.co.z - cz) < .16]
            ref_y = max(center_ys) if center_ys else hi.y
        else:
            ref_y = hi.y
        mesh.transform(Matrix.Translation((-cx, spec['board'] - ref_y, -cz + spec['lift'])))
        SOURCED_MESHES[item] = mesh
    data = SOURCED_MESHES[item].copy()
    place = matrix @ Matrix.Diagonal((-1, 1, 1, 1)) if spec.get('anchor_center') and matrix.determinant() < 0 else matrix
    data.transform(place)
    obj = bpy.data.objects.new(f'{item} board', data)
    bpy.context.scene.collection.objects.link(obj)
    return tag(obj, 'supplied board, crest as drawn')


def hold_items(selected):
    """Right-hand blades and left-arm shields, held by sculpted fists.

    Per character: the open hands are split off the finished skin (the cut
    follows its edges, so skin + open hands stay the delivered surface) and
    ship as `persona` parts (`part: hand`); a closed fist per side
    (`part: fist`) replaces the hand when that side holds an item. Every
    item then sits on its fist's grip frame (fist_model.grip_frame).
    """
    global slot, item, persona
    created = []
    for skin in [obj for obj in selected if obj.get('part') == 'skin' and obj.get('fit_persona')]:
        persona = skin['fit_persona']; gender = CHARACTERS[persona]
        for kind, (side, pose) in HELD_SIDES.items():
            frame = fist_model.hand_frame(CONTRACT, gender, side)
            world = skin.matrix_world
            profile = fist_model.forearm_tree([world @ v.co for v in skin.data.vertices],
                                              [list(p.vertices) for p in skin.data.polygons], frame)
            texel = fist_model.wrist_texel(skin, frame)
            slot, item = 'persona', persona
            hand, cap = fist_model.split_hand(skin, frame, texel)
            hand.name = f'{gender} • open {side} hand'
            hand['part'], hand['hand_side'], hand['hand_pose'] = 'hand', side, 'open'
            tag(hand, hand.name)
            created.append(hand)
            # The weapon arm bends at the elbow (arm_pose.POSES): one fist per
            # bend, riding the bent forearm; each item picks its bend.
            grips = {}
            for arm, degrees in (arm_pose.POSES.items() if kind == 'weapon' else [(None, 0)]):
                pose = arm or pose
                held_frame = arm_pose.bend_matrix(CONTRACT, gender, side, degrees) @ frame if arm else frame
                slot, item = 'persona', persona
                fist = fist_model.fist_mesh(f'{gender} • {side} fist' + (f' ({arm})' if arm else ''), profile, pose, held_frame)
                fist_model.dress_as_skin(fist, skin, texel)
                fist['part'], fist['hand_side'], fist['hand_pose'] = 'fist', side, kind
                if arm:
                    fist['arm_pose'], fist['arm_side'], fist['arm_flexion'] = arm, side, degrees
                fist['fist_model'] = 'sculpted closed fist (SDF, fist_model.py)'
                tag(fist, fist.name)
                created.append(fist)
                grips[arm] = held_frame @ fist_model.grip_frame(pose)
            slot = kind
            anchor_name = 'grip_' + side
            reference = anchor(anchor_name)
            makers = held_items.BLADES if kind == 'weapon' else held_items.SHIELDS
            for item in makers:
                if kind == 'weapon':
                    arm = held_items.arm_pose_of(item)
                    pieces, matrix = held_items.BLADES[item](), grips[arm] @ held_items.blade_to_grip(item)
                else:
                    pieces, matrix = held_items.shield_pieces(item), grips[None] @ held_items.SHIELD_TO_GRIP
                objs = [held_item_object(gender, pieces, matrix)]
                if item in getattr(held_items, 'SOURCED', {}):
                    objs.append(sourced_board(item, matrix))
                for obj in objs:
                    obj['part'] = kind
                    obj['attachment'] = anchor_name
                    obj['attachment_origin'] = reference['position']
                    obj['attachment_quaternion'] = reference['quaternion']
                    obj['attachment_axes'] = 'glTF: +Y up, +Z front, metres; anatomical left/right'
                    obj['held_by'] = f'{side} fist'
                    if kind == 'weapon':
                        obj['held_arm_pose'] = held_items.arm_pose_of(item)
                    created.append(obj)
                # What the item carries on the back (the bow's quiver): one
                # variant per seat, snug on a tunic or out over a cape.
                for fit in (held_items.BACK_FITS if item in getattr(held_items, 'BACK', {}) else ()):
                    obj = held_item_object(f'{gender} back ({fit})', held_items.BACK[item](fit), anchor_matrix('back'))
                    back = anchor('back')
                    obj['part'], obj['back_fit'] = 'back', fit
                    obj['attachment'] = 'back'
                    obj['attachment_origin'] = back['position']
                    obj['attachment_quaternion'] = back['quaternion']
                    obj['attachment_axes'] = 'glTF: +Y up, +Z front, metres; anatomical left/right'
                    obj['held_arm_pose'] = held_items.arm_pose_of(item)
                    created.append(obj)
        skin['hands'] = 'separate: persona open hands, fists when holding'
    slot, item, persona = 'core', 'base', None
    for obj in created:
        obj.select_set(True)
    return created


def bend_weapon_arms(selected):
    """The right forearm of every character, skin and sleeves, ships hanging
    (`arm_pose: straight`) and once per bend of arm_pose.POSES (`ready` for
    blades and wands, `staff`), shown with the weapon that asks for it."""
    created = []
    for skin in [obj for obj in selected if obj.get('part') == 'skin' and obj.get('fit_persona')]:
        persona_id = skin['fit_persona']; gender = CHARACTERS[persona_id]
        world = skin.matrix_world
        points = [world @ v.co for v in skin.data.vertices]
        bend = arm_pose.ArmBend(CONTRACT, gender, points)
        bend.attach_skin(points, [tuple(e.vertices) for e in skin.data.edges])
        wearers = [obj for obj in selected if obj.type == 'MESH' and obj.get('fit_persona') == persona_id
                   and obj.get('shop_slot') in ('outfit', 'accessory') and obj.data.polygons]
        for obj in wearers:
            # Cut-outs the hanging arm used to hide.
            filled = arm_pose.fill_hidden_holes(obj, bend)
            if filled: obj['arm_shadow_filled'] = filled
        for obj in [skin] + wearers:
            pieces = arm_pose.split_arm(obj, bend, skin=obj is skin)
            if not pieces: continue
            if obj is not skin:
                # The flank where the sleeve was welded to it.
                filled = arm_pose.fill_hidden_holes(obj, bend)
                if filled: obj['arm_shadow_filled'] = obj.get('arm_shadow_filled', 0) + filled
            for piece in pieces:
                piece.name = f"{obj.name} • {piece['arm_pose']} right forearm"
                objects.append(piece); created.append(piece)
        tuck_trousers(selected, persona_id, bend)
    for obj in created:
        obj.select_set(True)
    return created


def tuck_trousers(selected, persona_id, bend, gap=.0025):
    """Pull the trousers inside every long garment where the hanging arm hid
    them poking through: a bent arm would reveal it."""
    trousers = [obj for obj in selected if obj.get('fit_persona') == persona_id and 'Pant_' in obj.name]
    garments = [obj for obj in selected if obj.get('fit_persona') == persona_id and obj.get('shop_slot') == 'outfit'
                and obj.data.polygons and not obj.get('arm_pose')]
    skin = next(obj for obj in selected if obj.get('fit_persona') == persona_id and obj.get('part') == 'skin')
    skin_tree = BVHTree.FromObject(skin, bpy.context.evaluated_depsgraph_get())
    trees = [BVHTree.FromObject(obj, bpy.context.evaluated_depsgraph_get()) for obj in garments]
    for pants in trousers:
        world = pants.matrix_world; inverse = world.inverted()
        moved = 0
        for vertex in pants.data.vertices:
            p = world @ vertex.co
            t, d = bend.coordinates(np.array([p[:]]))
            if not (arm_pose.HIDDEN_SPAN[0] < t[0] < arm_pose.HIDDEN_SPAN[1] and d[0] < arm_pose.HIDDEN_REACH):
                continue
            need = 0.0
            for tree in trees:
                hit = tree.find_nearest(p, .03)
                if hit[0] is None: continue
                outside = (p - hit[0]).dot(hit[1])
                need = max(need, outside + gap)
            if need <= 0: continue
            inward = -(world.to_3x3() @ vertex.normal).normalized()
            under = skin_tree.find_nearest(p, .05)
            room = (under[3] - .001) if under[0] is not None else need
            step = max(0.0, min(need, room))
            if step > 0:
                vertex.co = inverse @ (p + inward * step); moved += 1
        if moved: pants['arm_shadow_tucked'] = moved


def export():
    # The haircuts as fitted, before the elf-ear clearance tucks locks away:
    # their cover decides where hair_fill grows hair back around the human ear.
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in objects:
        if obj.type == 'MESH' and obj.get('shop_slot') == 'hair' and obj.data.polygons:
            PRE_HAIR[obj.name] = hair_tree(obj, depsgraph)
    bpy.ops.object.select_all(action='DESELECT')
    for obj in objects:
        if obj.type == 'MESH' and not obj.data.polygons:
            continue
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.object.convert(target='MESH')
    if STYLIZED:
        # Mila's surface is rebuilt before wardrobe fitting, so shirts, belts
        # and armour all follow the same base. No second additive chest pass.
        # Both personas wear the shared cuts, so the ear clearance, the fitted
        # occiput and the temple locks are applied per character against that
        # character's own skin.
        skins = {obj.get('fit_persona'): obj for obj in bpy.context.selected_objects
                 if obj.get('part') == 'skin' and obj.get('fit_persona')}
        hair_variants = {}
        # Each supplied cut is cleared twice: around the elf ear and around
        # the human ear, from the same fitted locks. `split_ear_variants`
        # then keeps the locks near the ear once per ear shape (`ear_fit`).
        twins = []
        for obj in list(bpy.context.selected_objects):
            persona_id = obj.get('fit_persona')
            gender = CHARACTERS.get(persona_id)
            if not gender: continue
            if obj.get('shop_slot') == 'hair':
                skin = skins.get(persona_id)
                if 'filled posterior hair' in obj.name and skin:
                    fit_posterior_hair(obj, skin)
                pieces = [obj]
                if obj.get('shop_id') not in CONFORMED_HAIR:
                    # The occiput filler was ray-fitted over the elf ear and
                    # wraps its shape: it stays tucked for both ears.
                    if skin and 'filled posterior hair' not in obj.name:
                        twin = human_ear_twin(obj, skin)
                        objects.append(twin); twin.select_set(True)
                        if obj.get('shop_id') in DRAPED_HAIR:
                            drape_human_ear(twin, skin, DRAPE_DEPTH[obj.get('shop_id')])
                        else:
                            clear_human_ear(twin, skin)
                        twins.append((obj, twin)); pieces.append(twin)
                    clear_ear_space(obj)
                # The occiput filler lives inside the skull on purpose; every
                # other variant is measured against this character's skin and
                # lifted out of it, so Noa and Mila each get an exact hairline.
                for piece in pieces:
                    if skin and 'filled posterior hair' not in piece.name:
                        piece['conformed_vertices'] = conform_hair_to_head(piece, skin)
                if obj.get('shop_id') == 'long' and 'supplied hairstyle' in obj.name:
                    hair_variants[(persona_id, obj.get('hat_fit', 'open'))] = obj
            elif gender == 'boy':
                apply_body_shape(obj, gender, 'stylized')
        # Human-ear locks over the ear: only with the human ear variant.
        for obj in list(bpy.context.selected_objects):
            paths = EAR_LOCK_PATHS.get(obj.get('shop_id'))
            if (paths and obj.get('shop_slot') == 'hair' and obj.get('ear_fit') == 'human'
                    and skins.get(obj.get('fit_persona')) and obj.data.materials
                    and 'hair' in obj.data.materials[0].name.lower()
                    and obj == max((o for o in bpy.context.selected_objects if o.get('ear_fit') == 'human'
                                    and o.get('shop_id') == obj.get('shop_id') and o.get('fit_persona') == obj.get('fit_persona')
                                    and o.get('hat_fit', 'open') == obj.get('hat_fit', 'open')),
                                   key=lambda o: len(o.data.polygons))):
                skin = skins[obj['fit_persona']]
                for lock in swept_temple_locks(obj, clear=lambda o: drape_human_ear(o, skin, 1.0),
                                               paths=paths, label='lock over the ear'):
                    lock['ear_fit'] = 'human'
                    objects.append(lock); lock.select_set(True)
        # The swept temple locks were drawn around the elf ear; left uncleared
        # they stand out as a fin, so both ear shapes wear them tucked.
        for reference in hair_variants.values():
            for obj in swept_temple_locks(reference):
                objects.append(obj); obj.select_set(True)
        for elf, human in twins:
            piece = split_ear_variants(elf, human)
            if piece:
                objects.append(piece); piece.select_set(True)
            else:
                objects.remove(human); bpy.data.objects.remove(human, do_unlink=True)
            if not elf.data.polygons:
                objects.remove(elf); bpy.data.objects.remove(elf, do_unlink=True)
    else:
        refine_seat_silhouette(bpy.context.selected_objects)
        # Validated athletic silhouettes: the first pass softens the rear, the
        # second shapes the shoulders, chest, waist, hips and arms. Both use the
        # shared field in refit_body_shapes.py and protect everything above
        # 1.455 m, so the approved face and hair normals are copied verbatim.
        for obj in bpy.context.selected_objects:
            gender = CHARACTERS.get(obj.get('fit_persona'))
            if not gender: continue
            apply_body_shape(obj, gender, 'v1')
            apply_body_shape(obj, gender, 'v2')
        # The two sculpted short cuts get the same per-character skin
        # conformance as the live stylized base, so the production reference
        # and its thumbnails agree. They are authored clear of the ear.
        skins = {obj.get('fit_persona'): obj for obj in bpy.context.selected_objects
                 if obj.get('part') == 'skin' and obj.get('fit_persona')}
        for obj in bpy.context.selected_objects:
            persona_id = obj.get('fit_persona')
            if obj.get('shop_slot') != 'hair' or obj.get('shop_id') not in CONFORMED_HAIR:
                continue
            # `covered` is bisected flush with the hat plane below; conforming it
            # would push the clipped crown back through that plane.
            if obj.get('hat_fit') == 'covered':
                continue
            if skins.get(persona_id):
                obj['conformed_vertices'] = conform_hair_to_head(obj, skins[persona_id])
    # The long cuts lie over the clothes: once per back-fit group (hair_drape.py).
    draped, emptied = hair_drape.drape_over_clothes(
        [obj for obj in bpy.context.selected_objects if obj.type == 'MESH'], bpy.context.evaluated_depsgraph_get(),
        hair_drape.snug_backs((ROOT / 'src' / 'items-3d-model.mjs').read_text()), keep_faces)
    for obj in draped:
        objects.append(obj); obj.select_set(True)
    for obj in emptied:
        objects.remove(obj); bpy.data.objects.remove(obj, do_unlink=True)
    # Last geometry step: every haircut is already fitted around the elf ears.
    split_ears(list(bpy.context.selected_objects))
    # Held items come last: they sit on the finished forearm and hand frames.
    hold_items(list(bpy.context.selected_objects))
    bend_weapon_arms(list(bpy.context.selected_objects))
    # Export-time passes, once every piece is fitted, split and posed.
    triangle_budget.fit(objects)
    catalogue_hygiene.before_export(objects)
    bpy.ops.export_scene.gltf(filepath=str(OUT / 'catalogue.glb'), export_format='GLB', use_selection=True,
                              export_apply=True, export_yup=True, export_animations=False, export_extras=True)
    catalogue_hygiene.after_export(OUT / 'catalogue.glb')
    # Counted on the written GLB, so `parts` is exactly what ships.
    manifest = catalogue_hygiene.exported_parts(OUT / 'catalogue.glb')
    report = {'appearanceRevision': APPEARANCE_REVISION, 'sourceRevision': CONTRACT['revision'], 'sourcePose': CONTRACT['pose'],
              'sourceSha256': {f'{gender}-medium.glb': hashlib.sha256((BODIES/f'{gender}-medium.glb').read_bytes()).hexdigest() for gender in CHARACTERS.values()},
              'anchorManifestSha256': hashlib.sha256((BODIES/'manifest.json').read_bytes()).hexdigest(),
              'coordinates': 'metres; Blender Z up, front -Y; glTF Y up, front +Z',
              'parts': manifest, 'staticPose': True, 'headFit': HEAD_FIT, 'headFits': HEAD_FITS}
    (OUT / 'manifest.json').write_text(json.dumps(report, indent=2) + '\n')
    # Saved workspace opens on one coherent loadout, all alternatives in Outliner.
    defaults = {'core': 'base', 'persona': 'male', 'outfit': 'vocab-ranger', 'hair': 'short', 'accessory': 'explorer-cap', 'weapon': 'no-weapon', 'shield': 'no-shield', 'shoes': 'classic-shoes'}
    for obj in bpy.context.scene.objects:
        visible = defaults.get(obj.get('shop_slot')) == obj.get('shop_id') and obj.get('hat_fit', 'open') == 'open' and obj.get('fit_persona','male') == 'male' and obj.get('part') != 'fist' and obj.get('arm_pose') in (None, 'straight')
        obj.hide_render = not visible
        obj.hide_set(not visible)
    scene = bpy.context.scene
    scene.world = bpy.data.worlds.new('Daylight studio')
    scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value = .65
    for name, pos, power in [('Key', (-3, -4, 5), 450), ('Fill', (3, -2, 3), 250), ('Rim', (0, 3, 4), 380)]:
        bpy.ops.object.light_add(type='AREA', location=pos)
        lamp = bpy.context.object; lamp.name = name; lamp.data.energy = power; lamp.data.shape = 'DISK'; lamp.data.size = 4
        lamp.rotation_euler = (Vector((0, 0, 1)) - lamp.location).to_track_quat('-Z', 'Y').to_euler()
    bpy.ops.object.camera_add(location=(1.2, -5.7, 2.2))
    camera = bpy.context.object; camera.rotation_euler = (Vector((0, 0, 1.025)) - camera.location).to_track_quat('-Z', 'Y').to_euler()
    camera.data.type = 'ORTHO'; camera.data.ortho_scale = 2.40; scene.camera = camera
    scene.render.engine = 'CYCLES'; scene.cycles.samples = 24; scene.cycles.use_denoising = True
    scene.render.resolution_x = 900; scene.render.resolution_y = 1000; scene.render.resolution_percentage = 100
    scene.render.film_transparent = True; scene.render.image_settings.file_format = 'PNG'
    scene.view_settings.view_transform = 'AgX'
    bpy.ops.file.pack_all(); bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / 'catalogue.blend'), compress=True)
    scene.render.filepath = str(OUT / 'preview.png')
    if not os.environ.get('SKIP_CATALOGUE_RENDER'): bpy.ops.render.render(write_still=True)
    print('CATALOGUE_READY', json.dumps(manifest))


bases = prepare()
make_surface_textures()
GOLD = material('Brushed old gold', '#B49962', .38, .72)
STEEL = material('Satin steel', '#93A3AC', .34, .68)
LEATHER = material('Oiled chestnut leather', '#65503C', .84)
SAGE = material('Ranger green wool', '#38634D', .93)
PURPLE = material('Mage plum wool', '#604571', .9)
CHARCOAL = material('Charcoal felt', '#262C33', .86)
RED = material('Burgundy silk', '#943F48', .62)
IVORY = material('Warm ivory', '#DDD6BE', .84)
ENAMEL = material('Blue enamel', '#365B80', .38, .18)
GLASS = material('Dark blue lenses', '#172C35', .14, .3)
GEM = material('Turquoise crystal', '#6FBDC4', .21, .18, .18)
CAPE_BROWN = material('Ranger brown wool', '#6E4B30', .93)
LEATHER_DARK = material('Dark bridle leather', '#3F2F23', .80)
CORD = material('Waxed linen cord', '#C9B58C', .85)
MAGE_CAPE = material('Mage indigo wool', '#2F2742', .90)
BLACK_CLOTH = material('Black mage cloth', '#1D191D', .88)
RUBY = material('Ember ruby', '#C23A2E', .20, .10, .55)
EMBER = material('Ember rune glow', '#FF7A3D', .40, 0, 2.2)
WARRIOR_CAPE = material('Warrior oxblood wool', '#55261F', .90)
KNIGHT_CAPE = material('Knight royal blue wool', '#213C66', .88)
BARD_SASH = material('Bard cream silk sash', '#E7CF9A', .60)
CARTO_DARK = material('Cartographer deep teal wool', '#1D4144', .90)
HEALER_TEAL = material('Healer teal wool', '#2C7470', .88)
HEALER_IVORY = material('Healer ivory linen', '#EFE9DA', .90)
HEAL_GLOW = material('Healing draught glow', '#7FE6C8', .30, 0, 1.4)
GLASS_CLEAR = material('Clear potion glass', '#CFE3E6', .08, 0)
ALCH_APRON = material('Alchemist charcoal leather', '#2B2522', .72)
ALCH_SCORCH = material('Alchemist scorched cloth', '#3A2414', .95)
ALCH_MANTLE = material('Alchemist soot wool', '#27221F', .90)
ALCH_GREEN = material('Alchemical green glow', '#62F08C', .30, 0, 2.0)
ALCH_VIOLET = material('Alchemical violet glow', '#B67BFF', .30, 0, 1.8)
HK_CAPE = material('Horse keeper ivory wool', '#E8E0CB', .88)
HK_ENAMEL = material('Horse keeper burgundy enamel', '#7A1F33', .36, .15)
ROYAL_STEEL = material('Royal blued steel', '#343E4C', .26, .85)
KING_ENAMEL = material('Royal scarlet enamel', '#8E1B26', .28, .12)
SOCCER_BLUE = material('Soccer kit royal blue', '#1D52B3', .84)
SOCCER_NAVY = material('Soccer kit deep navy', '#122D64', .82)
SOCCER_WHITE = material('Soccer kit athletic white', '#EFF2F6', .84)
SOCCER_GOLD = material('Soccer kit championship gold', '#E3B646', .38, .45)
EXTRA_OUTFIT_MATERIALS = outfits_extra.make_materials(material)
BELTS = {'black-mage': BLACK_CLOTH, 'alchemist': ALCH_APRON, 'horse-keeper': LEATHER_DARK,
         **{k: EXTRA_OUTFIT_MATERIALS[v] for k, v in outfits_extra.BELT_MATERIAL_KEYS.items()}}
HOSE = {'grammar-mage': material('Mage plum hose', '#30243A', .90),
        'cartographer': material('Cartographer riding hose', '#3B2E24', .86),
        'healer': material('Healer linen hose', '#BDB29B', .90),
        'alchemist': material('Alchemist soot hose', '#2A2420', .88),
        'horse-keeper': material('Horse keeper burgundy hose', '#2E1A22', .86),
        'black-mage': material('Black mage hose', '#1B171A', .88),
        'story-keeper': material('Warrior leather hose', '#4A3527', .78),
        'honor-knight': material('Knight navy hose', '#1F2A3B', .86),
        **outfits_extra.make_hose_materials(material)}
AMBER = material('Lantern warm light', '#E6B555', .38, .05, 1.1)
HAIR = material('Hair / selectable color', '#594432', .52)
HAIR_DARK = material('Hair / shadow strands', '#493829', .57)
# Held item finishes (tools/blender/held_items.py), in the same matte palette.
FINISHES = {'steel': STEEL, 'gold': GOLD, 'leather': LEATHER, 'red': RED, 'ivory': IVORY, 'enamel': ENAMEL,
            'gem': GEM, 'charcoal': CHARCOAL,
            'bright_steel': material('Polished steel', '#B9C6CC', .26, .75),
            'dark_steel': material('Dark blued steel', '#5E6B72', .40, .65),
            'iron': material('Forged iron', '#5F666B', .55, .55),
            'bronze': material('Warm bronze', '#A8743F', .42, .62),
            'dark_bronze': material('Dark bronze', '#6E4A2C', .50, .50),
            'dark_leather': material('Dark grip leather', '#3A2E26', .82),
            'wood': material('Oak wood', '#8A6440', .78),
            'burgundy': material('Burgundy grip leather', '#5E2630', .70),
            'gem_glow': material('Luminous crystal', '#7FD3D8', .20, .10, .6),
            'leaf': material('Fresh leaf', '#6E9A55', .62),
            'verdigris': material('Verdigris steel', '#4E7775', .38, .60),
            'emerald': material('Emerald', '#3FA886', .18, .10, .5),
            'dark_iron': material('Blackened wrought iron', '#353A40', .52, .62),
            'amber': material('Lantern warm amber glass', '#E2942A', .30, .04, .95),
            'amber_core': material('Lantern golden core glass', '#FFE17A', .20, 0, 1.85)}
HAIR_LIGHT = material('Hair / highlight strands', '#645039', .50)
HEADWEAR_MATERIALS = headwear.make_materials(material)
# The straw hat's sewn plait rows are texture maps written next to the others.
headwear.surface_textures(HEADWEAR_MATERIALS, OUT / 'textures')
FOOTWEAR_MATERIALS = {key: material(name, color, rough, metal, emit)
                      for key, (name, color, rough, metal, emit) in footwear.MATERIALS.items()}
# The royal sceptre shares the King's Crown gold and stones, the bow its
# string with the linen cord.
FINISHES.update(royal_gold=HEADWEAR_MATERIALS['gold'], ruby=HEADWEAR_MATERIALS['ruby'],
                sapphire=HEADWEAR_MATERIALS['sapphire'], pearl=HEADWEAR_MATERIALS['pearl'],
                cord=CORD)
surface_maps(HAIR, OUT/'textures/hair-normal.png', OUT/'textures/hair-roughness.png', .32)
HAIR.node_tree.nodes.get('Principled BSDF').inputs['Specular IOR Level'].default_value=.32


def shaded_hair_material():
    """Shop hair material whose colour is multiplied by the lock shade."""
    mat = HAIR.copy()
    mat.name = 'Hair / sculpted fibres'
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    shader = nodes.get('Principled BSDF')
    shade = nodes.new('ShaderNodeVertexColor')
    shade.layer_name = 'HairShade'
    mix = nodes.new('ShaderNodeMix')
    mix.data_type, mix.blend_type = 'RGBA', 'MULTIPLY'
    mix.inputs['Factor'].default_value = 1.0
    mix.inputs[6].default_value = shader.inputs['Base Color'].default_value[:]
    links.new(shade.outputs['Color'], mix.inputs[7])
    links.new(mix.outputs[2], shader.inputs['Base Color'])
    return mat


def build_footwear(bases):
    """Build all interchangeable shoe pairs for both personas."""
    global slot, item, persona
    only = None
    if 'SHOE_ITEMS' in os.environ:
        only = {name.strip() for name in os.environ['SHOE_ITEMS'].split(',') if name.strip()}
    for persona in CHARACTERS:
        base = bases[persona]
        legs = LegFit(base['trousers'], base['skin'])
        skin = base['skin']
        skin_texel = body_skin_texel(skin)

        def emit(obj, item_id, part_name, mat_key):
            global slot, item
            slot, item = 'shoes', item_id
            if mat_key == 'skin':
                dress_as_body_skin(obj, skin, skin_texel)
                tag(obj, f'{item_id} • {part_name}')
            else:
                tag(obj, f'{item_id} • {part_name}', FOOTWEAR_MATERIALS[mat_key])

        footwear.build(emit, legs, only=only)
    persona = None


HAIR_SHADED = shaded_hair_material()
for persona in CHARACTERS:
    garments(bases[persona])
persona = None
build_footwear(bases)
# Haircuts under sign-off: HAIR_ITEMS decides which families ship. The hair
# category stays in the game either way, with the shaved head always available.
if HAIR_ITEMS:
    hairstyles({})
hats()
fit_equipment()
export()
