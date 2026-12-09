"""Build the sculpted Snowy Owl (`snow-owl`) shoulder companion from `owl-sculpt.zip`,
bake high-to-low AO/curvature/normal detail and hand-crafted painterly snowy owl
textures, seat the talons cleanly on the hero's left shoulder, update
`assets/pets/catalogue.glb`, render `assets/items-3d/previews/items/snow-owl.webp`,
and sync manifests.

Run:
  flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
    --python-exit-code 1 --python "$PWD/tools/build-snow-owl.py" -- \
    /home/motmot3000/Téléchargements/owl-sculpt.zip

Pass `--preview-dir /path/to/dir --preview-only` to render diagnostic views
without overwriting shipped assets yet.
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
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'assets' / 'pets'
PREVIEWS = ROOT / 'assets' / 'items-3d' / 'previews'
CATALOGUE = OUT / 'catalogue.glb'
MANIFEST = OUT / 'manifest.json'
REVISION = 'pets-v12'

DEFAULT_ARCHIVE = Path('/home/motmot3000/Téléchargements/owl-sculpt.zip')
TEX_SIZE = 640
AUX_TEX_SIZE = 320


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


def import_and_clean_owl_high(archive: Path, temp_dir: Path):
    """Import owl.fbx, drop the branch/stick island, repair micro-holes, return high-poly obj."""
    dest = temp_dir / 'owl'
    extract_archive(archive, dest)
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.fbx(filepath=str(dest / 'source' / 'owl.fbx'))
    imported = set(bpy.context.scene.objects) - before
    meshes = [o for o in imported if o.type == 'MESH']
    assert len(meshes) == 1, f'Expected 1 mesh in owl.fbx, got {len(meshes)}'
    obj = meshes[0]
    for other in imported - {obj}:
        bpy.data.objects.remove(other, do_unlink=True)

    # Bake import transform so coordinates are Z-up meters, facing -Y.
    obj.data.transform(obj.matrix_world)
    obj.matrix_world = Matrix.Identity(4)
    me = obj.data

    # Identify connected vertex islands; largest = owl, smaller = branch/stick underneath.
    adj = [set() for _ in range(len(me.vertices))]
    for edge in me.edges:
        a, b = edge.vertices
        adj[a].add(b)
        adj[b].add(a)
    seen = [False] * len(me.vertices)
    islands = []
    for i in range(len(me.vertices)):
        if seen[i]:
            continue
        stack = [i]
        seen[i] = True
        comp = []
        while stack:
            u = stack.pop()
            comp.append(u)
            for w in adj[u]:
                if not seen[w]:
                    seen[w] = True
                    stack.append(w)
        islands.append(comp)
    islands.sort(key=len, reverse=True)
    assert len(islands) >= 2, f'Expected owl + branch islands, got {len(islands)}'
    drop_verts = {i for comp in islands[1:] for i in comp}
    print(f'OWL_ISLANDS kept={len(islands[0])} verts, removed_branch={len(drop_verts)} verts')

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.verts[i] for i in drop_verts], context='VERTS')
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.00004)
    bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()

    for p in me.polygons:
        p.use_smooth = True
    obj.name = 'owl_high'
    obj.data.name = 'owl_high'
    return obj


def build_low_poly_with_uv(owl_high):
    """Decimate owl_high symmetrically under the 22k-tri budget while preserving
    high detail on the face (eyes, beak) and toes/claws, then generate clean UVs.
    """
    owl_low = owl_high.copy()
    owl_low.data = owl_high.data.copy()
    owl_low.name = 'owl_low'
    owl_low.data.name = 'owl_low'
    bpy.context.scene.collection.objects.link(owl_low)

    # Vertex groups:
    # - `feet`: smooth blend along ankle/tarsus so feet seat smoothly while staying rigid!
    # - `foot_L`, `foot_R`: cleanly separate left (+X) and right (-X) foot+leg columns.
    # - `detail_protect`: high-priority geometry (eyes, beak, toes/claws) spared during decimation.
    feet_vg = owl_low.vertex_groups.new(name='feet')
    sole_vg = owl_low.vertex_groups.new(name='sole')
    protect_vg = owl_low.vertex_groups.new(name='detail_protect')

    for v in owl_low.data.vertices:
        p = v.co
        ax = abs(p.x)
        # Strict bare leg & foot column: centered at |x|≈0.0132, y<0.0155, excluding wing tips!
        in_leg_col = (
            p.y < 0.0152
            and p.z < -0.064
            and (p.z < -0.077 or (0.003 < ax < 0.022 and p.y < 0.011))
        )
        if in_leg_col:
            # Smooth vertical transition from thigh feather cuff (-0.064 -> 0.0) to full bare ankle (-0.075 -> 1.0)
            w = 1.0 if p.z <= -0.075 else (-0.064 - p.z) / 0.011
            feet_vg.add([v.index], max(0.0, min(1.0, w)), 'REPLACE')
            if p.z < -0.082:
                sole_vg.add([v.index], 1.0, 'REPLACE')
            if p.z < -0.076:
                protect_vg.add([v.index], 1.0, 'REPLACE')
        # Protect eyes, brow & beak for ultra-crisp silhouette and texture projection.
        if p.y < -0.004 and ax < 0.015 and -0.018 < p.z < 0.004:
            protect_vg.add([v.index], 1.0, 'REPLACE')

    bpy.ops.object.select_all(action='DESELECT')
    owl_low.select_set(True)
    bpy.context.view_layer.objects.active = owl_low
    dec = owl_low.modifiers.new('Owl budget', 'DECIMATE')
    dec.decimate_type = 'COLLAPSE'
    dec.ratio = 0.140
    dec.vertex_group = 'detail_protect'
    dec.invert_vertex_group = True
    dec.vertex_group_factor = 0.35
    dec.use_symmetry = True
    dec.symmetry_axis = 'X'
    dec.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier=dec.name)

    bm = bmesh.new()
    bm.from_mesh(owl_low.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.00005)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(owl_low.data)
    bm.free()
    for p in owl_low.data.polygons:
        p.use_smooth = True

    tris = sum(len(p.vertices) - 2 for p in owl_low.data.polygons)
    print(f'OWL_LOW verts={len(owl_low.data.vertices)} tris={tris}')

    bpy.ops.object.select_all(action='DESELECT')
    owl_low.select_set(True)
    bpy.context.view_layer.objects.active = owl_low
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(
        angle_limit=math.radians(82.0),
        island_margin=0.012,
        area_weight=0.0,
        correct_aspect=True,
        scale_to_bounds=True,
    )
    bpy.ops.object.mode_set(mode='OBJECT')
    return owl_low


def _make_bake_target_mat(name, image):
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


def _bake_emit_from_high(owl_high, owl_low, high_mat, img_name, size=TEX_SIZE, samples=1):
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = samples
    scene.cycles.use_denoising = False

    img = bpy.data.images.new(img_name, width=size, height=size, alpha=True, float_buffer=True)
    img.colorspace_settings.name = 'Non-Color'
    low_mat = _make_bake_target_mat(f'BakeTarget_{img_name}', img)

    owl_high.data.materials.clear()
    owl_high.data.materials.append(high_mat)
    owl_low.data.materials.clear()
    owl_low.data.materials.append(low_mat)

    bpy.ops.object.select_all(action='DESELECT')
    owl_high.select_set(True)
    owl_low.select_set(True)
    bpy.context.view_layer.objects.active = owl_low

    # Tight cage_extrusion/max_ray_distance avoids wing-to-chest ray bleed speckles!
    bpy.ops.object.bake(
        type='EMIT',
        use_selected_to_active=True,
        cage_extrusion=0.0012,
        max_ray_distance=0.0035,
        margin=16,
        margin_type='EXTEND',
    )
    arr = np.array(img.pixels[:], dtype=np.float32).reshape(size, size, 4)
    return img, arr


def bake_highpoly_maps(owl_high, owl_low):
    """Bake 4 high-to-low maps: raw 3D position, object normal, AO/curvature, tangent normal."""
    lo, hi = bounds([owl_high])
    span = hi - lo

    # 1. Normalized raw 3D position map
    pos_mat = bpy.data.materials.new('HighPos')
    pos_mat.use_nodes = True
    nt = pos_mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    emit = nt.nodes.new('ShaderNodeEmission')
    geom = nt.nodes.new('ShaderNodeNewGeometry')
    sub = nt.nodes.new('ShaderNodeVectorMath')
    sub.operation = 'SUBTRACT'
    sub.inputs[1].default_value = (lo.x, lo.y, lo.z)
    div = nt.nodes.new('ShaderNodeVectorMath')
    div.operation = 'DIVIDE'
    div.inputs[1].default_value = (span.x, span.y, span.z)
    nt.links.new(geom.outputs['Position'], sub.inputs[0])
    nt.links.new(sub.outputs['Vector'], div.inputs[0])
    nt.links.new(div.outputs['Vector'], emit.inputs['Color'])
    nt.links.new(emit.outputs['Emission'], out.inputs['Surface'])
    _, pos_norm = _bake_emit_from_high(owl_high, owl_low, pos_mat, 'owl_pos', samples=1)
    pos = np.empty((TEX_SIZE, TEX_SIZE, 3), dtype=np.float32)
    pos[..., 0] = pos_norm[..., 0] * span.x + lo.x
    pos[..., 1] = pos_norm[..., 1] * span.y + lo.y
    pos[..., 2] = pos_norm[..., 2] * span.z + lo.z

    # 2. High-poly Object Normal map
    nrm_mat = bpy.data.materials.new('HighNrm')
    nrm_mat.use_nodes = True
    nt = nrm_mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    emit = nt.nodes.new('ShaderNodeEmission')
    geom = nt.nodes.new('ShaderNodeNewGeometry')
    ma = nt.nodes.new('ShaderNodeVectorMath')
    ma.operation = 'MULTIPLY_ADD'
    ma.inputs[1].default_value = (0.5, 0.5, 0.5)
    ma.inputs[2].default_value = (0.5, 0.5, 0.5)
    nt.links.new(geom.outputs['Normal'], ma.inputs[0])
    nt.links.new(ma.outputs['Vector'], emit.inputs['Color'])
    nt.links.new(emit.outputs['Emission'], out.inputs['Surface'])
    _, nrm_enc = _bake_emit_from_high(owl_high, owl_low, nrm_mat, 'owl_nrm', samples=1)
    nrm = nrm_enc[..., :3] * 2.0 - 1.0
    nrm_len = np.linalg.norm(nrm, axis=-1, keepdims=True)
    nrm = np.where(nrm_len > 1e-4, nrm / np.maximum(nrm_len, 1e-4), np.array([0, -1, 0], dtype=np.float32))

    # 3. High-poly AO (fine crevice in R, broad form in G) + Pointiness (curvature in B)
    ao_mat = bpy.data.materials.new('HighAO')
    ao_mat.use_nodes = True
    nt = ao_mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    emit = nt.nodes.new('ShaderNodeEmission')
    comb = nt.nodes.new('ShaderNodeCombineColor')
    ao_fine = nt.nodes.new('ShaderNodeAmbientOcclusion')
    ao_fine.samples = 16
    ao_fine.inputs['Distance'].default_value = 0.0055
    ao_broad = nt.nodes.new('ShaderNodeAmbientOcclusion')
    ao_broad.samples = 16
    ao_broad.inputs['Distance'].default_value = 0.024
    geom = nt.nodes.new('ShaderNodeNewGeometry')
    nt.links.new(ao_fine.outputs['AO'], comb.inputs['Red'])
    nt.links.new(ao_broad.outputs['AO'], comb.inputs['Green'])
    nt.links.new(geom.outputs['Pointiness'], comb.inputs['Blue'])
    nt.links.new(comb.outputs['Color'], emit.inputs['Color'])
    nt.links.new(emit.outputs['Emission'], out.inputs['Surface'])
    _, ao_pack = _bake_emit_from_high(owl_high, owl_low, ao_mat, 'owl_ao_cav', samples=8)

    # 4. Tangent-space Normal map from 91k-tri high-poly to low-poly
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 1
    tan_img = bpy.data.images.new('Pet / snow-owl / normal', width=AUX_TEX_SIZE, height=AUX_TEX_SIZE, alpha=False)
    tan_img.colorspace_settings.name = 'Non-Color'
    low_mat = _make_bake_target_mat('BakeTarget_TanNrm', tan_img)
    owl_high.data.materials.clear()
    owl_low.data.materials.clear()
    owl_low.data.materials.append(low_mat)
    bpy.ops.object.select_all(action='DESELECT')
    owl_high.select_set(True)
    owl_low.select_set(True)
    bpy.context.view_layer.objects.active = owl_low
    bpy.ops.object.bake(
        type='NORMAL',
        normal_space='TANGENT',
        use_selected_to_active=True,
        cage_extrusion=0.0012,
        max_ray_distance=0.0035,
        margin=8,
        margin_type='EXTEND',
    )
    tan_img.pack()
    print('BAKED_HIGHPOLY_MAPS pos + normal + ao/cavity + tangent_normal')
    return pos, nrm, ao_pack, tan_img


def smoothstep(edge0, edge1, x):
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def fbm_3d(x, y, z):
    """Deterministic lightweight 3D trigonometric fBm for organic feather mottling."""
    n = np.zeros_like(x)
    amp = 0.5
    freq = 160.0
    for k in range(4):
        n += amp * (
            np.sin(x * freq + np.cos(z * freq * 0.73 + k * 1.7) * 1.6)
            * np.cos(z * freq * 0.91 - np.sin(y * freq * 0.83 - k * 2.3) * 1.4)
        )
        freq *= 1.93
        amp *= 0.5
    return n


def paint_snow_owl_textures(pos, nrm, ao_pack):
    """Synthesize a crisp, hand-crafted painterly Snowy Owl Base Color & ORM texture
    in exact raw-sculpt 3D space (1024x1024).
    """
    x = pos[..., 0]
    y = pos[..., 1]
    z = pos[..., 2]
    ax = np.abs(x)
    nx, ny, nz = nrm[..., 0], nrm[..., 1], nrm[..., 2]

    ao_fine = np.clip(ao_pack[..., 0], 0.0, 1.0)
    ao_broad = np.clip(ao_pack[..., 1], 0.0, 1.0)
    pointiness = np.clip(ao_pack[..., 2], 0.0, 1.0)
    # Positive ridge = sculpted feather crest/edge; negative = groove between feathers.
    ridge = np.clip((pointiness - 0.50) * 14.0, -1.0, 1.0)
    valley = np.clip((0.50 - pointiness) * 12.0, 0.0, 1.0)

    # Organic fBm noise (symmetric in ax for natural bilateral plumage, with mild asymmetry!)
    org_sym = fbm_3d(ax, y, z)
    org_asym = fbm_3d(x * 0.75 + 0.013, y, z)
    org = 0.72 * org_sym + 0.28 * org_asym
    micro = 0.5 + 0.5 * np.sin(x * 1450.0 + np.cos(z * 880.0) * 1.3) * np.cos(z * 1120.0 + y * 540.0)

    def rgb(hex_c):
        h = hex_c.lstrip('#')
        return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)

    # Warm painterly Snowy Owl palette (harmonizes richly with golden eyes & medieval heroes!)
    C_SNOW_WARM = rgb('#F7F3EA')    # sunlit warm snow-ivory plumage
    C_SNOW_FACE = rgb('#FCF9F3')    # luminous snowy facial disc
    C_SNOW_COOL = rgb('#E3E6EE')    # soft pearl-dove belly/shadowed down
    C_SHADOW_COOL = rgb('#A8B0BE')  # cool slate-blue painter's crevice shadow
    C_TAUPE_SOFT = rgb('#9A938A')   # soft warm silver-taupe feather wash
    C_BAR_WARM = rgb('#5E5852')     # warm taupe-charcoal snowy-owl feather bar
    C_BAR_DARK = rgb('#343235')     # deep warm charcoal-slate barring & tips
    C_TUFT_TIP = rgb('#29282C')     # bold dark ear-tuft tips
    C_BEAK_BASE = rgb('#24272F')    # dark horn beak
    C_BEAK_RIDGE = rgb('#4D5462')   # dorsal horn sheen
    C_BEAK_TIP = rgb('#14161B')     # dark hooked tip
    C_LEG_OCHRE = rgb('#C4954D')    # warm golden-ochre bare tarsus & toes
    C_LEG_DARK = rgb('#7C5826')     # darker ochre knuckle/scale shadow
    C_TALON = rgb('#1C1E24')        # dark obsidian-horn claws
    C_EYE_RIM = rgb('#111318')      # crisp dark obsidian eyelid outline
    C_IRIS_OUT = rgb('#C85E08')     # rich burnt-amber outer iris
    C_IRIS_MID = rgb('#F8B81C')     # luminous golden iris
    C_IRIS_IN = rgb('#FFE868')      # sunlit inner gold ring
    C_PUPIL = rgb('#06070A')        # jet black glossy pupil
    C_GLINT = rgb('#FFFFFF')        # crisp white catchlight

    # Base snowy plumage with gentle warm-to-cool vertical & front-to-back shading.
    cool_t = smoothstep(-0.015, -0.075, z) * 0.40 + smoothstep(0.005, 0.032, y) * 0.25
    cool_t = np.clip(cool_t + (1.0 - nz) * 0.10, 0.0, 0.62)
    col = C_SNOW_WARM * (1.0 - cool_t[..., None]) + C_SNOW_COOL * cool_t[..., None]
    rough = np.full((TEX_SIZE, TEX_SIZE), 0.84, dtype=np.float32)

    def mix(base, target, mask):
        m = np.clip(mask, 0.0, 1.0)[..., None]
        return base * (1.0 - m) + target * m

    # ------------------------------------------------------------------
    # 1. FACIAL DISC & CHEEK RUFFLES (pure luminous cream + delicate frame)
    # ------------------------------------------------------------------
    face_r = np.sqrt(((ax / 0.0155) ** 2) + (((z + 0.0085) / 0.0120) ** 2))
    in_face = (1.0 - smoothstep(0.85, 1.08, face_r)) * smoothstep(-0.001, -0.009, y)
    col = mix(col, C_SNOW_FACE, in_face * 0.92)

    # Subtle warm taupe framing along the outer sculpted chin/cheek ruffle border
    disc_rim = (
        smoothstep(0.86, 0.98, face_r)
        * (1.0 - smoothstep(1.03, 1.18, face_r))
        * smoothstep(-0.002, -0.010, y)
        * smoothstep(0.001, -0.006, z)
    )
    ao_face = np.maximum(ao_fine, 0.38)
    col = mix(col, C_TAUPE_SOFT, disc_rim * (0.35 + 0.25 * (1.0 - ao_face)))

    # ------------------------------------------------------------------
    # 2. CROWN, NAPE & EAR TUFTS (AIGRETTES)
    # ------------------------------------------------------------------
    crown_mask = smoothstep(-0.002, 0.004, z) * (1.0 - smoothstep(0.009, 0.014, z))
    crown_back = smoothstep(-0.010, 0.005, y)
    # Staggered shingle-feather flecks across crown & nape (natural Snowy Owl speckles!)
    cr_row = (z + 0.002 * org) / 0.0026
    cr_ri = np.floor(cr_row)
    cr_rf = cr_row - cr_ri
    cr_col = (ax + 0.0012 * org) / 0.0030 + 0.5 * (cr_ri % 2.0)
    cr_cf = np.abs((cr_col - np.floor(cr_col)) - 0.5) * 2.0
    cr_arc = np.exp(-((cr_rf - (0.28 + 0.22 * cr_cf * cr_cf)) / 0.14) ** 2) * (1.0 - smoothstep(0.55, 0.92, cr_cf))
    crown_flecks = cr_arc * smoothstep(-0.22, 0.28, org) * crown_mask * (0.30 + 0.70 * crown_back)
    col = mix(col, C_BAR_WARM, crown_flecks * 0.62)

    # Ear tufts (z > +0.007, |x| > 0.0055): warm snowy base -> dramatic charcoal-slate tips!
    tuft_zone = smoothstep(0.006, 0.010, z) * smoothstep(0.0050, 0.0085, ax)
    tuft_grad = smoothstep(0.0085, 0.0180, z)
    tuft_inner = smoothstep(0.012, 0.007, ax) * smoothstep(0.003, -0.005, y) * (1.0 - smoothstep(0.015, 0.020, z))
    tuft_dark = tuft_zone * tuft_grad * (1.0 - 0.55 * tuft_inner)
    col = mix(col, C_BAR_WARM, tuft_zone * smoothstep(0.007, 0.013, z) * 0.42)
    col = mix(col, C_TUFT_TIP, tuft_dark * 0.90)

    # Sweeping brow ridge subtle upper feather edge leading cleanly into tufts
    brow_z = -0.0032 + 0.68 * ax
    brow_band = np.exp(-((z - (brow_z + 0.0024)) / 0.0017) ** 2) * smoothstep(-0.008, -0.013, y) * smoothstep(0.0045, 0.0115, ax)
    col = mix(col, C_TAUPE_SOFT, brow_band * 0.38)

    # ------------------------------------------------------------------
    # 3. CHEST & BELLY SCULPTED FEATHER SCALES (organic staggered Snowy Owl crescents!)
    # ------------------------------------------------------------------
    chest_zone = (
        smoothstep(-0.023, -0.032, z)
        * (1.0 - smoothstep(-0.060, -0.070, z))
        * smoothstep(0.004, -0.008, y)
        * (1.0 - smoothstep(0.015, 0.022, ax))
    )
    # Staggered brick-row feather crescents warped gently by fBm, hugging sculpted feather ledges!
    ch_row = (z + 0.0018 * org) / 0.0046
    ch_ri = np.floor(ch_row)
    ch_rf = ch_row - ch_ri
    ch_col = (x + 0.0015 * org) / 0.0068 + 0.5 * (ch_ri % 2.0)
    ch_cf = np.abs((ch_col - np.floor(ch_col)) - 0.5) * 2.0
    # Thin curved U-crescent at bottom lip of each staggered feather
    ch_arc = np.exp(-((ch_rf - (0.24 + 0.24 * ch_cf * ch_cf)) / 0.13) ** 2) * (1.0 - smoothstep(0.55, 0.94, ch_cf))
    flank_weight = 0.22 + 0.78 * smoothstep(0.004, 0.017, ax)
    chest_bars = ch_arc * (0.55 + 0.45 * (1.0 - ao_fine)) * smoothstep(-0.32, 0.25, org) * chest_zone * flank_weight
    col = mix(col, C_TAUPE_SOFT, chest_zone * (1.0 - ao_fine) * 0.32)
    col = mix(col, C_BAR_WARM, chest_bars * 0.62)

    # ------------------------------------------------------------------
    # 4. FOLDED WINGS & BACK / MANTLE (staggered hand-painted Snowy Owl feather crescents!)
    # ------------------------------------------------------------------
    wing_side = smoothstep(0.013, 0.020, ax) * smoothstep(-0.016, -0.024, z) * (1.0 - smoothstep(-0.078, -0.084, z))
    back_mantle = smoothstep(0.002, 0.012, y) * smoothstep(-0.010, -0.020, z) * (1.0 - smoothstep(-0.060, -0.072, z))
    wing_back = np.maximum(wing_side, back_mantle)

    # Subtle warm silver-taupe mantle wash so back/wings have warm painterly contrast against snowy face
    col = mix(col, C_TAUPE_SOFT, wing_back * (0.10 + 0.18 * (1.0 - ao_fine)))

    # Wrap an angular/arc coordinate around the back & wings (theta around bird spine!)
    # so staggered feather shingles flow naturally around the rounded sides AND across the back!
    theta = np.arctan2(ax, np.maximum(y - 0.002, -0.015))
    # Row coordinate slopes slightly downward from shoulders toward wingtips & tail
    wb_row = (z - 0.22 * y + 0.0022 * org) / 0.0052
    wb_ri = np.floor(wb_row)
    wb_rf = wb_row - wb_ri
    # Staggered feather columns (offset 0.5 every alternating row -> authentic bird plumage!)
    wb_col = (theta * 0.024 + 0.0018 * org) / 0.0072 + 0.5 * (wb_ri % 2.0)
    wb_cf = np.abs((wb_col - np.floor(wb_col)) - 0.5) * 2.0
    # Curved crescent bar hugging the bottom edge of each individual staggered feather!
    wb_crescent = (
        np.exp(-((wb_rf - (0.26 + 0.26 * wb_cf * wb_cf)) / 0.145) ** 2)
        * (1.0 - smoothstep(0.58, 0.94, wb_cf))
    )
    # Organic variation so some feathers carry crisp dark bars, some softer warm-taupe bars, some pure snow!
    feather_presence = smoothstep(-0.38, 0.28, org + 0.30 * (1.0 - ao_fine) + 0.22 * smoothstep(0.05, -0.40, nz))
    wing_depth = 0.52 + 0.48 * smoothstep(-0.018, -0.058, z)
    bar_strength = wb_crescent * feather_presence * wing_back * wing_depth
    col = mix(col, C_BAR_WARM, bar_strength * 0.78)
    col = mix(col, C_BAR_DARK, smoothstep(0.32, 0.72, bar_strength) * 0.74)

    # Folded primary flight feather tips at bottom-rear of wings (clean dark slate-charcoal tips)
    primary_tips = (
        smoothstep(-0.056, -0.066, z)
        * (1.0 - smoothstep(-0.079, -0.085, z))
        * smoothstep(0.010, 0.016, ax)
        * smoothstep(-0.001, 0.008, y)
    )
    tip_grad = smoothstep(-0.060, -0.075, z)
    col = mix(col, C_BAR_WARM, primary_tips * (0.32 + 0.28 * tip_grad))
    col = mix(col, C_BAR_DARK, primary_tips * (0.35 + 0.52 * tip_grad) * (0.65 + 0.35 * (1.0 - ao_fine)))

    # ------------------------------------------------------------------
    # 5. TAIL FEATHERS (y > 0.016, z < -0.052) — snowy white + 3 crisp dark bands!
    # ------------------------------------------------------------------
    tail_zone = smoothstep(0.015, 0.022, y) * smoothstep(-0.052, -0.060, z) * (1.0 - smoothstep(0.013, 0.020, ax))
    tail_t = ((y - 0.018) * 0.62 + (-0.055 - z) * 0.78) / 0.048
    # Slight V-chevron curve matching natural bird tail barring
    tail_t_v = tail_t - 0.14 * (ax / 0.014) ** 2
    tail_bars = (
        np.exp(-((tail_t_v - 0.28) / 0.060) ** 2)
        + np.exp(-((tail_t_v - 0.56) / 0.060) ** 2)
        + np.exp(-((tail_t_v - 0.84) / 0.080) ** 2)
    )
    tail_bars = np.clip(tail_bars, 0.0, 1.0) * tail_zone
    col = mix(col, C_SNOW_WARM, tail_zone * 0.50)
    col = mix(col, C_BAR_DARK, tail_bars * 0.82)

    # ------------------------------------------------------------------
    # 6. FEATHERED ANKLE CUFF -> BARE SCALY LEGS, TOES & SHARP DARK TALONS
    # ------------------------------------------------------------------
    # Exact feathered ankle cuff ends cleanly at z = -0.0752!
    # Restrict strictly to the two leg/foot columns so wing tips (|x|>0.021 at z≈-0.075) stay 100% feathered!
    dx_foot = ax - 0.0132
    dy_foot = y - 0.0005
    r_toe = np.sqrt(dx_foot * dx_foot + dy_foot * dy_foot)
    # Tight cylinder at cuff (r < 0.0068), expanding smoothly to full toe span below z = -0.079!
    allowed_r = 0.0068 + 0.0110 * smoothstep(-0.0765, -0.0820, z)
    in_leg_cyl = (1.0 - smoothstep(allowed_r - 0.0012, allowed_r + 0.0012, r_toe)) * (1.0 - smoothstep(0.0135, 0.0158, y))
    cuff_z = -0.0752 + 0.0008 * np.cos(ax * 1300.0 + y * 800.0)
    bare_leg = smoothstep(cuff_z + 0.0008, cuff_z - 0.0010, z) * in_leg_cyl

    leg_shade = np.clip(0.38 * (1.0 - ao_fine) + 0.28 * (1.0 - nz) * 0.5 + 0.12 * micro, 0.0, 0.72)
    leg_col = C_LEG_OCHRE * (1.0 - leg_shade[..., None]) + C_LEG_DARK * leg_shade[..., None]
    col = mix(col, leg_col, bare_leg)
    rough = rough * (1.0 - bare_leg) + 0.62 * bare_leg

    # Dark curved talon tips at the tips of ALL 4 toes (front-middle, outer, inner, and rear)!
    front_claws = smoothstep(-0.0862, -0.0890, z) * smoothstep(0.0055, 0.0082, r_toe)
    outer_claws = smoothstep(0.0088, 0.0112, r_toe) * smoothstep(-0.0825, -0.0860, z)
    inner_claws = (1.0 - smoothstep(0.0055, 0.0076, ax)) * smoothstep(-0.002, -0.006, y) * smoothstep(-0.0820, -0.0852, z)
    rear_claws = smoothstep(0.0085, 0.0112, y) * smoothstep(-0.0835, -0.0870, z)
    claw_mask = np.clip(np.maximum(np.maximum(front_claws, outer_claws), np.maximum(inner_claws, rear_claws)), 0.0, 1.0) * bare_leg
    col = mix(col, C_TALON, claw_mask * 0.96)
    rough = rough * (1.0 - claw_mask) + 0.34 * claw_mask

    # ------------------------------------------------------------------
    # 7. PAINTERLY SCULPTED AO + MICRO-FEATHER TEXTURE
    # ------------------------------------------------------------------
    plumage_mask = 1.0 - bare_leg
    col = col * (1.0 + ((micro - 0.5) * 0.040 * plumage_mask)[..., None])
    ridge_hi = np.clip(ridge, 0.0, 1.0) * 0.040 * plumage_mask
    col = np.clip(col + ridge_hi[..., None], 0.0, 1.0)

    # Keep micro-folds inside the bright facial disc soft (prevents tiny dark crease hairs on cheek)
    ao_fine_clean = ao_fine * (1.0 - in_face) + np.maximum(ao_fine, 0.38) * in_face
    ao_combined = np.clip(0.55 * ao_fine_clean + 0.45 * ao_broad, 0.0, 1.0)
    shadow_strength = np.clip((1.0 - ao_combined) * 0.56, 0.0, 0.52) * plumage_mask
    shadow_tint = C_SHADOW_COOL * 0.72 + col * 0.28
    col = mix(col, col * shadow_tint, shadow_strength)

    # ------------------------------------------------------------------
    # 8. BEAK (exact protruding sculpted blade at x≈0, z in [-0.0168, -0.0056])
    # ------------------------------------------------------------------
    beak_t = np.clip((-0.0058 - z) / 0.0110, 0.0, 1.0)
    beak_hw = 0.0027 * (1.0 - 0.72 * (beak_t ** 1.35))
    beak_y_min = -0.0150 - 0.0014 * np.sin(beak_t * math.pi)
    beak_mask = (
        (1.0 - smoothstep(beak_hw * 0.82, beak_hw * 1.15, ax))
        * smoothstep(-0.0054, -0.0064, z)
        * (1.0 - smoothstep(-0.0160, -0.0172, z))
        * smoothstep(beak_y_min + 0.0007, beak_y_min - 0.0006, y)
    )
    ridge_beak = (1.0 - smoothstep(0.0003, 0.0016, ax)) * (1.0 - smoothstep(0.55, 0.88, beak_t))
    beak_col = mix(C_BEAK_BASE, C_BEAK_RIDGE, ridge_beak * 0.65)
    beak_col = mix(beak_col, C_BEAK_TIP, smoothstep(0.55, 0.95, beak_t) * 0.85)
    col = mix(col, beak_col, beak_mask)
    rough = rough * (1.0 - beak_mask) + 0.36 * beak_mask

    # ------------------------------------------------------------------
    # 9. LUMINOUS GOLDEN-AMBER EYES (crisp jet-black pupils + clean off-center catchlights!)
    # ------------------------------------------------------------------
    eye_cx = 0.0068
    eye_cz = -0.0047
    ex = ax - eye_cx
    ez = z - eye_cz
    er = np.sqrt((ex / 0.00345) ** 2 + (ez / 0.00325) ** 2)

    brow_cut = -0.0036 + 0.62 * ax
    under_brow = 1.0 - smoothstep(brow_cut - 0.0005, brow_cut + 0.0007, z)
    in_socket = (
        smoothstep(-0.0144, -0.0124, y)
        * smoothstep(0.002, -0.007, y)
        * smoothstep(-0.05, -0.35, ny)
        * (1.0 - beak_mask)
    )

    eye_rim_mask = (1.0 - smoothstep(0.94, 1.16, er)) * in_socket * (1.0 - smoothstep(brow_cut + 0.0002, brow_cut + 0.0013, z))
    brow_lash = (
        (1.0 - smoothstep(0.85, 1.15, er))
        * smoothstep(brow_cut - 0.0013, brow_cut - 0.0001, z)
        * (1.0 - smoothstep(brow_cut + 0.0004, brow_cut + 0.0013, z))
        * in_socket
    )

    iris_mask = (1.0 - smoothstep(0.80, 0.92, er)) * in_socket * under_brow
    ang = np.arctan2(ez, ex)
    iris_fibers = 0.5 + 0.5 * np.sin(ang * 22.0 + np.sin(er * 12.0) * 1.5)
    iris_t = np.clip(er / 0.85, 0.0, 1.0)
    iris_col = mix(C_IRIS_IN, C_IRIS_MID, smoothstep(0.28, 0.65, iris_t))
    iris_col = mix(iris_col, C_IRIS_OUT, smoothstep(0.62, 0.92, iris_t))
    iris_col = np.clip(iris_col * (0.94 + 0.12 * iris_fibers[..., None]), 0.0, 1.0)
    top_eye_sh = smoothstep(brow_cut - 0.0016, brow_cut - 0.0001, z) * 0.30
    iris_col = iris_col * (1.0 - top_eye_sh[..., None])

    # Crisp centered jet-black pupil (slightly forward-looking, symmetrical on both eyes!)
    px_off = ax - 0.0067
    pz_off = z - (-0.0049)
    pr = np.sqrt((px_off / 0.00138) ** 2 + (pz_off / 0.00145) ** 2)
    pupil_mask = (1.0 - smoothstep(0.84, 1.04, pr)) * iris_mask

    # Crisp twin white catchlights sitting cleanly on the upper-left iris/pupil rim (NEVER washing out pupil!)
    # Use world-consistent upper-left (-X, +Z) offset relative to EACH eye center:
    # Left eye center is +eye_cx, right eye center is -eye_cx!
    eye_sx = np.where(x >= 0.0, x - eye_cx, x + eye_cx)
    g1 = np.sqrt(((eye_sx + 0.00105) / 0.00048) ** 2 + ((ez - 0.00072) / 0.00048) ** 2)
    g2 = np.sqrt(((eye_sx - 0.00105) / 0.00026) ** 2 + ((ez + 0.00078) / 0.00026) ** 2)
    glint_mask = np.clip((1.0 - smoothstep(0.65, 1.02, g1)) + (1.0 - smoothstep(0.65, 1.02, g2)), 0.0, 1.0) * iris_mask

    col = mix(col, C_EYE_RIM, np.maximum(eye_rim_mask, brow_lash))
    col = mix(col, iris_col, iris_mask)
    col = mix(col, C_PUPIL, pupil_mask)
    col = mix(col, C_GLINT, glint_mask)
    rough = rough * (1.0 - eye_rim_mask) + 0.10 * eye_rim_mask

    col = np.clip(col, 0.0, 1.0)
    rgba = np.ones((TEX_SIZE, TEX_SIZE, 4), dtype=np.float32)
    rgba[..., :3] = col
    albedo_img = bpy.data.images.new('Pet / snow-owl / painted snowy plumage', width=TEX_SIZE, height=TEX_SIZE, alpha=False)
    albedo_img.colorspace_settings.name = 'sRGB'
    albedo_img.pixels.foreach_set(rgba.ravel())
    albedo_img.update()
    albedo_img.pack()

    orm = np.zeros((TEX_SIZE, TEX_SIZE, 4), dtype=np.float32)
    orm[..., 0] = 1.0
    orm[..., 1] = np.clip(rough, 0.05, 0.98)
    orm[..., 2] = 0.0
    orm[..., 3] = 1.0
    rough_img = bpy.data.images.new('Pet / snow-owl / roughness', width=TEX_SIZE, height=TEX_SIZE, alpha=False)
    rough_img.colorspace_settings.name = 'Non-Color'
    rough_img.pixels.foreach_set(orm.ravel())
    rough_img.scale(256, 256)
    rough_img.update()
    rough_img.pack()
    return albedo_img, rough_img


def make_owl_material(albedo_img, rough_img, normal_img):
    """Single glTF-clean Principled BSDF material with Base Color, Roughness and Normal map."""
    mat = bpy.data.materials.new('Pet / snow-owl / painted snowy plumage')
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Metallic'].default_value = 0.0

    tex_col = nt.nodes.new('ShaderNodeTexImage')
    tex_col.image = albedo_img
    nt.links.new(tex_col.outputs['Color'], bsdf.inputs['Base Color'])

    tex_orm = nt.nodes.new('ShaderNodeTexImage')
    tex_orm.image = rough_img
    sep = nt.nodes.new('ShaderNodeSeparateColor')
    nt.links.new(tex_orm.outputs['Color'], sep.inputs['Color'])
    nt.links.new(sep.outputs['Green'], bsdf.inputs['Roughness'])

    tex_nrm = nt.nodes.new('ShaderNodeTexImage')
    tex_nrm.image = normal_img
    nmap = nt.nodes.new('ShaderNodeNormalMap')
    nmap.inputs['Strength'].default_value = 0.85
    nt.links.new(tex_nrm.outputs['Color'], nmap.inputs['Color'])
    nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
    return mat


# ------------------------------------------------------------------ Shoulder seating

def load_hero_shoulder_bvhs(keep_objects=False):
    """Import character-stylized/catalogue.glb ONCE, returning BVHs for starter + core
    reference outfits (and optionally keeping the imported objects for diagnostic renders).
    """
    ref_outfits = {
        'starter', 'vocab-ranger', 'grammar-mage', 'honor-knight',
        'healer', 'alchemist', 'bard', 'black-mage', 'cartographer',
        'horse-keeper', 'story-keeper',
    }
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(ROOT / 'assets' / 'character-stylized' / 'catalogue.glb'))
    bpy.context.view_layer.update()
    imported = list(set(bpy.data.objects) - before)

    ref_v, ref_p = [], []
    st_v, st_p = [], []
    rg_v, rg_p = [], []
    for obj in imported:
        if obj.type != 'MESH':
            continue
        slot = obj.get('shop_slot')
        sid = obj.get('shop_id')
        m = obj.matrix_world
        if slot in ('persona', 'core') or (slot == 'outfit' and sid in ref_outfits):
            base = len(ref_v)
            ref_v.extend(m @ v.co for v in obj.data.vertices)
            ref_p.extend(
                [[base + i for i in p.vertices] for p in obj.data.polygons
                 if min((m @ obj.data.vertices[i].co).z for i in p.vertices) < 1.45]
            )
        if slot in ('persona', 'core') or (slot == 'outfit' and sid == 'starter'):
            base = len(st_v)
            st_v.extend(m @ v.co for v in obj.data.vertices)
            st_p.extend(
                [[base + i for i in p.vertices] for p in obj.data.polygons
                 if min((m @ obj.data.vertices[i].co).z for i in p.vertices) < 1.45]
            )
        if slot in ('persona', 'core') or (slot == 'outfit' and sid == 'vocab-ranger'):
            base = len(rg_v)
            rg_v.extend(m @ v.co for v in obj.data.vertices)
            rg_p.extend(
                [[base + i for i in p.vertices] for p in obj.data.polygons
                 if min((m @ obj.data.vertices[i].co).z for i in p.vertices) < 1.45]
            )
    if not keep_objects:
        for obj in imported:
            bpy.data.objects.remove(obj, do_unlink=True)
        imported = []
    return (
        BVHTree.FromPolygons(ref_v, ref_p),
        BVHTree.FromPolygons(st_v, st_p),
        BVHTree.FromPolygons(rg_v, rg_p),
        imported,
    )


def place_and_seat_owl(body, bvh_ref, bvh_starter, bvh_ranger, anchor=(0.180, -0.008, 1.404), target_height=0.270, yaw_deg=-5.0):
    """Scale, stand UPRIGHT on the hero's left shoulder, and seat BOTH feet smoothly
    WITHOUT crushing/spiking the toes or tilting the owl's spine sideways!
    """
    lo, hi = bounds([body])
    legs_idx = body.vertex_groups['feet'].index
    sole_idx = body.vertex_groups['sole'].index

    def weight(v, idx):
        return next((e.weight for e in v.groups if e.group == idx), 0.0)

    # Compute perch center from foot vertices (bottom of toes).
    foot_pts = [v.co for v in body.data.vertices if weight(v, sole_idx) > 0.5]
    perch_x = sum(p.x for p in foot_pts) / len(foot_pts)
    perch_y = sum(p.y for p in foot_pts) / len(foot_pts)
    # Use foot-arch/pad z (slightly above lowest downward claw tip) as perch reference!
    z_sorted = sorted(p.z for p in foot_pts)
    perch_z = z_sorted[int(len(z_sorted) * 0.20)]

    factor = target_height / (hi.z - z_sorted[0])
    perch = Vector((perch_x, perch_y, perch_z))
    shoulder = Vector(anchor)

    # Stand proudly UPRIGHT (only tiny 2.5 deg natural poise, NEVER leaning 20 deg!).
    body.data.transform(
        Matrix.Translation(shoulder)
        @ Matrix.Rotation(math.radians(yaw_deg), 4, 'Z')
        @ Matrix.Rotation(math.radians(2.5), 4, 'Y')
        @ Matrix.Scale(factor, 4)
        @ Matrix.Translation(-perch)
    )
    body.data.update()

    def cast(co, tree):
        hit = tree.ray_cast(Vector((co.x, co.y, 1.52)), Vector((0, 0, -1)), 0.45)[0]
        return hit if hit is not None and hit.z > 1.30 else None

    # Target shoulder height = 82% starter + 18% ranger (~1.4 mm above starter):
    # claws grip firmly ON starter/shirt shoulders (zero hover!) AND remain crisp on capes & armor!
    def target_z(co):
        h_st = cast(co, bvh_starter)
        h_rg = cast(co, bvh_ranger)
        if h_st is not None and h_rg is not None:
            return 0.82 * h_st.z + 0.18 * h_rg.z
        if h_st is not None:
            return h_st.z
        if h_rg is not None:
            return h_rg.z
        return None

    sole_verts = [v for v in body.data.vertices if weight(v, sole_idx) > 0.5]
    split_x = sum(v.co.x for v in sole_verts) / len(sole_verts)

    def is_inner(v):
        return v.co.x < split_x

    # Narrow stance gently on the outer foot (like scarlet-parrot) so the bigger owl's outer
    # talons step onto the top plateau of the shoulder instead of hanging off the deltoid drop!
    stance = 0.009
    for v in body.data.vertices:
        w = weight(v, legs_idx)
        if w > 0.0 and not is_inner(v):
            v.co.x -= stance * w
    split_x -= stance * 0.5

    # 1. Whole-body vertical placement: place inner foot base right onto shoulder surface.
    inner_hits = []
    outer_hits = []
    for v in sole_verts:
        tz = target_z(v.co)
        if tz is not None:
            (inner_hits if is_inner(v) else outer_hits).append((v.co.z - tz, v))
    assert inner_hits and outer_hits, 'Owl feet missed the shoulder!'
    # Align the 15th-percentile lowest toe points (the gripping claws) to sink 1.5 mm into target_z
    # so toes rest ON TOP of the shoulder instead of sinking their ankles into the fabric!
    inner_gaps = sorted(g for g, _ in inner_hits)
    outer_gaps = sorted(g for g, _ in outer_hits)
    g_in = inner_gaps[max(0, int(len(inner_gaps) * 0.15))]
    g_out = outer_gaps[max(0, int(len(outer_gaps) * 0.15))]
    # Shift whole body vertically so the HIGHER (inner) foot sits right on the shoulder.
    sink = 0.0022
    body_dz = -(g_in + sink)
    body.data.transform(Matrix.Translation((0.0, 0.0, body_dz)))

    # 2. Smooth rigid-foot per-leg adaptation (preserves 100% of 3D toe thickness — ZERO spikes!).
    # Each foot gets ONE smooth planar tilt + vertical offset blended up its own leg (`feet` vg).
    for inner in (True, False):
        rows = []
        for v in sole_verts:
            if is_inner(v) == inner:
                tz = target_z(v.co)
                if tz is not None:
                    rows.append((v.co.z - tz, v))
        cx = sum(v.co.x for _, v in rows) / len(rows)
        cy = sum(v.co.y for _, v in rows) / len(rows)
        pts_sh = []
        for _, v in rows:
            tz = target_z(v.co)
            if tz is not None:
                pts_sh.append((v.co.x - cx, v.co.y - cy, tz))
        A = [[1.0, dx, dy] for dx, dy, _ in pts_sh]
        t = [tz for _, _, tz in pts_sh]
        ata = Matrix([[sum(r[i] * r[j] for r in A) for j in range(3)] for i in range(3)])
        atb = Vector([sum(r[i] * b for r, b in zip(A, t)) for i in range(3)])
        s0, sx, sy = ata.inverted() @ atb
        sx = max(-0.38, min(0.38, sx))
        sy = max(-0.38, min(0.38, sy))

        # Align the 15th-percentile lowest toe points (gripping claws) cleanly into the shoulder!
        local_clearances = sorted(v.co.z - (s0 + sx * (v.co.x - cx) + sy * (v.co.y - cy)) for _, v in rows)
        foot_dz = -(local_clearances[max(0, int(len(local_clearances) * 0.15))] + sink)
        foot_dz = max(-0.026, min(0.022, foot_dz))

        # Apply the SAME smooth plane + vertical shift to ALL vertices (top AND bottom!) of this foot!
        for v in body.data.vertices:
            w = weight(v, legs_idx)
            if w > 0.0 and is_inner(v) == inner:
                v.co.z += (foot_dz + sx * (v.co.x - cx) + sy * (v.co.y - cy)) * w

    # 3. Keep tail feathers & back clear of the hero's upper back (never clipping into starter or capes).
    for v in body.data.vertices:
        if weight(v, legs_idx) < 0.20:
            loc, normal, _, dist = bvh_ref.find_nearest(v.co)
            if loc is not None and dist < 0.025 and (v.co - loc).dot(normal) < 0.0:
                v.co = loc + normal * 0.0025

    body.data.update()

    # Measure final foot clearances against the starter shoulder before removing temporary vertex groups.
    gaps = []
    worst = -1.0
    for inner in (True, False):
        ds = []
        for v in sole_verts:
            if is_inner(v) == inner:
                h_st = cast(v.co, bvh_starter)
                if h_st is not None:
                    ds.append(v.co.z - h_st.z)
        ds.sort()
        # Mean clearance of the lowest 20% sole/claw contact points on each foot.
        contact = ds[:max(1, len(ds) // 5)]
        gaps.append(round(sum(contact) / len(contact), 4))
        worst = max(worst, contact[-1])
    worst = round(max(0.0, worst), 4)

    body.vertex_groups.clear()

    lo_w, hi_w = bounds([body])
    print(f'SEATED_OWL bounds lo={[round(c,4) for c in lo_w]} hi={[round(c,4) for c in hi_w]} gaps={gaps} worst={worst}')
    return gaps, worst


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
    world = bpy.data.worlds.new('OwlStudioWorld')
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get('Background')
    bg.inputs[0].default_value = (0.68, 0.72, 0.78, 1.0) if transparent else (0.18, 0.21, 0.27, 1.0)
    bg.inputs[1].default_value = 0.58

    lights = []
    for pos, energy in [((1.4, -3.2, 3.6), 240), ((-2.8, -1.6, 2.0), 120), ((1.0, 3.0, 2.8), 160)]:
        l = bpy.data.lights.new('OwlStudioLight', 'AREA')
        l.energy = energy
        l.size = 2.6
        lo_obj = bpy.data.objects.new('OwlStudioLight', l)
        scene.collection.objects.link(lo_obj)
        lo_obj.location = pos
        lo_obj.rotation_euler = (Vector((0.45, 0.0, 0.8)) - lo_obj.location).to_track_quat('-Z', 'Y').to_euler()
        lights.append(lo_obj)

    cam_d = bpy.data.cameras.new('OwlStudioCam')
    cam_d.type = 'ORTHO'
    cam = bpy.data.objects.new('OwlStudioCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam, cam_d, lights


def render_shop_thumbnail(owl_obj, out_path: Path):
    scene = bpy.context.scene
    all_meshes = [o for o in scene.objects if o.type == 'MESH']
    for o in all_meshes:
        o.hide_render = o != owl_obj

    cam, cam_d, _ = setup_studio(transparent=True)
    scene.render.image_settings.file_format = 'WEBP'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.quality = 90
    scene.render.resolution_x = scene.render.resolution_y = 480
    scene.render.resolution_percentage = 100

    lo, hi = bounds([owl_obj])
    center = (lo + hi) * 0.5
    cam.location = center + Vector((1.5, -3.0, 0.65))
    cam.rotation_euler = (center - cam.location).to_track_quat('-Z', 'Y').to_euler()
    bpy.context.view_layer.update()
    inv = cam.matrix_world.inverted()
    pts = [inv @ (owl_obj.matrix_world @ v.co) for v in owl_obj.data.vertices]
    cam_d.ortho_scale = max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in (0, 1)) * 1.18
    mid = Vector([(max(p[i] for p in pts) + min(p[i] for p in pts)) * 0.5 for i in (0, 1)] + [0.0])
    cam.location += cam.rotation_euler.to_matrix() @ mid
    scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)
    print(f'THUMB_SAVED {out_path}')


def render_diagnostic_views(owl_obj, hero_objs, preview_dir: Path, albedo_img):
    preview_dir.mkdir(parents=True, exist_ok=True)
    albedo_img.filepath_raw = str(preview_dir / 'owl_albedo_atlas.png')
    albedo_img.file_format = 'PNG'
    albedo_img.save()

    scene = bpy.context.scene
    cam, cam_d, _ = setup_studio(transparent=False)
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'
    scene.render.resolution_x = scene.render.resolution_y = 512
    scene.cycles.samples = 24

    for o in hero_objs:
        if o.type == 'MESH':
            o.hide_render = True
    owl_obj.hide_render = False

    lo, hi = bounds([owl_obj])
    center = (lo + hi) * 0.5
    max_dim = max(hi - lo)

    views = [
        ('owl_front.png', center, Vector((0, -1, 0.05)), max_dim * 1.22),
        ('owl_qtr.png', center, Vector((0.55, -1.0, 0.22)), max_dim * 1.22),
        ('owl_back.png', center, Vector((0, 1, 0.05)), max_dim * 1.22),
        ('owl_side.png', center, Vector((1, 0, 0.05)), max_dim * 1.22),
        ('owl_face.png', Vector((center.x, center.y - 0.015, hi.z - 0.052)), Vector((0.06, -1.0, 0.04)), 0.105),
        ('owl_feet.png', Vector((center.x, center.y - 0.01, lo.z + 0.032)), Vector((0.35, -1.0, 0.22)), 0.110),
    ]
    for fname, tgt, d, scale in views:
        cam_d.ortho_scale = scale
        cam.location = tgt + d.normalized() * 1.6
        cam.rotation_euler = (tgt - cam.location).to_track_quat('-Z', 'Y').to_euler()
        scene.render.filepath = str(preview_dir / fname)
        bpy.ops.render.render(write_still=True)

    def show_hero(persona, outfit, hair):
        for o in hero_objs:
            if o.type != 'MESH':
                continue
            slot = o.get('shop_slot')
            sid = o.get('shop_id')
            fit_p = o.get('fit_persona')
            arm_p = o.get('arm_pose')
            if fit_p and fit_p != persona:
                o.hide_render = True
                continue
            if arm_p and arm_p != 'straight':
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

    hero_checks = [
        ('hero_male_starter_front.png', 'male', 'starter', 'short', Vector((0.08, 0.0, 1.48)), Vector((0.15, -1.0, 0.08)), 0.56),
        ('hero_male_starter_side.png', 'male', 'starter', 'short', Vector((0.16, 0.0, 1.47)), Vector((1.0, -0.30, 0.06)), 0.44),
        ('hero_male_starter_back.png', 'male', 'starter', 'short', Vector((0.10, 0.0, 1.47)), Vector((0.25, 1.0, 0.06)), 0.50),
        ('hero_female_starter_front.png', 'female', 'starter', 'long', Vector((0.08, 0.0, 1.48)), Vector((0.15, -1.0, 0.08)), 0.56),
        ('hero_male_ranger_qtr.png', 'male', 'vocab-ranger', 'short', Vector((0.10, 0.0, 1.48)), Vector((0.45, -1.0, 0.12)), 0.52),
        ('hero_male_knight_qtr.png', 'male', 'honor-knight', 'short', Vector((0.10, 0.0, 1.48)), Vector((0.45, -1.0, 0.12)), 0.52),
    ]
    for fname, persona, outfit, hair, tgt, d, scale in hero_checks:
        show_hero(persona, outfit, hair)
        cam_d.ortho_scale = scale
        cam.location = tgt + d.normalized() * 2.2
        cam.rotation_euler = (tgt - cam.location).to_track_quat('-Z', 'Y').to_euler()
        scene.render.filepath = str(preview_dir / fname)
        bpy.ops.render.render(write_still=True)
    print(f'DIAGNOSTICS_SAVED to {preview_dir}')


def parse_args():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument('archive', nargs='?', default=str(DEFAULT_ARCHIVE))
    p.add_argument('--preview-dir', default=None)
    p.add_argument('--preview-only', action='store_true')
    return p.parse_args(argv)


def main():
    args = parse_args()
    archive = Path(args.archive).resolve()
    assert archive.is_file(), f'Archive not found: {archive}'

    bpy.ops.wm.read_factory_settings(use_empty=True)
    with tempfile.TemporaryDirectory(prefix='odyssey-owl-') as tmp:
        owl_high = import_and_clean_owl_high(archive, Path(tmp))
        owl_low = build_low_poly_with_uv(owl_high)
        pos, nrm, ao_pack, tan_img = bake_highpoly_maps(owl_high, owl_low)
        albedo_img, rough_img = paint_snow_owl_textures(pos, nrm, ao_pack)

        bpy.data.objects.remove(owl_high, do_unlink=True)

        mat = make_owl_material(albedo_img, rough_img, tan_img)
        owl_low.data.materials.clear()
        owl_low.data.materials.append(mat)
        for p in owl_low.data.polygons:
            p.material_index = 0
            p.use_smooth = True

        # Load hero catalogue ONCE for both shoulder seating and optional diagnostic hero renders!
        bvh_ref, bvh_starter, bvh_ranger, hero_objs = load_hero_shoulder_bvhs(keep_objects=bool(args.preview_dir))
        gaps, worst = place_and_seat_owl(owl_low, bvh_ref, bvh_starter, bvh_ranger)

        owl_low.name = 'Pet / snow-owl / 00'
        owl_low.data.name = 'Pet / snow-owl / 00'
        owl_low['shop_slot'] = 'pet'
        owl_low['shop_id'] = 'snow-owl'
        owl_low['mount'] = 'shoulder'
        owl_low['source_archive'] = archive.name

        bpy.context.view_layer.update()
        lo, hi = bounds([owl_low])
        tris = sum(len(p.vertices) - 2 for p in owl_low.data.polygons)
        height = round(hi.z - lo.z, 3)

        assert tris < 22000, f'Triangle budget exceeded: {tris}'
        assert 0.07 < lo.x and hi.x < 0.30, f'X bounds out of shoulder range: {lo.x}..{hi.x}'
        assert 1.10 < lo.z and hi.z < 1.72, f'Z bounds out of shoulder range: {lo.z}..{hi.z}'
        assert -0.18 < lo.y and hi.y < 0.35, f'Y bounds out of shoulder range: {lo.y}..{hi.y}'
        assert all(all(math.isfinite(c) for c in v.co) for v in owl_low.data.vertices)
        print(f'VALIDATED snow-owl: tris={tris}, h={height}m, lo={[round(x,4) for x in lo]}, hi={[round(x,4) for x in hi]}')

        if args.preview_dir:
            render_diagnostic_views(owl_low, hero_objs, Path(args.preview_dir), albedo_img)

        for o in hero_objs:
            bpy.data.objects.remove(o, do_unlink=True)

        if args.preview_only:
            print('PREVIEW_ONLY_DONE')
            return

        # Keep owl_low, import existing 8 other pets untouched, export combined 9-pet catalogue!
        existing_manifest = json.loads(MANIFEST.read_text())
        before = set(bpy.context.scene.objects)
        bpy.ops.import_scene.gltf(filepath=str(CATALOGUE))
        imported = set(bpy.context.scene.objects) - before
        kept_objs = []
        for o in list(imported):
            if o.type != 'MESH' or o.get('shop_slot') != 'pet' or o.get('shop_id') == 'snow-owl':
                bpy.data.objects.remove(o, do_unlink=True)
                continue
            m = o.matrix_world.copy()
            o.parent = None
            o.data.transform(m)
            o.matrix_world = Matrix.Identity(4)
            kept_objs.append(o)

        bpy.ops.object.select_all(action='DESELECT')
        for o in kept_objs + [owl_low]:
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

        render_shop_thumbnail(owl_low, PREVIEWS / 'items' / 'snow-owl.webp')

        glb_bytes = CATALOGUE.read_bytes()
        report_items = dict(existing_manifest['items'])
        report_items['snow-owl'] = {
            'sourceArchive': archive.name,
            'sourceSha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
            'triangles': tris,
            'meshes': 1,
            'heightMeters': height,
            'mount': 'shoulder',
            'footGaps': gaps,
            'footWorstGap': worst,
            'bounds': [list(lo), list(hi)],
            'validation': 'PASS',
            'adaptation': 'Sculpted snowy owl perched upright on the hero\u2019s left shoulder (branch removed, shared by both bases), organic barred snowy plumage, luminous golden eyes, dark slate beak and warm ochre talons gripping the shoulder cloth; static pose.',
        }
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
        preview_manifest['items']['snow-owl'] = {
            'slot': 'pet',
            'file': 'items/snow-owl.webp',
            'meshCount': 1,
            'containsBody': False,
            'source': 'assets/pets/catalogue.glb',
            'revision': REVISION,
        }
        (PREVIEWS / 'manifest.json').write_text(json.dumps(preview_manifest, indent=2) + '\n')
        print(f'SNOW_OWL_SHIPPED bytes={len(glb_bytes)} rev={REVISION} tris={tris}')


if __name__ == '__main__':
    main()
