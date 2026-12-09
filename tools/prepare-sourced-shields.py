"""Prepare and stylize the 7 sourced shield boards for Class Odyssey.

Imports the supplied shield archives, cleans geometry (removes raw handles/straps,
fixes orientation to shield space: front -Y, back +Y, up +Z, decimates heavy
meshes to web-friendly triangle budgets, normalizes dimensions), harmonizes
textures and PBR materials to Class Odyssey's warm matte-satin palette, and
exports single-mesh GLB files into assets/items-3d/sources/held/.

Run with Blender 4.5 (supports FBX, OBJ, GLB and Collada DAE):
  /home/motmot3000/.local/opt/blender-4.5.3-linux-x64/blender -b --factory-startup \
    --python-exit-code 1 --python tools/prepare-sourced-shields.py -- <raw_dir>
"""
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

TEX_TMP = Path(tempfile.gettempdir()) / 'class-odyssey-shields-tex'
TEX_TMP.mkdir(parents=True, exist_ok=True)


# ================================================================
# Stage 1: Texture stylization (runs under system python3 with Pillow)
# ================================================================

def _run_texture_stage(mode: str, args: list[str]):
    import numpy as np
    from PIL import Image, ImageEnhance, ImageFilter

    def stylize_pil(img, size=1024, smooth=1, sat=1.08, bright=1.06, contrast=1.02, ao_path=None, ao_strength=0.35):
        im = img.convert('RGB').resize((size, size), Image.LANCZOS)
        if ao_path and Path(ao_path).exists():
            ao = Image.open(ao_path).convert('L').resize((size, size), Image.LANCZOS)
            a_arr = np.asarray(im, dtype=np.float32)
            ao_arr = np.asarray(ao, dtype=np.float32) / 255.0
            factor = (1.0 - ao_strength) + ao_strength * ao_arr
            im = Image.fromarray(np.clip(a_arr * factor[..., None], 0, 255).astype(np.uint8))
        if smooth >= 1:
            med = im.filter(ImageFilter.MedianFilter(size=3))
            im = Image.blend(im, med, 0.55 if smooth == 1 else 0.78)
        if bright != 1.0:
            im = ImageEnhance.Brightness(im).enhance(bright)
        if contrast != 1.0:
            im = ImageEnhance.Contrast(im).enhance(contrast)
        if sat != 1.0:
            im = ImageEnhance.Color(im).enhance(sat)
        return im

    def save_tex(im, name, fmt='JPEG', quality=88):
        ext = '.jpg' if fmt == 'JPEG' else '.png'
        p = TEX_TMP / f'{name}{ext}'
        if fmt == 'JPEG':
            im.convert('RGB').save(p, 'JPEG', quality=quality, optimize=True)
        else:
            im.save(p, 'PNG', optimize=True)
        return p

    def make_remapped_gray(src_path, name, lo_out, hi_out, size=512, blur=1.0):
        im = Image.open(src_path).convert('L').resize((size, size), Image.LANCZOS)
        if blur > 0:
            im = im.filter(ImageFilter.GaussianBlur(radius=blur))
        arr = np.asarray(im, dtype=np.float32) / 255.0
        out = np.clip((lo_out + arr * (hi_out - lo_out)) * 255.0, 0, 255).astype(np.uint8)
        Image.fromarray(out, mode='L').save(TEX_TMP / f'{name}.jpg', 'JPEG', quality=85)

    def make_soft_normal(src_path, name, size=512, flatten=0.45):
        im = Image.open(src_path).convert('RGB').resize((size, size), Image.LANCZOS)
        arr = np.asarray(im, dtype=np.float32)
        flat = np.array([128.0, 128.0, 255.0], dtype=np.float32)
        out = np.clip(arr * (1.0 - flatten) + flat * flatten, 0, 255).astype(np.uint8)
        Image.fromarray(out, mode='RGB').save(TEX_TMP / f'{name}.png', 'PNG', optimize=True)

    if mode == '--stylize-single':
        src, out_name, sz, sat, br = args[0], args[1], int(args[2]), float(args[3]), float(args[4])
        pil = stylize_pil(Image.open(src).convert('RGB'), size=sz, smooth=1, sat=sat, bright=br, contrast=1.04)
        save_tex(pil, out_name, quality=86)
        return

    RAW = Path(args[0])

    # 1. stop-shield (scrap-shield)
    base = RAW / 'scrap-shield'
    raw_im = Image.open(base / 'textures/M_Scrapshield_albedo.jpeg').convert('RGB')
    im = stylize_pil(raw_im, size=1024, smooth=1, sat=1.08, bright=1.06, contrast=1.02,
                     ao_path=base / 'textures/M_Scrapshield_AO.jpeg', ao_strength=0.25)
    arr = np.asarray(im, dtype=np.float32)
    h, w, _ = arr.shape
    yy, xx = np.mgrid[0:h, 0:w]
    front = (yy < int(h * 0.49)) & (xx < int(w * 0.49))
    cy, cx = h * 0.244, w * 0.244
    dy, dx = np.abs(yy - cy) / (h * 0.238), np.abs(xx - cx) / (w * 0.238)
    oct_r = np.maximum(np.maximum(dx, dy), (dx + dy) / 1.4142)

    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    sat_c = (np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)) / (np.maximum(np.maximum(r, g), b) + 1e-4)

    in_red = front & (oct_r < 0.855)
    is_letter_white = (luma > 160) & (sat_c < 0.30)
    in_letter_band = in_red & (yy > h * 0.195) & (yy < h * 0.295) & (xx > w * 0.08) & (xx < w * 0.41)
    clean_red = np.array([158.0, 30.0, 30.0], dtype=np.float32)
    clean_white = np.array([236.0, 232.0, 222.0], dtype=np.float32)

    dark_grime = in_red & (~is_letter_white) & ((r < 155) | (g > 75) | (b > 70))
    letter_aa = in_letter_band & (luma > 125) & (sat_c < 0.48)
    red_fix = dark_grime & (~letter_aa)
    arr[red_fix] = arr[red_fix] * 0.14 + clean_red * 0.86

    red_zone = in_red & (~is_letter_white) & (~letter_aa)
    arr[red_zone] = arr[red_zone] * 0.32 + clean_red * 0.68

    in_border = front & (oct_r >= 0.855) & (oct_r <= 1.03)
    border_grime = in_border & (luma < 195)
    arr[border_grime] = arr[border_grime] * 0.20 + clean_white * 0.80
    arr[in_border] = arr[in_border] * 0.38 + clean_white * 0.62
    arr[is_letter_white & in_red] = arr[is_letter_white & in_red] * 0.28 + clean_white * 0.72

    back_zone = ~front
    arr[back_zone] = np.clip(arr[back_zone] * np.array([1.18, 1.15, 1.12]) + 18.0, 0, 255)
    save_tex(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), 'stop_albedo')
    make_remapped_gray(base / 'textures/M_Scrapshield_roughness.jpeg', 'stop_rough', 0.42, 0.72, size=512)
    make_remapped_gray(base / 'textures/M_Scrapshield_metallic.jpeg', 'stop_metal', 0.15, 0.55, size=512)

    # 2. police-shield (riot-shield)
    base = RAW / 'riot-shield'
    raw_im = Image.open(base / 'textures/RiotSHieldDiffuse.png').convert('RGB').resize((1024, 1024), Image.LANCZOS)
    ao_im = Image.open(base / 'textures/RiotSHieldAO.jpg').convert('L').resize((1024, 1024), Image.LANCZOS)
    raw = np.asarray(raw_im, dtype=np.float32)
    ao = np.asarray(ao_im, dtype=np.float32) / 255.0

    yellow_mask = np.clip(((raw[..., 0] + raw[..., 1]) * 0.5 - raw[..., 2] - 40.0) / 110.0, 0.0, 1.0)
    h, w, _ = raw.shape
    yy, xx = np.mgrid[0:h, 0:w]
    in_badge = (yy >= int(h * 0.515)) & (yy <= int(h * 0.598)) & (xx >= int(w * 0.075)) & (xx <= int(w * 0.435))
    badge_trim = ((np.abs(yy - int(h * 0.515)) <= 3) | (np.abs(yy - int(h * 0.598)) <= 3)) & (xx >= int(w * 0.075)) & (xx <= int(w * 0.435))

    navy = np.array([44.0, 62.0, 84.0], dtype=np.float32)
    dark_trim = np.array([26.0, 35.0, 46.0], dtype=np.float32)
    gold_text = np.array([235.0, 192.0, 74.0], dtype=np.float32)
    is_dark_detail = (raw.mean(axis=-1) < 28.0) & (~in_badge)

    ao_shade = 0.72 + 0.30 * ao
    out = navy[None, None, :] * ao_shade[..., None]
    out[is_dark_detail] = dark_trim
    out[in_badge] = np.array([22.0, 31.0, 44.0], dtype=np.float32)
    out[badge_trim] = gold_text * 0.85
    out = out * (1.0 - yellow_mask[..., None]) + gold_text[None, None, :] * yellow_mask[..., None]
    save_tex(Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), 'police_albedo')

    # 3. roman-shield (scutum)
    base = RAW / 'scutum'
    raw_im = Image.open(base / 'textures/Scutum_Base_Color.png').convert('RGB')
    im = stylize_pil(raw_im, size=1024, smooth=2, sat=1.22, bright=1.14, contrast=1.05,
                     ao_path=base / 'textures/Scutum_Mixed_AO2.png', ao_strength=0.28)
    arr = np.asarray(im, dtype=np.float32)
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    is_red = (r > g * 1.35) & (r > b * 1.35) & (r > 45)
    arr[is_red, 0] = np.clip(arr[is_red, 0] * 1.15 + 14.0, 0, 255)
    arr[is_red, 1] = np.clip(arr[is_red, 1] * 0.96, 0, 255)
    arr[is_red, 2] = np.clip(arr[is_red, 2] * 0.96, 0, 255)
    is_gold = (r > 130) & (g > 95) & (b < 90) & (r > b * 1.55)
    arr[is_gold, 0] = np.clip(arr[is_gold, 0] * 1.08 + 10.0, 0, 255)
    arr[is_gold, 1] = np.clip(arr[is_gold, 1] * 1.06 + 8.0, 0, 255)
    save_tex(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), 'roman_albedo')
    make_remapped_gray(base / 'textures/Scutum_Roughness.png', 'roman_rough', 0.36, 0.72, size=512)
    make_remapped_gray(base / 'textures/Scutum_Metallic.png', 'roman_metal', 0.0, 0.65, size=512)
    make_soft_normal(base / 'textures/Scutum_Normal_OpenGL.png', 'roman_norm', size=512, flatten=0.55)

    # 4. american-shield (captain-america)
    base = RAW / 'captain-america-shield(1)'
    raw_im = Image.open(base / 'textures/lambert2_albedo.jpeg').convert('RGB').resize((1024, 1024), Image.LANCZOS)
    arr = np.asarray(raw_im, dtype=np.float32)
    h, w, _ = arr.shape
    yy, xx = np.mgrid[0:h, 0:w]
    bl = arr[512:, :512]
    blue_mask = (bl[..., 2] > bl[..., 0] * 1.35) & (bl[..., 2] > bl[..., 1] * 1.15) & (bl[..., 2] > 60)
    by, bx = np.where(blue_mask)
    cy = 512.0 + float(by.mean())
    cx = float(bx.mean())
    r_blue = float(np.percentile(np.hypot(bx - cx, (by + 512.0) - cy), 98.5))
    dist_bl = np.hypot(xx - cx, yy - cy)

    r_ch, g_ch, b_ch = arr[..., 0], arr[..., 1], arr[..., 2]
    sat = (np.maximum(np.maximum(r_ch, g_ch), b_ch) - np.minimum(np.minimum(r_ch, g_ch), b_ch)) / (np.maximum(np.maximum(r_ch, g_ch), b_ch) + 1e-4)
    luma = 0.299 * r_ch + 0.587 * g_ch + 0.114 * b_ch
    in_bl = (yy >= 490) & (xx <= 510)
    clean_angle = in_bl & (xx < cx) & (yy > cy)
    sil_r = dist_bl[clean_angle & (sat < 0.18) & (luma > 95) & (dist_bl > r_blue * 1.15) & (dist_bl < 245)]
    r_sil_in = float(np.percentile(sil_r, 3))
    r_sil_out = float(np.percentile(sil_r, 97))
    print(f'CAP SHIELD RINGS: center=({cx:.1f},{cy:.1f}) r_blue={r_blue:.1f} r_sil=[{r_sil_in:.1f}, {r_sil_out:.1f}]', flush=True)

    col_red = np.array([186.0, 48.0, 56.0], dtype=np.float32)
    col_silver = np.array([224.0, 230.0, 236.0], dtype=np.float32)
    col_blue = np.array([36.0, 78.0, 142.0], dtype=np.float32)
    col_back = np.array([172.0, 180.0, 188.0], dtype=np.float32)
    col_rim_red = np.array([154.0, 38.0, 46.0], dtype=np.float32)

    ang = np.arctan2(yy - cy, xx - cx)
    sheen = 1.0 + 0.035 * np.sin(dist_bl * 0.45) + 0.025 * np.cos(ang * 2.0)

    out = np.zeros_like(arr)
    out[:512, :512] = col_back * (0.98 + 0.015 * np.sin(np.hypot(xx[:512, :512] - 256, yy[:512, :512] - 256) * 0.22))[..., None]
    tr = arr[:512, 512:]
    tr_red = (tr[..., 0] > tr[..., 2] * 1.35)
    out[:512, 512:] = np.where(tr_red[..., None], col_rim_red, col_back * 0.92)
    br = arr[512:, 512:]
    br_red = (br[..., 0] > br[..., 2] * 1.35)
    out[512:, 512:] = np.where(br_red[..., None], col_red, col_silver)

    d = dist_bl[512:, :512]
    sh = sheen[512:, :512, None]

    def sstep(edge0, edge1, x):
        t = np.clip((x - edge0) / max(edge1 - edge0, 1e-4), 0.0, 1.0)
        return t * t * (3.0 - 2.0 * t)

    t_b_to_r = sstep(r_blue - 1.5, r_blue + 1.5, d)[..., None]
    t_r_to_s = sstep(r_sil_in - 1.5, r_sil_in + 1.5, d)[..., None]
    t_s_to_r = sstep(r_sil_out - 1.5, r_sil_out + 1.5, d)[..., None]
    c = col_blue * (1.0 - t_b_to_r) + col_red * t_b_to_r
    c = c * (1.0 - t_r_to_s) + col_silver * t_r_to_s
    c = c * (1.0 - t_s_to_r) + col_red * t_s_to_r
    for r_seam in (r_blue, r_sil_in, r_sil_out):
        groove = np.exp(-((d - r_seam) / 1.4) ** 2)[..., None]
        c = c * (1.0 - 0.30 * groove)
    out[512:, :512] = np.clip(c * sh, 0, 255)
    save_tex(Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), 'american_albedo')

    # 5. dragon-shield
    base = RAW / 'dragon-shield'
    raw_im = Image.open(base / 'textures/LOWgood_default_BaseColor.png').convert('RGB')
    im = stylize_pil(raw_im, size=1024, smooth=1, sat=1.22, bright=1.08, contrast=1.06)
    arr = np.asarray(im, dtype=np.float32)
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    is_gold = (r > b * 1.25) & (g > b * 1.15) & (r > 130)
    arr[is_gold, 0] = np.clip(arr[is_gold, 0] * 1.02 + 6.0, 0, 255)
    arr[is_gold, 1] = np.clip(arr[is_gold, 1] * 0.90 + 4.0, 0, 255)
    arr[is_gold, 2] = np.clip(arr[is_gold, 2] * 0.62, 0, 255)
    is_slate = (~is_gold) & (r < 145) & (g < 145) & (b < 155) & (np.abs(r - b) < 25)
    arr[is_slate, 0] = np.clip(arr[is_slate, 0] * 0.88, 0, 255)
    arr[is_slate, 1] = np.clip(arr[is_slate, 1] * 0.95, 0, 255)
    arr[is_slate, 2] = np.clip(arr[is_slate, 2] * 1.14 + 8.0, 0, 255)
    save_tex(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), 'dragon_albedo')
    make_remapped_gray(base / 'textures/LOWgood_default_Roughness.png', 'dragon_rough', 0.32, 0.56, size=512)
    make_remapped_gray(base / 'textures/LOWgood_default_Metallic.png', 'dragon_metal', 0.25, 0.72, size=512)
    make_soft_normal(base / 'textures/LOWgood_default_Normal.png', 'dragon_norm', size=512, flatten=0.45)
    em_im = Image.open(base / 'textures/LOWgood_default_Emissive.png').convert('RGB').resize((512, 512), Image.LANCZOS)
    save_tex(em_im, 'dragon_emissive')

    # 6. crystal-shield (skyrim-glass-shield)
    t = RAW / 'skyrim-glass-shield/textures'
    sh_im = stylize_pil(Image.open(t / 'Shield_Base_Color.png').convert('RGB'), size=1024, smooth=1,
                        sat=1.24, bright=1.00, contrast=1.06, ao_path=t / 'Shield_Mixed_AO.png', ao_strength=0.30)
    save_tex(sh_im, 'crystal_body_albedo')
    make_remapped_gray(t / 'Shield_Roughness.png', 'crystal_body_rough', 0.24, 0.48, size=512)
    make_remapped_gray(t / 'Shield_Metallic.png', 'crystal_body_metal', 0.08, 0.68, size=512)
    make_soft_normal(t / 'Shield_Normal_OpenGL.png', 'crystal_body_norm', size=512, flatten=0.50)

    gl_im = stylize_pil(Image.open(t / 'Glass_Base_Color.png').convert('RGB'), size=512, smooth=1,
                        sat=1.28, bright=0.96, contrast=1.08, ao_path=t / 'Glass_Mixed_AO.png', ao_strength=0.25)
    save_tex(gl_im, 'crystal_gem_albedo')
    make_remapped_gray(t / 'Glass_Roughness.png', 'crystal_gem_rough', 0.16, 0.34, size=512)
    make_soft_normal(t / 'Glass_Normal_OpenGL.png', 'crystal_gem_norm', size=512, flatten=0.45)
    print('TEXTURES_READY', flush=True)


if len(sys.argv) >= 2 and sys.argv[1] in ('--textures', '--stylize-single'):
    _run_texture_stage(sys.argv[1], sys.argv[2:])
    sys.exit(0)


# ================================================================
# Stage 2: Blender geometry cleanup, shading & GLB export
# ================================================================

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / 'assets' / 'items-3d' / 'sources' / 'held'
OUT_DIR.mkdir(parents=True, exist_ok=True)

args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
RAW = Path(args[0]) if args else Path(tempfile.gettempdir()) / 'shields-raw'

# Pre-stylize all file-based textures with system python3 + Pillow
subprocess.check_call(['python3', str(Path(__file__).resolve()), '--textures', str(RAW)])


def make_mat(name: str, albedo_path=None, base_color=(0.8, 0.8, 0.8, 1.0),
             metallic=0.30, roughness=0.45, metal_map=None, rough_map=None,
             normal_map=None, normal_strength=0.30, emissive_map=None, emissive_strength=0.0,
             emissive_color=None):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.inputs['Base Color'].default_value = base_color
    bsdf.inputs['Metallic'].default_value = metallic
    bsdf.inputs['Roughness'].default_value = roughness
    bsdf.inputs['Specular IOR Level'].default_value = 0.45
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])

    if albedo_path:
        tex = nt.nodes.new('ShaderNodeTexImage')
        tex.image = bpy.data.images.load(str(albedo_path), check_existing=False)
        tex.image.colorspace_settings.name = 'sRGB'
        nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])

    if rough_map:
        rt = nt.nodes.new('ShaderNodeTexImage')
        rt.image = bpy.data.images.load(str(rough_map), check_existing=False)
        rt.image.colorspace_settings.name = 'Non-Color'
        nt.links.new(rt.outputs['Color'], bsdf.inputs['Roughness'])

    if metal_map:
        mt = nt.nodes.new('ShaderNodeTexImage')
        mt.image = bpy.data.images.load(str(metal_map), check_existing=False)
        mt.image.colorspace_settings.name = 'Non-Color'
        nt.links.new(mt.outputs['Color'], bsdf.inputs['Metallic'])

    if normal_map and normal_strength > 0:
        ntx = nt.nodes.new('ShaderNodeTexImage')
        ntx.image = bpy.data.images.load(str(normal_map), check_existing=False)
        ntx.image.colorspace_settings.name = 'Non-Color'
        nm = nt.nodes.new('ShaderNodeNormalMap')
        nm.inputs['Strength'].default_value = normal_strength
        nt.links.new(ntx.outputs['Color'], nm.inputs['Color'])
        nt.links.new(nm.outputs['Normal'], bsdf.inputs['Normal'])

    if emissive_map and emissive_strength > 0:
        et = nt.nodes.new('ShaderNodeTexImage')
        et.image = bpy.data.images.load(str(emissive_map), check_existing=False)
        et.image.colorspace_settings.name = 'sRGB'
        nt.links.new(et.outputs['Color'], bsdf.inputs['Emission Color'])
        bsdf.inputs['Emission Strength'].default_value = emissive_strength
    elif emissive_color and emissive_strength > 0:
        bsdf.inputs['Emission Color'].default_value = (*emissive_color, 1.0)
        bsdf.inputs['Emission Strength'].default_value = emissive_strength

    return mat


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def get_islands(bm):
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    visited = set()
    islands = []
    for f in bm.faces:
        if f.index in visited:
            continue
        stack = [f]
        comp = []
        visited.add(f.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)
        pts = [v.co for cf in comp for v in cf.verts]
        lo = Vector([min(p[i] for p in pts) for i in range(3)])
        hi = Vector([max(p[i] for p in pts) for i in range(3)])
        islands.append((comp, lo, hi))
    return islands


def delete_islands(obj, predicate):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.transform(obj.matrix_world)
    islands = get_islands(bm)
    to_del = []
    for comp, lo, hi in islands:
        if predicate(comp, lo, hi):
            to_del.extend(comp)
    if to_del:
        bmesh.ops.delete(bm, geom=to_del, context='FACES')
    bm.transform(obj.matrix_world.inverted())
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def apply_all_transforms(objs):
    for o in objs:
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = Matrix.Identity(4)
        o.data.transform(mw)
        o.data.update()


def decimate_obj(obj, target_tris):
    obj.data.calc_loop_triangles()
    cur = len(obj.data.loop_triangles)
    if cur <= target_tris:
        return
    ratio = max(0.015, min(0.95, target_tris / cur))
    mod = obj.modifiers.new('Decimate', 'DECIMATE')
    mod.decimate_type = 'COLLAPSE'
    mod.ratio = ratio
    mod.use_collapse_triangulate = True
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=mod.name)


def join_and_normalize(name, objs, target_height, target_width=None, y_depth_scale=1.0, rot_matrix=None):
    for o in objs:
        if o.data.uv_layers:
            o.data.uv_layers[0].name = 'UVMap'
    apply_all_transforms(objs)
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    obj = bpy.context.active_object
    obj.name = name
    obj.data.name = name

    if rot_matrix is not None:
        obj.data.transform(rot_matrix)

    verts = [v.co for v in obj.data.vertices]
    lo = Vector([min(p[i] for p in verts) for i in range(3)])
    hi = Vector([max(p[i] for p in verts) for i in range(3)])
    sz = hi - lo

    sx = (target_width / sz.x) if target_width else (target_height / sz.z)
    sz_s = target_height / sz.z
    sy = sz_s * y_depth_scale
    obj.data.transform(Matrix.Diagonal((sx, sy, sz_s, 1.0)))

    verts = [v.co for v in obj.data.vertices]
    lo = Vector([min(p[i] for p in verts) for i in range(3)])
    hi = Vector([max(p[i] for p in verts) for i in range(3)])
    cx = (lo.x + hi.x) * 0.5
    cz = (lo.z + hi.z) * 0.5
    obj.data.transform(Matrix.Translation((-cx, -hi.y, -cz)))
    obj.data.update()

    for p in obj.data.polygons:
        p.use_smooth = True
    return obj


def export_shield_glb(obj, filename: str):
    # Some supplied FBX files animate the object transform (the dragon board
    # shipped with a 0.01 node scale): the exporter evaluates that animation,
    # so the baked board must leave with no animation and an identity matrix.
    obj.animation_data_clear()
    obj.matrix_world = Matrix.Identity(4)
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    out = OUT_DIR / filename
    bpy.ops.export_scene.gltf(
        filepath=str(out),
        export_format='GLB',
        use_selection=True,
        use_active_scene=True,
        export_apply=True,
        export_yup=True,
        export_animations=False,
        export_image_format='AUTO',
        export_jpeg_quality=88,
    )
    data = out.read_bytes()
    nodes = json.loads(data[20:20 + int.from_bytes(data[12:16], 'little')])['nodes']
    moved = [node.get('name') for node in nodes if {'translation', 'rotation', 'scale', 'matrix'} & set(node)]
    if moved:
        raise RuntimeError(f'{filename}: exported nodes must keep the identity transform: {moved}')
    obj.data.calc_loop_triangles()
    verts = [v.co for v in obj.data.vertices]
    lo = [round(min(p[i] for p in verts), 4) for i in range(3)]
    hi = [round(max(p[i] for p in verts), 4) for i in range(3)]
    sz = [round(hi[i] - lo[i], 4) for i in range(3)]
    # Also measure back-center Y (within |x| < 0.065) so we know curve depth at grip
    c_ys = [p.y for p in verts if abs(p.x) < 0.065 and abs(p.z) < 0.16]
    c_back = round(max(c_ys), 4) if c_ys else 0.0
    kb = out.stat().st_size / 1024.0
    print(f'EXPORTED {filename:20s}: {len(obj.data.loop_triangles):6d} tris, {kb:6.1f} KB, size={sz}, c_back_y={c_back}', flush=True)


def build_stop_shield():
    clear_scene()
    bpy.ops.wm.collada_import(filepath=str(RAW / 'scrap-shield/source/extracted/model/model.dae'))
    obj = next(o for o in bpy.data.objects if o.type == 'MESH')
    delete_islands(obj, lambda comp, lo, hi: hi.y > 0.48)
    mat = make_mat('Stop Shield', TEX_TMP / 'stop_albedo.jpg', metallic=0.30, roughness=0.52,
                   rough_map=TEX_TMP / 'stop_rough.jpg', metal_map=TEX_TMP / 'stop_metal.jpg')
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    obj = join_and_normalize('stop-shield board', [obj], target_height=0.52, target_width=0.52)
    export_shield_glb(obj, 'stop-shield.glb')


def build_police_shield():
    clear_scene()
    bpy.ops.import_scene.fbx(filepath=str(RAW / 'riot-shield/source/RiotShield.fbx'))
    obj = next(o for o in bpy.data.objects if o.type == 'MESH')

    mat_body = make_mat('Police Shield Body', TEX_TMP / 'police_albedo.jpg', metallic=0.18, roughness=0.44)
    mat_visor = make_mat('Police Shield Visor', base_color=(0.015, 0.055, 0.095, 1.0), metallic=0.22, roughness=0.18)
    obj.data.materials.clear()
    obj.data.materials.append(mat_body)
    obj.data.materials.append(mat_visor)

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.transform(obj.matrix_world)
    islands = get_islands(bm)
    to_del, visor_faces = [], []
    for comp, lo, hi in islands:
        if lo.y > 0.075:
            to_del.extend(comp)
        elif len(comp) == 16 and lo.z > 0.55 and hi.z < 1.25:
            visor_faces.extend(comp)
    for f in bm.faces:
        f.material_index = 0
    for f in visor_faces:
        f.material_index = 1
    if to_del:
        bmesh.ops.delete(bm, geom=to_del, context='FACES')
    bm.transform(obj.matrix_world.inverted())
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()

    obj = join_and_normalize('police-shield board', [obj], target_height=0.56, target_width=0.31, y_depth_scale=0.85)
    bev = obj.modifiers.new('Bevel', 'BEVEL')
    bev.width = 0.0025
    bev.segments = 2
    bev.limit_method = 'ANGLE'
    bev.angle_limit = math.radians(38)
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=bev.name)
    export_shield_glb(obj, 'police-shield.glb')


def build_roman_shield():
    clear_scene()
    bpy.ops.import_scene.fbx(filepath=str(RAW / 'scutum/source/Scutum_low.fbx'))
    obj = next(o for o in bpy.data.objects if o.type == 'MESH')

    def is_sling(comp, lo, hi):
        if hi.y < -0.10 or hi.z > 1.70:
            return False
        return True

    delete_islands(obj, is_sling)
    mat = make_mat('Roman Shield', TEX_TMP / 'roman_albedo.jpg', metallic=0.35, roughness=0.52,
                   rough_map=TEX_TMP / 'roman_rough.jpg', metal_map=TEX_TMP / 'roman_metal.jpg',
                   normal_map=TEX_TMP / 'roman_norm.png', normal_strength=0.30)
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    obj = join_and_normalize('roman-shield board', [obj], target_height=0.65, target_width=0.37, y_depth_scale=0.68)
    export_shield_glb(obj, 'roman-shield.glb')


def build_viking_shield():
    clear_scene()
    bpy.ops.import_scene.gltf(filepath=str(RAW / 'viking-shield-copper/source/shield1_lp.glb'))

    for nm in ('other5_lp', 'other9_lp'):
        o = bpy.data.objects.get(nm)
        if o:
            bpy.data.objects.remove(o, do_unlink=True)

    pts = []
    for o in bpy.data.objects:
        if o.type == 'MESH' and o.name.startswith('wood'):
            for v in o.data.vertices:
                pts.append(tuple(o.matrix_world @ v.co))
    arr = np.array(pts)
    mean = arr.mean(axis=0)
    _, _, vh = np.linalg.svd(arr - mean, full_matrices=False)
    front_n = Vector(vh[2])
    if front_n.x < 0:
        front_n = -front_n
    front_n.normalize()

    def obj_center(nm):
        o = bpy.data.objects[nm]
        return sum((o.matrix_world @ Vector(b) for b in o.bound_box), Vector()) / 8.0

    raw_up = (obj_center('other2_lp') - obj_center('other6_lp')).normalized()
    up_v = (raw_up - front_n * raw_up.dot(front_n)).normalized()
    y_axis = -front_n
    z_axis = up_v
    x_axis = y_axis.cross(z_axis).normalized()
    z_axis = x_axis.cross(y_axis).normalized()
    rot_m = Matrix((
        (x_axis.x, x_axis.y, x_axis.z, 0.0),
        (y_axis.x, y_axis.y, y_axis.z, 0.0),
        (z_axis.x, z_axis.y, z_axis.z, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    ))

    meshes = [o for o in bpy.data.objects if o.type == 'MESH']
    for o in meshes:
        nm = o.name
        if nm in ('other2_lp', 'other6_lp'):
            decimate_obj(o, 2200)
        elif nm in ('other7_lp', 'other8_lp'):
            decimate_obj(o, 900)
        elif nm == 'bronze1_lp':
            decimate_obj(o, 1800)
        elif nm == 'bronze2_lp':
            decimate_obj(o, 600)
        elif nm in ('other3_lp', 'other4_lp'):
            decimate_obj(o, 600)
        elif nm.startswith('other') and nm[5:-3].isdigit() and int(nm[5:-3]) >= 10:
            decimate_obj(o, 36)
        elif nm.startswith('wood'):
            decimate_obj(o, 320)

    mat_specs = {
        'wood2':    (512, 1.15, 1.38, 0.05, 0.72),
        'NewMat01': (512, 1.15, 1.18, 0.62, 0.38),
        'NewMat03': (512, 1.15, 1.15, 0.60, 0.40),
        'NewMat04': (512, 1.22, 1.18, 0.58, 0.38),
    }
    replaced_mats = {}
    for m in list(bpy.data.materials):
        if m.name not in mat_specs:
            continue
        sz, sat, br, met, rgh = mat_specs[m.name]
        albedo_img = None
        if m.use_nodes:
            for n in m.node_tree.nodes:
                if n.type == 'TEX_IMAGE' and n.image:
                    for l in n.outputs['Color'].links:
                        if l.to_socket.name == 'Base Color':
                            albedo_img = n.image
        if albedo_img:
            tmp_raw = TEX_TMP / f'viking_raw_{m.name}.png'
            albedo_img.filepath_raw = str(tmp_raw)
            albedo_img.file_format = 'PNG'
            albedo_img.save()
            subprocess.check_call([
                'python3', str(Path(__file__).resolve()), '--stylize-single',
                str(tmp_raw), f'viking_{m.name}', str(sz), str(sat), str(br)
            ])
            replaced_mats[m.name] = make_mat(f'Viking {m.name}', TEX_TMP / f'viking_{m.name}.jpg', metallic=met, roughness=rgh)

    for o in meshes:
        for i, m in enumerate(o.data.materials):
            if m and m.name in replaced_mats:
                o.data.materials[i] = replaced_mats[m.name]

    obj = join_and_normalize('viking-shield board', meshes, target_height=0.56, target_width=0.56, rot_matrix=rot_m)
    export_shield_glb(obj, 'viking-shield.glb')


def build_american_shield():
    clear_scene()
    bpy.ops.wm.collada_import(filepath=str(RAW / 'captain-america-shield(1)/source/extracted/model/model.dae'))
    for o in list(bpy.data.objects):
        if o.type == 'MESH' and 'Strap' in o.name:
            bpy.data.objects.remove(o, do_unlink=True)
    obj = next(o for o in bpy.data.objects if o.type == 'MESH')
    mat = make_mat('American Shield', TEX_TMP / 'american_albedo.jpg', metallic=0.45, roughness=0.34)
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    obj = join_and_normalize('american-shield board', [obj], target_height=0.55, target_width=0.55, y_depth_scale=0.80)
    export_shield_glb(obj, 'american-shield.glb')


def build_dragon_shield():
    clear_scene()
    bpy.ops.import_scene.fbx(filepath=str(RAW / 'dragon-shield/source/SHEILD_DRAGON_ENGINE.fbx'))
    obj = next(o for o in bpy.data.objects if o.type == 'MESH')
    delete_islands(obj, lambda comp, lo, hi: hi.y > 0.055)
    mat = make_mat('Dragon Shield', TEX_TMP / 'dragon_albedo.jpg', metallic=0.55, roughness=0.40,
                   rough_map=TEX_TMP / 'dragon_rough.jpg', metal_map=TEX_TMP / 'dragon_metal.jpg',
                   normal_map=TEX_TMP / 'dragon_norm.png', normal_strength=0.35,
                   emissive_map=TEX_TMP / 'dragon_emissive.jpg', emissive_strength=0.45)
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    obj = join_and_normalize('dragon-shield board', [obj], target_height=0.64, target_width=0.42)
    export_shield_glb(obj, 'dragon-shield.glb')


def build_crystal_shield():
    clear_scene()
    bpy.ops.wm.obj_import(filepath=str(RAW / 'skyrim-glass-shield/source/extracted/GlassShield_curved.obj'))
    obj = next(o for o in bpy.data.objects if o.type == 'MESH')
    delete_islands(obj, lambda comp, lo, hi: len(comp) < 500 and lo.x < -1.20 and hi.y < 0.65 and lo.y > -0.65)
    mat_body = make_mat('Crystal Shield Frame', TEX_TMP / 'crystal_body_albedo.jpg', metallic=0.45, roughness=0.34,
                        rough_map=TEX_TMP / 'crystal_body_rough.jpg', metal_map=TEX_TMP / 'crystal_body_metal.jpg',
                        normal_map=TEX_TMP / 'crystal_body_norm.png', normal_strength=0.32)
    mat_gem = make_mat('Crystal Shield Gem', TEX_TMP / 'crystal_gem_albedo.jpg', metallic=0.14, roughness=0.22,
                       rough_map=TEX_TMP / 'crystal_gem_rough.jpg', normal_map=TEX_TMP / 'crystal_gem_norm.png',
                       normal_strength=0.30, emissive_color=(0.14, 0.58, 0.48), emissive_strength=0.10)
    obj.data.materials[0] = mat_body
    if len(obj.data.materials) > 1:
        obj.data.materials[1] = mat_gem
    rot_m = Matrix.Rotation(-math.pi / 2, 4, 'Z')
    obj = join_and_normalize('crystal-shield board', [obj], target_height=0.60, target_width=0.47,
                             y_depth_scale=0.80, rot_matrix=rot_m)
    export_shield_glb(obj, 'crystal-shield.glb')


if __name__ == '__main__':
    build_stop_shield()
    build_police_shield()
    build_roman_shield()
    build_viking_shield()
    build_american_shield()
    build_dragon_shield()
    build_crystal_shield()
    print('ALL_7_SHIELDS_PREPARED', flush=True)
