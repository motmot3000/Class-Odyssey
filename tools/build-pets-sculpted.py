"""Build the 4 sculpted/adapted companions for Class Odyssey (`pets-v17`):
  - `snow-owl`      : from `owl-sculpt.zip` (branch removed, bigger on hero's left shoulder)
  - `forest-fox`    : from `fox-idle.zip` (painterly warm russet coat, soft hazel eyes,
                      bare neck, static standing pose)
  - `royal-pony`    : from `armored-horse.zip` (chanfron cut down to a gold-rimmed forehead
                      plate so the face shows, anatomically modelled eyes (lids, crease,
                      moist margins, caruncle, corpora nigra, lashes), steel and gold-engraved neck armor, royal crimson-and-gold
                      caparison, warm chestnut coat, brass fittings, sculpted flowing tail)
  - `pocket-turtle` : from `tortoise-realistic-stylized-animal-character.zip` via
                      `tools/build-pocket-turtle.py` (walking tortoise kept as an animal,
                      baked natural shell and skin, glossy eyes)

Preserves the other 5 companions (`fripouille`, `ranger-dog`, `starry-dragon`,
`meadow-rabbit`, `scarlet-parrot`) untouched in `assets/pets/catalogue.glb`,
renders crisp 480x480 WebP thumbnails, and updates manifests.

Run:
  flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
    --python-exit-code 1 --python "$PWD/tools/build-pets-sculpted.py" -- \
    /home/motmot3000/Téléchargements/owl-sculpt.zip \
    /home/motmot3000/Téléchargements/fox-idle.zip \
    /home/motmot3000/Téléchargements/armored-horse.zip \
    /home/motmot3000/Téléchargements/tortoise-realistic-stylized-animal-character.zip
"""
import argparse
import hashlib
import json
import math
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[1]

import importlib.util

def _load_owl_module():
    spec = importlib.util.spec_from_file_location('build_snow_owl', str(ROOT / 'tools' / 'build-snow-owl.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_turtle_module():
    spec = importlib.util.spec_from_file_location('build_pocket_turtle', str(ROOT / 'tools' / 'build-pocket-turtle.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


OUT = ROOT / 'assets' / 'pets'
PREVIEWS = ROOT / 'assets' / 'items-3d' / 'previews'
CATALOGUE = OUT / 'catalogue.glb'
MANIFEST = OUT / 'manifest.json'
REVISION = 'pets-v17'

DEFAULT_OWL = Path('/home/motmot3000/Téléchargements/owl-sculpt.zip')
DEFAULT_FOX = Path('/home/motmot3000/Téléchargements/fox-idle.zip')
DEFAULT_HORSE = Path('/home/motmot3000/Téléchargements/armored-horse.zip')
DEFAULT_TORTOISE = Path('/home/motmot3000/Téléchargements/tortoise-realistic-stylized-animal-character.zip')


# ------------------------------------------------------------------ Shared helpers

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


def simple_mat(name, hex_color, rough=0.80, metal=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    h = hex_color.lstrip('#')
    rgb = tuple((int(h[i:i + 2], 16) / 255.0) ** 2.2 for i in (0, 2, 4))
    bsdf.inputs['Base Color'].default_value = (*rgb, 1.0)
    bsdf.inputs['Roughness'].default_value = rough
    bsdf.inputs['Metallic'].default_value = metal
    return mat


def textured_mat(name, image, rough=0.82, metal=0.0, normal_img=None, normal_strength=0.65, orm_img=None):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Roughness'].default_value = rough
    bsdf.inputs['Metallic'].default_value = metal

    ti = nt.nodes.new('ShaderNodeTexImage')
    ti.image = image
    nt.links.new(ti.outputs['Color'], bsdf.inputs['Base Color'])

    if orm_img is not None:
        to = nt.nodes.new('ShaderNodeTexImage')
        to.image = orm_img
        sep = nt.nodes.new('ShaderNodeSeparateColor')
        nt.links.new(to.outputs['Color'], sep.inputs['Color'])
        nt.links.new(sep.outputs['Green'], bsdf.inputs['Roughness'])
        nt.links.new(sep.outputs['Blue'], bsdf.inputs['Metallic'])

    if normal_img is not None:
        tn = nt.nodes.new('ShaderNodeTexImage')
        tn.image = normal_img
        nm = nt.nodes.new('ShaderNodeNormalMap')
        nm.inputs['Strength'].default_value = normal_strength
        nt.links.new(tn.outputs['Color'], nm.inputs['Color'])
        nt.links.new(nm.outputs['Normal'], bsdf.inputs['Normal'])
    return mat


def load_image_arr(path: Path, size=1024, colorspace='sRGB'):
    im = bpy.data.images.load(str(path))
    im.colorspace_settings.name = colorspace
    if max(im.size) != size:
        im.scale(size, size)
    w, h = im.size
    arr = np.array(im.pixels[:], dtype=np.float32).reshape(h, w, 4)
    bpy.data.images.remove(im)
    return arr


def arr_to_packed_image(name, arr, colorspace='sRGB'):
    h, w, _ = arr.shape
    im = bpy.data.images.new(name, width=w, height=h, alpha=False)
    im.colorspace_settings.name = colorspace
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[..., :3] = np.clip(arr[..., :3], 0.0, 1.0)
    im.pixels.foreach_set(rgba.ravel())
    im.update()
    im.pack()
    return im


def box_blur_rgb(rgb, passes=1):
    """Fast 3x3 box blur for painterly fur softening without scipy."""
    out = rgb.copy()
    for _ in range(passes):
        p = np.pad(out, ((1, 1), (1, 1), (0, 0)), mode='edge')
        out = (
            p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:]
            + p[1:-1, :-2] + 2.0 * p[1:-1, 1:-1] + p[1:-1, 2:]
            + p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:]
        ) / 10.0
    return out


def loft_tube(name, stations, mat, n_ring=14, cap_start=True, cap_end=True):
    bm = bmesh.new()
    rings = []
    pts = [Vector(st[0]) for st in stations]
    for j, st in enumerate(stations):
        c = Vector(st[0])
        if len(st) == 3:
            rx, ry = st[1], st[2]
            tang = (pts[min(len(pts) - 1, j + 1)] - pts[max(0, j - 1)]).normalized()
            side = tang.cross(Vector((0, 0, 1)))
            if side.length < 0.08:
                side = Vector((1, 0, 0))
            side.normalize()
            up = side.cross(tang).normalized()
        else:
            side, up, rx, ry = Vector(st[1]).normalized(), Vector(st[2]).normalized(), st[3], st[4]
        ring = [
            bm.verts.new(c + side * (math.cos(i * math.tau / n_ring) * rx) + up * (math.sin(i * math.tau / n_ring) * ry))
            for i in range(n_ring)
        ]
        rings.append(ring)
    for j in range(len(rings) - 1):
        r0, r1 = rings[j], rings[j + 1]
        for i in range(n_ring):
            ni = (i + 1) % n_ring
            bm.faces.new((r0[i], r0[ni], r1[ni], r1[i]))
    if cap_start:
        c0 = bm.verts.new(pts[0])
        for i in range(n_ring):
            bm.faces.new((c0, rings[0][(i + 1) % n_ring], rings[0][i]))
    if cap_end:
        c1 = bm.verts.new(pts[-1])
        for i in range(n_ring):
            bm.faces.new((c1, rings[-1][i], rings[-1][(i + 1) % n_ring]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(mat)
    return ob


def make_mesh(name, verts, faces, mat):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(mat)
    return ob


# ------------------------------------------------------------------ 1. Forest Fox

def enhance_fox_albedo(embedded_image):
    """Stylize the fox's GLB-embedded diffuse map (exact UV orientation!) for Class Odyssey:
    richer warm russet coat, softer painterly fur feel, crisp snowy chest/tail tip,
    and luminous golden-amber eyes!
    """
    embedded_image.scale(768, 768)
    arr = np.array(embedded_image.pixels[:], dtype=np.float32).reshape(768, 768, 4)
    rgb = arr[..., :3]

    # Subtle painterly smoothing so photoreal stock hair grain harmonizes with Class Odyssey heroes!
    soft = box_blur_rgb(rgb, passes=2)
    rgb = 0.60 * soft + 0.40 * rgb

    # Warm & saturate the russet-orange fur regions (preserve crisp white fur and dark paws!).
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    sat = np.max(rgb, axis=-1) - np.min(rgb, axis=-1)
    is_fur = np.clip((rgb[..., 0] - rgb[..., 2] - 0.03) / 0.12, 0.0, 1.0) * np.clip((lum - 0.12) / 0.18, 0.0, 1.0)
    russet = np.stack([
        np.clip(rgb[..., 0] * 1.15 + 0.04, 0.0, 1.0),
        np.clip(rgb[..., 1] * 0.84 - 0.02, 0.0, 1.0),
        np.clip(rgb[..., 2] * 0.54 - 0.03, 0.0, 1.0),
    ], axis=-1)
    pale_boost = is_fur * (0.48 + 0.44 * np.clip((lum - 0.42) / 0.30, 0.0, 1.0))
    rgb = rgb * (1.0 - pale_boost[..., None]) + russet * pale_boost[..., None]

    # Crisp clean snowy-white chest/cheeks/tail-tip!
    is_white = np.clip((lum - 0.62) / 0.22, 0.0, 1.0) * np.clip((0.12 - sat) / 0.08, 0.0, 1.0)
    rgb = rgb * (1.0 - 0.30 * is_white[..., None]) + np.array([0.97, 0.95, 0.92], dtype=np.float32) * (0.30 * is_white[..., None])

    # Paint warm, gentle, soulful storybook fox eyes onto the exact UV eye iris circle!
    # Big round friendly dark pupil + rich warm chestnut-hazel iris (NO scary vertical slit or neon yellow!)
    # In GLB-embedded image pixels, row 0 = v=0 (bottom), eye island centered at (u=0.1104, v=0.1107).
    h, w, _ = rgb.shape
    vv, uu = np.mgrid[0:h, 0:w].astype(np.float32)
    uu = uu / w
    vv = vv / h
    du = uu - 0.1104
    dv = vv - 0.1107
    r = np.sqrt(du * du + dv * dv)
    iris_m = np.clip((0.054 - r) / 0.008, 0.0, 1.0)
    t = np.clip(r / 0.048, 0.0, 1.0)
    # Deep warm chestnut-hazel iris with soft honey lower glow
    c_in = np.array([0.52, 0.29, 0.10], dtype=np.float32)
    c_mid = np.array([0.30, 0.15, 0.05], dtype=np.float32)
    c_glow = np.array([0.78, 0.48, 0.17], dtype=np.float32)
    c_rim = np.array([0.11, 0.06, 0.03], dtype=np.float32)
    iris_col = c_in * (1.0 - t[..., None]) + c_mid * t[..., None]
    # Gentle warm sunlit honey crescent in lower half of iris
    low_glow = np.clip((-dv / 0.036 + 0.15), 0.0, 1.0) * np.clip((0.044 - r) / 0.012, 0.0, 1.0)
    iris_col = iris_col * (1.0 - low_glow[..., None] * 0.58) + c_glow * (low_glow[..., None] * 0.58)
    rim_m = np.clip((r - 0.039) / 0.012, 0.0, 1.0)
    iris_col = iris_col * (1.0 - rim_m[..., None]) + c_rim * rim_m[..., None]
    # Large, round, warm friendly pupil (replaces scary vertical cat-slit!)
    pr = np.sqrt((du / 0.029) ** 2 + (dv / 0.029) ** 2)
    pupil_m = np.clip((1.0 - pr) / 0.18, 0.0, 1.0)
    iris_col = iris_col * (1.0 - pupil_m[..., None]) + np.array([0.04, 0.03, 0.03], dtype=np.float32) * pupil_m[..., None]
    # Generous friendly upper-left white catchlight + soft lower-right secondary glint!
    gr1 = np.sqrt(((du + 0.014) / 0.0115) ** 2 + ((dv - 0.014) / 0.0115) ** 2)
    glint1 = np.clip((1.0 - gr1) / 0.24, 0.0, 1.0)
    gr2 = np.sqrt(((du - 0.013) / 0.0055) ** 2 + ((dv + 0.014) / 0.0055) ** 2)
    glint2 = np.clip((1.0 - gr2) / 0.28, 0.0, 1.0) * 0.65
    glint_m = np.clip(glint1 + glint2, 0.0, 1.0)
    iris_col = iris_col * (1.0 - glint_m[..., None]) + np.array([1.0, 0.99, 0.97], dtype=np.float32) * glint_m[..., None]
    rgb = rgb * (1.0 - iris_m[..., None]) + iris_col * iris_m[..., None]

    arr[..., :3] = np.clip(rgb, 0.0, 1.0)
    return arr_to_packed_image('Pet / fox / painted woodland coat', arr, colorspace='sRGB')


def fit_fox_woodland_scarf(fox_body):
    """Fit a sleek emerald-green ranger neckerchief + warm gold clasp directly onto the
    fox's real neck geometry via BVH raycasts (matching fripouille and ranger-dog!).
    """
    cloth = simple_mat('Pet / fox / emerald ranger scarf', '#1D5236', rough=0.82)
    gold = simple_mat('Pet / fox / gold scarf clasp', '#D8A83C', rough=0.30, metal=0.86)

    bvh = BVHTree.FromPolygons(
        [v.co for v in fox_body.data.vertices],
        [list(p.vertices) for p in fox_body.data.polygons],
    )
    # In scaled/centered coordinates (height=0.46m, grounded z=0, facing -Y):
    # Neck center lies around (0, -0.175, 0.275) sloping gently forward-up.
    lo, hi = bounds([fox_body])
    h = hi.z - lo.z
    scale = h / 0.394  # ~1.167

    center = Vector((0.0, -0.172 * scale, 0.255 * scale))
    # Axis points along neck from chest toward head
    axis = Vector((0.0, -0.68, 0.73)).normalized()
    u = Vector((1.0, 0.0, 0.0))
    v = axis.cross(u).normalized()

    count = 44
    verts = []
    for row in (-1, 1):
        origin = center + axis * (row * 0.015 * scale)
        for i in range(count):
            a = math.tau * i / count
            direction = u * math.cos(a) + v * math.sin(a)
            hit, _n, _, _ = bvh.ray_cast(origin, direction, 0.25 * scale)
            if hit is None:
                # Fallback radius if a ray grazes open chin
                hit = origin + direction * (0.052 * scale)
            verts.append(hit + direction * (0.005 * scale))
    faces = [(i, (i + 1) % count, (i + 1) % count + count, i + count) for i in range(count)]
    collar = make_mesh('fox / scarf collar', verts, faces, cloth)
    sol = collar.modifiers.new('Thickness', 'SOLIDIFY')
    sol.thickness = 0.004 * scale
    sol.offset = 0.5
    bpy.context.view_layer.objects.active = collar
    bpy.ops.object.modifier_apply(modifier=sol.name)

    # Short folded triangular bandana bib hugging the fox's white upper chest!
    def front_hit(x, z):
        hit, _n, _, _ = bvh.ray_cast(Vector((x, -1.5, z)), Vector((0, 1, 0)), 3.0)
        if hit is not None:
            return Vector((x, hit.y - 0.006 * scale, z))
        return Vector((x, -0.21 * scale, z))

    top_z = 0.232 * scale
    bot_z = 0.148 * scale
    half_w = 0.052 * scale
    rows, cols = 8, 12
    b_verts = []
    for r in range(rows + 1):
        t = r / rows
        for c in range(cols + 1):
            x = (c / cols * 2.0 - 1.0) * half_w * (1.0 - t * 0.94)
            p = front_hit(x, top_z + (bot_z - top_z) * t)
            p.y -= math.sin(c / cols * math.pi * 3.0) * 0.002 * scale
            b_verts.append(p)
    b_faces = []
    for r in range(rows):
        for c in range(cols):
            i = r * (cols + 1) + c
            b_faces.append((i, i + 1, i + cols + 2, i + cols + 1))
    bib = make_mesh('fox / woodland bandana', b_verts, b_faces, cloth)
    sol2 = bib.modifiers.new('Thickness', 'SOLIDIFY')
    sol2.thickness = 0.0035 * scale
    sol2.offset = 1.0
    bpy.context.view_layer.objects.active = bib
    bpy.ops.object.modifier_apply(modifier=sol2.name)

    # Small sculpted gold acorn/medallion clasp centered at the top knot of the bandana!
    clasp_pos = front_hit(0.0, top_z - 0.010 * scale) + Vector((0.0, -0.005 * scale, 0.0))
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=14, v_segments=10, radius=1.0)
    for vert in bm.verts:
        vert.co = Vector((vert.co.x * 0.010 * scale, vert.co.y * 0.005 * scale, vert.co.z * 0.012 * scale)) + clasp_pos
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me_c = bpy.data.meshes.new('fox / gold clasp')
    bm.to_mesh(me_c)
    bm.free()
    for p in me_c.polygons:
        p.use_smooth = True
    clasp = bpy.data.objects.new('fox / gold clasp', me_c)
    bpy.context.scene.collection.objects.link(clasp)
    clasp.data.materials.append(gold)

    # Merge collar + bandana into one clean scarf mesh
    bpy.ops.object.select_all(action='DESELECT')
    collar.select_set(True)
    bib.select_set(True)
    bpy.context.view_layer.objects.active = collar
    bpy.ops.object.join()
    return [collar, clasp]


def build_forest_fox(archive: Path, temp_dir: Path):
    """Build the adapted Forest Fox companion (`forest-fox`) from `fox-idle.zip`."""
    dest = temp_dir / 'fox'
    extract_archive(archive, dest)
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(dest / 'source' / 'fox idle.glb'))
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    imported = set(bpy.context.scene.objects) - before

    # Keep fox mesh (`Object_0`) and upper teeth if any; drop Armature, Empty, and widget `Icosphere`.
    raw_meshes = [o for o in imported if o.type == 'MESH' and o.name != 'Icosphere']
    body_objs = []
    deps = bpy.context.evaluated_depsgraph_get()
    for obj in raw_meshes:
        world = obj.matrix_world.copy()
        obj.data = bpy.data.meshes.new_from_object(obj.evaluated_get(deps))
        obj.modifiers.clear()
        obj.parent = None
        obj.matrix_world = Matrix.Identity(4)
        obj.data.transform(world)
        body_objs.append(obj)
    for obj in imported - set(body_objs):
        bpy.data.objects.remove(obj, do_unlink=True)

    # Join teeth into main fox body so it's a single clean mesh!
    bpy.ops.object.select_all(action='DESELECT')
    for o in body_objs:
        o.select_set(True)
    body = max(body_objs, key=lambda o: len(o.data.vertices))
    bpy.context.view_layer.objects.active = body
    if len(body_objs) > 1:
        bpy.ops.object.join()

    # Scale to 0.46 m tall, centered horizontally at origin, grounded strictly at z=0.0!
    lo, hi = bounds([body])
    height = 0.46
    factor = height / (hi.z - lo.z)
    center = (lo + hi) * 0.5
    body.data.transform(
        Matrix.Scale(factor, 4) @ Matrix.Translation(Vector((-center.x, -center.y, -lo.z)))
    )
    body.data.update()

    # Grab the GLB's own embedded diffuse image (exact UV alignment, unlike external flipped JPEG!).
    old_mat = body.data.materials[0]
    bsdf_old = next(n for n in old_mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    embedded_diff = bsdf_old.inputs['Base Color'].links[0].from_node.image
    albedo_img = enhance_fox_albedo(embedded_diff)
    coat_mat = textured_mat('Pet / fox / painted russet coat', albedo_img, rough=0.82, metal=0.0)
    body.data.materials.clear()
    body.data.materials.append(coat_mat)
    for p in body.data.polygons:
        p.material_index = 0
        p.use_smooth = True

    # Light UV-preserving decimation to keep the 9-pet catalogue crisp & lightweight!
    decimate_preserving_uv(body, 0.70)

    # Bare natural woodland fox (no scarf!)
    objs = [body]

    # Gently turn +10 deg so nose stays nicely clear of hero boots & fluffy tail sweeps behind!
    yaw = Matrix.Rotation(math.radians(8.0), 4, 'Z')
    for o in objs:
        o.data.transform(yaw)
    lo2, hi2 = bounds(objs)
    # Keep inner edge cleanly clear of hero boots (x >= 0.28) and outer edge < 0.62!
    place_x = 0.43 - (lo2.x + hi2.x) * 0.5
    place_y = 0.03 - (lo2.y + hi2.y) * 0.5
    place_z = -lo2.z
    xf = Matrix.Translation(Vector((place_x, place_y, place_z)))
    for idx, o in enumerate(objs):
        o.data.transform(xf)
        o.name = f'Pet / forest-fox / {idx:02d}'
        o.data.name = o.name
        o['shop_slot'] = 'pet'
        o['shop_id'] = 'forest-fox'
        o['source_archive'] = archive.name

    bpy.context.view_layer.update()
    lo_f, hi_f = bounds(objs)
    tris = sum(len(p.vertices) - 2 for o in objs for p in o.data.polygons)
    assert tris < 22000, f'Fox tris exceeded: {tris}'
    assert 0.24 < lo_f.x and hi_f.x < 0.64, f'Fox X out of bounds: {lo_f.x}..{hi_f.x}'
    assert abs(lo_f.z) < 0.001 and hi_f.z < 0.71, f'Fox Z out of bounds: {lo_f.z}..{hi_f.z}'
    assert -0.75 < lo_f.y and hi_f.y < 0.75, f'Fox Y out of bounds: {lo_f.y}..{hi_f.y}'
    print(f'BUILT forest-fox: {len(objs)} meshes, {tris} tris, lo={[round(c,3) for c in lo_f]}, hi={[round(c,3) for c in hi_f]}')
    return objs, {
        'sourceArchive': archive.name,
        'sourceSha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
        'triangles': tris,
        'meshes': len(objs),
        'heightMeters': round(hi_f.z - lo_f.z, 3),
        'bounds': [list(lo_f), list(hi_f)],
        'validation': 'PASS',
        'adaptation': 'Standing woodland fox with enriched warm russet painted coat, soft soulful dark-hazel eyes with warm catchlights, and fluffy white-tipped tail; bare natural neck (no scarf), static idle pose beside the hero.',
    }


# ------------------------------------------------------------------ 2. Armored Horse (`royal-pony`)

def import_dae_with_uvs(dae_path: Path):
    """Dependency-free COLLADA 1.4.1 importer preserving positions, UVs, and material names."""
    tree = ET.parse(dae_path)
    root = tree.getroot()
    ns = {'c': root.tag.split('}')[0].strip('{')} if '}' in root.tag else {}
    def q(tag): return f'c:{tag}' if ns else tag

    up_el = root.find(f'.//{q("up_axis")}', ns)
    up_axis = up_el.text.strip() if up_el is not None else 'Z_UP'

    geoms = {}
    for g in root.findall(f'.//{q("library_geometries")}/{q("geometry")}', ns):
        gid = g.attrib['id']
        mesh_el = g.find(q('mesh'), ns)
        if mesh_el is None:
            continue
        sources = {}
        for src in mesh_el.findall(q('source'), ns):
            fa = src.find(q('float_array'), ns)
            acc = src.find(f'.//{q("accessor")}', ns)
            if fa is not None and acc is not None:
                vals = [float(x) for x in fa.text.split()]
                stride = int(acc.attrib.get('stride', 3))
                sources[src.attrib['id']] = [tuple(vals[i:i + stride]) for i in range(0, len(vals), stride)]
        verts_el = mesh_el.find(q('vertices'), ns)
        pos_src, vert_uv_src = None, None
        if verts_el is not None:
            for inp in verts_el.findall(q('input'), ns):
                sem = inp.attrib.get('semantic')
                if sem == 'POSITION':
                    pos_src = inp.attrib['source'].lstrip('#')
                elif sem == 'TEXCOORD' and vert_uv_src is None:
                    vert_uv_src = inp.attrib['source'].lstrip('#')
        prims = []
        for tag in ('triangles', 'polylist'):
            for tri in mesh_el.findall(q(tag), ns):
                mat_sym = tri.attrib.get('material', '')
                inputs = []
                max_off = 0
                for inp in tri.findall(q('input'), ns):
                    off = int(inp.attrib['offset'])
                    max_off = max(max_off, off)
                    inputs.append((inp.attrib['semantic'], inp.attrib['source'].lstrip('#'), off))
                stride = max_off + 1
                p_vals = [int(x) for x in tri.find(q('p'), ns).text.split()]
                vcount = [int(x) for x in tri.find(q('vcount'), ns).text.split()] if tag == 'polylist' else None
                prims.append((mat_sym, inputs, stride, p_vals, vcount))
        geoms[gid] = (g.attrib.get('name', gid), sources, pos_src, vert_uv_src, prims)

    created = []
    axis_m = Matrix.Rotation(math.pi / 2, 4, 'X') if up_axis == 'Y_UP' else Matrix.Identity(4)

    def walk(node, parent_mat):
        local = Matrix.Identity(4)
        for ch in node:
            ctag = ch.tag.split('}')[-1]
            if ctag == 'matrix':
                vals = [float(x) for x in ch.text.split()]
                local = local @ Matrix((vals[0:4], vals[4:8], vals[8:12], vals[12:16]))
            elif ctag == 'translate':
                local = local @ Matrix.Translation([float(x) for x in ch.text.split()])
            elif ctag == 'scale':
                v = [float(x) for x in ch.text.split()]
                local = local @ Matrix.Diagonal((v[0], v[1], v[2], 1.0))
            elif ctag == 'rotate':
                v = [float(x) for x in ch.text.split()]
                local = local @ Matrix.Rotation(math.radians(v[3]), 4, Vector(v[:3]))
        world = parent_mat @ local
        for ig in node.findall(q('instance_geometry'), ns):
            gid = ig.attrib['url'].lstrip('#')
            if gid not in geoms:
                continue
            mat_bind = {im.attrib['symbol']: im.attrib['target'].lstrip('#')
                        for im in ig.findall(f'.//{q("instance_material")}', ns)}
            gname, sources, pos_src, vert_uv_src, prims = geoms[gid]
            xf = axis_m @ world
            verts = [xf @ Vector(p[:3]) for p in sources[pos_src]]
            vert_uvs = sources.get(vert_uv_src) if vert_uv_src else None
            faces, face_mats, uv_loops = [], [], []
            mat_list, mat_idx_map = [], {}
            for mat_sym, inputs, stride, p_vals, vcount in prims:
                mat_name = mat_bind.get(mat_sym, mat_sym) or 'Default'
                if mat_name not in mat_idx_map:
                    mat_idx_map[mat_name] = len(mat_list)
                    mat_list.append(mat_name)
                mi = mat_idx_map[mat_name]
                v_off = next(off for sem, _src, off in inputs if sem == 'VERTEX')
                uv_in = next(((src, off) for sem, src, off in inputs if sem == 'TEXCOORD'), None)
                uv_data = sources[uv_in[0]] if uv_in else None
                uv_off = uv_in[1] if uv_in else None
                counts = vcount if vcount is not None else [3] * (len(p_vals) // (stride * 3))
                cur = 0
                for c in counts:
                    fv, fu = [], []
                    for k in range(c):
                        base = (cur + k) * stride
                        vi = p_vals[base + v_off]
                        fv.append(vi)
                        if uv_data is not None:
                            u = uv_data[p_vals[base + uv_off]]
                            fu.append((u[0], u[1]))
                        elif vert_uvs is not None:
                            u = vert_uvs[vi]
                            fu.append((u[0], u[1]))
                    cur += c
                    if len(set(fv)) == len(fv):
                        faces.append(fv)
                        face_mats.append(mi)
                        uv_loops.append(fu)
            me = bpy.data.meshes.new(node.attrib.get('name', gname))
            me.from_pydata(verts, [], faces)
            for mname in mat_list:
                mat = bpy.data.materials.get(mname) or bpy.data.materials.new(mname)
                me.materials.append(mat)
            if any(uv_loops):
                uv_layer = me.uv_layers.new(name='UVMap')
                for poly, fu in zip(me.polygons, uv_loops):
                    if len(fu) == len(poly.loop_indices):
                        for li, uv in zip(poly.loop_indices, fu):
                            uv_layer.data[li].uv = uv
            for poly, mi in zip(me.polygons, face_mats):
                poly.material_index = mi
                poly.use_smooth = True
            me.update()
            ob = bpy.data.objects.new(node.attrib.get('name', gname), me)
            bpy.context.scene.collection.objects.link(ob)
            created.append(ob)
        for ch in node.findall(q('node'), ns):
            walk(ch, world)

    for vs in root.findall(f'.//{q("library_visual_scenes")}/{q("visual_scene")}', ns):
        for n in vs.findall(q('node'), ns):
            walk(n, Matrix.Identity(4))
    return created


def enhance_horse_body_blanket(tex_dir: Path):
    """Pimp `02___Default` (horse coat + royal crimson/gold saddle blanket):
    - Rich warm heroic chestnut coat with AO depth baked cleanly in
    - Vibrant Level-15 Sovereign ruby-crimson caparison with bright gleaming royal-gold embroidery!
    """
    alb = load_image_arr(tex_dir / '02___Default_albedo.jpeg', size=768, colorspace='sRGB')
    ao = load_image_arr(tex_dir / '02___Default_AO.jpeg', size=768, colorspace='Non-Color')[..., 0]
    rgb = alb[..., :3]

    # Detect crimson saddle blanket region (distinctly redder than chestnut brown: R/G > 1.85 & R > 0.25)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    is_red = np.clip(((r - g * 1.65) - 0.04) / 0.12, 0.0, 1.0) * np.clip((r - 0.18) / 0.15, 0.0, 1.0)
    # Detect delicate gold embroidery on the blanket (bright yellowish pixels near blanket right side u>0.72)
    h, w, _ = rgb.shape
    vv, uu = np.mgrid[0:h, 0:w].astype(np.float32) / w
    in_blanket_zone = np.clip((uu - 0.74) / 0.04, 0.0, 1.0) * np.clip((0.72 - vv) / 0.05, 0.0, 1.0) * np.clip((vv - 0.14) / 0.05, 0.0, 1.0)
    is_gold_trim = in_blanket_zone * np.clip((g - 0.18) / 0.18, 0.0, 1.0) * np.clip((r - 0.35) / 0.20, 0.0, 1.0)

    # Enrich chestnut coat (warmer golden-bay sheen, rich medieval hero warmth!)
    coat = np.stack([
        np.clip(r * 1.12 + 0.02, 0.0, 1.0),
        np.clip(g * 1.02, 0.0, 1.0),
        np.clip(b * 0.86, 0.0, 1.0),
    ], axis=-1)
    # Enrich crimson blanket into vibrant royal Level-15 Sovereign ruby-crimson!
    crimson = np.stack([
        np.clip(r * 1.42 + 0.08, 0.0, 1.0),
        np.clip(g * 0.85, 0.0, 1.0),
        np.clip(b * 0.92, 0.0, 1.0),
    ], axis=-1)
    # Brighten gold filigree trim so it gleams clearly against the royal crimson!
    gold = np.array([0.96, 0.78, 0.28], dtype=np.float32)

    out = coat * (1.0 - is_red[..., None]) + crimson * is_red[..., None]
    out = out * (1.0 - is_gold_trim[..., None]) + gold * is_gold_trim[..., None]
    # Gentle baked AO shading for crisp muscle & fold definition in Three.js!
    ao_factor = 0.76 + 0.24 * np.clip(ao, 0.0, 1.0)
    out = np.clip(out * ao_factor[..., None], 0.0, 1.0)

    alb[..., :3] = out
    return arr_to_packed_image('Pet / horse / coat and royal blanket', alb, colorspace='sRGB')


def enhance_horse_armor(tex_dir: Path):
    """Pimp `09___Default` (chanfron & articulated crinet armor):
    Transform dark gritty charcoal metal into gleaming heroic knightly silver-steel
    with warm gilded royal-gold Celtic knotwork engravings!
    """
    alb = load_image_arr(tex_dir / '09___Default_albedo.jpeg', size=768, colorspace='sRGB')
    ao = load_image_arr(tex_dir / '09___Default_AO.jpeg', size=768, colorspace='Non-Color')[..., 0]
    nrm = load_image_arr(tex_dir / '09___Default_normal.jpeg', size=384, colorspace='Non-Color')
    rgb = alb[..., :3]
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]

    # Notice in horse_alb_09.png: the Celtic knotwork & plate borders are warmer/tan (r > b + 0.015)!
    warmth = r - b
    is_gold = np.clip((warmth - 0.012) / 0.032, 0.0, 1.0)
    lum = 0.299 * r + 0.587 * g + 0.114 * b

    # Heroic knightly silver-steel (bright cool silver matching honor-knight armor!)
    steel_val = np.clip(0.56 + (lum - 0.34) * 1.15, 0.36, 0.88)
    steel = np.stack([steel_val * 0.94, steel_val * 0.97, np.clip(steel_val * 1.04, 0.0, 1.0)], axis=-1)
    # Radiant royal gold filigree!
    gold = np.stack([
        np.clip(0.88 + (lum - 0.35) * 0.4, 0.72, 1.0),
        np.clip(0.68 + (lum - 0.35) * 0.35, 0.52, 0.88),
        np.clip(0.24 + (lum - 0.35) * 0.2, 0.14, 0.38),
    ], axis=-1)

    out = steel * (1.0 - is_gold[..., None]) + gold * is_gold[..., None]
    ao_factor = 0.65 + 0.35 * np.clip(ao, 0.0, 1.0)
    alb[..., :3] = np.clip(out * ao_factor[..., None], 0.0, 1.0)

    alb_img = arr_to_packed_image('Pet / horse / gilded knight armor', alb, colorspace='sRGB')
    nrm_img = arr_to_packed_image('Pet / horse / armor normal', nrm, colorspace='Non-Color')
    return alb_img, nrm_img


def enhance_horse_harness(tex_dir: Path):
    """Pimp `07___Default` (bridle, reins, crupper straps, buckles & stirrups):
    Rich warm mahogany leather + burnished antique-gold metal buckles & stirrups!
    """
    alb = load_image_arr(tex_dir / '07___Default_albedo.jpeg', size=384, colorspace='sRGB')
    ao = load_image_arr(tex_dir / '07___Default_AO.jpeg', size=384, colorspace='Non-Color')[..., 0]
    met = load_image_arr(tex_dir / '07___Default_metallic.jpeg', size=384, colorspace='Non-Color')[..., 0]
    rgb = alb[..., :3]
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]

    # Metal hardware (stirrups, rings, buckles) has high metallic OR neutral cool grey (r - b < 0.03)
    is_metal = np.clip(np.maximum(met, np.clip((0.035 - (r - b)) / 0.03, 0.0, 1.0) * np.clip((r - 0.20) / 0.15, 0.0, 1.0)), 0.0, 1.0)
    leather = np.stack([
        np.clip(r * 1.18 + 0.03, 0.0, 1.0),
        np.clip(g * 0.92, 0.0, 1.0),
        np.clip(b * 0.72, 0.0, 1.0),
    ], axis=-1)
    brass = np.array([0.86, 0.66, 0.24], dtype=np.float32)

    out = leather * (1.0 - is_metal[..., None]) + brass * is_metal[..., None]
    ao_factor = 0.72 + 0.28 * np.clip(ao, 0.0, 1.0)
    alb[..., :3] = np.clip(out * ao_factor[..., None], 0.0, 1.0)

    # Compact ORM: G=Roughness (0.58 leather / 0.30 brass), B=Metallic (0.0 leather / 0.88 brass)
    orm = np.ones((384, 384, 4), dtype=np.float32)
    orm[..., 1] = 0.58 * (1.0 - is_metal) + 0.30 * is_metal
    orm[..., 2] = 0.88 * is_metal
    alb_img = arr_to_packed_image('Pet / horse / leather and brass harness', alb, colorspace='sRGB')
    orm_img = arr_to_packed_image('Pet / horse / harness orm', orm, colorspace='Non-Color')
    return alb_img, orm_img


def enhance_horse_saddle(tex_dir: Path):
    """Pimp `08___Default` (sculpted leather saddle seat) into rich warm mahogany stitched leather."""
    alb = load_image_arr(tex_dir / '08___Default_albedo.jpeg', size=384, colorspace='sRGB')
    ao = load_image_arr(tex_dir / '08___Default_AO.jpeg', size=384, colorspace='Non-Color')[..., 0]
    rgb = alb[..., :3]
    out = np.stack([
        np.clip(rgb[..., 0] * 1.38 + 0.05, 0.0, 1.0),
        np.clip(rgb[..., 1] * 1.06 + 0.01, 0.0, 1.0),
        np.clip(rgb[..., 2] * 0.78, 0.0, 1.0),
    ], axis=-1)
    ao_factor = 0.74 + 0.26 * np.clip(ao, 0.0, 1.0)
    alb[..., :3] = np.clip(out * ao_factor[..., None], 0.0, 1.0)
    return arr_to_packed_image('Pet / horse / mahogany saddle', alb, colorspace='sRGB')


def build_horse_tail():
    """Sculpt a silky-smooth flowing dark-espresso warhorse tail using explicit
    twist-free cross-section frames (ZERO kinks when vertical!).
    """
    hair_dark = simple_mat('Pet / horse / flowing mane and tail', '#332014', rough=0.76)
    parts = []

    def smooth_strand(name, pts_radii, n_ring=14):
        pts = [Vector(p) for p, _, _ in pts_radii]
        stations = []
        side = Vector((1.0, 0.0, 0.0))
        for j, (p, rx, ry) in enumerate(pts_radii):
            tang = (pts[min(len(pts) - 1, j + 1)] - pts[max(0, j - 1)]).normalized()
            # Keep `side` consistently along +X so the loft frame NEVER flips when tail goes vertical!
            up = side.cross(tang).normalized()
            stations.append((Vector(p), side, up, rx, ry))
        return loft_tube(name, stations, hair_dark, n_ring=n_ring)

    # Lush gracefully curving main horse tail dock -> sweeping tail skirt -> soft tapered tip!
    main_tail = [
        ((0.0, 0.89, 0.28), 0.036, 0.034),
        ((0.0, 0.99, 0.23), 0.052, 0.048),
        ((0.0, 1.05, 0.10), 0.066, 0.060),
        ((0.0, 1.07, -0.07), 0.074, 0.064),
        ((0.0, 1.07, -0.25), 0.068, 0.058),
        ((0.0, 1.05, -0.43), 0.050, 0.042),
        ((0.0, 1.03, -0.57), 0.026, 0.022),
        ((0.0, 1.01, -0.66), 0.005, 0.004),
    ]
    parts.append(smooth_strand('horse / tail main', main_tail, n_ring=14))

    for s in (-1, 1):
        strand = [
            ((s * 0.020, 0.93, 0.24), 0.025, 0.024),
            ((s * 0.044, 1.02, 0.12), 0.038, 0.036),
            ((s * 0.052, 1.06, -0.08), 0.044, 0.038),
            ((s * 0.044, 1.06, -0.28), 0.036, 0.030),
            ((s * 0.028, 1.04, -0.46), 0.020, 0.017),
            ((s * 0.012, 1.02, -0.59), 0.004, 0.004),
        ]
        parts.append(smooth_strand(f'horse / tail strand {s}', strand, n_ring=10))

    bpy.ops.object.select_all(action='DESELECT')
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    hair_obj = bpy.context.view_layer.objects.active
    hair_obj.name = 'horse_hair'
    return hair_obj


def decimate_preserving_uv(obj, ratio):
    if ratio >= 0.99:
        return
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    dec = obj.modifiers.new('HorseBudget', 'DECIMATE')
    dec.decimate_type = 'COLLAPSE'
    dec.ratio = ratio
    dec.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier=dec.name)
    for p in obj.data.polygons:
        p.use_smooth = True


# Source-model landmarks (COLLADA units, before the final 1.21 m scaling): the face runs
# from the chanfron's top edge between the ears down to the muzzle; the painted eye on the
# coat sits at x = ±0.077.
HORSE_FACE_AXIS = Vector((0.0, -0.532, -0.847))
HORSE_POLL = Vector((0.0, -0.766, 0.800))
HORSE_EYE_YZ = (-0.795, 0.648)


def _chain_edges(edges):
    """Order loose boundary edges into polylines (lists of vertex positions)."""
    links = {}
    for e in edges:
        a, b = e.verts
        links.setdefault(a, []).append(b)
        links.setdefault(b, []).append(a)
    chains, used = [], set()
    starts = [v for v, n in links.items() if len(n) == 1] + list(links)
    for start in starts:
        if start in used:
            continue
        chain, cur, prev = [start], start, None
        used.add(start)
        while True:
            nxt = [n for n in links[cur] if n is not prev and n not in used]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            used.add(cur)
            chain.append(cur)
        chains.append([v.co.copy() for v in chain])
    return chains


def _resample(points, step):
    out = [points[0]]
    acc = 0.0
    for a, b in zip(points, points[1:]):
        seg = (b - a).length
        while acc + seg >= step:
            t = (step - acc) / seg
            a = a.lerp(b, t)
            out.append(a)
            seg = (b - a).length
            acc = 0.0
        acc += seg
    if (out[-1] - points[-1]).length > step * 0.35:
        out.append(points[-1])
    return out


def _add_tube(bm, pts, radii, n_ring, mat_idx, cap=True):
    """Tube along a polyline with parallel-transported frames (no twist, no flips)."""
    if len(pts) < 2:
        return
    tangents = []
    for i in range(len(pts)):
        t = pts[min(len(pts) - 1, i + 1)] - pts[max(0, i - 1)]
        tangents.append(t.normalized() if t.length > 1e-9 else Vector((0.0, 0.0, 1.0)))
    ref = Vector((0.0, 0.0, 1.0)) if abs(tangents[0].z) < 0.9 else Vector((1.0, 0.0, 0.0))
    side = tangents[0].cross(ref).normalized()
    rings = []
    for i, (p, t) in enumerate(zip(pts, tangents)):
        side = (side - t * side.dot(t))
        side = side.normalized() if side.length > 1e-9 else t.orthogonal().normalized()
        up = t.cross(side).normalized()
        ring = [bm.verts.new(p + side * (math.cos(k * math.tau / n_ring) * radii[i])
                             + up * (math.sin(k * math.tau / n_ring) * radii[i])) for k in range(n_ring)]
        rings.append(ring)
    faces = []
    for r0, r1 in zip(rings, rings[1:]):
        for k in range(n_ring):
            faces.append(bm.faces.new((r0[k], r0[(k + 1) % n_ring], r1[(k + 1) % n_ring], r1[k])))
    if cap:
        for ring, p, flip in ((rings[0], pts[0], True), (rings[-1], pts[-1], False)):
            c = bm.verts.new(p)
            for k in range(n_ring):
                tri = (c, ring[(k + 1) % n_ring], ring[k]) if flip else (c, ring[k], ring[(k + 1) % n_ring])
                faces.append(bm.faces.new(tri))
    for f in faces:
        f.material_index = mat_idx
        f.smooth = True


def trim_chanfron_to_frontlet(armor_obj):
    """Cut the face-covering chanfron down to a shield-shaped forehead plate (a half-chanfron):
    the eyes, cheeks and muzzle show again, the gilded medallion stays on the forehead.
    Returns the cut lines so a gold rim can finish the new edges."""
    a = HORSE_FACE_AXIS.normalized()
    x = Vector((1.0, 0.0, 0.0))
    tip = HORSE_POLL + a * 0.245
    side_pt = HORSE_POLL + a * 0.19
    planes = [
        (tip, (a + x * 0.8).normalized()),
        (tip, (a - x * 0.8).normalized()),
        (side_pt + x * 0.052, (x + a * 0.0706).normalized()),
        (side_pt - x * 0.052, (-x + a * 0.0706).normalized()),
    ]

    def in_chanfron(v):
        return v.co.y < -0.69

    bm = bmesh.new()
    bm.from_mesh(armor_obj.data)
    for co, no in planes:
        faces = [f for f in bm.faces if all(in_chanfron(v) for v in f.verts)]
        geom = faces + list({e for f in faces for e in f.edges}) + list({v for f in faces for v in f.verts})
        bmesh.ops.bisect_plane(bm, geom=geom, dist=1e-6, plane_co=co, plane_no=no, clear_outer=True)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')

    def on_cut(v):
        return any(abs((v.co - co).dot(no)) < 2e-5 for co, no in planes)

    cut = [e for e in bm.edges if e.is_boundary and all(in_chanfron(v) and on_cut(v) for v in e.verts)]
    chains = [c for c in _chain_edges(cut) if len(c) >= 4]
    bm.to_mesh(armor_obj.data)
    bm.free()
    armor_obj.data.update()
    return chains


def build_frontlet_rim(chains):
    gold = simple_mat('Pet / horse / frontlet gold rim', '#D9A93C', rough=0.32, metal=0.85)
    bm = bmesh.new()
    for chain in chains:
        pts = _resample(chain, 0.009)
        _add_tube(bm, pts, [0.0038] * len(pts), 6, 0)
    me = bpy.data.meshes.new('horse_frontlet_rim')
    bm.to_mesh(me)
    bm.free()
    me.materials.append(gold)
    ob = bpy.data.objects.new('horse_frontlet_rim', me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


class SurfaceSampler:
    """Nearest point, smooth normal and texture coordinate on a triangulated mesh."""

    def __init__(self, obj):
        me = obj.data
        self.co = [v.co.copy() for v in me.vertices]
        self.nrm = [v.normal.copy() for v in me.vertices]
        self.polys = [list(p.vertices) for p in me.polygons]
        uv = me.uv_layers.active.data
        self.uvs = [[uv[li].uv.copy() for li in p.loop_indices] for p in me.polygons]
        self.bvh = BVHTree.FromPolygons(self.co, self.polys)

    def sample(self, q):
        loc, _n, idx, _d = self.bvh.find_nearest(q)
        pv, puv = self.polys[idx], self.uvs[idx]
        best = None
        for k in range(1, len(pv) - 1):
            a, b, c = self.co[pv[0]], self.co[pv[k]], self.co[pv[k + 1]]
            v0, v1, v2 = b - a, c - a, loc - a
            d00, d01, d11 = v0.dot(v0), v0.dot(v1), v1.dot(v1)
            d20, d21 = v2.dot(v0), v2.dot(v1)
            den = d00 * d11 - d01 * d01 or 1e-12
            wb = (d11 * d20 - d01 * d21) / den
            wc = (d00 * d21 - d01 * d20) / den
            wa = 1.0 - wb - wc
            err = max(0.0, -wa) + max(0.0, -wb) + max(0.0, -wc)
            if best is None or err < best[0]:
                best = (err, (0, k, k + 1), (wa, wb, wc))
        _, (i0, i1, i2), (wa, wb, wc) = best
        nrm = (self.nrm[pv[i0]] * wa + self.nrm[pv[i1]] * wb + self.nrm[pv[i2]] * wc).normalized()
        uv = puv[i0] * wa + puv[i1] * wb + puv[i2] * wc
        return loc, nrm, uv


def paint_horse_eye_texture(size, r_eye, su, k=1.0):
    """Horse eye painted for the globe's planar UVs (`k` scales the features with the opening):
    dark chocolate iris filling the opening, warmer collarette and lower glow, radial fibres,
    a reddish limbal edge darkening to near black, a horizontal rounded pupil crowned by the
    knobbly corpora nigra (small ones below too), a soft sky reflection, a window catchlight
    toward the upper rear and a faint warm rim light along the lower iris."""
    half = r_eye * su
    g = (np.arange(size, dtype=np.float32) + 0.5) / size * 2.0 - 1.0
    uu, vv = np.meshgrid(g * half / k, g * half / k)

    def hexrgb(h):
        h = h.lstrip('#')
        return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)

    def sstep(e0, e1, x):
        t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
        return t * t * (3.0 - 2.0 * t)

    def mix(a, b, t):
        t = np.asarray(t, dtype=np.float32)[..., None]
        return a * (1.0 - t) + b * t

    img = np.empty((size, size, 3), dtype=np.float32)
    img[:] = hexrgb('#3B2A21')
    cx, cy = 0.0006, -0.0003
    du, dv = uu - cx, vv - cy
    r = np.sqrt((du / 0.0216) ** 2 + (dv / 0.0202) ** 2)
    ang = np.arctan2(dv, du)

    iris = mix(hexrgb('#1C0F08'), hexrgb('#2C190E'), sstep(0.95, 0.68, r))
    iris = mix(iris, hexrgb('#4A2B16'), sstep(0.62, 0.42, r) * 0.6)
    iris = mix(iris, hexrgb('#45200F'), np.exp(-((r - 0.86) / 0.07) ** 2) * 0.30)
    iris = iris * (1.0 + 0.22 * sstep(0.1, -0.9, dv / 0.0202))[..., None]
    fibres = (0.5 * np.sin(ang * 41.0 + 2.1 * np.sin(ang * 9.0)) + 0.3 * np.sin(ang * 67.0 + 1.3)
              + 0.2 * np.sin(ang * 23.0 - 0.7))
    iris = iris * (1.0 + 0.10 * fibres * sstep(0.35, 0.55, r) * (1.0 - sstep(0.88, 0.98, r)))[..., None]
    for fa, fr in ((0.4, 0.75), (2.1, 0.68), (3.6, 0.80), (4.9, 0.72), (5.6, 0.85)):
        fx, fy = fr * 0.0216 * math.cos(fa), fr * 0.0202 * math.sin(fa)
        spot = 1.0 - sstep(0.0006, 0.0013, np.sqrt((du - fx) ** 2 + (dv - fy) ** 2))
        iris = iris * (1.0 - 0.3 * spot)[..., None]
    iris = mix(iris, hexrgb('#0D0705'), sstep(0.84, 1.0, r))
    img = mix(img, iris, 1.0 - sstep(0.985, 1.03, r))

    pu, pv = du - 0.0003, dv - 0.0010
    hx, hy, rc = 0.0082, 0.0030, 0.0026
    qx, qy = np.maximum(np.abs(pu) - (hx - rc), 0.0), np.maximum(np.abs(pv) - (hy - rc), 0.0)
    sdf = np.sqrt(qx ** 2 + qy ** 2) - rc
    img = mix(img, hexrgb('#040302'), 1.0 - sstep(-0.0002, 0.0004, sdf))
    lumps = [(-0.0050, 0.0010, 0.0016, 0.0011), (-0.0024, 0.0013, 0.0019, 0.0013), (0.0004, 0.0014, 0.0021, 0.0014),
             (0.0031, 0.0012, 0.0018, 0.0012), (0.0055, 0.0009, 0.0014, 0.0010),
             (-0.0020, -hy - 0.0009, 0.0011, 0.0007), (0.0025, -hy - 0.0008, 0.0010, 0.0007)]
    for lx, ly, lrx, lry in lumps:
        ly = hy + ly if ly > 0 else ly
        d = np.sqrt(((pu - lx) / lrx) ** 2 + ((pv - ly) / lry) ** 2)
        a = 1.0 - sstep(0.85, 1.0, d)
        shade = mix(hexrgb('#2B1A10'), hexrgb('#4D3221'), sstep(-0.2, 0.9, (pv - ly) / lry))
        img = mix(img, shade, a)

    bx, by = du + 0.0010, dv + 0.0160
    band_r = np.sqrt(bx ** 2 + by ** 2)
    band_ang = np.degrees(np.arctan2(by, bx))
    sky = (1.0 - sstep(0.0008, 0.0016, np.abs(band_r - 0.0236))) * sstep(70.0, 80.0, band_ang) * (1.0 - sstep(124.0, 134.0, band_ang))
    img = mix(img, hexrgb('#D5DEE8'), sky * 0.30)
    wx, wy = du + 0.0030, dv - 0.0064
    qx, qy = np.maximum(np.abs(wx) - 0.0012, 0.0), np.maximum(np.abs(wy) - 0.0006, 0.0)
    wsdf = np.sqrt(qx ** 2 + qy ** 2) - 0.0011
    img = mix(img, hexrgb('#FFFFFF'), (1.0 - sstep(0.0, 0.0010, wsdf)) * 0.18)
    img = mix(img, hexrgb('#FFFFFF'), (1.0 - sstep(-0.0002, 0.0002, wsdf)) * 0.95)
    img = mix(img, hexrgb('#FFFFFF'), (1.0 - sstep(0.0008, 0.0012, np.sqrt((du - 0.0060) ** 2 + (dv + 0.0050) ** 2))) * 0.5)
    rim = sstep(0.86, 0.90, r) * (1.0 - sstep(0.95, 0.99, r)) * sstep(-30.0, -60.0, np.degrees(ang)) * sstep(-150.0, -120.0, np.degrees(ang))
    img = mix(img, hexrgb('#C98A5A'), rim * 0.14)
    return arr_to_packed_image('Pet / horse / eye iris texture', img, colorspace='sRGB')


def clean_coat_around_eyes(body_obj, coat_img, frames, r_in=0.032, r_out=0.052):
    """Rework the coat texture around each eye: paint out the source model's eye blotch
    (harmonic fill from the surrounding coat), then add the dark, finely haired skin that
    rings a horse's eye, strongest at the lids and fading into the coat.
    `frames` holds (centre, u, v, w, half_width, upper_height, lower_height) per eye."""
    W, H = coat_img.size
    px = np.array(coat_img.pixels[:], dtype=np.float32).reshape(H, W, 4)
    me = body_obj.data
    uv = me.uv_layers.active.data
    weight = np.zeros((H, W), dtype=np.float32)
    pos_map = np.zeros((H, W, 3), dtype=np.float32)
    has_pos = np.zeros((H, W), dtype=bool)
    ring = []
    cs = [np.array(f[0][:], dtype=np.float32) for f in frames]
    for poly in me.polygons:
        vs = [np.array(me.vertices[i].co[:], dtype=np.float32) for i in poly.vertices]
        if min(np.linalg.norm(p - c) for p in vs for c in cs) > r_out + 0.03:
            continue
        uvs = [uv[li].uv for li in poly.loop_indices]
        for k in range(1, len(vs) - 1):
            tri = (0, k, k + 1)
            P = np.array([vs[i] for i in tri])
            U = np.array([[uvs[i].x * W - 0.5, uvs[i].y * H - 0.5] for i in tri])
            x0, x1 = max(0, int(np.floor(U[:, 0].min()))), min(W - 1, int(np.ceil(U[:, 0].max())))
            y0, y1 = max(0, int(np.floor(U[:, 1].min()))), min(H - 1, int(np.ceil(U[:, 1].max())))
            if x1 < x0 or y1 < y0:
                continue
            T = np.array([[U[1, 0] - U[0, 0], U[2, 0] - U[0, 0]], [U[1, 1] - U[0, 1], U[2, 1] - U[0, 1]]])
            if abs(np.linalg.det(T)) < 1e-9:
                continue
            inv = np.linalg.inv(T)
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
            dx, dy = gx - U[0, 0], gy - U[0, 1]
            l1 = inv[0, 0] * dx + inv[0, 1] * dy
            l2 = inv[1, 0] * dx + inv[1, 1] * dy
            l0 = 1.0 - l1 - l2
            inside = (l0 >= -0.05) & (l1 >= -0.05) & (l2 >= -0.05)
            pos = l0[..., None] * P[0] + l1[..., None] * P[1] + l2[..., None] * P[2]
            pos_map[gy[inside], gx[inside]] = pos[inside]
            has_pos[gy[inside], gx[inside]] = True
            d = np.min(np.stack([np.linalg.norm(pos - c, axis=-1) for c in cs]), axis=0)
            t = np.clip((d - r_in) / (r_out - r_in), 0.0, 1.0)
            w = 1.0 - t * t * (3.0 - 2.0 * t)
            sel = inside & (w > 0.0)
            weight[gy[sel], gx[sel]] = np.maximum(weight[gy[sel], gx[sel]], w[sel])
            rsel = inside & (d > r_out) & (d < r_out + 0.018)
            ring.append(px[gy[rsel], gx[rsel], :3])
    mask = weight > 0.0
    if mask.any():
        ys, xs = np.nonzero(mask)
        y0, y1, x0, x1 = max(0, ys.min() - 2), min(H, ys.max() + 3), max(0, xs.min() - 2), min(W, xs.max() + 3)
        sub = px[y0:y1, x0:x1, :3].copy()
        m = mask[y0:y1, x0:x1]
        sub[m] = np.median(np.concatenate(ring), axis=0)
        for _ in range(160):
            p = np.pad(sub, ((1, 1), (1, 1), (0, 0)), mode='edge')
            avg = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) * 0.25
            sub[m] = avg[m]
        wsub = weight[y0:y1, x0:x1, None]
        px[y0:y1, x0:x1, :3] = px[y0:y1, x0:x1, :3] * (1.0 - wsub) + sub * wsub

    skin = np.array([0.17, 0.10, 0.075], dtype=np.float32)
    ys, xs = np.nonzero(has_pos)
    pts = pos_map[ys, xs]
    dark = np.zeros(len(pts), dtype=np.float32)
    for centre, u, v, w, half_w, up_h, lo_h in frames:
        rel = pts - np.array(centre[:], dtype=np.float32)
        pu = rel @ np.array(u[:], dtype=np.float32)
        pv = rel @ np.array(v[:], dtype=np.float32)
        pw = rel @ np.array(w[:], dtype=np.float32)  # keeps each eye's ring off the far side of the head
        hgt = np.where(pv > 0.0, up_h * 1.25, lo_h * 1.45)
        e = np.sqrt((pu / (half_w * 1.15)) ** 2 + (pv / hgt) ** 2 + (pw / 0.018) ** 2)
        t = np.clip((e - 1.0) / 0.8, 0.0, 1.0)
        dark = np.maximum(dark, (1.0 - t * t * (3.0 - 2.0 * t)) * 0.50)
    px[ys, xs, :3] = px[ys, xs, :3] * (1.0 - dark[:, None]) + skin * dark[:, None]
    coat_img.pixels.foreach_set(px.ravel())
    coat_img.update()
    coat_img.pack()


def build_horse_eyes(body_obj, coat_mat):
    """Model the horse's eyes after anatomy references (art2art horse-eye studies, Equine
    Ophthalmology fig. 1.1, Minkiewicz Studios equine eye sculpting notes, Wikimedia Commons
    close-ups): a glossy globe domed between fleshy lids, a horizontal almond whose front
    (medial) corner is pointed and whose rear (lateral) corner is rounded, canthi slanting
    down toward the nose, a dark brown iris filling the opening with a horizontal pupil and
    corpora nigra, a thick upper lid with a crease below the brow, a moist glossy dark lid
    margin, a dark ring of skin, the pink-brown caruncle in the front corner and a fringe of
    lashes on the rear two thirds of the upper lid. The eyes stay on the sides of the head,
    turned only slightly forward so the face still reads from the game camera.

    Materials: 0 = coat (lids, UVs taken from the head so the colour matches), 1 = eye,
    2 = moist lid margins and lashes, 3 = caruncle."""
    sampler = SurfaceSampler(body_obj)
    R, su, sv, depth = 0.0290, 1.07, 0.98, 0.0158
    A, Bu, Bl = 0.0250, 0.0178, 0.0115
    scale_k = A / 0.0225

    eye_img = paint_horse_eye_texture(256, R, su, k=scale_k)
    # Satin rather than mirror gloss: sharp studio reflections ringed the iris like a white.
    mat_eye = textured_mat('Pet / horse / eye iris and pupil', eye_img, rough=0.24, metal=0.0)
    nt = mat_eye.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = next(n for n in nt.nodes if n.type == 'TEX_IMAGE')
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Emission Color'])
    bsdf.inputs['Emission Strength'].default_value = 0.10
    mat_rim = simple_mat('Pet / horse / eyelid rim and lashes', '#1B110C', rough=0.30)
    mat_caruncle = simple_mat('Pet / horse / eye caruncle', '#4A2A26', rough=0.32)

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new('UVMap')
    fwd = Vector((0.0, -1.0, 0.0))
    face_axis = HORSE_FACE_AXIS.normalized()
    blend = {}  # lid vertex -> weight of the head normal (seamless shading where lids meet the head)

    def strip(rows, outward, head_weights, dark_cols):
        """Quad strip between consecutive cross-sections, faces turned toward `outward`;
        the first `dark_cols` columns form the moist dark lid margin."""
        vrows = []
        for row in rows:
            vr = [bm.verts.new(p) for p in row]
            for vert, hw in zip(vr, head_weights(len(row))):
                if hw > 0.0:
                    blend[vert] = hw
            vrows.append(vr)
        faces, coat = [], []
        for r0, r1 in zip(vrows, vrows[1:]):
            for j in range(len(r0) - 1):
                f = bm.faces.new((r0[j], r1[j], r1[j + 1], r0[j + 1]))
                f.material_index = 2 if j < dark_cols else 0
                f.smooth = True
                faces.append(f)
                if j >= dark_cols:
                    coat.append(f)
        mid = faces[len(faces) // 2]
        mid.normal_update()
        if mid.normal.dot(outward(mid.calc_center_median())) < 0.0:
            bmesh.ops.reverse_faces(bm, faces=faces)
        return coat

    def catmull(points, sub=2):
        pts = [points[0]] + points + [points[-1]]
        out = []
        for i in range(1, len(pts) - 2):
            p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
            for k in range(sub):
                t = k / sub
                t2, t3 = t * t, t * t * t
                out.append(0.5 * ((2.0 * p1) + (-p0 + p2) * t + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
                                  + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3))
        out.append(points[-1])
        return out

    def outer_weights(n):
        w = [0.0] * n
        w[-1], w[-2], w[-3] = 1.0, 0.7, 0.35
        return w

    # Opening: t runs from the front (medial) corner to the rear (lateral) corner. The
    # (1 - cos)/2 factor pinches the front corner to a point and leaves the rear one round.
    def corner_u(t):
        return A * math.cos(math.pi * t)

    def upper_curve(t):
        th = math.pi * t
        return Bu * math.sin(th) * ((1.0 - math.cos(th)) * 0.5) ** 0.30

    def lower_curve(t):
        th = math.pi * t
        return -Bl * math.sin(th) * ((1.0 - math.cos(th)) * 0.5) ** 0.18

    frames, lid_faces = [], []
    for side in (1.0, -1.0):
        hit, _n, _i, _d = sampler.bvh.ray_cast(Vector((side * 0.5, *HORSE_EYE_YZ)), Vector((-side, 0.0, 0.0)), 1.0)
        assert hit is not None, 'Horse eye ray missed the head'
        _loc, n_head, _uv = sampler.sample(hit)
        # On the side of the head, upper lid planed slightly outward, a little forward.
        w = (n_head + fwd * 0.22 - Vector((0.0, 0.0, 0.06))).normalized()
        g = fwd * 0.70 + face_axis * 0.30  # canthi slant down toward the nose
        u = (g - w * g.dot(w)).normalized()
        v = w.cross(u).normalized()
        if v.z < 0.0:
            v = -v
        C = hit - w * depth
        frames.append((hit.copy(), u.copy(), v.copy(), w.copy(), A, Bu, Bl))

        def globe(uu, vv, lift=0.0):
            x, y = uu / (R * su), vv / (R * sv)
            z = math.sqrt(max(1.0 - x * x - y * y, 1e-6))
            n_r = (u * (x / su) + v * (y / sv) + w * z).normalized()
            return C + u * uu + v * vv + w * (z * R) + n_r * lift, n_r

        def outward_from_globe(p):
            return p - C

        # 1. Visible eyeball: an almond-shaped cap of the globe, its edge tucked under the lids.
        n_t, n_s = 16, 8
        grid = []
        for i in range(n_t + 1):
            t = i / n_t
            reach = 0.0024 * math.sin(math.pi * t) ** 0.5
            top, bot = upper_curve(t) + reach, lower_curve(t) - reach
            uu = corner_u(t)
            grid.append([(globe(uu, bot + (top - bot) * j / n_s)[0], uu, bot + (top - bot) * j / n_s)
                         for j in range(n_s + 1)])
        verts = []
        for i, row in enumerate(grid):
            if i in (0, n_t):  # the corners are single points
                corner = bm.verts.new(row[0][0])
                verts.append([corner] * len(row))
            else:
                verts.append([bm.verts.new(p) for p, _uu, _vv in row])
        cap = []
        for i in range(n_t):
            for j in range(n_s):
                fv, fg = [], []
                for vert, gp in zip((verts[i][j], verts[i][j + 1], verts[i + 1][j + 1], verts[i + 1][j]),
                                    (grid[i][j], grid[i][j + 1], grid[i + 1][j + 1], grid[i + 1][j])):
                    if vert not in fv:
                        fv.append(vert)
                        fg.append(gp)
                if len(fv) < 3:
                    continue
                f = bm.faces.new(fv)
                cap.append(f)
                for loop, (_p, uu, vv) in zip(f.loops, fg):
                    loop[uv_layer].uv = (0.5 + uu / (2.0 * R * su), 0.5 + vv / (2.0 * R * su))
        mid = cap[len(cap) // 2]
        mid.normal_update()
        if mid.normal.dot(outward_from_globe(mid.calc_center_median())) < 0.0:
            bmesh.ops.reverse_faces(bm, faces=cap)
        for f in cap:
            f.material_index = 1
            f.smooth = True

        # 2. Fleshy lids: dark moist margin, rounded free edge, lid body, a crease under the
        #    brow, a soft brow over the rear half, then a seamless fade into the head.
        upper_rows, lower_rows = [], []
        for i in range(15):
            t = i / 14.0
            uu = corner_u(t)
            tau = math.sin(math.pi * t) ** 0.45
            brow = math.sin(math.pi * t) ** 0.6 * (0.6 + 0.4 * t)
            vv = upper_curve(t)
            P, n_r = globe(uu, vv)
            P_in, _ = globe(uu, vv - 0.0020, lift=-0.0010)
            M = P + n_r * 0.0004
            K1 = M + n_r * (0.0014 * tau + 0.0003) + v * (0.0003 * tau)
            K = M + n_r * (0.0034 * tau + 0.0005) + v * (0.0016 * tau)
            L = M + n_r * (0.0036 * tau) + v * (0.0058 * tau + 0.0012)
            s_loc, s_n, _ = sampler.sample(M + v * 0.0105)
            S = s_loc + s_n * (0.0016 * tau + 0.0002)
            b_loc, b_n, _ = sampler.sample(M + v * 0.0175)
            Br = b_loc + b_n * (0.0024 * brow + 0.0004)
            d_loc, d_n, _ = sampler.sample(M + v * 0.028)
            D = d_loc - d_n * 0.0005
            upper_rows.append(catmull([P_in, M, K1, K, L, S, Br, D]))

            tau_l = math.sin(math.pi * t) ** 0.6
            vv = lower_curve(t)
            P, n_r = globe(uu, vv)
            P_in, _ = globe(uu, vv + 0.0016, lift=-0.0010)
            M = P + n_r * 0.0004
            K1 = M + n_r * (0.0010 * tau_l + 0.0003) - v * (0.0002 * tau_l)
            K = M + n_r * (0.0020 * tau_l + 0.0004) - v * (0.0010 * tau_l)
            L = M + n_r * (0.0010 * tau_l) - v * (0.0040 * tau_l + 0.0012)
            b_loc, b_n, _ = sampler.sample(M - v * 0.0095)
            B = b_loc + b_n * (0.0010 * tau_l + 0.0002)
            d_loc, d_n, _ = sampler.sample(M - v * 0.0175)
            D = d_loc - d_n * 0.0005
            lower_rows.append(catmull([P_in, M, K1, K, L, B, D]))
        lid_faces += strip(upper_rows, outward_from_globe, outer_weights, 5)
        lid_faces += strip(lower_rows, outward_from_globe, outer_weights, 5)

        # 3. Caruncle: the small pink-brown knob tucked into the front corner.
        kc, kn = globe(A * 0.86, -0.0010)
        ret = bmesh.ops.create_uvsphere(bm, u_segments=10, v_segments=6, radius=1.0)
        car = {f for vert in ret['verts'] for f in vert.link_faces}
        for vert in ret['verts']:
            p = vert.co.copy()
            vert.co = kc - kn * 0.0004 + u * (p.x * 0.0032) + v * (p.y * 0.0023) + kn * (p.z * 0.0015)
        for f in car:
            f.material_index = 3
            f.smooth = True

        # 4. Lash fringe on the rear two thirds of the upper lid: long and short lashes,
        #    out from the head then drooping over the eye.
        for i in range(14):
            t = 0.30 + 0.65 * i / 13.0
            base, n_r = globe(corner_u(t), upper_curve(t), lift=0.0036)
            base += v * 0.0012
            jitter = 0.06 * math.sin(i * 2.399)
            d0 = (w * 0.78 + n_r * 0.16 - u * (0.12 + jitter) - v * (0.10 - jitter * 0.5)).normalized()
            length = (0.0095 + 0.0045 * math.sin(math.pi * (t - 0.30) / 0.65)) * (1.0 if i % 2 == 0 else 0.75)
            pts = [base, base + d0 * length * 0.40, base + d0 * length * 0.78 - v * length * 0.10,
                   base + d0 * length * 0.98 - v * length * 0.26]
            _add_tube(bm, pts, [0.00060, 0.00048, 0.00030, 0.00007], 3, 2, cap=False)

    # The coat texture loses its old painted eye and gains the dark skin around the eyes
    # before the lids borrow its coordinates.
    coat_img = next(n.image for n in coat_mat.node_tree.nodes if n.type == 'TEX_IMAGE')
    clean_coat_around_eyes(body_obj, coat_img, frames)
    for f in lid_faces:
        for loop in f.loops:
            loop[uv_layer].uv = sampler.sample(loop.vert.co)[2]

    bm.verts.index_update()
    head_normals = {vert.index: (sampler.sample(vert.co)[1], wgt) for vert, wgt in blend.items()}
    me = bpy.data.meshes.new('horse_eyes')
    bm.to_mesh(me)
    bm.free()
    for m in (coat_mat, mat_eye, mat_rim, mat_caruncle):
        me.materials.append(m)
    # Lid edges take the head's normal so no shading seam shows where they meet the coat.
    vnormals = []
    for i, vert in enumerate(me.vertices):
        n = vert.normal.copy()
        if i in head_normals:
            hn, wgt = head_normals[i]
            n = (n * (1.0 - wgt) + hn * wgt).normalized()
        vnormals.append(n)
    me.normals_split_custom_set_from_vertices(vnormals)
    obj = bpy.data.objects.new('horse_eyes', me)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def build_armored_horse(archive: Path, temp_dir: Path):
    """Build the pimped Level-15 Armored Royal Horse (`royal-pony`) from `armored-horse.zip`."""
    dest = temp_dir / 'horse'
    extract_archive(archive, dest)
    extract_archive(dest / 'source' / 'model.zip', dest / 'model')
    meshes = import_dae_with_uvs(dest / 'model' / 'model' / 'model.dae')
    tex_dir = dest / 'textures'

    # Group source meshes cleanly by material role!
    by_mat = {}
    for o in meshes:
        mname = o.data.materials[0].name.split('.')[0]
        by_mat.setdefault(mname, []).append(o)

    # Create pimped Class Odyssey Level-15 Royal materials!
    mat_02 = textured_mat('Pet / horse / coat and royal blanket', enhance_horse_body_blanket(tex_dir), rough=0.78, metal=0.0)
    alb_07, orm_07 = enhance_horse_harness(tex_dir)
    mat_07 = textured_mat('Pet / horse / leather and brass harness', alb_07, rough=0.58, metal=0.0, orm_img=orm_07)
    mat_08 = textured_mat('Pet / horse / mahogany saddle', enhance_horse_saddle(tex_dir), rough=0.54, metal=0.0)
    alb_09, nrm_09 = enhance_horse_armor(tex_dir)
    mat_09 = textured_mat('Pet / horse / gilded knight armor', alb_09, rough=0.28, metal=0.84, normal_img=nrm_09, normal_strength=0.65)

    mat_map = {
        '02___Default': (mat_02, 0.27),   # body + blanket (24.2k -> ~6.5k)
        '07___Default': (mat_07, 0.30),   # harness + reins + stirrups (9.3k -> ~2.8k)
        '08___Default': (mat_08, 0.32),   # saddle seat (3.6k -> ~1.15k)
        '09___Default': (mat_09, 0.36),   # chanfron & crinet armor (7.0k -> ~2.5k)
    }

    final_parts = []
    armor_part, rim_chains = None, []
    for mkey, (mat, dec_ratio) in mat_map.items():
        grp = by_mat.get(mkey, [])
        if not grp:
            continue
        bpy.ops.object.select_all(action='DESELECT')
        for o in grp:
            o.select_set(True)
        bpy.context.view_layer.objects.active = grp[0]
        if len(grp) > 1:
            bpy.ops.object.join()
        merged = bpy.context.view_layer.objects.active
        merged.data.materials.clear()
        merged.data.materials.append(mat)
        for p in merged.data.polygons:
            p.material_index = 0
            p.use_smooth = True
        if mkey == '09___Default':
            rim_chains = trim_chanfron_to_frontlet(merged)
            armor_part = merged
        decimate_preserving_uv(merged, dec_ratio)
        final_parts.append(merged)

    # Gold rim on the new edges of the forehead plate, joined to the armour part.
    if armor_part is not None and rim_chains:
        rim = build_frontlet_rim(rim_chains)
        bpy.ops.object.select_all(action='DESELECT')
        rim.select_set(True)
        armor_part.select_set(True)
        bpy.context.view_layer.objects.active = armor_part
        bpy.ops.object.join()

    # Sculpted flowing tail and gentle, anatomically modelled eyes (lids share the coat).
    body_part = final_parts[0]
    final_parts.append(build_horse_tail())
    final_parts.append(build_horse_eyes(body_part, mat_02))

    # Scale to heroic compact royal warhorse height 1.21 m (strictly < 1.25 m test limit!),
    # grounded strictly at z=0.0, angled +7 deg so head & reins stay cleanly clear of hero's left hand!
    lo, hi = bounds(final_parts)
    target_h = 1.21
    factor = target_h / (hi.z - lo.z)
    center = (lo + hi) * 0.5
    base_xf = (
        Matrix.Rotation(math.radians(7.0), 4, 'Z')
        @ Matrix.Scale(factor, 4)
        @ Matrix.Translation(Vector((-center.x, -center.y, -lo.z)))
    )
    for o in final_parts:
        o.data.transform(base_xf)

    lo2, hi2 = bounds(final_parts)
    # Place beside hero's left side (+X): strictly inside x in [0.30, 0.85], y in [-0.75, +0.75],
    # clear of hero's left arm/hand and capes!
    place_x = 0.61 - (lo2.x + hi2.x) * 0.5
    place_y = 0.02 - (lo2.y + hi2.y) * 0.5
    place_z = -lo2.z
    place_xf = Matrix.Translation(Vector((place_x, place_y, place_z)))
    for idx, o in enumerate(final_parts):
        o.data.transform(place_xf)
        o.name = f'Pet / royal-pony / {idx:02d}'
        o.data.name = o.name
        o['shop_slot'] = 'pet'
        o['shop_id'] = 'royal-pony'
        o['source_archive'] = archive.name

    bpy.context.view_layer.update()
    lo_f, hi_f = bounds(final_parts)
    tris = sum(len(p.vertices) - 2 for o in final_parts for p in o.data.polygons)
    assert tris < 22000, f'Horse tris exceeded: {tris}'
    assert 0.30 <= lo_f.x and hi_f.x < 0.85, f'Horse X out of bounds: {lo_f.x}..{hi_f.x}'
    assert abs(lo_f.z) < 0.001 and hi_f.z < 1.25, f'Horse Z out of bounds: {lo_f.z}..{hi_f.z}'
    assert -0.75 < lo_f.y and hi_f.y < 0.75, f'Horse Y out of bounds: {lo_f.y}..{hi_f.y}'
    print(f'BUILT royal-pony: {len(final_parts)} meshes, {tris} tris, lo={[round(c,3) for c in lo_f]}, hi={[round(c,3) for c in hi_f]}')
    return final_parts, {
        'sourceArchive': archive.name,
        'sourceSha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
        'triangles': tris,
        'meshes': len(final_parts),
        'heightMeters': round(hi_f.z - lo_f.z, 3),
        'bounds': [list(lo_f), list(hi_f)],
        'validation': 'PASS',
        'adaptation': 'Armored royal warhorse whose chanfron is cut down to a gold-rimmed gilded forehead plate so the face shows; anatomically modelled eyes (horizontal almond with pointed front and rounded rear corner, dark-brown iris with horizontal pupil and corpora nigra, fleshy upper lid with crease, moist dark lid margins, dark periocular skin, caruncle, lash fringe); silver-steel Celtic neck armor, royal crimson-and-gold caparison, mahogany saddle, brass fittings and a sculpted flowing tail; static pose beside the hero.',
        'faceRevision': 'open-face-anatomical-eyes-v2',
    }


# ------------------------------------------------------------------ Rendering

def setup_studio(transparent=True):
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 32
    scene.cycles.use_denoising = True
    scene.render.film_transparent = transparent
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
    world = bpy.data.worlds.new('PetsStudioWorld')
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get('Background')
    bg.inputs[0].default_value = (0.68, 0.72, 0.78, 1.0) if transparent else (0.18, 0.21, 0.27, 1.0)
    bg.inputs[1].default_value = 0.58

    for pos, energy in [((1.4, -3.2, 3.6), 240), ((-2.8, -1.6, 2.0), 120), ((1.0, 3.0, 2.8), 160)]:
        l = bpy.data.lights.new('PetsStudioLight', 'AREA')
        l.energy = energy
        l.size = 2.6
        lo_obj = bpy.data.objects.new('PetsStudioLight', l)
        scene.collection.objects.link(lo_obj)
        lo_obj.location = pos
        lo_obj.rotation_euler = (Vector((0.45, 0.0, 0.6)) - lo_obj.location).to_track_quat('-Z', 'Y').to_euler()

    cam_d = bpy.data.cameras.new('PetsStudioCam')
    cam_d.type = 'ORTHO'
    cam = bpy.data.objects.new('PetsStudioCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam, cam_d


def render_thumbnails(pets_dict):
    scene = bpy.context.scene
    all_meshes = [o for o in scene.objects if o.type == 'MESH']
    cam, cam_d = setup_studio(transparent=True)
    scene.render.image_settings.file_format = 'WEBP'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.quality = 90
    scene.render.resolution_x = scene.render.resolution_y = 480
    scene.render.resolution_percentage = 100

    cam_dirs = {
        'snow-owl': Vector((1.5, -3.0, 0.65)),
        'forest-fox': Vector((2.1, -2.5, 0.85)),
        'royal-pony': Vector((2.5, -2.2, 0.75)),
        'pocket-turtle': Vector((1.85, -2.55, 1.15)),
        'fripouille': Vector((1.8, -3.0, 0.9)),
        'ranger-dog': Vector((1.8, -3.0, 0.9)),
    }
    for pet_id, objs in pets_dict.items():
        for o in all_meshes:
            o.hide_render = o not in objs
        lo, hi = bounds(objs)
        center = (lo + hi) * 0.5
        cam.location = center + cam_dirs.get(pet_id, Vector((1.8, -3.0, 0.9)))
        cam.rotation_euler = (center - cam.location).to_track_quat('-Z', 'Y').to_euler()
        bpy.context.view_layer.update()
        inv = cam.matrix_world.inverted()
        pts = [inv @ (o.matrix_world @ v.co) for o in objs for v in o.data.vertices]
        cam_d.ortho_scale = max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in (0, 1)) * 1.18
        mid = Vector([(max(p[i] for p in pts) + min(p[i] for p in pts)) * 0.5 for i in (0, 1)] + [0.0])
        cam.location += cam.rotation_euler.to_matrix() @ mid
        out_path = PREVIEWS / 'items' / f'{pet_id}.webp'
        scene.render.filepath = str(out_path)
        bpy.ops.render.render(write_still=True)
        print(f'THUMB_SAVED {out_path}')


def render_diagnostics(pets_dict, hero_objs, preview_dir: Path):
    preview_dir.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    cam, cam_d = setup_studio(transparent=False)
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'
    scene.render.resolution_x = scene.render.resolution_y = 512
    scene.cycles.samples = 24
    all_meshes = [o for o in scene.objects if o.type == 'MESH']

    def show_only(target_objs):
        s = set(target_objs)
        for o in all_meshes:
            o.hide_render = o not in s

    def show_hero_with_pet(persona, outfit, hair, pet_objs):
        pet_set = set(pet_objs)
        for o in all_meshes:
            if o in pet_set:
                o.hide_render = False
                continue
            if o not in hero_objs:
                o.hide_render = True
                continue
            slot = o.get('shop_slot')
            sid = o.get('shop_id')
            if o.get('fit_persona') and o.get('fit_persona') != persona:
                o.hide_render = True
                continue
            if o.get('arm_pose') and o.get('arm_pose') != 'straight':
                o.hide_render = True
                continue
            if slot == 'persona' and sid == persona and o.get('part') != 'fist':
                o.hide_render = False
            elif slot == 'core':
                o.hide_render = False
            elif slot == 'outfit' and sid == outfit:
                o.hide_render = False
            elif slot == 'hair' and sid == hair and (o.get('hat_fit') in (None, 'open')) and (o.get('ear_fit') in (None, 'human')):
                o.hide_render = False
            elif slot == 'shoes' and sid == 'classic-shoes':
                o.hide_render = False
            else:
                o.hide_render = True

    def snap(fname, tgt, d, scale):
        cam_d.ortho_scale = scale
        cam.location = tgt + d.normalized() * 3.0
        cam.rotation_euler = (tgt - cam.location).to_track_quat('-Z', 'Y').to_euler()
        scene.render.filepath = str(preview_dir / fname)
        bpy.ops.render.render(write_still=True)

    # 1. Bigger Owl on Noa & Mila (front + back)
    show_hero_with_pet('male', 'starter', 'short', pets_dict['snow-owl'])
    snap('owl_big_male_front.png', Vector((0.08, 0.0, 1.49)), Vector((0.15, -1.0, 0.08)), 0.58)
    snap('owl_big_male_back.png', Vector((0.10, 0.0, 1.49)), Vector((0.22, 1.0, 0.06)), 0.54)
    show_hero_with_pet('female', 'starter', 'long', pets_dict['snow-owl'])
    snap('owl_big_female_front.png', Vector((0.08, 0.0, 1.49)), Vector((0.15, -1.0, 0.08)), 0.58)

    # 2. Forest Fox solo + beside hero
    fox_objs = pets_dict['forest-fox']
    lo, hi = bounds(fox_objs)
    c = (lo + hi) * 0.5
    show_only(fox_objs)
    snap('fox_solo_qtr.png', c, Vector((0.85, -1.0, 0.30)), max(hi - lo) * 1.18)
    snap('fox_solo_front.png', c, Vector((0.0, -1.0, 0.14)), max(hi - lo) * 0.90)
    show_hero_with_pet('male', 'vocab-ranger', 'short', fox_objs)
    snap('fox_with_hero.png', Vector((0.18, 0.0, 0.80)), Vector((0.40, -1.0, 0.14)), 1.85)

    # 3. Armored Horse solo (qtr + side + back) + beside knight hero
    horse_objs = pets_dict['royal-pony']
    lo, hi = bounds(horse_objs)
    c = (lo + hi) * 0.5
    show_only(horse_objs)
    snap('horse_solo_qtr.png', c, Vector((0.90, -0.85, 0.25)), max(hi - lo) * 1.18)
    snap('horse_solo_side.png', c, Vector((1.0, -0.05, 0.08)), max(hi - lo) * 1.18)
    snap('horse_solo_back.png', c, Vector((0.35, 1.0, 0.15)), max(hi - lo) * 1.18)
    eyes = [o for o in horse_objs if any('eye iris' in (m.name or '') for m in o.data.materials)]
    if eyes:
        elo, ehi = bounds(eyes)
        ec = (elo + ehi) * 0.5
        snap('horse_face_front.png', ec + Vector((0.0, -0.02, -0.03)), Vector((0.0, -1.0, 0.12)), 0.36)
        snap('horse_face_side.png', ec + Vector((0.0, -0.04, -0.03)), Vector((-1.0, -0.1, 0.05)), 0.40)
    show_hero_with_pet('male', 'honor-knight', 'short', horse_objs)
    snap('horse_with_hero.png', Vector((0.28, 0.0, 0.84)), Vector((0.45, -1.0, 0.14)), 1.95)

    # 4. Pocket Turtle solo + beside hero
    turtle_objs = pets_dict['pocket-turtle']
    lo, hi = bounds(turtle_objs)
    c = (lo + hi) * 0.5
    show_only(turtle_objs)
    snap('turtle_solo_qtr.png', c, Vector((0.85, -1.0, 0.55)), max(hi - lo) * 1.25)
    snap('turtle_solo_front.png', c, Vector((0.0, -1.0, 0.25)), max(hi - lo) * 1.2)
    show_hero_with_pet('male', 'starter', 'short', turtle_objs)
    snap('turtle_with_hero.png', Vector((0.2, 0.0, 0.8)), Vector((0.0, -1.0, 0.12)), 1.9)
    print(f'DIAGNOSTICS_SAVED to {preview_dir}')


def parse_args():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument('owl_zip', nargs='?', default=str(DEFAULT_OWL))
    p.add_argument('fox_zip', nargs='?', default=str(DEFAULT_FOX))
    p.add_argument('horse_zip', nargs='?', default=str(DEFAULT_HORSE))
    p.add_argument('tortoise_zip', nargs='?', default=str(DEFAULT_TORTOISE))
    p.add_argument('--preview-dir', default=None)
    p.add_argument('--preview-only', action='store_true')
    return p.parse_args(argv)


def main():
    args = parse_args()
    owl_zip = Path(args.owl_zip).resolve()
    fox_zip = Path(args.fox_zip).resolve()
    horse_zip = Path(args.horse_zip).resolve()
    tortoise_zip = Path(args.tortoise_zip).resolve()
    for p in (owl_zip, fox_zip, horse_zip, tortoise_zip):
        assert p.is_file(), f'Archive not found: {p}'

    owl_mod = _load_owl_module()
    turtle_mod = _load_turtle_module()
    bpy.ops.wm.read_factory_settings(use_empty=True)

    with tempfile.TemporaryDirectory(prefix='odyssey-pets-sculpted-') as tmp:
        tmp_dir = Path(tmp)

        # 1. Build bigger Snowy Owl
        owl_high = owl_mod.import_and_clean_owl_high(owl_zip, tmp_dir)
        owl_low = owl_mod.build_low_poly_with_uv(owl_high)
        pos, nrm, ao_pack, tan_img = owl_mod.bake_highpoly_maps(owl_high, owl_low)
        albedo_img, rough_img = owl_mod.paint_snow_owl_textures(pos, nrm, ao_pack)
        bpy.data.objects.remove(owl_high, do_unlink=True)
        owl_mat = owl_mod.make_owl_material(albedo_img, rough_img, tan_img)
        owl_low.data.materials.clear()
        owl_low.data.materials.append(owl_mat)
        for poly in owl_low.data.polygons:
            poly.material_index = 0
            poly.use_smooth = True

        # Load hero catalogue ONCE for shoulder seating and optional diagnostics
        bvh_ref, bvh_starter, bvh_ranger, hero_objs = owl_mod.load_hero_shoulder_bvhs(keep_objects=bool(args.preview_dir))
        owl_gaps, owl_worst = owl_mod.place_and_seat_owl(owl_low, bvh_ref, bvh_starter, bvh_ranger)
        owl_low.name = 'Pet / snow-owl / 00'
        owl_low.data.name = owl_low.name
        owl_low['shop_slot'] = 'pet'
        owl_low['shop_id'] = 'snow-owl'
        owl_low['mount'] = 'shoulder'
        owl_low['source_archive'] = owl_zip.name
        bpy.context.view_layer.update()
        owl_lo, owl_hi = bounds([owl_low])
        owl_tris = sum(len(p.vertices) - 2 for p in owl_low.data.polygons)
        assert owl_tris < 22000
        assert 0.07 < owl_lo.x and owl_hi.x < 0.30, f'Owl X: {owl_lo.x}..{owl_hi.x}'
        assert 1.10 < owl_lo.z and owl_hi.z < 1.72, f'Owl Z: {owl_lo.z}..{owl_hi.z}'
        assert -0.18 < owl_lo.y and owl_hi.y < 0.35, f'Owl Y: {owl_lo.y}..{owl_hi.y}'
        owl_info = {
            'sourceArchive': owl_zip.name,
            'sourceSha256': hashlib.sha256(owl_zip.read_bytes()).hexdigest(),
            'triangles': owl_tris,
            'meshes': 1,
            'heightMeters': round(owl_hi.z - owl_lo.z, 3),
            'mount': 'shoulder',
            'footGaps': owl_gaps,
            'footWorstGap': owl_worst,
            'bounds': [list(owl_lo), list(owl_hi)],
            'validation': 'PASS',
            'adaptation': 'Sculpted snowy owl perched upright on the hero\u2019s left shoulder (branch removed, shared by both bases), organic barred snowy plumage, luminous golden eyes, dark slate beak and warm ochre talons gripping the shoulder cloth; static pose.',
        }
        print(f'BUILT snow-owl: 1 mesh, {owl_tris} tris, lo={[round(c,4) for c in owl_lo]}, hi={[round(c,4) for c in owl_hi]}')

        # 2. Build adapted Forest Fox
        fox_objs, fox_info = build_forest_fox(fox_zip, tmp_dir)

        # 3. Build pimped Armored Royal Horse (`royal-pony`)
        horse_objs, horse_info = build_armored_horse(horse_zip, tmp_dir)

        # 4. Build sculpted Pocket Turtle (`pocket-turtle`)
        turtle_objs, turtle_info = turtle_mod.build_pocket_turtle(tortoise_zip, tmp_dir)

        rebuilt = {
            'snow-owl': [owl_low],
            'forest-fox': fox_objs,
            'royal-pony': horse_objs,
            'pocket-turtle': turtle_objs,
        }
        rebuilt_info = {
            'snow-owl': owl_info,
            'forest-fox': fox_info,
            'royal-pony': horse_info,
            'pocket-turtle': turtle_info,
        }

        if args.preview_dir:
            render_diagnostics(rebuilt, set(hero_objs), Path(args.preview_dir))

        for o in hero_objs:
            bpy.data.objects.remove(o, do_unlink=True)

        if args.preview_only:
            print('PREVIEW_ONLY_DONE')
            return

        # Import the other 5 companions from existing `assets/pets/catalogue.glb`,
        # stripping the scarf/neckerchief meshes from `fripouille` (cat) and `ranger-dog` (dog)!
        existing_manifest = json.loads(MANIFEST.read_text())
        before = set(bpy.context.scene.objects)
        bpy.ops.import_scene.gltf(filepath=str(CATALOGUE))
        imported = set(bpy.context.scene.objects) - before
        kept_by_pet = {}
        for o in list(imported):
            if o.type != 'MESH' or o.get('shop_slot') != 'pet' or o.get('shop_id') in rebuilt:
                bpy.data.objects.remove(o, do_unlink=True)
                continue
            dname = (o.data.name or '').lower()
            mnames = ' '.join((m.name or '').lower() for m in o.data.materials if m)
            if o.get('shop_id') in ('fripouille', 'ranger-dog') and ('scarf' in dname or 'neckerchief' in dname or 'scarf' in mnames):
                bpy.data.objects.remove(o, do_unlink=True)
                continue
            m = o.matrix_world.copy()
            o.parent = None
            o.data.transform(m)
            o.matrix_world = Matrix.Identity(4)
            kept_by_pet.setdefault(o.get('shop_id'), []).append(o)

        # Cleanly re-index stripped cat/dog meshes and update their manifest metrics
        kept_objs = []
        stripped_thumbs = {}
        for pid, grp in kept_by_pet.items():
            if pid in ('fripouille', 'ranger-dog'):
                grp.sort(key=lambda ob: ob.name)
                for idx, ob in enumerate(grp):
                    ob.name = f'Pet / {pid} / {idx:02d}'
                stripped_thumbs[pid] = grp
            kept_objs.extend(grp)

        # Export combined 9-pet catalogue GLB (JPEG 75 keeps all 9 textured pets crisp & < 4.5 MiB!)
        bpy.ops.object.select_all(action='DESELECT')
        for o in kept_objs + [ob for grp in rebuilt.values() for ob in grp]:
            o.select_set(True)
        bpy.ops.export_scene.gltf(
            filepath=str(CATALOGUE),
            use_selection=True,
            use_active_scene=True,  # imported empty scenes would ship again
            export_extras=True,
            export_animations=False,
            export_image_format='JPEG',
            export_jpeg_quality=75,
        )

        # Render crisp 480x480 WebP shop thumbnails for all updated pets (including scarf-free cat & dog!)
        thumbs_to_render = dict(rebuilt)
        thumbs_to_render.update(stripped_thumbs)
        render_thumbnails(thumbs_to_render)

        # Update assets/pets/manifest.json and assets/items-3d/previews/manifest.json!
        glb_bytes = CATALOGUE.read_bytes()
        assert len(glb_bytes) < 4.5 * 1024 * 1024, f'GLB size {len(glb_bytes)} exceeds 4.5 MiB!'
        report_items = dict(existing_manifest['items'])
        report_items.update(rebuilt_info)
        for pid, grp in stripped_thumbs.items():
            if pid in report_items:
                entry = dict(report_items[pid])
                lo_k, hi_k = bounds(grp)
                entry['meshes'] = len(grp)
                entry['triangles'] = sum(len(p.vertices) - 2 for o in grp for p in o.data.polygons)
                entry['bounds'] = [list(lo_k), list(hi_k)]
                entry['adaptation'] = 'Original coat and anatomy; matte painted materials, bare natural neck (no scarf); static supplied pose.'
                report_items[pid] = entry
        report = {
            'revision': REVISION,
            'units': 'meters',
            'up': '+Y in glTF',
            'forward': '+Z in glTF',
            'items': report_items,
            'bytes': len(glb_bytes),
            'sha256': hashlib.sha256(glb_bytes).hexdigest(),
        }
        MANIFEST.write_text(json.dumps(report, indent=2) + '\n')

        preview_manifest = json.loads((PREVIEWS / 'manifest.json').read_text())
        for pet_id, entry in list(preview_manifest['items'].items()):
            if entry.get('slot') == 'pet':
                entry['revision'] = REVISION
        for pet_id, objs in thumbs_to_render.items():
            preview_manifest['items'][pet_id] = {
                'slot': 'pet',
                'file': f'items/{pet_id}.webp',
                'meshCount': len(objs),
                'containsBody': False,
                'source': 'assets/pets/catalogue.glb',
                'revision': REVISION,
            }
        (PREVIEWS / 'manifest.json').write_text(json.dumps(preview_manifest, indent=2) + '\n')
        print(f'PETS_SCULPTED_SHIPPED bytes={len(glb_bytes)} ({len(glb_bytes)/1048576:.2f} MiB) rev={REVISION}')


if __name__ == '__main__':
    main()
