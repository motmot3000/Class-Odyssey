"""Nine additional Class Odyssey outfits (levels 3 to 15), built procedurally
using the shared surface-fitting helpers from `tools/build-items-3d.py`.

Every garment is measured against the hero's evaluated torso, arms and legs so
trims, lapels, armour plates, sashes and capes hug both Noa (male) and Mila
(female) cleanly without floating or sinking.
"""
import math

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

import headwear as hw

TAU = math.tau
FRONT = 1.5 * math.pi
CY = -0.015

# Outfits authored in this module: (id, base_cloth_hex, hem_z, flare, custom_waist, short_sleeve_ratio)
EXTRA_OUTFIT_SPECS = [
    ('scholar',         '#6B2737', .50, .08, False, None),
    ('pirate',          '#EAE3D2', .76, .06, True,  None),
    ('druid',           '#2C5738', .46, .14, False, None),
    ('viking',          '#2E3C50', .66, .05, False, None),
    ('tuxedo',          '#121419', .74, .00, True,  None),
    ('samurai',         '#243150', .80, .06, True,  None),
    ('grand-archmage',  '#4B286E', .20, .22, False, None),
    ('realm-sovereign', '#8A1E26', .66, .04, False, None),
]

EXTRA_OUTFIT_IDS = {spec[0] for spec in EXTRA_OUTFIT_SPECS}
EXTRA_CUSTOM_WAIST = {spec[0] for spec in EXTRA_OUTFIT_SPECS if spec[4]}
EXTRA_SHORT_SLEEVES = {spec[0]: spec[5] for spec in EXTRA_OUTFIT_SPECS if spec[5] is not None}

# Material specs: key -> (name, colour, roughness, metallic, emission)
MATERIAL_SPECS = {
    'cream':         ('Tailored cream shirt',      '#F2EFE6', .82, 0.0, 0.0),
    'scholar-gold':  ('Academic gold trim',        '#D4A843', .36, .72, 0.0),
    'scholar-dark':  ('Academic slate wool',       '#2C303A', .88, 0.0, 0.0),
    'pirate-vest':   ('Captain navy waistcoat',    '#1C2738', .78, 0.0, 0.0),
    'pirate-red':    ('Crimson pirate sash',       '#A8242C', .74, 0.0, 0.0),
    'druid-leaf':    ('Forest leaf mantle',        '#3F6D3E', .84, 0.0, 0.0),
    'druid-leaf-light': ('Spring leaf capelet',    '#5B8C3D', .80, 0.0, 0.0),
    'druid-bark':    ('Warm bark leather',         '#5A3C26', .78, 0.0, 0.0),
    'druid-glow':    ('Druid dew emerald',         '#4CE28A', .22, .05, 1.4),
    'viking-fur':    ('Nordic wolf fur pelt',      '#6E5D4E', .96, 0.0, 0.0),
    'viking-fur-dk': ('Dark wolf fur trim',        '#443930', .96, 0.0, 0.0),
    'bronze':        ('Nordic forged bronze',      '#A8773B', .34, .82, 0.0),
    'tux-black':     ('Midnight tuxedo wool',      '#121419', .80, 0.0, 0.0),
    'tux-satin':     ('Black tuxedo satin',        '#101218', .38, 0.0, 0.0),
    'tux-shirt':     ('Crisp tuxedo shirt cotton', '#F4F4F0', .58, 0.0, 0.0),
    'tux-tie':       ('Black satin bow tie',       '#0B0C10', .34, 0.0, 0.0),
    'tux-silk':      ('White silk pocket square',  '#FAFAF7', .36, 0.0, 0.0),
    'tux-gold':      ('Polished tie bar gold',     '#D9B25C', .26, .90, 0.0),
    'samurai-black': ('Obsidian samurai lacquer',  '#15171D', .20, 0.0, 0.0),
    'samurai-silk':  ('Scarlet silk lacing',       '#B0232E', .55, 0.0, 0.0),
    'samurai-collar':('Black silk kimono collar',  '#17191F', .66, 0.0, 0.0),
    'samurai-gold':  ('Samurai braided gold cord', '#D9AE48', .38, .65, 0.0),
    'arch-deep':     ('Starlit archmage mantle',   '#2A1542', .82, 0.0, 0.0),
    'arch-violet':   ('Arcane violet capelet',     '#5E3591', .80, 0.0, 0.0),
    'arch-glow':     ('Arcane turquoise rune',     '#58E8E0', .18, .05, 1.8),
    'sov-scarlet':   ('Imperial scarlet velvet',   '#8A1E26', .78, 0.0, 0.0),
    'sov-gold':      ('Burnished sovereign gold',  '#D6A83E', .24, .95, 0.0),
    'ermine-white':  ('Snowy ermine fur',          '#F4F0E6', .94, 0.0, 0.0),
    'ermine-spot':   ('Ermine black tail tip',     '#1B1B20', .88, 0.0, 0.0),
    'ruby-gem':      ('Imperial sovereign ruby',   '#C6182E', .08, .10, .30),
}

HOSE_COLOR_SPECS = {
    'scholar':         '#2C303A',
    'pirate':          '#2B2420',
    'druid':           '#3E2E22',
    'viking':          '#332B26',
    'tuxedo':          '#121419',
    'samurai':         '#20283A',
    'grand-archmage':  '#2A183D',
    'realm-sovereign': '#3B151D',
}

BELT_MATERIAL_KEYS = {
    'scholar':         'druid-bark',
    'druid':           'druid-bark',
    'viking':          'druid-bark',
    'grand-archmage':  'arch-deep',
    'realm-sovereign': 'sov-gold',
}


def make_materials(material_fn):
    return {k: material_fn(name, col, rough, metal, emit)
            for k, (name, col, rough, metal, emit) in MATERIAL_SPECS.items()}


def make_hose_materials(material_fn):
    return {k: material_fn(f'{k} / hose', col, .88) for k, col in HOSE_COLOR_SPECS.items()}


# ----------------------------------------------------------- shared leg helpers

def _straight_dress_trousers(ctx, mat, stripe_mat=None):
    """Crisp straight-cut tailored trousers (2 `fitted hose leg` + 1 `fitted hose seat`).

    Returns the lofted rows of each leg ({side: rows}, 48 points per row,
    index 36 at the front) so details can sit on the actual trouser surface."""
    legs, trousers = ctx['legs'], ctx['trousers']
    loft, cloth_uv, duplicate, rim = ctx['loft'], ctx['cloth_uv'], ctx['duplicate'], ctx['rim']
    smooth01 = ctx['smooth01']
    leg_rows = {}

    for side in (-1, 1):
        # Measure ankle/calf/thigh and maintain a crisp straight tailored trouser cylinder!
        c_hi, r_hi = legs.sample(side, .64)
        base_r = max(sum(r_hi) / len(r_hi) + .006, .068)
        rows = []
        for z in legs.ZS:
            c, radii = legs.sample(side, z)
            t_low = smooth01((.55 - z) / .46)
            row = []
            for i in range(48):
                a = i * TAU / 48
                p_fit = legs.point(side, z, a, .011)
                # Keep straight trouser drape below mid-thigh (never hugging calves like leggings).
                r_cur = (p_fit - Vector((c.x, c.y, z))).length
                r_target = max(r_cur, base_r * (1.0 - .12 * t_low))
                d = Vector((math.cos(a), math.sin(a), 0))
                p = Vector((c.x, c.y, z)) + d * r_target
                if side > 0 and p.x < .007: p.x = .007
                if side < 0 and p.x > -.007: p.x = -.007
                row.append(p)
            rows.append(row)
        leg_rows[side] = rows
        leg_obj = loft('fitted hose leg', rows, mat, True, .0025)
        cloth_uv(leg_obj)
        if stripe_mat is not None:
            outer_idx = 0 if side > 0 else 24
            stripe_pts = [row[outer_idx] + Vector((side * .0025, 0, 0)) for row in rows if row[0].z <= .74]
            rim('tuxedo satin trouser stripe', stripe_pts, .0048, stripe_mat)

    seat = duplicate(trousers, 'fitted hose seat', mat)
    for key in ('core_part', 'reference_file', 'part'):
        if key in seat: del seat[key]
    bm = bmesh.new(); bm.from_mesh(seat.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_center_median().z < .70], context='FACES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    bm.normal_update()
    for v in bm.verts: v.co -= v.normal * .003
    bm.to_mesh(seat.data); bm.free(); seat.data.update()
    for uv in list(seat.data.uv_layers): seat.data.uv_layers.remove(uv)
    cloth_uv(seat)
    return leg_rows


def _hakama_legs(ctx, mat):
    """Wide hakama legs over the leggings: knife pleats down the front, the
    cloth gathered at the shin under the guards."""
    legs, loft, cloth_uv, smooth01 = ctx['legs'], ctx['loft'], ctx['cloth_uv'], ctx['smooth01']
    zs = [.372, .392] + [z for z in legs.ZS if z > .40] + [.80, .84]
    for side in (-1, 1):
        turn = side * .12
        rows = []
        for z in zs:
            billow = .034 * smooth01((z - .372) / .15) - .010 * smooth01((z - .64) / .12)
            depth = .0070 * smooth01((z - .40) / .14)
            row = []
            for i in range(144):
                a = i * TAU / 144
                d = ((a - FRONT - turn + math.pi) % TAU) - math.pi
                pleat = depth * ((d / .26) % 1.0 - .5) if abs(d) < 1.04 else 0.
                p = legs.point(side, z, a, .0055 + billow + pleat)
                if side > 0 and p.x < .006: p.x = .006
                if side < 0 and p.x > -.006: p.x = -.006
                row.append(p)
            rows.append(row)
        cloth_uv(loft('hakama leg', rows, mat, True, .0025))


def _shirt_v_insert(ctx, z_bot, z_top, half_top, mat, offset=.0035):
    """Crisp collared dress-shirt V-plastron on the upper chest."""
    torso, body_panel, on_surface, rim = ctx['torso'], ctx['body_panel'], ctx['on_surface'], ctx['rim']
    half = lambda z: max(.012, half_top * ((z - z_bot) / max(.01, z_top - z_bot)) ** .92)
    grid = body_panel('dress shirt v front', torso, z_top, z_bot, FRONT, half, mat, offset, rows=12, cols=8)
    # Crisp folded dress-shirt collar leaves framing the neck.
    for s in (-1, 1):
        pts = [on_surface(torso, 1.422, FRONT + s * .42, .006)[0],
               on_surface(torso, 1.385, FRONT + s * .22, .007)[0],
               on_surface(torso, 1.400, FRONT + s * .08, .006)[0]]
        rim('shirt collar point', pts, .0042, mat)
    return grid


# ----------------------------------------------------------- outfit builders

def _piped_band(ctx, name, path, width, mat, piping, radius=.0016, thickness=.0028):
    """Flat band along a path on the clothes, its two edges piped."""
    ribbon, rim, outwards = ctx['ribbon'], ctx['rim'], ctx['outwards']
    normals = [outwards(p) for p in path]
    ribbon(name, path, normals, width, mat, thickness)
    edges = []
    for k in (-1, 1):
        edge = []
        for i, (p, n) in enumerate(zip(path, normals)):
            t = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
            edge.append(p + t.cross(n).normalized() * (width / 2 - radius * .4) * k + n * (radius * .6))
        rim(name + ' piping', edge, radius, piping)
        edges.append(edge)
    return edges


def _scholar(ctx, M):
    """Level 3 - Scholar: burgundy academic robe, a gold-edged stole worn round
    the neck, cream collar and cuffs, book satchel and parchment scroll."""
    torso, arms, hem_row, shirt = ctx['torso'], ctx['arms'], ctx['hem_row'], ctx['shirt']
    surface_path, ribbon, contour_point = ctx['surface_path'], ctx['ribbon'], ctx['contour_point']
    on_surface, rim, loft, limb_rings = ctx['on_surface'], ctx['rim'], ctx['loft'], ctx['limb_rings']
    stud, star, facing_box, hem_bands = ctx['stud'], ctx['star'], ctx['facing_box'], ctx['hem_bands']
    flat, outwards = ctx['flat'], ctx['outwards']
    gold, dark = M['scholar-gold'], M['scholar-dark']

    # Cream academic collar V-insert + brass quill brooch.
    _shirt_v_insert(ctx, 1.29, 1.425, .36, M['cream'], .0038)
    p_pin, n_pin = on_surface(torso, 1.31, FRONT, .0105)
    star('scholar quill brooch', p_pin, .011, gold, 4)

    # The stole is one band: up the left front, round the back of the neck,
    # down the right front, so both halves meet behind the collar.
    def front(sign):
        return [on_surface(torso, z, FRONT + sign * .30, .0046)[0] for z in [.585 + (1.33 - .585) * k / 14 for k in range(15)]]
    neck = [(FRONT + .40, 1.372, .0058), (FRONT + .62, 1.402, .0064), (FRONT + .98, 1.420, .0068),
            (.10, 1.428, .0070), (math.pi / 2 - .62, 1.431, .0070), (math.pi / 2, 1.432, .0070)]
    left = [Vector(contour_point(shirt, z, a, off)) for a, z, off in neck]
    right = [Vector(contour_point(shirt, z, math.pi - a, off)) for a, z, off in reversed(neck[:-1])]
    path = hw.spline(front(1) + left + right + list(reversed(front(-1))), per=3)
    _piped_band(ctx, 'scholar academic stole', path, .036, dark, gold, .0017)
    for end in (path[0], path[-1]):
        n = outwards(end)
        side_t = Vector((0, 0, 1)).cross(n).normalized()
        rim('stole gold fringe band', [end - side_t * .017 + n * .001, end + side_t * .017 + n * .001], .0030, gold)
        for k in range(7):
            q = end + side_t * (-.015 + .005 * k) + n * .0012
            rim('stole gold fringe', [q, q + Vector((0, 0, -.022))], .0011, gold)
    # A row of gold buttons down the robe front, between the stole halves.
    for k in range(7):
        p, n = on_surface(torso, 1.27 - k * .085, FRONT, .0042)
        stud('scholar robe button', p, n, .0048, gold)

    # Turned-back cream & gold cuffs.
    for side in ('left', 'right'):
        rings, _a, _f, _o = limb_rings(arms, side, [.82, .89, .96], .0055)
        loft('scholar cuff', [row for _c, row in rings], M['cream'], True, .0025)
        rim('scholar cuff gold trim', rings[0][1], .0024, gold, True)

    # Book satchel hanging from the belt at the hip, and rolled parchment scroll.
    q, n = on_surface(torso, .985, FRONT - 1.02, 0)
    n = flat(n)
    c_bag = q + n * .024
    facing_box('scholar book satchel', c_bag, n, (.082, .038, .078), M['druid-bark'], .008)
    facing_box('scholar satchel flap', c_bag + n * .020 + Vector((0, 0, .016)), n, (.085, .006, .042), dark, .003)
    stud('scholar satchel clasp', c_bag + n * .024, n, .0065, gold)
    sp, sn = on_surface(torso, 1.00, FRONT + .72, .016)
    sn = flat(sn)
    tang = Vector((0, 0, 1)).cross(sn).normalized()
    rim('scholar scroll', [sp - tang * .055, sp + tang * .055], .011, M['cream'])
    rim('scholar scroll ribbon', [sp - tang * .005, sp + tang * .005], .0125, M['pirate-red'])
    hem_bands(torso, hem_row, gold, .035, second=False)


def _tail(ctx, name, pts, normals, w0, w1, mat, notch=.014, thickness=.0022):
    """Flat ribbon tail narrowing from w0 to w1, cut in a swallowtail at its end."""
    rows = []
    for i, (p, n) in enumerate(zip(pts, normals)):
        t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        side = t.cross(n).normalized()
        w = w0 + (w1 - w0) * i / (len(pts) - 1)
        centre = p + n * .0006 - (t * notch if i == len(pts) - 1 else Vector())
        rows.append([p - side * w / 2, centre, p + side * w / 2])
    obj = ctx['loft'](name, rows, mat, False, thickness)
    ctx['cloth_uv'](obj)
    return obj


def _pirate(ctx, M):
    """Level 5 - Pirate: cream poet shirt laced at the collar, a navy captain's
    waistcoat edged with gold braid and brass buttons, a knotted crimson sash
    with flat tails, a leather sword belt and a coin pouch."""
    torso, ribcage, arms = ctx['torso'], ctx['ribcage'], ctx['arms']
    on_surface, rim, loft, limb_rings = ctx['on_surface'], ctx['rim'], ctx['loft'], ctx['limb_rings']
    stud, box, flat, facing_box = ctx['stud'], ctx['box'], ctx['flat'], ctx['facing_box']
    outwards, smooth01, cloth_uv = ctx['outwards'], ctx['smooth01'], ctx['cloth_uv']
    heading_gap = ctx['heading_gap']
    vest, gold, red, leather = M['pirate-vest'], M['scholar-gold'], M['pirate-red'], M['druid-bark']
    off = .0076

    def opening(z):
        """Half opening of the waistcoat front: a deep V over the shirt."""
        return .17 + .34 * smooth01((z - 1.00) / .40)

    def armhole(z):
        """Heading of the armhole edge from the front (or the back) centre."""
        return 1.12 - .44 * smooth01((z - 1.24) / .17)

    def row_at(z, a0, a1, n, o=off):
        return [on_surface(ribcage, z, a0 + (a1 - a0) * i / n, o)[0] for i in range(n + 1)]

    # Body of the waistcoat below the armholes, one piece round the back.
    def settle(rows, passes=3):
        # Cloth lies smoothly over the shirt's small folds: soften each column.
        for _ in range(passes):
            rows = [rows[0]] + [[(a + b * 2 + c) / 4 + outwards(b) * .0004 for a, b, c in zip(rows[j - 1], rows[j], rows[j + 1])]
                                for j in range(1, len(rows) - 1)] + [rows[-1]]
        return rows

    low_zs = [.800 + (1.240 - .800) * k / 14 for k in range(15)]
    low = settle([row_at(z, FRONT + opening(z), FRONT + TAU - opening(z), 56) for z in low_zs])
    cloth_uv(loft('pirate waistcoat body', low, vest, False, .0026))
    # Fronts and back above the armholes, narrowing to straps at the shoulders.
    up_zs = [1.240 + (1.405 - 1.240) * k / 8 for k in range(9)]
    fronts = {}
    for s in (1, -1):
        rows = []
        for z in up_zs:
            a0, a1 = FRONT + s * opening(z), FRONT + s * armhole(z)
            rows.append(row_at(z, a0, a1, 10))
        cloth_uv(loft('pirate waistcoat upper front', rows if s > 0 else [list(reversed(r)) for r in rows], vest, False, .0026))
        fronts[s] = rows
    back_rows = settle([row_at(z, math.pi / 2 - armhole(z), math.pi / 2 + armhole(z), 28) for z in up_zs])
    cloth_uv(loft('pirate waistcoat upper back', back_rows, vest, False, .0026))
    # Shoulder straps over the trapezius: from each front's top edge to the
    # matching stretch of the back's top edge, laid on the shoulder from above.
    z_top = up_zs[-1]
    for s in (1, -1):
        front_top = fronts[s][-1]
        heads = [opening(z_top) + (armhole(z_top) - opening(z_top)) * i / 10 for i in range(11)]
        back_top = [on_surface(ribcage, z_top, math.pi / 2 - s * h, off)[0] for h in heads]
        rows = [front_top]
        for k in range(1, 8):
            row = []
            for p0, p1 in zip(front_top, back_top):
                q = p0.lerp(p1, k / 8)
                hit = torso.ray_cast(Vector((q.x, q.y, 1.62)), Vector((0, 0, -1)), .30)
                row.append(hit[0] + Vector((0, 0, off)) if hit[0] is not None else q)
            rows.append(row)
        rows.append(back_top)
        cloth_uv(loft('pirate waistcoat shoulder strap', rows if s > 0 else [list(reversed(r)) for r in rows], vest, False, .0026))
    # Gold braid round every edge: the V and the fronts, the hem, the armholes.
    for s in (1, -1):
        idx = 0 if s > 0 else -1
        edge = [row[idx] for row in low] + [row[0] for row in fronts[s][1:]]
        rim('waistcoat gold braid', [p + outwards(p) * .0014 for p in edge], .0030, gold)
        rim('waistcoat armhole braid', [p + outwards(p) * .0012 for p in [row[-1] for row in fronts[s]]], .0022, gold)
        rim('waistcoat armhole braid', [p + outwards(p) * .0012 for p in [row[0 if s > 0 else -1] for row in back_rows]], .0022, gold)
        side_h = 0. if s > 0 else math.pi
        bottom = [p for p in low[-1] if heading_gap(math.atan2(p.y - CY, p.x), side_h) <= math.pi / 2 - armhole(1.24) + .02]
        if len(bottom) > 1:
            rim('waistcoat armhole braid', [p + outwards(p) * .0012 for p in bottom], .0022, gold)
        for k in range(5):
            z = 1.215 - k * .062
            p, n = on_surface(ribcage, z, FRONT + s * (opening(z) + .085), off + .0018)
            stud('pirate brass button', p, n, .0062, gold)
        pz = .885
        a = FRONT + s * (opening(pz) + .30)
        flap = row_at(pz, a - .16, a + .16, 6, off + .0018)
        rim('waistcoat pocket welt', flap, .0024, gold)
    rim('waistcoat hem braid', [p + outwards(p) * .0014 for p in low[0]], .0030, gold)
    # Laced open collar of the poet shirt.
    for k in range(4):
        z = 1.37 - k * .026
        p_l = on_surface(torso, z, FRONT - .14, .005)[0]
        p_r = on_surface(torso, z, FRONT + .14, .005)[0]
        rim('pirate shirt lace', [p_l, p_l.lerp(p_r, .5) + Vector((0, -.004, -.004)), p_r], .0022, leather)
    # Turned-back poet cuffs.
    for side in ('left', 'right'):
        rings, _a, _f, _o = limb_rings(arms, side, [.78, .86, .95], .0075)
        loft('pirate poet cuff', [row for _c, row in rings], M['cream'], True, .0028)
        rim('pirate cuff gold rim', rings[0][1], .0028, gold, True)
    # Crimson sash wound round the waist in soft folds over the waistcoat,
    # under the sword belt: both are measured on the waistcoat itself.
    shoulder_x = ctx['anchor_position']('shoulder_left').x - .012
    over = ctx['surface_tree']([(ctx['top'], lambda c: c.z >= 1.030 and abs(c.x) < shoulder_x), ctx['skirt']]
                               + ctx['mine']('pirate waistcoat'))
    def bridge(row, passes=6):
        """A band pulled round the body bridges steps (the waistcoat's front
        edges) instead of dipping into them: radii only ever grow."""
        z = row[0].z
        radii = [math.hypot(p.x, p.y - CY) for p in row]
        dirs = [Vector((p.x, p.y - CY, 0)).normalized() for p in row]
        n = len(row)
        for _ in range(passes):
            radii = [max(radii[i], (radii[i - 1] + 2 * radii[i] + radii[(i + 1) % n]) / 4) for i in range(n)]
        return [Vector((0, CY, z)) + d * r for d, r in zip(dirs, radii)]
    sash = [bridge([on_surface(over, z, i * TAU / 96, .0056 + .0011 * math.sin(14 * i * TAU / 96 + 9 * z))[0]
                    for i in range(96)]) for z in (.968, .992, 1.018, 1.044, 1.068)]
    cloth_uv(loft('pirate crimson sash', sash, red, True, .0045))
    belt = [bridge([on_surface(over, z, i * TAU / 72, .0112)[0] for i in range(72)]) for z in (1.002, 1.022, 1.042)]
    loft('pirate leather sword belt', belt, leather, True, .0040)
    bp, bn = on_surface(over, 1.022, FRONT, .0155)
    facing_box('pirate brass buckle', bp, bn, (.052, .008, .044), gold, .003)
    facing_box('pirate buckle inset', bp + flat(bn) * .004, bn, (.034, .004, .028), leather, .001)
    # The sash knot on the left hip and its two flat tails.
    kp, kn = on_surface(over, .992, FRONT + 1.02, .0100)
    kn = flat(kn)
    side_t = Vector((0, 0, 1)).cross(kn).normalized()
    loft('pirate sash knot', [[kp + side_t * (.017 * math.cos(t)) * w + Vector((0, 0, .015 * math.sin(t) * w)) + kn * h
                               for t in [i * TAU / 16 for i in range(16)]] for w, h in ((.55, -.002), (1.0, .006), (.80, .013), (.35, .017))],
         red, True)
    for k, (da, drop) in enumerate(((.10, .205), (-.07, .165))):
        pts = []
        for j in range(8):
            t = j / 7
            a = FRONT + 1.02 + da * t
            z = .985 - drop * t
            q = on_surface(over, max(z, .80), a, .0115 + .010 * t)[0]
            pts.append(q if z >= .80 else q + Vector((0, 0, z - .80)))
        _tail(ctx, 'pirate sash tail', pts, [outwards(q) for q in pts], .040, .046, red)
    # Coin pouch on the right hip.
    qp, qn = on_surface(torso, .935, FRONT - 1.00, 0)
    qn = flat(qn)
    facing_box('pirate coin pouch', qp + qn * .024, qn, (.056, .032, .060), leather, .012)
    stud('pirate pouch coin clasp', qp + qn * .041, qn, .0070, gold)
    rim('pirate pouch drawstring', [qp + qn * .024 + Vector((0, 0, .031)) + Vector((0, 0, 1)).cross(qn).normalized() * dx
                                    for dx in (-.022, 0, .022)], .0016, M['cream'])


def _leaf_points(depth, points, phase=0.):
    """Hem cut into pointed leaves: z offset per heading, tips pointing down."""
    def wave(a):
        t = (points * a / TAU + phase) % 1
        return -depth * (1 - abs(2 * t - 1)) ** 1.6
    return wave


def _druid(ctx, M):
    """Level 6 - Druid: moss robe under a two-layer mantle of pointed leaves and
    a hood, a leafy vine embroidered down the front, an emerald amulet on a
    carved wooden disc, a braided vine belt with a golden sickle, and carved
    bark bracers."""
    torso, drape_tree, arms, hem_row, skin = ctx['torso'], ctx['drape_tree'], ctx['arms'], ctx['hem_row'], ctx['skin']
    drape, rim, on_surface, limb_rings = ctx['drape'], ctx['rim'], ctx['on_surface'], ctx['limb_rings']
    loft, stud, dome, hem_bands = ctx['loft'], ctx['stud'], ctx['dome'], ctx['hem_bands']
    hooded, mine, flat, outwards = ctx['hooded'], ctx['mine'], ctx['flat'], ctx['outwards']
    surface_badge, leaf_shape, surface_tree, tag = ctx['surface_badge'], ctx['leaf_shape'], ctx['surface_tree'], ctx['tag']
    leaf, light, bark, gold = M['druid-leaf'], M['druid-leaf-light'], M['druid-bark'], M['scholar-gold']

    # Two layers of leaves over the shoulders: a long moss mantle and a short
    # spring-green one on top, each hem cut into leaf points.
    span = ((-math.pi / 2 + .27, 1.5 * math.pi - .27), (-math.pi / 2 + .25, 1.5 * math.pi - .25))
    mantle = drape('druid leaf mantle', drape_tree, leaf, *span,
                   lambda a: 1.115 - .05 * math.sin(a) + _leaf_points(.042, 15)(a), clearance=.010, flare=.024, n=90, m=14)
    rim('druid mantle leaf edge', mantle[-1], .0022, bark)
    upper_tree = surface_tree(mine('tunic', 'leaf mantle') + [skin], lambda c: c.z > .25 and (c.z > 1.33 or abs(c.x) < .30))
    cape = drape('druid spring leaf capelet', upper_tree, light, *span,
                 lambda a: 1.245 - .03 * math.sin(a) + _leaf_points(.030, 19, .5)(a), clearance=.006, flare=.012, n=114, m=8)
    rim('druid capelet gold edge', cape[-1], .0018, gold)
    for col in (0, -1):
        rim('druid mantle front edge', [row[col] for row in mantle], .0024, bark)
        rim('druid capelet front edge', [row[col] for row in cape], .0020, gold)
    # A gold vein down the middle of each leaf of the short layer.
    n_cols = len(cape[0]) - 1
    for k in range(19):
        a_tip = (k + .5 - .5) / 19 * TAU
        col = min(range(n_cols + 1), key=lambda i: abs(((math.atan2(cape[-1][i].y - CY, cape[-1][i].x) - a_tip + math.pi) % TAU) - math.pi))
        if col in (0, n_cols):
            continue
        vein = [cape[j][col] + outwards(cape[j][col]) * .0011 for j in range(len(cape) - 3, len(cape))]
        rim('druid leaf vein', vein, .0008, gold)
    hooded(mine('tunic', 'mantle', 'capelet') + [skin], leaf, bark, 1.24)

    # Amulet: an emerald set in a carved wooden disc, on a cord round the neck.
    cp, cn = on_surface(torso, 1.262, FRONT, .010)
    cn = flat(cn)
    for s in (-1, 1):
        rim('druid amulet cord', [on_surface(torso, z, FRONT + s * a, .0085)[0] for z, a in ((1.405, .40), (1.36, .30), (1.30, .14))] + [cp + cn * .002 + Vector((0, 0, .016))],
            .0019, bark)
    # A shallow carved disc: a spherical cap 4.4 cm across standing 5 mm proud.
    _d, ring = dome('druid carved wooden disc', cp - cn * .0435, cn, .0485, bark, .47)
    rim('druid disc rim', ring, .0020, gold, True)
    for s in (-1, 1):
        shape = [(s * .005 + x * math.cos(-.9 * s) - z * math.sin(-.9 * s), -.013 + x * math.sin(-.9 * s) + z * math.cos(-.9 * s))
                 for x, z in leaf_shape(.022, .0068)]
        tag(hw.plate('druid amulet leaf', shape, lambda s_, t_: (cp + cn * .0052 + Vector((0, 0, 1)).cross(cn).normalized() * s_
                                                               + Vector((0, 0, t_)), cn), .0014), 'druid amulet leaf', gold)
    tag(hw.gem('druid emerald gem', cp + cn * .0135, cn, .0095, .0090, 8, 1.3, hint=(1, 0, 0)), 'druid emerald gem', M['druid-glow'])

    # A leafy vine embroidered down the robe front.
    stem = [on_surface(torso, z, FRONT + .045 * math.sin((1.18 - z) * 14), .0016)[0] for z in [1.18 - .62 * k / 24 for k in range(25)]]
    rim('druid embroidered vine', stem, .0014, light)
    for k in range(8):
        z = 1.13 - k * .075
        a = FRONT + .045 * math.sin((1.18 - z) * 14)
        s = 1 if k % 2 == 0 else -1
        shape = [(x * math.cos(-1.0 * s) - t * math.sin(-1.0 * s), x * math.sin(-1.0 * s) + t * math.cos(-1.0 * s)) for x, t in leaf_shape(.030, .0085)]
        surface_badge(torso, 'druid embroidered leaf', shape, light, .0012, a, z, .0012)

    # Braided vine belt with wooden beads, and a golden sickle at the hip.
    belt = [on_surface(ctx['ribcage'], 1.035 + .009 * math.sin(i * TAU * 4 / 72), i * TAU / 72, .0118)[0] for i in range(72)]
    rim('druid braided vine belt', belt, .0044, leaf, True)
    rim('druid braided vine twist', [p + Vector((0, 0, .006 * math.cos(i * TAU * 4 / 72))) + outwards(p) * .002 for i, p in enumerate(belt)], .0030, light, True)
    for k in range(0, 72, 9):
        p = belt[k]
        stud('druid wooden bead', p + outwards(p) * .002, outwards(p), .0070, bark)
    hp, hn = on_surface(ctx['ribcage'], .955, FRONT - 1.05, .010)
    hn = flat(hn)
    side_t = Vector((0, 0, 1)).cross(hn).normalized()
    outer = [(.040 * math.cos(t), .040 * math.sin(t)) for t in [-.15 + 2.55 * k / 18 for k in range(19)]]
    inner = [(.012 + .030 * math.cos(t), .004 + .030 * math.sin(t)) for t in [2.35 - 2.35 * k / 18 for k in range(19)]]
    tag(hw.plate('druid golden sickle', outer + inner, lambda s_, t_: (hp + side_t * s_ + Vector((0, 0, t_)) + hn * .010, hn), .0024),
        'druid golden sickle', gold)
    rim('druid sickle handle', [hp + side_t * .039 + hn * .011 + Vector((0, 0, -.004)), hp + side_t * .045 + hn * .012 + Vector((0, 0, -.064))], .0045, bark)
    rim('druid sickle cord', [belt[int((((math.atan2(hp.y - CY, hp.x)) % TAU) / TAU) * 72) % 72], hp + side_t * .040 + hn * .011], .0016, bark)

    # Carved bark bracers with a leaf trim.
    for side in ('left', 'right'):
        rings, _a, _f, _o = limb_rings(arms, side, [.52, .64, .76, .88], .0065)
        loft('druid leather bracer', [row for _c, row in rings], bark, True, .0025)
        for k in (0, -1):
            rim('druid bracer leaf trim', rings[k][1], .0026, leaf, True)
        groove = [rings[k][1][(7 + (2 if k % 2 else -2)) % 28] + (rings[k][1][(7 + (2 if k % 2 else -2)) % 28] - rings[k][0]).normalized() * .0018
                  for k in range(len(rings))]
        rim('druid bracer carving', groove, .0010, gold)
    hem_bands(torso, hem_row, bark, .040)


def _viking(ctx, M):
    """Level 8 - Viking: wolf-fur shoulder pelt, X-baldric with bronze shield boss, fur bracers & leg wraps."""
    torso, drape_tree, arms, legs, hem_row = ctx['torso'], ctx['drape_tree'], ctx['arms'], ctx['legs'], ctx['hem_row']
    drape, rim, on_surface, limb_rings = ctx['drape'], ctx['rim'], ctx['on_surface'], ctx['limb_rings']
    loft, stud, dome, surface_path, ribbon = ctx['loft'], ctx['stud'], ctx['dome'], ctx['surface_path'], ctx['ribbon']
    hem_bands, flat = ctx['hem_bands'], ctx['flat']

    # Thick shaggy taupe-brown wolf-fur shoulder pelt mantle with jagged organic fur hem!
    pelt = drape('viking wolf fur pelt', drape_tree, M['viking-fur'],
                 (-math.pi / 2 + .22, 1.5 * math.pi - .22), (-math.pi / 2 + .20, 1.5 * math.pi - .20),
                 lambda a: 1.18 - .14 * math.sin(a) + .026 * math.cos(14 * a),
                 clearance=.016, flare=.032, n=76, m=12, thickness=.011)
    rim('viking fur ruff', pelt[1], .014, M['viking-fur-dk'])
    rim('viking fur lower tufts', pelt[-1], .009, M['viking-fur-dk'])

    # Heavy criss-cross studded leather chest baldric (X-harness) + round bronze Nordic shield boss!
    for s in (-1, 1):
        pts, nrms = surface_path(torso, 1.35, 1.03, FRONT + s * .62, FRONT - s * .68, .007)
        ribbon('viking leather baldric', pts, nrms, .028, M['druid-bark'], .0040)
        for k in (4, 10, 18):
            stud('viking baldric rivet', pts[k] + nrms[k] * .003, nrms[k], .0045, M['bronze'])
    cp, cn = on_surface(torso, 1.21, FRONT, .012)
    cn = flat(cn)
    _c, ring_edge = dome('viking bronze chest medallion', cp, cn, .030, M['bronze'], .75)
    rim('viking medallion rim', ring_edge, .0032, M['druid-bark'], True)
    stud('viking medallion boss', cp + cn * .018, cn, .0085, M['scholar-gold'])

    # Heavy bronze belt plates around the waist.
    for k in range(8):
        a = k * TAU / 8 + .25
        p, n = on_surface(torso, 1.035, a, .011)
        stud('viking belt plate', p, flat(n), .012, M['bronze'])

    # Fur-rimmed dark-leather Viking forearm bracers!
    for side in ('left', 'right'):
        rings, _a, _f, _o = limb_rings(arms, side, [.48, .62, .76, .90], .0075)
        loft('viking leather bracer', [row for _c, row in rings], M['druid-bark'], True, .0030)
        rim('viking bracer fur rim', rings[0][1], .0095, M['viking-fur'], True)
        rim('viking bracer bronze band', rings[-1][1], .0032, M['bronze'], True)

    # Criss-cross leather Norse calf bindings (`winningas`) over lower legs!
    for side in (-1, 1):
        for z_wrap in (.20, .27, .34, .40):
            w_ring = [legs.point(side, z_wrap, i * TAU / 32, .0065) for i in range(32)]
            rim('viking calf leather wrap', w_ring, .0042, M['druid-bark'], True)
    hem_bands(torso, hem_row, M['bronze'], .034)


# ----------------------------------------------------------- tuxedo tailoring
# The dinner jacket is cut, not painted on the tunic: a satin shawl collar
# rolled from the single button around the neck, a pleated shirt front with
# a turn-down collar and a satin bow tie, and a jacket skirt that hangs
# from the waist and hips and opens below the button. Every piece is measured
# on each hero (front rays on the chest, radial rays around the neck).

TUX_SKIRT_TOP = 1.042   # the skirt edge stays under the shared 1.047 waist line
TUX_HEM = .765
TUX_BUTTON_Z = 1.085
# Left roll line (the satin fold beside the shirt): on the chest as front
# chart points (x, z), then around the neck as (angle from the front, crest z).
TUX_ROLL_CHEST = [(.004, 1.085), (.013, 1.150), (.024, 1.220), (.036, 1.290), (.048, 1.345), (.056, 1.375)]
TUX_ROLL_NECK = [(.95, 1.408), (1.2, 1.428), (math.pi / 2, 1.440), (2.1, 1.445), (2.6, 1.446), (math.pi, 1.446)]
# Round the neck the satin collar falls outward over the shoulders and down
# the back: its angle below the horizontal by angle from the front.
TUX_FALL_ANGLE = [(.6, math.radians(10)), (1.0, math.radians(14)), (1.3, math.radians(16)),
                  (math.pi / 2, math.radians(20)), (2.1, math.radians(38)), (2.6, math.radians(55)),
                  (math.pi, math.radians(60))]
# Shawl width along its length (0 at the button, 1 at the centre back).
TUX_SHAWL_WIDTH = [(0, 0.0), (.04, .012), (.12, .032), (.24, .048), (.34, .055), (.41, .054),
                   (.47, .049), (.53, .043), (.62, .039), (.80, .037), (1, .036)]
# Half opening of the jacket fronts below the button, (z, x) from the button
# down, ending in a rounded corner (radii x, z) that meets the hem.
TUX_FRONT_EDGE = [(.86, .030), (.90, .022), (.95, .014), (1.00, .0085), (1.042, .0055), (1.085, .0040)]
TUX_CORNER = (.060, .085)


def _tx_table(table, s):
    if s <= table[0][0]:
        return table[0][1]
    for (s0, v0), (s1, v1) in zip(table, table[1:]):
        if s <= s1:
            return v0 + (v1 - v0) * (s - s0) / (s1 - s0)
    return table[-1][1]


def _tx_smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def _tx_dir(a):
    return Vector((math.cos(a), math.sin(a), 0))


def _tx_tree(entries):
    """World-space BVH of evaluated meshes, each with an optional face filter:
    a test on the face centre, or a set of face indices."""
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    verts, polys = [], []
    for obj, keep in entries:
        evaluated = obj.evaluated_get(depsgraph)
        data = evaluated.to_mesh()
        base = len(verts)
        verts += [obj.matrix_world @ v.co for v in data.vertices]
        for polygon in data.polygons:
            idx = [base + i for i in polygon.vertices]
            if keep is None or (polygon.index in keep if isinstance(keep, set)
                                else keep(sum((verts[i] for i in idx), Vector()) / len(idx))):
                polys.append(idx)
        evaluated.to_mesh_clear()
    return BVHTree.FromPolygons(verts, polys)


def _tx_waist_torso_faces(obj, below=1.2):
    """Faces of the torso under the armpits (tunic top or skin). There the
    hanging arms are separate pieces, so the torso is the connected part that
    crosses the body's centre: no width threshold to clip the hips."""
    world = obj.matrix_world
    low = {p.index for p in obj.data.polygons if (world @ p.center).z < below}
    by_edge = {}
    for p in obj.data.polygons:
        if p.index in low:
            for key in p.edge_keys:
                by_edge.setdefault(key, []).append(p.index)
    neighbours = {i: set() for i in low}
    for faces in by_edge.values():
        for i in faces:
            neighbours[i].update(faces)
    torso, seen = set(), set()
    for start in low:
        if start in seen:
            continue
        group, stack = {start}, [start]
        seen.add(start)
        while stack:
            for j in neighbours[stack.pop()]:
                if j not in seen:
                    seen.add(j); group.add(j); stack.append(j)
        if any(abs((world @ obj.data.polygons[i].center).x) < .03 for i in group):
            torso |= group
    return torso


def _tx_front(tree, x, z, reach=.5):
    """Surface met by a ray coming straight from the front. The normal is
    measured across the neighbouring centimetre, so offsets never step at
    the facets of the garment underneath."""
    def cast(px, pz):
        hit, n, _i, _d = tree.ray_cast(Vector((px, -reach, pz)), Vector((0, 1, 0)), 2 * reach)
        return hit, n
    p, n = cast(x, z)
    if p is None:
        return None, None
    h = .007
    a, _ = cast(x - h, z)
    b, _ = cast(x + h, z)
    c, _ = cast(x, z - h)
    d, _ = cast(x, z + h)
    if None not in (a, b, c, d):
        m = (b - a).cross(d - c)
        if m.length > 1e-9:
            n = m.normalized()
    return p, (n if n.y <= 0 else -n)


def _tx_front_point(tree, x, z, offset):
    p, n = _tx_front(tree, x, z)
    if p is None:
        raise ValueError(f'tuxedo: no surface in front at x={x:.3f} z={z:.3f}')
    return p + n * offset, n


def _tx_radial(tree, a, z, reach=.4):
    """Radius from the body axis and outward normal of the first surface met
    by a horizontal ray coming from outside at angle a."""
    d = _tx_dir(a)
    o = Vector((0, CY, z))
    hit, n, _i, _d = tree.ray_cast(o + d * reach, -d, reach)
    if hit is None:
        return None, None
    r = (hit - o).dot(d)
    if r < .02:
        return None, None
    return r, (n if n.dot(d) >= 0 else -n)


def _tx_nearest(tree, p, h=.007):
    """Closest surface point with a normal averaged over its neighbourhood."""
    loc, n, _i, _d = tree.find_nearest(p)
    if loc is None:
        return None, None
    out = Vector((loc.x, loc.y - CY, .12))
    n = n if n.dot(out) >= 0 else -n
    t1 = n.orthogonal().normalized()
    t2 = n.cross(t1).normalized()
    acc = Vector(n)
    for step in (t1 * h, -t1 * h, t2 * h, -t2 * h):
        _l, m, _j, _e = tree.find_nearest(loc + step)
        if m is not None:
            acc += m if m.dot(n) > 0 else -m
    return loc, acc.normalized()


def _tx_resample(points, count):
    """Smooth Catmull-Rom curve through `points`, resampled evenly by length."""
    pts = [Vector(p) for p in points]
    dense = []
    for j in range(len(pts) - 1):
        p0, p1, p2, p3 = pts[max(0, j - 1)], pts[j], pts[j + 1], pts[min(len(pts) - 1, j + 2)]
        for k in range(16):
            t = k / 16
            dense.append(.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                               + (-p0 + 3 * p1 - 3 * p2 + p3) * t * t * t))
    dense.append(pts[-1])
    acc = [0.0]
    for a, b in zip(dense, dense[1:]):
        acc.append(acc[-1] + (b - a).length)
    out, j = [], 0
    for k in range(count):
        target = acc[-1] * k / (count - 1)
        while j < len(acc) - 2 and acc[j + 1] < target:
            j += 1
        seg = acc[j + 1] - acc[j]
        out.append(dense[j].lerp(dense[j + 1], 0 if seg <= 0 else (target - acc[j]) / seg))
    return out


def _tx_slab(ctx, name, rows, mat, thickness, bevel=None):
    """Lofted cloth with a real, evenly rounded thickness."""
    obj = ctx['loft'](name, rows, mat)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bm.to_mesh(obj.data)
    bm.free()
    solid = obj.modifiers.new('Tailored thickness', 'SOLIDIFY')
    solid.thickness = thickness
    solid.offset = 0.0
    if bevel:
        edge = obj.modifiers.new('Pressed rounded edge', 'BEVEL')
        edge.width = bevel
        edge.segments = 3
        edge.limit_method = 'ANGLE'
        edge.angle_limit = math.radians(50)
    obj.modifiers.new('Weighted normals', 'WEIGHTED_NORMAL')
    return obj


def _tx_rim(ctx, name, points, radius, mat, closed=False, resolution=1):
    """Rounded piping along densely sampled points, without the default
    5-step curve subdivision that only adds triangles here."""
    obj = ctx['rim'](name, points, radius, mat, closed)
    obj.data.resolution_u = resolution
    return obj


def _tx_replace_mesh(obj, rows):
    """Rebuild an existing garment's geometry from rows (bottom to top, columns
    turning anticlockwise), keeping the object, its tags and modifiers."""
    n = len(rows[0])
    bm = bmesh.new()
    vs = [[bm.verts.new(tuple(p)) for p in row] for row in rows]
    for j in range(len(rows) - 1):
        for i in range(n - 1):
            bm.faces.new((vs[j][i], vs[j][i + 1], vs[j + 1][i + 1], vs[j + 1][i])).smooth = True
    bm.to_mesh(obj.data)
    bm.free()
    for uv in list(obj.data.uv_layers):
        obj.data.uv_layers.remove(uv)
    obj.data.update()


def _tx_front_edge_x(z):
    """Half opening of the jacket fronts at height z, below the button."""
    z0, x0 = TUX_FRONT_EDGE[0]
    if z >= z0:
        return _tx_table(TUX_FRONT_EDGE, z)
    rx, rz = TUX_CORNER
    t = min(1.0, (z0 - z) / rz)
    return x0 + rx * (1 - math.sqrt(max(0.0, 1 - t * t)))


TUX_WEAVE_SCALE = 2.2      # finer weave than the tunics: a dinner jacket wool
TUX_WEAVE_STRENGTH = .16


def _tx_one_cloth(ctx, top, skirt):
    """Jacket top and skirt read as one cloth across the waist: the same
    world-space woven mapping (the top drops the source tunic's UVs, which no
    tuxedo texture uses), a finer and subtler weave, and the skirt's waist
    band shaded with the top's own normals so no ledge line shows."""
    for obj in (top, skirt):
        for uv in list(obj.data.uv_layers):
            obj.data.uv_layers.remove(uv)
        ctx['cloth_uv'](obj)
        for loop in obj.data.uv_layers[0].data:
            loop.uv = (loop.uv.x * TUX_WEAVE_SCALE, loop.uv.y * TUX_WEAVE_SCALE)
    tree = ctx['cloth'].node_tree
    for node in tree.nodes:
        if node.type == 'NORMAL_MAP':
            node.inputs['Strength'].default_value = TUX_WEAVE_STRENGTH
    group = skirt.vertex_groups.new(name='tuxedo waist shading')
    for v in skirt.data.vertices:
        z = (skirt.matrix_world @ v.co).z
        weight = _tx_smooth((z - 1.0) / (TUX_SKIRT_TOP - 1.0))
        if weight > 0:
            group.add([v.index], weight, 'REPLACE')
    transfer = skirt.modifiers.new('Waist shaded like the jacket top', 'DATA_TRANSFER')
    transfer.object = top
    transfer.use_loop_data = True
    transfer.data_types_loops = {'CUSTOM_NORMAL'}
    transfer.loop_mapping = 'POLYINTERP_NEAREST'
    transfer.vertex_group = group.name


def _tx_arm_rings(ctx, tree, side, ts, offset, span, n=28):
    """Rings round the forearm like limb_rings, each clearing the sleeve over
    the whole span: a cuff is a straight tube, not a cast of the sleeve."""
    a, b = ctx['anchor_position'](f'elbow_{side}'), ctx['anchor_position'](f'wrist_{side}')
    axis = (b - a).normalized()
    forward = Vector((0, -1, 0))
    forward = (forward - axis * forward.dot(axis)).normalized()
    outward = axis.cross(forward).normalized()
    if outward.x * (1 if side == 'left' else -1) < 0:
        outward = -outward
    dirs = [forward * math.cos(k * TAU / n) + outward * math.sin(k * TAU / n) for k in range(n)]
    reach = [0.0] * n
    for j in range(9):
        c = a.lerp(b, span[0] + (span[1] - span[0]) * j / 8)
        for k, d in enumerate(dirs):
            hit, _n, _i, dist = tree.ray_cast(c, d, .12)
            if hit is not None:
                reach[k] = max(reach[k], dist)
    known = [r for r in reach if r > 0]
    reach = [r if r > 0 else max(known) for r in reach]
    for _ in range(2):
        reach = [max(reach[k], (reach[k - 1] + 2 * reach[k] + reach[(k + 1) % n]) / 4) for k in range(n)]
    rows = [(a.lerp(b, t), [a.lerp(b, t) + d * (r + offset) for d, r in zip(dirs, reach)]) for t in ts]
    return rows, axis, forward, outward


def _tuxedo(ctx, M):
    """Level 9 - Tuxedo: dinner jacket with a satin shawl collar and one
    satin button, pleated white shirt with onyx studs and a turn-down collar,
    black satin bow tie, satin-jetted pockets, pocket square and striped
    trousers."""
    arms, mine, skin = ctx['arms'], ctx['mine'], ctx['skin']
    jacket = arms   # BVH of the jacket top: body and sleeves
    rim, loft, limb_rings, stud = ctx['rim'], ctx['loft'], ctx['limb_rings'], ctx['stud']
    cloth = ctx['cloth']
    satin, shirt_mat, tie_mat = M['tux-satin'], M['tux-shirt'], M['tux-tie']
    top = mine('long-sleeve tunic')[0]
    skirt = mine('tunic skirt')[0]

    # --- Trousers: straight legs, satin side stripes and a pressed front crease.
    leg_rows = _straight_dress_trousers(ctx, M['tux-black'], stripe_mat=satin)
    for rows in leg_rows.values():
        crease = []
        for row in rows:
            p = row[36]
            if not .13 <= p.z <= TUX_HEM - .01:
                continue
            centre = sum(row, Vector()) / len(row)
            crease.append(p + Vector((p.x - centre.x, p.y - centre.y, 0)).normalized() * .0006)
        _tx_rim(ctx, 'tuxedo pressed trouser crease', crease, .0013, M['tux-black'], resolution=2)

    # --- Jacket skirt: the generic tunic skirt is rebuilt in place (same
    # object, name and waist contract). It hangs from the waist and hips,
    # never hugging the hollows, and opens below the button.
    skin_torso = _tx_waist_torso_faces(skin)
    body = _tx_tree([(top, _tx_waist_torso_faces(top)),
                     (ctx['trousers'], lambda c: c.z < 1.0),
                     (skin, skin_torso)])
    n_a, step = 96, .005
    angles = [i * TAU / n_a for i in range(n_a)]
    zs_env = [TUX_SKIRT_TOP + .004 - k * step for k in range(int((TUX_SKIRT_TOP - TUX_HEM + .014) / step) + 1)]
    raw = []
    running = [0.0] * n_a
    for z in zs_env:
        row = []
        for i, a in enumerate(angles):
            r, _n = _tx_radial(body, a, z)
            if r:
                running[i] = max(running[i], r)
            row.append(running[i])
        raw.append(row)
    for row in raw:
        known = [r for r in row if r > 0]
        mean = sum(known) / len(known)
        for i, r in enumerate(row):
            if r <= 0:
                row[i] = mean
    # Rays can slip past a thin skin rim at the waist: its vertices also
    # count, for their own height and everything the skirt hangs below it.
    torso_verts = {i for f in skin_torso for i in skin.data.polygons[f].vertices}
    for vi in torso_verts:
        q = skin.matrix_world @ skin.data.vertices[vi].co
        if not TUX_HEM - .01 < q.z < zs_env[0]:
            continue
        r = math.hypot(q.x, q.y - CY)
        i = int(round((math.atan2(q.y - CY, q.x) % TAU) / TAU * n_a)) % n_a
        for j in range(max(0, int((zs_env[0] - q.z) / step)), len(zs_env)):
            for di in (-1, 0, 1):
                raw[j][(i + di) % n_a] = max(raw[j][(i + di) % n_a], r)
    env = [list(row) for row in raw]
    for _ in range(3):   # cloth bridges hollows, it never sinks into them
        env = [[max(row[i], (row[i - 1] + 2 * row[i] + row[(i + 1) % n_a]) / 4) for i in range(n_a)] for row in env]
    for _ in range(8):   # and rounds the turn from the waist into the hang
        env = [env[0]] + [[max(env[j][i], (env[j - 1][i] + 2 * env[j][i] + env[j + 1][i]) / 4) for i in range(n_a)]
                          for j in range(1, len(env) - 1)] + [env[-1]]

    def sample(grid, a, z):
        fa = (a % TAU) / TAU * n_a
        i0, ta = int(fa) % n_a, fa - int(fa)
        i1 = (i0 + 1) % n_a
        fz = (zs_env[0] - z) / step
        j0 = max(0, min(len(zs_env) - 2, int(fz)))
        tz = max(0.0, min(1.0, fz - j0))
        upper = grid[j0][i0] * (1 - ta) + grid[j0][i1] * ta
        lower = grid[j0 + 1][i0] * (1 - ta) + grid[j0 + 1][i1] * ta
        return upper * (1 - tz) + lower * tz

    def skirt_r(a, z):
        """On the jacket at the waist (no ledge), then hanging free with ease."""
        exact = sample(raw, a, z) + (.0005 if z >= 1.03 else .0015)
        if z >= 1.03:
            rr, _n = _tx_radial(body, a, z)
            if rr:
                exact = max(exact, rr + .0005)
        hung = sample(env, a, z) + .0005 + .0065 * _tx_smooth((TUX_SKIRT_TOP - z) / .14)
        return max(exact, exact + (hung - exact) * _tx_smooth((TUX_SKIRT_TOP - z) / .05))

    # Shirt collar pieces only measure the neck and the jacket's neckline,
    # never the shoulder tops a horizontal ray would graze.
    near_neck = lambda c: c.z > 1.36 and math.hypot(c.x, c.y - CY) < .088
    collar = _tx_tree([(top, near_neck), (skin, near_neck)])

    # --- Shirt collar: a band all round the neck, clear of the jacket collar
    # and the neck skin, then the turn-down leaves with their two points.
    def collar_heights(delta):
        return 1.447 + .009 * _tx_smooth(delta / 1.6), 1.398 + .030 * _tx_smooth(delta / 1.8)

    def front_delta(a):
        return abs(((a - FRONT + math.pi) % TAU) - math.pi)

    band_cache = {}

    def band_radius(a, z=None):
        """Collar band radius: hugging the neck, never inside the jacket top's
        neckline below it. Without z, the radius at the band's upper edge."""
        fold, low = collar_heights(front_delta(a))
        z = fold - .006 if z is None else max(low, min(fold, z))
        key = (round(a % TAU, 5), round(z, 4))
        if key not in band_cache:
            radii = [_tx_radial(collar, a, zz)[0] for zz in (z, min(fold, z + .006), min(fold, z + .012))]
            band_cache[key] = max(r for r in radii if r) + .0045
        return band_cache[key]

    band_rows = []
    for k in range(5):
        row = []
        for i in range(72):
            a = FRONT + i * TAU / 72
            fold, low = collar_heights(front_delta(a))
            z = low + (fold - .002 - low) * k / 4
            row.append(Vector((0, CY, z)) + _tx_dir(a) * band_radius(a, z))
        band_rows.append(row)
    loft('tuxedo shirt collar band', band_rows, shirt_mat, True, .0012)

    eps, d_point = .20, .50

    def leaf_bottom(delta):
        fold, _low = collar_heights(delta)
        if delta <= d_point:
            t = (delta - eps) / (d_point - eps)
            return (fold - .007) + (1.373 - (fold - .007)) * t ** .85
        if delta <= d_point + .45:
            return 1.373 + (1.427 - 1.373) * _tx_smooth((delta - d_point) / .45)
        return 1.427 + .005 * _tx_smooth((delta - d_point - .45) / 1.2)

    def leaf_radius(a, z, v):
        # A turn-down leaf hangs from the band's top edge: it does not follow
        # the band's lower flare, except where it lies on the shirt front.
        r = band_radius(a) + .0022 + .002 * v
        sr, sn = _tx_radial(collar, a, z)
        if sr is not None:
            r = max(r, sr + .0048 / max(.3, Vector((sn.x, sn.y, 0)).length))
        return r

    def shirt_outer(a, z):
        """Outer radius of the shirt collar (band and leaf) at (a, z), 0 off it."""
        d = front_delta(a)
        fold, low = collar_heights(d)
        if z > fold + .002 or z < low - .002:
            return 0.0
        bottom = leaf_bottom(d) if d >= eps else fold
        if bottom - .002 <= z <= fold + .002:
            v = max(0.0, min(1.0, (fold - z) / max(.004, fold - bottom)))
            return leaf_radius(a, z, v) + .0008
        return band_radius(a, z) + .0006

    deltas = ([eps + (d_point - eps) * k / 10 for k in range(10)]
              + [d_point + (math.pi - d_point) * (k / 22) ** 1.25 for k in range(23)])
    cols = [(FRONT - d, d) for d in deltas] + [(FRONT + d, d) for d in reversed(deltas[:-1])]
    leaf_rows = []
    for v in (0, .25, .5, .75, 1.0):
        row = []
        for a, d in cols:
            fold, _low = collar_heights(d)
            z = fold + (leaf_bottom(d) - fold) * v
            row.append(Vector((0, CY, z)) + _tx_dir(a) * leaf_radius(a, z, v))
        leaf_rows.append(row)
    _tx_slab(ctx, 'tuxedo shirt turn-down collar', leaf_rows, shirt_mat, .0016)

    # --- Shirt front, visible between the satin rolls and tucked under them.
    def roll_x(z):
        return _tx_table([(zz, xx) for xx, zz in TUX_ROLL_CHEST], z)

    front_rows = []
    for k in range(31):
        z = 1.092 + (1.428 - 1.092) * k / 30
        h = roll_x(min(z, 1.375)) + .004 + .012 * _tx_smooth((z - 1.095) / .06)
        front_rows.append([_tx_front_point(jacket, -h + 2 * h * i / 12, z, .0025)[0] for i in range(13)])
    loft('tuxedo shirt front', front_rows, shirt_mat)

    # --- Pleated bib: fine pleats down each side and three onyx studs.
    for side in (-1, 1):
        for x in (.011, .019, .027):
            zs = [1.20 + (1.372 - 1.20) * k / 12 for k in range(13)]
            pts = [_tx_front_point(jacket, side * x, z, .0036)[0] for z in zs if roll_x(min(z, 1.375)) > x + .006]
            if len(pts) > 2:
                _tx_rim(ctx, 'tuxedo shirt bib pleat', pts, .0010, shirt_mat, resolution=2)
    for z in (1.358, 1.312, 1.266):
        sp, sn = _tx_front_point(jacket, 0.0, z, .0034)
        stud('tuxedo onyx shirt stud', sp, sn, .0030, tie_mat)

    # --- Black satin bow tie on the collar band: two butterfly wings pinched
    # by a knot, puffed in front and flat against the collar behind.
    k_z = collar_heights(0)[0] - .021
    y_back = CY - band_radius(FRONT, k_z) - .0030

    def wing_ring(x, half, puff, n=18):
        ring = []
        for i in range(n):
            th = i * TAU / n
            s_th = math.sin(th)
            y = y_back - puff * s_th if s_th >= 0 else y_back - .0012 * s_th
            ring.append(Vector((x, y, k_z + half * math.cos(th))))
        return ring

    for side in (-1, 1):
        rings = []
        for k in range(15):
            t = k / 14
            half = (.0072 + .0118 * math.sin(min(1.0, t / .78) * math.pi / 2)) * math.sqrt(max(.04, 1 - max(0.0, (t - .86) / .14) ** 2))
            puff = .0040 + .0042 * math.sin(math.pi * min(1.0, t * 1.1))
            rings.append(wing_ring(side * (.0058 + .0405 * t), half, puff))
        tip = Vector((side * .0475, y_back - .0018, k_z))
        rings.append([tip] * len(rings[0]))
        wing = loft('tuxedo satin bow tie wing', rings if side > 0 else [list(reversed(r)) for r in rings], tie_mat, True)
        bm = bmesh.new()
        bm.from_mesh(wing.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
        bm.to_mesh(wing.data)
        bm.free()
    loft('tuxedo satin bow tie knot', [wing_ring(x, .0088, .0074) for x in (-.0068, -.0034, 0.0, .0034, .0068)],
         tie_mat, True, .0012)

    # --- Satin shawl collar: one roll from the button, round the neck and
    # back down; it lies on the chest and falls over the collar at the back.
    def shawl_half(side):
        ctrl = []
        for x, z in TUX_ROLL_CHEST:
            t = (z - 1.085) / (1.375 - 1.085)
            ctrl.append(_tx_front_point(jacket, side * x, z, .0065 + .0050 * t)[0])
        junction = ctrl[-1].copy()
        for delta, z in TUX_ROLL_NECK:
            a = FRONT + side * delta
            r = max(shirt_outer(a, z + dz) for dz in (-.015, -.008, 0, .006, .012)) + .006
            sr, sn = _tx_radial(collar, a, z)
            if sr is not None:
                r = max(r, sr + .011 / max(.3, Vector((sn.x, sn.y, 0)).length))
            ctrl.append(Vector((0, CY, z)) + _tx_dir(a) * r)
        crest = _tx_resample(ctrl, 56)
        last = len(crest) - 1
        s_neck = min(range(len(crest)), key=lambda k: (crest[k] - junction).length) / last
        stations = []
        for k, c in enumerate(crest):
            s = k / last
            t = (crest[min(k + 1, last)] - crest[max(k - 1, 0)]).normalized()
            stand = _tx_smooth((s - s_neck + .03) / .18)
            _loc, n = _tx_nearest(jacket, c)
            radial = Vector((c.x, c.y - CY, 0)).normalized()
            fall = (t.cross(n) * side).normalized()
            if stand > 0:   # round the neck: out over the shoulders, down the back
                theta = _tx_table(TUX_FALL_ANGLE, front_delta(math.atan2(c.y - CY, c.x)))
                hung = radial * math.cos(theta) - Vector((0, 0, 1)) * math.sin(theta)
                fall = fall.lerp(hung, stand).normalized()
                n = n.lerp(radial, stand).normalized()
            lift = (.0065 + .0050 * min(1.0, s / max(s_neck, 1e-3))) * (1 - stand) + .0095 * stand
            stations.append([c, n, fall, max(.0015, _tx_table(TUX_SHAWL_WIDTH, s)), stand, lift])
        for _ in range(4):   # the fall turns gently from the chest to the neck
            prev = [st[2].copy() for st in stations]
            for k in range(1, last):
                stations[k][2] = (prev[k - 1] + 2 * prev[k] + prev[k + 1]).normalized()
        rows = []
        for c, n, fall, width, stand, lift in stations:
            u_d = .02 + .40 * stand
            row = []
            for i in range(10):
                u = (i / 9) ** 1.15
                free = c + fall * (width * u)
                loc, nn = _tx_nearest(jacket, free)
                lying = loc + nn * (lift + (.0052 - lift) * _tx_smooth(u / .85))
                row.append(free.lerp(lying, _tx_smooth(u / u_d)))
            rows.append(row)
        for _ in range(3):   # smooth along the collar, then clear the shirt collar
            rows = [rows[0]] + [[(rows[k - 1][i] + rows[k][i] * 2 + rows[k + 1][i]) / 4 for i in range(10)]
                                for k in range(1, last)] + [rows[-1]]
        for row in rows:
            for i, p in enumerate(row):
                a = math.atan2(p.y - CY, p.x)
                need = shirt_outer(a, p.z)
                if need and Vector((p.x, p.y - CY, 0)).length < need + .0035:
                    row[i] = Vector((0, CY, p.z)) + _tx_dir(a) * (need + .0035)
        rolls, edges = [], []
        for row, (_c, n, fall, _w, _s, _l) in zip(rows, stations):
            rolls.append(row[0] - n * .0020 - fall * .0012)
            _loc, edge_n = _tx_nearest(jacket, row[-1])
            edges.append(row[-1] - edge_n * .0011 + fall * .0003)
        return rows, rolls, edges

    right_rows, right_roll, right_edge = shawl_half(-1)
    left_rows, left_roll, left_edge = shawl_half(1)
    _tx_slab(ctx, 'tuxedo satin shawl collar', right_rows + list(reversed(left_rows[:-1])), satin, .0026, .0010)
    _tx_rim(ctx, 'tuxedo satin shawl roll', right_roll + list(reversed(left_roll[:-1])), .0036, satin)
    _tx_rim(ctx, 'tuxedo satin shawl edge', right_edge + list(reversed(left_edge[:-1])), .0012, satin)
    bp, bn = _tx_front_point(jacket, 0.0, TUX_BUTTON_Z - .002, .0105)
    stud('tuxedo satin covered button', bp, bn, .0068, satin)

    skirt_zs = [TUX_HEM, .766, .769, .775, .783, .794, .808, .825, .845, .865, .89, .915, .94, .965, .99,
                1.01, 1.025, 1.034, TUX_SKIRT_TOP]
    n_cols = 80
    skirt_rows = []
    for z in skirt_zs:
        de = math.asin(min(.95, _tx_front_edge_x(z) / max(.05, skirt_r(FRONT, z))))
        row = []
        for i in range(n_cols):
            a = FRONT + de + (TAU - 2 * de) * i / (n_cols - 1)
            row.append(Vector((0, CY, z)) + _tx_dir(a) * skirt_r(a, z))
        skirt_rows.append(row)
    _tx_replace_mesh(skirt, skirt_rows)
    _tx_one_cloth(ctx, top, skirt)
    skirt['tuxedo_cut'] = 'jacket skirt open below the button, hung from waist and hips'

    # Finished jacket edges: from the button down each front, round the
    # corner and along the hem to the centre back.
    for side, col, half in ((1, 0, range(0, n_cols // 2 + 1)), (-1, -1, range(n_cols - 1, n_cols // 2 - 1, -1))):
        edge = []
        for k in range(6):
            z = TUX_BUTTON_Z - (TUX_BUTTON_Z - TUX_SKIRT_TOP - .006) * k / 5
            edge.append(_tx_front_point(jacket, side * _tx_front_edge_x(z), z, .0018)[0])
        for row in reversed(skirt_rows[:-2]):
            p = row[col]
            edge.append(p - _tx_dir(math.atan2(p.y - CY, p.x)) * .0012)
        for i in list(half)[1:]:
            p = skirt_rows[0][i]
            edge.append(p - _tx_dir(math.atan2(p.y - CY, p.x)) * .0012)
        _tx_rim(ctx, 'tuxedo jacket front and hem edge', edge, .0018, cloth)

    def skirt_point(a, z, off):
        return Vector((0, CY, z)) + _tx_dir(a) * (skirt_r(a, z) + off)

    # Centre back seam, from under the collar to the hem.
    seam = [Vector((0, CY, z)) + _tx_dir(math.pi / 2) * (_tx_radial(jacket, math.pi / 2, z)[0] + .0006)
            for z in [1.405 - (1.405 - TUX_SKIRT_TOP - .004) * k / 14 for k in range(15)]]
    seam += [skirt_point(math.pi / 2, z, .0006) for z in [TUX_SKIRT_TOP - .006 - (TUX_SKIRT_TOP - .006 - TUX_HEM - .004) * k / 10
                                                          for k in range(11)]]
    _tx_rim(ctx, 'tuxedo centre back seam', seam, .0009, cloth, resolution=2)

    # Satin-jetted hip pockets.
    for side in (1, -1):
        for dz in (.0026, -.0026):
            _tx_rim(ctx, 'tuxedo satin jetted pocket', [skirt_point(FRONT + side * (.42 + .48 * k / 6), .915 + dz, .0011)
                                                        for k in range(7)], .0018, satin, resolution=3)

    # High-waisted trouser front and satin waistband, seen where the jacket opens.
    trouser_r = [_tx_radial(body, a, .885)[0] for a in angles]
    waist_r = [_tx_radial(body, a, 1.035)[0] for a in angles]
    for values in (trouser_r, waist_r):
        known = [r for r in values if r]
        for i, r in enumerate(values):
            if not r:
                values[i] = sum(known) / len(known)

    def fill_r(i, z):
        t = _tx_smooth((z - .885) / (1.036 - .885))
        return min((trouser_r[i] + .001) * (1 - t) + (waist_r[i] - .0022) * t, skirt_r(angles[i], z) - .0025)

    fill_rows = [[Vector((0, CY, z)) + _tx_dir(a) * fill_r(i, z) for i, a in enumerate(angles)]
                 for z in (.885, .92, .955, .99, 1.015, 1.036)]
    loft('tuxedo high-waisted trouser front', fill_rows, M['tux-black'], True)
    band = [[Vector((0, CY, z)) + _tx_dir(a) * (fill_r(i, z) + .0011) for i, a in enumerate(angles)]
            for z in (1.006, 1.018, 1.030)]
    loft('tuxedo satin trouser waistband', band, satin, True, .0012)

    # Breast welt pocket with a two-point white silk square.
    wx0, wx1, wz = .094, .134, 1.236
    welt = [[_tx_front_point(jacket, wx0 + (wx1 - wx0) * i / 6, wz + .010 * v + .006 * i / 6, .0024)[0]
             for i in range(7)] for v in (0, 1)]
    _tx_slab(ctx, 'tuxedo breast welt pocket', welt, cloth, .0018, .0006)

    def peaks(f):
        return .016 * max(0.0, 1 - abs(f - .30) / .22) + .013 * max(0.0, 1 - abs(f - .68) / .22)

    square = []
    for v in (0, .5, 1):
        row = []
        for i in range(13):
            f = i / 12
            x = wx0 + .004 + (wx1 - wx0 - .010) * f
            z = wz + .006 + .006 * f + (.004 + peaks(f)) * v
            row.append(_tx_front_point(jacket, x, z, .0018)[0])
        square.append(row)
    _tx_slab(ctx, 'tuxedo white silk pocket square', square, M['tux-silk'], .0014)

    # Sleeves: finished jacket cuff, white shirt cuff with a gold cufflink,
    # and three satin buttons.
    for side in ('left', 'right'):
        rings, _axis, _fwd, outward = _tx_arm_rings(ctx, arms, side, [.845, .872, .898], .0048, (.83, 1.0))
        loft('tuxedo jacket sleeve end', [row for _c, row in rings], cloth, True, .0022)
        _tx_rim(ctx, 'tuxedo jacket sleeve edge', rings[-1][1], .0017, cloth, True, 2)
        cuff, _a, _f, _o = _tx_arm_rings(ctx, arms, side, [.898, .935, .97], .0026, (.83, 1.0))
        loft('tuxedo shirt cuff', [row for _c, row in cuff], shirt_mat, True, .0016)
        _tx_rim(ctx, 'tuxedo shirt cuff edge', cuff[-1][1], .0012, shirt_mat, True, 2)
        stud('tuxedo gold cufflink', cuff[1][1][7] + outward * .0025, outward, .0042, M['tux-gold'])
        for t in (.79, .815, .84):
            ring, _a2, _f2, _o2 = limb_rings(arms, side, [t], .0052)
            c, pts = ring[0]
            p = pts[9]
            n = (p - c).normalized()
            stud('tuxedo satin sleeve button', p + n * .0010, n, .0032, satin)


def _samurai(ctx, M):
    """Level 10 - Samurai: a black lacquered dō over an indigo kimono, broad
    sode and kusazuri laced with scarlet silk, a gold mon, an agemaki bow on
    the back, and wide hakama gathered into splinted shin guards."""
    shirt, torso, arms, legs = ctx['shirt'], ctx['torso'], ctx['arms'], ctx['legs']
    rim, ribbon, stud, plate = ctx['rim'], ctx['ribbon'], ctx['stud'], ctx['plate']
    body_plate, plate_badge, outwards = ctx['body_plate'], ctx['plate_badge'], ctx['outwards']
    on_surface, contour_point, limb_rings = ctx['on_surface'], ctx['contour_point'], ctx['limb_rings']
    heading_gap, smooth01, anchor_position = ctx['heading_gap'], ctx['smooth01'], ctx['anchor_position']
    torus, leg_plate = ctx['torus'], ctx['leg_plate']
    black, gold, silk = M['samurai-black'], M['samurai-gold'], M['samurai-silk']

    _hakama_legs(ctx, ctx['cloth'])

    join_parts = ctx['join_parts']

    def cords(name, pts, normal, width=.0075):
        return ribbon(name, pts, [normal(p) for p in pts], width, silk, .0016)

    def cross_knot(name, centre, up, side, normal, size=.0075):
        return [ribbon(name, [(centre - up*size - side*size*k).lerp(centre + up*size + side*size*k, t/3) + normal*.0012
                              for t in range(4)], [normal]*4, .0042, silk, .0016) for k in (-1, 1)]

    # Kimono collar crossed left over right: a white under-collar peeks along
    # the black silk outer collar, from the nape down under the chest plate.
    for sign, under in ((1, False), (-1, True)):
        path = []
        for a, z, off in ((math.pi/2, 1.430, .0058), (math.pi/2-.75, 1.428, .0060), (.05, 1.420, .0066),
                          (FRONT+.62, 1.400, .0070), (FRONT+.34, 1.372, .0076), (FRONT+.10, 1.348, .0082),
                          (FRONT-.06, 1.334, .0086)):
            path.append(Vector(contour_point(shirt, z, a if sign > 0 else math.pi-a, off - (.0014 if under else 0))))
        path = hw.spline(path, per=3)
        ribbon('kimono white under-collar', path, [outwards(p) for p in path], .021, M['cream'], .0018)
        outer = [p + outwards(p)*.0014 + Vector((0, 0, -.0068)) for p in path]
        ribbon('kimono black silk collar', outer, [outwards(p) for p in outer], .025, M['samurai-collar'], .0022)

    # Dō: five lacquered lames, each upper lame lapping over the one below, a
    # chest plate (muna-ita) with the gold mon, and the back plate.
    lames = [(1.046, 1.104), (1.094, 1.152), (1.142, 1.200), (1.190, 1.248), (1.238, 1.300)]
    for centre in (FRONT, math.pi/2):
        for k, (lo, hi) in enumerate(lames):
            top = (lambda a, z=hi, c=centre: z - .034*smooth01((heading_gap(a, c)-.95)/.40)) if k == 4 else (lambda a, z=hi: z)
            rows = body_plate(shirt, 'samurai do lame', black, black, (centre-1.40, centre+1.40), lambda a, z=lo: z, top,
                              .0150+.0017*k, swell=.004, centre=centre, n=40, m=5, kind='lacquered do lame', roll=.0014)
            if k == 0:
                rim('do gold hem', [p + outwards(p)*.0010 for p in rows[0]], .0019, gold)
        top_lo = lambda a: 1.288
        if centre == FRONT:
            top_hi = lambda a: 1.362 - .052*smooth01((heading_gap(a, FRONT)-.35)/.55)
        else:
            top_hi = lambda a: 1.374 - .040*smooth01((heading_gap(a, math.pi/2)-.40)/.50)
        chest = body_plate(shirt, 'samurai muna-ita' if centre == FRONT else 'samurai oshitsuke-no-ita', black, black,
                           (centre-.95, centre+.95), top_lo, top_hi, .0245, swell=.003, centre=centre, n=32, m=6,
                           kind='muna-ita', roll=.0016)
        rim('muna-ita gold edge', [p + outwards(p)*.0012 for p in chest[-1]], .0022, gold)
        if centre == FRONT:
            petals = [(.0175*(.60+.40*abs(math.cos(2.5*t)))*math.sin(t), .0175*(.60+.40*abs(math.cos(2.5*t)))*math.cos(t))
                      for t in [k*TAU/60 for k in range(60)]]
            plate_badge(shirt, 'samurai gold mon', petals, gold, .0018, FRONT, 1.322, top_lo, top_hi, .0245, .003)
    # Watagami: padded shoulder straps over the trapezius, piped in gold.
    for s in (-1, 1):
        pts = [Vector(contour_point(shirt, z, FRONT + s*h, .0270)) for z, h in ((1.340, .58), (1.368, .64), (1.394, .72))]
        for k in range(6):
            hit = torso.ray_cast(Vector((s*.100, -.046 + .078*k/5, 1.62)), Vector((0, 0, -1)), .32)
            if hit[0] is not None: pts.append(hit[0] + Vector((0, 0, .009)))
        pts += [Vector(contour_point(shirt, z, math.pi/2 - s*h, .0270)) for z, h in ((1.394, .72), (1.368, .64), (1.340, .58))]
        path = hw.spline(pts, per=3)
        normals = [(p - Vector((s*.035, CY, 1.30))).normalized() for p in path]
        ribbon('samurai watagami strap', path, normals, .026, black, .0035)
        for k in (-1, 1):
            edge = []
            for i, (p, n) in enumerate(zip(path, normals)):
                t = (path[min(i+1, len(path)-1)] - path[max(i-1, 0)]).normalized()
                edge.append(p + t.cross(n).normalized()*.0125*k + n*.0018)
            rim('watagami gold piping', edge, .0011, gold)
    # Sode: broad laced shoulder guards hanging from a top plate.
    for side in ('left', 'right'):
        s = 1 if side == 'left' else -1
        shoulder, elbow = anchor_position('shoulder_'+side), anchor_position('elbow_'+side)
        down = ((elbow-shoulder).normalized()*.55 + Vector((0, 0, -.45))).normalized()
        out = Vector((s, 0, 0)); out = (out - down*out.dot(down)).normalized()
        across = down.cross(out).normalized()
        hit = arms.ray_cast(shoulder + down*.07, out, .15)
        arm_r = hit[3] if hit[0] is not None else .05
        top = shoulder + out*(arm_r + .017) - down*.018

        def sode(u, v, extra=0., top=top, down=down, out=out, across=across):
            return top + down*(v*.186) + across*(u*.084*(1+.08*v)) + out*(.022*v - .017*u*u + extra)
        bands = [(-.10, .05), (.03, .20), (.18, .35), (.33, .50), (.48, .65), (.63, .80), (.78, .97)]
        lacing = []
        for k, (v0, v1) in enumerate(bands):
            rows = [[sode(2*i/12-1, v0+(v1-v0)*j/3, -.0012*k) for i in range(13)] for j in range(4)]
            plate('samurai sode lame' if k else 'samurai sode kanmuri-ita', rows, black, gold if k in (0, len(bands)-1) else None,
                  'sode lame', .0016, .0028)
            if k == 0: continue
            for u in (-.62, -.22, .22, .62):
                lacing.append(cords('sode silk lacing', [sode(u, v0+(v1-v0)*j/4, -.0012*k + .0021) for j in range(5)], lambda p, out=out: out))
            if k == len(bands)-1:
                for u in (-.42, 0., .42):
                    lacing += cross_knot('sode hishinui knot', sode(u, (v0+v1)/2, -.0012*k + .0021), down, across, out)
        join_parts(lacing)
        # The cord tying the sode to the strap.
        rim('sode hanging cord', [sode(0, -.10, .002), top - down*.020 - out*.004], .0026, silk)
    # Kusazuri: six laced skirts of armour hanging from the dō on cords, three
    # in front and three behind, clear of the sides where the hands hang (a
    # bent weapon arm would otherwise tear the side one along).
    bands = [(1.022, .976), (.984, .936), (.944, .896), (.904, .856), (.864, .806)]
    for c in [centre + k*.95 for centre in (FRONT, math.pi/2) for k in (-1, 0, 1)]:
        def kusazuri(u, z, extra, k, c=c):
            return on_surface(torso, z, c + u*.38*(1+.03*k), .0100 + .0026*k + extra)[0]
        lacing = []
        for k, (z0, z1) in enumerate(bands):
            rows = [[kusazuri(2*i/12-1, z0+(z1-z0)*j/3, 0, k) for i in range(13)] for j in range(4)]
            last = k == len(bands)-1
            plate('samurai kusazuri lame', rows, black, gold if last else None, 'kusazuri lame', .0016, .0028)
            for u in (-.66, -.24, .24, .66):
                lacing.append(cords('kusazuri silk lacing', [kusazuri(u, z0+(z1-z0)*j/4, .0021, k) for j in range(5)], outwards))
            if last:
                p = kusazuri(0, (z0+z1)/2, .0021, k)
                lacing += cross_knot('kusazuri hishinui knot', p, Vector((0, 0, 1)), Vector((0, 0, 1)).cross(outwards(p)).normalized(), outwards(p))
        # The cords hanging the kusazuri from the dō.
        for u in (-.66, -.24, .24, .66):
            a = c + u*.38
            top_p, low_p = on_surface(torso, 1.056, a, .0180)[0], on_surface(torso, 1.012, a, .0116)[0]
            lacing.append(cords('kusazuri hanging cord', [top_p.lerp(low_p, j/3) for j in range(4)], outwards, .0050))
        join_parts(lacing)
    # Agemaki: the scarlet bow knotted to a gold ring on the back.
    p = on_surface(torso, 1.222, math.pi/2, .0265)[0]
    knot = p + Vector((0, .006, 0))
    torus('agemaki gold ring', knot + Vector((0, 0, .022)), Vector((1, 0, 0)), Vector((0, 0, 1)), .0085, .0019, gold)
    rim('agemaki hanging cord', [knot + Vector((0, 0, .014)), knot + Vector((0, 0, .004))], .0030, silk)
    for k in (-1, 1):
        loop = [knot + Vector((k*(.021 - .021*math.cos(t)), .002*math.sin(t), .012*math.sin(t))) for t in [i*TAU/18 for i in range(19)]]
        rim('agemaki bow loop', loop, .0036, silk)
        tail = [knot + Vector((k*.004, .001, -.004)), knot + Vector((k*.012, .004, -.040)), knot + Vector((k*.017, .006, -.082))]
        rim('agemaki bow tail', tail, .0034, silk)
        end = tail[-1]
        rim('agemaki tassel', [end + Vector((0, .001, 0)), end + Vector((0, .002, -.026))], .0062, silk)
        rim('agemaki tassel gold band', [end + Vector((0, .001, .002)), end + Vector((0, .001, -.004))], .0066, gold)
    stud('agemaki knot', knot, Vector((0, 1, 0)), .0075, silk)
    # Kote: splinted guards on the outer forearm, tied with scarlet cords.
    for side in ('left', 'right'):
        rings, _a, _f, _o = limb_rings(arms, side, [.30, .42, .54, .66, .78, .88], .0062)
        keep = [k % 28 for k in range(1, 14)]
        rows = [[row[k] for k in keep] for _c, row in rings]
        plate('samurai kote plate', rows, black, gold, 'kote', .0013, .0026)
        for k in (3, 6, 9):
            rim('kote splint', [row[k] + (row[k]-c).normalized()*.0024 for row, (c, _r) in zip(rows, rings)], .0024, black)
        for t in (0, -1):
            c, ring = rings[t]
            rim('kote silk tie', [q + (q-c).normalized()*.0035 for q in ring], .0024, silk, True)
    # Suneate: lacquered splints over the leggings, a knee plate on top, tied
    # with scarlet cords.
    for s in (-1, 1):
        turn = s*.12
        zs = [.198+(.392-.198)*j/8 for j in range(9)]
        for k in range(-2, 3):
            rows = [[legs.point(s, z, FRONT+turn+k*.31+.13*(2*i/6-1), .0104 + .0016*(2-abs(k))/2) for i in range(7)] for z in zs]
            plate('samurai suneate splint', rows, black, black, 'suneate splint', .0012, .0026)
            rim('suneate splint gold cap', [p + outwards(p)*.0008 for p in rows[-1]], .0013, gold)
        leg_plate(legs, s, 'samurai tateage knee plate', black, gold, [.388+(.448-.388)*j/5 for j in range(6)],
                  lambda z: .95, .0128, turn, bump=lambda z, u: .004*(1-u*u), kind='tateage', roll=.0015)
        for z in (.215, .372):
            rim('suneate silk tie', [legs.point(s, z, i*TAU/36, .0138) for i in range(36)], .0022, silk, True)


def _grand_archmage(ctx, M):
    """Level 12 - Grand Archmage: amethyst robe and rune stoles, a starlit mantle
    whose hem ends in gold-tipped points under a scalloped capelet, a flared high
    collar set with arcane gems, a gold arcane circle on the back, a crystal
    belt clasp with hanging chains, bell sleeves and a starry hem."""
    torso, drape_tree, arms, hem_row, skin = ctx['torso'], ctx['drape_tree'], ctx['arms'], ctx['hem_row'], ctx['skin']
    body_panel, drape, rim, on_surface = ctx['body_panel'], ctx['drape'], ctx['rim'], ctx['on_surface']
    bell_cuffs, hem_bands, stud, loft = ctx['bell_cuffs'], ctx['hem_bands'], ctx['stud'], ctx['loft']
    outline, flat, outwards, smooth01 = ctx['outline'], ctx['flat'], ctx['outwards'], ctx['smooth01']
    surface_badge, star_shape, surface_tree, mine = ctx['surface_badge'], ctx['star_shape'], ctx['surface_tree'], ctx['mine']
    tag, torus = ctx['tag'], ctx['torus']
    deep, glow, gold = M['arch-deep'], M['arch-glow'], M['sov-gold']

    # Rune stoles down the front and back, edged in gold, with glowing runes.
    half = lambda z: .28 + .07 * smooth01((1.0 - z) / .65)
    for cname, ca in (('archmage front stole', FRONT), ('archmage back stole', math.pi / 2)):
        grid = body_panel(cname, torso, 1.37, .24, ca, half, deep, .0038, rows=26, cols=8)
        rim('archmage stole gold border', outline(grid), .0026, gold, True)
        rim('archmage stole inner filigree', [row[1] for row in grid[2:-2]] + [row[-2] for row in reversed(grid[2:-2])], .0011, gold)
        stole = surface_tree(mine(cname))
        for z, r in ((1.12, .018), (.92, .015), (.72, .015), (.52, .015), (.34, .013)):
            surface_badge(stole, 'archmage glowing rune', star_shape(r, 6, .50), glow, .0014, ca, z, .0008)
    # Starlit mantle with pointed, gold-tipped hem, and a scalloped capelet over it.
    span = ((-math.pi / 2 + .26, 1.5 * math.pi - .26), (-math.pi / 2 + .22, 1.5 * math.pi - .22))

    def points(a):
        t = (9 * a / TAU + .5) % 1
        return -.050 * (1 - abs(2 * t - 1)) ** 1.8
    mantle = drape('archmage starlit mantle', drape_tree, deep, *span,
                   lambda a: 1.13 - .11 * math.sin(a) + points(a), clearance=.012, flare=.026, n=90, m=14)
    rim('archmage mantle gold edge', mantle[-1], .0030, gold)
    for col in (0, -1):
        rim('archmage mantle front gold', [row[col] for row in mantle], .0028, gold)
    tips = []
    for i in range(1, len(mantle[-1]) - 1):
        z = mantle[-1][i].z
        if z < mantle[-1][i - 1].z and z <= mantle[-1][i + 1].z:
            tips.append(mantle[-1][i])
    for p in tips:
        stud('archmage mantle gold tip', p + outwards(p) * .002 + Vector((0, 0, -.003)), outwards(p), .0050, gold)
    cap_tree = surface_tree(mine('tunic', 'starlit mantle') + [skin], lambda c: c.z > .25 and (c.z > 1.33 or abs(c.x) < .30))
    capelet = drape('archmage scalloped capelet', cap_tree, M['arch-violet'], *span,
                    lambda a: 1.272 - .035 * math.sin(a) + .010 * math.cos(16 * a), clearance=.006, flare=.012, n=96, m=8)
    rim('archmage capelet gold edge', capelet[-1], .0024, gold)
    for col in (0, -1):
        rim('archmage capelet front gold', [row[col] for row in capelet], .0022, gold)
    # Gold arcane circle and star on the back of the mantle, with stars around.
    back = surface_tree(mine('starlit mantle'))
    zc = 1.112
    ring_pts = []
    for k in range(48):
        t = k * TAU / 48
        ring_pts.append(on_surface(back, zc + .056 * math.sin(t), math.pi / 2 + .056 * math.cos(t) / .175, .0016)[0])
    rim('archmage arcane circle', ring_pts, .0016, gold, True)
    ring_pts = [on_surface(back, zc + .046 * math.sin(k * TAU / 48), math.pi / 2 + .046 * math.cos(k * TAU / 48) / .175, .0016)[0] for k in range(48)]
    rim('archmage arcane inner circle', ring_pts, .0011, gold, True)
    surface_badge(back, 'archmage arcane star', star_shape(.040, 6, .55), gold, .0014, math.pi / 2, zc, .0010, .175)
    surface_badge(back, 'archmage arcane eye', star_shape(.012, 4, .45), glow, .0016, math.pi / 2, zc, .0026, .175)
    for a, z in ((-.46, 1.165), (.46, 1.165), (-.52, 1.06), (.52, 1.06)):
        surface_badge(back, 'archmage mantle star', star_shape(.012, 4, .40), gold, .0012, math.pi / 2 + a, z, .0010, .175)
    # Flared high collar behind the neck, its top cut into three points set
    # with arcane gems.
    rows = []
    for j in range(7):
        v = j / 6
        row = []
        for i in range(31):
            a = (math.pi / 2 - 1.30) + 2.60 * (i / 30.0)
            u = (a - math.pi / 2) / 1.30
            p, n = on_surface(torso, 1.405, a, .012)
            crest = .085 + .022 * (1 - abs(math.sin(1.5 * math.pi * (u + 2 / 3)))) - .030 * u * u
            row.append(Vector((p.x, p.y, 1.405)) + flat(n) * (.040 * v ** 1.6) + Vector((0, 0, crest * v)))
        rows.append(row)
    ctx['cloth_uv'](loft('archmage flared high collar', rows, deep, False, .0045))
    rim('archmage collar gold trim', [p + flat(p - Vector((0, CY, p.z))) * .0012 for p in rows[-1]], .0030, gold)
    for i in (5, 15, 25):
        p = rows[-1][i]
        n = flat(p - Vector((0, CY, p.z)))
        tag(hw.gem('archmage collar gem', p + n * .006 + Vector((0, 0, -.004)), n, .0062, .0060, 8, 1.3, hint=(1, 0, 0)), 'archmage collar gem', glow)
    # Shoulder gems where the capelet closes, and the crystal belt clasp with
    # two short chains of crystals.
    left, right = capelet[3][0], capelet[3][-1]
    for q in (left, right):
        stud('archmage capelet rune clasp', q + outwards(q) * .003, outwards(q), .0110, glow)
    ctx['clasp_chain'](left, right, .016, gold)
    bp, bn = on_surface(torso, 1.035, FRONT, .010)
    bn = flat(bn)
    surface_badge(torso, 'archmage belt plaque', hw.rrect(.050, .038, .010), gold, .0028, FRONT, 1.035, .0080)
    tag(hw.gem('archmage belt crystal', bp + bn * .010, bn, .012, .011, 10, 1.25, hint=(1, 0, 0)), 'archmage belt crystal', glow)
    side_t = Vector((0, 0, 1)).cross(bn).normalized()
    for s in (-1, 1):
        start = bp + side_t * (s * .018) + bn * .006 + Vector((0, 0, -.014))
        prev = start
        for k in range(5):
            q = start + Vector((0, 0, -.010 * (k + 1))) + side_t * (s * .002 * k) + bn * (.0015 * k)
            torus('archmage belt chain link', prev.lerp(q, .5), (q - prev).normalized() * 1.4, bn if k % 2 == 0 else side_t, .0040, .0010, gold, 18, 8)
            prev = q
        tag(hw.gem('archmage hanging crystal', prev + Vector((0, 0, -.008)), bn, .0055, .0055, 6, 1.6, hint=(1, 0, 0)), 'archmage hanging crystal', glow)
    # Bell sleeves banded in gold, and a starry hem between two gold bands.
    bell_cuffs(arms, deep, gold)
    hem_bands(torso, hem_row, gold, .060)
    z_star = max(p.z for p in hem_row) + .030
    for k in range(14):
        surface_badge(torso, 'archmage hem star', star_shape(.010, 4, .40), gold, .0012, k * TAU / 14, z_star, .0014)


def _realm_sovereign(ctx, M):
    """Level 15 - King of Class Odyssey: the gilded tier of the shared plate
    harness (`articulated_armour`) under a floor-length scarlet cape bordered
    with ermine, and an ermine shoulder mantle closed by a gold chain."""
    drape, loft, rim, cloth_uv = ctx['drape'], ctx['loft'], ctx['rim'], ctx['cloth_uv']
    ell, stud, torus, outwards = ctx['ell'], ctx['stud'], ctx['torus'], ctx['outwards']
    drape_tree, radial = ctx['drape_tree'], ctx['radial']
    white, spot, gold = M['ermine-white'], M['ermine-spot'], M['sov-gold']

    def tail(p, lift):
        ell('ermine tail', p + outwards(p)*lift, (.0030, .0030, .0078), spot, 10)

    cape = drape('royal scarlet cape', drape_tree, M['sov-scarlet'],
                 (math.pi/2-.84, math.pi/2+.84), (math.pi/2-1.02, math.pi/2+1.02),
                 lambda a: .20 + .035*(abs(a-math.pi/2)/1.02)**2,
                 z_top=1.415, clearance=.016, flare=.07, n=52, m=24, thickness=.006)
    # Ermine borders lying on the cape: along the hem and down both front edges.
    m, n = len(cape)-1, len(cape[0])-1
    hem = [[cape[m-1][i].lerp(cape[m][i], t) for i in range(n+1)] for t in (.30, .55, .80, 1.0)]
    sides = ([[row[i] for i in range(7)] for row in cape[2:]], [[row[i] for i in range(n-6, n+1)] for row in cape[2:]])
    for name, rows in (('ermine hem border', hem), ('ermine front border', sides[0]), ('ermine front border', sides[1])):
        cloth_uv(loft(name, [[p + outwards(p)*.0045 for p in row] for row in rows], white, False, .0060))
    rim('ermine hem roll', [p + outwards(p)*.0050 for p in cape[m]], .0058, white)
    for column in (0, n):
        rim('ermine edge roll', [row[column] + outwards(row[column])*.0050 for row in cape[2:]], .0052, white)
    for i in range(3, n-2, 5):
        tail(hem[1][i], .0105)
    for j in range(4, m-1, 3):
        for column in (3, n-3):
            tail(cape[j][column], .0105)
    # Ermine shoulder mantle over the pauldrons, closed by a chain of gold links.
    mantle = drape('ermine shoulder mantle', drape_tree, white,
                   (-math.pi/2+.30, 1.5*math.pi-.30), (-math.pi/2+.27, 1.5*math.pi-.27),
                   lambda a: 1.318 - .028*math.sin(a), z_top=1.438, clearance=.015, flare=.016, n=64, m=8, thickness=.010)
    rim('ermine mantle roll', [p + outwards(p)*.004 for p in mantle[-1]], .0075, white)
    for i in range(3, len(mantle[-2])-3, 5):
        tail(mantle[-3][i], .0115)
    a, b = mantle[3][0], mantle[3][-1]
    for q in (a, b):
        stud('mantle gold clasp', q + outwards(q)*.0055, outwards(q), .0105, gold)
    plate_tree = ctx['surface_tree'](ctx['mine']('breastplate', 'gorget'))
    links = 11
    for k in range(links):
        t = (k+.5)/links
        q = a.lerp(b, t)
        z = q.z - .030*math.sin(math.pi*t)
        heading = math.atan2(q.y - CY, q.x)
        d = radial(heading)
        hit = plate_tree.ray_cast(Vector((0, CY, z)) + d*.6, -d, .6)
        centre = (hit[0] if hit[0] is not None else Vector((q.x, q.y, z))) + d*.0085
        tangent = (b - a).normalized()
        side = d if k % 2 == 0 else Vector((0, 0, 1))
        torus('royal chain link', centre, tangent*1.45, side, .0052, .00125, gold, 20, 8)


BUILDERS = {
    'scholar':         _scholar,
    'pirate':          _pirate,
    'druid':           _druid,
    'viking':          _viking,
    'tuxedo':          _tuxedo,
    'samurai':         _samurai,
    'grand-archmage':  _grand_archmage,
    'realm-sovereign': _realm_sovereign,
}


def build(item_id, ctx, materials):
    """Build the authored details of one of the outfits authored here."""
    BUILDERS[item_id](ctx, materials)
