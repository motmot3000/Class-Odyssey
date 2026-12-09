#!/usr/bin/env python3
"""Keep only the default scene of binary glTF (.glb) files.

    python3 tools/prune-glb-scenes.py [--dry-run] [--output OUT] FILE...

Blender exports every scene of its session unless `use_active_scene` is set,
so a GLB can carry scenes that three.js never shows (it renders `gltf.scene`)
but still downloads and parses. This tool drops every other scene and every
node, mesh, material, texture, image, sampler, skin, camera, animation,
accessor and buffer view that the default scene does not reach.

Kept buffer views are copied byte for byte, in their original order. The
default scene is then resolved recursively (every index replaced by the bytes
or JSON it designates) in the original and in the result; nothing is written
unless both are identical. Files are replaced atomically. Unknown extensions
are refused rather than guessed.
"""
import argparse
import hashlib
import json
import os
import struct
import sys
import tempfile
from pathlib import Path

MAGIC, JSON_CHUNK, BIN_CHUNK = 0x46546C67, 0x4E4F534A, 0x004E4942
COMPONENT_SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
COMPONENTS = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT2': 4, 'MAT3': 9, 'MAT4': 16}
# Extensions whose only cross-references are textureInfo objects ("index").
SUPPORTED_EXTENSIONS = {
    'KHR_materials_anisotropy', 'KHR_materials_clearcoat', 'KHR_materials_dispersion',
    'KHR_materials_emissive_strength', 'KHR_materials_ior', 'KHR_materials_iridescence',
    'KHR_materials_sheen', 'KHR_materials_specular', 'KHR_materials_transmission',
    'KHR_materials_unlit', 'KHR_materials_volume', 'KHR_mesh_quantization', 'KHR_texture_transform',
}
# Declared without any JSON object of their own: kept while declared.
DECLARATIVE_EXTENSIONS = {'KHR_mesh_quantization'}
COLLECTIONS = ('scenes', 'nodes', 'meshes', 'skins', 'cameras', 'animations', 'materials',
               'textures', 'images', 'samplers', 'accessors', 'bufferViews', 'buffers')


class PruneError(Exception):
    pass


def read_glb(data):
    if len(data) < 20:
        raise PruneError('not a GLB file')
    magic, version, length = struct.unpack_from('<III', data)
    if magic != MAGIC or version != 2 or length != len(data):
        raise PruneError('not a glTF 2.0 binary with a consistent length')
    chunks, offset = [], 12
    while offset < length:
        size, kind = struct.unpack_from('<II', data, offset)
        chunks.append((kind, data[offset + 8:offset + 8 + size]))
        offset += 8 + size
    if offset != length or not chunks or chunks[0][0] != JSON_CHUNK:
        raise PruneError('malformed GLB chunks')
    if len(chunks) > 2 or (len(chunks) == 2 and chunks[1][0] != BIN_CHUNK):
        raise PruneError('unexpected GLB chunks')
    document = json.loads(chunks[0][1])
    binary = chunks[1][1] if len(chunks) == 2 else b''
    buffers = document.get('buffers', [])
    if len(buffers) > 1 or any('uri' in buffer for buffer in buffers):
        raise PruneError('only a single embedded buffer is supported')
    if any('uri' in image for image in document.get('images', [])):
        raise PruneError('only images stored in buffer views are supported')
    unknown = set(document.get('extensionsUsed', [])) - SUPPORTED_EXTENSIONS
    if unknown:
        raise PruneError(f'unsupported extensions: {", ".join(sorted(unknown))}')
    return document, binary


def texture_infos(value):
    """Yield every textureInfo dict found under keys ending in 'Texture'."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key.endswith('Texture') and isinstance(item, dict) and isinstance(item.get('index'), int):
                yield item
            yield from texture_infos(item)
    elif isinstance(value, list):
        for item in value:
            yield from texture_infos(item)


def reachable(document):
    """Indices used by the default scene, per top-level collection."""
    scenes = document.get('scenes') or []
    if not scenes:
        raise PruneError('the file has no scene')
    default = document.get('scene', 0)
    used = {name: set() for name in COLLECTIONS}
    used['scenes'].add(default)
    stack = list(scenes[default].get('nodes', []))
    while stack:
        index = stack.pop()
        if index not in used['nodes']:
            used['nodes'].add(index)
            stack.extend(document['nodes'][index].get('children', []))
    for index in used['nodes']:
        node = document['nodes'][index]
        for key, collection in (('mesh', 'meshes'), ('skin', 'skins'), ('camera', 'cameras')):
            if key in node:
                used[collection].add(node[key])
        if node.get('extensions'):
            raise PruneError(f'node extensions are not supported: {node.get("name", index)}')
    for index in used['skins']:
        skin = document['skins'][index]
        joints = set(skin['joints']) | ({skin['skeleton']} if 'skeleton' in skin else set())
        if not joints <= used['nodes']:
            raise PruneError('a kept skin uses joints outside the default scene')
        if 'inverseBindMatrices' in skin:
            used['accessors'].add(skin['inverseBindMatrices'])
    for index, animation in enumerate(document.get('animations', [])):
        targets = {channel['target'].get('node') for channel in animation['channels']}
        if targets <= used['nodes']:
            used['animations'].add(index)
            for sampler in animation['samplers']:
                used['accessors'].update((sampler['input'], sampler['output']))
        elif targets & used['nodes']:
            raise PruneError(f'animation {index} mixes kept and dropped nodes')
    for index in used['meshes']:
        for primitive in document['meshes'][index]['primitives']:
            used['accessors'].update(primitive['attributes'].values())
            for target in primitive.get('targets', []):
                used['accessors'].update(target.values())
            if 'indices' in primitive:
                used['accessors'].add(primitive['indices'])
            if 'material' in primitive:
                used['materials'].add(primitive['material'])
            if primitive.get('extensions'):
                raise PruneError('primitive extensions are not supported')
    for index in used['materials']:
        used['textures'].update(info['index'] for info in texture_infos(document['materials'][index]))
    for index in used['textures']:
        texture = document['textures'][index]
        if texture.get('extensions'):
            raise PruneError('texture extensions are not supported')
        if 'source' in texture:
            used['images'].add(texture['source'])
        if 'sampler' in texture:
            used['samplers'].add(texture['sampler'])
    for index in used['accessors']:
        accessor = document['accessors'][index]
        if 'bufferView' in accessor:
            used['bufferViews'].add(accessor['bufferView'])
        sparse = accessor.get('sparse')
        if sparse:
            used['bufferViews'].update((sparse['indices']['bufferView'], sparse['values']['bufferView']))
    for index in used['images']:
        used['bufferViews'].add(document['images'][index]['bufferView'])
    if used['bufferViews']:
        used['buffers'].add(0)
    if document.get('extensions'):
        raise PruneError('root extensions are not supported')
    return used


def prune_document(document, binary):
    used = reachable(document)
    remap = {name: {old: new for new, old in enumerate(sorted(indices))} for name, indices in used.items()}
    out = dict(document)

    def keep(name):
        return [json.loads(json.dumps(document[name][old])) for old in sorted(used[name])]

    nodes = keep('nodes')
    for node in nodes:
        if 'children' in node:
            node['children'] = [remap['nodes'][child] for child in node['children']]
        for key, collection in (('mesh', 'meshes'), ('skin', 'skins'), ('camera', 'cameras')):
            if key in node:
                node[key] = remap[collection][node[key]]
    scene = json.loads(json.dumps(document['scenes'][document.get('scene', 0)]))
    scene['nodes'] = [remap['nodes'][index] for index in scene.get('nodes', [])]
    meshes = keep('meshes')
    for mesh in meshes:
        for primitive in mesh['primitives']:
            primitive['attributes'] = {key: remap['accessors'][value] for key, value in primitive['attributes'].items()}
            for target in primitive.get('targets', []):
                for key in target:
                    target[key] = remap['accessors'][target[key]]
            if 'indices' in primitive:
                primitive['indices'] = remap['accessors'][primitive['indices']]
            if 'material' in primitive:
                primitive['material'] = remap['materials'][primitive['material']]
    skins = keep('skins')
    for skin in skins:
        skin['joints'] = [remap['nodes'][joint] for joint in skin['joints']]
        if 'skeleton' in skin:
            skin['skeleton'] = remap['nodes'][skin['skeleton']]
        if 'inverseBindMatrices' in skin:
            skin['inverseBindMatrices'] = remap['accessors'][skin['inverseBindMatrices']]
    animations = keep('animations')
    for animation in animations:
        for channel in animation['channels']:
            channel['target']['node'] = remap['nodes'][channel['target']['node']]
        for sampler in animation['samplers']:
            sampler['input'] = remap['accessors'][sampler['input']]
            sampler['output'] = remap['accessors'][sampler['output']]
    materials = keep('materials')
    for material in materials:
        for info in texture_infos(material):
            info['index'] = remap['textures'][info['index']]
    textures = keep('textures')
    for texture in textures:
        if 'source' in texture:
            texture['source'] = remap['images'][texture['source']]
        if 'sampler' in texture:
            texture['sampler'] = remap['samplers'][texture['sampler']]
    images = keep('images')
    for image in images:
        image['bufferView'] = remap['bufferViews'][image['bufferView']]
    accessors = keep('accessors')
    for accessor in accessors:
        if 'bufferView' in accessor:
            accessor['bufferView'] = remap['bufferViews'][accessor['bufferView']]
        if 'sparse' in accessor:
            for part in ('indices', 'values'):
                accessor['sparse'][part]['bufferView'] = remap['bufferViews'][accessor['sparse'][part]['bufferView']]
    views, packed = [], bytearray()
    for old in sorted(used['bufferViews']):
        view = json.loads(json.dumps(document['bufferViews'][old]))
        start = view.get('byteOffset', 0)
        # Same alignment modulo 4 as before, so every accessor stays aligned.
        packed.extend(b'\0' * ((start - len(packed)) % 4))
        view['buffer'] = 0
        if start or len(packed):
            view['byteOffset'] = len(packed)
        packed.extend(binary[start:start + view['byteLength']])
        views.append(view)
    for name, values in (('scenes', [scene]), ('nodes', nodes), ('meshes', meshes), ('skins', skins),
                         ('cameras', keep('cameras')), ('animations', animations), ('materials', materials),
                         ('textures', textures), ('images', images), ('samplers', keep('samplers')),
                         ('accessors', accessors), ('bufferViews', views)):
        if values:
            out[name] = values
        else:
            out.pop(name, None)
    out['scene'] = 0
    if views:
        buffer = json.loads(json.dumps(document['buffers'][0]))
        buffer['byteLength'] = len(packed)
        out['buffers'] = [buffer]
    else:
        out.pop('buffers', None)
    present = extension_names(out) | DECLARATIVE_EXTENSIONS
    for key in ('extensionsUsed', 'extensionsRequired'):
        if key in out:
            kept = [name for name in out[key] if name in present]
            if kept:
                out[key] = kept
            else:
                out.pop(key)
    return out, bytes(packed), used


def extension_names(value):
    names = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == 'extensions' and isinstance(item, dict):
                names.update(item)
            if key not in ('extensionsUsed', 'extensionsRequired'):
                names |= extension_names(item)
    elif isinstance(value, list):
        for item in value:
            names |= extension_names(item)
    return names


def write_glb(document, binary):
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    chunks = struct.pack('<II', len(text), JSON_CHUNK) + text
    if binary:
        padded = binary + b'\0' * (-len(binary) % 4)
        chunks += struct.pack('<II', len(padded), BIN_CHUNK) + padded
    return struct.pack('<III', MAGIC, 2, 12 + len(chunks)) + chunks


def element_bytes(document, binary, accessor):
    """The exact bytes of every element of an accessor, stride removed."""
    size = COMPONENT_SIZE[accessor['componentType']] * COMPONENTS[accessor['type']]
    data = b''
    if 'bufferView' in accessor:
        view = document['bufferViews'][accessor['bufferView']]
        start = view.get('byteOffset', 0) + accessor.get('byteOffset', 0)
        stride = view.get('byteStride') or size
        end = start + stride * (accessor['count'] - 1) + size
        if end > view.get('byteOffset', 0) + view['byteLength'] or end > len(binary):
            raise PruneError('an accessor reads past its buffer view')
        data = b''.join(binary[start + i * stride:start + i * stride + size] for i in range(accessor['count'])) \
            if stride != size else binary[start:end]
    sparse = accessor.get('sparse')
    if sparse:
        for part in ('indices', 'values'):
            view = document['bufferViews'][sparse[part]['bufferView']]
            start = view.get('byteOffset', 0) + sparse[part].get('byteOffset', 0)
            data += binary[start:start + view['byteLength']]
    return data


def resolved_scene(document, binary):
    """The default scene with every reference replaced by what it designates."""
    scene = document['scenes'][document.get('scene', 0)]
    order = []

    def walk(index):
        order.append(index)
        for child in document['nodes'][index].get('children', []):
            walk(child)
    for root in scene.get('nodes', []):
        walk(root)
    position = {index: rank for rank, index in enumerate(order)}

    def accessor(index):
        item = {k: v for k, v in document['accessors'][index].items() if k not in ('bufferView', 'byteOffset', 'sparse')}
        if 'sparse' in document['accessors'][index]:
            item['sparseCount'] = document['accessors'][index]['sparse']['count']
        item['sha256'] = hashlib.sha256(element_bytes(document, binary, document['accessors'][index])).hexdigest()
        return item

    def image(index):
        item = {k: v for k, v in document['images'][index].items() if k != 'bufferView'}
        view = document['bufferViews'][document['images'][index]['bufferView']]
        start = view.get('byteOffset', 0)
        item['sha256'] = hashlib.sha256(binary[start:start + view['byteLength']]).hexdigest()
        return item

    def texture(index):
        item = dict(document['textures'][index])
        if 'source' in item:
            item['source'] = image(item['source'])
        if 'sampler' in item:
            item['sampler'] = document['samplers'][item['sampler']]
        return item

    def material(index):
        item = json.loads(json.dumps(document['materials'][index]))
        for info in texture_infos(item):
            info['index'] = texture(info['index'])
        return item

    def mesh(index):
        item = json.loads(json.dumps(document['meshes'][index]))
        for primitive in item['primitives']:
            primitive['attributes'] = {k: accessor(v) for k, v in primitive['attributes'].items()}
            primitive['targets'] = [{k: accessor(v) for k, v in target.items()} for target in primitive.get('targets', [])]
            if 'indices' in primitive:
                primitive['indices'] = accessor(primitive['indices'])
            if 'material' in primitive:
                primitive['material'] = material(primitive['material'])
        return item

    def skin(index):
        item = dict(document['skins'][index])
        item['joints'] = [position[joint] for joint in item['joints']]
        if 'skeleton' in item:
            item['skeleton'] = position[item['skeleton']]
        if 'inverseBindMatrices' in item:
            item['inverseBindMatrices'] = accessor(item['inverseBindMatrices'])
        return item

    def node(index):
        item = dict(document['nodes'][index])
        item['children'] = [node(child) for child in item.get('children', [])]
        if 'mesh' in item:
            item['mesh'] = mesh(item['mesh'])
        if 'skin' in item:
            item['skin'] = skin(item['skin'])
        if 'camera' in item:
            item['camera'] = document['cameras'][item['camera']]
        return item

    animations = []
    for animation in document.get('animations', []):
        targets = {channel['target'].get('node') for channel in animation['channels']}
        if targets <= set(order):
            item = json.loads(json.dumps(animation))
            for channel in item['channels']:
                channel['target']['node'] = position[channel['target']['node']]
            for sampler in item['samplers']:
                sampler['input'], sampler['output'] = accessor(sampler['input']), accessor(sampler['output'])
            animations.append(item)
    head = {k: v for k, v in scene.items() if k != 'nodes'}
    return {'scene': head, 'nodes': [node(root) for root in scene.get('nodes', [])], 'animations': animations,
            'asset': document.get('asset'), 'extras': document.get('extras'),
            'extensionsRequired': sorted(document.get('extensionsRequired', []))}


def count(document):
    return {name: len(document.get(name, [])) for name in ('scenes', 'nodes', 'meshes', 'materials', 'images', 'accessors')}


def prune_file(path, output=None, dry_run=False):
    path = Path(path)
    original = path.read_bytes()
    document, binary = read_glb(original)
    pruned, packed, used = prune_document(document, binary)
    complete = all(len(used[name]) == len(document.get(name, [])) for name in COLLECTIONS)
    result = original if complete and document.get('scene', 0) == 0 else write_glb(pruned, packed)
    check, check_binary = read_glb(result)
    if resolved_scene(check, check_binary) != resolved_scene(document, binary):
        raise PruneError('the default scene changed while pruning')
    for old, new in ((old, new) for new, old in enumerate(sorted(used['bufferViews']))):
        before, after = document['bufferViews'][old], check['bufferViews'][new]
        if binary[before.get('byteOffset', 0):before.get('byteOffset', 0) + before['byteLength']] != \
                check_binary[after.get('byteOffset', 0):after.get('byteOffset', 0) + after['byteLength']]:
            raise PruneError(f'buffer view {old} changed while pruning')
    dropped = [scene.get('name', str(index)) for index, scene in enumerate(document['scenes'])
               if index != document.get('scene', 0)]
    report = {'file': str(path), 'bytesBefore': len(original), 'bytesAfter': len(result),
              'sha256Before': hashlib.sha256(original).hexdigest(), 'sha256After': hashlib.sha256(result).hexdigest(),
              'before': count(document), 'after': count(check), 'droppedScenes': dropped,
              'keptScene': document['scenes'][document.get('scene', 0)].get('name'),
              'keptBufferViewsIdentical': len(used['bufferViews']), 'changed': result != original}
    target = Path(output) if output else path
    if not dry_run and (result != original or target != path):
        handle, temporary = tempfile.mkstemp(prefix=f'.{target.name}.', suffix='.tmp', dir=target.parent)
        try:
            with os.fdopen(handle, 'wb') as stream:
                stream.write(result)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, path.stat().st_mode & 0o777)
            os.replace(temporary, target)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description='Keep only the default scene of GLB files.')
    parser.add_argument('files', nargs='+', type=Path)
    parser.add_argument('--output', type=Path, help='write the result here (single input only)')
    parser.add_argument('--dry-run', action='store_true', help='verify and report without writing')
    args = parser.parse_args(argv)
    if args.output and len(args.files) != 1:
        parser.error('--output needs exactly one input file')
    status = 0
    for path in args.files:
        try:
            report = prune_file(path, args.output, args.dry_run)
        except (PruneError, OSError, ValueError, KeyError, IndexError) as error:
            print(f'{path}: {error}', file=sys.stderr)
            status = 1
            continue
        print(json.dumps(report, ensure_ascii=False))
    return status


if __name__ == '__main__':
    sys.exit(main())
