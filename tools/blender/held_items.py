"""Held items: blades for the right fist, shields for the left arm.

Every item is authored once, as plain geometry pieces, and placed on each
character by the build (`tools/build-items-3d.py`, `hold_items`).

Blade space (metres): origin on the grip axis at the middle of the fist, +Z
along the grip towards the blade (the thumb side), +X towards the fingers
(the edge a blade leads with), +Y the palm normal (the flats face +/-Y). The
handle is a cylinder of `fist_model.GRIP_RADIUS` on z in [-.05, .05].

Shield space: origin on the handle, +X to the front of the body along the
handle, -Y the outer face of the shield (away from the arm), +Z up the forearm
towards the elbow. `SHIELD_TO_GRIP` maps it onto the fist's grip frame.

Back space (`BACK`, the bow's quiver): the `back` anchor with world axes,
+X the wearer's left, +Y the back, +Z up; one variant per `BACK_FITS` seat.

Designs are re-drawn in the game's palette (satin steel, brushed gold,
chestnut leather, enamel) from the supplied references; the hero shield
board is the supplied model itself, its crest texture flattened to clean
colour fields (`SOURCED`).
"""
import math

import bmesh
from mathutils import Matrix, Vector

TAU = math.tau
GRIP = .0135  # fist_model.GRIP_RADIUS, repeated so the module stays standalone

# Blade space -> grip frame: a quarter turn about the grip so the flats face
# the front camera and the edge leads outwards (the fist holds the grip
# thumb up, in a forearm bent up at the elbow).
BLADE_TO_GRIP = Matrix.Rotation(-math.pi / 2, 4, 'Z')
# Arm pose (arm_pose.POSES) each right-hand item asks for; `ready` otherwise.
ARM_POSES = {'wooden-staff': 'staff', 'lore-lantern': 'staff', 'knight-spear': 'staff', 'hunting-bow': 'staff',
             'spell-grimoire': 'staff'}


# Roll about the grip, per item: blades are held in guard, edges up and down
# (the katana edge down, its back and curve towards the sky), flats to the
# side; the wand keeps its horns facing the camera.
BLADE_ROLL = {item: math.radians(90) for item in ('templar-dagger', 'medieval-sword', 'japanese-blade', 'epic-sword')}
# The axe's bit points forward, the way it would strike.
BLADE_ROLL['battle-axe'] = math.radians(90)


def arm_pose_of(item):
    return ARM_POSES.get(item, 'ready')


def blade_to_grip(item):
    return BLADE_TO_GRIP @ Matrix.Rotation(BLADE_ROLL.get(item, 0.0), 4, 'Z')

# Shield space -> blade/grip space: X_S -> +Z, Y_S -> +Y, Z_S -> -X.
SHIELD_TO_GRIP = Matrix(((0, 0, -1, 0), (0, 1, 0, 0), (1, 0, 0, 0), (0, 0, 0, 1)))


class Piece:
    def __init__(self, name, verts, faces, finish, smooth=True, bevel=0.0):
        self.name, self.verts, self.faces = name, [tuple(v) for v in verts], [tuple(f) for f in faces]
        self.finish, self.smooth, self.bevel = finish, smooth, bevel


# ---------------------------------------------------------------- generators

def lathe(profile, segments=28, axis='Z', centre=(0, 0, 0), squash=(1, 1), phase=0.0):
    """Surface of revolution of [(radius, height)], closed at zero radius."""
    verts, faces, rings = [], [], []
    cx, cy, cz = centre
    for r, h in profile:
        if r <= 1e-7:
            rings.append([len(verts)])
            verts.append((0.0, 0.0, h))
            continue
        ring = []
        for i in range(segments):
            a = phase + TAU * i / segments
            ring.append(len(verts))
            verts.append((r * math.cos(a) * squash[0], r * math.sin(a) * squash[1], h))
        rings.append(ring)
    for a, b in zip(rings[:-1], rings[1:]):
        if len(a) == 1 and len(b) == 1:
            continue
        if len(a) == 1:
            faces += [(a[0], b[i], b[(i + 1) % len(b)]) for i in range(len(b))]
        elif len(b) == 1:
            faces += [(a[(i + 1) % len(a)], a[i], b[0]) for i in range(len(a))]
        else:
            faces += [(a[i], a[(i + 1) % len(a)], b[(i + 1) % len(b)], b[i]) for i in range(len(a))]
    if len(rings[0]) > 1:
        faces.append(tuple(reversed(rings[0])))
    if len(rings[-1]) > 1:
        faces.append(tuple(rings[-1]))
    turn = {'Z': lambda x, y, z: (x, y, z), 'Y': lambda x, y, z: (x, z, -y), 'X': lambda x, y, z: (z, y, -x)}[axis]
    verts = [tuple(c + o for c, o in zip(turn(*v), centre)) for v in verts]
    return verts, faces


def loft(sections, cap=True):
    """Closed rings of equal size, joined in order (one ring may be a point)."""
    verts, rings = [], []
    for section in sections:
        rings.append(list(range(len(verts), len(verts) + len(section))))
        verts += [tuple(p) for p in section]
    faces = []
    for a, b in zip(rings[:-1], rings[1:]):
        if len(b) == 1:
            faces += [(a[i], a[(i + 1) % len(a)], b[0]) for i in range(len(a))]
        elif len(a) == 1:
            faces += [(a[0], b[(i + 1) % len(b)], b[i]) for i in range(len(b))]
        else:
            faces += [(a[i], a[(i + 1) % len(a)], b[(i + 1) % len(b)], b[i]) for i in range(len(a))]
    if cap and len(rings[0]) > 2:
        faces.append(tuple(reversed(rings[0])))
    if cap and len(rings[-1]) > 2:
        faces.append(tuple(rings[-1]))
    return verts, faces


def prism(outline, y0, y1, plane='XZ'):
    """Outline [(u, v)] extruded between y0 and y1 (plane XZ: u=x, v=z)."""
    n = len(outline)
    area = sum(outline[i][0] * outline[(i + 1) % n][1] - outline[(i + 1) % n][0] * outline[i][1] for i in range(n))
    if area < 0:
        outline = list(reversed(outline))
    if plane == 'XZ':
        place = lambda u, v, y: (u, y, v)
    else:  # XY: outline in x/y, extruded along z
        place = lambda u, v, y: (u, v, y)
    verts = [place(u, v, y) for y in (y0, y1) for u, v in outline]
    faces = [tuple(range(n)), tuple(reversed(range(n, 2 * n)))] if plane == 'XZ' else \
            [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    faces += [(i, (i + 1) % n, (i + 1) % n + n, i + n) if plane == 'XZ' else (i + n, (i + 1) % n + n, (i + 1) % n, i)
              for i in range(n)]
    return verts, faces


def tube(points, radius, sides=10, cap=True, squash=1.0, closed=False):
    """Swept circle along a polyline; `radius` is a number or one per point."""
    radii = radius if isinstance(radius, (list, tuple)) else [radius] * len(points)
    pts = [Vector(p) for p in points]
    sections = []
    prev_normal = None
    for i, p in enumerate(pts):
        if closed:
            t = (pts[(i + 1) % len(pts)] - pts[i - 1]).normalized()
        else:
            t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        if prev_normal is None:
            ref = Vector((0, 0, 1)) if abs(t.z) < .9 else Vector((1, 0, 0))
            prev_normal = (ref - t * ref.dot(t)).normalized()
        n = (prev_normal - t * prev_normal.dot(t)).normalized()
        prev_normal = n
        b = t.cross(n)
        sections.append([tuple(p + radii[i] * (n * math.cos(TAU * k / sides) + b * squash * math.sin(TAU * k / sides)))
                         for k in range(sides)])
    if closed:
        verts, faces = loft(sections + [sections[0]], cap=False)
        count = len(sections) * sides
        verts = verts[:count]
        faces = [tuple(i % count for i in f) for f in faces]
        return verts, faces
    return loft(sections, cap=cap)


def helix(radius, z0, z1, turns, wire, phase=0.0, samples_per_turn=24, squash=(1, 1)):
    n = max(8, int(turns * samples_per_turn))
    pts = [(radius * squash[0] * math.cos(phase + TAU * turns * i / n),
            radius * squash[1] * math.sin(phase + TAU * turns * i / n),
            z0 + (z1 - z0) * i / n) for i in range(n + 1)]
    return tube(pts, wire, sides=8, squash=.75)


def ellipsoid(centre, radii, segments=16, rings=10):
    verts, faces = [], []
    cx, cy, cz = centre
    verts.append((cx, cy, cz - radii[2]))
    for j in range(1, rings):
        t = math.pi * j / rings
        for i in range(segments):
            a = TAU * i / segments
            verts.append((cx + radii[0] * math.sin(t) * math.cos(a), cy + radii[1] * math.sin(t) * math.sin(a),
                          cz - radii[2] * math.cos(t)))
    verts.append((cx, cy, cz + radii[2]))
    top = len(verts) - 1
    faces += [(0, 1 + (i + 1) % segments, 1 + i) for i in range(segments)]
    for j in range(rings - 2):
        a0, b0 = 1 + j * segments, 1 + (j + 1) * segments
        faces += [(a0 + i, a0 + (i + 1) % segments, b0 + (i + 1) % segments, b0 + i) for i in range(segments)]
    last = 1 + (rings - 2) * segments
    faces += [(last + i, last + (i + 1) % segments, top) for i in range(segments)]
    return verts, faces


def blade(stations, section, curve=None):
    """Blade from stations [(z, half width, half thickness)], tip at the last.

    section(w, t) -> [(x, y)] ring; curve(z) -> x offset (curved blades).
    """
    rings = []
    for z, w, t in stations:
        dx = curve(z) if curve else 0.0
        if w <= 1e-6:
            rings.append([(dx, 0.0, z)])
        else:
            rings.append([(x + dx, y, z) for x, y in section(w, t)])
    return loft(rings)


def diamond(w, t):
    return [(w, 0), (0, t), (-w, 0), (0, -t)]


def hollow_ground(w, t):
    """Flat-faced blade with bevelled edges: reads crisp at small sizes."""
    return [(w, 0), (w * .45, t), (-w * .45, t), (-w, 0), (-w * .45, -t), (w * .45, -t)]


def katana_section(w, t):
    """Single edge at +x, ridge line (shinogi) and a rounded back at -x."""
    return [(w, 0), (-w * .25, t), (-w * .85, t * .7), (-w, 0), (-w * .85, -t * .7), (-w * .25, -t)]


def moved(piece_data, offset=(0, 0, 0), matrix=None):
    verts, faces = piece_data
    if matrix is not None:
        verts = [tuple(matrix @ Vector(v)) for v in verts]
    verts = [tuple(c + o for c, o in zip(v, offset)) for v in verts]
    return verts, faces


def mirrored_x(piece_data):
    verts, faces = piece_data
    return [(-x, y, z) for x, y, z in verts], [tuple(reversed(f)) for f in faces]


def circle(radius, n=48, start=0.0, arc=TAU, centre=(0, 0)):
    return [(centre[0] + radius * math.cos(start + arc * i / n), centre[1] + radius * math.sin(start + arc * i / n))
            for i in range(n + (0 if arc >= TAU - 1e-9 else 1))]


def cross_pattee(size):
    """Outline of a cross pattee (flared arms), centred at the origin."""
    a, n = size, size * .28   # arm reach, narrow waist half width
    f = size * .62            # flared tip half width
    return [(n, n), (f, a), (-f, a), (-n, n), (-a, f), (-a, -f), (-n, -n), (-f, -a), (f, -a), (n, -n), (a, -f), (a, f)]


# ---------------------------------------------------------------- blades

def _grip(name, finish, z0=-.052, z1=.052, radius=GRIP - .0004, squash=(1, .88), bulge=.0006):
    profile = [(0, z0 - .0015)]
    for i in range(9):
        t = i / 8
        profile.append((radius + bulge * math.sin(math.pi * t), z0 + (z1 - z0) * t))
    profile.append((0, z1 + .0015))
    return Piece(name, *lathe(profile, 24, squash=squash), finish)


def templar_dagger():
    """Short broad blade, black tapered grip, wheel pommel with a red cross."""
    pieces = [_grip('tapered black leather grip', 'dark_leather', radius=GRIP - .0010, bulge=.0012),
              Piece('grip ferrule', *lathe([(0, .049), (.0146, .049), (.0152, .053), (.0146, .057), (0, .057)], 24, squash=(1, .9)), 'steel'),
              Piece('pommel ferrule', *lathe([(0, -.058), (.0130, -.058), (.0138, -.054), (.0132, -.050), (0, -.050)], 24, squash=(1, .9)), 'steel')]
    guard = [(-.060, .053), (-.052, .057), (0, .0585), (.052, .057), (.060, .053), (.064, .061), (.060, .068),
             (.050, .065), (0, .0655), (-.050, .065), (-.060, .068), (-.064, .061)]
    pieces.append(Piece('straight steel crossguard', *prism(guard, -.0065, .0065), 'steel', False, .0018))
    stations = [(.0655, .0215, .0048), (.080, .0225, .0046), (.120, .0222, .0042), (.180, .0200, .0036),
                (.240, .0165, .0030), (.290, .0110, .0024), (.320, .0050, .0016), (.334, 0, 0)]
    pieces.append(Piece('broad double-edged blade', *blade(stations, diamond), 'steel', False))
    pieces.append(Piece('blade ridge line', *blade([(z, w * .12, t + .0002) for z, w, t in stations[:-2]] + [(.318, 0, 0)], diamond), 'bright_steel', False))
    # Wheel pommel, faces towards +/-Y: steel rim, ivory enamel, red cross.
    wheel = [(.0275 * math.cos(TAU * i / 8 + TAU / 16), -.0815 + .0275 * math.sin(TAU * i / 8 + TAU / 16)) for i in range(8)]
    pieces.append(Piece('octagonal wheel pommel', *prism(wheel, -.0085, .0085), 'steel', False, .0022))
    pieces.append(Piece('pommel neck', *lathe([(0, -.060), (.0085, -.060), (.0070, -.056), (0, -.052)], 16), 'steel'))
    inner = [(x * .78, (z + .0815) * .78 - .0815) for x, z in wheel]
    for side in (-1, 1):
        pieces.append(Piece('ivory pommel enamel', *prism(inner, side * .0086, side * .0094), 'ivory', False))
        cross = [(x, z - .0815) for x, z in cross_pattee(.0145)]
        pieces.append(Piece('red cross pattee', *prism(cross, side * .0093, side * .0102), 'red', False))
    return pieces


def medieval_sword():
    """Arming sword: curved quillons, corded leather grip, wheel pommel."""
    pieces = [_grip('leather grip', 'leather')]
    for phase in (0.0, math.pi):
        pieces.append(Piece('spiral leather cord', *helix(GRIP + .0002, -.046, .046, 3.5, .0021, phase, squash=(1, .88)), 'wood'))
    for z in (.054, -.054):
        pieces.append(Piece('steel collar', *lathe([(0, z - .004), (.0150, z - .004), (.0165, z), (.0150, z + .004), (0, z + .004)], 24, squash=(1, .9)), 'steel'))
    # Quillons curving towards the blade, flared tips, a langet over the blade.
    top, bottom = [], []
    for i in range(21):
        x = -.104 + .208 * i / 20
        u = abs(x) / .104
        centre = .066 + .026 * u ** 2.2
        half = .0072 - .0022 * u + (.0030 if u > .9 else 0)
        top.append((x, centre + half)); bottom.append((x, centre - half))
    outline = bottom + list(reversed(top))
    pieces.append(Piece('curved crossguard', *prism(outline, -.0070, .0070), 'steel', False, .0020))
    langet = [(-.016, .060), (.016, .060), (.018, .074), (0, .088), (-.018, .074)]
    pieces.append(Piece('guard langet', *prism(langet, -.0090, .0090), 'steel', False, .0018))
    stations = [(.072, .0245, .0050), (.120, .0240, .0046), (.300, .0215, .0040), (.500, .0185, .0033),
                (.640, .0150, .0027), (.720, .0090, .0020), (.760, .0030, .0012), (.772, 0, 0)]
    pieces.append(Piece('long double-edged blade', *blade(stations, hollow_ground), 'steel', False))
    fuller = [(.082, .0050, .0051), (.300, .0045, .0041), (.520, .0030, .0034), (.560, 0, 0)]
    pieces.append(Piece('fuller groove', *blade(fuller, lambda w, t: [(w, 0), (w, t), (-w, t), (-w, 0), (-w, -t), (w, -t)]), 'dark_steel', False))
    pieces.append(Piece('pommel neck', *lathe([(0, -.058), (.0100, -.058), (.0082, -.066), (.0075, -.074), (.0095, -.080), (0, -.082)], 20), 'steel'))
    pieces.append(Piece('wheel pommel', *lathe([(0, -.012), (.018, -.012), (.0265, -.008), (.0285, 0), (.0265, .008), (.018, .012), (0, .012)], 28, axis='Y', centre=(0, 0, -.103)), 'steel'))
    for side in (-1, 1):
        pieces.append(Piece('gold pommel boss', *ellipsoid((0, side * .0115, -.103), (.0115, .0045, .0115), 16, 8), 'gold'))
    return pieces


def ribbon_helix(radius, z0, z1, turns, width, thick, phase=0.0, squash=(1, 1), samples_per_turn=36):
    """Flat ribbon wound round the Z axis (a tsuka-ito cord), capped."""
    n = max(8, int(abs(turns) * samples_per_turn))
    rings = []
    for i in range(n + 1):
        u = i / n
        a = phase + TAU * turns * u
        z = z0 + (z1 - z0) * u
        c, s_ = math.cos(a), math.sin(a)
        ring = []
        for dr, dz in ((0, -width / 2), (thick, -width / 2 * .8), (thick, width / 2 * .8), (0, width / 2)):
            r = radius + dr
            ring.append((r * c * squash[0], r * s_ * squash[1], z + dz))
        rings.append(ring)
    return loft(rings)


def japanese_blade():
    """Katana: deep sori, kissaki tip, wavy hamon, bo-hi groove, gold habaki,
    round iron tsuba with a gold rim, diamond-wrapped tsuka over ivory
    same-gawa, gold menuki, fuchi and kashira."""
    squash = (1, .80)
    z_kashira, z_fuchi, z_tsuba = -.205, .040, .050
    # Tsuka: ivory ray-skin core, the silk cord crossing over it in diamonds.
    pieces = [Piece('same-gawa core', *lathe([(0, z_kashira), (.0136, z_kashira), (.0142, -.080), (.0140, z_fuchi), (0, z_fuchi)], 28, squash=squash), 'ivory')]
    length = z_fuchi - .004 - (z_kashira + .010)
    turns = length / .042  # one diamond every 2.1 cm
    for k, (direction, lift) in enumerate(((1, 0.0), (-1, .0007))):
        for phase in (0.0, math.pi):
            pieces.append(Piece('silk tsuka-ito', *ribbon_helix(.0138 + lift, z_kashira + .010, z_fuchi - .004, direction * turns,
                                                                  .0105, .0017, phase + (math.pi / 2 if k else 0), squash), 'burgundy', False))
    for side in (-1, 1):
        pieces.append(Piece('gold menuki', *ellipsoid((.002, side * .0138 * squash[1] + side * .0012, -.090), (.0085, .0030, .0145), 16, 8), 'gold'))
    pieces.append(Piece('gold kashira', *lathe([(0, z_kashira - .012), (.0090, z_kashira - .012), (.0138, z_kashira - .008),
                                                 (.0152, z_kashira - .002), (.0150, z_kashira + .004), (0, z_kashira + .004)], 28, squash=squash), 'gold'))
    pieces.append(Piece('gold fuchi', *lathe([(0, z_fuchi - .006), (.0150, z_fuchi - .006), (.0156, z_fuchi), (.0154, z_tsuba - .002), (0, z_tsuba - .002)], 28, squash=squash), 'gold'))
    # Seppa washers, round iron tsuba, gold rim.
    for z0, z1 in ((z_tsuba - .002, z_tsuba), (z_tsuba + .006, z_tsuba + .008)):
        pieces.append(Piece('gold seppa', *lathe([(0, z0), (.0175, z0), (.0175, z1), (0, z1)], 28, squash=(1, .82)), 'gold'))
    pieces.append(Piece('round iron tsuba', *lathe([(0, z_tsuba), (.0365, z_tsuba), (.0372, z_tsuba + .003), (.0365, z_tsuba + .006), (0, z_tsuba + .006)], 48, squash=(1, .92)), 'iron'))
    pieces.append(Piece('tsuba gold rim', *lathe([(.0345, z_tsuba - .0006), (.0382, z_tsuba - .0006), (.0386, z_tsuba + .003),
                                                   (.0382, z_tsuba + .0066), (.0345, z_tsuba + .0066)], 48, squash=(1, .92)), 'gold'))
    z0, z_tip = z_tsuba + .008, .805
    span = z_tip - z0
    sori = lambda z: -.046 * max(0.0, (z - z0) / span) ** 1.45
    z_yokote = z_tip - .068

    def half_width(z):
        return .0150 - .0032 * (z - z0) / span

    def thickness(z):
        return .0037 - .0013 * (z - z0) / span

    def station(z):
        """(centre offset, half width) with a straight back and the edge
        sweeping up to it through the kissaki."""
        w = half_width(z)
        if z <= z_yokote:
            return sori(z), w
        w_y = half_width(z_yokote)
        u = min(1.0, (z - z_yokote) / (z_tip - z_yokote))
        back = sori(z) - w_y
        edge = back + 2 * w_y * math.sqrt(max(0.0, 1 - u * u))
        return (edge + back) / 2, (edge - back) / 2
    zs = [z0 + span * i / 40 for i in range(41) if z0 + span * i / 40 < z_yokote] + \
         [z_yokote + (z_tip - z_yokote) * i / 12 for i in range(12)]
    rings = []
    for z in zs:
        dx, w = station(z)
        rings.append([(x + dx, y, z) for x, y in katana_section(w, thickness(z))])
    rings.append([(sori(z_tip) - half_width(z_yokote), 0.0, z_tip)])
    pieces.append(Piece('curved katana blade', *loft(rings), 'steel', False))
    # Habaki: the gold collar gripping the blade root.
    habaki = []
    for z in (z0, z0 + .024):
        dx, w = station(z)
        habaki.append([(x + dx, y, z) for x, y in katana_section(w + .0016, thickness(z) + .0017)])
    pieces.append(Piece('gold habaki', *loft(habaki), 'gold', False, .0006))
    # Hamon: a frosty temper line along the edge, gently waving.
    hamon = []
    for z in [z for z in zs if z > z0 + .026]:
        dx, w = station(z)
        t = thickness(z)
        hw = min(w * .95, .0040 + .0011 * math.sin((z - z0) * 95) + .0006 * math.sin((z - z0) * 233))
        f = hw / (1.25 * w)
        hamon.append([(dx + w + .00012, 0.0, z), (dx + w - hw, f * t + .00016, z), (dx + w - hw, -(f * t + .00016), z)])
    dx, w = station(zs[-1])
    hamon.append([(sori(z_tip) - half_width(z_yokote) + .0004, 0.0, z_tip - .001)])
    pieces.append(Piece('wavy hamon', *loft(hamon), 'bright_steel', False))
    # Bo-hi: the groove down each flat, stopping short of the tip.
    for side in (-1, 1):
        groove = []
        for z in [z for z in zs if z0 + .030 < z < z_yokote - .10]:
            dx, w = station(z)
            t = thickness(z)
            ring = []
            for x_rel in (-.36, -.70):
                s_ = (-.25 - x_rel) / .60
                ring.append((dx + x_rel * w, side * (t - .3 * t * s_ + .00012), z))
            ring += [(ring[1][0], ring[1][1] - side * .0004, z), (ring[0][0], ring[0][1] - side * .0004, z)]
            groove.append(ring if side > 0 else list(reversed(ring)))
        pieces.append(Piece('bo-hi groove', *loft(groove), 'dark_steel', False))
    return pieces


def epic_sword():
    """The luminous hero blade: crescent guard, crystal core, spear pommel."""
    pieces = [_grip('burgundy leather grip', 'burgundy')]
    for z in (-.034, -.012, .012, .034):
        pieces.append(Piece('gold grip ring', *lathe([(0, z - .0022), (.0142, z - .0022), (.0150, z), (.0142, z + .0022), (0, z + .0022)], 24, squash=(1, .9)), 'gold'))
    pieces.append(Piece('gold collar', *lathe([(0, .050), (.0160, .050), (.0180, .058), (.0150, .066), (0, .066)], 24, squash=(1, .9)), 'gold'))
    pieces.append(Piece('spear pommel', *lathe([(0, -.050), (.0160, -.050), (.0180, -.058), (.0165, -.066), (.0200, -.078),
                                                (.0150, -.100), (.0060, -.118), (0, -.124)], 8, squash=(1, .78), phase=TAU / 16), 'gold', False, .0012))
    for side in (-1, 1):
        pieces.append(Piece('pommel crystal', *ellipsoid((0, side * .0120, -.083), (.0075, .0035, .0120), 16, 8), 'gem'))
    # Crescent moon around the blade root, horns towards the tip.
    c, outer, inner, shift = .128, .060, .049, .015
    outline = circle(outer, 48, math.radians(90 + 24), math.radians(312), (0, c))
    inner_arc = circle(inner, 48, math.radians(90 + 30), math.radians(300), (0, c + shift))
    horns = outline + list(reversed(inner_arc))
    pieces.append(Piece('crescent guard', *prism(horns, -.0075, .0075), 'gold', False, .0020))
    arms = [(x, z + .030) for x, z in [(-.118, .098), (-.100, .091), (-.024, .088), (0, .080), (.024, .088), (.100, .091), (.118, .098),
            (.100, .105), (.024, .108), (0, .116), (-.024, .108), (-.100, .105)]]
    pieces.append(Piece('cross arms', *prism(arms, -.0060, .0060), 'gold', False, .0018))
    for sign in (-1, 1):
        tip = [(sign * .112, .128), (sign * .130, .117), (sign * .150, .128), (sign * .130, .139)]
        pieces.append(Piece('arm crystal tip', *prism(tip, -.0045, .0045), 'gem', False, .0010))
    star = []
    for i in range(8):
        r = .021 if i % 2 == 0 else .0075
        a = math.pi / 2 + TAU * i / 8
        star.append((r * math.cos(a), c + r * math.sin(a)))
    for side in (-1, 1):
        pieces.append(Piece('guard star crystal', *prism(star, side * .0060, side * .0100), 'gem', False, .0008))
    stations = [(.066, .0200, .0056), (.100, .0300, .0056), (.118, .0380, .0054), (.140, .0270, .0050), (.175, .0300, .0048),
                (.400, .0275, .0042), (.650, .0235, .0035), (.800, .0170, .0028), (.860, .0080, .0018),
                (.884, 0, 0)]
    pieces.append(Piece('flared heroic blade', *blade(stations, hollow_ground), 'bright_steel', False))
    core = [(.130, .0060, .0058), (.200, .0078, .0045), (.600, .0060, .0038), (.720, .0030, .0032), (.745, 0, 0)]
    pieces.append(Piece('crystal core inlay', *blade(core, lambda w, t: [(w, 0), (w * .5, t), (-w * .5, t), (-w, 0), (-w * .5, -t), (w * .5, -t)]), 'gem_glow', False))
    return pieces


def wooden_staff():
    """Mage staff after the supplied wooden staff, slimmer and refined:
    a tapered, gently knotted shaft resting on the ground, a bronze foot,
    a knotted leather cord, and two branches curling round a glowing stone
    with a sprig of leaves."""
    foot, top = -1.080, .455
    wobble = lambda z: (.0035 * math.sin(z * 3.3 + .4), .0025 * math.sin(z * 2.1 + 1.3))

    def radius(z):
        r = .0105 + .0024 * (1 - abs(z - .02) / 1.1) ** 2
        if -.058 < z < .058:
            r = GRIP - .0004
        for zk, h in ((-.62, .0020), (-.31, .0016), (.22, .0017)):
            r += h * math.exp(-((z - zk) / .018) ** 2)
        return r
    zs = [foot + (top - foot) * i / 90 for i in range(91)]
    path = [(wobble(z)[0] * (0 if -.07 < z < .07 else 1), wobble(z)[1] * (0 if -.07 < z < .07 else 1), z) for z in zs]
    pieces = [Piece('tapered oak shaft', *tube(path, [radius(z) for z in zs], 14), 'wood')]
    pieces.append(Piece('bronze foot', *lathe([(0, foot - .004), (.0085, foot - .004), (.0112, foot + .006), (.0118, foot + .040),
                                               (.0126, foot + .046), (0, foot + .046)], 18), 'bronze'))
    # Leather cord: two spirals above the fist, knotted, two tails.
    for z0, z1, turns in ((.075, .215, 2.5), (.300, .400, 1.75)):
        pieces.append(Piece('leather cord', *helix(.0120, z0, z1, turns, .0017, 0.0, samples_per_turn=28), 'leather'))
    pieces.append(Piece('cord knot', *ellipsoid((.0120, -.001, .214), (.0045, .0040, .0050), 12, 6), 'leather'))
    for dx in (-.004, .005):
        tail = [(.0140, 0, .212), (.0175 + dx * .3, -.002, .195), (.0185 + dx, -.001, .170)]
        pieces.append(Piece('cord tail', *tube(tail, [.0016, .0014, .0010], 6), 'leather'))
    # Head: two branches leave the shaft, curl round the stone and meet
    # above it; a slim twig carries the leaves.
    orb = (0.0, 0.0, .503)
    for sign in (-1, 1):
        pts, radii = [], []
        for i in range(25):
            t = i / 24
            x = sign * (.0055 + .0325 * math.sin(math.pi * t) ** .7) * (1 - .85 * t ** 6)
            z = .440 + .118 * t
            pts.append((x, .004 * sign * math.sin(TAU * t), z))
            radii.append(.0098 - .0060 * t)
        pieces.append(Piece('curling branch', *tube(pts, radii, 12), 'wood'))
    pieces.append(Piece('bound fork', *helix(.0115, .425, .452, 2.0, .0015, 1.0, samples_per_turn=28), 'leather'))
    pieces.append(Piece('bound tips', *ellipsoid((0, 0, .556), (.0068, .0060, .0075), 12, 6), 'leather'))
    pieces.append(Piece('glowing stone', *ellipsoid(orb, (.0215, .0195, .0265), 20, 12), 'gem_glow'))
    pieces.append(Piece('stone setting', *ellipsoid((0, 0, .474), (.0110, .0100, .0055), 14, 6), 'bronze'))
    twig = [(-.033, .003, .472), (-.052, .007, .495), (-.064, .010, .512)]
    pieces.append(Piece('leaf twig', *tube(twig, [.0026, .0018, .0010], 6), 'wood'))
    for (x, z, a, size) in ((-.064, .512, 35, 1.0), (-.054, .497, -25, .8), (-.066, .494, 70, .7)):
        c, s_ = math.cos(math.radians(a)), math.sin(math.radians(a))
        leaf = []
        for i in range(11):
            u = i / 10
            w = .0075 * size * math.sin(math.pi * u) ** .8
            leaf.append((u * .034 * size, w))
        outline = leaf + [(u, -w) for u, w in reversed(leaf[1:-1])]
        pts = [(x - (u * c - v * s_), .010, z + (u * s_ + v * c)) for u, v in outline]
        verts, faces = prism([(p[0], p[2]) for p in pts], .0085, .0115)
        pieces.append(Piece('leaf', verts, faces, 'leaf', False, .0006))
    return pieces


def _band(centre, half_widths, y0, y1):
    """Flat curved band in the XZ plane: a centre line [(x, z)] widened by
    half_widths (one per point), extruded between y0 and y1."""
    left, right = [], []
    for i, (x, z) in enumerate(centre):
        a = centre[max(i - 1, 0)]; b = centre[min(i + 1, len(centre) - 1)]
        tx, tz = b[0] - a[0], b[1] - a[1]
        n = math.hypot(tx, tz) or 1.0
        nx, nz = -tz / n, tx / n
        h = half_widths[i]
        left.append((x + nx * h, z + nz * h)); right.append((x - nx * h, z - nz * h))
    return prism(left + list(reversed(right)), y0, y1)


def metal_wand():
    """Short silver wand after the supplied metal wand, slimmer and refined:
    verdigris shaft, flared pommel, swept collar fins, and two flame horns
    cradling an emerald."""
    pieces = [_grip('verdigris grip', 'verdigris', -.050, .050, radius=GRIP - .0006, bulge=.0004)]
    shaft = [(0, 0, .048), (.0008, 0, .080), (.0016, 0, .115), (.0008, 0, .150), (0, 0, .182)]
    pieces.append(Piece('tapering shaft', *tube(shaft, [.0112, .0096, .0082, .0072, .0068], 16), 'verdigris'))
    for z in (-.050, .050):
        pieces.append(Piece('silver ring', *lathe([(0, z - .003), (.0142, z - .003), (.0150, z), (.0142, z + .003), (0, z + .003)], 24), 'bright_steel'))
    pieces.append(Piece('flared pommel', *lathe([(0, -.082), (.0165, -.082), (.0178, -.078), (.0120, -.066), (.0110, -.054), (0, -.054)], 24), 'bright_steel', False, .0008))
    # Swept collar fins, the right one longer.
    for sign, reach, lift in ((-1, .026, .052), (1, .031, .064)):
        centre = [(sign * (.004 + reach * t ** 1.4), .138 + lift * t) for t in [i / 10 for i in range(11)]]
        pieces.append(Piece('swept collar fin', *_band(centre, [.0050 * (1 - t) ** .8 + .0003 for t in [i / 10 for i in range(11)]], -.0022, .0022), 'bright_steel', False, .0006))
    pieces.append(Piece('collar', *lathe([(0, .132), (.0088, .132), (.0098, .140), (.0080, .148), (0, .148)], 20), 'bright_steel'))
    pieces.append(Piece('emerald bead', *ellipsoid((0, -.0072, .170), (.0040, .0030, .0040), 12, 6), 'emerald'))
    # Flame horns round the emerald, rising from a small cup.
    pieces.append(Piece('horn cup', *lathe([(0, .180), (.0075, .180), (.0120, .188), (.0105, .194), (0, .192)], 20), 'bright_steel'))
    gem_z = .208
    for sign, height, width in ((-1, .112, .030), (1, .082, .026)):
        centre = []
        for i in range(17):
            t = i / 16
            x = sign * (.006 + width * math.sin(math.pi * t) ** .8 * (1 - .25 * t) - .012 * t ** 3)
            z = .186 + height * t
            centre.append((x, z))
        widths = [.0048 * (1 - t) ** .75 + .0004 for t in [i / 16 for i in range(17)]]
        pieces.append(Piece('flame horn', *_band(centre, widths, -.0030, .0030), 'bright_steel', False, .0008))
    pieces.append(Piece('emerald', *ellipsoid((0, 0, gem_z), (.0105, .0095, .0140), 18, 10), 'emerald'))
    return pieces


def _cubic(p0, p1, p2, p3, steps):
    """Sample a 3D cubic Bezier curve into `steps + 1` points."""
    out = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        out.append(tuple(u ** 3 * p0[k] + 3 * u * u * t * p1[k] + 3 * u * t * t * p2[k] + t ** 3 * p3[k] for k in range(3)))
    return out


def lore_lantern():
    """Adventurer's brass-and-iron lantern carried on a short forged swan-neck
    crook: leather grip in the right fist, scroll-braced iron carrier arm,
    interlocking suspension rings, and a plumb hexagonal medieval lantern with
    a stepped pitched roof, pierced chimney, leaded gothic glass and warm
    glowing amber panes."""
    pieces = [_grip('oiled leather grip', 'leather', z0=-.052, z1=.052, radius=GRIP - .0004, bulge=.0006)]
    for phase in (0.0, math.pi):
        pieces.append(Piece('grip leather cord', *helix(GRIP + .0001, -.045, .045, 3.0, .0016, phase, samples_per_turn=14, squash=(1, .88)), 'dark_leather'))
    # Turned brass pommel and upper ferrule gripping the wrought-iron stem.
    pieces.append(Piece('brass pommel', *lathe([
        (0, -.088), (.0060, -.086), (.0088, -.080), (.0068, -.074),
        (.0165, -.068), (.0176, -.061), (.0150, -.053), (.0144, -.050), (0, -.050)
    ], 18, squash=(1, .92)), 'gold'))
    pieces.append(Piece('brass grip collar', *lathe([
        (0, .049), (.0148, .049), (.0166, .054), (.0150, .062),
        (.0115, .070), (.0096, .074), (0, .074)
    ], 18, squash=(1, .92)), 'gold'))

    # C1-continuous forged iron swan-neck crook arching up and forward clear of the fist.
    seg1 = _cubic((0.0, 0.0, .070), (0.0, -.006, .135), (.004, .002, .202), (.008, .046, .236), 12)
    seg2 = _cubic((.008, .046, .236), (.012, .090, .270), (.014, .142, .258), (.014, .162, .225), 14)
    seg3 = _cubic((.014, .162, .225), (.014, .172, .209), (.014, .192, .218), (.014, .183, .239), 10)
    crook_pts = seg1 + seg2[1:] + seg3[1:]
    n_crook = len(crook_pts)
    crook_radii = [.0074 - .0042 * (i / (n_crook - 1)) ** 1.15 for i in range(n_crook)]
    pieces.append(Piece('forged swan-neck crook', *tube(crook_pts, crook_radii, 10), 'dark_iron'))
    pieces.append(Piece('crook scroll tip', *ellipsoid(crook_pts[-1], (.0052, .0052, .0052), 10, 6), 'gold'))

    # Brass collar clamp on the stem and one graceful wrought scroll inside the arch.
    clamp_pt = seg1[6]
    pieces.append(Piece('stem brass clamp', *lathe([
        (0, -.006), (.0098, -.006), (.0106, 0), (.0098, .006), (0, .006)
    ], 16, centre=clamp_pt), 'gold'))
    # Continuous inward-curling C-scroll tucked cleanly under the crook arch.
    scroll_a = _cubic(
        (clamp_pt[0] + .001, clamp_pt[1] + .004, clamp_pt[2]),
        (.005, .046, .148), (.009, .064, .198), (.010, .066, .243), 12
    )
    scroll_b = _cubic(
        (.006, .048, .176), (.007, .066, .188), (.007, .052, .210), (.006, .038, .198), 10
    )
    pieces.append(Piece('brass scroll brace', *tube(scroll_a, [.0030 - .0006 * (i / 12) for i in range(13)], 6), 'gold'))
    pieces.append(Piece('brass scroll curl', *tube(scroll_b, [.0024 - .0009 * (i / 10) for i in range(11)], 6), 'gold'))

    # Locate the exact lowest valley of the hook where gravity seats the ring.
    valley_start = len(seg1) + len(seg2) - 4
    valley_idx = min(range(valley_start, len(crook_pts) - 4), key=lambda i: crook_pts[i][2])
    saddle = Vector(crook_pts[valley_idx])
    r_bar = crook_radii[valley_idx]

    # Exact world UP in staff-pose blade space (identical for boy and girl) so
    # the hanging lantern hangs 100% plumb with gravity in hand and in previews.
    up_v = Vector((-.093, -.076, .993)).normalized()
    fwd_raw = Vector((0.0, 1.0, 0.0))
    fwd_v = (fwd_raw - up_v * fwd_raw.dot(up_v)).normalized()
    right_v = fwd_v.cross(up_v).normalized()
    plumb = Matrix((right_v, fwd_v, up_v)).transposed().to_4x4()

    # Link 1 (XZ plane, around the YZ-plane crook bar) -> Link 2 (YZ plane, lantern bail).
    r1, w1 = .0122, .0024
    link1_center = saddle + up_v * (r_bar - (r1 - w1))
    link1_pts = [(r1 * math.cos(TAU * i / 20), 0.0, r1 * math.sin(TAU * i / 20)) for i in range(20)]
    pieces.append(Piece('suspension link ring', *moved(tube(link1_pts, w1, 6, closed=True), tuple(link1_center), plumb), 'gold'))

    r2, w2 = .0115, .0024
    # Lantern bail ring hangs interlocked inside Link 1's bottom opening.
    bail_center = link1_center - up_v * ((r1 - w1) + (r2 - w2))

    def hang(data):
        return moved(data, tuple(bail_center), plumb)

    # Top bail ring (local YZ plane) and cast brass finial lug.
    bail_pts = [(0.0, r2 * math.cos(TAU * i / 20), r2 * math.sin(TAU * i / 20)) for i in range(20)]
    pieces.append(Piece('lantern bail ring', *hang(tube(bail_pts, w2, 6, closed=True)), 'gold'))
    pieces.append(Piece('lantern finial lug', *hang(lathe([
        (0, -.010), (.0065, -.011), (.0075, -.016), (.0050, -.020),
        (.0115, -.024), (.0125, -.028), (.0085, -.031), (0, -.031)
    ], 14)), 'gold'))

    # Ventilated hexagonal chimney cap and pierced drum with 6 brass ribs.
    pieces.append(Piece('lantern vent hood', *hang(lathe([
        (0, -.029), (.014, -.031), (.027, -.037), (.031, -.041),
        (.029, -.043), (.019, -.043), (0, -.041)
    ], 6)), 'dark_iron', False))
    vent_rim = [(.0315 * math.cos(TAU * i / 6), .0315 * math.sin(TAU * i / 6), -.041) for i in range(6)]
    pieces.append(Piece('lantern vent rim', *hang(tube(vent_rim, .0022, 6, closed=True)), 'gold', False))
    pieces.append(Piece('lantern chimney core', *hang(lathe([
        (0, -.041), (.0175, -.041), (.0175, -.058), (0, -.058)
    ], 12)), 'dark_iron'))
    for k in range(6):
        a = TAU * k / 6
        c_, s_ = math.cos(a), math.sin(a)
        rib = [(.0205 * c_, .0205 * s_, -.041), (.0220 * c_, .0220 * s_, -.050), (.0235 * c_, .0235 * s_, -.058)]
        pieces.append(Piece('chimney vent rib', *hang(tube(rib, .0022, 5)), 'gold'))
    pieces.append(Piece('chimney collar ring', *hang(lathe([
        (0, -.055), (.0255, -.055), (.0265, -.0575), (.0250, -.060), (0, -.060)
    ], 6)), 'gold', False))

    # Swept hexagonal pitched roof, 6 brass ridge ribs, corner finials & cornice.
    pieces.append(Piece('hexagonal pitched roof', *hang(lathe([
        (0, -.057), (.024, -.058), (.035, -.067), (.051, -.079),
        (.071, -.090), (.072, -.094), (.057, -.097), (0, -.096)
    ], 6)), 'dark_iron', False))
    for k in range(6):
        a = TAU * k / 6
        c_, s_ = math.cos(a), math.sin(a)
        ridge = [(.025 * c_, .025 * s_, -.057), (.0365 * c_, .0365 * s_, -.067),
                 (.0525 * c_, .0525 * s_, -.079), (.0730 * c_, .0730 * s_, -.091)]
        pieces.append(Piece('roof corner ridge', *hang(tube(ridge, [.0022, .0024, .0026, .0028], 5)), 'gold'))
        pieces.append(Piece('roof corner finial', *hang(ellipsoid((.0745 * c_, .0745 * s_, -.0905), (.0042, .0042, .0048), 8, 5)), 'gold'))
    cornice = [(.0725 * math.cos(TAU * i / 6), .0725 * math.sin(TAU * i / 6), -.0935) for i in range(6)]
    pieces.append(Piece('brass eave cornice', *hang(tube(cornice, .0030, 6, closed=True)), 'gold', False))

    # Upper and lower brass gallery collars framing the glass chamber.
    pieces.append(Piece('upper gallery collar', *hang(lathe([
        (0, -.094), (.0585, -.094), (.0585, -.103), (.0535, -.105), (0, -.105)
    ], 6)), 'gold', False))
    pieces.append(Piece('lower gallery collar', *hang(lathe([
        (0, -.197), (.0455, -.197), (.0495, -.200), (.0495, -.207), (0, -.207)
    ], 6)), 'gold', False))

    # Tapered hexagonal glowing amber glass chamber (flat facets facing front).
    z_top, z_bot = -.103, -.199
    r_top, r_bot = .0510, .0430
    pieces.append(Piece('amber glowing glass', *hang(lathe([
        (0, z_top), (r_top, z_top), (r_bot, z_bot), (0, z_bot)
    ], 6)), 'amber', False))

    # Leaded medieval stained-glass panes: central golden-lit diamond framed by
    # delicate dark-iron cames and crowned by a gothic brass arch.
    cos30 = math.cos(math.pi / 6)
    for k in range(6):
        a0, a1 = TAU * k / 6, TAU * (k + 1) / 6
        am = (a0 + a1) * .5
        n_face = Vector((math.cos(am), math.sin(am), 0.0))
        t_face = Vector((-math.sin(am), math.cos(am), 0.0))

        def pane_pt(u, z, lift=.0010):
            t_z = (z - z_top) / (z_bot - z_top)
            r_z = r_top + (r_bot - r_top) * t_z
            apothem = r_z * cos30 + lift
            half_w = r_z * .5
            return tuple(n_face * apothem + t_face * (u * half_w) + Vector((0.0, 0.0, z)))

        # Central faceted diamond pane glowing warmer gold inside leaded iron cames.
        zc = -.150
        diamond_pts = [
            pane_pt(0.0, zc + .035, .0007),
            pane_pt(.66, zc, .0007),
            pane_pt(0.0, zc - .033, .0007),
            pane_pt(-.66, zc, .0007),
        ]
        diamond_center = pane_pt(0.0, zc, .0016)
        verts_d = diamond_pts + [diamond_center]
        faces_d = [(i, (i + 1) % 4, 4) for i in range(4)]
        pieces.append(Piece('leaded core glass', *hang((verts_d, faces_d)), 'amber_core', False))

        # Thin forged-iron leaded diamond cames framing the core glass cleanly.
        came_ring = [
            pane_pt(0.0, zc + .035, .0015),
            pane_pt(.66, zc, .0015),
            pane_pt(0.0, zc - .033, .0015),
            pane_pt(-.66, zc, .0015),
        ]
        pieces.append(Piece('leaded diamond frame', *hang(tube(came_ring, .0013, 5, closed=True)), 'dark_iron', False))
        # Diagonal lead ribs anchoring the diamond corners to the pillars.
        for side in (-1, 1):
            pieces.append(Piece('leaded tie bar', *hang(tube([
                pane_pt(side * .66, zc, .0015), pane_pt(side * .94, zc, .0015)
            ], .0013, 5)), 'dark_iron'))

        # Delicate gothic brass arch brow at the top of each window pane.
        arch_pts = [
            pane_pt(-.92, z_top - .020, .0022),
            pane_pt(-.62, z_top - .007, .0024),
            pane_pt(0.0, z_top - .001, .0025),
            pane_pt(.62, z_top - .007, .0024),
            pane_pt(.92, z_top - .020, .0022),
        ]
        pieces.append(Piece('gothic window arch', *hang(tube(arch_pts, .0019, 5)), 'gold'))

    # 6 forged iron corner pillars with brass mid-band collars and lower guard rail.
    for k in range(6):
        a = TAU * k / 6
        c_, s_ = math.cos(a), math.sin(a)
        pillar = [(.0555 * c_, .0555 * s_, -.097), (.0515 * c_, .0515 * s_, -.150), (.0478 * c_, .0478 * s_, -.203)]
        pieces.append(Piece('cage corner pillar', *hang(tube(pillar, .0038, 6)), 'dark_iron'))
        pieces.append(Piece('pillar brass band', *hang(ellipsoid((.0515 * c_, .0515 * s_, -.150), (.0054, .0054, .0045), 8, 5)), 'gold'))
    guard_rail = [(.0500 * math.cos(TAU * i / 6), .0500 * math.sin(TAU * i / 6), -.183) for i in range(6)]
    pieces.append(Piece('brass guard rail', *hang(tube(guard_rail, .0018, 5, closed=True)), 'gold', False))

    # Flared forged-iron oil pedestal base, brass rim, rivets & bottom finial.
    pieces.append(Piece('flared iron base', *hang(lathe([
        (0, -.205), (.0495, -.205), (.0565, -.214), (.0635, -.223),
        (.0635, -.228), (.0450, -.233), (.0220, -.237), (0, -.238)
    ], 6)), 'dark_iron', False))
    base_rim = [(.0645 * math.cos(TAU * i / 6), .0645 * math.sin(TAU * i / 6), -.2255) for i in range(6)]
    pieces.append(Piece('brass base rim', *hang(tube(base_rim, .0028, 6, closed=True)), 'gold', False))
    for k in range(6):
        a = TAU * (k + .5) / 6
        pieces.append(Piece('base brass rivet', *hang(ellipsoid((.0505 * math.cos(a), .0505 * math.sin(a), -.215), (.0032, .0032, .0032), 6, 4)), 'gold'))
    pieces.append(Piece('brass bottom finial', *hang(lathe([
        (0, -.236), (.0120, -.236), (.0085, -.240), (.0105, -.245),
        (.0065, -.251), (0, -.254)
    ], 14)), 'gold'))

    return pieces


def _tapered_plate(outline, half, cuts, taper, finish, name, bevel=.0010):
    """Flat outline [(x, z)] extruded on +/-half, sliced across x and thinned
    by taper(x) (1 keeps the full thickness)."""
    verts, faces = prism(outline, -half, half)
    verts, faces = _sliced(verts, faces, cuts, axis=0)
    verts = [(x, y * taper(x), z) for x, y, z in verts]
    return Piece(name, verts, faces, finish, False, bevel)


def _offset_band(points, inward, width):
    """Strip along a 2D polyline [(x, z)], widened towards `inward` (a point)."""
    inner = []
    for i, (x, z) in enumerate(points):
        a, b = points[max(i - 1, 0)], points[min(i + 1, len(points) - 1)]
        tx, tz = b[0] - a[0], b[1] - a[1]
        n = math.hypot(tx, tz) or 1.0
        nx, nz = -tz / n, tx / n
        if (inward[0] - x) * nx + (inward[1] - z) * nz < 0:
            nx, nz = -nx, -nz
        inner.append((x + nx * width, z + nz * width))
    return points + list(reversed(inner))


def battle_axe():
    """Bearded hand axe: oak haft swelling to a knob, wrapped leather grip,
    forged head with a honed bit and a squared poll, lashed below the eye."""
    pieces = [_grip('leather grip', 'leather')]
    for phase in (0.0, math.pi):
        pieces.append(Piece('grip binding', *helix(GRIP + .0002, -.044, .044, 3.0, .0018, phase, squash=(1, .86)), 'dark_leather'))
    pieces.append(Piece('oak haft', *lathe([(0, -.134), (.0128, -.134), (.0160, -.130), (.0168, -.122), (.0160, -.112),
                                             (.0140, -.100), (.0130, -.080), (.0126, -.050), (.0126, .050), (.0134, .080),
                                             (.0140, .150), (.0142, .250), (.0139, .330), (.0134, .446), (0, .446)],
                                            24, squash=(1, .86)), 'wood'))
    pieces.append(Piece('iron butt cap', *lathe([(0, -.141), (.0150, -.141), (.0174, -.135), (.0172, -.127), (0, -.127)],
                                                 24, squash=(1, .86)), 'iron'))
    pieces.append(Piece('head lashing', *helix(.0142, .330, .356, 3.0, .0016, 0.0, samples_per_turn=24, squash=(1, .86)), 'dark_leather'))
    pieces.append(Piece('axe eye', *lathe([(0, .358), (.0180, .358), (.0196, .362), (.0196, .428), (.0180, .432), (0, .432)],
                                          24, squash=(1, .78)), 'dark_steel'))
    pieces.append(Piece('haft wedge', *lathe([(0, .430), (.0110, .430), (.0100, .447), (0, .449)], 16, squash=(1, .8)), 'bronze'))
    # The bit grows from the eye, its beard hooking down; the cheeks thin to
    # a keen edge, with a bright honed band along it.
    edge = [(.118, .463), (.1245, .450), (.1285, .430), (.1295, .405), (.1275, .380), (.1225, .356), (.1145, .334),
            (.1035, .316), (.0905, .303)]
    outline = [(.012, .428), (.035, .421), (.060, .427), (.085, .440), (.105, .452)] + edge + \
              [(.0755, .318), (.0605, .338), (.0455, .352), (.0305, .360), (.012, .362)]
    taper = lambda x: 1 - .80 * max(0.0, min(1.0, (x - .02) / .108)) ** 1.3
    cuts = [.02, .03, .045, .06, .075, .09, .1, .11, .12]
    pieces.append(_tapered_plate(outline, .0068, cuts, taper, 'steel', 'forged bearded head'))
    honed = _offset_band(edge, (.07, .38), .011)
    pieces.append(_tapered_plate(honed, .0068, cuts, lambda x: taper(x) + .06, 'bright_steel', 'honed bit', .0004))
    poll = [(-.034, .372), (-.012, .366), (-.012, .426), (-.034, .420)]
    pieces.append(Piece('squared poll', *prism(poll, -.0100, .0100), 'dark_steel', False, .0022))
    for z in (.381, .411):
        for side in (-1, 1):
            pieces.append(Piece('eye rivet', *ellipsoid((.0215, side * .0072, z), (.0032, .0016, .0032), 10, 5), 'bronze'))
    return pieces


def war_hammer():
    """Two-faced war hammer: oak haft armoured with riveted iron langets,
    a forged head with flared bright faces and a bronze band, a top spike."""
    pieces = [_grip('dark leather grip', 'dark_leather')]
    for phase in (0.0, math.pi):
        pieces.append(Piece('grip cord', *helix(GRIP + .0002, -.044, .044, 3.5, .0017, phase, squash=(1, .9)), 'leather'))
    pieces.append(Piece('oak haft', *lathe([(0, -.100), (.0132, -.100), (.0128, -.050), (.0128, .050), (.0138, .090),
                                             (.0146, .250), (.0150, .400), (0, .400)], 24, squash=(1, .9)), 'wood'))
    pieces.append(Piece('iron pommel', *lathe([(0, -.132), (.0100, -.132), (.0190, -.124), (.0205, -.114), (.0180, -.104),
                                                (.0150, -.098), (0, -.098)], 16, squash=(1, .92)), 'iron', False, .0010))
    for z in (-.060, .058):
        pieces.append(Piece('iron collar', *lathe([(0, z - .006), (.0150, z - .006), (.0164, z), (.0150, z + .006), (0, z + .006)],
                                                  24, squash=(1, .9)), 'iron'))
    for side in (-1, 1):
        langet = [(-.0065, .250), (.0065, .250), (.0075, .380), (-.0075, .380)]
        pieces.append(Piece('riveted langet', *prism(langet, side * .0130, side * .0160), 'iron', False, .0008))
        for z in (.275, .325):
            pieces.append(Piece('langet rivet', *ellipsoid((0, side * .0166, z), (.0026, .0014, .0026), 10, 5), 'bronze'))
    zc = .425
    core = [(-.064, zc - .033), (.064, zc - .033), (.064, zc + .033), (-.064, zc + .033)]
    pieces.append(Piece('forged hammer head', *prism(core, -.032, .032), 'dark_steel', False, .0060))
    for sign in (-1, 1):
        faces = lathe([(.0300, 0), (.0330, .010), (.0370, .022), (.0395, .030), (.0400, .034), (0, .034)], 8, axis='X',
                      phase=TAU / 16)
        verts, polys = faces
        verts = [(sign * (.058 + x), y, zc + z) for x, y, z in verts]
        if sign < 0:
            polys = [tuple(reversed(f)) for f in polys]
        pieces.append(Piece('flared striking face', verts, polys, 'steel', False, .0016))
        pieces.append(Piece('bright face', *moved(lathe([(0, 0), (.0335, 0), (.0335, .0012), (0, .0012)], 8, axis='X',
                                                        phase=TAU / 16), (sign * .0925 - (.0006 if sign > 0 else .0006), 0, zc)),
                            'bright_steel', False))
    band = [(-.019, zc - .037), (.019, zc - .037), (.019, zc + .037), (-.019, zc + .037)]
    pieces.append(Piece('bronze band', *prism(band, -.036, .036), 'bronze', False, .0025))
    for x in (-.010, .010):
        for side in (-1, 1):
            pieces.append(Piece('band rivet', *ellipsoid((x, side * .0372, zc), (.0034, .0018, .0034), 10, 5), 'gold'))
    pieces.append(Piece('top spike', *lathe([(0, zc + .030), (.0150, zc + .030), (.0130, zc + .046), (.0060, zc + .074),
                                             (0, zc + .086)], 4, phase=TAU / 8), 'steel', False, .0008))
    return pieces


def _fleur(scale=1.0):
    """Small fleur-de-lis outline [(x, z)], base at z = 0."""
    half = [(0, .050), (.004, .044), (.007, .034), (.0072, .025), (.006, .018), (.0095, .021), (.0145, .029),
            (.0195, .032), (.0225, .028), (.0225, .021), (.0190, .015), (.0140, .0115), (.0110, .0095),
            (.0120, .0040), (.0090, .0005), (.0090, 0)]
    half = [(x * scale, z * scale) for x, z in half]
    return half + [(-x, z) for x, z in reversed(half[1:-1])]


def royal_scepter():
    """The King's sceptre, in the gold and stones of the King's Crown: velvet
    grip, gold knops set with rubies and sapphires, a twisted band, and a
    fleur-de-lis coronet cradling a sapphire orb under a cross pattee."""
    pieces = [_grip('velvet grip', 'burgundy', radius=GRIP - .0004, bulge=.0004)]
    for z in (-.054, .054):
        pieces.append(Piece('gold grip ring', *lathe([(0, z - .004), (.0145, z - .004), (.0158, z), (.0145, z + .004), (0, z + .004)],
                                                     24), 'royal_gold'))
    pieces.append(Piece('gold pommel', *lathe([(0, -.058), (.0120, -.058), (.0175, -.066), (.0185, -.074), (.0150, -.083),
                                               (.0080, -.089), (0, -.091)], 24), 'royal_gold'))
    pieces.append(Piece('pommel pearl', *ellipsoid((0, 0, -.0955), (.0068, .0068, .0068), 14, 8), 'pearl'))
    pieces.append(Piece('gold shaft', *lathe([(0, .058), (.0108, .058), (.0098, .100), (.0094, .200), (.0090, .292), (0, .292)], 20),
                        'royal_gold'))
    pieces.append(Piece('twisted gold band', *helix(.0100, .140, .212, 2.5, .0018, 0.0, samples_per_turn=24), 'royal_gold'))
    for zk, stone in ((.122, 'ruby'), (.228, 'sapphire')):
        pieces.append(Piece('gold knop', *lathe([(0, zk - .016), (.0105, zk - .016), (.0170, zk - .008), (.0185, zk),
                                                 (.0170, zk + .008), (.0105, zk + .016), (0, zk + .016)], 24), 'royal_gold'))
        for k in range(4):
            a = TAU * k / 4 + TAU / 8
            n = Vector((math.cos(a), math.sin(a), 0))
            pieces.append(Piece('knop ' + stone, *ellipsoid(tuple(n * .0186 + Vector((0, 0, zk))), (.0052, .0052, .0052), 10, 6),
                                stone))
    # Coronet: a band of rubies with four fleurs-de-lis and pearl points,
    # scaled up (s) so the crowned head reads on a small hero card.
    z0, s = .292, 1.35
    pieces.append(Piece('coronet cup', *lathe([(r * s, z0 + h * s) for r, h in
                                               [(0, -.004), (.0110, -.004), (.0200, .004), (.0262, .010), (.0262, .022), (.0240, .024),
                                                (0, .024)]], 32), 'royal_gold'))
    for k in range(8):
        a = TAU * k / 8
        n = Vector((math.cos(a), math.sin(a), 0))
        t = Vector((-math.sin(a), math.cos(a), 0))
        base = n * .0255 * s + Vector((0, 0, z0 + .020 * s))
        if k % 2 == 0:
            outline = _fleur(.62 * s)
        else:
            outline = [(x * s, z * s) for x, z in [(-.0070, 0), (.0070, 0), (.0035, .016), (0, .024), (-.0035, .016)]]
        verts = [tuple(base + t * x + Vector((0, 0, z)) - n * .0015 * s) for x, z in outline]
        verts += [tuple(Vector(v) + n * .0030 * s) for v in verts]
        m = len(outline)
        faces = [tuple(range(m)), tuple(reversed(range(m, 2 * m)))] + [(i, (i + 1) % m, (i + 1) % m + m, i + m) for i in range(m)]
        pieces.append(Piece('coronet fleur' if k % 2 == 0 else 'coronet point', verts, faces, 'royal_gold', False, .0006))
        if k % 2:
            pieces.append(Piece('point pearl', *ellipsoid(tuple(base + Vector((0, 0, .026 * s))), (.0036 * s,) * 3, 10, 6), 'pearl'))
        else:
            pieces.append(Piece('band ruby', *ellipsoid(tuple(n * .0275 * s + Vector((0, 0, z0 + .016 * s))), (.0040 * s,) * 3, 10, 6),
                                'ruby'))
    orb_z, orb = z0 + .046 * s, .0225 * s
    pieces.append(Piece('sapphire orb', *ellipsoid((0, 0, orb_z), (orb, orb, orb), 24, 14), 'sapphire'))
    for axis in ('Z', 'X'):
        ring = [((orb + .0007) * math.cos(TAU * i / 40), (orb + .0007) * math.sin(TAU * i / 40), 0) for i in range(40)]
        if axis == 'X':
            ring = [(0, y, x) for x, y, _ in ring]
        pieces.append(Piece('orb band', *moved(tube(ring, .0021 * s, 6, closed=True), (0, 0, orb_z)), 'royal_gold'))
    pieces.append(Piece('cross stem', *lathe([(0, orb_z + orb - .003), (.0045 * s, orb_z + orb - .003), (.0045 * s, orb_z + orb + .008 * s),
                                              (0, orb_z + orb + .008 * s)], 12), 'royal_gold'))
    cross_z = orb_z + orb + .030 * s
    cross = [(x, z + cross_z) for x, z in cross_pattee(.021 * s)]
    pieces.append(Piece('cross pattee', *prism(cross, -.0040 * s, .0040 * s), 'royal_gold', False, .0012))
    pieces.append(Piece('cross ruby', *ellipsoid((0, 0, cross_z), (.0045 * s, .0058 * s, .0045 * s), 10, 6), 'ruby'))
    return pieces


def knight_spear():
    """Knight's spear for the Honor Knight: ash shaft resting on the ground,
    iron butt spike, gold collars, gold-banded socket and a leaf blade."""
    foot = -1.080
    pieces = [_grip('leather grip', 'leather')]
    pieces.append(Piece('ash shaft', *lathe([(0, foot + .040), (.0118, foot + .040), (.0124, -.300), (.0126, -.050),
                                              (.0126, .050), (.0124, .300), (.0118, .620), (0, .620)], 18), 'wood'))
    pieces.append(Piece('iron butt spike', *lathe([(0, foot - .002), (.0045, foot + .008), (.0110, foot + .030),
                                                   (.0132, foot + .046), (0, foot + .046)], 12), 'iron'))
    for z in (-.056, .056, .405):
        pieces.append(Piece('gold collar', *lathe([(0, z - .004), (.0140, z - .004), (.0152, z), (.0140, z + .004), (0, z + .004)],
                                                  20), 'gold'))
    pieces.append(Piece('steel socket', *lathe([(0, .600), (.0130, .600), (.0140, .640), (.0118, .680), (.0100, .700), (0, .700)],
                                               20), 'steel'))
    for z, r in ((.612, .0146), (.672, .0134)):
        pieces.append(Piece('socket gold band', *lathe([(0, z - .004), (r - .0008, z - .004), (r, z), (r - .0008, z + .004),
                                                        (0, z + .004)], 20), 'gold'))
    stations = [(.700, .0100, .0080), (.720, .0205, .0068), (.750, .0275, .0055), (.790, .0245, .0045),
                (.830, .0150, .0032), (.860, .0050, .0018), (.872, 0, 0)]
    pieces.append(Piece('leaf blade', *blade(stations, diamond), 'bright_steel', False))
    pieces.append(Piece('blade ridge', *blade([(z, w * .14, t + .0003) for z, w, t in stations[:-2]] + [(.862, 0, 0)], diamond),
                        'steel', False))
    return pieces


def hunting_bow():
    """Recurve bow carried upright: carved oak riser with a leather grip,
    limbs curving to a linen string on the side of the body, tips curling
    back past bronze nocks. The arrows ride in a quiver on the back (BACK)."""
    pieces = [_grip('leather grip', 'dark_leather', z0=-.052, z1=.052)]
    pieces.append(Piece('riser', *lathe([(0, -.118), (.0100, -.118), (.0150, -.100), (.0168, -.075), (.0128, -.054),
                                         (.0122, 0), (.0128, .054), (.0168, .075), (.0150, .100), (.0100, .118), (0, .118)],
                                        20, squash=(1, .82)), 'wood'))
    for z in (-.104, .104):
        pieces.append(Piece('bronze limb collar', *lathe([(0, z - .006), (.0150, z - .006), (.0160, z), (.0150, z + .006),
                                                          (0, z + .006)], 20, squash=(1, .82)), 'bronze'))
    b, tip_z = .128, .552   # string offset from the grip and nock height
    nocks = {}
    for s in (1, -1):
        sections = []
        steps = 30
        for i in range(steps + 1):
            u = i / steps
            if u <= .95:
                w = u / .95
                x = b * w ** 1.8
                z = s * (.098 + (tip_z - .098) * w)
            else:
                w = (u - .95) / .05
                x = b - .014 * w ** 1.4
                z = s * (tip_z + .030 * w)
            thick = .0105 - .0055 * u
            width = .0175 - .0085 * u
            sections.append((x, z, thick, width))
        rings = []
        for i, (x, z, thick, width) in enumerate(sections):
            a, c = sections[max(i - 1, 0)], sections[min(i + 1, len(sections) - 1)]
            tx, tz = c[0] - a[0], c[1] - a[1]
            n = math.hypot(tx, tz) or 1.0
            nx, nz = -tz / n, tx / n
            ring = [(x + nx * thick * cx, width * cy, z + nz * thick * cx)
                    for cx, cy in ((1, .55), (.55, 1), (-.55, 1), (-1, .55), (-1, -.55), (-.55, -1), (.55, -1), (1, -.55))]
            rings.append(ring if s > 0 else list(reversed(ring)))
        pieces.append(Piece('laminated limb', *loft(rings), 'wood'))
        nock = Vector((b, 0, s * tip_z))
        nocks[s] = nock
        pieces.append(Piece('bronze nock', *ellipsoid(tuple(nock), (.0080, .0085, .0105), 12, 6), 'bronze'))
        for k in range(4):
            z = s * (.130 + .012 * k)
            x = b * ((abs(z) - .098) / (tip_z - .098)) ** 1.8
            pieces.append(Piece('limb wrap', *ellipsoid((x, 0, z), (.0078, .0150, .0036), 10, 5), 'leather'))
    pieces.append(Piece('linen string', *tube([tuple(nocks[1]), tuple(nocks[-1])], .0011, 6), 'cord'))
    pieces.append(Piece('nocking serving', *tube([(b, 0, .030), (b, 0, -.030)], .0019, 8), 'cord'))
    # Drawn with the string outwards (+X); mirrored so it faces the body.
    for piece in pieces:
        piece.verts, piece.faces = mirrored_x((piece.verts, piece.faces))
    return pieces


def _quiver(lift):
    """Back quiver in back-anchor space (world axes: +X the wearer's left,
    +Y the back, +Z up), slanting to the left shoulder. `lift` pushes it
    back so it clears the outfit underneath."""
    base, top = Vector((-.072, .034 + lift, -.205)), Vector((.104, .034 + lift, .205))
    axis = (top - base).normalized()
    pieces = []
    tilt = Vector((0, 0, 1)).rotation_difference(axis).to_matrix().to_4x4()
    length = (top - base).length

    def place(data):
        return moved(data, tuple(base), tilt)
    pieces.append(Piece('leather quiver', *place(lathe([(0, -.004), (.0300, -.004), (.0335, .010), (.0350, .120),
                                                        (.0368, .300), (.0385, length - .010), (.0360, length), (.0320, length),
                                                        (.0345, length - .012), (.0330, .300), (.0315, .120), (0, .018)],
                                                       28, squash=(1, .82))), 'leather'))
    for z, r in ((.012, .0345), (length - .012, .0395)):
        pieces.append(Piece('bronze rim', *place(tube([(r * math.cos(TAU * i / 28), r * .82 * math.sin(TAU * i / 28), z)
                                                       for i in range(28)], .0030, 6, closed=True)), 'bronze'))
    pieces.append(Piece('quiver seam strap', *place(tube([(0, .0335 * .82 + .0010, z) for z in (.030, .150, .280, length - .030)],
                                                         .0042, 6, squash=.4)), 'dark_leather'))
    for z in (.090, .330):
        pieces.append(Piece('brass stud', *place(ellipsoid((0, .0345 * .82 + .0035, z), (.0042, .0026, .0042), 10, 5)), 'gold'))
    # Carrying straps: they loop round the quiver and run into the back
    # (under the garment), so the quiver reads strapped on whatever is worn.
    for z, r in ((.080, .0360), (.360, .0384)):
        pieces.append(Piece('strap loop', *place(tube([(r * math.cos(TAU * i / 28), r * .82 * math.sin(TAU * i / 28), z)
                                                       for i in range(28)], .0100, 6, closed=True, squash=.30)), 'dark_leather'))
        anchor = tilt @ Vector((0, 0, z)) + base
        pieces.append(Piece('carrying strap', *tube([tuple(anchor + Vector((0, -.020, 0))), (anchor.x, -.052, anchor.z)],
                                                    .0100, 6, squash=.26), 'dark_leather'))
    for k, (dx, dy, out, finish) in enumerate(((-.012, -.006, .150, 'ivory'), (.010, -.010, .138, 'red'), (.000, .010, .162, 'ivory'),
                                               (-.016, .008, .130, 'red'), (.016, .006, .146, 'ivory'))):
        start = Vector((dx, dy, length - .090))
        end = Vector((dx * 1.8, dy * 1.8, length + out))
        pieces.append(Piece('arrow shaft', *place(tube([tuple(start), tuple(end)], .0034, 6)), 'wood'))
        pieces.append(Piece('arrow nock', *place(ellipsoid(tuple(end + (end - start).normalized() * .004), (.0042, .0042, .0060), 8, 5)),
                            'dark_leather'))
        direction = (end - start).normalized()
        side = direction.cross(Vector((0, 1, 0))).normalized()
        for turn in (0.0, TAU / 3, 2 * TAU / 3):
            fin = Matrix.Rotation(turn + k, 3, direction) @ side
            thick = fin.cross(direction).normalized() * .0006
            vane = [end - direction * (.010 + t) + fin * (.0030 + w) for t, w in ((0, 0), (.010, .010), (.050, .010), (.062, 0))]
            verts = [tuple(p - thick) for p in vane] + [tuple(p + thick) for p in vane]
            faces = [(0, 1, 2, 3), (7, 6, 5, 4)] + [(i, (i + 1) % 4, (i + 1) % 4 + 4, i + 4) for i in range(4)]
            pieces.append(Piece('fletching', *place((verts, faces)), finish, False))
    return pieces


# Two seats for the quiver: snug on a plain tunic, or out over a cape, hood
# or mantle (`back_fit`, chosen per outfit in src/items-3d-model.mjs).
BACK_FITS = {'close': -.018, 'cape': .046}


def hunting_quiver(fit='close'):
    return _quiver(BACK_FITS[fit])


# World up in the staff pose's blade space (identical for both characters;
# the lantern hangs on the same vertical).
_STAFF_UP = Vector((-.093, -.076, .993)).normalized()


def _plumb_frame(origin):
    """Hanging frame in staff-pose blade space: +Z world up, +Y towards the
    front camera, +X outwards."""
    fwd = Vector((0.0, 1.0, 0.0))
    fwd = (fwd - _STAFF_UP * fwd.dot(_STAFF_UP)).normalized()
    right = fwd.cross(_STAFF_UP).normalized()
    frame = Matrix((right, fwd, _STAFF_UP)).transposed().to_4x4()
    frame.translation = Vector(origin)
    return frame


def _box(x0, x1, y0, y1, z0, z1):
    return prism([(x0, z0), (x1, z0), (x1, z1), (x0, z1)], y0, y1)


def spell_grimoire():
    """Spellbook carried by its leather strap: the fist holds the rolled
    strap, the book hangs plumb below, its wine-red cover to the front, gold
    corners and clasp, a glowing gem in a gold medallion, a ribbon
    bookmark hanging out of the pages."""
    pieces = [_grip('rolled leather strap', 'dark_leather', z0=-.052, z1=.052, radius=GRIP - .0004, bulge=.0008)]
    pieces.append(Piece('gold strap cap', *lathe([(0, .050), (.0145, .050), (.0150, .058), (.0120, .066), (0, .068)], 18), 'gold'))
    pieces.append(Piece('strap knot', *ellipsoid((0, 0, .080), (.0110, .0105, .0120), 14, 8), 'dark_leather'))
    pieces.append(Piece('gold strap ring', *lathe([(0, -.058), (.0145, -.058), (.0150, -.052), (0, -.050)], 18), 'gold'))
    W, H, T = .142, .188, .048
    hang_at = Vector((0, 0, -.058)) - _STAFF_UP * .062
    frame = _plumb_frame(hang_at)

    def book(data):
        return moved(data, matrix=frame)
    # Two straps from the ring to the book's head.
    for s in (-1, 1):
        a = Vector((s * .006, 0, -.060))
        corner = frame @ Vector((s * (W / 2 - .024), 0, -.004))
        mid = a.lerp(corner, .5)
        pieces.append(Piece('carrying strap', *tube([tuple(a), tuple(mid), tuple(corner)], .0042, 6, squash=.38), 'dark_leather'))
    for s in (-1, 1):
        y_out = s * T / 2
        pieces.append(Piece('leather board', *book(_box(-W / 2, W / 2, min(y_out, y_out - s * .0045), max(y_out, y_out - s * .0045), -H, 0)),
                            'burgundy', False, .0014))
    spine = (-W / 2 + .004, 0, 0)
    pieces.append(Piece('rounded spine', *book(lathe([(0, -H + .002), (T / 2 - .0006, -H + .002), (T / 2 - .0006, -.002), (0, -.002)],
                                                     16, centre=spine, squash=(.42, 1))), 'burgundy'))
    for z in (-.19 * H, -.5 * H, -.81 * H):
        pieces.append(Piece('gold spine band', *book(lathe([(0, z - .004), (T / 2 + .0006, z - .004), (T / 2 + .0010, z),
                                                            (T / 2 + .0006, z + .004), (0, z + .004)], 16,
                                                           centre=spine, squash=(.42, 1))), 'gold'))
    pieces.append(Piece('gilt-edged pages', *book(_box(-W / 2 + .006, W / 2 - .004, -T / 2 + .0045, T / 2 - .0045, -H + .005, -.005)),
                        'ivory', False, .0010))
    for s in (-1, 1):
        y_face = s * (T / 2 + .0002)
        for cx, cz in ((W / 2, 0), (W / 2, -H), (-W / 2, 0), (-W / 2, -H)):
            dx, dz = (-1 if cx > 0 else 1), (-1 if cz == 0 else 1)
            tri = [(cx + dx * .002, cz + dz * .002), (cx + dx * .030, cz + dz * .002), (cx + dx * .002, cz + dz * .030)]
            pieces.append(Piece('gold corner', *book(prism(tri, y_face, y_face + s * .0016)), 'gold', False, .0005))
    # Medallion on the front cover, a glowing gem at its heart.
    cz = -H / 2
    y_front = T / 2 + .0002
    ring = [(.024 * math.cos(TAU * i / 32), y_front + .0018, cz + .024 * math.sin(TAU * i / 32)) for i in range(32)]
    pieces.append(Piece('medallion ring', *book(tube(ring, .0026, 6, closed=True)), 'gold'))
    pieces.append(Piece('medallion plate', *book(prism(circle(.0215, 24, centre=(0, cz)), y_front, y_front + .0016)), 'gold', False, .0005))
    for k in range(8):
        a = TAU * k / 8
        ray = [(.0125 * math.cos(a - .18), cz + .0125 * math.sin(a - .18)), (.0205 * math.cos(a), cz + .0205 * math.sin(a)),
               (.0125 * math.cos(a + .18), cz + .0125 * math.sin(a + .18))]
        pieces.append(Piece('medallion ray', *book(prism(ray, y_front + .0015, y_front + .0028)), 'gold', False))
    pieces.append(Piece('glowing gem', *book(ellipsoid((0, y_front + .0045, cz), (.0110, .0055, .0110), 16, 8)), 'gem_glow'))
    # Clasp strap round the fore-edge, buckled on the front cover.
    for y0, y1, x0, x1 in ((-T / 2 - .0016, T / 2 + .0016, W / 2 - .002, W / 2 + .0035),
                           (T / 2 + .0002, T / 2 + .0024, W / 2 - .034, W / 2 - .002),
                           (-T / 2 - .0024, -T / 2 - .0002, W / 2 - .034, W / 2 - .002)):
        pieces.append(Piece('clasp strap', *book(_box(x0, x1, y0, y1, cz - .009, cz + .009)), 'dark_leather', False, .0005))
    pieces.append(Piece('gold clasp', *book(_box(W / 2 - .040, W / 2 - .026, T / 2 + .0016, T / 2 + .0042, cz - .012, cz + .012)),
                        'gold', False, .0008))
    # Ribbon bookmark hanging from the foot of the pages.
    ribbon = [(.030 + .004 * math.sin(i * .9), 0, -H + .004 - .052 * i / 7) for i in range(8)]
    pieces.append(Piece('ribbon bookmark', *book(tube(ribbon, .0042, 4, squash=.18)), 'red'))
    return pieces


# ---------------------------------------------------------------- shields

def _bend(verts, depth, half_width, axis=0):
    """Convex face: the board curves back towards the arm at its sides."""
    return [tuple(v[i] + (depth * (v[axis] / half_width) ** 2 if i == 1 else 0) for i in range(3)) for v in verts]


def _sliced(verts, faces, cuts, axis=0):
    """Extra loops across a flat piece so it can be bent smoothly."""
    bm = bmesh.new()
    for v in verts:
        bm.verts.new(v)
    bm.verts.ensure_lookup_table()
    for f in faces:
        bm.faces.new([bm.verts[i] for i in f])
    normal = Vector((1, 0, 0)) if axis == 0 else Vector((0, 0, 1))
    for c in cuts:
        geom = list(bm.verts) + list(bm.edges) + list(bm.faces)
        bmesh.ops.bisect_plane(bm, geom=geom, plane_co=normal * c, plane_no=normal, dist=1e-7)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
    verts = [tuple(v.co) for v in bm.verts]
    bm.verts.index_update()
    faces = [tuple(v.index for v in f.verts) for f in bm.faces]
    bm.free()
    return verts, faces


def _handle(finish='wood', length=.060, strap_z=None):
    """Handle bar along X through the fist, iron brackets to the board."""
    pieces = [Piece('shield handle', *lathe([(0, -length), (GRIP - .0010, -length), (GRIP - .0004, 0), (GRIP - .0010, length), (0, length)], 20, axis='X', squash=(1, 1)), finish)]
    return pieces


def _bracket(x, y_board):
    return Piece('handle bracket', *tube([(x, 0, 0), (x, y_board * .55, 0), (x, y_board, 0)], .0055, 8), 'iron')


def wooden_shield():
    """Round plank shield: painted quarters, iron rim and boss, centre grip."""
    R, back, front = .270, -.070, -.084
    pieces = []
    edges = [-R + 2 * R * i / 6 for i in range(7)]
    for i in range(6):
        x0, x1 = edges[i] + .0012, edges[i + 1] - .0012
        for top in (True, False):
            outline = []
            for k in range(25):
                x = x0 + (x1 - x0) * k / 24
                z = math.sqrt(max(R * R - x * x, 0))
                outline.append((x, z if top else -z))
            outline += [(x1, .0008 if top else -.0008), (x0, .0008 if top else -.0008)]
            if not top:
                outline = list(reversed(outline))
            painted = (x0 + x1 < 0) == top
            pieces.append(Piece('painted plank' if painted else 'oak plank', *prism(outline, front, back), 'ivory' if painted else 'wood', False, .0012))
    pieces.append(Piece('iron rim', *tube([(R * math.cos(TAU * i / 72), (front + back) / 2, R * math.sin(TAU * i / 72)) for i in range(72)],
                                          .0092, 10, closed=True, squash=.9), 'iron'))
    # Boss: flange and dome over the fist.
    pieces.append(Piece('iron boss', *lathe([(.070, 0), (.070, -.004), (.062, -.006), (.058, -.014), (.050, -.030),
                                             (.036, -.042), (.018, -.048), (0, -.050)], 32, axis='Y', centre=(0, front, 0)), 'iron'))
    for k in range(8):
        a = TAU * k / 8 + TAU / 16
        pieces.append(Piece('rim rivet', *ellipsoid((R * .93 * math.cos(a), front - .002, R * .93 * math.sin(a)), (.0065, .004, .0065), 12, 6), 'iron'))
        pieces.append(Piece('boss rivet', *ellipsoid((.064 * math.cos(a), front - .006, .064 * math.sin(a)), (.0042, .0030, .0042), 10, 5), 'iron'))
    pieces += _handle('wood')
    pieces += [_bracket(x, back) for x in (-.058, .058)]
    return pieces


def _strap(z, y_board):
    """Leather forearm strap: from the board, round the inner side of the
    forearm (its axis runs near y = -.03), back to the board."""
    centre_y, rx, ry = -.030, .047, .046
    arc = [(rx * math.cos(a), centre_y + ry * math.sin(a), z) for a in [math.pi * i / 24 for i in range(25)]]
    pts = [(rx, y_board, z)] + arc + [(-rx, y_board, z)]
    return Piece('forearm strap', *tube(pts, .0085, 8, squash=.35), 'dark_leather')


def knight_shield():
    """Domed bronze round shield: braided gold rim, volutes, gold boss."""
    R, back = .285, -.078
    pieces = []
    dome = lambda r: -.030 * (1 - (r / R) ** 2)
    profile = [(0, back - .012 + dome(0))]
    for i in range(1, 13):
        r = R * i / 12
        profile.append((r, back - .012 + dome(r)))
    profile += [(R, back), (R * .96, back + .004), (0, back + .004)]
    # lathe(axis='Y') puts each profile height on y directly.
    pieces.append(Piece('domed bronze field', *lathe(profile, 64, axis='Y'), 'bronze'))
    surface = lambda r: back - .012 + dome(min(r, R)) - .0015
    ring = lambda r, n=96: [(r * math.cos(TAU * i / n), surface(r), r * math.sin(TAU * i / n)) for i in range(n)]
    pieces.append(Piece('gold outer rim', *tube(ring(R - .004), .0085, 10, closed=True, squash=.8), 'gold'))
    # Braided interlace: two ropes twisting round the rim band.
    for phase in (0.0, math.pi):
        pts = []
        for i in range(288):
            a = TAU * i / 288
            twist = phase + a * 36
            r = R - .030 + .0075 * math.cos(twist)
            pts.append((r * math.cos(a), surface(r) - .0035 - .0030 * math.sin(twist), r * math.sin(a)))
        pieces.append(Piece('braided interlace', *tube(pts, .0034, 8, closed=True), 'gold'))
    pieces.append(Piece('inner band', *tube(ring(R - .050), .0035, 8, closed=True, squash=.7), 'dark_bronze'))
    for k in range(12):
        a = TAU * k / 12
        r = R - .062
        pieces.append(Piece('band rivet', *ellipsoid((r * math.cos(a), surface(r) - .002, r * math.sin(a)), (.0055, .0035, .0055), 10, 5), 'gold'))
    # Mirrored volutes around the boss (a quiet heraldic motif).
    for sign in (-1, 1):
        pts, radii = [], []
        for i in range(41):
            t = i / 40
            a = math.radians(115 - 250 * t)
            r = .165 - .075 * t + .02 * math.sin(t * math.pi)
            x, z = sign * r * math.cos(a) * .95 + sign * .012, r * math.sin(a) * 1.05
            pts.append((x, surface(math.hypot(x, z)) - .003, z))
            radii.append(.0085 * (1 - .65 * t) + .0015)
        pieces.append(Piece('gold volute', *tube(pts, radii, 10, squash=.6), 'gold'))
        head = pts[0]
        pieces.append(Piece('volute knot', *ellipsoid((head[0], head[1] - .001, head[2]), (.013, .006, .011), 14, 7), 'gold'))
    pieces.append(Piece('gold boss', *lathe([(.072, 0), (.070, -.006), (.062, -.012), (.048, -.026), (.030, -.036), (0, -.040)], 40, axis='Y',
                                            centre=(0, surface(0) + .002, 0)), 'gold'))
    pieces.append(Piece('boss ring', *tube(ring(.056), .0030, 8, closed=True), 'dark_bronze'))
    pieces.append(Piece('leather lining', *lathe([(0, back + .0045), (R * .96, back + .0045), (R * .96, back + .0055), (0, back + .0055)], 48, axis='Y'), 'dark_leather'))
    return pieces


def _heater_outline(w, h, n=24):
    """Heater shield: gently arched top, straight sides, curved to a point."""
    top = [(w * (1 - 2 * i / n), h * .5 + .018 * math.cos(math.pi * (i / n - .5))) for i in range(n + 1)]
    side = []
    for i in range(1, n + 1):
        t = i / n
        z = h * .5 - h * .38 * t
        side.append((-w, z))
    curve = []
    for i in range(1, n + 1):
        t = i / n
        a = math.pi * .5 * t
        curve.append((-w * math.cos(a) ** 1.15, h * .12 - (h * .62) * math.sin(a)))
    left = side + curve
    right = [(-x, z) for x, z in reversed(left[:-1])]
    return top + left + right


def hero_shield():
    """The board comes from the supplied model, crest kept exactly as drawn
    (`SOURCED`); only the handle and the forearm strap are authored here."""
    return []


def sourced_shield():
    """A supplied shield board (`SOURCED`); only the handle and the forearm
    strap are authored here."""
    return []


# ---------------------------------------------------------------- registry

BLADES = {'templar-dagger': templar_dagger, 'medieval-sword': medieval_sword,
          'japanese-blade': japanese_blade, 'epic-sword': epic_sword, 'wooden-staff': wooden_staff,
          'metal-wand': metal_wand, 'lore-lantern': lore_lantern, 'battle-axe': battle_axe,
          'spell-grimoire': spell_grimoire, 'hunting-bow': hunting_bow, 'war-hammer': war_hammer,
          'knight-spear': knight_spear, 'royal-scepter': royal_scepter}
# Pieces a held item carries on the back anchor instead of the fist, in
# back-anchor space; one variant per `BACK_FITS` seat.
BACK = {'hunting-bow': hunting_quiver}
# (builder, board centre height on the forearm): centre grips sit on the fist,
# strapped shields ride up the forearm.
SHIELDS = {
    'wooden-shield': wooden_shield,
    'stop-shield': sourced_shield,
    'police-shield': sourced_shield,
    'knight-shield': knight_shield,
    'roman-shield': sourced_shield,
    'viking-shield': sourced_shield,
    'hero-shield': hero_shield,
    'american-shield': sourced_shield,
    'dragon-shield': sourced_shield,
    'crystal-shield': sourced_shield,
}
STRAPPED = {
    'stop-shield': (.115, -.080),
    'police-shield': (.120, -.080),
    'knight-shield': (.120, -.078),
    'roman-shield': (.125, -.080),
    'viking-shield': (.120, -.080),
    'hero-shield': (.120, -.078),
    'american-shield': (.120, -.080),
    'dragon-shield': (.125, -.080),
    'crystal-shield': (.120, -.080),
}
# Boards taken from a supplied model (assets/items-3d/sources/held/): the
# build imports the file, centres it on the handle in shield space, puts its
# back face at `board` and lifts it like the other strapped shields.
SOURCED = {
    'stop-shield':     {'file': 'stop-shield.glb',     'board': -.080, 'lift': .115, 'anchor_center': True},
    'police-shield':   {'file': 'police-shield.glb',   'board': -.080, 'lift': .120, 'anchor_center': True},
    'roman-shield':    {'file': 'roman-shield.glb',    'board': -.080, 'lift': .125, 'anchor_center': True},
    'viking-shield':   {'file': 'viking-shield.glb',   'board': -.080, 'lift': .120, 'anchor_center': True},
    'hero-shield':     {'file': 'hero-shield.glb',     'board': -.078, 'lift': .120},
    'american-shield': {'file': 'american-shield.glb', 'board': -.080, 'lift': .120, 'anchor_center': True},
    'dragon-shield':   {'file': 'dragon-shield.glb',   'board': -.080, 'lift': .125, 'anchor_center': True},
    'crystal-shield':  {'file': 'crystal-shield.glb',  'board': -.080, 'lift': .120, 'anchor_center': True},
}


def shield_pieces(item):
    pieces = SHIELDS[item]()
    if item in STRAPPED:
        lift, board = STRAPPED[item]
        # The board rides up the forearm; the fist holds a handle near its
        # lower rim, a strap holds the forearm near its top.
        for piece in pieces:
            piece.verts = [(x, y, z + lift) for x, y, z in piece.verts]
        pieces += _handle('dark_leather', .055)
        pieces += [_bracket(x, board) for x in (-.052, .052)]
        pieces.append(_strap(.215, board))
    return pieces
