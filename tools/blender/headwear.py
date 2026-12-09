"""Hats and eyewear of the shop, modelled procedurally in Blender.

Every item is built from parametric surfaces and swept profiles (no stretched
primitives), then its parts are merged per material so the viewer draws each
item in a handful of meshes.

Two authoring spaces are used:
  * `template`: the historical hat space of build-items-3d.py (HEAD_FIT: seat
    at z 1.692, opening .118 x .143 around y -.012). The covered hats keep this
    exact opening, which the trimmed haircuts were cut for.
  * `world`: Noa's (male) head as delivered, measured on the stylized base
    (metres, Z up, front at -Y). Face-fitted pieces (eyewear, helmet) are drawn
    here and moved to template space with the inverse of Noa's hat-seat fit,
    so the shared fit then reproduces them exactly on Noa and scaled on Mila.

`build(emit, world_to_template)` creates every item and hands each merged
part to `emit(obj, item_id, part_name, material_key)`.
"""
import math

import bmesh
import bpy
from mathutils import Matrix, Vector, noise

TAU = math.tau

# Material keys -> (name, colour, roughness, metallic, emission).
MATERIALS = {
    'brass': ('Aged brass', '#A9803C', .32, .9, 0),
    'gold': ('Polished royal gold', '#D0A443', .24, 1.0, 0),
    'gold-dark': ('Engraved gold', '#9C7424', .34, 1.0, 0),
    'steel': ('Polished helmet steel', '#B7C1C8', .2, .92, 0),
    'steel-dark': ('Blued band steel', '#5C6770', .36, .9, 0),
    'leather': ('Oiled chestnut leather', '#6A4A33', .72, 0, 0),
    'leather-dark': ('Dark saddle leather', '#3F2C20', .66, 0, 0),
    'lens-teal': ('Teal goggle glass', '#246B70', .05, .4, 0),
    'lens-smoke': ('Smoked sunglass lens', '#18272A', .04, .65, 0),
    'acetate': ('Gloss black acetate', '#121317', .18, 0, 0),
    'felt-black': ('Black silk plush', '#1C1F26', .52, 0, 0),
    'silk-burgundy': ('Burgundy grosgrain', '#7E2331', .5, 0, 0),
    'wool-sage': ('Ranger green wool', '#3B6A50', .92, 0, 0),
    'felt-plum': ('Mage plum felt', '#5A3C6E', .86, 0, 0),
    'feather': ('Ivory feather', '#EEE7D3', .8, 0, 0),
    'feather-russet': ('Russet feather', '#9A5431', .78, 0, 0),
    'ruby': ('Ruby', '#A3142C', .08, .1, 0),
    'sapphire': ('Sapphire', '#1D4FA8', .08, .1, 0),
    'emerald': ('Emerald', '#15805A', .08, .1, 0),
    'turquoise': ('Turquoise crystal', '#58B8C2', .1, .15, .12),
    'pearl': ('Pearl', '#F1EBDD', .28, .05, 0),
    'horn': ('Polished ivory horn', '#E6DDC5', .46, 0, 0),
    'horn-tip': ('Dark horn tip', '#5E4A36', .42, 0, 0),
    'velvet-red': ('Santa red velvet', '#A9202B', .82, 0, 0),
    'fur-white': ('Snowy plush fur', '#F3EFE6', .96, 0, 0),
    'holly': ('Holly leaf green', '#2E6B3F', .5, 0, 0),
    'berry': ('Holly berry red', '#C8202D', .28, 0, 0),
    'patch-black': ('Oiled black eyepatch leather', '#141518', .42, 0, 0),
    'thread-tan': ('Waxed tan stitching', '#B58D57', .7, 0, 0),
    'straw': ('Sun-baked golden straw', '#E6B44E', .7, 0, 0),
    'straw-weave': ('Braided dark straw trim', '#C08B38', .76, 0, 0),
    'ribbon-red': ('Crimson straw hat band', '#B0101A', .58, 0, 0),
}


# --------------------------------------------------------------- geometry kit

def spline(points, per=8, closed=False):
    """Catmull-Rom resampling: `per` samples per segment."""
    P = [Vector(p) for p in points]
    n = len(P)
    out = []
    for j in range(n if closed else n - 1):
        p0 = P[(j - 1) % n] if closed else P[max(j - 1, 0)]
        p1, p2 = P[j % n], P[(j + 1) % n]
        p3 = P[(j + 2) % n] if closed else P[min(j + 2, n - 1)]
        for k in range(per):
            t = k / per
            out.append(.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                             + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    if not closed:
        out.append(P[-1])
    return out


def link(name, bm, smooth=True):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for polygon in me.polygons:
        polygon.use_smooth = smooth
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def grid(name, rows, closed_u=True, closed_v=False, cap_start=False, cap_end=False, smooth=True, uv=None):
    """Quad grid from rows of points: u runs along a row, v from row to row.

    With u counter-clockwise seen from +v, faces point outward. `uv(i, j)`
    gives the texture coordinate of point i of row j (i reaches len(row) on
    the closing seam).
    """
    bm = bmesh.new()
    layer = bm.loops.layers.uv.new('UVMap') if uv else None
    verts = [[bm.verts.new(p) for p in row] for row in rows]
    nu, nv = len(rows[0]), len(rows)
    for j in range(nv - 1 + (1 if closed_v else 0)):
        a, b = verts[j], verts[(j + 1) % nv]
        for i in range(nu - (0 if closed_u else 1)):
            k = (i + 1) % nu
            try:
                face = bm.faces.new((a[i], a[k], b[k], b[i]))
            except ValueError:
                continue
            if layer:
                for loop, (ii, jj) in zip(face.loops, ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))):
                    loop[layer].uv = uv(ii, jj)
    if cap_start:
        bm.faces.new(list(reversed(verts[0])))
    if cap_end:
        bm.faces.new(verts[-1])
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-7)
    return link(name, bm, smooth)


def surface(name, S, nu, nv, closed_u=True, cap_end=False, smooth=True, uv=None):
    """Mesh of a parametric surface S(u, v), u, v in [0, 1]; `uv(u, v)` maps
    the parameters to texture coordinates."""
    us = [i / nu for i in range(nu)] if closed_u else [i / (nu - 1) for i in range(nu)]
    rows = [[S(u, j / (nv - 1)) for u in us] for j in range(nv)]
    texture = None
    if uv:
        def texture(i, j):
            return uv(i / nu if closed_u else i / (nu - 1), j / (nv - 1))
    return grid(name, rows, closed_u, cap_end=cap_end, smooth=smooth, uv=texture)


def normal_at(S, u, v, e=1e-3):
    du = S(u + e, v) - S(u - e, v)
    dv = S(u, min(1, v + e)) - S(u, max(0, v - e))
    return du.cross(dv).normalized()


def sweep(name, path, profile, scales=None, closed=False, caps=True, up=None, smooth=True):
    """Sweep a 2D profile (x along the frame normal, y along the binormal)."""
    path = [Vector(p) for p in path]
    n = len(path)
    rows, previous = [], None
    for i, p in enumerate(path):
        a = path[(i - 1) % n] if closed else path[max(i - 1, 0)]
        b = path[(i + 1) % n] if closed else path[min(i + 1, n - 1)]
        t = (b - a).normalized()
        if up is not None:
            ref = up(p, t, i) if callable(up) else Vector(up)
        elif previous is None:
            ref = Vector((0, 0, 1)) if abs(t.z) < .9 else Vector((1, 0, 0))
        else:
            ref = previous
        N = (ref - t * ref.dot(t)).normalized()
        previous = N
        B = t.cross(N)
        sx, sy = scales[i] if scales else (1, 1)
        rows.append([p + N * (x * sx) + B * (y * sy) for x, y in profile])
    return grid(name, rows, True, closed, caps and not closed, caps and not closed, smooth)


def circle(r=1.0, n=16):
    return [(r * math.cos(i * TAU / n), r * math.sin(i * TAU / n)) for i in range(n)]


def rrect(w, h, r, n=3):
    """Counter-clockwise rounded rectangle centred on the origin."""
    r = min(r, w / 2, h / 2)
    out = []
    for cx, cy, a0 in [(w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90),
                       (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)]:
        for k in range(n + 1):
            a = math.radians(a0 + 90 * k / n)
            out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return out


def ring(name, center, axis, radius, tube, n=48, m=10, squash=1.0):
    """Torus around `axis` through `center`."""
    axis = Vector(axis).normalized()
    side = axis.cross(Vector((0, 0, 1)) if abs(axis.z) < .9 else Vector((1, 0, 0))).normalized()
    upv = axis.cross(side)
    path = [Vector(center) + (side * math.cos(i * TAU / n) + upv * math.sin(i * TAU / n)) * radius for i in range(n)]
    return sweep(name, path, [(x, y * squash) for x, y in circle(tube, m)], closed=True,
                 up=lambda p, t, i: p - Vector(center))


def beads(name, points, radius, segments=10, rings=6):
    bm = bmesh.new()
    for p in points:
        r = radius(p) if callable(radius) else radius
        bmesh.ops.create_uvsphere(bm, u_segments=segments, v_segments=rings, radius=r,
                                  matrix=Matrix.Translation(Vector(p)))
    return link(name, bm)


def frame_from(normal, hint=(0, 0, 1)):
    """Orthonormal (side, up, normal) around a direction."""
    n = Vector(normal).normalized()
    h = Vector(hint)
    if abs(n.dot(h.normalized())) > .95:
        h = Vector((1, 0, 0))
    side = h.cross(n).normalized()
    return side, n.cross(side), n


def gem(name, center, normal, r, h, facets=10, oval=1.0, hint=(0, 0, 1)):
    """Brilliant-cut stone: girdle, crown, table, pavilion (flat shaded)."""
    side, upv, n = frame_from(normal, hint)
    c = Vector(center)
    bm = bmesh.new()

    def ring_verts(radius, height, offset=0.0):
        return [bm.verts.new(c + n * height + (side * math.cos(a) * oval + upv * math.sin(a)) * radius)
                for a in [(i + offset) * TAU / facets for i in range(facets)]]
    girdle = ring_verts(r, 0)
    crown = ring_verts(r * .64, h * .5, .5)
    apex = bm.verts.new(c - n * h * .9)
    for i in range(facets):
        j = (i + 1) % facets
        bm.faces.new((girdle[i], girdle[j], crown[i]))
        bm.faces.new((crown[i], girdle[j], crown[j]))
        bm.faces.new((girdle[j], girdle[i], apex))
    bm.faces.new(crown)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return link(name, bm, smooth=False)


def plate(name, outline, place, thickness, smooth=False):
    """Extrude a 2D outline [(s, t)] placed by place(s, t) -> (point, normal)."""
    bm = bmesh.new()
    back, front = [], []
    for s, t in outline:
        p, nrm = place(s, t)
        back.append(bm.verts.new(p))
        front.append(bm.verts.new(p + nrm * thickness))
    k = len(outline)
    bm.faces.new(front)
    bm.faces.new(list(reversed(back)))
    for i in range(k):
        j = (i + 1) % k
        bm.faces.new((back[i], back[j], front[j], front[i]))
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return link(name, bm, smooth)


def solid(ob, thickness, offset=-1.0):
    mod = ob.modifiers.new('thickness', 'SOLIDIFY')
    mod.thickness = thickness
    mod.offset = offset
    mod.use_even_offset = True
    return ob


def bevel(ob, width, segments=2, angle=40):
    mod = ob.modifiers.new('edge', 'BEVEL')
    mod.width = width
    mod.segments = segments
    mod.limit_method = 'ANGLE'
    mod.angle_limit = math.radians(angle)
    mod.harden_normals = False
    return ob


class Item:
    """Collects the parts of one shop item, keyed by material."""

    def __init__(self, item_id, space):
        self.item_id, self.space, self.parts = item_id, space, []

    def add(self, ob, name, mat):
        self.parts.append((ob, name, mat))
        return ob


def bake_join(objects, name):
    bpy.ops.object.select_all(action='DESELECT')
    for ob in objects:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.object.convert(target='MESH')
    if len(objects) > 1:
        bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    ob.name = ob.data.name = name
    # Keep crisp creases on hard pieces, soft shading everywhere else.
    ob.data.set_sharp_from_angle(angle=math.radians(50))
    return ob


# ----------------------------------------------------------- measured heads

# Noa's skull radius (m) from the axis x=0, y=-.012, measured on the stylized
# base every 30 degrees (0 = +x, 90 = back +y, 270 = front -y).
_SKULL_Z = [1.54, 1.57, 1.60, 1.63, 1.66, 1.69, 1.72]
_SKULL = [
    [.093, .088, .086, .089, .086, .088, .093, .105, .123, .153, .123, .105],
    [.101, .104, .102, .103, .102, .104, .101, .110, .118, .134, .118, .110],
    [.105, .111, .112, .113, .112, .111, .105, .109, .120, .130, .120, .109],
    [.106, .114, .114, .114, .114, .114, .106, .110, .127, .128, .127, .110],
    [.105, .109, .109, .108, .109, .109, .105, .108, .119, .125, .119, .108],
    [.096, .096, .091, .090, .091, .096, .096, .098, .107, .113, .107, .098],
    [.067, .060, .057, .058, .057, .060, .067, .071, .071, .080, .071, .071],
]


def skull_radius(angle, z):
    a = (math.degrees(angle) % 360) / 30
    i0, fa = int(a) % 12, a - int(a)
    z = min(max(z, _SKULL_Z[0]), _SKULL_Z[-1])
    j0 = min(len(_SKULL_Z) - 2, max(0, [k for k in range(len(_SKULL_Z)) if _SKULL_Z[k] <= z][-1]))
    fz = (z - _SKULL_Z[j0]) / (_SKULL_Z[j0 + 1] - _SKULL_Z[j0])

    def at(j):
        return _SKULL[j][i0] * (1 - fa) + _SKULL[j][(i0 + 1) % 12] * fa
    return at(j0) * (1 - fz) + at(j0 + 1) * fz


def skull_point(angle, z, offset=0.0):
    r = skull_radius(angle, z) + offset
    return Vector((r * math.cos(angle), -.012 + r * math.sin(angle), z))


# ---------------------------------------------------------------- eyewear

def facing(ob, direction):
    """Flip an open surface whose faces turn away from `direction`."""
    me = ob.data
    total = Vector()
    for poly in me.polygons:
        total += poly.normal * poly.area
    if total.dot(Vector(direction)) < 0:
        me.flip_normals()
    return ob


def stitches(it, name, path, part, mat, closed=True, length=.0032, gap=.0024, radius=.0006):
    """Running stitch: short capsules laid along a path, one every length + gap."""
    path = [Vector(p) for p in path]
    pts = path + [path[0]] if closed else path
    walked, total, marks = 0.0, 0.0, []
    for a, b in zip(pts, pts[1:]):
        seg = (b - a).length
        while seg and total + seg >= walked:
            t = (walked - total) / seg
            marks.append((a.lerp(b, t), (b - a).normalized()))
            walked += length + gap
        total += seg
    bm = bmesh.new()
    section = [(math.cos(k * TAU / 6) * radius, math.sin(k * TAU / 6) * radius) for k in range(6)]
    for point, tangent in marks:
        side, upv, _n = frame_from(tangent)
        rings = [[bm.verts.new(c + side * x + upv * y) for x, y in section] for c in (point, point + tangent * length)]
        for k in range(6):
            bm.faces.new((rings[0][k], rings[0][(k + 1) % 6], rings[1][(k + 1) % 6], rings[1][k]))
        bm.faces.new(list(reversed(rings[0])))
        bm.faces.new(rings[1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    it.add(link(name, bm), part, mat)


GOGGLES_FORWARD = Vector((0, -.0045, 0))


def goggles():
    """Brass explorer goggles pushed up on the forehead (world space): rolled
    leather cushions, brass cups with a knurled bezel and a domed lens, a
    leather nose strap, and a stitched head strap closed by a side buckle."""
    it = Item('explorer-cap', 'world')
    cups = {}
    length = .039
    for s in (1, -1):
        axis = Vector((s * .27, -.94, .19)).normalized()
        # Rests on the fringe: every shipped cut passes behind the bezels.
        rear = Vector((s * .0452, -.1262, 1.6552)) + GOGGLES_FORWARD
        side = axis.cross(Vector((0, 0, 1))).normalized()
        upv = axis.cross(side).normalized()
        cups[s] = (rear, axis, side, upv)

        def lathe(stations, n=56):
            rows = []
            for t, r in stations:
                c = rear + axis * (length * t)
                rows.append([c + (side * math.cos(a) + upv * math.sin(a)) * r
                             for a in [i * TAU / n for i in range(n)]])
            return rows
        # Rolled leather cushion pressing on the brow, then the brass cup.
        cushion = grid('leather goggle cushion', lathe([(-.06, .0206), (-.01, .0246), (.07, .0270), (.17, .0271),
                                                        (.25, .0258), (.31, .0236)]), cap_start=True)
        it.add(cushion, 'leather goggle cushions', 'leather-dark')
        cup = grid('brass goggle cup', lathe([(.27, .0240), (.32, .0254), (.44, .0249), (.50, .0259), (.55, .0249),
                                              (.80, .0242), (.88, .0233)]))
        it.add(cup, 'brass goggle cups', 'brass')
        # Knurled front bezel, its screws, and a fine ring engraved on the cup.
        centre = rear + axis * (length * .9)
        path = [centre + (side * math.cos(a) + upv * math.sin(a)) * .0228 for a in [i * TAU / 168 for i in range(168)]]
        knurl = [(1 + .16 * math.cos(42 * TAU * i / 168),) * 2 for i in range(168)]
        it.add(sweep('knurled bezel', path, circle(.0034, 10), knurl, closed=True,
                     up=lambda p, t, i, c=centre: p - c), 'brass goggle cups', 'brass')
        screws = [rear + axis * (length * .97) + (side * math.cos(a) + upv * math.sin(a)) * .0228
                  for a in [(k + .5) * TAU / 8 for k in range(8)]]
        it.add(beads('bezel screw', screws, .0013, 8, 5), 'brass goggle cups', 'brass')
        it.add(ring('cup ridge', rear + axis * (length * .66), axis, .0244, .0009, 56, 8), 'brass goggle cups', 'brass')
        # Vent slots on the outer flank of each cup.
        for k in (-1, 0, 1):
            a = (0 if s > 0 else math.pi) + k * .32
            radial = side * math.cos(a) + upv * math.sin(a)
            slot = [rear + axis * (length * t) + radial * .0252 for t in (.36, .42)]
            it.add(sweep('cup vent', slot, rrect(.0018, .0034, .0008), up=lambda p, t, i, r=radial: r),
                   'leather goggle cushions', 'leather-dark')
        # Domed tinted lens seated in the bezel.
        lens_rows = []
        for k in range(9):
            q = k / 8
            radius = .0206 * math.sin(q * math.pi / 2)
            bulge = .0052 * math.cos(q * math.pi / 2)
            c = rear + axis * (length * .86 + bulge)
            lens_rows.append([c + (side * math.cos(a) + upv * math.sin(a)) * radius
                              for a in [i * TAU / 48 for i in range(48)]])
        lens = grid('goggle lens', list(reversed(lens_rows)))
        it.add(solid(lens, .0012), 'teal goggle lenses', 'lens-teal')

    def cup_side(s, sign, t=.5, r=.0262):
        rear, axis, side, upv = cups[s]
        return rear + axis * (length * t) + side * (r * sign)
    # Nose strap: a short leather band between the cups, leaving each just
    # behind its bezel so that it too stays in front of a fringe.
    bridge = Vector((0, -.1700, 1.6650))
    nose = spline([cup_side(1, 1, .80, .018), bridge, cup_side(-1, -1, .80, .018)], 10)
    it.add(sweep('nose strap', nose, rrect(.0024, .0068, .0010), up=(0, -1, .2)), 'leather goggle strap', 'leather')
    it.add(sweep('nose strap slider', [bridge + Vector((.0045, -.0001, 0)), bridge + Vector((-.0045, -.0001, 0))],
                 rrect(.0034, .0094, .0012), up=(0, -1, .2)), 'brass goggle cups', 'brass')
    # Head strap: follows the skull just behind the cups, rising towards the crown.
    start, end = math.radians(-58), math.radians(238)

    def strap_height(a):
        return 1.666 + .02 * max(0, math.sin(a))
    arc = [skull_point(start + (end - start) * k / 48, strap_height(start + (end - start) * k / 48), .0046)
           for k in range(49)]
    # Both ends start inside the cups: no stub between them for a fringe to cross.
    path = spline([cup_side(1, 1, .5, .010)] + spline(arc[::4], 4)[1:-1] + [cup_side(-1, -1, .5, .010)], 2)
    strap = sweep('leather goggle strap', path, rrect(.0030, .0168, .0012), caps=True,
                  up=lambda p, t, i: Vector((p.x, p.y + .012, 0)))
    it.add(strap, 'leather goggle strap', 'leather')
    # Running stitch along both edges of the strap's visible front.
    for s in (1, -1):
        for edge in (1, -1):
            pts = []
            for k in range(15):
                a = (start + math.radians(4 + 4.5 * k)) if s > 0 else (end - math.radians(4 + 4.5 * k))
                pts.append(skull_point(a, strap_height(a) + edge * .0062, .0063))
            stitches(it, 'strap stitch', pts, 'leather goggle strap', 'leather-dark', closed=False, length=.0028,
                     gap=.0022, radius=.0005)
        # Brass rivets where the strap meets each cup.
        it.add(beads('strap rivet', [cup_side(s, s, .5) + cups[s][2] * s * .0022 + cups[s][3] * dz for dz in (.004, -.004)],
                     .0019, 10, 6), 'brass goggle cups', 'brass')
    # Side buckle on the wearer's left, just behind the cup.
    a = math.radians(-37)
    centre = skull_point(a, strap_height(a), .0080)
    out = Vector((math.cos(a), math.sin(a), 0))
    along = Vector((0, 0, 1)).cross(out).normalized()
    upv = Vector((0, 0, 1))
    w, h = .0105, .0118
    frame_path = [centre + along * (w * math.copysign(min(1, abs(math.cos(t)) * 1.25), math.cos(t)))
                  + upv * (h * math.copysign(min(1, abs(math.sin(t)) * 1.25), math.sin(t)))
                  for t in [k * TAU / 40 for k in range(40)]]
    it.add(sweep('buckle frame', frame_path, circle(.0013, 8), closed=True, up=lambda p, t, i: out),
           'brass goggle cups', 'brass')
    it.add(sweep('buckle prong', [centre - along * w * .8, centre + along * w * .35 + out * .0012],
                 circle(.0009, 6), up=lambda p, t, i: out), 'brass goggle cups', 'brass')
    keeper = centre + along * (w + .0062) - out * .0006
    it.add(sweep('strap keeper', [keeper - along * .0028, keeper + along * .0028], rrect(.0034, .0205, .0012),
                 up=lambda p, t, i: out), 'leather goggle strap', 'leather-dark')
    return it


def _shades_wrap(x, z):
    """Front surface of the sunglasses: wrapped round the face and slightly
    tilted, the lenses about 4 mm in front of the eyes and lashes (front at
    y=-.1387 on both heroes)."""
    return -.1478 + 2.4 * x * x + .08 * (1.5945 - z)


def rounded_outline(corners, radii, n):
    """Closed 2D outline through rounded corners (given counter-clockwise),
    resampled to n evenly spaced points."""
    dense = []
    count = len(corners)
    for i in range(count):
        p0, p1, p2 = (Vector(corners[(i + k) % count]) for k in (-1, 0, 1))
        a, b = (p0 - p1).normalized(), (p2 - p1).normalized()
        angle = math.acos(max(-1.0, min(1.0, a.dot(b))))
        centre = p1 + (a + b).normalized() * (radii[i] / math.sin(angle / 2))
        start = p1 + a * (radii[i] / math.tan(angle / 2)) - centre
        end = p1 + b * (radii[i] / math.tan(angle / 2)) - centre
        a0, a1 = math.atan2(start.y, start.x), math.atan2(end.y, end.x)
        turn = (a1 - a0 + math.pi) % TAU - math.pi
        dense += [centre + Vector((math.cos(a0 + turn * k / 12), math.sin(a0 + turn * k / 12))) * radii[i]
                  for k in range(13)]
    lengths = [0.0]
    for p, q in zip(dense, dense[1:] + dense[:1]):
        lengths.append(lengths[-1] + (q - p).length)
    out, j = [], 0
    for k in range(n):
        target = lengths[-1] * k / n
        while lengths[j + 1] < target:
            j += 1
        t = (target - lengths[j]) / max(1e-9, lengths[j + 1] - lengths[j])
        out.append(dense[j].lerp(dense[(j + 1) % len(dense)], t))
    return out


# Wayfarer lens of the wearer's left eye, around its centre (x out, z up):
# outer-bottom, outer-top, inner-top, inner-bottom corners and their radii.
# Broad brow line, sharp up-swept outer corner, narrower rounded base.
_WAYFARER = ([(.0212, -.0204), (.0300, .0232), (-.0288, .0198), (-.0250, -.0188)], [.0150, .0070, .0085, .0135])


def _shades_outline(s, n):
    """Lens outline points of side s (+1 left of the wearer, +x), y unset."""
    centre = Vector((s * .0505, 0, 1.5945))
    return [centre + Vector((s * p.x, 0, p.y)) for p in rounded_outline(*_WAYFARER, n)]


def sunglasses():
    """Wayfarer sunglasses in gloss black acetate (world space): a brow bar
    over softened trapezoid lenses, a slim keyhole bridge, smoke lenses and
    silver pins, wrapped close round the face."""
    it = Item('sunglasses', 'world')
    n = 96
    for s in (1, -1):
        outline = _shades_outline(s, n)
        for p in outline:
            p.y = _shades_wrap(p.x, p.z)
        center = Vector((s * .0505, 0, 1.5945))
        center.y = _shades_wrap(center.x, center.z)
        # Rim: a heavy brow bar thinning to a fine lower rim.
        rim_profile = rrect(1, 1, .34, 3)
        rows = []
        for i, p in enumerate(outline):
            a, b = outline[i - 1], outline[(i + 1) % n]
            t = (b - a).normalized()
            fwd = Vector((0, -1, 0))
            N = t.cross(fwd).normalized()
            if N.dot(Vector((p.x - center.x, 0, p.z - center.z))) < 0:
                N = -N
            top = max(0.0, (p.z - 1.5945) / .0226)
            width, depth = .0036 + .0046 * top ** 1.4, .0062
            rows.append([p + N * (width * (x + .5) - .0013) + fwd * (depth * y + .0008) for x, y in rim_profile])
        it.add(grid('acetate lens rim', rows, True, True), 'gloss black frame', 'acetate')
        # Smoke lens, slightly domed, seated inside the rim.
        lens_rows = []
        for k in range(9):
            q = k / 8
            row = []
            for p in outline:
                x = center.x + (p.x - center.x) * q
                z = center.z + (p.z - center.z) * q
                row.append(Vector((x, _shades_wrap(x, z) - .0013 * (1 - q * q), z)))
            lens_rows.append(row)
        it.add(solid(grid('smoked lens', lens_rows, True), .0014), 'smoked lenses', 'lens-smoke')
        # Hinge block, the two silver pins on the front, and the temple arm.
        hinge_x = s * .0874
        hinge = Vector((hinge_x, _shades_wrap(hinge_x, 1.6115) + .0034, 1.6115))
        it.add(sweep('temple hinge', [hinge + Vector((0, -.0038, 0)), hinge + Vector((0, .0068, 0))],
                     rrect(.0064, .0112, .0022), up=(1, 0, 0)), 'gloss black frame', 'acetate')
        for dz in (.0028, -.0028):
            x = s * .0852
            it.add(beads('frame pin', [Vector((x, _shades_wrap(x, 1.6125 + dz) - .0047, 1.6125 + dz))], .0011, 8, 5),
                   'silver pins', 'steel')
        arm = spline([hinge + Vector((0, .0055, 0)), (s * .0966, -.12, 1.6095), (s * .1050, -.08, 1.6065),
                      (s * .1100, -.04, 1.6020), (s * .1130, -.012, 1.5992), (s * .1124, .010, 1.5950),
                      (s * .1088, .025, 1.5815), (s * .1038, .032, 1.5668)], 6)
        count = len(arm)
        arm_scales = [(1, 1 - .42 * min(1, i / (count * .55))) for i in range(count)]
        it.add(sweep('temple arm', arm, rrect(.0036, .0090, .0014), arm_scales, up=(s, 0, 0)),
               'gloss black frame', 'acetate')
        # Long silver pin inlaid along the outer face of the arm.
        inlay = [Vector((s * .0938, -.1298 + k * .008, 1.6104 - .0002 * k)) for k in range(3)]
        it.add(sweep('arm pin', inlay, rrect(.0010, .0021, .0004), up=(s, 0, 0)), 'silver pins', 'steel')
    # Keyhole bridge: the brow line carries straight across the nose, over a
    # small arch.
    keyhole = [(.0228, 1.6122), (.0228, 1.6214), (-.0228, 1.6214), (-.0228, 1.6122)]
    keyhole += [(-.0228 + .0456 * k / 10, 1.6122 + .0030 * math.sin(math.pi * k / 10) ** .7) for k in range(1, 10)]
    it.add(bevel(plate('keyhole bridge', keyhole, lambda x, z: (Vector((x, _shades_wrap(x, z) + .0029, z)), Vector((0, -1, 0))),
                       .0062, smooth=True), .0014, 2), 'gloss black frame', 'acetate')
    return it


# Noa's face in front of the right eye (eyes included): y of the surface on a
# 1 cm grid, x from -.10 to 0 (columns), z from 1.66 down to 1.55 (rows).
_FACE_X = [-.10 + .01 * i for i in range(11)]
_FACE_Z = [1.660, 1.645, 1.630, 1.620, 1.610, 1.600, 1.590, 1.580, 1.570, 1.560, 1.550]
_FACE_Y = [
    [-.046, -.077, -.096, -.107, -.115, -.123, -.127, -.131, -.134, -.136, -.137],
    [-.050, -.082, -.099, -.111, -.121, -.127, -.130, -.134, -.136, -.138, -.139],
    [-.049, -.082, -.103, -.116, -.124, -.129, -.132, -.135, -.138, -.140, -.140],
    [-.047, -.084, -.106, -.117, -.125, -.131, -.134, -.136, -.139, -.140, -.141],
    [-.046, -.084, -.104, -.114, -.120, -.126, -.132, -.137, -.140, -.141, -.142],
    [-.039, -.083, -.103, -.113, -.118, -.121, -.127, -.131, -.137, -.141, -.142],
    [-.040, -.078, -.099, -.107, -.114, -.120, -.122, -.129, -.131, -.139, -.141],
    [-.044, -.079, -.097, -.105, -.113, -.119, -.121, -.121, -.125, -.135, -.140],
    [-.039, -.080, -.097, -.107, -.114, -.119, -.121, -.123, -.127, -.137, -.146],
    [-.028, -.083, -.100, -.110, -.116, -.120, -.124, -.127, -.132, -.144, -.154],
    [-.032, -.077, -.100, -.112, -.119, -.123, -.126, -.130, -.136, -.150, -.164],
]


def face_y(x, z):
    """Bilinear sample of _FACE_Y."""
    step = (_FACE_Z[0] - _FACE_Z[-1]) / (len(_FACE_Z) - 1)
    fx = min(max((x - _FACE_X[0]) / .01, 0), len(_FACE_X) - 1.0001)
    fz = min(max((_FACE_Z[0] - z) / step, 0), len(_FACE_Z) - 1.0001)
    i, j = int(fx), int(fz)
    tx, tz = fx - i, fz - j
    top = _FACE_Y[j][i] * (1 - tx) + _FACE_Y[j][i + 1] * tx
    bottom = _FACE_Y[j + 1][i] * (1 - tx) + _FACE_Y[j + 1][i + 1] * tx
    return top * (1 - tz) + bottom * tz


def _patch_outline(theta):
    """Eyepatch outline offsets: a rounded shield, broad under the brow and
    narrowing to a soft point over the cheek."""
    A, B, n = .0335, .0282, 2.6
    c, si = math.cos(theta), math.sin(theta)
    x = A * math.copysign(abs(c) ** (2 / n), c)
    z = B * math.copysign(abs(si) ** (2 / n), si)
    if z < 0:
        x *= 1 - .22 * (-z / B) ** 1.6
        z *= 1 + .05 * (-z / B)
    return x, z


def pirate_eyepatch():
    """Moulded black leather eyepatch over the right eye (world space): its rim
    follows the brow, nose and cheek, a tan running stitch frames it, and a
    narrow strap through two brass rings runs across the forehead and around
    the head."""
    it = Item('pirate-eyepatch', 'world')
    cx, cz = -.0490, 1.5965   # wearer's right eye (-x)
    n = 72
    rim = []
    for k in range(n):
        dx, dz = _patch_outline(math.pi - k * TAU / n)
        x, z = cx + dx, cz + dz
        rim.append(Vector((x, face_y(x, z) - .0026, z)))
    # Least-squares plane of the rim, y = a + b x + c z: the cup is that plane
    # bulged forward, bent onto the rim only near the edge, so the dome stays
    # smooth at its centre.
    m = [[0.0] * 3 for _ in range(3)]
    rhs = [0.0] * 3
    for p in rim:
        row = (1.0, p.x, p.z)
        for i in range(3):
            rhs[i] += row[i] * p.y
            for j in range(3):
                m[i][j] += row[i] * row[j]
    plane = Matrix(m).inverted() @ Vector(rhs)

    def cup_point(q, i, lift=0.0):
        x = cx + (rim[i].x - cx) * q
        z = cz + (rim[i].z - cz) * q
        flat = plane[0] + plane[1] * x + plane[2] * z
        rim_flat = plane[0] + plane[1] * rim[i].x + plane[2] * rim[i].z
        y = flat + (rim[i].y - rim_flat) * q * q - .0135 * (1 - q * q) ** .85 - lift
        return Vector((x, y, z))
    rows = [[cup_point(k / 12, i) for i in range(n)] for k in range(13)]
    cup = facing(grid('leather eyepatch cup', rows, True), (0, -1, 0))
    it.add(solid(cup, .0024, -1), 'black leather eyepatch', 'patch-black')
    # Rolled edge, then a running stitch just inside it.
    it.add(sweep('eyepatch rolled edge', rim, circle(.0021, 10), closed=True,
                 up=lambda p, t, i: Vector((0, -1, 0))), 'eyepatch leather rim', 'leather-dark')
    stitches(it, 'eyepatch stitch', [cup_point(.86, i, .0004) for i in range(n)], 'eyepatch stitching', 'thread-tan',
             length=.0029, gap=.0021, radius=.00062)
    # Brass rings at the inner top corner and at the outer corner.
    corners = []
    for theta, axis in ((math.radians(62), (0, -1, .15)), (math.radians(172), (-.6, -1, 0))):
        dx, dz = _patch_outline(theta)
        x, z = cx + dx * 1.02, cz + dz * 1.02
        p = Vector((x, face_y(x, z) - .0052, z))
        corners.append(p)
        it.add(ring('strap ring', p, axis, .0036, .0009, 28, 8), 'eyepatch brass rings', 'brass')
    p_in, p_out = corners
    # Strap: from the inner ring up across the forehead, around the head, and
    # back under the right temple to the outer ring.
    strap_pts = [
        p_in + Vector((.001, -.0006, .003)),
        Vector((-.006, face_y(-.006, 1.632) - .0045, 1.632)),
        skull_point(math.radians(-78), 1.650, .0047),
        skull_point(math.radians(-50), 1.663, .0049),
        skull_point(math.radians(-20), 1.668, .0049),
        skull_point(math.radians(15), 1.664, .0049),
        skull_point(math.radians(55), 1.652, .0049),
        skull_point(math.radians(95), 1.638, .0049),
        skull_point(math.radians(135), 1.622, .0049),
        skull_point(math.radians(175), 1.608, .0049),
        skull_point(math.radians(205), 1.603, .0049),
        Vector((-.0925, face_y(-.0925, 1.6025) - .0038, 1.6025)),
        p_out + Vector((-.0035, .0005, 0)),
    ]
    strap = sweep('eyepatch leather strap', spline(strap_pts, 6), rrect(.0018, .0056, .0008), caps=True,
                  up=lambda p, t, i: Vector((p.x, p.y + .012, 0)))
    it.add(strap, 'eyepatch leather strap', 'leather-dark')
    return it


# ------------------------------------------------------------------ hats

SEAT_Z, IN_RX, IN_RY, CY = 1.692, .118, .143, -.012   # template hat opening
# One `covered` cut serves every covered hat. Their crowns and bands rise from
# the opening, walls up to 4 mm thick inwards (wizard, top hat), the lowest
# edge being the Santa cuff at 1.684 m. From there to the cut plane the hair
# stays TUCK_MARGIN inside the opening, easing in over TUCK_BAND below, so no
# lock pokes through a wall or comes out on top of a brim.
TUCK_TOP, TUCK_BAND, TUCK_MARGIN = 1.684, .016, .006


def tuck_under_opening(ob):
    """Draw a covered haircut (template space) inside the hat opening."""
    import numpy as np
    me = ob.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    matrix = np.array(ob.matrix_world)
    p = co.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]
    t = np.clip((p[:, 2] - (TUCK_TOP - TUCK_BAND)) / TUCK_BAND, 0, 1)
    weight = t * t * (3 - 2 * t)
    dx, dy = p[:, 0], p[:, 1] - CY
    radius = np.hypot(dx, dy)
    angle = np.arctan2(dy, dx)
    limit = 1 / np.sqrt((np.cos(angle) / IN_RX) ** 2 + (np.sin(angle) / IN_RY) ** 2) - TUCK_MARGIN
    target = np.where(radius > limit, limit + (radius - limit) * (1 - weight), radius)
    scale = np.divide(target, radius, out=np.ones_like(radius), where=radius > 1e-9)
    moved = int(np.count_nonzero(target < radius - 1e-7))
    p[:, 0], p[:, 1] = dx * scale, CY + dy * scale
    local = (p - matrix[:3, 3]) @ np.linalg.inv(matrix[:3, :3]).T
    me.vertices.foreach_set('co', local.astype(np.float32).ravel())
    me.update()
    ob['hat_tuck_vertices'] = moved
    return moved


def brim(it, name, outer_rx, outer_ry, height, mat, edge_mat=None, rows=9, n=96, thickness=.0045):
    """Annular brim from the head opening; height(t, a) lifts it (template)."""
    def S(u, v):
        a = u * TAU
        rx = IN_RX + (outer_rx - IN_RX) * v
        ry = IN_RY + (outer_ry - IN_RY) * v
        return Vector((rx * math.cos(a), CY + ry * math.sin(a), SEAT_Z + height(v, a)))
    ob = surface(name, S, n, rows)
    it.add(solid(ob, thickness, 0), name, mat)
    edge = [S(i / n, 1) for i in range(n)]
    it.add(sweep(name + ' binding', edge, circle(thickness * .62, 10), closed=True,
                 up=lambda p, t, i: Vector((p.x, p.y - CY, 0))), name, edge_mat or mat)
    return S


def feather(it, name, root, direction, bend, length, width, mat, twist=0.0):
    """Tapered vane with notches along a curved quill."""
    root, direction, bend = Vector(root), Vector(direction).normalized(), Vector(bend)
    steps = 26
    spine = [root + direction * (length * k / steps) + bend * ((k / steps) ** 2 * length) for k in range(steps + 1)]
    rows = []
    for k, p in enumerate(spine):
        q = k / steps
        t = (spine[min(k + 1, steps)] - spine[max(k - 1, 0)]).normalized()
        side = t.cross(Vector((0, -1, 0))).normalized()
        side = (side * math.cos(twist * q) + t.cross(side) * math.sin(twist * q)).normalized()
        normal = t.cross(side)
        w = width * math.sin(min(1, q * 1.15) * math.pi) ** .7 * (1 - .1 * q)
        notch = 1 - .35 * (1 if k in (9, 16, 21) else 0)
        curl = normal * (.0022 * math.sin(q * math.pi))
        rows.append([p - side * w * .9 * notch + curl, p + normal * .0006, p + side * w * notch + curl])
    vane = grid(name, rows, closed_u=False)
    it.add(solid(vane, .0009, 0), name, mat)
    it.add(sweep(name + ' quill', spine[:-2], circle(.0012, 8),
                 [(1 - .7 * k / steps, 1 - .7 * k / steps) for k in range(steps - 1)]), name, mat)


def beret():
    it = Item('feather-beret', 'template')
    # Leather headband holding the opening.
    def band(u, v):
        a = u * TAU
        rx, ry = IN_RX + .001 + .002 * v, IN_RY + .001 + .002 * v
        return Vector((rx * math.cos(a), CY + ry * math.sin(a), 1.690 + .014 * v))
    it.add(solid(surface('beret leather band', band, 96, 4), .004, 0), 'beret leather band', 'leather')
    for z in (1.6905,):
        it.add(sweep('band piping', [band(i / 96, (z - 1.69) / .014) for i in range(96)], circle(.0024, 8), closed=True,
                     up=lambda p, t, i: Vector((p.x, p.y - CY, 0))), 'beret leather band', 'leather-dark')
    # Soft crown: it balloons over the band, sags towards the right side and
    # carries a few gathered folds.
    tilt = Matrix.Rotation(-.15, 4, 'Y')
    pivot = Vector((0, CY, 1.703))

    def crown(u, v):
        a = u * TAU
        bulge = math.sin(min(1, v * 1.6) * math.pi / 2)
        top = max(0, (v - .45) / .55)
        r = (1 + .33 * bulge) * (1 - top ** 1.8)
        fold = 1 + .018 * math.sin(7 * a + .6) * math.sin(v * math.pi) ** 2
        rx, ry = IN_RX * r * fold, IN_RY * r * .97 * fold
        z = 1.702 + .032 * math.sin(v * math.pi / 2) + .036 * top ** .8 - .004 * (1 - bulge)
        p = Vector((rx * math.cos(a) - .012 * bulge, CY + ry * math.sin(a), z))
        return pivot + (tilt @ (p - pivot)) if v > .02 else p
    it.add(solid(surface('beret wool crown', crown, 96, 26), .004, -1), 'beret wool crown', 'wool-sage')
    top = crown(0, 1)
    it.add(sweep('beret stalk', [top - Vector((0, 0, .002)), top + Vector((.002, 0, .010))],
                 circle(.0026, 10), [(1, 1), (.7, .7)]), 'beret wool crown', 'wool-sage')
    # Brooch and feathers on the wearer's right, above the band.
    a = math.radians(214)
    pin = Vector(((IN_RX + .012) * math.cos(a), CY + (IN_RY + .012) * math.sin(a), 1.711))
    normal = Vector((math.cos(a), math.sin(a) * .8, .1)).normalized()
    feather(it, 'ivory pheasant feather', pin + Vector((.002, .008, .004)), (-.35, .5, 1), (-.3, .3, -.1), .14, .019,
            'feather', .25)
    feather(it, 'russet feather', pin + Vector((.004, .006, .002)), (-.6, .35, .75), (-.25, .25, -.18), .095, .015,
            'feather-russet', .15)
    it.add(ring('brooch rim', pin, normal, .0092, .0022, 32, 8), 'gold brooch', 'gold')
    it.add(gem('brooch gem', pin + normal * .0014, normal, .0072, .004, 12), 'brooch gem', 'turquoise')
    it.add(beads('brooch beads', [pin + (frame_from(normal)[0] * math.cos(k * TAU / 10)
                                         + frame_from(normal)[1] * math.sin(k * TAU / 10)) * .0122
                                  for k in range(10)], .0017, 8, 5), 'gold brooch', 'gold')
    return it


def _star_outline(r, points=5, inner=.45):
    return [(math.sin(i * math.pi / points) * r * (1 if i % 2 == 0 else inner),
             math.cos(i * math.pi / points) * r * (1 if i % 2 == 0 else inner)) for i in range(points * 2)]


def wizard_hat():
    it = Item('wizard-hat', 'template')

    def lift(v, a):
        return -.003 * v + v * v * (.0075 * math.sin(2 * a + .5)) - .013 * v ** 3 + .016 * v ** 4 * max(0, math.sin(a))
    brim(it, 'wide wizard brim', .238, .222, lift, 'felt-plum', thickness=.005)
    # Crown swept along a bent spine: tall, creased, with a drooping tip.
    spine = spline([(0, CY, 1.689), (0, -.010, 1.77), (0, -.002, 1.85), (.004, .012, 1.93), (.008, .022, 1.995),
                    (.010, .014, 2.045), (.009, -.012, 2.074), (.007, -.044, 2.078), (.004, -.068, 2.062)], 8)
    radii = spline([(.1185, .1435, 0), (.111, .132, 0), (.093, .107, 0), (.068, .077, 0), (.045, .050, 0),
                    (.031, .033, 0), (.019, .020, 0), (.010, .010, 0), (.0015, .0015, 0)], 8)
    count = len(spine)
    scales = []
    for k, r in enumerate(radii):
        q = k / (count - 1)
        crease = 1 + .07 * math.exp(-((q - .66) / .05) ** 2) + .04 * math.exp(-((q - .42) / .05) ** 2)
        scales.append((r.x * crease, r.y * crease))
    crown_ob = sweep('wizard crown', spine, circle(1, 64), scales, up=(1, 0, 0))
    it.add(solid(crown_ob, .004, -1), 'wizard crown', 'felt-plum')

    # Gold band with a square buckle and a turquoise stone at the front.
    def band(u, v):
        a = u * TAU
        return Vector(((IN_RX + .0015 - .004 * v) * math.cos(a), CY + (IN_RY + .0015 - .005 * v) * math.sin(a),
                       1.700 + .028 * v))
    it.add(solid(surface('gold band', band, 96, 3), .0022, 0), 'gold band', 'gold')
    front = band(.75, .5) + Vector((0, -.004, 0))
    for (dx, dz, w, h) in [(0, .0125, .03, .005), (0, -.0125, .03, .005), (.0125, 0, .005, .03), (-.0125, 0, .005, .03)]:
        it.add(bevel(sweep('buckle bar', [front + Vector((dx, .002, dz)), front + Vector((dx, -.003, dz))],
                           rrect(w, h, .0012), up=(1, 0, 0)), .0008, 2), 'gold band', 'gold')
    it.add(gem('buckle stone', front + Vector((0, -.001, 0)), (0, -1, 0), .0085, .006, 12), 'buckle stone', 'turquoise')

    # Gold stars stitched on the crown.
    for q, a, size in [(.24, 215, .017), (.37, 300, .013), (.52, 245, .011), (.3, 20, .014), (.64, 290, .009),
                       (.46, 150, .012), (.2, 110, .013), (.42, 70, .010), (.58, 340, .009)]:
        k = min(count - 2, int(q * (count - 1)))
        centre, t = spine[k], (spine[k + 1] - spine[k]).normalized()
        ang = math.radians(a)
        p = centre + Vector((scales[k][0] * math.cos(ang), scales[k][1] * math.sin(ang), 0))
        nrm = Vector((math.cos(ang) / scales[k][0], math.sin(ang) / scales[k][1], 0)).normalized()
        nrm = (nrm - t * nrm.dot(t)).normalized()
        side, upv, nn = frame_from(nrm, t)
        outline = _star_outline(size)
        it.add(bevel(plate('crown star', outline, lambda s, tt: (p - nn * .0008 + side * s + upv * tt, nn), .0022),
                     .0008, 1), 'gold stars', 'gold')
    return it


def classy_hat():
    it = Item('classy-hat', 'template')

    def lift(v, a):
        side = math.cos(a) ** 2
        return -.002 * v + .021 * side * v ** 2.6 - .004 * (1 - side) * v * v
    brim(it, 'curled top hat brim', .186, .178, lift, 'felt-black', thickness=.0045)
    # Waisted crown with a slight bell towards the top.
    rows = [(1.690, 1.0), (1.72, .992), (1.78, .975), (1.84, .99), (1.895, 1.035), (1.918, 1.05), (1.925, 1.03),
            (1.9285, .98)]
    n = 80
    grid_rows = [[Vector((IN_RX * q.y * math.cos(a), CY + IN_RY * q.y * math.sin(a), q.x))
                  for a in [i * TAU / n for i in range(n)]] for q in spline([(z, f, 0) for z, f in rows], 4)]
    top = grid('top hat crown', grid_rows, cap_end=True)
    it.add(solid(top, .004, -1), 'top hat crown', 'felt-black')

    # Grosgrain band with a flat bow on the wearer's left.
    def band(u, v):
        a = u * TAU
        z = 1.700 + .036 * v
        f = .992 + .0 * v
        return Vector(((IN_RX * f + .0024) * math.cos(a), CY + (IN_RY * f + .0024) * math.sin(a), z))
    it.add(solid(surface('silk band', band, 96, 4), .0018, 0), 'grosgrain band', 'silk-burgundy')
    for v in (0, 1):
        it.add(sweep('band edge', [band(i / 96, v) for i in range(96)], circle(.0012, 6), closed=True,
                     up=lambda p, t, i: Vector((p.x, p.y - CY, 0))), 'grosgrain band', 'silk-burgundy')
    knot = band(0, .5)

    def on_crown(y, z, lift=0.0):
        """Point on the band's outer surface at the wearer's left, and its normal."""
        x = math.sqrt(max(0.0, 1 - ((y - CY) / (IN_RY * .992 + .0024)) ** 2)) * (IN_RX * .992 + .0024)
        nrm = Vector((x / (IN_RX * .992) ** 2, (y - CY) / (IN_RY * .992) ** 2, 0)).normalized()
        return Vector((x, y, z)) + nrm * lift, nrm
    for sign in (1, -1):
        lobe = []
        for k in range(28):
            f = k * TAU / 28
            reach = .5 + .5 * math.cos(f)            # 1 at the lobe's far end
            lobe.append((knot.y + sign * (.0205 + .0195 * math.cos(f)),
                         knot.z + .0125 * math.sin(f) * (.4 + .6 * reach)))
        it.add(bevel(plate('bow loop', lobe, lambda s, t: on_crown(s, t, .0024), .011, smooth=True), .0046, 4),
               'grosgrain band', 'silk-burgundy')
        tail = [(knot.y + sign * .002, knot.z - .002), (knot.y + sign * .012, knot.z - .026),
                (knot.y + sign * .0195, knot.z - .031), (knot.y + sign * .0155, knot.z - .023),
                (knot.y + sign * .008, knot.z - .002)]
        it.add(bevel(plate('bow tail', tail if sign < 0 else list(reversed(tail)), lambda s, t: on_crown(s, t, .0026),
                           .0026), .0009, 2), 'grosgrain band', 'silk-burgundy')
    knot_outline = [(knot.y + .0068 * math.cos(k * TAU / 16), knot.z + .0092 * math.sin(k * TAU / 16)) for k in range(16)]
    it.add(bevel(plate('bow knot', knot_outline, lambda s, t: on_crown(s, t, .005), .0118, smooth=True), .0048, 4),
           'grosgrain band', 'silk-burgundy')
    return it


def _plush(p, scale, amount):
    """Soft fur tufts: two octaves of Perlin noise (deterministic) around p."""
    q = Vector(p) * scale
    return amount * (noise.noise(q) + .45 * noise.noise(q * 2.3 + Vector((3.1, 1.7, 5.3))))


def _outward(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()
    return ob


def santa_hat():
    """Floppy Santa hat: plush fur cuff, flopped velvet crown, pompom and holly."""
    it = Item('santa-hat', 'template')
    zc, half_h, half_w, clear = 1.713, .029, .0118, .0008
    rx, ry = IN_RX + clear, IN_RY + clear

    def cuff(a, phi, fluff=True):
        """Rolled cuff around the head opening: a squircle section swept on the
        opening ellipse, flat on the head and tufted outside."""
        c, s = math.cos(phi), math.sin(phi)
        d = half_w + half_w * math.copysign(abs(c) ** (2 / 3), c)
        base = Vector((rx * math.cos(a), CY + ry * math.sin(a), zc + half_h * math.copysign(abs(s) ** (2 / 3), s)))
        n = Vector((math.cos(a) / rx, math.sin(a) / ry, 0)).normalized()
        if fluff:
            d += _plush(base, 80, .0028) * max(0.0, min(1.0, (c + .35) / .7))
        return base + n * d
    rows = [[cuff(i * TAU / 128, k * TAU / 28) for i in range(128)] for k in range(28)]
    it.add(_outward(grid('plush fur cuff', rows, closed_v=True)), 'plush fur cuff', 'fur-white')

    # Velvet crown tucked into the cuff. It rises, then flops over in a wide
    # bend (wider than the tube, so the fold never pinches) towards the
    # wearer's left and back, where the pompom hangs beside the head.
    flop = Vector((.91, .41, 0)).normalized()
    profile = [(0, 1.708), (0, 1.745), (.002, 1.79), (.008, 1.83), (.020, 1.865), (.040, 1.895), (.068, 1.915),
               (.098, 1.918), (.124, 1.905), (.146, 1.882), (.160, 1.852), (.166, 1.82)]
    spine = spline([(flop.x * h, CY + flop.y * h, z) for h, z in profile], 6)
    radii = spline([(.1245, .1495, 0), (.1215, .1455, 0), (.106, .124, 0), (.084, .095, 0), (.060, .065, 0),
                    (.042, .044, 0), (.031, .032, 0), (.025, .025, 0), (.020, .020, 0), (.016, .016, 0),
                    (.013, .013, 0), (.0105, .0105, 0)], 6)
    count, n = len(spine), 56
    rows = []
    for k, p in enumerate(spine):
        q = k / (count - 1)
        t = (spine[min(k + 1, count - 1)] - spine[max(k - 1, 0)]).normalized()
        N = (Vector((0, 1, 0)) - t * t.y).normalized()
        B = t.cross(N)
        row = []
        for i in range(n):
            a = i * TAU / n
            # Soft velvet ripples, strongest midway up the crown.
            w = 1 + .022 * math.sin(5 * a + 4 * q) * math.sin(math.pi * q)
            row.append(p + N * (radii[k].y * w * math.cos(a)) + B * (radii[k].x * w * math.sin(a)))
        rows.append(row)
    it.add(solid(grid('santa velvet crown', rows), .0035, -1), 'santa velvet crown', 'velvet-red')

    # Fluffy pompom on the tip.
    tip = spine[-1] + (spine[-1] - spine[-2]).normalized() * .012
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=40, v_segments=24, radius=1)
    for v in bm.verts:
        d = v.co.normalized()
        v.co = tip + d * (.031 + _plush(d, 6, .0036))
    it.add(link('fur pompom', bm), 'plush fur cuff', 'fur-white')

    # Holly sprig on the cuff at the wearer's right front.
    a0 = math.radians(228)
    root = cuff(a0, 0, False)
    out = Vector((math.cos(a0) / rx, math.sin(a0) / ry, 0)).normalized()
    side = Vector((0, 0, 1)).cross(out).normalized()
    upv = Vector((0, 0, 1))
    leaf = [(0, 0), (.004, .003), (.0086, .0058), (.0063, .0105), (.0089, .0155), (.0059, .0195), (.0073, .0245),
            (.0036, .0282), (0, .034)]
    outline = leaf + [(-x, y) for x, y in reversed(leaf[1:-1])]
    for beta in (math.radians(48), math.radians(-42)):
        ds = side * math.cos(beta) - upv * math.sin(beta)
        dt = upv * math.cos(beta) + side * math.sin(beta)

        def place(s, t, ds=ds, dt=dt):
            return root + out * (.0045 + 14 * s * s + .03 * t * t) + ds * s + dt * (t + .004), out
        it.add(bevel(plate('holly leaf', outline, place, .0016, smooth=True), .0005, 1), 'holly leaves', 'holly')
    berries = [root + out * .0078 + side * dx + upv * dz for dx, dz in [(0, .0035), (-.0052, -.0012), (.0049, -.0021)]]
    it.add(beads('holly berry', berries, .0046, 12, 8), 'holly berries', 'berry')
    return it


def kings_crown():
    it = Item('gold-crown', 'template')
    z0, z1 = 1.697, 1.733

    def band(u, v):
        a = u * TAU
        rx, ry = .1205 + .0055 * v, .1475 + .0055 * v
        return Vector((rx * math.cos(a), CY + ry * math.sin(a), z0 + (z1 - z0) * v))

    def outward(u, v):
        a = u * TAU
        return Vector((math.cos(a) / .123, math.sin(a) / .15, -.05)).normalized()
    it.add(solid(surface('crown band', band, 128, 6), .0055, 1), 'gold crown', 'gold')
    # Beaded rims above and below the band.
    for v, count, r in [(0.0, 64, .0029), (1.0, 64, .0026)]:
        pts = [band(k / count, v) + outward(k / count, v) * .0058 for k in range(count)]
        it.add(beads('crown beading', pts, r, 8, 6), 'crown pearls', 'pearl' if v else 'gold')

    def place(u0):
        def at(s, t):
            a = u0 * TAU + s / .135
            u = (a / TAU) % 1
            v = min(1.0, max(0.0, t / (z1 - z0)))
            p = band(u, v) if t <= z1 - z0 else band(u, 1) + Vector((0, 0, t - (z1 - z0)))
            if t > z1 - z0:
                # Points lean slightly outward like a real open crown.
                p += outward(u, 1) * (t - (z1 - z0)) * .16
            return p + outward(u, 1) * .0005, outward(u, 1)
        return at
    fleur = [(0, .052), (.004, .046), (.0075, .036), (.0078, .026), (.006, .019), (.009, .022), (.014, .031),
             (.020, .036), (.0245, .033), (.0252, .026), (.0215, .019), (.016, .0145), (.0125, .0118),
             (.0135, .0060), (.0105, .0020), (.0105, -.002)]
    fleur = [(x, z + .028) for x, z in fleur]
    fleur_outline = fleur + [(-x, z) for x, z in reversed(fleur)]
    spike = [(0, .074), (.0045, .062), (.0085, .045), (.0125, .031), (.0145, .026), (-.0145, .026), (-.0125, .031),
             (-.0085, .045), (-.0045, .062)]
    for k in range(8):
        u = .75 + k / 8
        at = place(u)
        if k % 2 == 0:
            it.add(bevel(plate('fleur-de-lis', fleur_outline, at, .0048), .0012, 2), 'gold crown', 'gold')
            it.add(bevel(plate('fleur band', [(-.017, .037), (.017, .037), (.017, .043), (-.017, .043)],
                               lambda s, t: (at(s, t)[0] + at(s, t)[1] * .0045, at(s, t)[1]), .0022), .0008, 1),
                   'gold crown', 'gold-dark')
            gem_key = ['ruby', 'sapphire', 'ruby', 'sapphire'][k // 2]
            p, nrm = at(0, .0165)
            it.add(ring('gem setting', p + nrm * .0048, nrm, .0088, .0019, 32, 8), 'gold crown', 'gold')
            it.add(gem('band jewel', p + nrm * .0052, nrm, .0082, .0055, 12, .82), 'band jewels ' + gem_key, gem_key)
        else:
            it.add(bevel(plate('crown point', list(reversed(spike)), at, .0045), .0012, 2),
                   'gold crown', 'gold')
            p, nrm = at(0, .079)
            it.add(beads('point pearl', [p + nrm * .0022], .0058, 14, 9), 'crown pearls', 'pearl')
            p, nrm = at(0, .0165)
            it.add(gem('band emerald', p + nrm * .0052, nrm, .0056, .004, 10), 'band jewels emerald', 'emerald')
            it.add(ring('emerald setting', p + nrm * .0048, nrm, .0062, .0015, 24, 8), 'gold crown', 'gold')
        # Small studs between the jewels.
        for side in (-1, 1):
            p, nrm = at(side * .027, .0165)
            it.add(beads('band stud', [p + nrm * .0052], .0021, 8, 5), 'crown pearls', 'pearl')
    return it


def helmet():
    """Horned steel helmet: spangen dome, brow band, nasal, cheek and neck guards."""
    it = Item('steel-helm', 'world')
    cy, apex, wall = -.02, 1.776, 1.655
    RX, RY = .1255, .1375

    def edge(a):
        return 1.623 - .029 * math.sin(a) + .004 * math.cos(2 * a)

    def shape(z):
        if z <= wall:
            return 1 + .035 * min(1, (wall - z) / .06)
        s = min(1, (z - wall) / (apex - wall))
        return max(0, 1 - s ** 2.3) ** .55

    def dome(u, v, offset=0.0):
        a = u * TAU - math.pi / 2
        z = edge(a) + (apex - edge(a)) * v
        f = shape(z)
        n2 = Vector((math.cos(a) / RX, math.sin(a) / RY, 0)).normalized()
        return Vector((RX * f * math.cos(a), cy + RY * f * math.sin(a), z)) + n2 * offset * min(1, f * 3)
    shell = surface('helmet dome', dome, 112, 44, cap_end=False)
    it.add(solid(shell, .0045, -1), 'polished steel', 'steel')

    # Brow band, trims and rivets.
    loop = [dome(i / 112, .045, .0022) for i in range(112)]
    it.add(sweep('brow band', loop, rrect(.0044, .0235, .0018), closed=True,
                 up=lambda p, t, i: Vector((p.x, p.y - cy, 0))), 'band steel', 'steel-dark')
    for v, dz, r in [(0, -.0046, .0024), (.12, 0, .0018)]:
        trim = [dome(i / 112, v, .0046) + Vector((0, 0, dz)) for i in range(112)]
        it.add(sweep('brass trim', trim, circle(r, 10), closed=True,
                     up=lambda p, t, i: Vector((p.x, p.y - cy, 0))), 'brass trim', 'brass')
    rivets = [dome(k / 20 + .025, .045, .0068) for k in range(20) if k not in (0, 5, 15)]
    it.add(beads('band rivet', rivets, .0026, 10, 6), 'brass trim', 'brass')

    # Crest ridge from brow to nape and side spangen bands with rivets.
    crest = [dome(.0, .1 + .9 * k / 15, .001) for k in range(15)] + [dome(.5, 1 - .9 * k / 15, .001) for k in range(16)]
    it.add(sweep('crest ridge', spline(crest, 4), [(-.003, -.0075), (.0012, -.0052), (.0036, -.0016), (.0042, 0),
                                                         (.0036, .0016), (.0012, .0052), (-.003, .0075)], up=lambda p, t, i: Vector((p.x, p.y - cy, p.z - 1.6))),
           'polished steel', 'steel')
    for u in (.25, .75):
        strap = [dome(u, v, .0028) for v in [.11 + k * .8 / 24 for k in range(25)]]
        it.add(sweep('spangen band', strap, rrect(.003, .0165, .0012),
                     up=lambda p, t, i: Vector((p.x, p.y - cy, p.z - 1.62))), 'band steel', 'steel-dark')
        it.add(beads('spangen rivet', [dome(u, v, .0062) for v in (.2, .36, .52, .68)], .0022, 10, 6), 'brass trim', 'brass')
    for u in (0, .5):
        it.add(beads('crest rivet', [dome(u, v, .0092) for v in (.16, .3)], .0021, 10, 6), 'brass trim', 'brass')

    # Nasal: a tapered bar that stays clear of any eyewear.
    top = dome(.0, .02, .004)
    nasal = [top + Vector((0, 0, .004)), Vector((0, -.1655, 1.628)), Vector((0, -.1685, 1.606)),
             Vector((0, -.1695, 1.596))]
    nasal = spline(nasal, 6)
    count = len(nasal)
    it.add(bevel(sweep('nasal guard', nasal, rrect(.0048, 1, .0015),
                       [(1, .0205 - .008 * (k / (count - 1)) + .004 * max(0, (k / (count - 1) - .8) / .2))
                        for k in range(count)], up=(0, -1, 0)), .0008, 2), 'band steel', 'steel-dark')
    it.add(beads('nasal rivet', [top + Vector((0, -.0052, -.012))], .0024, 10, 6), 'brass trim', 'brass')

    # Cheek guards hinged under the band, in front of the ears.
    for s in (1, -1):
        def guard(u, v, s=s):
            y = (-.109 + .032 * v ** 1.5) * (1 - u) + (-.043 - .014 * v) * u
            z = 1.642 - .094 * v * (1 - .28 * (2 * u - 1) ** 2)
            x = (.107 + .012 * (y + .109) / .066) - .010 * v * v + .0035 * math.sin(math.pi * u) * math.sin(math.pi * v)
            return Vector((s * x, y, z))
        g = surface('cheek guard', guard, 18, 14, closed_u=False)
        if s < 0:
            g.data.flip_normals()
        it.add(solid(g, .0038, -s), 'polished steel', 'steel')
        rim = [guard(k / 20, 0) for k in range(21)] + [guard(1, k / 16) for k in range(1, 17)] + \
              [guard(1 - k / 20, 1) for k in range(1, 21)] + [guard(0, 1 - k / 16) for k in range(1, 16)]
        it.add(sweep('guard trim', rim, circle(.0017, 8), closed=True,
                     up=lambda p, t, i: Vector((p.x, 0, 0))), 'brass trim', 'brass')
        it.add(beads('guard rivet', [guard(u, v) + Vector((s * .0055, 0, 0)) for u, v in [(.3, .22), (.7, .22), (.5, .7)]],
                     .0022, 10, 6), 'brass trim', 'brass')
        it.add(sweep('guard hinge', [guard(.15, 0) + Vector((s * .003, 0, .003)), guard(.85, 0) + Vector((s * .003, 0, .003))],
                     circle(.0032, 12), up=(0, 0, 1)), 'brass trim', 'brass')

    # Neck guard in two overlapping lames.
    for lame, (v0, v1, grow) in enumerate([(0, .55, 0), (.45, 1, .0035)]):
        def neck(u, v, v0=v0, v1=v1, grow=grow):
            a = math.radians(48 + 84 * u)
            w = v0 + (v1 - v0) * v
            ends = 1 - .45 * abs(2 * u - 1) ** 3
            z = edge(a) + .003 - .046 * w * ends
            f = 1.035 + .045 * w
            return Vector((RX * f * math.cos(a), cy + RY * f * math.sin(a), z)) + \
                Vector((math.cos(a), math.sin(a), 0)) * (.001 + grow)
        it.add(solid(surface('neck guard lame', neck, 30, 6, closed_u=False), .0035, 1), 'polished steel', 'steel')
        it.add(sweep('lame trim', [neck(k / 30, 1) for k in range(31)], circle(.0016, 8),
                     up=(0, 0, 1)), 'brass trim', 'brass')

    # Horns in brass sockets: out, up, then forward.
    for s in (1, -1):
        base = dome(.25 if s > 0 else .75, .40)
        out = Vector((s, 0, .25)).normalized()
        it.add(sweep('horn socket', [base - out * .006, base + out * .013], circle(.0235, 24),
                     [(1, 1), (.92, .92)], up=(0, 0, 1)), 'brass trim', 'brass')
        it.add(ring('socket ring', base + out * .012, out, .0215, .0026, 36, 8), 'brass trim', 'brass')
        pts = [base + out * .01, base + Vector((s * .038, -.002, .014)), base + Vector((s * .066, -.009, .040)),
               base + Vector((s * .080, -.021, .076)), base + Vector((s * .077, -.037, .110)),
               base + Vector((s * .064, -.050, .132))]
        horn = spline(pts, 10)
        count = len(horn)
        split = int(count * .8)

        def radius(k):
            q = k / (count - 1)
            ridge = 1 + .05 * max(0, math.sin(q * math.pi * 10)) * (1 - q)
            return (.0182 * (1 - q) ** .8 + .0012) * ridge
        body = [(radius(k), radius(k)) for k in range(count)]
        it.add(sweep('ivory horn', horn[:split + 1], circle(1, 20), body[:split + 1], caps=False), 'ivory horns', 'horn')
        it.add(sweep('horn tip', horn[split:], circle(1, 20), body[split:]), 'horn tips', 'horn-tip')
    return it


def cord(name, path, radius, closed=True, lobes=3, pitch=.006, n=12):
    """Twisted straw cord: a lobed section turning along the path, one lobe
    passing every `pitch` metres."""
    path = [Vector(p) for p in path]
    count = len(path)
    rows, travelled = [], 0.0
    for i, p in enumerate(path):
        a = path[(i - 1) % count] if closed else path[max(i - 1, 0)]
        b = path[(i + 1) % count] if closed else path[min(i + 1, count - 1)]
        if i:
            travelled += (p - path[i - 1]).length
        t = (b - a).normalized()
        ref = Vector((0, 0, 1)) if abs(t.z) < .9 else Vector((1, 0, 0))
        normal = (ref - t * ref.dot(t)).normalized()
        binormal = t.cross(normal)
        twist = travelled / (pitch * lobes) * TAU
        row = []
        for k in range(n):
            angle = k * TAU / n
            r = radius * (1 + .2 * math.cos(lobes * angle - twist))
            row.append(p + normal * (r * math.cos(angle)) + binormal * (r * math.sin(angle)))
        rows.append(row)
    return grid(name, rows, True, closed, not closed, not closed)


STRAW_ROWS, STRAW_STRANDS = 6, 14   # plait rows and strands per texture tile
STRAW_TILE = .036                     # metres covered by the six rows of a tile


def smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def straw_hat():
    """Luffy's straw hat: a tall rounded crown over a broad crimson band, and a
    wide, nearly flat brim finished with a twisted straw edge and a few frayed
    straws (template space). The sewn plait rows come from the straw maps
    (surface_textures), so the shapes themselves stay smooth."""
    it = Item('straw-hat', 'template')
    rx0, ry0 = IN_RX + .0055, IN_RY + .0055
    wall, top = .046, .141
    ratio0 = ry0 / rx0

    # Crown meridian (radius factor, height above the seat): a short wall that
    # carries the band, then a full superelliptic dome.
    meridian = [(1.0 - .015 * k / 7, -.004 + (wall + .004) * k / 7) for k in range(8)]
    for k in range(1, 25):
        t = k / 24 * math.pi / 2
        meridian.append((.985 * math.cos(t) ** (2 / 2.35), wall + (top - wall) * math.sin(t) ** (2 / 2.35)))
    lengths = [0.0]
    for (r0, h0), (r1, h1) in zip(meridian, meridian[1:]):
        lengths.append(lengths[-1] + math.hypot((r1 - r0) * (rx0 + ry0) / 2, h1 - h0))
    q_wall = lengths[7] / lengths[-1]

    def crown_point(a, k):
        f, h = meridian[k]
        # The opening follows the head; the dome rounds off towards the top.
        ratio = ratio0 + (1.06 - ratio0) * smoothstep((lengths[k] / lengths[-1] - q_wall) / (1 - q_wall))
        return Vector((rx0 * f * math.cos(a), CY + rx0 * ratio * f * math.sin(a), SEAT_Z + h))

    n = 112
    rows = [[crown_point(i * TAU / n, k) for i in range(n)] for k in range(len(meridian))]
    crown = grid('straw crown dome', rows, uv=lambda i, j: (i / n * 9, lengths[j] / STRAW_TILE))
    it.add(solid(crown, .004, -1), 'golden straw crown', 'straw')

    # Broad crimson band, flat and taut around the crown wall.
    def wall_point(a, h, out=0.0):
        f = 1 - .015 * (h + .004) / (wall + .004)
        rx, ry = rx0 * f, ry0 * f
        normal = Vector((math.cos(a) / rx, math.sin(a) / ry, 0)).normalized()
        return Vector((rx * math.cos(a), CY + ry * math.sin(a), SEAT_Z + h)) + normal * out, normal
    band_low, band_high, lift = -.0015, .0405, .0021

    def band(u, v):
        return wall_point(u * TAU, band_low + (band_high - band_low) * v, lift)[0]
    it.add(solid(surface('crimson band', band, n, 7), .0016, 1), 'crimson band', 'ribbon-red')
    for h in (band_low, band_high):
        edge = [wall_point(i * TAU / n, h, lift + .0008)[0] for i in range(n)]
        it.add(sweep('band hem', edge, circle(.0011, 8), closed=True,
                     up=lambda p, t, i: Vector((0, 0, 1))), 'crimson band', 'ribbon-red')
    # The band's end overlaps itself at the back, cut on a slant.
    start = math.radians(108)
    flap = [(start, band_low + .0012), (start + .105, band_low + .0012), (start + .125, band_high - .0012),
            (start, band_high - .0012)]

    def on_band(s, t):
        p, normal = wall_point(s, t, lift + .0016)
        return p, normal
    it.add(bevel(plate('band overlap', flap, on_band, .0011, smooth=True), .0004, 1), 'crimson band', 'ribbon-red')

    # Wide brim: nearly flat, settling a little towards its edge, gently uneven.
    outer_rx, outer_ry = .272, .291

    def brim_point(u, v):
        a = u * TAU
        rx = rx0 - .002 + (outer_rx - rx0 + .002) * v
        ry = ry0 - .002 + (outer_ry - ry0 + .002) * v
        droop = -.016 * v ** 1.8 + .0035 * math.cos(2 * a) * v ** 2
        wave = (.0030 * math.sin(3 * a + .9) + .0016 * math.sin(7 * a + 2.1)) * v ** 2.2
        return Vector((rx * math.cos(a), CY + ry * math.sin(a), SEAT_Z - .0015 + droop + wave))
    brim_width = (outer_rx + outer_ry - rx0 - ry0) / 2
    brim = surface('straw wide brim', brim_point, 144, 14,
                   uv=lambda u, v: (u * 15, v * brim_width / STRAW_TILE))
    it.add(solid(brim, .0046, 0), 'golden straw brim', 'straw')

    # Twisted straw edge, and the frayed straws Luffy's hat is known for.
    edge = [brim_point(i / 900, 1) for i in range(900)]
    it.add(cord('braided brim edge', edge, .0036, pitch=.0055), 'braided straw edge', 'straw-weave')
    for degrees, spread, tilt, length in [(14, -.45, .10, .019), (17, .05, -.06, .027), (20, .5, .14, .015),
                                          (149, .35, .08, .021), (153, -.2, -.1, .025), (241, .3, .12, .014),
                                          (302, -.4, -.05, .018), (306, .15, .1, .024), (309, .55, -.12, .013),
                                          (357, .25, .06, .016)]:
        u = degrees / 360
        root = brim_point(u, .985)
        out = (brim_point(u, 1) - brim_point(u, .9)).normalized()
        side = Vector((0, 0, 1)).cross(out).normalized()
        direction = (out + side * spread + Vector((0, 0, tilt))).normalized()
        bend = side * (.18 * spread) - Vector((0, 0, .1))
        path = [root + direction * (length * k / 6) + bend * (length * (k / 6) ** 2) for k in range(7)]
        it.add(sweep('frayed straw', path, rrect(.0007, .0024, .0003), [(1, 1 - .75 * k / 6) for k in range(7)],
                     up=lambda p, t, i: Vector((0, 0, 1))), 'braided straw edge', 'straw-weave')
    return it


ITEMS = [goggles, sunglasses, pirate_eyepatch, beret, wizard_hat, classy_hat, kings_crown, helmet, santa_hat, straw_hat]


def build(emit, world_to_template, materials, only=None):
    """Create every item; `emit(obj, item_id, name, material)` tags each part."""
    for maker in ITEMS:
        it = maker()
        if only and it.item_id not in only:
            for ob, _name, _mat in it.parts:
                bpy.data.objects.remove(ob, do_unlink=True)
            continue
        groups = {}
        for ob, name, mat in it.parts:
            groups.setdefault(mat, (name, []))[1].append(ob)
        for mat, (name, obs) in groups.items():
            ob = bake_join(obs, name)
            if it.space == 'world':
                ob.matrix_world = world_to_template @ ob.matrix_world
            ob.data.materials.clear()
            ob.data.materials.append(materials[mat])
            emit(ob, it.item_id, name, mat)


def make_materials(material):
    """Materials through the build's own factory: material(name, colour, rough, metal, glow)."""
    return {key: material(*spec) for key, spec in MATERIALS.items()}


def straw_maps(directory, colour, size=512):
    """Tileable sewn-plait maps (albedo, tangent normal, roughness) as PNGs.

    A tile holds STRAW_ROWS rows of flat plait along u. In each row the
    strands slant one way in the upper half and the other way in the lower
    half, the herringbone of a straw braid; the seams between rows sink and
    darken. Returns {'color'|'normal'|'roughness': path}.
    """
    import numpy as np
    v, u = np.mgrid[0:size, 0:size].astype(np.float64) / size
    r = v * STRAW_ROWS
    fr = r - np.floor(r)
    half = np.where(fr < .5, 1.0, -1.0)
    slant = u * STRAW_STRANDS + half * (fr - .5) * 1.3 + np.floor(r) * .5
    strand = .5 + .5 * np.cos(slant * TAU)
    row = np.sin(np.pi * fr) ** .7
    fibre = .5 + .5 * np.cos((u * STRAW_STRANDS * 7 + half * fr * 6) * TAU)
    height = row * (.72 + .28 * strand) + .025 * fibre * row
    du = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * size / 2
    dv = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * size / 2
    k = .8 / np.percentile(np.hypot(du, dv), 96)
    nx, ny = -du * k, -dv * k
    length = np.sqrt(nx * nx + ny * ny + 1)
    one = np.ones_like(u)
    rgb = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    shade = (.80 + .20 * row) * (.95 + .05 * strand) * (.985 + .03 * np.sin(np.floor(r) * 2.7))
    maps = {
        'color': (np.stack([np.clip(c * shade, 0, 1) for c in rgb] + [one], -1), 'sRGB'),
        'normal': (np.stack((nx / length * .5 + .5, ny / length * .5 + .5, 1 / length * .5 + .5, one), -1), 'Non-Color'),
        'roughness': (np.stack([.5 + .24 * (1 - row) + .06 * (1 - strand)] * 3 + [one], -1), 'Non-Color'),
    }
    paths = {}
    for channel, (pixels, space) in maps.items():
        image = bpy.data.images.new(f'straw plait {channel}', width=size, height=size, alpha=False)
        image.colorspace_settings.name = space
        image.pixels.foreach_set(pixels.astype(np.float32).ravel())
        image.filepath_raw = str(directory / f'straw-{channel}.png')
        image.file_format = 'PNG'
        image.save()
        paths[channel] = image.filepath_raw
        bpy.data.images.remove(image)
    return paths


def surface_textures(materials, directory):
    """Write the straw maps into `directory` and wire them into the straw material."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = straw_maps(directory, MATERIALS['straw'][1])
    mat = materials['straw']
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    shader = next(node for node in nodes if node.type == 'BSDF_PRINCIPLED')

    def image(channel):
        node = nodes.new('ShaderNodeTexImage')
        node.image = bpy.data.images.load(paths[channel], check_existing=True)
        node.image.colorspace_settings.name = 'sRGB' if channel == 'color' else 'Non-Color'
        return node
    links.new(image('color').outputs['Color'], shader.inputs['Base Color'])
    normal = nodes.new('ShaderNodeNormalMap')
    normal.inputs['Strength'].default_value = .85
    links.new(image('normal').outputs['Color'], normal.inputs['Color'])
    links.new(normal.outputs['Normal'], shader.inputs['Normal'])
    links.new(image('roughness').outputs['Color'], shader.inputs['Roughness'])
