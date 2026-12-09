"""Export-time hygiene for the wearable catalogue (tools/build-items-3d.py).

`before_export(objects)` runs once every piece is fitted, split and posed:
  * mesh objects without a polygon are deleted from the scene and from
    `objects`, so neither catalogue.blend nor the GLB carries empty pieces;
  * a mesh without a UV map whose material samples an image gets the woven
    projection of the tunics. Without it the glTF exporter writes a second copy
    of that material, under the same name, with an invalid `texCoord: -1`;
  * a material renders single-sided (backface culling, glTF `doubleSided`
    false) only when every exported mesh drawing it is closed, consistently
    wound and encloses a positive volume in each of its shells. Open surfaces
    (capes, skirts, locks, lashes...) keep both sides.
`after_export(path)` rewrites the GLB: identical images and identical
(image, sampler) textures are merged, opaque RGBA PNGs that no material reads
alpha from are stored as RGB, and material names are made unique (identical
copies merged, different ones numbered). Geometry bytes are copied unchanged;
the build fails if a single accessor byte differs.
`exported_parts(path)` counts the exported mesh nodes per `shop_slot:shop_id`.
"""
import collections
import hashlib
import json
import os
import struct
import tempfile
import zlib
from pathlib import Path

import numpy as np

COMPONENT_SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
COMPONENTS = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT2': 4, 'MAT3': 9, 'MAT4': 16}
# Texture slots that read colour only: an opaque RGBA image there loses nothing as RGB.
RGB_SLOTS = {('pbrMetallicRoughness', 'baseColorTexture'), ('pbrMetallicRoughness', 'metallicRoughnessTexture'),
             ('normalTexture',), ('occlusionTexture',), ('emissiveTexture',)}


# ----------------------------------------------------------------- Blender side

def _samples_image(mat):
    return bool(mat and mat.use_nodes and mat.node_tree
                and any(node.type == 'TEX_IMAGE' and node.image for node in mat.node_tree.nodes))


def _woven_uv(mesh):
    """The tunics' cloth projection (build-items-3d.py cloth_uv), in mesh space."""
    layer = mesh.uv_layers.new(name='WovenSurface')
    co = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    loops = np.empty(len(mesh.loops), np.int64)
    mesh.loops.foreach_get('vertex_index', loops)
    p = co[loops]
    layer.data.foreach_set('uv', np.stack((p[:, 0] * 3 + p[:, 1], p[:, 2] * 3), axis=1).astype(np.float32).ravel())


def _array(collection, attribute, count, dtype, width=1):
    values = np.empty(count * width, dtype)
    collection.foreach_get(attribute, values)
    return values.reshape(-1, width) if width > 1 else values


def closed_outward(mesh):
    """True when every edge joins exactly two faces wound in opposite
    directions and every connected shell encloses a positive volume."""
    npoly, nloop, nedge = len(mesh.polygons), len(mesh.loops), len(mesh.edges)
    if not npoly or not nedge:
        return False
    loop_vert = _array(mesh.loops, 'vertex_index', nloop, np.int64)
    loop_edge = _array(mesh.loops, 'edge_index', nloop, np.int64)
    start = _array(mesh.polygons, 'loop_start', npoly, np.int64)
    total = _array(mesh.polygons, 'loop_total', npoly, np.int64)
    if np.any(np.bincount(loop_edge, minlength=nedge) != 2):
        return False
    poly = np.repeat(np.arange(npoly), total)
    position = np.arange(nloop) - start[poly]
    following = start[poly] + (position + 1) % total[poly]
    edge_verts = _array(mesh.edges, 'vertices', nedge, np.int64, 2)
    forward = loop_vert == edge_verts[loop_edge, 0]
    if np.any(np.bincount(loop_edge, weights=np.where(forward, 1, -1), minlength=nedge) != 0):
        return False
    # Faces joined by an edge belong to one shell (union-find on numpy arrays).
    order = np.argsort(loop_edge, kind='stable')
    pairs = poly[order].reshape(-1, 2)
    a, b = pairs[:, 0], pairs[:, 1]
    roots = np.arange(npoly)
    while True:
        ra, rb = roots[a], roots[b]
        apart = ra != rb
        if not apart.any():
            break
        np.minimum.at(roots, np.maximum(ra, rb)[apart], np.minimum(ra, rb)[apart])
        while True:
            jumped = roots[roots]
            if np.array_equal(jumped, roots):
                break
            roots = jumped
    co = _array(mesh.vertices, 'co', len(mesh.vertices), np.float64, 3)
    fan = (position >= 1) & (position <= total[poly] - 2)
    first = co[loop_vert[start[poly[fan]]]]
    volume = np.einsum('ij,ij->i', first, np.cross(co[loop_vert[fan]], co[loop_vert[following[fan]]])) / 6
    shells = np.bincount(roots[poly[fan]], weights=volume, minlength=npoly)
    return bool(np.all(shells[np.unique(roots)] > 1e-12))


def before_export(objects):
    """Last scene clean-up before the glTF export; returns a summary."""
    import bpy

    alive = []
    for obj in objects:
        try:
            obj.name
        except ReferenceError:
            continue
        alive.append(obj)
    objects[:] = alive
    empty = [obj for obj in bpy.context.scene.objects if obj.type == 'MESH' and not obj.data.polygons]
    for obj in empty:
        if obj in objects:
            objects.remove(obj)
        bpy.data.objects.remove(obj, do_unlink=True)
    exported = [obj for obj in bpy.context.selected_objects if obj.type == 'MESH']
    unwrapped = set()
    for obj in exported:
        mesh = obj.data
        if not mesh.uv_layers and mesh.name not in unwrapped and any(_samples_image(slot.material) for slot in obj.material_slots):
            _woven_uv(mesh)
            unwrapped.add(mesh.name)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    users = collections.defaultdict(list)
    closed = {}
    for obj in exported:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        closed[obj.name] = closed_outward(mesh)
        used = np.unique(_array(mesh.polygons, 'material_index', len(mesh.polygons), np.int64))
        evaluated.to_mesh_clear()
        for index in used:
            if index < len(obj.material_slots) and obj.material_slots[index].material:
                users[obj.material_slots[index].material].append(obj.name)
    single = 0
    for mat, names in users.items():
        mat.use_backface_culling = all(closed[name] for name in names)
        single += mat.use_backface_culling
    summary = {'emptyMeshesRemoved': len(empty), 'listedObjects': len(objects), 'exportedMeshes': len(exported),
               'uvMappedMeshes': len(unwrapped), 'closedMeshes': sum(closed.values()),
               'materials': len(users), 'singleSidedMaterials': single, 'doubleSidedMaterials': len(users) - single}
    print('CATALOGUE_HYGIENE', json.dumps(summary))
    return summary


# ----------------------------------------------------------------- GLB side

def _split(blob):
    magic, version, length = struct.unpack_from('<III', blob, 0)
    if magic != 0x46546C67 or version != 2:
        raise ValueError('Not a glTF 2.0 binary')
    json_length, json_type = struct.unpack_from('<II', blob, 12)
    doc = json.loads(blob[20:20 + json_length])
    offset = 20 + json_length
    binary = b''
    if offset < length:
        bin_length, bin_type = struct.unpack_from('<II', blob, offset)
        binary = blob[offset + 8:offset + 8 + bin_length]
    return doc, binary


def _join(doc, binary):
    text = json.dumps(doc, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    binary = bytes(binary) + b'\0' * (-len(binary) % 4)
    chunks = struct.pack('<I4s', len(text), b'JSON') + text + struct.pack('<I4s', len(binary), b'BIN\0') + binary
    return struct.pack('<4sII', b'glTF', 2, 12 + len(chunks)) + chunks


def _view(doc, binary, index):
    view = doc['bufferViews'][index]
    start = view.get('byteOffset', 0)
    return binary[start:start + view['byteLength']]


def _accessor_spans(doc):
    """(bufferView, offset, length) of every byte an accessor reads."""
    spans = []
    for accessor in doc.get('accessors', []):
        if 'bufferView' in accessor:
            view = doc['bufferViews'][accessor['bufferView']]
            element = COMPONENT_SIZE[accessor['componentType']] * COMPONENTS[accessor['type']]
            stride = view.get('byteStride') or element
            length = (accessor['count'] - 1) * stride + element if accessor['count'] else 0
            spans.append((accessor['bufferView'], accessor.get('byteOffset', 0), length))
        sparse = accessor.get('sparse')
        if sparse:
            count = sparse['count']
            for part, size in ((sparse['indices'], COMPONENT_SIZE[sparse['indices']['componentType']]),
                               (sparse['values'], COMPONENT_SIZE[accessor['componentType']] * COMPONENTS[accessor['type']])):
                spans.append((part['bufferView'], part.get('byteOffset', 0), count * size))
    return spans


def _texture_refs(node, path=()):
    """Every textureInfo of a material: (slot path, dict holding 'index')."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key.endswith('Texture') and isinstance(value, dict) and 'index' in value:
                yield path + (key,), value
            else:
                yield from _texture_refs(value, path + (key,))
    elif isinstance(node, list):
        for value in node:
            yield from _texture_refs(value, path)


def _png_header(data):
    if data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR':
        return None
    width, height, depth, colour, _compression, _filter, interlace = struct.unpack('>IIBBBBB', data[16:29])
    return width, height, depth, colour, interlace


def _png_chunks(data):
    pos = 8
    while pos < len(data):
        length, kind = struct.unpack('>I4s', data[pos:pos + 8])
        yield kind, data[pos + 8:pos + 8 + length]
        pos += 12 + length


def _chunk(kind, payload):
    return struct.pack('>I', len(payload)) + kind + payload + struct.pack('>I', zlib.crc32(kind + payload) & 0xFFFFFFFF)


def _decode_rgba(data):
    """8-bit pixels (top row first, RGBA) through Blender's own PNG reader."""
    import bpy
    handle, name = tempfile.mkstemp(suffix='.png')
    try:
        os.write(handle, data)
        os.close(handle)
        image = bpy.data.images.load(name, check_existing=False)
        try:
            width, height = image.size
            pixels = np.empty(width * height * 4, np.float32)
            image.pixels.foreach_get(pixels)
        finally:
            bpy.data.images.remove(image)
    finally:
        os.remove(name)
    return np.rint(pixels.reshape(height, width, 4) * 255).astype(np.uint8)[::-1]


def _encode_rgb(rgb, ancillary):
    """RGB PNG, filter chosen per row (minimum sum of absolute differences)."""
    height, width, _ = rgb.shape
    raw = rgb.reshape(height, width * 3).astype(np.int16)
    left = np.zeros_like(raw)
    left[:, 3:] = raw[:, :-3]
    up = np.zeros_like(raw)
    up[1:] = raw[:-1]
    corner = np.zeros_like(raw)
    corner[1:, 3:] = raw[:-1, :-3]
    guess = left + up - corner
    pa, pb, pc = np.abs(guess - left), np.abs(guess - up), np.abs(guess - corner)
    paeth = np.where((pa <= pb) & (pa <= pc), left, np.where(pb <= pc, up, corner))
    filtered = [raw, raw - left, raw - up, raw - ((left + up) >> 1), raw - paeth]
    scores = np.stack([np.abs((f + 128) % 256 - 128).sum(axis=1) for f in filtered])
    choice = scores.argmin(axis=0)
    rows = np.empty((height, width * 3 + 1), np.uint8)
    rows[:, 0] = choice
    for kind, values in enumerate(filtered):
        rows[choice == kind, 1:] = (values[choice == kind] % 256).astype(np.uint8)
    header = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', header)
            + b''.join(_chunk(kind, payload) for kind, payload in ancillary)
            + _chunk(b'IDAT', zlib.compress(rows.tobytes(), 9)) + _chunk(b'IEND', b''))


def _opaque_rgb(data):
    """RGB copy of an 8-bit RGBA PNG whose alpha is 255 everywhere, else None."""
    header = _png_header(data)
    if not header or header[2:] != (8, 6, 0):
        return None
    try:
        rgba = _decode_rgba(data)
    except ImportError:
        return None
    if rgba.shape[:2] != (header[1], header[0]) or np.any(rgba[..., 3] != 255):
        return None
    ancillary = [(kind, payload) for kind, payload in _png_chunks(data)
                 if kind not in (b'IHDR', b'IDAT', b'IEND', b'tRNS', b'PLTE', b'sBIT')]
    encoded = _encode_rgb(np.ascontiguousarray(rgba[..., :3]), ancillary)
    if not np.array_equal(_decode_rgba(encoded)[..., :3], rgba[..., :3]):
        raise RuntimeError('RGB re-encoding changed the pixels')
    return encoded


def after_export(path):
    """Merge duplicate images/textures/materials and drop unused alpha; returns a summary."""
    path = Path(path)
    doc, binary = _split(path.read_bytes())
    images, textures = doc.get('images', []), doc.get('textures', [])
    materials = doc.get('materials', [])
    summary = {'images': len(images), 'textures': len(textures), 'materials': len(materials)}

    # Identical image bytes -> one image.
    canonical_image, seen = [], {}
    for index, image in enumerate(images):
        key = hashlib.sha256(_view(doc, binary, image['bufferView'])).hexdigest() if 'bufferView' in image else ('uri', index)
        canonical_image.append(seen.setdefault(key, index))
    # Identical (image, sampler, extensions) -> one texture.
    canonical_texture, seen = [], {}
    for index, texture in enumerate(textures):
        source = texture.get('source')
        key = (canonical_image[source] if source is not None else None, texture.get('sampler'),
               json.dumps(texture.get('extensions'), sort_keys=True))
        canonical_texture.append(seen.setdefault(key, index))
    for material in materials:
        for _slot, ref in _texture_refs(material):
            ref['index'] = canonical_texture[ref['index']]

    # An opaque RGBA PNG read only through colour slots is stored as RGB.
    alpha_read = set()
    for material in materials:
        opaque = material.get('alphaMode', 'OPAQUE') == 'OPAQUE'
        for slot, ref in _texture_refs(material):
            source = textures[ref['index']].get('source')
            if source is None:
                continue
            if slot not in RGB_SLOTS or (slot[-1] == 'baseColorTexture' and not opaque):
                alpha_read.add(canonical_image[source])
    replaced = {}
    for index in sorted(set(canonical_image)):
        image = images[index]
        if index in alpha_read or image.get('mimeType') != 'image/png' or 'bufferView' not in image:
            continue
        encoded = _opaque_rgb(_view(doc, binary, image['bufferView']))
        if encoded is not None:
            replaced[index] = encoded
    summary['imagesStoredAsRgb'] = sorted(images[index].get('name', str(index)) for index in replaced)

    # Material names: identical copies merge, different ones get a number.
    canonical_material, seen, names = [], {}, collections.Counter()
    for index, material in enumerate(materials):
        key = json.dumps(material, sort_keys=True)
        if key in seen:
            canonical_material.append(seen[key])
            continue
        seen[key] = index
        canonical_material.append(index)
        name = material.get('name')
        names[name] += 1
        if name is not None and names[name] > 1:
            material['name'] = f'{name} #{names[name]}'
    for mesh in doc.get('meshes', []):
        for primitive in mesh['primitives']:
            if 'material' in primitive:
                primitive['material'] = canonical_material[primitive['material']]

    # Drop what nothing references any more, then renumber.
    def compact(items, used):
        order = [index for index in range(len(items)) if index in used]
        return [items[index] for index in order], {old: new for new, old in enumerate(order)}

    used_materials = {p['material'] for mesh in doc.get('meshes', []) for p in mesh['primitives'] if 'material' in p}
    materials, material_map = compact(materials, used_materials)
    for mesh in doc.get('meshes', []):
        for primitive in mesh['primitives']:
            if 'material' in primitive:
                primitive['material'] = material_map[primitive['material']]
    used_textures = {ref['index'] for material in materials for _slot, ref in _texture_refs(material)}
    textures, texture_map = compact(textures, used_textures)
    for material in materials:
        for _slot, ref in _texture_refs(material):
            ref['index'] = texture_map[ref['index']]
    for texture in textures:
        if 'source' in texture:
            texture['source'] = canonical_image[texture['source']]
    images, image_map = compact(images, {t['source'] for t in textures if 'source' in t})
    old_image = {new: old for old, new in image_map.items()}
    for texture in textures:
        if 'source' in texture:
            texture['source'] = image_map[texture['source']]
    if 'samplers' in doc:
        samplers, sampler_map = compact(doc['samplers'], {t['sampler'] for t in textures if 'sampler' in t})
        for texture in textures:
            if 'sampler' in texture:
                texture['sampler'] = sampler_map[texture['sampler']]
        doc['samplers'] = samplers

    # Rebuild the binary chunk: geometry views copied byte for byte, images updated.
    spans = _accessor_spans(doc)
    views = doc['bufferViews']
    payload = {view: _view(doc, binary, view) for view, _o, _l in spans}
    for new, image in enumerate(images):
        if 'bufferView' in image:
            payload[image['bufferView']] = replaced.get(old_image[new], _view(doc, binary, image['bufferView']))
    order = sorted(payload)
    view_map = {old: new for new, old in enumerate(order)}
    out, new_views = bytearray(), []
    for old in order:
        out += b'\0' * (-len(out) % 4)
        view = dict(views[old])
        view['byteOffset'] = len(out)
        view['byteLength'] = len(payload[old])
        out += payload[old]
        new_views.append(view)
    for accessor in doc.get('accessors', []):
        if 'bufferView' in accessor:
            accessor['bufferView'] = view_map[accessor['bufferView']]
        for part in ('indices', 'values'):
            if accessor.get('sparse'):
                accessor['sparse'][part]['bufferView'] = view_map[accessor['sparse'][part]['bufferView']]
    for image in images:
        if 'bufferView' in image:
            image['bufferView'] = view_map[image['bufferView']]
    old_spans = [(views[v], o, length) for v, o, length in spans]
    doc['bufferViews'] = new_views
    doc['buffers'] = [{**doc['buffers'][0], 'byteLength': len(out)}] if doc.get('buffers') else []
    doc['images'], doc['textures'], doc['materials'] = images, textures, materials
    for key in ('images', 'textures', 'materials', 'samplers'):
        if not doc.get(key):
            doc.pop(key, None)
    for (old_view, offset, length), (view, _o, _l) in zip(old_spans, _accessor_spans(doc)):
        before = old_view.get('byteOffset', 0) + offset
        after = doc['bufferViews'][view].get('byteOffset', 0) + offset
        if binary[before:before + length] != out[after:after + length]:
            raise RuntimeError('catalogue hygiene changed geometry bytes')
    path.write_bytes(_join(doc, out))
    summary.update(imagesAfter=len(images), texturesAfter=len(textures), materialsAfter=len(materials),
                   duplicateMaterialNamesAfter=sum(v - 1 for v in collections.Counter(m.get('name') for m in materials).values() if v > 1))
    print('CATALOGUE_HYGIENE', json.dumps(summary))
    return summary


def exported_parts(path):
    """Mesh nodes of the exported GLB per `shop_slot:shop_id` (manifest `parts`)."""
    with open(path, 'rb') as handle:
        head = handle.read(20)
        json_length = struct.unpack_from('<I', head, 12)[0]
        doc = json.loads(handle.read(json_length))
    parts = collections.Counter()
    for node in doc.get('nodes', []):
        if 'mesh' in node:
            extras = node.get('extras', {})
            parts[f"{extras.get('shop_slot')}:{extras.get('shop_id')}"] += 1
    return dict(parts)
