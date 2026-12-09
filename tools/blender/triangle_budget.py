"""Export-time triangle budget for the wearable catalogue.

Called by tools/build-items-3d.py just before the glTF export, once every
piece is fitted, split and posed. Dense pieces are simplified by
`triangle_budget.mjs` (meshoptimizer, run with Node.js) as far as their surface
stays within TOLERANCE of the original, measured both ways in world space,
with their shading normals, texture coordinates and vertex colours within
the limits below. Simplification only removes vertices: every kept corner
keeps its exact position, normal, UVs and colours. Borders another piece
shares (ear, hat and back variants, the hair fill, bent sleeves) and
non-manifold edges are locked, so pieces still meet exactly; UV, colour,
material and normal seams stay seams.

Bodies, heads, eyes, open hands and the delivered elf ears are never touched.
TRIANGLE_BUDGET=off skips the pass; TRIANGLE_BUDGET_REPORT=<file> writes the
per-piece figures as JSON; NODE names the Node.js binary when it is not on
the PATH (as inside the Blender Flatpak).
"""
import glob
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
from pathlib import Path

import bpy
import numpy as np

TOLERANCE = .0003         # metres, both ways
NORMAL_LIMIT = 20.0       # degrees between shading normals before and after
UV_LIMIT = .01            # texture shift, on pieces whose material reads an image
COLOUR_LIMIT = .05        # vertex colour shift, on pieces whose material reads one
# Deviation samples: spacing, and margin kept below the tolerance for what
# lies between them. The coarse pass covers everything; the fine one, before a
# result is kept, every triangle whose coarse peak came within FOCUS of it.
SAMPLING = [[.001, .00003], [.00025, .00003]]
FOCUS = .0001
MIN_TRIANGLES = 200       # lighter pieces stay as built
NORMAL_WEIGHT = .25       # meshoptimizer attribute weight of the normals
SLOTS = {'hair', 'outfit', 'hat', 'accessory', 'weapon', 'shield', 'shoes'}
HERE = Path(__file__).resolve().parent
SIZES = {'FLOAT': 1, 'INT': 1, 'INT8': 1, 'BOOLEAN': 1, 'FLOAT2': 2, 'INT16_2D': 2, 'INT32_2D': 2,
         'FLOAT_VECTOR': 3, 'FLOAT_COLOR': 4, 'BYTE_COLOR': 4, 'QUATERNION': 4, 'FLOAT4X4': 16}
FIELDS = {'FLOAT2': 'vector', 'FLOAT_VECTOR': 'vector', 'FLOAT_COLOR': 'color', 'BYTE_COLOR': 'color'}
FLOATS = {'FLOAT', 'FLOAT2', 'FLOAT_VECTOR', 'FLOAT_COLOR', 'BYTE_COLOR', 'QUATERNION', 'FLOAT4X4'}


def eligible(obj):
    if obj.type != 'MESH' or obj.data.shape_keys:
        return False
    part = obj.get('part')
    if part == 'ears':
        return obj.get('ear_style') != 'elf'
    if obj.get('shop_slot') == 'persona':
        return part == 'fist'
    return obj.get('shop_slot') in SLOTS and part not in ('skin', 'eyes', 'hand')


def _get(collection, prop, count, dtype, width=1):
    values = np.empty(count * width, dtype)
    collection.foreach_get(prop, values)
    return values.reshape(-1, width) if width > 1 else values


def _world(obj):
    co = _get(obj.data.vertices, 'co', len(obj.data.vertices), np.float32, 3).astype(np.float64)
    m = np.array(obj.matrix_world, np.float64)
    return co @ m[:3, :3].T + m[:3, 3]


def _uses(obj, kinds):
    return any(mat and mat.use_nodes and any(node.type in kinds for node in mat.node_tree.nodes)
               for mat in obj.data.materials)


def _attributes(me):
    """Every user attribute but positions, custom normals and edge data."""
    out = []
    for attr in me.attributes:
        if attr.name.startswith('.') or attr.name in ('position', 'custom_normal') or attr.domain == 'EDGE':
            continue
        size = SIZES.get(attr.data_type)
        if not size:
            continue
        dtype = np.float32 if attr.data_type in FLOATS else (bool if attr.data_type == 'BOOLEAN' else np.int32)
        prop = FIELDS.get(attr.data_type, 'value')
        out.append((attr.name, attr.domain, attr.data_type, prop, _get(attr.data, prop, len(attr.data), dtype, size)))
    return out


class Neighbours:
    """Every vertex of one persona's pieces, to find the borders pieces share."""

    def __init__(self, objects):
        from mathutils.kdtree import KDTree
        worlds = [_world(obj) for obj in objects]
        self.index = {obj.name: i for i, obj in enumerate(objects)}
        self.owners = np.concatenate([np.full(len(w), i) for i, w in enumerate(worlds)])
        self.tree = KDTree(len(self.owners))
        for i, p in enumerate(np.concatenate(worlds).tolist()):
            self.tree.insert(p, i)
        self.tree.balance()

    def shared(self, obj, world, candidates, reach=5e-5):
        own = self.index[obj.name]
        out = np.zeros(len(world), bool)
        for i in np.flatnonzero(candidates):
            out[i] = any(self.owners[j] != own for _, j, _ in self.tree.find_range(world[i].tolist(), reach))
        return out


class Piece:
    def __init__(self, obj, neighbours):
        self.obj = obj
        me = obj.data
        nv, nl, nf = len(me.vertices), len(me.loops), len(me.polygons)
        self.local = _get(me.vertices, 'co', nv, np.float32, 3)
        m = np.array(obj.matrix_world, np.float64)
        self.world = (self.local.astype(np.float64) @ m[:3, :3].T + m[:3, 3]).astype(np.float32)
        self.loop_v = _get(me.loops, 'vertex_index', nl, np.int32)
        self.loop_face = np.repeat(np.arange(nf, dtype=np.int32), _get(me.polygons, 'loop_total', nf, np.int32))
        self.tri_loops = _get(me.loop_triangles, 'loops', len(me.loop_triangles), np.int32, 3)
        self.triangles = len(self.tri_loops)
        self.normals = _get(me.corner_normals, 'vector', nl, np.float32, 3)
        self.attributes = _attributes(me)
        self.names = (me.attributes.active_color_name, me.attributes.default_color_name,
                      me.uv_layers.active.name if me.uv_layers.active else None,
                      next((uv.name for uv in me.uv_layers if uv.active_render), None))
        # Borders another piece shares and non-manifold edges stay put; other
        # open borders may only slide along themselves.
        loop_e = _get(me.loops, 'edge_index', nl, np.int32)
        edges = _get(me.edges, 'vertices', len(me.edges), np.int32, 2)
        faces_per_edge = np.bincount(loop_e, minlength=len(edges))
        lock = np.zeros(nv, bool)
        lock[edges[faces_per_edge > 2].ravel()] = True
        border = np.zeros(nv, bool)
        border[edges[faces_per_edge == 1].ravel()] = True
        lock |= neighbours.shared(obj, self.world, border)
        # One split vertex per distinct corner (position, normal, material and
        # every corner attribute), as glTF writes them.
        mats = _get(me.polygons, 'material_index', nf, np.int32)[self.loop_face]
        corner = [a for a in self.attributes if a[1] == 'CORNER']
        columns = [self.loop_v, mats, self.normals] + [values.reshape(nl, -1) for *_, values in corner]
        rows = np.ascontiguousarray(np.concatenate([np.ascontiguousarray(c).view(np.uint8).reshape(nl, -1) for c in columns], axis=1))
        _, self.rep, split = np.unique(rows.view(np.dtype((np.void, rows.shape[1]))).ravel(), return_index=True, return_inverse=True)
        vert = self.loop_v[self.rep]
        self.positions = self.world[vert]
        self.lock = lock[vert].astype(np.uint8)
        self.indices = split.reshape(-1).astype(np.uint32)[self.tri_loops]
        # Attributes the simplifier weighs and the check compares: world
        # normals first, then UVs and colours.
        normals = self.normals[self.rep].astype(np.float64) @ np.linalg.inv(m[:3, :3])
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
        attrs, self.weights, self.layout = [normals], [NORMAL_WEIGHT] * 3, [['normal', 0, 3]]
        for _, _, data_type, _, values in corner:
            kind = 'uv' if data_type == 'FLOAT2' else 'colour' if data_type in ('FLOAT_COLOR', 'BYTE_COLOR') else None
            if kind:
                self.layout.append([kind, sum(a.shape[1] for a in attrs), values.shape[1]])
                attrs.append(values[self.rep].astype(np.float64))
                self.weights += [0.0] * values.shape[1]
        self.attr_values = np.concatenate(attrs, axis=1).astype(np.float32)
        self.limits = {'normal': NORMAL_LIMIT, 'uv': UV_LIMIT if _uses(obj, {'TEX_IMAGE'}) else 1e9,
                       'colour': COLOUR_LIMIT if _uses(obj, {'VERTEX_COLOR', 'ATTRIBUTE'}) else 1e9}
        t = self.world[self.loop_v[self.tri_loops]].astype(np.float64)
        self.cell = float(max(.0006, np.median(np.linalg.norm(t - np.roll(t, 1, axis=1), axis=2).max(axis=1))))
        digest = hashlib.sha1(json.dumps(self.limits).encode())
        for array in (self.positions, self.indices, self.attr_values, self.lock):
            digest.update(np.ascontiguousarray(array).tobytes())
        self.key = digest.hexdigest()

    def job(self, index):
        return {'id': index, 'vertices': len(self.positions), 'triangles': self.triangles,
                'stride': self.attr_values.shape[1], 'weights': self.weights, 'layout': self.layout,
                'tolerance': TOLERANCE, 'limits': self.limits, 'cell': self.cell, 'sampling': SAMPLING, 'focus': FOCUS,
                'rounds': 24, 'keep': .97}

    def rebuild(self, triangles):
        """Replace the mesh with the kept triangles over the original corners."""
        obj = self.obj
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        me = obj.data
        loops = self.rep[triangles.reshape(-1, 3)]
        kept, corner_verts = np.unique(self.loop_v[loops], return_inverse=True)
        corner_verts = corner_verts.reshape(-1).astype(np.int32)
        loops = loops.reshape(-1)
        faces = self.loop_face[loops[0::3]]
        me.clear_geometry()
        me.vertices.add(len(kept))
        me.vertices.foreach_set('co', self.local[kept].ravel())
        me.loops.add(len(loops))
        me.loops.foreach_set('vertex_index', corner_verts)
        me.polygons.add(len(loops) // 3)
        me.polygons.foreach_set('loop_start', np.arange(0, len(loops), 3, dtype=np.int32))
        me.update(calc_edges=True)
        for name, domain, data_type, prop, values in self.attributes:
            attr = me.attributes.get(name) or me.attributes.new(name, data_type, domain)
            attr.data.foreach_set(prop, values[{'POINT': kept, 'CORNER': loops, 'FACE': faces}[domain]].ravel())
        active, default, uv, render = self.names
        if active and active in me.color_attributes:
            me.attributes.active_color_name = active
        if default and default in me.color_attributes:
            me.attributes.default_color_name = default
        if uv and uv in me.uv_layers:
            me.uv_layers.active = me.uv_layers[uv]
        if render and render in me.uv_layers:
            me.uv_layers[render].active_render = True
        # Every corner keeps its own normal, stored as free custom normals
        # (a float corner attribute that Blender shades with verbatim).
        normals = self.normals[loops]
        if me.attributes.get('custom_normal'):
            me.attributes.remove(me.attributes['custom_normal'])
        me.attributes.new('custom_normal', 'FLOAT_VECTOR', 'CORNER').data.foreach_set('vector', normals.ravel())
        me.update()
        landed = _get(me.corner_normals, 'vector', len(loops), np.float32, 3)
        return float(np.abs(landed - normals).max(initial=0))


def node_binary():
    """Node.js for triangle_budget.mjs: NODE, the PATH, the newest nvm one,
    then the host's (inside the Blender Flatpak), the first that runs."""
    version = lambda path: [int(n) for n in re.findall(r'\d+', Path(path).parent.parent.name)]
    candidates = [os.environ.get('NODE'), shutil.which('node')]
    candidates += sorted(glob.glob(os.path.expanduser('~/.nvm/versions/node/*/bin/node')), key=version, reverse=True)
    candidates += ['/run/host/usr/local/bin/node', '/run/host/usr/bin/node']
    for candidate in candidates:
        if candidate and os.path.exists(candidate) and subprocess.run(
                [candidate, '--version'], capture_output=True).returncode == 0:
            return candidate
    raise RuntimeError('triangle_budget needs Node.js: set NODE=/path/to/node, or TRIANGLE_BUDGET=off')


def _write_jobs(path, pieces):
    jobs, blobs, offset = [], [], 0
    for index, piece in enumerate(pieces):
        job = piece.job(index)
        for key, array in (('positions', piece.positions), ('indices', piece.indices),
                           ('attributes', piece.attr_values), ('lock', piece.lock)):
            data = np.ascontiguousarray(array).tobytes()
            job[key] = offset
            blobs += [data, b'\0' * ((-len(data)) % 8)]
            offset += len(data) + (-len(data)) % 8
        jobs.append(job)
    header = json.dumps({'jobs': jobs}).encode()
    header += b' ' * ((-(4 + len(header))) % 8)
    with open(path, 'wb') as f:
        f.write(struct.pack('<I', len(header)))
        f.write(header)
        for blob in blobs:
            f.write(blob)


def _read_results(path):
    data = Path(path).read_bytes()
    length = struct.unpack('<I', data[:4])[0]
    results = json.loads(data[4:4 + length])['results']
    for result in results:
        if 'error' in result:
            start = 4 + length + result['offset']
            result['indices'] = np.frombuffer(data[start:start + result['triangles'] * 12], np.uint32)
    return results


def _alive(obj):
    try:
        return obj.type == 'MESH' and obj.name in bpy.data.objects
    except ReferenceError:
        return False


def fit(objects):
    """Simplify over-dense pieces in place; return a summary for the build log."""
    if os.environ.get('TRIANGLE_BUDGET', '').lower() in ('0', 'off', 'no', 'false'):
        return {}
    started = time.time()
    meshes = list({obj.name: obj for obj in objects if _alive(obj)}.values())
    pieces = []
    for persona in sorted({obj.get('fit_persona', '') for obj in meshes}):
        group = [obj for obj in meshes if obj.get('fit_persona', '') == persona]
        chosen = [obj for obj in group if eligible(obj) and len(obj.data.loop_triangles) >= MIN_TRIANGLES]
        if chosen:
            neighbours = Neighbours(group)
            pieces += [Piece(obj, neighbours) for obj in chosen]
    # Identical pieces (the same tunic under many outfits) are solved once.
    unique = {}
    for piece in pieces:
        unique.setdefault(piece.key, len(unique))
    first = {}
    for piece in pieces:
        first.setdefault(unique[piece.key], piece)
    with tempfile.TemporaryDirectory(prefix='triangle-budget-') as tmp:
        jobs, results = Path(tmp) / 'jobs.bin', Path(tmp) / 'results.bin'
        _write_jobs(jobs, [first[i] for i in range(len(unique))])
        subprocess.run([node_binary(), str(HERE / 'triangle_budget.mjs'), str(jobs), str(results)], check=True)
        results = _read_results(results)
    rows = []
    for piece in pieces:
        result = results[unique[piece.key]]
        row = {'name': piece.obj.name, 'before': piece.triangles, 'after': piece.triangles, 'ms': result['ms']}
        if 'indices' in result:
            drift = piece.rebuild(result['indices'])
            row.update(after=result['triangles'], error_mm=round(result['error'] * 1000, 4),
                       forward_mm=round(result['forward'] * 1000, 4), backward_mm=round(result['backward'] * 1000, 4),
                       normal_deg=round(result['normal'], 2), uv=round(result['uv'], 5), colour=round(result['colour'], 4),
                       normal_landing=round(drift, 5))
        row['tries'] = result['tries']
        rows.append(row)
    summary = {'pieces': len(pieces), 'unique': len(unique), 'simplified': sum(r['after'] < r['before'] for r in rows),
               'before': sum(r['before'] for r in rows), 'after': sum(r['after'] for r in rows),
               'tolerance_mm': TOLERANCE * 1000, 'worst_mm': max((r.get('error_mm', 0) for r in rows), default=0),
               'seconds': round(time.time() - started, 1)}
    report = os.environ.get('TRIANGLE_BUDGET_REPORT')
    if report:
        Path(report).write_text(json.dumps({'summary': summary, 'pieces': rows}, indent=1))
    print('TRIANGLE_BUDGET', json.dumps(summary), flush=True)
    return summary
