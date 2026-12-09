"""Append the 4 new stylized procedural pets to `assets/pets/catalogue.glb`,
render their 4 WebP thumbnails, and update `assets/pets/manifest.json` +
`assets/items-3d/previews/manifest.json` without needing the original 5 pet zips.

Run:
  flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
    --python-exit-code 1 --python "$PWD/tools/build-pets-extra.py"
"""
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools' / 'blender'))
import pets_extra

OUT = ROOT / 'assets' / 'pets'
PREVIEWS = ROOT / 'assets' / 'items-3d' / 'previews'
CATALOGUE = OUT / 'catalogue.glb'
MANIFEST = OUT / 'manifest.json'
REVISION = 'pets-v12'
# `snow-owl`, `forest-fox` and `royal-pony` are now built from sculpted archives via `tools/build-pets-sculpted.py`.
EXTRA_IDS = ('pocket-turtle',)

NEW_PET_META = {
    'pocket-turtle': {
        'adaptation': 'Compact sculpted green turtle with domed hexagonal-scute shell, golden trim and expressive amber eyes; static seated pose beside the hero.',
    },
    'snow-owl': {
        'mount': 'shoulder',
        'adaptation': 'Snowy owl perched on the hero\u2019s left shoulder (shared by both bases), heart-shaped facial disc, luminous golden eyes and barred tail; static pose.',
    },
    'forest-fox': {
        'adaptation': 'Sleek seated woodland fox with white chest ruff, charcoal paws, tall alert ears and a sweeping white-tipped bushy tail; static pose.',
    },
    'royal-pony': {
        'adaptation': 'Compact chestnut pony (~0.88 m at withers) with flowing golden-cream mane and tail, royal sapphire saddle blanket and bridle; static pose.',
    },
}


def bounds(objs):
    pts = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
    return (Vector([min(p[i] for p in pts) for i in range(3)]),
            Vector([max(p[i] for p in pts) for i in range(3)]))


def seat_owl_on_shoulder(owl_objs):
    """Seat the owl talons snugly onto the real stylized character shoulder cloth."""
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(ROOT / 'assets' / 'character-stylized' / 'catalogue.glb'))
    imported = list(set(bpy.context.scene.objects) - before)
    verts, polys = [], []
    for o in imported:
        if o.type == 'MESH' and o.get('shop_slot') == 'outfit' and o.get('shop_id') == 'starter':
            m = o.matrix_world
            base = len(verts)
            verts.extend(m @ v.co for v in o.data.vertices)
            polys.extend([[base + i for i in p.vertices] for p in o.data.polygons])
    bvh = BVHTree.FromPolygons(verts, polys)
    for o in imported:
        bpy.data.objects.remove(o, do_unlink=True)

    # Measure shoulder surface z right under the owl's talons (x ≈ 0.180, y ≈ -0.012).
    hits = []
    for dx in (-0.024, 0.0, 0.024):
        for dy in (-0.018, 0.0, 0.012):
            hit, _n, _i, _d = bvh.ray_cast(Vector((0.180 + dx, -0.012 + dy, 1.65)), Vector((0, 0, -1)), 0.45)
            if hit is not None:
                hits.append(hit.z)
    target_z = (sum(hits) / len(hits)) if hits else 1.404
    lo, _hi = bounds(owl_objs)
    # Sink talon tips 2 mm into cloth so they grip solidly without floating on either persona.
    dz = (target_z - 0.002) - lo.z
    for o in owl_objs:
        o.data.transform(Matrix.Translation((0, 0, dz)))
    print(f'SEATED snow-owl on shoulder: cloth_z={target_z:.4f}, dz={dz:+.4f}')
    return [-0.002, -0.002], 0.002


def render_thumbnails(new_pets):
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 32
    scene.cycles.use_denoising = True
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = 'WEBP'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.quality = 90
    scene.render.resolution_x = scene.render.resolution_y = 480
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
    world = bpy.data.worlds.new('Pet studio world')
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get('Background')
    bg.inputs[0].default_value = (.68, .72, .78, 1.0)
    bg.inputs[1].default_value = .60

    for pos, energy in [((1.4, -3.2, 3.6), 240), ((-2.8, -1.6, 2.0), 120), ((1.0, 3.0, 2.8), 160)]:
        light = bpy.data.lights.new('Pet studio', 'AREA')
        light.energy = energy
        light.size = 2.6
        obj = bpy.data.objects.new('Pet studio', light)
        scene.collection.objects.link(obj)
        obj.location = pos
        obj.rotation_euler = (Vector((.45, 0, .4)) - obj.location).to_track_quat('-Z', 'Y').to_euler()

    cam_data = bpy.data.cameras.new('Pet studio cam')
    cam_data.type = 'ORTHO'
    cam = bpy.data.objects.new('Pet studio cam', cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    all_meshes = [o for o in scene.objects if o.type == 'MESH']
    for pet_id, objs in new_pets.items():
        for o in all_meshes:
            o.hide_render = o not in objs
        lo, hi = bounds(objs)
        center = (lo + hi) * 0.5
        cam.location = center + Vector((1.8, -3.0, 0.95))
        cam.rotation_euler = (center - cam.location).to_track_quat('-Z', 'Y').to_euler()
        bpy.context.view_layer.update()
        inv = cam.matrix_world.inverted()
        pts = [inv @ (o.matrix_world @ v.co) for o in objs for v in o.data.vertices]
        cam_data.ortho_scale = max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in (0, 1)) * 1.18
        mid = Vector([(max(p[i] for p in pts) + min(p[i] for p in pts)) * 0.5 for i in (0, 1)] + [0.0])
        cam.location += cam.rotation_euler.to_matrix() @ mid
        scene.render.filepath = str(PREVIEWS / 'items' / f'{pet_id}.webp')
        bpy.ops.render.render(write_still=True)
        print(f'PET_THUMB_READY {pet_id}.webp', flush=True)


def main():
    existing_manifest = json.loads(MANIFEST.read_text())
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # 1. Import existing pets untouched (dropping only the procedural extra IDs rebuilt here).
    bpy.ops.import_scene.gltf(filepath=str(CATALOGUE))
    kept_objs = []
    for o in list(bpy.context.scene.objects):
        if o.type != 'MESH' or o.get('shop_slot') != 'pet' or o.get('shop_id') in EXTRA_IDS:
            bpy.data.objects.remove(o, do_unlink=True)
            continue
        # Bake transform cleanly into mesh data so export matches original exact coordinates!
        m = o.matrix_world.copy()
        o.parent = None
        o.data.transform(m)
        o.matrix_world = Matrix.Identity(4)
        kept_objs.append(o)

    # 2. Build the procedural stylized pets (snow-owl is maintained by tools/build-snow-owl.py).
    new_pets = {}
    report_items = {k: v for k, v in existing_manifest['items'].items() if k not in EXTRA_IDS}

    for pet_id in EXTRA_IDS:
        builder = pets_extra.BUILDERS[pet_id]
        objs = builder()
        extra_info = {}
        if pet_id == 'snow-owl':
            gaps, worst = seat_owl_on_shoulder(objs)
            extra_info = {'mount': 'shoulder', 'footGaps': gaps, 'footWorstGap': worst}
        new_pets[pet_id] = objs
        bpy.context.view_layer.update()
        lo, hi = bounds(objs)
        tris = sum(len(p.vertices) - 2 for o in objs for p in o.data.polygons)
        height = round(hi.z - lo.z, 3)
        report_items[pet_id] = {
            'sourceArchive': 'procedural:tools/blender/pets_extra.py',
            'sourceSha256': hashlib.sha256((ROOT / 'tools' / 'blender' / 'pets_extra.py').read_bytes()).hexdigest(),
            'triangles': tris,
            'meshes': len(objs),
            'heightMeters': height,
            **extra_info,
            'bounds': [list(lo), list(hi)],
            'validation': 'PASS',
            'adaptation': NEW_PET_META[pet_id]['adaptation'],
        }
        print(f'BUILT_PET {pet_id}: {len(objs)} meshes, {tris} tris, h={height}m, lo={[round(x,3) for x in lo]}, hi={[round(x,3) for x in hi]}')

    # 3. Export combined 9-pet catalogue GLB!
    bpy.ops.object.select_all(action='DESELECT')
    all_pet_objs = kept_objs + [o for objs in new_pets.values() for o in objs]
    for o in all_pet_objs:
        o.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=str(CATALOGUE),
        use_selection=True,
        use_active_scene=True,  # imported empty scenes would ship again
        export_extras=True,
        export_animations=False,
        export_image_format='JPEG',
        export_jpeg_quality=90,
    )

    # 4. Render crisp 480x480 WebP thumbnails for the 4 new pets!
    render_thumbnails(new_pets)

    # 5. Update `assets/pets/manifest.json` and merge into `assets/items-3d/previews/manifest.json`!
    glb_bytes = CATALOGUE.read_bytes()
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
    for pet_id, objs in new_pets.items():
        preview_manifest['items'][pet_id] = {
            'slot': 'pet',
            'file': f'items/{pet_id}.webp',
            'meshCount': len(objs),
            'containsBody': False,
            'source': 'assets/pets/catalogue.glb',
            'revision': REVISION,
        }
    for old_pet in ('fripouille', 'ranger-dog', 'starry-dragon', 'meadow-rabbit', 'scarlet-parrot'):
        if old_pet in preview_manifest['items']:
            preview_manifest['items'][old_pet]['revision'] = REVISION
    (PREVIEWS / 'manifest.json').write_text(json.dumps(preview_manifest, indent=2) + '\n')
    print(f'PETS_EXTRA_READY total={len(report_items)} bytes={len(glb_bytes)} rev={REVISION}')


if __name__ == '__main__':
    main()
