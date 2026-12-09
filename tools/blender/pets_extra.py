"""Four new stylized procedural companion pets for Class Odyssey:
  - pocket-turtle : compact domed green/gold shell turtle on the ground (~0.23 m)
  - snow-owl      : snowy owl perched on the hero's left shoulder (mount='shoulder')
  - forest-fox    : sleek seated russet fox with fluffy white-tipped tail (~0.46 m)
  - royal-pony    : compact chestnut pony (~0.88 m at withers) with flowing golden mane

Blender coordinates: metres, Z up, front -Y, hero's left side +X.
All parts stay under the triangle budget (< 12k tris per pet) with clean smooth
lofted organic geometry and matte painted materials matching the existing 5 pets.
"""
import math

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

TAU = math.tau


# ------------------------------------------------------------------ primitives

def make_mat(name, hex_color, rough=0.82, metal=0.0, emit=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    h = hex_color.lstrip('#')
    rgb = tuple((int(h[i:i + 2], 16) / 255.0) ** 2.2 for i in (0, 2, 4))
    bsdf.inputs['Base Color'].default_value = (*rgb, 1.0)
    bsdf.inputs['Roughness'].default_value = rough
    bsdf.inputs['Metallic'].default_value = metal
    if emit > 0 and 'Emission Color' in bsdf.inputs:
        bsdf.inputs['Emission Color'].default_value = (*rgb, 1.0)
        bsdf.inputs['Emission Strength'].default_value = emit
    return mat


def _to_obj(name, bm, mat, smooth=True):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = smooth
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(mat)
    return ob


def loft_tube(name, stations, mat, n_ring=20, cap_start=True, cap_end=True, smooth=True):
    """Loft a smooth organic body/limb along stations: list of (center, rx, ry) or
    (center, side_vec, up_vec, rx, ry)."""
    bm = bmesh.new()
    rings = []
    pts = [Vector(st[0]) for st in stations]
    for j, st in enumerate(stations):
        c = Vector(st[0])
        if len(st) == 3:
            rx, ry = st[1], st[2]
            tang = (pts[min(len(pts) - 1, j + 1)] - pts[max(0, j - 1)]).normalized()
            side = tang.cross(Vector((0, 0, 1)))
            if side.length < 0.05:
                side = Vector((1, 0, 0))
            side.normalize()
            up = side.cross(tang).normalized()
        else:
            side, up, rx, ry = Vector(st[1]).normalized(), Vector(st[2]).normalized(), st[3], st[4]
        ring = [bm.verts.new(c + side * (math.cos(i * TAU / n_ring) * rx) + up * (math.sin(i * TAU / n_ring) * ry))
                for i in range(n_ring)]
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
    return _to_obj(name, bm, mat, smooth)


def ellipsoid(name, center, radii, mat, rot=(0, 0, 0), segs=18, rings=12):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=rings, radius=1.0)
    rx, ry, rz = radii
    rot_m = Euler(rot, 'XYZ').to_matrix()
    c = Vector(center)
    for v in bm.verts:
        p = Vector((v.co.x * rx, v.co.y * ry, v.co.z * rz))
        v.co = rot_m @ p + c
    return _to_obj(name, bm, mat, True)


def cone_part(name, base, tip, r_base, r_tip, mat, segs=14, squash_x=1.0, squash_y=1.0):
    base, tip = Vector(base), Vector(tip)
    axis = (tip - base).normalized()
    side = axis.cross(Vector((0, -1, 0)))
    if side.length < 0.05:
        side = axis.cross(Vector((1, 0, 0)))
    side.normalize()
    up = axis.cross(side).normalized()
    stations = []
    for k in range(5):
        t = k / 4.0
        c = base.lerp(tip, t)
        r = r_base * (1.0 - t) + r_tip * t
        stations.append((c, side, up, max(0.001, r * squash_x), max(0.001, r * squash_y)))
    return loft_tube(name, stations, mat, n_ring=segs)


def add_expressive_eye(parts, prefix, center, forward, radius, iris_mat, dark_mat, white_mat):
    """Layered game-style expressive eye (dark rim + iris + pupil + twin white catchlights)."""
    c = Vector(center)
    f = Vector(forward).normalized()
    side = f.cross(Vector((0, 0, 1)))
    if side.length < 0.05:
        side = Vector((1, 0, 0))
    side.normalize()
    up = side.cross(f).normalized()
    rot = Matrix((side, f, up)).transposed().to_euler()
    parts.append(ellipsoid(f'{prefix} rim', c, (radius * 1.12, radius * 0.62, radius * 1.16), dark_mat, rot, 14, 10))
    parts.append(ellipsoid(f'{prefix} iris', c + f * (radius * 0.30), (radius * 0.90, radius * 0.48, radius * 0.94), iris_mat, rot, 14, 10))
    parts.append(ellipsoid(f'{prefix} pupil', c + f * (radius * 0.56), (radius * 0.52, radius * 0.32, radius * 0.62), dark_mat, rot, 12, 8))
    parts.append(ellipsoid(f'{prefix} glint1', c + f * (radius * 0.76) + up * (radius * 0.34) - side * (radius * 0.24),
                           (radius * 0.24, radius * 0.16, radius * 0.24), white_mat, rot, 8, 6))
    parts.append(ellipsoid(f'{prefix} glint2', c + f * (radius * 0.74) - up * (radius * 0.26) + side * (radius * 0.22),
                           (radius * 0.12, radius * 0.10, radius * 0.12), white_mat, rot, 8, 6))


def join_by_material(parts, pet_id):
    """Group parts per material into clean compact meshes (one mesh per material)."""
    groups = {}
    for ob in parts:
        mat = ob.data.materials[0]
        groups.setdefault(mat.name, (mat, []))[1].append(ob)
    out = []
    for idx, (_mname, (mat, obs)) in enumerate(groups.items()):
        bpy.ops.object.select_all(action='DESELECT')
        for o in obs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = obs[0]
        if len(obs) > 1:
            bpy.ops.object.join()
        merged = bpy.context.view_layer.objects.active
        merged.name = f'Pet / {pet_id} / {idx:02d}'
        merged.data.name = merged.name
        merged.data.materials.clear()
        merged.data.materials.append(mat)
        merged['shop_slot'] = 'pet'
        merged['shop_id'] = pet_id
        out.append(merged)
    return out


# ------------------------------------------------------------------ 1. Turtle

def build_pocket_turtle():
    """Level 5 - Pocket Turtle: compact friendly green turtle with sculpted hexagonal shell."""
    shell_dk = make_mat('Pet / turtle / forest shell', '#2C5E3B', 0.62)
    shell_lt = make_mat('Pet / turtle / golden scute', '#769A4B', 0.68)
    shell_rim = make_mat('Pet / turtle / shell gold rim', '#C49A48', 0.56)
    belly = make_mat('Pet / turtle / cream plastron', '#DFCFA3', 0.80)
    skin = make_mat('Pet / turtle / sage skin', '#669B5A', 0.78)
    skin_dk = make_mat('Pet / turtle / spot dark', '#456D3F', 0.82)
    iris = make_mat('Pet / turtle / warm amber iris', '#C8842A', 0.22)
    dark = make_mat('Pet / turtle / glossy eye dark', '#14161A', 0.14)
    white = make_mat('Pet / turtle / eye catchlight', '#FFFFFF', 0.12, 0, 0.3)

    cx, cy = 0.365, -0.015
    parts = []

    # 1. Domed carapace shell (sculpted oval dome sitting cleanly above legs at z=0.055..0.185).
    bm = bmesh.new()
    nu, nv = 32, 14
    rows = []
    for j in range(nv):
        v = j / (nv - 1)
        phi = v * (math.pi * 0.5)
        r_fac = math.cos(phi) ** 0.88
        rx = 0.098 * r_fac
        ry = 0.122 * r_fac
        z = 0.056 + 0.118 * (math.sin(phi) ** 0.85)
        row = []
        for i in range(nu):
            a = i * TAU / nu
            scallop = 0.004 * math.sin(10 * a) * (1.0 - v) ** 1.5
            row.append(bm.verts.new((cx + (rx + scallop) * math.cos(a), cy + (ry + scallop) * math.sin(a), z)))
        rows.append(row)
    for j in range(nv - 1):
        for i in range(nu):
            ni = (i + 1) % nu
            bm.faces.new((rows[j][i], rows[j][ni], rows[j + 1][ni], rows[j + 1][i]))
    top_v = bm.verts.new((cx, cy, 0.175))
    for i in range(nu):
        bm.faces.new((top_v, rows[-1][i], rows[-1][(i + 1) % nu]))
    parts.append(_to_obj('turtle carapace', bm, shell_dk, True))

    # Golden-edged marginal rim & raised beveled hexagonal scute plates across the dome!
    rim_pts = []
    for i in range(36):
        a = i * TAU / 36
        p = Vector((cx + 0.099 * math.cos(a), cy + 0.123 * math.sin(a), 0.056))
        rim_pts.append((p, Vector((math.cos(a), math.sin(a), 0)), Vector((0, 0, 1)), 0.0085, 0.0095))
    # Close ring cleanly by duplicating first station.
    rim_pts.append(rim_pts[0])
    parts.append(loft_tube('turtle shell rim', rim_pts, shell_rim, n_ring=10, cap_start=False, cap_end=False))

    # 3 dorsal spine scutes + 6 lateral scutes hugging the carapace dome flush!
    for dy, z, rx, ry in ((-0.050, 0.150, 0.034, 0.028), (0.0, 0.168, 0.040, 0.034), (0.050, 0.148, 0.032, 0.028)):
        parts.append(ellipsoid('turtle dorsal scute', (cx, cy + dy, z), (rx, ry, 0.010), shell_lt, (dy * 5.2, 0, 0), 14, 8))
    for s in (-1, 1):
        for dy, z, rx, ry in ((-0.042, 0.118, 0.028, 0.026), (0.004, 0.124, 0.031, 0.030), (0.048, 0.112, 0.025, 0.024)):
            parts.append(ellipsoid('turtle side scute', (cx + s * 0.048, cy + dy, z), (rx, ry, 0.009), shell_lt,
                                   (dy * 3.8, -s * 0.78, 0), 14, 8))

    # Warm cream plastron belly plate underneath the shell.
    parts.append(ellipsoid('turtle plastron', (cx, cy, 0.052), (0.088, 0.110, 0.022), belly, (0, 0, 0), 20, 10))

    # 2. Friendly arched neck & rounded head poking cheerfully forward (-Y)!
    neck_pts = [
        (Vector((cx, cy - 0.095, 0.072)), 0.028, 0.024),
        (Vector((cx, cy - 0.128, 0.096)), 0.025, 0.023),
        (Vector((cx, cy - 0.146, 0.128)), 0.024, 0.023),
    ]
    parts.append(loft_tube('turtle neck', neck_pts, skin, n_ring=16))
    head_c = Vector((cx, cy - 0.168, 0.146))
    parts.append(ellipsoid('turtle head', head_c, (0.036, 0.044, 0.034), skin, (0.14, 0, 0), 20, 14))
    # Cute rounded cheeks & gentle beak snout.
    parts.append(ellipsoid('turtle snout', head_c + Vector((0, -0.028, -0.004)), (0.024, 0.026, 0.020), skin, (0, 0, 0), 14, 10))
    # Subtle dark smile arc & nostrils.
    for s in (-1, 1):
        parts.append(ellipsoid('turtle nostril', head_c + Vector((s * 0.007, -0.050, 0.004)), (0.0028, 0.0022, 0.0024), skin_dk, (0, 0, 0), 8, 6))
        eye_dir = Vector((s * 0.56, -0.80, 0.18)).normalized()
        add_expressive_eye(parts, f'turtle eye {s}', head_c + Vector((s * 0.027, -0.024, 0.011)), eye_dir, 0.0115, iris, dark, white)

    # 3. Four sturdy rounded legs tapering smoothly up inside the plastron + cute stubby tail!
    for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        lx = cx + sx * 0.064
        ly = cy + sy * 0.064
        leg = [
            (Vector((lx - sx * 0.018, ly, 0.068)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.018, 0.020),
            (Vector((lx - sx * 0.006, ly - 0.004, 0.048)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.024, 0.026),
            (Vector((lx + sx * 0.004, ly - 0.008, 0.022)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.024, 0.027),
            (Vector((lx + sx * 0.006, ly - 0.010, 0.004)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.025, 0.029),
        ]
        parts.append(loft_tube('turtle leg', leg, skin, n_ring=14))
        for k in (-1, 0, 1):
            parts.append(ellipsoid('turtle toe', (lx + sx * 0.006 + k * 0.010, ly - 0.035, 0.008), (0.0045, 0.008, 0.006), belly, (0, 0, 0), 8, 6))
    parts.append(cone_part('turtle tail', (cx, cy + 0.105, 0.056), (cx, cy + 0.148, 0.044), 0.018, 0.003, skin, 10))

    objs = join_by_material(parts, 'pocket-turtle')
    # Ground strictly at z = 0.0!
    min_z = min((o.matrix_world @ v.co).z for o in objs for v in o.data.vertices)
    for o in objs:
        o.data.transform(Matrix.Translation((0, 0, -min_z)))
    return objs


# ------------------------------------------------------------------ 2. Snowy Owl

def build_snow_owl(shoulder_anchor=(0.180, -0.012, 1.404)):
    """Level 8 - Snowy Owl: perched majestically on the hero's left shoulder (`mount='shoulder'`)."""
    snow = make_mat('Pet / owl / snowy plumage', '#F2F1EC', 0.86)
    cream = make_mat('Pet / owl / facial disc cream', '#FAF8F2', 0.88)
    slate = make_mat('Pet / owl / barred wing grey', '#767E8A', 0.84)
    charcoal = make_mat('Pet / owl / dark feather tips', '#2C313A', 0.80)
    beak_mat = make_mat('Pet / owl / dark slate beak', '#23262D', 0.36)
    talon_mat = make_mat('Pet / owl / warm amber talons', '#B88438', 0.62)
    iris = make_mat('Pet / owl / luminous gold iris', '#E8A820', 0.16, 0.05, 0.25)
    dark = make_mat('Pet / owl / deep pupil', '#101216', 0.12)
    white = make_mat('Pet / owl / eye catchlight', '#FFFFFF', 0.10, 0, 0.35)

    ax, ay, az = shoulder_anchor
    parts = []

    # 1. Gripping golden-brown owl talons & fluffy white trouser legs right at the shoulder top!
    for s in (-1, 1):
        fx = ax + s * 0.024
        # Fluffy feathered upper ankle.
        parts.append(ellipsoid('owl leg tuft', (fx, ay - 0.002, az + 0.024), (0.016, 0.016, 0.022), snow, (0, 0, 0), 12, 8))
        # Lower tarsus gripping shoulder.
        parts.append(cone_part('owl tarsus', (fx, ay - 0.002, az + 0.018), (fx, ay - 0.004, az + 0.002), 0.0065, 0.0055, talon_mat, 10))
        # Three forward toes & one rear grasping talon hugging the shoulder slope!
        for ang, length in ((-0.45, 0.024), (0.0, 0.028), (0.45, 0.024)):
            tip = Vector((fx + math.sin(ang) * length, ay - 0.004 - math.cos(ang) * length, az - 0.003))
            parts.append(cone_part('owl toe', (fx, ay - 0.004, az + 0.003), tip, 0.0042, 0.0018, talon_mat, 8))
        parts.append(cone_part('owl rear toe', (fx, ay - 0.002, az + 0.003), (fx, ay + 0.020, az - 0.002), 0.0042, 0.0018, talon_mat, 8))

    # 2. Plump upright owl torso angled gently back so tail flows down the back!
    body_c = Vector((ax, ay + 0.008, az + 0.095))
    parts.append(ellipsoid('owl torso', body_c, (0.056, 0.062, 0.078), snow, (-0.22, 0, 0), 22, 16))
    # Soft snowy-cream chest fluff & subtle slate feather bars across chest.
    parts.append(ellipsoid('owl breast fluff', body_c + Vector((0, -0.026, -0.004)), (0.044, 0.042, 0.060), cream, (-0.18, 0, 0), 18, 12))
    for k, dz in enumerate((-0.028, -0.004, 0.020)):
        parts.append(ellipsoid(f'owl chest bar {k}', body_c + Vector((0, -0.052 + abs(dz) * 0.2, dz)),
                               (0.026 - k * 0.003, 0.006, 0.0045), slate, (0, 0, 0), 10, 6))

    # 3. Sculpted folded almond wings on both flanks with flush layered feather bars!
    for s in (-1, 1):
        wc = body_c + Vector((s * 0.046, 0.012, -0.002))
        parts.append(ellipsoid('owl folded wing', wc, (0.022, 0.056, 0.068), snow, (-0.34, s * 0.14, -s * 0.12), 16, 12))
        # Flush slate/charcoal feather bars curving cleanly inside the wing silhouette!
        for k, (dy, dz, r_bar) in enumerate(((-0.012, 0.020, 0.028), (-0.004, -0.005, 0.030), (0.004, -0.028, 0.024))):
            parts.append(ellipsoid('owl wing bar', wc + Vector((s * 0.014, dy, dz)),
                                   (0.007, r_bar, 0.0055), slate if k < 2 else charcoal, (-0.34, s * 0.14, -s * 0.12), 12, 8))

    # 4. Fan-shaped short tail feathers angling cleanly down behind the shoulder (clear of back)!
    tail_base = body_c + Vector((0, 0.048, -0.048))
    for k in (-2, -1, 0, 1, 2):
        tip = tail_base + Vector((k * 0.013, 0.072 - abs(k) * 0.006, -0.078 + abs(k) * 0.006))
        parts.append(cone_part('owl tail feather', tail_base + Vector((k * 0.006, 0, 0)), tip,
                               0.013, 0.009, snow if abs(k) % 2 == 0 else slate, 10, squash_x=1.2, squash_y=0.38))

    # 5. Iconic rounded snowy owl head, heart-shaped facial disc, large golden eyes & curved beak!
    head_c = Vector((ax, ay - 0.010, az + 0.180))
    parts.append(ellipsoid('owl head', head_c, (0.052, 0.050, 0.046), snow, (0.05, 0, 0), 22, 16))
    # Soft curved snowy-slate feather wisps swept gently along the upper brow crown!
    for s in (-1, 1):
        tuft = [
            (head_c + Vector((s * 0.022, -0.004, 0.034)), 0.011, 0.007),
            (head_c + Vector((s * 0.038, 0.008, 0.044)), 0.008, 0.005),
            (head_c + Vector((s * 0.050, 0.022, 0.046)), 0.002, 0.002),
        ]
        parts.append(loft_tube('owl crown tuft', tuft, slate, n_ring=10))
        # Facial disc cheeks framing the huge golden eyes!
        parts.append(ellipsoid('owl facial disc', head_c + Vector((s * 0.022, -0.038, 0.002)),
                               (0.026, 0.016, 0.026), cream, (0, -s * 0.18, 0), 14, 10))
        parts.append(ellipsoid('owl brow rim', head_c + Vector((s * 0.023, -0.040, 0.022)),
                               (0.022, 0.008, 0.0055), slate, (0, -s * 0.22, -s * 0.18), 10, 6))
        eye_dir = Vector((s * 0.22, -0.97, 0.06)).normalized()
        add_expressive_eye(parts, f'owl eye {s}', head_c + Vector((s * 0.022, -0.043, 0.004)), eye_dir, 0.0145, iris, dark, white)

    # Neat hooked dark beak tucked between the two bright eyes!
    beak_pts = [
        (head_c + Vector((0, -0.044, -0.002)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.0095, 0.0105),
        (head_c + Vector((0, -0.058, -0.008)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.0060, 0.0072),
        (head_c + Vector((0, -0.064, -0.020)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.0018, 0.0022),
    ]
    parts.append(loft_tube('owl beak', beak_pts, beak_mat, n_ring=12))

    objs = join_by_material(parts, 'snow-owl')
    for o in objs:
        o['mount'] = 'shoulder'
    return objs


# ------------------------------------------------------------------ 3. Forest Fox

def build_forest_fox():
    """Level 10 - Forest Fox: sleek seated russet fox with white chest ruff & bushy white-tipped tail."""
    fur = make_mat('Pet / fox / russet fur', '#CB5B26', 0.84)
    fur_lt = make_mat('Pet / fox / warm orange highlight', '#DF783C', 0.84)
    cream = make_mat('Pet / fox / fluffy white fur', '#F6F2EA', 0.88)
    dark_fur = make_mat('Pet / fox / charcoal paws and ears', '#252226', 0.82)
    nose_mat = make_mat('Pet / fox / glossy black nose', '#141518', 0.22)
    iris = make_mat('Pet / fox / warm amber iris', '#D98624', 0.18)
    dark = make_mat('Pet / fox / deep eye dark', '#111216', 0.12)
    white = make_mat('Pet / fox / eye catchlight', '#FFFFFF', 0.10, 0, 0.35)

    cx, cy = 0.395, 0.015
    parts = []

    # 1. Seated fox torso sloping cleanly from alert chest down to rounded haunches on the ground!
    torso_pts = [
        (Vector((cx, cy + 0.088, 0.072)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.080, 0.070),
        (Vector((cx, cy + 0.045, 0.135)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.078, 0.078),
        (Vector((cx, cy - 0.015, 0.215)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.070, 0.076),
        (Vector((cx, cy - 0.052, 0.285)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.056, 0.062),
        (Vector((cx, cy - 0.064, 0.338)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.044, 0.048),
    ]
    parts.append(loft_tube('fox torso', torso_pts, fur, n_ring=22))
    # Fluffy layered cream-white chest bib!
    parts.append(ellipsoid('fox chest ruff', (cx, cy - 0.088, 0.238), (0.058, 0.048, 0.086), cream, (0.28, 0, 0), 18, 12))
    parts.append(ellipsoid('fox throat fluff', (cx, cy - 0.095, 0.295), (0.046, 0.036, 0.046), cream, (0.18, 0, 0), 16, 10))

    # 2. Smooth shoulder-blended seated front legs with dark socked paws + folded hind haunches!
    for s in (-1, 1):
        fx = cx + s * 0.039
        parts.append(ellipsoid('fox shoulder blend', (cx + s * 0.036, cy - 0.042, 0.215), (0.028, 0.036, 0.042), fur, (0.20, 0, 0), 14, 10))
        f_leg = [
            (Vector((fx - s * 0.004, cy - 0.052, 0.218)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.025, 0.029),
            (Vector((fx, cy - 0.068, 0.165)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.022, 0.024),
            (Vector((fx, cy - 0.076, 0.118)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.019, 0.021),
        ]
        parts.append(loft_tube('fox upper foreleg', f_leg, fur, n_ring=14))
        f_sock = [
            (Vector((fx, cy - 0.076, 0.122)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.0195, 0.0215),
            (Vector((fx, cy - 0.084, 0.020)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.016, 0.018),
        ]
        parts.append(loft_tube('fox foreleg sock', f_sock, dark_fur, n_ring=14))
        parts.append(ellipsoid('fox front paw', (fx, cy - 0.100, 0.016), (0.020, 0.028, 0.016), dark_fur, (0, 0, 0), 12, 8))

        # Rounded folded hind haunch + tucked hind paw.
        parts.append(ellipsoid('fox hind thigh', (cx + s * 0.064, cy + 0.056, 0.088), (0.044, 0.076, 0.068), fur, (-0.35, 0, s * 0.12), 16, 12))
        parts.append(ellipsoid('fox hind paw', (cx + s * 0.068, cy - 0.018, 0.016), (0.021, 0.036, 0.016), dark_fur, (0, 0, -s * 0.15), 12, 8))

    # 3. Expressive triangular fox head, white cheek ruffs, slender muzzle & tall alert ears!
    head_c = Vector((cx, cy - 0.084, 0.365))
    parts.append(ellipsoid('fox cranium', head_c, (0.058, 0.062, 0.052), fur, (0.08, 0, 0), 20, 14))
    # Fluffy wide white cheek tufts (iconic fox silhouette!).
    for s in (-1, 1):
        parts.append(ellipsoid('fox cheek ruff', head_c + Vector((s * 0.046, -0.012, -0.018)),
                               (0.034, 0.036, 0.024), cream, (0.12, -s * 0.25, s * 0.28), 14, 10))
    # Tapered slender fox snout (orange top bridge + white lower jaw + glossy black button nose).
    snout = [
        (head_c + Vector((0, -0.042, -0.008)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.032, 0.026),
        (head_c + Vector((0, -0.084, -0.016)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.020, 0.018),
        (head_c + Vector((0, -0.114, -0.018)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.011, 0.011),
    ]
    parts.append(loft_tube('fox snout', snout, fur_lt, n_ring=16))
    parts.append(ellipsoid('fox lower muzzle', head_c + Vector((0, -0.072, -0.026)), (0.024, 0.038, 0.014), cream, (0.06, 0, 0), 14, 8))
    parts.append(ellipsoid('fox nose', head_c + Vector((0, -0.122, -0.014)), (0.011, 0.010, 0.009), nose_mat, (0, 0, 0), 12, 8))

    # Tall pointed triangular fox ears with dark tips and cream inner hollows!
    for s in (-1, 1):
        e_base = head_c + Vector((s * 0.036, 0.008, 0.034))
        e_mid = head_c + Vector((s * 0.056, 0.004, 0.082))
        e_tip = head_c + Vector((s * 0.068, 0.000, 0.116))
        parts.append(cone_part('fox ear lower', e_base, e_mid, 0.026, 0.015, fur, 12, squash_x=0.85, squash_y=0.65))
        parts.append(cone_part('fox ear tip', e_mid, e_tip, 0.015, 0.003, dark_fur, 12, squash_x=0.85, squash_y=0.65))
        parts.append(cone_part('fox ear inner', e_base + Vector((0, -0.009, 0.004)), e_mid + Vector((s * 0.004, -0.008, 0.008)),
                               0.016, 0.005, cream, 10, squash_x=0.80, squash_y=0.35))
        eye_dir = Vector((s * 0.44, -0.88, 0.12)).normalized()
        add_expressive_eye(parts, f'fox eye {s}', head_c + Vector((s * 0.029, -0.044, 0.008)), eye_dir, 0.0145, iris, dark, white)

    # 4. Lush curved bushy fox tail sweeping gracefully around the right flank (+X) with seamless white tip!
    tail_orange = [
        (Vector((cx + 0.012, cy + 0.132, 0.068)), 0.028, 0.028),
        (Vector((cx + 0.075, cy + 0.155, 0.072)), 0.048, 0.046),
        (Vector((cx + 0.132, cy + 0.105, 0.082)), 0.060, 0.056),
        (Vector((cx + 0.148, cy + 0.025, 0.088)), 0.060, 0.056),
        (Vector((cx + 0.132, cy - 0.042, 0.085)), 0.050, 0.046),
    ]
    parts.append(loft_tube('fox tail body', tail_orange, fur, n_ring=20, cap_end=True))
    tail_white = [
        (Vector((cx + 0.139, cy - 0.026, 0.086)), 0.054, 0.050),
        (Vector((cx + 0.126, cy - 0.068, 0.085)), 0.047, 0.043),
        (Vector((cx + 0.102, cy - 0.102, 0.084)), 0.032, 0.030),
        (Vector((cx + 0.076, cy - 0.126, 0.082)), 0.008, 0.008),
    ]
    parts.append(loft_tube('fox tail white tip', tail_white, cream, n_ring=20, cap_start=True))

    objs = join_by_material(parts, 'forest-fox')
    min_z = min((o.matrix_world @ v.co).z for o in objs for v in o.data.vertices)
    for o in objs:
        o.data.transform(Matrix.Translation((0, 0, -min_z)))
    return objs


# ------------------------------------------------------------------ 4. Royal Pony

def build_royal_pony():
    """Level 15 - Royal Pony: compact chestnut pony (~0.88 m at withers) with flowing golden mane & royal blanket."""
    coat = make_mat('Pet / pony / chestnut coat', '#8D4926', 0.78)
    coat_lt = make_mat('Pet / pony / warm muzzle', '#A9613B', 0.80)
    mane = make_mat('Pet / pony / golden cream mane', '#E9D396', 0.76)
    cream = make_mat('Pet / pony / blaze and socks', '#F2EBDC', 0.82)
    hoof = make_mat('Pet / pony / glossy dark hoof', '#282320', 0.36)
    blanket = make_mat('Pet / pony / royal sapphire blanket', '#1E4288', 0.80)
    gold = make_mat('Pet / pony / royal gold trim', '#D8AA3C', 0.28, 0.88)
    leather = make_mat('Pet / pony / saddle leather', '#4E2D1A', 0.62)
    iris = make_mat('Pet / pony / warm hazel iris', '#7A4620', 0.18)
    dark = make_mat('Pet / pony / glossy eye dark', '#121317', 0.12)
    white = make_mat('Pet / pony / eye catchlight', '#FFFFFF', 0.10, 0, 0.35)

    cx, cy = 0.56, 0.03
    parts = []

    # 1. Compact muscular pony barrel (withers at z ≈ 0.86 m, standing proudly beside hero)!
    barrel = [
        (Vector((cx, cy - 0.34, 0.66)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.125, 0.135),
        (Vector((cx, cy - 0.20, 0.69)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.165, 0.175),
        (Vector((cx, cy - 0.02, 0.68)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.172, 0.168),
        (Vector((cx, cy + 0.18, 0.71)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.170, 0.176),
        (Vector((cx, cy + 0.35, 0.69)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.135, 0.145),
    ]
    parts.append(loft_tube('pony barrel', barrel, coat, n_ring=24))
    # Rounded chest & strong croup/rump.
    parts.append(ellipsoid('pony chest', (cx, cy - 0.31, 0.65), (0.148, 0.115, 0.145), coat, (0, 0, 0), 18, 12))
    parts.append(ellipsoid('pony rump', (cx, cy + 0.31, 0.69), (0.156, 0.135, 0.155), coat, (0, 0, 0), 18, 12))

    # 2. Graceful arched neck smoothly blended into chest & withers + sculpted pony head!
    neck = [
        (Vector((cx, cy - 0.25, 0.69)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.132, 0.148),
        (Vector((cx, cy - 0.30, 0.78)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.105, 0.128),
        (Vector((cx, cy - 0.35, 0.89)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.086, 0.108),
        (Vector((cx, cy - 0.39, 1.00)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.072, 0.086),
    ]
    parts.append(loft_tube('pony neck', neck, coat, n_ring=22))

    head_c = Vector((cx, cy - 0.44, 1.035))
    parts.append(ellipsoid('pony cranium', head_c, (0.082, 0.095, 0.078), coat, (0.28, 0, 0), 20, 14))
    # Sculpted tapered equine muzzle + soft velvet nose + creamy white blaze!
    muzzle = [
        (head_c + Vector((0, -0.055, -0.028)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.068, 0.062),
        (head_c + Vector((0, -0.135, -0.078)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.052, 0.048),
        (head_c + Vector((0, -0.195, -0.112)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.048, 0.044),
    ]
    parts.append(loft_tube('pony muzzle', muzzle, coat, n_ring=18))
    parts.append(ellipsoid('pony velvet nose', head_c + Vector((0, -0.205, -0.118)), (0.046, 0.036, 0.042), coat_lt, (0.35, 0, 0), 16, 10))
    # Iconic cream-white nose blaze running down the forehead & bridge!
    blaze = [
        (head_c + Vector((0, -0.062, 0.025)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.024, 0.010),
        (head_c + Vector((0, -0.125, -0.028)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.018, 0.008),
        (head_c + Vector((0, -0.185, -0.076)), Vector((1, 0, 0)), Vector((0, 0, 1)), 0.014, 0.008),
    ]
    parts.append(loft_tube('pony white blaze', blaze, cream, n_ring=12))
    # Nostrils, perky curved ears & expressive warm hazel eyes!
    for s in (-1, 1):
        parts.append(ellipsoid('pony nostril', head_c + Vector((s * 0.026, -0.226, -0.106)), (0.009, 0.006, 0.011), hoof, (0.2, s * 0.3, 0), 8, 6))
        e_b = head_c + Vector((s * 0.048, 0.018, 0.058))
        e_t = head_c + Vector((s * 0.062, 0.002, 0.148))
        parts.append(cone_part('pony ear', e_b, e_t, 0.028, 0.006, coat, 12, squash_x=0.75, squash_y=0.95))
        parts.append(cone_part('pony ear inner', e_b + Vector((0, -0.008, 0.006)), e_t + Vector((0, -0.006, -0.012)),
                               0.016, 0.003, coat_lt, 10, squash_x=0.65, squash_y=0.45))
        eye_dir = Vector((s * 0.78, -0.60, 0.10)).normalized()
        add_expressive_eye(parts, f'pony eye {s}', head_c + Vector((s * 0.068, -0.056, 0.004)), eye_dir, 0.0185, iris, dark, white)

    # 3. Four sturdy shoulder/hip-blended pony legs with white fetlock socks & dark glossy hooves!
    for sx, sy, y_off in ((-1, -1, -0.24), (1, -1, -0.24), (-1, 1, 0.24), (1, 1, 0.24)):
        lx = cx + sx * 0.098
        ly = cy + y_off
        if sy < 0:
            parts.append(ellipsoid('pony shoulder blend', (lx - sx * 0.008, ly + 0.015, 0.62), (0.068, 0.085, 0.092), coat, (0.15, 0, 0), 14, 10))
            upper = [
                (Vector((lx - sx * 0.006, ly + 0.005, 0.63)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.062, 0.076),
                (Vector((lx, ly - 0.006, 0.48)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.044, 0.050),
                (Vector((lx, ly - 0.010, 0.34)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.036, 0.038),
                (Vector((lx, ly - 0.010, 0.21)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.031, 0.033),
            ]
        else:
            parts.append(ellipsoid('pony hip blend', (lx - sx * 0.008, ly - 0.005, 0.65), (0.074, 0.105, 0.102), coat, (-0.18, 0, 0), 14, 10))
            upper = [
                (Vector((lx - sx * 0.006, ly, 0.65)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.068, 0.092),
                (Vector((lx, ly + 0.032, 0.50)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.048, 0.064),
                (Vector((lx, ly + 0.046, 0.39)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.038, 0.046),
                (Vector((lx, ly + 0.025, 0.21)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.031, 0.033),
            ]
        parts.append(loft_tube('pony upper leg', upper, coat, n_ring=14))
        y_bot = ly - 0.01 if sy < 0 else ly + 0.025
        sock = [
            (Vector((lx, y_bot, 0.22)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.031, 0.033),
            (Vector((lx, y_bot - 0.008, 0.10)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.036, 0.038),
            (Vector((lx, y_bot - 0.016, 0.06)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.034, 0.036),
        ]
        parts.append(loft_tube('pony fetlock sock', sock, cream, n_ring=14))
        hoof_pts = [
            (Vector((lx, y_bot - 0.016, 0.062)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.036, 0.038),
            (Vector((lx, y_bot - 0.020, 0.002)), Vector((1, 0, 0)), Vector((0, 1, 0)), 0.044, 0.048),
        ]
        parts.append(loft_tube('pony hoof', hoof_pts, hoof, n_ring=14))

    # 4. Lush sculpted flowing golden-cream mane (forelock + 7 layered neck waves) + sweeping tail!
    # Forelock tuft curving forward between the ears!
    forelock = [
        (head_c + Vector((0, 0.01, 0.072)), 0.024, 0.016),
        (head_c + Vector((0.012, -0.055, 0.068)), 0.028, 0.018),
        (head_c + Vector((0.028, -0.102, 0.022)), 0.016, 0.012),
        (head_c + Vector((0.034, -0.118, -0.022)), 0.004, 0.004),
    ]
    parts.append(loft_tube('pony forelock', forelock, mane, n_ring=12))
    # Layered cascading mane locks flowing down the crest & right side of the neck!
    for k in range(7):
        t = k / 6.0
        root = Vector((cx + 0.015, cy - 0.38 + t * 0.16, 1.04 - t * 0.22))
        mid = root + Vector((0.075, 0.015 + 0.012 * math.sin(k * 1.4), -0.055))
        tip = root + Vector((0.092, 0.035 + 0.015 * math.cos(k * 1.3), -0.165 - 0.02 * (k % 2)))
        parts.append(loft_tube(f'pony mane lock {k}', [
            (root, 0.034, 0.026),
            (root.lerp(mid, 0.55), 0.038, 0.024),
            (mid, 0.032, 0.020),
            (tip, 0.005, 0.004),
        ], mane, n_ring=12))

    # Lush smoothly curved golden pony tail cascading from the rump down to the hocks!
    tail_main = [
        (Vector((cx, cy + 0.40, 0.74)), 0.034, 0.032),
        (Vector((cx, cy + 0.47, 0.71)), 0.048, 0.046),
        (Vector((cx + 0.006, cy + 0.52, 0.63)), 0.058, 0.055),
        (Vector((cx + 0.012, cy + 0.54, 0.51)), 0.062, 0.058),
        (Vector((cx + 0.018, cy + 0.54, 0.39)), 0.055, 0.052),
        (Vector((cx + 0.020, cy + 0.52, 0.28)), 0.040, 0.038),
        (Vector((cx + 0.015, cy + 0.50, 0.18)), 0.008, 0.008),
    ]
    parts.append(loft_tube('pony sweeping tail', tail_main, mane, n_ring=18))

    # 5. Royal sapphire saddle blanket with flush gold piping following its EXACT hem!
    bm_bl = bmesh.new()
    rows_bl = []
    pts_bl = []
    for j in range(9):
        v = j / 8.0
        y = cy - 0.18 + v * 0.36
        row = []
        prow = []
        for i in range(17):
            a = -0.32 + (math.pi + 0.64) * (i / 16.0)
            p = Vector((cx + 0.180 * math.cos(a), y, 0.695 + 0.176 * math.sin(a)))
            row.append(bm_bl.verts.new(p))
            prow.append(p)
        rows_bl.append(row)
        pts_bl.append(prow)
    for j in range(8):
        for i in range(16):
            bm_bl.faces.new((rows_bl[j][i], rows_bl[j][i + 1], rows_bl[j + 1][i + 1], rows_bl[j + 1][i]))
    bl_obj = _to_obj('pony royal blanket', bm_bl, blanket, True)
    sol = bl_obj.modifiers.new('Blanket thickness', 'SOLIDIFY')
    sol.thickness = 0.008; sol.offset = 1.0
    bpy.context.view_layer.objects.active = bl_obj
    bpy.ops.object.modifier_apply(modifier=sol.name)
    parts.append(bl_obj)

    # Gold border piping hugging the EXACT left, right, front & back edges of the sapphire blanket!
    for side_idx in (0, -1):
        edge = [(row[side_idx] + Vector((0.007 if side_idx == 0 else -0.007, 0, -0.002)), 0.007, 0.007) for row in pts_bl]
        parts.append(loft_tube('pony blanket gold side', edge, gold, n_ring=8))
    for end_row in (pts_bl[0], pts_bl[-1]):
        arc = [(p + Vector((0, -0.004 if end_row is pts_bl[0] else 0.004, 0.004)), 0.006, 0.006) for p in end_row]
        parts.append(loft_tube('pony blanket gold end', arc, gold, n_ring=8))
    # Sculpted brown leather saddle seat + pommel + cantle!
    parts.append(ellipsoid('pony leather saddle', (cx, cy + 0.00, 0.858), (0.135, 0.145, 0.042), leather, (0, 0, 0), 18, 10))
    parts.append(ellipsoid('pony saddle cantle', (cx, cy + 0.115, 0.888), (0.110, 0.036, 0.042), leather, (-0.35, 0, 0), 14, 8))
    parts.append(ellipsoid('pony saddle pommel', (cx, cy - 0.115, 0.882), (0.095, 0.032, 0.036), leather, (0.35, 0, 0), 14, 8))
    # Neat leather bridle straps routed cleanly BELOW the eyes + gold cheek rings!
    nose_band = [((head_c + Vector((math.cos(i * TAU / 20) * 0.056, -0.150 + math.sin(i * TAU / 20) * 0.015,
                                     -0.088 + math.sin(i * TAU / 20) * 0.050))), 0.006, 0.006) for i in range(21)]
    parts.append(loft_tube('pony bridle noseband', nose_band, leather, n_ring=8, cap_start=False, cap_end=False))
    for s in (-1, 1):
        cheek = [
            (head_c + Vector((s * 0.056, -0.150, -0.088)), 0.0055, 0.0055),
            (head_c + Vector((s * 0.072, -0.082, -0.054)), 0.0055, 0.0055),
            (head_c + Vector((s * 0.072, -0.018, -0.010)), 0.0055, 0.0055),
            (head_c + Vector((s * 0.058, 0.022, 0.042)), 0.0055, 0.0055),
        ]
        parts.append(loft_tube('pony bridle cheek', cheek, leather, n_ring=8))
        parts.append(ellipsoid('pony bridle ring', head_c + Vector((s * 0.060, -0.155, -0.092)), (0.008, 0.014, 0.014), gold, (0, 0, 0), 10, 8))

    objs = join_by_material(parts, 'royal-pony')
    min_z = min((o.matrix_world @ v.co).z for o in objs for v in o.data.vertices)
    for o in objs:
        o.data.transform(Matrix.Translation((0, 0, -min_z)))
    return objs


BUILDERS = {
    'pocket-turtle': build_pocket_turtle,
    'snow-owl':      build_snow_owl,
    'forest-fox':    build_forest_fox,
    'royal-pony':    build_royal_pony,
}
