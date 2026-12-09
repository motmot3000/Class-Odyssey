"""Lay long hair over the clothes instead of through them.

A haircut is authored once and fitted to each head, but its long locks fall
onto shoulders and backs that every outfit covers differently. Per character,
the outfits of one back-fit group are measured along the body's own normals
and the hair is lifted just outside the outermost of them. The groups are
the bow quiver's (`backFit` in src/items-3d-model.mjs): `close` over the
snug tops listed in SNUG_BACKS, `cape` over every cape, hood, mantle and
armour. The lifts form one smooth field per cut: they are dilated, then
averaged over neighbouring hair, so a lock moves as a whole and keeps its
volume, and every piece of the cut (shared, per ear shape) moves alike.

`drape_cut` returns the lifted coordinates of each piece for one group;
`split_back_fits` keeps what both groups leave identical in one piece and
ships the rest once per group (`back_fit`).
"""
import math
import re

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

# Long cuts laid over the clothes (none in the shop at the moment).
CUTS = set()
TOP, FULL = 1.585, 1.47   # no lift above TOP, full lift below FULL (m)
MARGIN = .0035            # clearance over the outermost cloth
SKIN_CLEARANCE = .002     # over bare skin
REACH = .16               # furthest cloth looked for along a body normal
MAX_LIFT = .07
VOXEL = .003              # sampling of the hair for the lift field
DILATE, SPREAD = .008, .017


def snug_backs(model_source):
    """SNUG_BACKS as declared in src/items-3d-model.mjs (single source of truth)."""
    found = re.search(r"SNUG_BACKS\s*=\s*new Set\(\[([^\]]*)\]\)", model_source)
    if not found:
        raise ValueError('SNUG_BACKS not found in items-3d-model.mjs')
    return set(re.findall(r"'([^']+)'", found.group(1)))


def mesh_tree(objects, depsgraph):
    verts, faces = [], []
    for obj in objects:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        offset = len(verts)
        verts += [obj.matrix_world @ v.co for v in mesh.vertices]
        faces += [[offset + i for i in p.vertices] for p in mesh.polygons]
        evaluated.to_mesh_clear()
    return BVHTree.FromPolygons(verts, faces) if faces else None


def outermost(tree, origin, direction, reach=REACH):
    """Distance to the last surface `tree` crosses along a ray, or 0."""
    last, travelled, point = 0.0, 0.0, origin
    for _ in range(16):
        hit = tree.ray_cast(point, direction, reach - travelled)
        if hit[0] is None:
            break
        last = (hit[0] - origin).length
        travelled = last + .0004
        point = origin + direction * travelled
        if travelled >= reach:
            break
    return last


def weight(z):
    t = max(0.0, min(1.0, (TOP - z) / (TOP - FULL)))
    return t * t * (3 - 2 * t)


def lift_at(p, skin, cloth):
    """The vector that takes point p just outside the skin and the cloth."""
    w = weight(p.z)
    if w <= 0:
        return Vector()
    q, n, _i, _d = skin.find_nearest(p, .25)
    if q is None or q.z > TOP + .02:
        return Vector()
    height = (p - q).dot(n)
    cover = outermost(cloth, q + n * .0008, n) if cloth else 0.0
    need = (cover + MARGIN - height) if cover else (SKIN_CLEARANCE - height)
    return n * (min(MAX_LIFT, need) * w) if need > 0 else Vector()


def kd_tree(points):
    tree = KDTree(len(points))
    for i, p in enumerate(points):
        tree.insert(p, i)
    tree.balance()
    return tree


class LiftField:
    """Smooth lift field sampled on a voxel grid of the hair."""

    def __init__(self, points, skin, cloth):
        cells = {}
        for p in points:
            if p.z < TOP + .01:
                cells.setdefault((round(p.x / VOXEL), round(p.y / VOXEL), round(p.z / VOXEL)), p)
        self.samples = list(cells.values())
        self.vectors = [Vector() for _ in self.samples]
        if not self.samples:
            self.tree = None
            return
        moved = list(self.samples)
        total = [Vector() for _ in self.samples]
        for _pass in range(3):
            raw = [lift_at(p, skin, cloth) for p in moved]
            if max((v.length for v in raw), default=0) < 1e-5:
                break
            smooth = self._smooth(moved, raw)
            total = [t + s for t, s in zip(total, smooth)]
            moved = [p + s for p, s in zip(moved, smooth)]
        self.vectors = total
        self.tree = kd_tree(self.samples)

    @staticmethod
    def _smooth(points, vectors):
        tree = kd_tree(points)
        lengths = [v.length for v in vectors]
        dilated = []
        for i, p in enumerate(points):
            best, size = vectors[i], lengths[i]
            for _co, j, _d in tree.find_range(p, DILATE):
                if lengths[j] > size:
                    best, size = vectors[j], lengths[j]
            dilated.append(best)
        out = []
        for i, p in enumerate(points):
            acc, total = Vector(), 0.0
            for _co, j, d in tree.find_range(p, SPREAD):
                w = math.exp(-(d / (SPREAD * .5)) ** 2)
                acc += dilated[j] * w
                total += w
            out.append(acc / total if total else Vector())
        return out

    def at(self, p):
        if self.tree is None or p.z > TOP + .02:
            return Vector()
        acc, total = Vector(), 0.0
        for _co, j, d in self.tree.find_n(p, 6):
            if d > .02:
                continue
            w = math.exp(-(d / .006) ** 2) + 1e-9
            acc += self.vectors[j] * w
            total += w
        return acc / total if total else Vector()


def lifted(piece, field):
    """World coordinates (numpy, n x 3) of a piece moved by a lift field."""
    world = [piece.matrix_world @ v.co for v in piece.data.vertices]
    return np.array([tuple(p + field.at(p)) for p in world])


def drape_over_clothes(scene_objects, depsgraph, snug, keep_faces):
    """Lay every cut of CUTS over the clothes of each character.

    One field per character, cut and group, sampled on the open variant: the
    hat fits only differ above the hat line, far above TOP. Returns the new
    per-group pieces, for the caller to register, and the pieces left without
    a face, for the caller to remove."""
    created, emptied = [], []
    skins = {}
    for obj in scene_objects:
        if obj.get('part') == 'skin' and obj.get('fit_persona'):
            skins.setdefault(obj['fit_persona'], []).append(obj)
    for persona, skin in skins.items():
        skin_tree = mesh_tree(skin, depsgraph)
        outfits = [o for o in scene_objects if o.type == 'MESH' and o.get('shop_slot') == 'outfit'
                   and o.get('fit_persona') == persona and o.data.polygons]
        clothes = {'close': mesh_tree([o for o in outfits if o.get('shop_id') in snug], depsgraph),
                   'cape': mesh_tree([o for o in outfits if o.get('shop_id') not in snug], depsgraph)}
        cuts = {}
        for obj in scene_objects:
            if (obj.type == 'MESH' and obj.get('shop_slot') == 'hair' and obj.get('shop_id') in CUTS
                    and obj.get('fit_persona') == persona and obj.data.polygons):
                cuts.setdefault(obj['shop_id'], []).append(obj)
        for cut, pieces in cuts.items():
            sampled = [p for p in pieces if p.get('hat_fit', 'open') == 'open'] or pieces
            points = [p.matrix_world @ v.co for p in sampled for v in p.data.vertices]
            fields = {fit: LiftField(points, skin_tree, tree) for fit, tree in clothes.items()}
            for piece in pieces:
                copies = split_back_fits(piece, lifted(piece, fields['close']), lifted(piece, fields['cape']), keep_faces)
                if copies:
                    created += copies
                    if not piece.data.polygons:
                        emptied.append(piece)
            print('HAIR_DRAPE', persona, cut, len(pieces), 'pieces', flush=True)
    return created, emptied


def split_back_fits(obj, close, cape, keep_faces):
    """Ship `obj` once per back-fit group where the two drapes differ.

    `close` and `cape` are the world coordinates of obj's vertices under each
    drape. Faces with every vertex alike stay in `obj` (moved to that common
    position); the others go to a `close` and a `cape` copy. Returns the
    (close, cape) copies, or None when both drapes agree everywhere.
    """
    inverse = obj.matrix_world.inverted()
    moved = np.abs(close - cape).max(1) > 1e-6
    loops = np.empty(len(obj.data.loops), np.int64)
    obj.data.loops.foreach_get('vertex_index', loops)
    starts = np.empty(len(obj.data.polygons), np.int64)
    obj.data.polygons.foreach_get('loop_start', starts)
    differ = np.logical_or.reduceat(moved[loops], starts) if len(starts) else np.zeros(0, bool)

    def placed(copy, coords):
        for vertex, p in zip(copy.data.vertices, coords):
            vertex.co = inverse @ Vector(p)
        copy.data.update()
    if not differ.any():
        placed(obj, close)
        return None
    copies = []
    for fit, coords in (('close', close), ('cape', cape)):
        piece = obj.copy()
        piece.data = obj.data.copy()
        for collection in obj.users_collection:
            collection.objects.link(piece)
        placed(piece, coords)
        piece.name = f'{obj.name} / {fit} back'
        piece['back_fit'] = fit
        keep_faces(piece, differ)
        copies.append(piece)
    placed(obj, close)
    keep_faces(obj, ~differ)
    obj['back_fit_shared'] = int((~differ).sum())
    return tuple(copies)
