"""Interchangeable shoes for Class Odyssey, modelled procedurally in Blender.

Eight authored pairs (Flip-Flops through Cowboy Boots) complement the delivered
`classic-shoes` boots detached from the base trousers. Every pair is built in
world space (metres, Z up, front at -Y, ground plane z = 0) with authentic
left/right foot asymmetry and fitted directly to each character's measured leg
profile (`legs.sample(side, z)`).

`build(emit, legs)` creates every shoe pair and hands each merged material part
to `emit(obj, item_id, part_name, material_key)`. Parts emitted with
`material_key == 'skin'` receive the hero's tone-tinted body skin shader.
"""
import math

import bmesh
import bpy
from mathutils import Matrix, Vector

TAU = math.tau
FCX = 0.1134  # Foot X centre (both Noa and Mila share identical foot bounds).

# Material keys -> (name, colour, roughness, metallic, emission).
MATERIALS = {
    'rubber-white': ('Crisp white rubber', '#EFF2F6', .62, 0.0, 0),
    'rubber-dark': ('Dark tread rubber', '#232832', .78, 0.0, 0),
    'rubber-yellow': ('Gloss yellow boot rubber', '#EBB51F', .22, 0.0, 0),
    'rubber-navy': ('Deep navy boot trim', '#1D293B', .42, 0.0, 0),
    'foam-teal': ('Turquoise sandal footbed', '#1EA8B8', .68, 0.0, 0),
    'strap-coral': ('Coral summer strap', '#E65E3F', .44, 0.0, 0),
    'sneaker-white': ('Sport white leather', '#F2F4F8', .52, 0.0, 0),
    'sneaker-blue': ('Royal sneaker accent', '#1F56B8', .48, 0.0, 0),
    'sneaker-red': ('Sport crimson tab', '#D63838', .48, 0.0, 0),
    'lace-cream': ('Woven cream laces', '#EDE6D4', .86, 0.0, 0),
    'leather-chestnut': ('Chestnut boot leather', '#6E3E22', .58, 0.0, 0),
    'leather-suede': ('Warm tan boot suede', '#B58354', .84, 0.0, 0),
    'leather-saddle': ('Saddle hiking leather', '#87532B', .64, 0.0, 0),
    'leather-dark': ('Dark espresso leather', '#3B2518', .62, 0.0, 0),
    'leather-roman': ('Tanned gladiator leather', '#7A4624', .62, 0.0, 0),
    'leather-patent': ('Gloss black patent leather', '#14161C', .15, 0.05, 0),
    'sole-mahogany': ('Polished mahogany welt', '#4A2818', .44, 0.0, 0),
    'cowboy-cognac': ('Cognac western leather', '#914620', .54, 0.0, 0),
    'cowboy-shaft': ('Mahogany western shaft', '#4D2212', .58, 0.0, 0),
    'stitch-gold': ('Western gold stitching', '#DFB654', .42, .25, 0),
    'brass': ('Antique brass hardware', '#B58B3B', .28, .92, 0),
    'steel': ('Burnished silver steel', '#C2CCD4', .20, .95, 0),
}


def _smooth01(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _merge_parts(name, objs):
    """Merge temporary mesh objects into one clean mesh."""
    bm = bmesh.new()
    for obj in objs:
        bm.from_mesh(obj.data)
        bpy.data.objects.remove(obj, do_unlink=True)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    data = bpy.data.meshes.new(name)
    bm.to_mesh(data)
    bm.free()
    for poly in data.polygons:
        poly.use_smooth = True
    out = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(out)
    return out


def _make_mesh(name, verts, faces, smooth=True):
    data = bpy.data.meshes.new(name)
    data.from_pydata([tuple(v) for v in verts], [], faces)
    data.update()
    for poly in data.polygons:
        poly.use_smooth = smooth
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _loft(name, rows, closed=True, cap_bottom=False, cap_top=False, smooth=True):
    m = len(rows[0])
    verts = [p for row in rows for p in row]
    faces = []
    for j in range(len(rows) - 1):
        for i in range(m if closed else m - 1):
            ni = (i + 1) % m
            faces.append((j * m + i, j * m + ni, (j + 1) * m + ni, (j + 1) * m + i))
    if cap_bottom and closed:
        c = sum(rows[0], Vector()) / m
        ci = len(verts); verts.append(c)
        for i in range(m):
            faces.append((ci, (i + 1) % m, i))
    if cap_top and closed:
        top_off = (len(rows) - 1) * m
        c = sum(rows[-1], Vector()) / m
        ci = len(verts); verts.append(c)
        for i in range(m):
            faces.append((ci, top_off + i, top_off + (i + 1) % m))
    obj = _make_mesh(name, verts, faces, smooth)
    bm = bmesh.new(); bm.from_mesh(obj.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data); bm.free(); obj.data.update()
    return obj


def _tube(name, points, radius, closed=False, segs=10):
    """Sweep a circular or elliptic `(rx, rz)` tube along a 3D polyline."""
    rx, rz = radius if isinstance(radius, tuple) else (radius, radius)
    n = len(points)
    rows = []
    prev_u = None
    for idx, p in enumerate(points):
        if closed:
            t = (points[(idx + 1) % n] - points[(idx - 1) % n])
        elif idx == 0:
            t = points[1] - points[0]
        elif idx == n - 1:
            t = points[-1] - points[-2]
        else:
            t = points[idx + 1] - points[idx - 1]
        if t.length < 1e-6:
            t = Vector((0, 0, 1))
        else:
            t.normalize()
        ref = Vector((0, 0, 1)) if abs(t.z) < 0.88 else Vector((1, 0, 0))
        u = t.cross(ref).normalized()
        if prev_u is not None and u.dot(prev_u) < 0:
            u = -u
        prev_u = u
        v = t.cross(u).normalized()
        row = []
        for k in range(segs):
            a = k * TAU / segs
            row.append(p + u * (math.cos(a) * rx) + v * (math.sin(a) * rz))
        rows.append(row)
    if closed:
        rows.append(rows[0])
    return _loft(name, rows, closed=True, cap_bottom=not closed, cap_top=not closed)


def _box_mesh(name, center, size, rot=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    sx, sy, sz = size
    for v in bm.verts:
        v.co.x *= sx; v.co.y *= sy; v.co.z *= sz
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=min(size) * .16, segments=2, affect='EDGES')
    mat = Matrix.Translation(center) @ (rot.to_matrix().to_4x4() if rot else Matrix.Identity(4))
    bmesh.ops.transform(bm, matrix=mat, verts=bm.verts)
    data = bpy.data.meshes.new(name)
    bm.to_mesh(data); bm.free()
    for p in data.polygons: p.use_smooth = True
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _sphere_mesh(name, center, radii, segs=16, rings=10):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=rings, radius=1.0)
    rx, ry, rz = radii if isinstance(radii, tuple) else (radii, radii, radii)
    for v in bm.verts:
        v.co = Vector((v.co.x * rx + center.x, v.co.y * ry + center.y, v.co.z * rz + center.z))
    data = bpy.data.meshes.new(name)
    bm.to_mesh(data); bm.free()
    for p in data.polygons: p.use_smooth = True
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _slice_overlay(name, source_obj, y_cut, keep_front=True, z_min=0.025, z_max=1.0, offset=0.0022, thickness=0.0024):
    """Create a 100%-flush fitted overlay (toe cap, heel counter) with a razor-sharp bisected edge."""
    bm = bmesh.new()
    bm.from_mesh(source_obj.data)
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
                           plane_co=(0.0, y_cut, 0.0), plane_no=(0.0, 1.0, 0.0),
                           clear_outer=keep_front, clear_inner=not keep_front)
    if z_min > 0.0:
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
                               plane_co=(0.0, 0.0, z_min), plane_no=(0.0, 0.0, 1.0), clear_inner=True)
    if z_max < 0.99:
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
                               plane_co=(0.0, 0.0, z_max), plane_no=(0.0, 0.0, 1.0), clear_outer=True)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bm.normal_update()
    for v in bm.verts:
        v.co += v.normal * offset
    ret = bmesh.ops.extrude_face_region(bm, geom=bm.faces[:])
    ext_verts = [g for g in ret['geom'] if isinstance(g, bmesh.types.BMVert)]
    for v in ext_verts:
        v.co -= v.normal * thickness
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    data = bpy.data.meshes.new(name)
    bm.to_mesh(data); bm.free()
    for p in data.polygons: p.use_smooth = True
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _surface_seam_arc(name, source_obj, y_cut, radius=0.0020, offset=0.0014):
    """Extract a crisp flush seam curve right across `source_obj` at `y = y_cut`."""
    bm = bmesh.new(); bm.from_mesh(source_obj.data)
    res = bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
                                 plane_co=(0.0, y_cut, 0.0), plane_no=(0.0, 1.0, 0.0))
    cut_verts = [g for g in res['geom_cut'] if isinstance(g, bmesh.types.BMVert)]
    bm.normal_update()
    # Keep upper arch vertices (above the flat bottom cap) ordered left-to-right.
    z_min = min((v.co.z for v in cut_verts), default=0.0)
    pts = [(v.co + v.normal * offset) for v in cut_verts if v.co.z > z_min + 0.004]
    bm.free()
    if len(pts) < 4:
        return None
    pts.sort(key=lambda p: p.x)
    return _tube(name, pts, radius, closed=False, segs=6)


# ----------------------------------------------------------- anatomical foot last

def _foot_ring(side, z, y_toe=-0.214, y_heel=0.086, scale_w=1.0, pointed=0.0, arch_pinch=0.08, n=36):
    """2D anatomical shoe-last cross-section at height `z` with realistic left/right asymmetry.
    `side = +1` is left foot (+X); medial/big-toe edge is toward `x = 0` (-side).
    """
    cx = side * FCX
    y_mid = (y_toe + y_heel) * 0.5
    half_len = (y_heel - y_toe) * 0.5
    pts = []
    for i in range(n):
        a = i * TAU / n
        cy_raw = -math.cos(a)  # -1 at toe, +1 at heel
        cx_raw = math.sin(a)   # +1 outer, -1 inner
        u = (1.0 - cy_raw) * 0.5

        w_heel = 0.047
        w_ball = 0.056
        w_base = w_heel * (1.0 - _smooth01((u - 0.15) / 0.50)) + w_ball * _smooth01((u - 0.15) / 0.50)
        if cx_raw < 0:
            arch = math.exp(-((u - 0.36) / 0.18) ** 2)
            w_base *= (1.0 - arch_pinch * arch)
        if u > 0.70:
            t_toe = (u - 0.70) / 0.30
            taper = 1.0 - (0.14 + 0.58 * pointed) * (t_toe ** 1.45)
            w_base *= taper
        y_shift = 0.0
        if u > 0.65 and cx_raw > 0:
            y_shift = 0.013 * (1.0 - 0.55 * pointed) * cx_raw * ((u - 0.65) / 0.35) ** 1.3

        x_local = math.copysign(abs(cx_raw) ** (0.86 + 0.12 * pointed), cx_raw) * w_base * scale_w
        y_local = y_mid + cy_raw * half_len + y_shift
        pts.append(Vector((cx + side * x_local, y_local, z)))
    return pts


def _extruded_sole(name, side, z0, z1, y_toe=-0.214, y_heel=0.086, scale_w=1.0,
                   pointed=0.0, toe_spring=0.005, heel_height=0.0, arch_cut=0.0, bevel=0.0025):
    """Build a solid ground-flat shoe sole (`z0`..`z1`) with optional heel & arch cutout."""
    def lift_row(z, shrink, is_bottom=False):
        ring = _foot_ring(side, z, y_toe, y_heel, scale_w * shrink, pointed)
        out = []
        for p in ring:
            u = (y_heel - p.y) / max(0.01, y_heel - y_toe)
            dz = 0.0
            if u > 0.78:
                dz += toe_spring * ((u - 0.78) / 0.22) ** 1.8
            if is_bottom and arch_cut > 0 and 0.26 < u < 0.56:
                dz += arch_cut * math.sin(math.pi * (u - 0.26) / 0.30)
            if not is_bottom and heel_height > 0 and u < 0.30:
                dz += heel_height * _smooth01((0.30 - u) / 0.14)
            out.append(Vector((p.x, p.y, max(z0, p.z + dz))))
        return out

    rows = [
        lift_row(z0, 0.96, is_bottom=True),
        lift_row(z0 + bevel, 1.00, is_bottom=True),
        lift_row(z1 - bevel, 1.00, is_bottom=False),
        lift_row(z1, 0.97, is_bottom=False),
    ]
    return _loft(name, rows, closed=True, cap_bottom=True, cap_top=True)


def _vamp_upper(name, side, z_base, z_collar, y_toe=-0.212, y_heel=0.085, scale_w=0.98,
                pointed=0.0, toe_height=0.050, instep_height=0.088, collar_y_front=-0.045,
                collar_y_back=0.080, collar_rx=0.047, collar_dip=0.0, n=36, v_steps=10):
    """Smooth sculpted closed shoe upper from sole welt (`z_base`) to ankle collar (`z_collar`)."""
    cx = side * FCX
    base_ring = _foot_ring(side, z_base, y_toe, y_heel, scale_w, pointed, n=n)
    collar_cy = (collar_y_front + collar_y_back) * 0.5
    collar_ry = (collar_y_back - collar_y_front) * 0.5

    rows = []
    for j in range(v_steps + 1):
        v = j / float(v_steps)
        row = []
        for i in range(n):
            a = i * TAU / n
            bp = base_ring[i]
            cy_c = -math.cos(a)
            cx_c = math.sin(a)
            dip = collar_dip * math.exp(-((abs(cx_c) - 0.92) / 0.35) ** 2) if collar_dip else 0.0
            cp = Vector((cx + side * cx_c * collar_rx, collar_cy + cy_c * collar_ry, z_collar - dip))

            front_w = _smooth01((-math.cos(a) + 0.35) / 1.35)
            xy_t = (v ** (1.75 if front_w > 0.5 else 0.95))
            puff = 1.0 + 0.045 * math.sin(math.pi * v) * (1.0 - 0.4 * front_w)
            x = cx + ((bp.x - cx) * (1.0 - xy_t) + (cp.x - cx) * xy_t) * puff
            y = bp.y * (1.0 - xy_t) + cp.y * xy_t

            z_front = z_base + (toe_height - z_base) * _smooth01(v / 0.42) + (z_collar - toe_height) * (_smooth01((v - 0.35) / 0.65) ** 1.15)
            z_instep = z_base + (instep_height - z_base) * math.sin(math.pi * 0.5 * v) + (z_collar - instep_height) * (v ** 1.4)
            z_back = z_base + (cp.z - z_base) * v
            z = z_back * (1.0 - front_w) + (z_front * 0.65 + z_instep * 0.35) * front_w
            row.append(Vector((x, y, z)))
        rows.append(row)
    return _loft(name, rows, closed=True, cap_bottom=True, cap_top=False), rows[-1]


def _boot_shaft(name, side, legs, bottom_ring, z_top, clearance=0.015, top_flare=0.005,
                scallop=0.0, n=36):
    """Extend a boot seamlessly from `bottom_ring` up the hero's measured calf to `z_top`."""
    z0 = sum(p.z for p in bottom_ring) / len(bottom_ring)
    m = len(bottom_ring)
    zs = [z0 + (z_top - z0) * (k / 6.0) for k in range(1, 7)]
    rows = [bottom_ring]
    for idx, z in enumerate(zs):
        u = (idx + 1) / len(zs)
        row = []
        for i in range(m):
            a = i * TAU / m
            dx = side * math.sin(a)
            dy = -math.cos(a)
            leg_a = math.atan2(dy, dx)
            p_leg = legs.point(side, z, leg_a, clearance + top_flare * u)
            t = _smooth01(u / 0.55)
            p0 = bottom_ring[i]
            x = p0.x * (1.0 - t) + p_leg.x * t
            y = p0.y * (1.0 - t) + p_leg.y * t
            dz = 0.0
            if scallop and u > 0.45:
                dz = -scallop * math.cos(2.0 * a) * _smooth01((u - 0.45) / 0.55)
            row.append(Vector((x, y, z + dz)))
        rows.append(row)
    lip = []
    top_c = sum(rows[-1], Vector()) / m
    for p in rows[-1]:
        d = Vector((p.x - top_c.x, p.y - top_c.y, 0.0))
        lip.append(Vector((p.x - d.x * 0.14, p.y - d.y * 0.14, p.z - 0.008)))
    return _loft(name, rows + [lip], closed=True, cap_bottom=False, cap_top=False), rows[-1]


def _bare_foot(side, legs, z_sole=0.018):
    """Sculpted tone-matched stylized bare foot with 5 natural toes for open sandals/flip-flops."""
    cx = side * FCX
    parts = []
    foot_main, collar = _vamp_upper(
        'bare foot body', side,
        z_base=z_sole, z_collar=0.095,
        y_toe=-0.168, y_heel=0.080,
        scale_w=0.89, pointed=0.0,
        toe_height=z_sole + 0.024, instep_height=z_sole + 0.054,
        collar_y_front=-0.032, collar_y_back=0.063,
        collar_rx=0.041, n=32
    )
    parts.append(foot_main)
    # Taper gently inward into the hero's real bare ankle (`z = 0.095 -> 0.106`) so zero edge rim shows.
    ankle_hi = []
    for i in range(len(collar)):
        a = i * TAU / len(collar)
        dx, dy = side * math.sin(a), -math.cos(a)
        ankle_hi.append(legs.point(side, 0.105, math.atan2(dy, dx), -0.0035))
    parts.append(_loft('bare ankle blend', [collar, ankle_hi], closed=True))

    # 5 closely-set stylized rounded toes blending organically into the forefoot.
    toe_specs = [
        (-0.028, -0.183, 0.0135, 0.021, 0.0110),  # Big toe
        (-0.008, -0.184, 0.0098, 0.019, 0.0095),  # 2nd toe
        ( 0.008, -0.179, 0.0090, 0.017, 0.0088),  # 3rd toe
        ( 0.022, -0.172, 0.0084, 0.015, 0.0082),  # 4th toe
        ( 0.034, -0.164, 0.0078, 0.013, 0.0076),  # Little toe
    ]
    for ox, yt, rx, ry, rz in toe_specs:
        tc = Vector((cx + side * ox, yt, z_sole + rz * 0.90))
        parts.append(_sphere_mesh('bare toe', tc, (rx, ry, rz), segs=12, rings=8))
    return _merge_parts('bare foot', parts)


# ----------------------------------------------------------- 8 authored shoes

def _flip_flops(legs):
    """Level 3 - Flip-Flops: dual-layer turquoise/white EVA sole, coral Y-strap & tone-matched bare feet."""
    buckets = {'rubber-white': [], 'foam-teal': [], 'strap-coral': [], 'skin': []}
    for side in (-1, 1):
        cx = side * FCX
        buckets['rubber-white'].append(_extruded_sole(
            'flipflop tread', side, 0.000, 0.008, y_toe=-0.214, y_heel=0.084, scale_w=1.01, toe_spring=0.006, bevel=0.0015
        ))
        buckets['foam-teal'].append(_extruded_sole(
            'flipflop footbed', side, 0.007, 0.019, y_toe=-0.212, y_heel=0.083, scale_w=0.99, toe_spring=0.006, bevel=0.0020
        ))
        buckets['skin'].append(_bare_foot(side, legs, z_sole=0.018))
        post_x = cx - side * 0.0180
        post_y = -0.165
        apex = Vector((post_x, post_y + 0.022, 0.046))
        buckets['strap-coral'].append(_tube(
            'flipflop toe post',
            [Vector((post_x, post_y, 0.017)), Vector((post_x, post_y + 0.008, 0.034)), apex],
            0.0044, segs=8
        ))
        for edge_sign, y_anchor, x_off in ((-1, -0.050, -0.044), (1, -0.044, 0.047)):
            anchor = Vector((cx + side * x_off, y_anchor, 0.016))
            mid1 = Vector((cx + side * (x_off * 0.55 - (0.012 if edge_sign < 0 else -0.005)), -0.104, 0.060))
            mid2 = Vector((cx + side * (x_off * 0.92), -0.070, 0.044))
            buckets['strap-coral'].append(_tube(
                'flipflop strap arm', [apex, mid1, mid2, anchor], (0.0072, 0.0036), segs=10
            ))
        buckets['rubber-white'].append(_sphere_mesh('flipflop emblem', apex + Vector((0, 0.003, 0.003)), (0.0060, 0.0060, 0.003)))
    return buckets


def _sneakers(legs):
    """Level 4 - Sneakers: retro-sport white & royal-blue low-tops with chunky midsole, flush toe cap & laces."""
    buckets = {'rubber-dark': [], 'rubber-white': [], 'sneaker-white': [], 'sneaker-blue': [], 'sneaker-red': [], 'lace-cream': []}
    for side in (-1, 1):
        cx = side * FCX
        buckets['rubber-dark'].append(_extruded_sole(
            'sneaker outsole', side, 0.000, 0.008, y_toe=-0.218, y_heel=0.088, scale_w=1.04, toe_spring=0.008, bevel=0.0015
        ))
        buckets['rubber-white'].append(_extruded_sole(
            'sneaker midsole', side, 0.007, 0.032, y_toe=-0.217, y_heel=0.087, scale_w=1.03, toe_spring=0.008, bevel=0.003
        ))
        upper, collar = _vamp_upper(
            'sneaker upper', side,
            z_base=0.029, z_collar=0.108,
            y_toe=-0.212, y_heel=0.083,
            scale_w=0.98, toe_height=0.056, instep_height=0.094,
            collar_y_front=-0.044, collar_y_back=0.079, collar_rx=0.048, collar_dip=0.013, v_steps=12
        )
        # Flush royal-blue toe bumper overlay & heel counter cleanly bisected from `upper`!
        buckets['sneaker-blue'].append(_slice_overlay(
            'sneaker toe cap', upper, y_cut=-0.158, keep_front=True, z_min=0.030, offset=0.0022, thickness=0.0024
        ))
        buckets['sneaker-blue'].append(_slice_overlay(
            'sneaker heel counter', upper, y_cut=0.038, keep_front=False, z_min=0.030, z_max=0.088, offset=0.0022, thickness=0.0024
        ))
        buckets['sneaker-white'].append(upper)
        buckets['sneaker-blue'].append(_tube('sneaker collar pad', collar, 0.0068, closed=True, segs=10))
        # Crisp athletic side stripes hugging the sneaker flanks.
        for flank in (-1, 1):
            for dy in (-0.022, 0.0, 0.022):
                x0 = cx + side * flank * 0.051
                p0 = Vector((x0, -0.102 + dy, 0.034))
                p1 = Vector((x0 - side * flank * 0.0025, -0.078 + dy, 0.056))
                p2 = Vector((x0 - side * flank * 0.0055, -0.056 + dy, 0.078))
                buckets['sneaker-blue'].append(_tube('sneaker stripe', [p0, p1, p2], (0.0038, 0.0028), segs=8))
        # Rounded padded tongue + red sport label + red heel pull loop.
        tongue_rows = []
        for k in range(5):
            u = k / 4.0
            y = -0.105 + 0.054 * u
            z = 0.074 + 0.042 * u
            w = 0.029 - 0.004 * u
            row = []
            for i in range(7):
                s = 2 * i / 6.0 - 1.0
                dz = -0.006 * (s * s) * u
                row.append(Vector((cx + s * w, y - 0.005 * (1.0 - s * s), z + dz)))
            tongue_rows.append(row)
        buckets['sneaker-white'].append(_loft('sneaker tongue', tongue_rows, closed=False))
        buckets['sneaker-red'].append(_box_mesh('sneaker tongue tag', Vector((cx, -0.052, 0.114)), (0.024, 0.007, 0.011)))
        buckets['sneaker-red'].append(_tube(
            'sneaker heel tab',
            [Vector((cx - 0.009, 0.079, 0.102)), Vector((cx, 0.088, 0.120)), Vector((cx + 0.009, 0.079, 0.102))],
            0.0040, segs=8
        ))
        for k in range(5):
            u = k / 4.0
            y = -0.128 + 0.068 * u
            z = 0.062 + 0.034 * u
            hw = 0.027 - 0.002 * u
            buckets['lace-cream'].append(_tube(
                'sneaker lace', [Vector((cx - hw, y, z)), Vector((cx, y - 0.004, z + 0.004)), Vector((cx + hw, y, z))], 0.0036, segs=8
            ))
    return buckets


def _rain_boots(legs):
    """Level 5 - Rain Boots: glossy bright-yellow Wellingtons with dark navy lugged sole & side buckle."""
    buckets = {'rubber-navy': [], 'rubber-yellow': [], 'steel': []}
    for side in (-1, 1):
        buckets['rubber-navy'].append(_extruded_sole(
            'rainboot sole', side, 0.000, 0.026, y_toe=-0.220, y_heel=0.089, scale_w=1.05,
            toe_spring=0.006, heel_height=0.005, arch_cut=0.007, bevel=0.0025
        ))
        upper, collar = _vamp_upper(
            'rainboot vamp', side,
            z_base=0.024, z_collar=0.125,
            y_toe=-0.214, y_heel=0.085,
            scale_w=1.01, toe_height=0.068, instep_height=0.108,
            collar_y_front=-0.048, collar_y_back=0.082, collar_rx=0.056
        )
        buckets['rubber-yellow'].append(upper)
        shaft, top_ring = _boot_shaft(
            'rainboot shaft', side, legs, collar, z_top=0.280, clearance=0.017, top_flare=0.008
        )
        buckets['rubber-yellow'].append(shaft)
        buckets['rubber-navy'].append(_tube('rainboot top rim', top_ring, 0.0068, closed=True, segs=10))
        fox_ring = _foot_ring(side, 0.031, -0.217, 0.087, 1.03)
        buckets['rubber-navy'].append(_tube('rainboot foxing', fox_ring, 0.0045, closed=True, segs=8))
        outer_p = max(top_ring, key=lambda p: p.x * side)
        buckle_p = Vector((outer_p.x + side * 0.003, outer_p.y, 0.252))
        buckets['rubber-navy'].append(_tube(
            'rainboot buckle strap',
            [Vector((outer_p.x + side * 0.001, outer_p.y - 0.026, 0.252)),
             buckle_p,
             Vector((outer_p.x + side * 0.001, outer_p.y + 0.026, 0.252))],
            (0.0035, 0.0085), segs=8
        ))
        buckets['steel'].append(_box_mesh('rainboot buckle', buckle_p + Vector((side * 0.002, 0, 0)), (0.005, 0.018, 0.022)))
        back_p = max(top_ring, key=lambda p: p.y)
        buckets['rubber-navy'].append(_tube(
            'rainboot pull loop',
            [back_p + Vector((-0.009, 0.001, -0.010)), back_p + Vector((0, 0.010, 0.012)), back_p + Vector((0.009, 0.001, -0.010))],
            0.0040, segs=8
        ))
    return buckets


def _leather_boots(legs):
    """Level 6 - Tall Boots: classic chestnut mid-calf fantasy leather boots with folded cuff & brass buckle."""
    buckets = {'leather-dark': [], 'leather-chestnut': [], 'leather-suede': [], 'brass': []}
    for side in (-1, 1):
        buckets['leather-dark'].append(_extruded_sole(
            'boot sole', side, 0.000, 0.024, y_toe=-0.216, y_heel=0.087, scale_w=1.02,
            pointed=0.15, toe_spring=0.006, heel_height=0.006, arch_cut=0.008, bevel=0.0022
        ))
        upper, collar = _vamp_upper(
            'boot vamp', side,
            z_base=0.022, z_collar=0.125,
            y_toe=-0.212, y_heel=0.084,
            scale_w=0.99, pointed=0.15, toe_height=0.062, instep_height=0.104,
            collar_y_front=-0.044, collar_y_back=0.079, collar_rx=0.052, v_steps=12
        )
        seam = _surface_seam_arc('boot toe seam', upper, y_cut=-0.146, radius=0.0020, offset=0.0012)
        if seam:
            buckets['leather-dark'].append(seam)
        buckets['leather-chestnut'].append(upper)
        shaft, _top_ring = _boot_shaft(
            'boot shaft', side, legs, collar, z_top=0.246, clearance=0.014, top_flare=0.005
        )
        buckets['leather-chestnut'].append(shaft)
        cuff_rows = []
        for z, extra in ((0.205, 0.021), (0.226, 0.023), (0.247, 0.022), (0.249, 0.015)):
            row = []
            for i in range(36):
                a = i * TAU / 36
                dx, dy = side * math.sin(a), -math.cos(a)
                row.append(legs.point(side, z, math.atan2(dy, dx), extra))
            cuff_rows.append(row)
        buckets['leather-suede'].append(_loft('boot folded cuff', cuff_rows, closed=True))
        strap_ring = [legs.point(side, 0.132, math.atan2(-math.cos(i * TAU / 36), side * math.sin(i * TAU / 36)), 0.019) for i in range(36)]
        buckets['leather-dark'].append(_tube('boot ankle strap', strap_ring, (0.004, 0.008), closed=True, segs=8))
        outer_s = max(strap_ring, key=lambda p: p.x * side)
        buckets['brass'].append(_box_mesh('boot ankle buckle', outer_s + Vector((side * 0.003, 0, 0)), (0.006, 0.018, 0.022)))
    return buckets


def _adventurer_boots(legs):
    """Level 8 - Adventurer Boots: rugged laced hiking ankle boots with cleated sole, flush toe cap & brass eyelets."""
    buckets = {'rubber-dark': [], 'leather-saddle': [], 'leather-dark': [], 'leather-suede': [], 'lace-cream': [], 'brass': []}
    for side in (-1, 1):
        cx = side * FCX
        buckets['rubber-dark'].append(_extruded_sole(
            'hiker sole', side, 0.000, 0.028, y_toe=-0.220, y_heel=0.089, scale_w=1.06,
            toe_spring=0.008, arch_cut=0.006, bevel=0.0025
        ))
        # Perimeter rubber traction lugs anchored directly onto the actual sole contour (zero floating dots!).
        lug_ring = _foot_ring(side, 0.007, -0.219, 0.088, 1.04, n=36)
        for idx in range(0, 36, 2):
            p = lug_ring[idx]
            buckets['rubber-dark'].append(_box_mesh('hiker lug', Vector((p.x, p.y, 0.007)), (0.012, 0.012, 0.011)))
        upper, collar = _vamp_upper(
            'hiker vamp', side,
            z_base=0.026, z_collar=0.125,
            y_toe=-0.214, y_heel=0.085,
            scale_w=1.01, toe_height=0.066, instep_height=0.106,
            collar_y_front=-0.046, collar_y_back=0.081, collar_rx=0.053, v_steps=12
        )
        # Flush dark reinforced toe bumper & heel guard cleanly bisected from `upper`!
        buckets['leather-dark'].append(_slice_overlay(
            'hiker toe bumper', upper, y_cut=-0.155, keep_front=True, z_min=0.027, offset=0.0022, thickness=0.0026
        ))
        buckets['leather-dark'].append(_slice_overlay(
            'hiker heel guard', upper, y_cut=0.036, keep_front=False, z_min=0.027, z_max=0.095, offset=0.0022, thickness=0.0026
        ))
        buckets['leather-saddle'].append(upper)
        shaft, top_ring = _boot_shaft(
            'hiker ankle shaft', side, legs, collar, z_top=0.180, clearance=0.015, top_flare=0.003
        )
        buckets['leather-saddle'].append(shaft)
        buckets['leather-suede'].append(_tube('hiker padded cuff', top_ring, 0.0105, closed=True, segs=10))
        # Smooth rounded front tongue sitting neatly behind the laces, tucked below the suede cuff.
        tongue_rows = []
        for k in range(6):
            u = k / 5.0
            y = -0.120 + 0.070 * u
            z = 0.070 + 0.104 * u
            w = 0.026 - 0.003 * u
            row = []
            for i in range(7):
                s = 2 * i / 6.0 - 1.0
                dz = -0.010 * (s * s) * u
                row.append(Vector((cx + s * w, y - 0.005 * (1.0 - s * s), z + dz)))
            tongue_rows.append(row)
        buckets['leather-dark'].append(_loft('hiker tongue', tongue_rows, closed=False))
        for k in range(6):
            u = k / 5.0
            y = -0.124 + 0.076 * u
            z = 0.068 + 0.096 * u
            hw = 0.026 - 0.002 * u
            p_l = Vector((cx - hw, y, z))
            p_r = Vector((cx + hw, y, z))
            buckets['brass'].append(_sphere_mesh('hiker eyelet', p_l + Vector((0, -0.003, 0)), 0.0040, segs=8, rings=6))
            buckets['brass'].append(_sphere_mesh('hiker eyelet', p_r + Vector((0, -0.003, 0)), 0.0040, segs=8, rings=6))
            buckets['lace-cream'].append(_tube(
                'hiker lace bar', [p_l, Vector((cx, y - 0.007, z + 0.003)), p_r], 0.0036, segs=8
            ))
            if k < 5:
                yn = -0.124 + 0.076 * ((k + 1) / 5.0)
                zn = 0.068 + 0.096 * ((k + 1) / 5.0)
                buckets['lace-cream'].append(_tube(
                    'hiker lace cross', [p_l, Vector((cx, (y + yn) * 0.5 - 0.008, (z + zn) * 0.5)), Vector((cx + hw, yn, zn))], 0.0028, segs=6
                ))
        bow_c = Vector((cx, -0.049, 0.168))
        for bsign in (-1, 1):
            buckets['lace-cream'].append(_tube(
                'hiker lace bow',
                [bow_c, bow_c + Vector((bsign * 0.020, -0.013, 0.011)), bow_c + Vector((bsign * 0.018, -0.009, -0.007)), bow_c],
                0.0030, segs=6
            ))
    return buckets


def _gladiator_sandals(legs):
    """Level 9 - Gladiator Sandals: molded leather sole, tone-matched bare feet & Roman criss-cross shin straps."""
    buckets = {'leather-dark': [], 'leather-roman': [], 'brass': [], 'skin': []}
    for side in (-1, 1):
        cx = side * FCX
        buckets['leather-dark'].append(_extruded_sole(
            'gladiator sole', side, 0.000, 0.018, y_toe=-0.213, y_heel=0.085, scale_w=1.01, toe_spring=0.005, bevel=0.0022
        ))
        buckets['skin'].append(_bare_foot(side, legs, z_sole=0.017))
        # Organically tapered leather heel counter hugging the back of the heel.
        heel_rows = []
        for j in range(5):
            v = j / 4.0
            row = []
            for i in range(13):
                s = i / 12.0  # 0..1 around heel
                a = (0.58 + 0.84 * s) * math.pi
                arch_h = 0.017 + (0.042 + 0.040 * math.sin(math.pi * s)) * v
                rx = 0.048 - 0.004 * v
                ry = 0.045 - 0.003 * v
                row.append(Vector((cx + side * math.sin(a) * rx, 0.037 - math.cos(a) * ry, arch_h)))
            heel_rows.append(row)
        buckets['leather-roman'].append(_loft('gladiator heel cup', heel_rows, closed=False))
        for y_band, z_arch, hw in ((-0.145, 0.047, 0.052), (-0.095, 0.067, 0.050)):
            pts = [
                Vector((cx - hw, y_band, 0.018)),
                Vector((cx - hw * 0.72, y_band - 0.003, z_arch * 0.84)),
                Vector((cx, y_band - 0.005, z_arch)),
                Vector((cx + hw * 0.72, y_band - 0.003, z_arch * 0.84)),
                Vector((cx + hw, y_band, 0.018)),
            ]
            buckets['leather-roman'].append(_tube('gladiator foot strap', pts, (0.0095, 0.0038), segs=8))
            buckets['brass'].append(_sphere_mesh('gladiator stud', Vector((cx, y_band - 0.006, z_arch + 0.003)), 0.0048, segs=10, rings=6))
        buckets['leather-roman'].append(_tube(
            'gladiator center strap',
            [Vector((cx, -0.148, 0.047)), Vector((cx, -0.098, 0.068)), Vector((cx, -0.042, 0.104))],
            (0.0070, 0.0035), segs=8
        ))
        for z_s in (0.104, 0.144, 0.184, 0.224):
            ring = [legs.point(side, z_s, math.atan2(-math.cos(i * TAU / 32), side * math.sin(i * TAU / 32)), 0.0065) for i in range(32)]
            thick = (0.0042, 0.0105) if z_s > 0.21 else (0.0038, 0.0072)
            buckets['leather-roman'].append(_tube('gladiator shin strap', ring, thick, closed=True, segs=8))
            outer_p = max(ring, key=lambda p: p.x * side)
            buckets['brass'].append(_box_mesh('gladiator buckle', outer_p + Vector((side * 0.003, 0, 0)), (0.005, 0.013, 0.015)))
            front_p = min(ring, key=lambda p: p.y)
            buckets['brass'].append(_sphere_mesh('gladiator front stud', front_p + Vector((0, -0.004, 0)), 0.0046, segs=10, rings=6))
        for dsign in (-1, 1):
            diag = []
            for k in range(13):
                u = k / 12.0
                z = 0.104 + 0.120 * u
                ang = (-0.5 * math.pi) + dsign * (0.62 * math.sin(math.pi * 2.0 * u))
                diag.append(legs.point(side, z, ang, 0.0055))
            buckets['leather-roman'].append(_tube('gladiator cross strap', diag, 0.0042, segs=8))
    return buckets


def _dress_shoes(legs):
    """Level 11 - Dress Shoes: sleek glossy black patent Oxfords / Richelieues with mahogany welt & flush cap seam."""
    buckets = {'sole-mahogany': [], 'leather-patent': []}
    for side in (-1, 1):
        cx = side * FCX
        buckets['sole-mahogany'].append(_extruded_sole(
            'oxford sole', side, 0.000, 0.016, y_toe=-0.222, y_heel=0.086, scale_w=0.96,
            pointed=0.45, toe_spring=0.004, heel_height=0.008, arch_cut=0.007, bevel=0.0018
        ))
        upper, collar = _vamp_upper(
            'oxford upper', side,
            z_base=0.015, z_collar=0.095,
            y_toe=-0.219, y_heel=0.083,
            scale_w=0.94, pointed=0.45, toe_height=0.044, instep_height=0.083,
            collar_y_front=-0.042, collar_y_back=0.079, collar_rx=0.046, collar_dip=0.015, v_steps=12
        )
        seam = _surface_seam_arc('oxford cap seam', upper, y_cut=-0.148, radius=0.0018, offset=0.0010)
        if seam:
            buckets['sole-mahogany'].append(seam)
        buckets['leather-patent'].append(upper)
        buckets['leather-patent'].append(_tube('oxford collar piping', collar, 0.0040, closed=True, segs=8))
        for k in range(4):
            u = k / 3.0
            y = -0.118 + 0.056 * u
            z = 0.055 + 0.031 * u
            hw = 0.021 - 0.003 * u
            buckets['leather-patent'].append(_tube(
                'oxford lace', [Vector((cx - hw, y, z)), Vector((cx, y - 0.003, z + 0.003)), Vector((cx + hw, y, z))], 0.0026, segs=6
            ))
    return buckets


def _cowboy_boots(legs):
    """Level 12 - Cowboy Boots: pointed western toe with flush steel tip, Cuban heel, scalloped shaft & spurs."""
    buckets = {'leather-dark': [], 'cowboy-cognac': [], 'cowboy-shaft': [], 'stitch-gold': [], 'steel': []}
    for side in (-1, 1):
        cx = side * FCX
        buckets['leather-dark'].append(_extruded_sole(
            'cowboy sole', side, 0.000, 0.019, y_toe=-0.228, y_heel=0.086, scale_w=0.98,
            pointed=0.82, toe_spring=0.011, heel_height=0.016, arch_cut=0.013, bevel=0.0020
        ))
        vamp, collar = _vamp_upper(
            'cowboy vamp', side,
            z_base=0.018, z_collar=0.128,
            y_toe=-0.225, y_heel=0.083,
            scale_w=0.97, pointed=0.82, toe_height=0.052, instep_height=0.104,
            collar_y_front=-0.044, collar_y_back=0.079, collar_rx=0.052, v_steps=14
        )
        # Flush pointed burnished-steel western toe-tip cleanly bisected from `vamp`!
        buckets['steel'].append(_slice_overlay(
            'cowboy steel toe tip', vamp, y_cut=-0.174, keep_front=True, z_min=0.020, offset=0.0020, thickness=0.0024
        ))
        buckets['cowboy-cognac'].append(vamp)
        shaft, top_ring = _boot_shaft(
            'cowboy shaft', side, legs, collar, z_top=0.268, clearance=0.016, top_flare=0.009, scallop=0.022
        )
        buckets['cowboy-shaft'].append(shaft)
        buckets['stitch-gold'].append(_tube('cowboy top piping', top_ring, 0.0038, closed=True, segs=8))
        for ear_sign in (-1, 1):
            ear_p = max(top_ring, key=lambda p: p.x * ear_sign)
            buckets['cowboy-cognac'].append(_tube(
                'cowboy pull ear',
                [ear_p + Vector((0, -0.012, -0.014)),
                 ear_p + Vector((ear_sign * 0.009, 0.0, 0.014)),
                 ear_p + Vector((0, 0.012, -0.014))],
                0.0046, segs=8
            ))
        # Flush gold western flame embroidery hugging the mahogany shaft.
        for arch_a in (-0.5 * math.pi, 0.0 if side > 0 else math.pi):
            pts = []
            for k in range(11):
                u = (k / 10.0) * 2.0 - 1.0
                z = 0.165 + 0.055 * (1.0 - u * u)
                frac = (z - 0.128) / (0.268 - 0.128)
                pts.append(legs.point(side, z, arch_a + u * 0.55, 0.016 + 0.009 * frac + 0.0018))
            buckets['stitch-gold'].append(_tube('cowboy embroidery', pts, 0.0024, segs=6))
        # Polished silver western heel spur (curved heel yoke + 6-point star rowel at rear!).
        yoke = []
        for k in range(11):
            a = (0.55 + 0.90 * k / 10.0) * math.pi
            yoke.append(Vector((cx + side * math.sin(a) * 0.051, 0.036 - math.cos(a) * 0.054, 0.040)))
        buckets['steel'].append(_tube('cowboy spur yoke', yoke, 0.0035, segs=8))
        spur_tip = Vector((cx, 0.114, 0.038))
        buckets['steel'].append(_tube('cowboy spur neck', [Vector((cx, 0.088, 0.040)), spur_tip], 0.0032, segs=8))
        for k in range(6):
            ra = k * TAU / 6.0
            buckets['steel'].append(_tube(
                'cowboy spur star', [spur_tip, spur_tip + Vector((0.0, math.cos(ra) * 0.012, math.sin(ra) * 0.012))], 0.0018, segs=6
            ))
    return buckets


BUILDERS = {
    'flip-flops': _flip_flops,
    'sneakers': _sneakers,
    'rain-boots': _rain_boots,
    'leather-boots': _leather_boots,
    'adventurer-boots': _adventurer_boots,
    'gladiator-sandals': _gladiator_sandals,
    'dress-shoes': _dress_shoes,
    'cowboy-boots': _cowboy_boots,
}


def build(emit, legs, only=None):
    """Build all authored shoes (or the subset in `only`) and hand each merged part to `emit`."""
    for item_id, fn in BUILDERS.items():
        if only is not None and item_id not in only:
            continue
        buckets = fn(legs)
        for mat_key, parts in buckets.items():
            if not parts:
                continue
            merged = _merge_parts(f'{item_id} • {mat_key}', parts)
            emit(merged, item_id, mat_key, mat_key)
