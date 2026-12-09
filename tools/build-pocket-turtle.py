"""Build the Pocket Turtle (`pocket-turtle`) ground companion from
`tortoise-realistic-stylized-animal-character.zip` (Tripo FBX, 51k triangles, 4K PBR maps).

The supplied walking tortoise is kept as an animal, not a figurine: natural tan-and-umber
scutes, olive skin, scaly forelegs, lifted head and the plastron clear of the ground. The
script turns it toward the hero's front, decimates it for the web, bakes its colour, fine
relief and soft occlusion onto a clean low-poly UV layout, warms the palette a little for
the game lighting and adds glossy eyes with catchlights so it looks alive at a distance.

Run (standalone turtle update):
  flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
    --python-exit-code 1 --python "$PWD/tools/build-pocket-turtle.py" -- \
    /home/motmot3000/Téléchargements/tortoise-realistic-stylized-animal-character.zip

`tools/build-pets-sculpted.py` calls `build_pocket_turtle()` when it rebuilds all the
sculpted pets. Pass `--preview-dir /path/to/dir --preview-only` to render diagnostic views
without overwriting the shipped assets.
"""
import argparse
import hashlib
import json
import math
import sys
import tempfile
import zipfile
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'assets' / 'pets'
PREVIEWS = ROOT / 'assets' / 'items-3d' / 'previews'
CATALOGUE = OUT / 'catalogue.glb'
MANIFEST = OUT / 'manifest.json'
REVISION = 'pets-v17'

DEFAULT_ARCHIVE = Path('/home/motmot3000/Téléchargements/tortoise-realistic-stylized-animal-character.zip')
TEX_SIZE = 512
NORMAL_TEX_SIZE = 256
TARGET_TRIS = 6400
TARGET_LENGTH = 0.47     # metres, tail to nose along the walking direction
YAW_DEG = -14.0          # head turned slightly toward the hero and the camera
POS_XY = (0.445, -0.03)  # beside the hero's left boot
CAGE = 0.004
RAY = 0.012


def bounds(objects):
    pts = [o.matrix_world @ v.co for o in objects for v in o.data.vertices]
    return (
        Vector([min(p[i] for p in pts) for i in range(3)]),
        Vector([max(p[i] for p in pts) for i in range(3)]),
    )


def extract_archive(archive: Path, dest: Path):
    with zipfile.ZipFile(archive) as zf:
        for entry in zf.infolist():
            if not (dest / entry.filename).resolve().is_relative_to(dest.resolve()):
                raise ValueError(f'Unsafe archive path: {entry.filename}')
        zf.extractall(dest)


def tri_count(obj):
    return sum(len(p.vertices) - 2 for p in obj.data.polygons)


def linear_to_srgb(x):
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1.0 / 2.4) - 0.055)


def arr_to_packed_image(name, arr, colorspace='sRGB'):
    h, w = arr.shape[:2]
    im = bpy.data.images.new(name, width=w, height=h, alpha=False)
    im.colorspace_settings.name = colorspace
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[..., :3] = np.clip(arr[..., :3], 0.0, 1.0)
    im.pixels.foreach_set(rgba.ravel())
    im.update()
    im.pack()
    return im


def simple_mat(name, hex_color, rough=0.5, metal=0.0, emission=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    h = hex_color.lstrip('#')
    rgb = tuple((int(h[i:i + 2], 16) / 255.0) ** 2.2 for i in (0, 2, 4))
    bsdf.inputs['Base Color'].default_value = (*rgb, 1.0)
    bsdf.inputs['Roughness'].default_value = rough
    bsdf.inputs['Metallic'].default_value = metal
    if emission > 0.0:
        bsdf.inputs['Emission Color'].default_value = (*rgb, 1.0)
        bsdf.inputs['Emission Strength'].default_value = emission
    return mat


# ------------------------------------------------------------------ Source import

def import_source(archive: Path, temp_dir: Path):
    """Import the Tripo FBX as one welded mesh in source units (nose toward +X, Z up)."""
    dest = temp_dir / 'tortoise-source'
    extract_archive(archive, dest)
    fbx = next(dest.rglob('*.fbx'))
    base_path = next(dest.rglob('*basecolor*'))
    normal_path = next(dest.rglob('*normal*'))

    scene = bpy.context.scene
    before = set(scene.objects)
    bpy.ops.import_scene.fbx(filepath=str(fbx))
    new = list(set(scene.objects) - before)
    meshes = [o for o in new if o.type == 'MESH']
    assert meshes, 'No mesh in the tortoise FBX'
    for o in meshes:
        m = o.matrix_world.copy()
        o.parent = None
        o.data.transform(m)
        o.matrix_world = Matrix.Identity(4)
    for o in new:
        if o not in meshes:
            bpy.data.objects.remove(o, do_unlink=True)
    if len(meshes) > 1:
        bpy.ops.object.select_all(action='DESELECT')
        for o in meshes:
            o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.object.join()
    obj = meshes[0]
    obj.name = 'turtle_high'
    obj.data.name = 'turtle_high'

    # Drop floating specks so the bake and the ground contact only see the animal.
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    seen, islands = set(), []
    for f in bm.faces:
        if f.index in seen:
            continue
        stack, comp = [f], []
        seen.add(f.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index)
                        stack.append(nf)
        islands.append(comp)
    islands.sort(key=len, reverse=True)
    specks = [f for comp in islands[1:] if len(comp) < 0.004 * len(bm.faces) for f in comp]
    if specks:
        bmesh.ops.delete(bm, geom=specks, context='FACES')
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    for p in obj.data.polygons:
        p.use_smooth = True
    print(f'TURTLE_SOURCE islands={len(islands)} removed_faces={len(specks)} tris={tri_count(obj)}')
    return obj, base_path, normal_path


def detect_eyes(high, base_path: Path):
    """Find both painted eyes on the source head (dark almonds above the beak line)."""
    im = bpy.data.images.load(str(base_path))
    im.scale(1024, 1024)
    tex = np.array(im.pixels[:], dtype=np.float32).reshape(1024, 1024, 4)[..., :3]
    bpy.data.images.remove(im)
    lum_tex = tex @ np.array([0.299, 0.587, 0.114], dtype=np.float32)

    me = high.data
    uv = me.uv_layers.active.data
    n = len(me.vertices)
    lum = np.zeros(n, dtype=np.float32)
    cnt = np.zeros(n, dtype=np.float32)
    for loop in me.loops:
        u, v = uv[loop.index].uv
        px = min(1023, max(0, int(u * 1024)))
        py = min(1023, max(0, int(v * 1024)))
        lum[loop.vertex_index] += lum_tex[py, px]
        cnt[loop.vertex_index] += 1.0
    lum /= np.maximum(cnt, 1.0)
    co = np.array([v.co[:] for v in me.vertices], dtype=np.float32)
    nrm = np.array([v.normal[:] for v in me.vertices], dtype=np.float32)

    lo, hi = co.min(0), co.max(0)
    head = (co[:, 0] > hi[0] - 0.14 * (hi[0] - lo[0])) & (co[:, 2] > lo[2] + 0.45 * (hi[2] - lo[2]))
    head_mid_y = float(np.median(co[head, 1]))
    eyes = []
    for side in (-1.0, 1.0):
        sel = head & (np.sign(co[:, 1] - head_mid_y) == side) & (lum < 0.16) & (nrm[:, 1] * side > 0.25)
        pts = co[sel]
        assert len(pts) >= 6, f'Eye not found on side {side} ({len(pts)} dark vertices)'
        c = pts.mean(0)
        nm = nrm[sel].mean(0)
        nm /= np.linalg.norm(nm)
        print(f'TURTLE_EYE side={side:+.0f} dark_vertices={len(pts)} centre={np.round(c, 4)} normal={np.round(nm, 3)}')
        eyes.append({'center': Vector(c), 'normal': Vector(nm)})
    return eyes


def orient_matrix(high):
    """Nose from +X to the hero's front (-Y), scaled to the companion length, feet on z=0."""
    lo, hi = bounds([high])
    scale = TARGET_LENGTH / (hi.x - lo.x)
    centre = Vector(((lo.x + hi.x) * 0.5, (lo.y + hi.y) * 0.5, lo.z))
    return (
        Matrix.Rotation(math.radians(-90.0 + YAW_DEG), 4, 'Z')
        @ Matrix.Scale(scale, 4)
        @ Matrix.Translation(-centre)
    )


# ------------------------------------------------------------------ Low poly and bakes

def build_low(high, src_from_world):
    """Decimate a copy for the web; the face, neck and claws keep more triangles."""
    low = high.copy()
    low.data = high.data.copy()
    low.name = 'turtle_low'
    low.data.name = 'turtle_low'
    bpy.context.scene.collection.objects.link(low)
    protect = low.vertex_groups.new(name='detail_protect')
    for v in low.data.vertices:
        p = src_from_world @ v.co  # source frame: nose +X, ground at the lowest Z
        head = min(1.0, max(0.0, (p.x - 0.30) / 0.08)) * min(1.0, max(0.0, (p.z + 0.12) / 0.06))
        claws = min(1.0, max(0.0, (-0.205 - p.z) / 0.03)) * 0.7
        w = max(head, claws)
        if w > 0.0:
            protect.add([v.index], w, 'REPLACE')
    bpy.ops.object.select_all(action='DESELECT')
    low.select_set(True)
    bpy.context.view_layer.objects.active = low
    dec = low.modifiers.new('Budget', 'DECIMATE')
    dec.decimate_type = 'COLLAPSE'
    dec.ratio = TARGET_TRIS / max(1, tri_count(high))
    dec.vertex_group = protect.name
    dec.invert_vertex_group = True
    dec.vertex_group_factor = 0.5
    dec.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier=dec.name)
    low.vertex_groups.clear()

    bm = bmesh.new()
    bm.from_mesh(low.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.00015)
    bmesh.ops.dissolve_degenerate(bm, dist=0.0001, edges=bm.edges)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(low.data)
    bm.free()
    low.data.validate(verbose=False)
    for p in low.data.polygons:
        p.use_smooth = True
    for layer in list(low.data.uv_layers):
        low.data.uv_layers.remove(layer)
    low.data.uv_layers.new(name='UVMap')

    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.006, area_weight=0.0,
                             correct_aspect=True, scale_to_bounds=False)
    try:
        bpy.ops.uv.pack_islands(rotate=True, margin=0.006, shape_method='CONCAVE')
    except TypeError:
        bpy.ops.uv.pack_islands(rotate=True, margin=0.006)
    bpy.ops.object.mode_set(mode='OBJECT')
    print(f'TURTLE_LOW verts={len(low.data.vertices)} tris={tri_count(low)}')
    return low


def _bake_target_mat(name, image):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = image
    nt.nodes.active = tex
    return mat


def _emission_mat(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    emit = nt.nodes.new('ShaderNodeEmission')
    nt.links.new(emit.outputs['Emission'], out.inputs['Surface'])
    return mat, nt, emit


def _bake(high, low, high_mat, image, bake_type, samples, **extra):
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = samples
    scene.cycles.use_denoising = False
    high.data.materials.clear()
    high.data.materials.append(high_mat)
    low.data.materials.clear()
    low.data.materials.append(_bake_target_mat(f'BakeTarget {image.name}', image))
    bpy.ops.object.select_all(action='DESELECT')
    high.select_set(True)
    low.select_set(True)
    bpy.context.view_layer.objects.active = low
    bpy.ops.object.bake(type=bake_type, use_selected_to_active=True, cage_extrusion=CAGE,
                        max_ray_distance=RAY, margin=6, margin_type='EXTEND', **extra)


def bake_maps(high, low, base_path: Path, normal_path: Path):
    """Bake colour, occlusion and tangent normals from the 51k source onto the low poly.
    Every other object is hidden meanwhile so neighbouring pets cast no stray occlusion."""
    hidden = [o for o in bpy.context.scene.objects if o not in (high, low) and not o.hide_render]
    for o in hidden:
        o.hide_render = True
    try:
        base_img = bpy.data.images.load(str(base_path))
        normal_img = bpy.data.images.load(str(normal_path))
        normal_img.colorspace_settings.name = 'Non-Color'

        # 1. Colour (linear radiance of the source albedo).
        col_mat, nt, emit = _emission_mat('TurtleSourceColour')
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = base_img
        nt.links.new(tex.outputs['Color'], emit.inputs['Color'])
        col = bpy.data.images.new('turtle_colour_bake', TEX_SIZE, TEX_SIZE, alpha=True, float_buffer=True)
        col.colorspace_settings.name = 'Non-Color'
        _bake(high, low, col_mat, col, 'EMIT', samples=6)
        colour = np.array(col.pixels[:], dtype=np.float32).reshape(TEX_SIZE, TEX_SIZE, 4)[..., :3]

        # 2. Occlusion: fine crevices (R) and broad body shadow (G).
        ao_mat, nt, emit = _emission_mat('TurtleSourceOcclusion')
        comb = nt.nodes.new('ShaderNodeCombineColor')
        for socket, dist in (('Red', 0.010), ('Green', 0.045)):
            ao = nt.nodes.new('ShaderNodeAmbientOcclusion')
            ao.samples = 16
            ao.inputs['Distance'].default_value = dist
            nt.links.new(ao.outputs['AO'], comb.inputs[socket])
        nt.links.new(comb.outputs['Color'], emit.inputs['Color'])
        occ = bpy.data.images.new('turtle_occlusion_bake', TEX_SIZE, TEX_SIZE, alpha=True, float_buffer=True)
        occ.colorspace_settings.name = 'Non-Color'
        _bake(high, low, ao_mat, occ, 'EMIT', samples=12)
        occlusion = np.array(occ.pixels[:], dtype=np.float32).reshape(TEX_SIZE, TEX_SIZE, 4)

        # 3. Tangent-space normals of the source surface, its own 2K relief map included.
        nrm_mat = bpy.data.materials.new('TurtleSourceRelief')
        nrm_mat.use_nodes = True
        nt = nrm_mat.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        tn = nt.nodes.new('ShaderNodeTexImage')
        tn.image = normal_img
        nmap = nt.nodes.new('ShaderNodeNormalMap')
        nt.links.new(tn.outputs['Color'], nmap.inputs['Color'])
        nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
        tan = bpy.data.images.new('Pet / pocket-turtle / relief normal', NORMAL_TEX_SIZE, NORMAL_TEX_SIZE, alpha=False)
        tan.colorspace_settings.name = 'Non-Color'
        _bake(high, low, nrm_mat, tan, 'NORMAL', samples=1, normal_space='TANGENT')
        tan.pack()
    finally:
        for o in hidden:
            o.hide_render = False
    return colour, occlusion, tan


def grade_albedo(colour, occlusion):
    """Keep the natural tortoise palette; add depth for the unshadowed web viewer and a
    little warmth and saturation so it does not read grey beside the painted heroes."""
    fine = np.clip(occlusion[..., 0], 0.0, 1.0)
    broad = np.clip(occlusion[..., 1], 0.0, 1.0)
    lin = colour * ((0.80 + 0.20 * broad) * (0.90 + 0.10 * fine))[..., None]
    lum = lin @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    lin = lum[..., None] + (lin - lum[..., None]) * 1.14
    lin *= np.array([1.04, 1.0, 0.94], dtype=np.float32)
    srgb = linear_to_srgb(lin)
    srgb = np.clip((srgb - 0.5) * 1.05 + 0.5 + 0.01, 0.0, 1.0)
    return arr_to_packed_image('Pet / pocket-turtle / natural shell and skin', srgb, 'sRGB')


def make_material(albedo_img, normal_img):
    mat = bpy.data.materials.new('Pet / pocket-turtle / natural shell and skin')
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Roughness'].default_value = 0.66
    bsdf.inputs['Metallic'].default_value = 0.0
    ta = nt.nodes.new('ShaderNodeTexImage')
    ta.image = albedo_img
    nt.links.new(ta.outputs['Color'], bsdf.inputs['Base Color'])
    tn = nt.nodes.new('ShaderNodeTexImage')
    tn.image = normal_img
    nmap = nt.nodes.new('ShaderNodeNormalMap')
    nmap.inputs['Strength'].default_value = 0.9
    nt.links.new(tn.outputs['Color'], nmap.inputs['Color'])
    nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
    return mat


# ------------------------------------------------------------------ Eyes

def build_eyes(eyes, xf):
    """Glossy dark eyeballs over the painted eyes, a soft catchlight on each."""
    mat_eye = simple_mat('Pet / pocket-turtle / glossy eye', '#1B130D', rough=0.10)
    mat_glint = simple_mat('Pet / pocket-turtle / eye catchlight', '#FFFFFF', rough=0.05, emission=0.6)
    rot = xf.to_3x3().normalized()
    bm = bmesh.new()

    def ellipsoid(centre, u, v, w, ru, rv, rw, mat_idx, seg_u=18, seg_v=10, keep_front=-0.25):
        ret = bmesh.ops.create_uvsphere(bm, u_segments=seg_u, v_segments=seg_v, radius=1.0)
        back = []
        for vert in ret['verts']:
            p = vert.co.copy()
            if p.z < keep_front:
                back.append(vert)
            vert.co = centre + u * (p.x * ru) + v * (p.y * rv) + w * (p.z * rw)
            for f in vert.link_faces:
                f.material_index = mat_idx
                f.smooth = True
        if back:
            bmesh.ops.delete(bm, geom=back, context='VERTS')

    # Same size and mirrored frame on both sides: the painted almonds are only a few
    # source vertices wide, too few to trust their individual extents.
    nose = (rot @ Vector((1.0, 0.0, -0.18))).normalized()
    for eye in eyes:
        c = xf @ eye['center']
        w = (rot @ eye['normal']).normalized()
        u = (nose - w * nose.dot(w)).normalized()
        v = w.cross(u).normalized()
        if v.z < 0.0:
            v = -v
        ru, rv = 0.0082, 0.0054
        rw = rv * 0.85
        centre = c - w * (rw * 0.45)
        ellipsoid(centre, u, v, w, ru, rv, rw, 0)
        glint = centre + w * (rw * 0.93) + v * (rv * 0.36) + u * (ru * 0.18)
        ellipsoid(glint, u, v, w, rv * 0.24, rv * 0.22, rv * 0.08, 1, seg_u=10, seg_v=6, keep_front=-2.0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new('turtle_eyes')
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat_eye)
    me.materials.append(mat_glint)
    ob = bpy.data.objects.new('turtle_eyes', me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


# ------------------------------------------------------------------ Assembly

def build_pocket_turtle(archive: Path, temp_dir: Path):
    """Full builder returning ([body, eyes], manifest_info)."""
    high, base_path, normal_path = import_source(archive, temp_dir)
    eyes = detect_eyes(high, base_path)
    xf = orient_matrix(high)
    high.data.transform(xf)
    high.data.update()

    low = build_low(high, xf.inverted())
    colour, occlusion, tan_img = bake_maps(high, low, base_path, normal_path)
    albedo_img = grade_albedo(colour, occlusion)
    bpy.data.objects.remove(high, do_unlink=True)

    mat = make_material(albedo_img, tan_img)
    low.data.materials.clear()
    low.data.materials.append(mat)
    for p in low.data.polygons:
        p.material_index = 0
        p.use_smooth = True
    eye_obj = build_eyes(eyes, xf)
    parts = [low, eye_obj]

    lo, hi = bounds(parts)
    move = Matrix.Translation((POS_XY[0] - (lo.x + hi.x) * 0.5, POS_XY[1] - (lo.y + hi.y) * 0.5, -lo.z))
    for idx, o in enumerate(parts):
        o.data.transform(move)
        o.matrix_world = Matrix.Identity(4)
        o.name = f'Pet / pocket-turtle / {idx:02d}'
        o.data.name = o.name
        o['shop_slot'] = 'pet'
        o['shop_id'] = 'pocket-turtle'
        o['mount'] = 'ground'
        o['source_archive'] = archive.name
    bpy.context.view_layer.update()
    lo, hi = bounds(parts)
    tris = sum(tri_count(o) for o in parts)
    assert tris < 22000, f'Too many triangles: {tris}'
    assert 0.24 < lo.x and hi.x < 0.64, f'Turtle X out of bounds: {lo.x:.4f}..{hi.x:.4f}'
    assert -0.001 < lo.z and hi.z < 0.71, f'Turtle Z out of bounds: {lo.z:.4f}..{hi.z:.4f}'
    assert -0.75 < lo.y and hi.y < 0.75, f'Turtle Y out of bounds: {lo.y:.4f}..{hi.y:.4f}'
    info = {
        'sourceArchive': archive.name,
        'sourceSha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
        'triangles': tris,
        'meshes': len(parts),
        'heightMeters': round(hi.z - lo.z, 3),
        'mount': 'ground',
        'bounds': [list(lo), list(hi)],
        'validation': 'PASS',
        'adaptation': 'Supplied walking tortoise kept as a living animal: natural tan-and-umber scutes, '
                      'olive scaly skin, head raised and plastron clear of the ground; baked colour, relief '
                      'and soft occlusion, slightly warmer palette, glossy eyes with catchlights; static pose.',
    }
    print(f'BUILT pocket-turtle: {len(parts)} meshes, {tris} tris, lo={[round(c, 4) for c in lo]}, hi={[round(c, 4) for c in hi]}')
    return parts, info


# ------------------------------------------------------------------ Rendering

def _studio(scene, transparent):
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.use_denoising = True
    scene.render.film_transparent = transparent
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
    world = bpy.data.worlds.new('TurtleWorld')
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get('Background')
    bg.inputs[0].default_value = (0.68, 0.72, 0.78, 1.0) if transparent else (0.18, 0.21, 0.27, 1.0)
    bg.inputs[1].default_value = 0.58
    lights = []
    for pos, energy in [((1.4, -3.2, 3.6), 240), ((-2.8, -1.6, 2.0), 120), ((1.0, 3.0, 2.8), 160)]:
        ld = bpy.data.lights.new('TurtleLight', 'AREA')
        ld.energy = energy
        ld.size = 2.6
        lo_obj = bpy.data.objects.new('TurtleLight', ld)
        scene.collection.objects.link(lo_obj)
        lo_obj.location = pos
        lo_obj.rotation_euler = (Vector((0.45, 0.0, 0.4)) - lo_obj.location).to_track_quat('-Z', 'Y').to_euler()
        lights.append(lo_obj)
    cam_d = bpy.data.cameras.new('TurtleCam')
    cam_d.type = 'ORTHO'
    cam = bpy.data.objects.new('TurtleCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam, cam_d


def render_diagnostics(turtle_objs, preview_dir: Path, include_hero=True):
    preview_dir.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    cam, cam_d = _studio(scene, transparent=False)
    scene.cycles.samples = 32
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'
    scene.render.resolution_x = scene.render.resolution_y = 640
    lo, hi = bounds(turtle_objs)
    c = (lo + hi) * 0.5
    span = max(hi - lo)

    def snap(fname, target, direction, scale):
        cam_d.ortho_scale = scale
        cam.location = Vector(target) + Vector(direction).normalized() * 3.0
        cam.rotation_euler = (Vector(target) - cam.location).to_track_quat('-Z', 'Y').to_euler()
        scene.render.filepath = str(preview_dir / fname)
        bpy.ops.render.render(write_still=True)

    snap('turtle_qtr.png', c, (0.85, -1.0, 0.55), span * 1.25)
    snap('turtle_front.png', c, (0.0, -1.0, 0.25), span * 1.2)
    snap('turtle_side.png', c, (1.0, -0.05, 0.15), span * 1.25)
    snap('turtle_low_side.png', c, (-1.0, -0.2, 0.02), span * 1.25)
    snap('turtle_rear.png', c, (-0.55, 1.0, 0.45), span * 1.25)
    eyes = [o for o in turtle_objs if o.name.endswith('/ 01')]
    if eyes:
        elo, ehi = bounds(eyes)
        ec = (elo + ehi) * 0.5
        snap('turtle_head_front.png', ec, (0.0, -1.0, 0.12), span * 0.42)
        snap('turtle_head_left.png', ec, (0.9, -0.7, 0.15), span * 0.42)
        snap('turtle_head_right.png', ec, (-0.9, -0.7, 0.15), span * 0.42)
    if not include_hero:
        return
    before = set(scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(ROOT / 'assets' / 'character-stylized' / 'catalogue.glb'))
    for persona, hair in (('male', 'short'), ('female', 'long')):
        for o in set(scene.objects) - before:
            if o.type == 'MESH':
                o.hide_render = not _hero_part_visible(o, persona, 'starter', hair)
        snap(f'turtle_with_{persona}.png', Vector((0.2, 0.0, 0.8)), Vector((0.0, -1.0, 0.12)), 1.9)
        snap(f'turtle_with_{persona}_low.png', Vector((0.3, -0.05, 0.28)), Vector((0.25, -1.0, 0.25)), 0.95)
    print(f'DIAGNOSTICS_SAVED to {preview_dir}')


def _hero_part_visible(o, persona, outfit, hair):
    slot, sid = o.get('shop_slot'), o.get('shop_id')
    if o.get('fit_persona') and o.get('fit_persona') != persona:
        return False
    if o.get('arm_pose') and o.get('arm_pose') != 'straight':
        return False
    if slot == 'persona':
        return sid == persona and o.get('part') != 'fist'
    if slot == 'core':
        return True
    if slot == 'outfit':
        return sid == outfit
    if slot == 'hair':
        return sid == hair and o.get('hat_fit') in (None, 'open') and o.get('ear_fit') in (None, 'human')
    if slot == 'shoes':
        return sid == 'classic-shoes'
    return False


def render_thumbnail(turtle_objs):
    scene = bpy.context.scene
    cam, cam_d = _studio(scene, transparent=True)
    scene.cycles.samples = 32
    scene.render.image_settings.file_format = 'WEBP'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.quality = 90
    scene.render.resolution_x = scene.render.resolution_y = 480
    lo, hi = bounds(turtle_objs)
    c = (lo + hi) * 0.5
    cam.location = c + Vector((1.85, -2.55, 1.15))
    cam.rotation_euler = (c - cam.location).to_track_quat('-Z', 'Y').to_euler()
    bpy.context.view_layer.update()
    inv = cam.matrix_world.inverted()
    pts = [inv @ (o.matrix_world @ v.co) for o in turtle_objs for v in o.data.vertices]
    cam_d.ortho_scale = max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in (0, 1)) * 1.18
    mid = Vector([(max(p[i] for p in pts) + min(p[i] for p in pts)) * 0.5 for i in (0, 1)] + [0.0])
    cam.location += cam.rotation_euler.to_matrix() @ mid
    out_path = PREVIEWS / 'items' / 'pocket-turtle.webp'
    scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)
    print(f'THUMBNAIL_SAVED {out_path}')


def parse_args():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument('archive', nargs='?', default=str(DEFAULT_ARCHIVE))
    p.add_argument('--preview-dir', default=None)
    p.add_argument('--preview-only', action='store_true')
    p.add_argument('--skip-hero', action='store_true')
    return p.parse_args(argv)


def main():
    args = parse_args()
    archive = Path(args.archive).resolve()
    assert archive.is_file(), f'Archive not found: {archive}'
    bpy.ops.wm.read_factory_settings(use_empty=True)
    with tempfile.TemporaryDirectory(prefix='odyssey-pocket-turtle-') as tmp:
        turtle_objs, turtle_info = build_pocket_turtle(archive, Path(tmp))
        if args.preview_dir:
            render_diagnostics(turtle_objs, Path(args.preview_dir), include_hero=not args.skip_hero)
        if args.preview_only:
            print('PREVIEW_ONLY_DONE')
            return

        # Ship a turtle-only update, keeping the other eight companions untouched.
        existing_manifest = json.loads(MANIFEST.read_text())
        before = set(bpy.context.scene.objects)
        bpy.ops.import_scene.gltf(filepath=str(CATALOGUE))
        kept = []
        for o in list(set(bpy.context.scene.objects) - before):
            if o.type != 'MESH' or o.get('shop_slot') != 'pet' or o.get('shop_id') == 'pocket-turtle':
                bpy.data.objects.remove(o, do_unlink=True)
                continue
            m = o.matrix_world.copy()
            o.parent = None
            o.data.transform(m)
            o.matrix_world = Matrix.Identity(4)
            kept.append(o)
        bpy.ops.object.select_all(action='DESELECT')
        for o in kept + turtle_objs:
            o.select_set(True)
        bpy.ops.export_scene.gltf(filepath=str(CATALOGUE), use_selection=True, use_active_scene=True, export_extras=True,
                                  export_animations=False, export_image_format='JPEG', export_jpeg_quality=75)
        for o in kept:
            o.hide_render = True
        render_thumbnail(turtle_objs)

        glb_bytes = CATALOGUE.read_bytes()
        assert len(glb_bytes) < 4.5 * 1024 * 1024, f'GLB size {len(glb_bytes)} exceeds 4.5 MiB!'
        items = dict(existing_manifest['items'])
        items['pocket-turtle'] = turtle_info
        MANIFEST.write_text(json.dumps({
            'revision': REVISION, 'units': 'meters', 'up': '+Y in glTF', 'forward': '+Z in glTF',
            'items': items, 'bytes': len(glb_bytes), 'sha256': hashlib.sha256(glb_bytes).hexdigest(),
        }, indent=2) + '\n')
        preview_manifest = json.loads((PREVIEWS / 'manifest.json').read_text())
        for entry in preview_manifest['items'].values():
            if entry.get('slot') == 'pet':
                entry['revision'] = REVISION
        preview_manifest['items']['pocket-turtle'] = {
            'slot': 'pet', 'file': 'items/pocket-turtle.webp', 'meshCount': len(turtle_objs),
            'containsBody': False, 'source': 'assets/pets/catalogue.glb', 'revision': REVISION,
        }
        (PREVIEWS / 'manifest.json').write_text(json.dumps(preview_manifest, indent=2) + '\n')
        print(f'POCKET_TURTLE_SHIPPED bytes={len(glb_bytes)} rev={REVISION}')


if __name__ == '__main__':
    main()
