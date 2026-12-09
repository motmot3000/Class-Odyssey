/* Builds the runtime catalogue that the game and the workshop download from
 * the authoring GLB written by Blender (assets/character-stylized/catalogue.glb).
 * The authoring file stays untouched: Blender tools import it and the tests
 * read its extras.
 *
 * - Sibling mesh nodes that are always shown or hidden together (same
 *   RUNTIME_KEYS extras) become one node with one primitive per material, so
 *   a look costs a few dozen draw calls instead of hundreds.
 * - Positions share one 16-bit grid (KHR_mesh_quantization): one dequantizing
 *   translation and uniform scale per node, so seams between parts stay
 *   watertight. Normals are octahedral, texture coordinates 16-bit when they
 *   fit [0, 1] and filtered floats otherwise.
 * - Every stream is EXT_meshopt_compression encoded, then decoded again with
 *   the decoder three.js ships and checked against the source.
 * - Identical images and texture entries are shared.
 * - Vertex streams no material reads (COLOR_1.., TEXCOORD_1.. here) are dropped.
 * - A Brotli copy (.br) goes next to it: server/static.mjs sends it to the
 *   browsers that accept it once it has checked that it decodes to the GLB.
 *
 * Usage: node tools/optimize-catalogue.mjs [authoring.glb] [runtime.glb]
 */
import { createHash } from 'node:crypto';
import { readFileSync, renameSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import zlib from 'node:zlib';
import { Matrix3, Matrix4, Quaternion, Vector3 } from 'three';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { MeshoptEncoder } from 'meshoptimizer/encoder';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

/* Every extra the browser reads from a node: what visiblePart()
 * (src/items-3d-model.mjs) tests, and the head framing of the viewer. Nodes
 * merge only when all of them match. */
export const RUNTIME_KEYS = ['shop_slot', 'shop_id', 'fit_persona', 'arm_pose', 'back_fit', 'hat_fit', 'ear_fit', 'core_part', 'part', 'hand_side', 'head_bounds_min', 'head_bounds_max'];
const POSITION_BITS = 16;
const NORMAL_BITS = 10;
const TEXCOORD_FLOAT_BITS = 20;
/* Worst case of a 16-bit grid over the ~2.1 m catalogue is 0.03 mm; refuse to
 * write anything that strays further than this from the authoring geometry. */
const MAX_POSITION_ERROR = 0.0002;

const GLB_MAGIC = 0x46546c67;
const CHUNK_JSON = 0x4e4f534a;
const CHUNK_BIN = 0x004e4942;
const ARRAY_BUFFER = 34962;
const ELEMENT_ARRAY_BUFFER = 34963;
const COMPONENTS = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };
const TYPED = { 5120: Int8Array, 5121: Uint8Array, 5122: Int16Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
const SRGB_SLOTS = new Set(['baseColorTexture', 'emissiveTexture', 'specularColorTexture', 'sheenColorTexture', 'diffuseTexture', 'specularGlossinessTexture']);

function readGlb(bytes) {
  if (bytes.readUInt32LE(0) !== GLB_MAGIC || bytes.readUInt32LE(4) !== 2) throw new Error('not a glTF 2.0 binary');
  const jsonLength = bytes.readUInt32LE(12);
  if (bytes.readUInt32LE(16) !== CHUNK_JSON) throw new Error('first GLB chunk is not JSON');
  const json = JSON.parse(bytes.toString('utf8', 20, 20 + jsonLength));
  const binHeader = 20 + jsonLength;
  if (bytes.readUInt32LE(binHeader + 4) !== CHUNK_BIN) throw new Error('second GLB chunk is not BIN');
  return { json, bin: bytes.subarray(binHeader + 8, binHeader + 8 + bytes.readUInt32LE(binHeader)) };
}

function readAccessor(json, bin, index) {
  const accessor = json.accessors[index];
  if (accessor.sparse || accessor.bufferView === undefined) throw new Error(`accessor ${index} is sparse or empty`);
  const view = json.bufferViews[accessor.bufferView];
  const Typed = TYPED[accessor.componentType];
  const components = COMPONENTS[accessor.type];
  const elementBytes = components * Typed.BYTES_PER_ELEMENT;
  const stride = view.byteStride || elementBytes;
  const start = (view.byteOffset || 0) + (accessor.byteOffset || 0);
  const array = new Typed(accessor.count * components);
  const bytes = new Uint8Array(array.buffer);
  if (stride === elementBytes) bytes.set(bin.subarray(start, start + accessor.count * elementBytes));
  else for (let i = 0; i < accessor.count; i++) bytes.set(bin.subarray(start + i * stride, start + i * stride + elementBytes), i * elementBytes);
  return { array, components, normalized: accessor.normalized === true, componentType: accessor.componentType, type: accessor.type };
}

function nodeMatrix(node) {
  if (node.matrix) return new Matrix4().fromArray(node.matrix);
  return new Matrix4().compose(new Vector3().fromArray(node.translation || [0, 0, 0]), new Quaternion().fromArray(node.rotation || [0, 0, 0, 1]), new Vector3().fromArray(node.scale || [1, 1, 1]));
}

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const runtimeKey = (extras = {}) => JSON.stringify(RUNTIME_KEYS.map(key => (key in extras ? extras[key] : '\u0000absent')));

function walkTextures(value, visit, slot = '') {
  if (!value || typeof value !== 'object') return;
  if (slot.endsWith('Texture') && Number.isInteger(value.index)) visit(value, slot);
  for (const [key, child] of Object.entries(value)) walkTextures(child, visit, key);
}

/* Texture coordinate sets some texture reads. Of the colour sets, three.js
 * shaders only read COLOR_0. */
function usedTexCoords(materials) {
  const used = new Set([0]);
  for (const material of materials) walkTextures(material, info => used.add(info.texCoord || 0));
  return used;
}

function keptAttributes(primitive, texCoords) {
  return Object.keys(primitive.attributes).filter(name => {
    if (name === 'POSITION' || name === 'NORMAL' || name === 'COLOR_0') return true;
    const texCoord = /^TEXCOORD_(\d+)$/.exec(name);
    return Boolean(texCoord) && texCoords.has(Number(texCoord[1]));
  }).sort();
}

/* One shared, meshopt-compressed bufferView per layout. */
class Streams {
  constructor() { this.map = new Map(); }
  add(layout, bytes) {
    let stream = this.map.get(layout.key);
    if (!stream) this.map.set(layout.key, stream = { ...layout, chunks: [], length: 0 });
    const offset = stream.length;
    stream.chunks.push(bytes);
    stream.length += bytes.byteLength;
    return { stream, offset };
  }
}

function concat(chunks, length) {
  const out = new Uint8Array(length);
  let offset = 0;
  for (const chunk of chunks) { out.set(new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength), offset); offset += chunk.byteLength; }
  return out;
}

function sha256(bytes) { return createHash('sha256').update(bytes).digest('hex'); }

async function main(sourceFile = path.join(ROOT, 'assets/character-stylized/catalogue.glb'), targetFile = path.join(ROOT, 'assets/character-stylized/catalogue.runtime.glb')) {
  const started = Date.now();
  await MeshoptEncoder.ready;
  await MeshoptDecoder.ready;
  const sourceBytes = readFileSync(sourceFile);
  const { json, bin } = readGlb(sourceBytes);
  // Only the default scene is rendered by GLTFLoader.load(); the rest is dropped.
  const scene = json.scenes[json.scene || 0];
  if (json.skins?.length || json.animations?.length || json.cameras?.length) throw new Error('skins, animations and cameras are not supported');
  for (const node of scene.nodes.map(index => json.nodes[index])) {
    if (node.children?.length) throw new Error(`node hierarchy is not supported: ${node.name}`);
    if (node.skin !== undefined || node.camera !== undefined || node.weights) throw new Error(`unsupported node: ${node.name}`);
  }
  const texCoords = usedTexCoords(json.materials);

  // Group sibling mesh nodes by what decides their visibility, in source order.
  const groups = new Map();
  for (const index of scene.nodes) {
    const node = json.nodes[index];
    if (node.mesh === undefined) continue;
    for (const primitive of json.meshes[node.mesh].primitives) {
      if ((primitive.mode ?? 4) !== 4) throw new Error(`${node.name}: only triangle lists are supported`);
      if (primitive.targets?.length || primitive.extensions) throw new Error(`${node.name}: morph targets and primitive extensions are not supported`);
      if (primitive.indices === undefined || primitive.attributes.NORMAL === undefined) throw new Error(`${node.name}: every primitive needs indices and normals`);
      if ([primitive.attributes.POSITION, primitive.attributes.NORMAL].some(accessor => json.accessors[accessor].componentType !== 5126)) throw new Error(`${node.name}: positions and normals must be floats`);
    }
    const key = runtimeKey(node.extras);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(node);
  }

  // One grid for every position keeps coincident vertices of different parts coincident.
  const lower = [Infinity, Infinity, Infinity], upper = [-Infinity, -Infinity, -Infinity];
  const point = new Vector3();
  for (const nodes of groups.values()) for (const node of nodes) {
    const matrix = nodeMatrix(node);
    for (const primitive of json.meshes[node.mesh].primitives) {
      const { min, max } = json.accessors[primitive.attributes.POSITION];
      for (const x of [min[0], max[0]]) for (const y of [min[1], max[1]]) for (const z of [min[2], max[2]]) {
        point.set(x, y, z).applyMatrix4(matrix);
        for (let c = 0; c < 3; c++) { lower[c] = Math.min(lower[c], point.getComponent(c)); upper[c] = Math.max(upper[c], point.getComponent(c)); }
      }
    }
  }
  const levels = 2 ** POSITION_BITS - 1;
  const step = Math.max(...upper.map((value, c) => value - lower[c])) / levels;
  const origin = lower;

  const streams = new Streams();
  const accessors = [];
  const meshes = [];
  const nodes = [];
  const checks = [];
  let maxPositionError = 0, maxNormalError = 0, maxTexCoordError = 0, triangles = 0, primitivesOut = 0;

  function addAccessor(layout, bytes, definition) {
    const { stream, offset } = streams.add(layout, bytes);
    accessors.push({ ...definition, stream, byteOffset: offset });
    return accessors.length - 1;
  }

  // Merge per material and per surviving attribute layout.
  function buildMesh(members, label) {
    const batches = new Map();
    for (const node of members) {
      const matrix = nodeMatrix(node);
      const normalMatrix = new Matrix3().getNormalMatrix(matrix);
      const mirrored = matrix.determinant() < 0;
      for (const primitive of json.meshes[node.mesh].primitives) {
        const names = keptAttributes(primitive, texCoords);
        const layout = names.map(name => {
          const accessor = json.accessors[primitive.attributes[name]];
          return `${name}:${accessor.componentType}:${accessor.type}:${accessor.normalized === true}`;
        }).join('|');
        const batchKey = `${primitive.material}|${layout}`;
        if (!batches.has(batchKey)) batches.set(batchKey, { material: primitive.material, names, parts: [] });
        batches.get(batchKey).parts.push({ node, primitive, matrix, normalMatrix, mirrored });
      }
    }
    const primitives = [];
    for (const batch of batches.values()) {
      const parts = batch.parts.map(part => ({
        ...part,
        position: readAccessor(json, bin, part.primitive.attributes.POSITION).array,
        normal: readAccessor(json, bin, part.primitive.attributes.NORMAL).array,
        indices: readAccessor(json, bin, part.primitive.indices).array,
        extra: batch.names.filter(name => name !== 'POSITION' && name !== 'NORMAL').map(name => [name, readAccessor(json, bin, part.primitive.attributes[name])])
      }));
      const vertexCount = parts.reduce((sum, part) => sum + part.position.length / 3, 0);
      const indexCount = parts.reduce((sum, part) => sum + part.indices.length, 0);
      const world = new Float64Array(vertexCount * 3);
      const normals = new Float32Array(vertexCount * 4);
      const indices = new Uint32Array(indexCount);
      const extraArrays = new Map();
      for (const [name, sample] of parts[0].extra) extraArrays.set(name, { ...sample, array: new sample.array.constructor(vertexCount * sample.components) });
      let base = 0, cursor = 0;
      const e = new Float64Array(16), n = new Float64Array(9);
      for (const part of parts) {
        e.set(part.matrix.elements); n.set(part.normalMatrix.elements);
        const count = part.position.length / 3;
        for (let i = 0; i < count; i++) {
          const x = part.position[3 * i], y = part.position[3 * i + 1], z = part.position[3 * i + 2];
          const o = 3 * (base + i);
          world[o] = e[0] * x + e[4] * y + e[8] * z + e[12];
          world[o + 1] = e[1] * x + e[5] * y + e[9] * z + e[13];
          world[o + 2] = e[2] * x + e[6] * y + e[10] * z + e[14];
          const a = part.normal[3 * i], b = part.normal[3 * i + 1], c = part.normal[3 * i + 2];
          const nx = n[0] * a + n[3] * b + n[6] * c, ny = n[1] * a + n[4] * b + n[7] * c, nz = n[2] * a + n[5] * b + n[8] * c;
          const length = Math.hypot(nx, ny, nz) || 1;
          normals[4 * (base + i)] = nx / length; normals[4 * (base + i) + 1] = ny / length; normals[4 * (base + i) + 2] = nz / length;
        }
        for (const [name, source] of part.extra) extraArrays.get(name).array.set(source.array, base * source.components);
        // A mirrored transform baked into the vertices must keep the faces' front side.
        for (let t = 0; t < part.indices.length; t += 3) {
          indices[cursor + t] = base + part.indices[t];
          indices[cursor + t + 1] = base + part.indices[t + (part.mirrored ? 2 : 1)];
          indices[cursor + t + 2] = base + part.indices[t + (part.mirrored ? 1 : 2)];
        }
        base += count; cursor += part.indices.length;
      }

      // Vertex-cache order, except for blended surfaces whose draw order is visible.
      const material = json.materials[batch.material];
      let remap = null;
      if ((material?.alphaMode || 'OPAQUE') === 'OPAQUE') {
        const [table, unique] = MeshoptEncoder.reorderMesh(indices, true, true);
        remap = new Uint32Array(vertexCount).fill(0xffffffff);
        remap.set(table);
        let next = unique;
        // Unreferenced vertices still bound the part: keep them, after the used ones.
        for (let i = 0; i < vertexCount; i++) if (remap[i] === 0xffffffff) remap[i] = next++;
        if (next !== vertexCount) throw new Error(`${label}: vertex remap lost vertices`);
      }
      const order = (array, components) => {
        if (!remap) return array;
        const out = new array.constructor(array.length);
        for (let i = 0; i < vertexCount; i++) for (let c = 0; c < components; c++) out[remap[i] * components + c] = array[i * components + c];
        return out;
      };
      const worldOrdered = order(world, 3);
      const normalOrdered = order(normals, 4);

      const quantized = new Uint16Array(vertexCount * 4);
      const qmin = [65535, 65535, 65535], qmax = [0, 0, 0];
      for (let i = 0; i < vertexCount; i++) for (let c = 0; c < 3; c++) {
        const q = Math.min(levels, Math.max(0, Math.round((worldOrdered[3 * i + c] - origin[c]) / step)));
        quantized[4 * i + c] = q;
        if (q < qmin[c]) qmin[c] = q;
        if (q > qmax[c]) qmax[c] = q;
      }
      const attributes = {};
      attributes.POSITION = addAccessor({ key: 'position', stride: 8, mode: 'ATTRIBUTES', filter: 'NONE', target: ARRAY_BUFFER }, quantized,
        { componentType: 5123, type: 'VEC3', count: vertexCount, min: qmin, max: qmax });
      checks.push({ kind: 'position', accessor: accessors.length - 1, expected: worldOrdered });
      attributes.NORMAL = addAccessor({ key: 'normal', stride: 8, mode: 'ATTRIBUTES', filter: 'OCTAHEDRAL', target: ARRAY_BUFFER },
        MeshoptEncoder.encodeFilterOct(normalOrdered, vertexCount, 8, NORMAL_BITS), { componentType: 5122, type: 'VEC3', count: vertexCount, normalized: true });
      checks.push({ kind: 'normal', accessor: accessors.length - 1, expected: normalOrdered });

      for (const [name, sample] of extraArrays) {
        const values = order(sample.array, sample.components);
        if (name.startsWith('TEXCOORD_')) {
          let inside = true;
          for (const value of values) if (!(value >= 0 && value <= 1)) { inside = false; break; }
          if (sample.componentType !== 5126) throw new Error(`${label}: unexpected ${name} layout`);
          if (inside) {
            const uv = new Uint16Array(values.length);
            for (let i = 0; i < values.length; i++) uv[i] = Math.round(values[i] * 65535);
            attributes[name] = addAccessor({ key: 'uv16', stride: 4, mode: 'ATTRIBUTES', filter: 'NONE', target: ARRAY_BUFFER }, uv,
              { componentType: 5123, type: 'VEC2', count: vertexCount, normalized: true });
          } else {
            attributes[name] = addAccessor({ key: 'uv32', stride: 8, mode: 'ATTRIBUTES', filter: 'EXPONENTIAL', target: ARRAY_BUFFER },
              MeshoptEncoder.encodeFilterExp(values, vertexCount, 8, TEXCOORD_FLOAT_BITS, 'Separate'), { componentType: 5126, type: 'VEC2', count: vertexCount });
          }
          checks.push({ kind: 'texcoord', accessor: accessors.length - 1, expected: values });
        } else {
          // Vertex colours keep their exact layout: three.js derives vertex alpha from it.
          const elementBytes = sample.components * values.BYTES_PER_ELEMENT;
          const stride = Math.ceil(elementBytes / 4) * 4;
          const padded = new Uint8Array(vertexCount * stride);
          const source = new Uint8Array(values.buffer, values.byteOffset, values.byteLength);
          for (let i = 0; i < vertexCount; i++) padded.set(source.subarray(i * elementBytes, (i + 1) * elementBytes), i * stride);
          attributes[name] = addAccessor({ key: `color-${sample.componentType}-${sample.components}`, stride, mode: 'ATTRIBUTES', filter: 'NONE', target: ARRAY_BUFFER }, padded,
            { componentType: sample.componentType, type: sample.type, count: vertexCount, ...(sample.normalized ? { normalized: true } : {}) });
          checks.push({ kind: 'bytes', accessor: accessors.length - 1, expected: padded });
        }
      }
      const wide = vertexCount > 65536;
      const indexArray = wide ? indices : Uint16Array.from(indices);
      const indicesAccessor = addAccessor({ key: wide ? 'index32' : 'index16', stride: wide ? 4 : 2, mode: 'TRIANGLES', filter: 'NONE', target: ELEMENT_ARRAY_BUFFER }, indexArray,
        { componentType: wide ? 5125 : 5123, type: 'SCALAR', count: indexCount });
      checks.push({ kind: 'triangles', accessor: indicesAccessor, expected: indexArray });
      primitives.push({ attributes, indices: indicesAccessor, ...(batch.material !== undefined ? { material: batch.material } : {}) });
      triangles += indexCount / 3;
      primitivesOut++;
    }
    meshes.push({ name: label, primitives });
    return meshes.length - 1;
  }

  /* A part that is byte for byte the same, at the same place, in several
   * groups (a lock shared by two hat fits, boots shared by both heroes) is
   * stored once: each of those groups gets a node that references the same
   * mesh. Parts that occur more than once inside one group stay per group. */
  const groupList = [...groups.values()];
  const contentOf = new Map(), occurrences = new Map();
  groupList.forEach((members, group) => {
    for (const node of members) {
      const hash = createHash('sha256').update(JSON.stringify([node.translation, node.rotation, node.scale, node.matrix]));
      for (const primitive of json.meshes[node.mesh].primitives) {
        const accessorsUsed = [...keptAttributes(primitive, texCoords).map(name => [name, primitive.attributes[name]]), ['indices', primitive.indices]];
        hash.update(JSON.stringify([primitive.material, primitive.mode]));
        for (const [name, index] of accessorsUsed) {
          const accessor = readAccessor(json, bin, index);
          hash.update(JSON.stringify([name, accessor.componentType, accessor.type, accessor.normalized])).update(new Uint8Array(accessor.array.buffer));
        }
      }
      const content = hash.digest('hex');
      contentOf.set(node, content);
      if (!occurrences.has(content)) occurrences.set(content, new Map());
      const counts = occurrences.get(content);
      counts.set(group, (counts.get(group) || 0) + 1);
    }
  });
  const sharedMeshes = new Map();
  let sharedNodes = 0;
  groupList.forEach((members, group) => {
    const extras = { ...members[0].extras };
    for (const name of Object.keys(extras)) if (!members.every(node => node.extras && name in node.extras && same(node.extras[name], extras[name]))) delete extras[name];
    const label = members.length === 1 ? members[0].name
      : [extras.shop_slot, extras.shop_id, extras.fit_persona, ...['part', 'core_part', 'hand_side', 'arm_pose', 'back_fit', 'hat_fit', 'ear_fit'].filter(name => extras[name] !== undefined).map(name => `${name}=${extras[name]}`)].join(' ');
    const buckets = new Map();
    for (const node of members) {
      const counts = occurrences.get(contentOf.get(node));
      const shared = counts.size > 1 && [...counts.values()].every(count => count === 1);
      const signature = shared ? [...counts.keys()].sort((a, b) => a - b).join(',') : '';
      if (!buckets.has(signature)) buckets.set(signature, []);
      buckets.get(signature).push(node);
    }
    for (const [signature, bucket] of buckets) {
      let mesh = signature ? sharedMeshes.get(signature) : undefined;
      if (mesh === undefined) {
        mesh = buildMesh(bucket, signature ? `${label} (shared)` : label);
        if (signature) sharedMeshes.set(signature, mesh);
      }
      if (signature) sharedNodes++;
      nodes.push({ name: signature ? `${label} (shared)` : label, mesh, translation: origin, scale: [step, step, step], extras });
    }
  });

  // Shared images and texture entries. Bytes only merge when every use agrees
  // on colour space: three.js keeps one texture object per image and sampler.
  // A texture names its image directly or through an extension (EXT_texture_webp...).
  const imagesOf = texture => [texture.source, ...Object.values(texture.extensions || {}).map(extension => extension?.source)].filter(Number.isInteger);
  const roles = new Map();
  for (const material of json.materials) walkTextures(material, (info, slot) => {
    for (const image of imagesOf(json.textures[info.index])) {
      if (!roles.has(image)) roles.set(image, new Set());
      roles.get(image).add(SRGB_SLOTS.has(slot) ? 'srgb' : 'linear');
    }
  });
  const imageOut = [], imageMap = new Map(), imageByHash = new Map(), imageBytes = [];
  json.images.forEach((image, index) => {
    if (image.uri !== undefined) throw new Error('external images are not supported');
    const view = json.bufferViews[image.bufferView];
    const bytes = bin.subarray(view.byteOffset || 0, (view.byteOffset || 0) + view.byteLength);
    const key = `${image.mimeType}|${[...(roles.get(index) || [])].sort().join(',')}|${sha256(bytes)}`;
    if (imageByHash.has(key)) { imageMap.set(index, imageByHash.get(key)); return; }
    imageByHash.set(key, imageOut.length);
    imageMap.set(index, imageOut.length);
    imageOut.push({ ...image });
    imageBytes.push(bytes);
  });
  const textureOut = [], textureMap = new Map(), textureByKey = new Map();
  json.textures.forEach((texture, index) => {
    const next = structuredClone(texture);
    if (Number.isInteger(next.source)) next.source = imageMap.get(next.source);
    for (const extension of Object.values(next.extensions || {})) if (Number.isInteger(extension?.source)) extension.source = imageMap.get(extension.source);
    const key = JSON.stringify(next, (name, value) => (name === 'name' ? undefined : value));
    if (!textureByKey.has(key)) { textureByKey.set(key, textureOut.length); textureOut.push(next); }
    textureMap.set(index, textureByKey.get(key));
  });
  const materials = structuredClone(json.materials);
  for (const material of materials) walkTextures(material, info => { info.index = textureMap.get(info.index); });

  // Binary layout: compressed streams, then images. The fallback buffer only
  // declares the decoded sizes; it carries no data.
  const chunks = [];
  let binLength = 0, fallbackLength = 0;
  const pad4 = () => { const extra = (4 - (binLength % 4)) % 4; if (extra) { chunks.push(new Uint8Array(extra)); binLength += extra; } };
  const bufferViews = [];
  for (const stream of streams.map.values()) {
    const raw = concat(stream.chunks, stream.length);
    const count = stream.length / stream.stride;
    const encoded = MeshoptEncoder.encodeGltfBuffer(raw, count, stream.stride, stream.mode);
    const decoded = new Uint8Array(count * stream.stride);
    MeshoptDecoder.decodeGltfBuffer(decoded, count, stream.stride, encoded, stream.mode, stream.filter === 'NONE' ? undefined : stream.filter);
    stream.decoded = decoded;
    stream.view = bufferViews.length;
    bufferViews.push({
      buffer: 1, byteOffset: fallbackLength, byteLength: stream.length,
      ...(stream.target === ARRAY_BUFFER ? { byteStride: stream.stride } : {}), target: stream.target,
      extensions: { EXT_meshopt_compression: { buffer: 0, byteOffset: binLength, byteLength: encoded.byteLength, byteStride: stream.stride, mode: stream.mode, count, ...(stream.filter !== 'NONE' ? { filter: stream.filter } : {}) } }
    });
    chunks.push(encoded); binLength += encoded.byteLength; pad4();
    fallbackLength += Math.ceil(stream.length / 4) * 4;
  }
  imageOut.forEach((image, index) => {
    bufferViews.push({ buffer: 0, byteOffset: binLength, byteLength: imageBytes[index].byteLength });
    image.bufferView = bufferViews.length - 1;
    chunks.push(imageBytes[index]); binLength += imageBytes[index].byteLength; pad4();
  });

  // Round trip through the browser's decoder before anything is written.
  for (const check of checks) {
    const accessor = accessors[check.accessor];
    const { stream } = accessor;
    const components = COMPONENTS[accessor.type];
    const Typed = TYPED[accessor.componentType];
    const elementBytes = components * Typed.BYTES_PER_ELEMENT;
    const read = (i, c) => new DataView(stream.decoded.buffer, accessor.byteOffset + i * stream.stride + c * Typed.BYTES_PER_ELEMENT, Typed.BYTES_PER_ELEMENT);
    if (check.kind === 'position') {
      const decoded = new Uint16Array(stream.decoded.buffer, accessor.byteOffset, accessor.count * 4);
      for (let i = 0; i < accessor.count; i++) for (let c = 0; c < 3; c++) {
        maxPositionError = Math.max(maxPositionError, Math.abs(origin[c] + decoded[4 * i + c] * step - check.expected[3 * i + c]));
      }
    } else if (check.kind === 'normal') {
      const decoded = new Int16Array(stream.decoded.buffer, accessor.byteOffset, accessor.count * 4);
      for (let i = 0; i < accessor.count; i++) {
        const x = decoded[4 * i] / 32767, y = decoded[4 * i + 1] / 32767, z = decoded[4 * i + 2] / 32767;
        const length = Math.hypot(x, y, z);
        if (!check.expected[4 * i] && !check.expected[4 * i + 1] && !check.expected[4 * i + 2]) continue;
        const dot = (x * check.expected[4 * i] + y * check.expected[4 * i + 1] + z * check.expected[4 * i + 2]) / length;
        maxNormalError = Math.max(maxNormalError, Math.acos(Math.min(1, dot)) * 180 / Math.PI);
      }
    } else if (check.kind === 'texcoord') {
      for (let i = 0; i < accessor.count; i++) for (let c = 0; c < components; c++) {
        const view = read(i, c);
        const value = accessor.componentType === 5126 ? view.getFloat32(0, true) : view.getUint16(0, true) / 65535;
        const expected = check.expected[i * components + c];
        maxTexCoordError = Math.max(maxTexCoordError, Math.abs(value - expected) / Math.max(1, Math.abs(expected)));
      }
    } else if (check.kind === 'bytes') {
      const decoded = stream.decoded.subarray(accessor.byteOffset, accessor.byteOffset + accessor.count * stream.stride);
      for (let i = 0; i < accessor.count; i++) for (let b = 0; b < elementBytes; b++) {
        if (decoded[i * stream.stride + b] !== check.expected[i * stream.stride + b]) throw new Error('vertex colour round trip failed');
      }
    } else {
      // The index codec may rotate a triangle's corners; it keeps the winding.
      const decoded = new Typed(stream.decoded.buffer, accessor.byteOffset, accessor.count);
      const canonical = (a, b, c) => (a <= b && a <= c ? `${a},${b},${c}` : b <= c ? `${b},${c},${a}` : `${c},${a},${b}`);
      for (let t = 0; t < accessor.count; t += 3) {
        const e = check.expected;
        if (canonical(decoded[t], decoded[t + 1], decoded[t + 2]) !== canonical(e[t], e[t + 1], e[t + 2])) throw new Error('index round trip failed');
      }
    }
  }
  if (maxPositionError > MAX_POSITION_ERROR) throw new Error(`position error ${maxPositionError} m exceeds ${MAX_POSITION_ERROR} m`);
  if (maxNormalError > 0.5) throw new Error(`normal error ${maxNormalError}° is too large`);
  if (maxTexCoordError > 2e-5) throw new Error(`texture coordinate error ${maxTexCoordError} is too large`);

  const output = {
    asset: {
      version: '2.0',
      generator: `Class Odyssey tools/optimize-catalogue.mjs (meshoptimizer ${JSON.parse(readFileSync(path.join(ROOT, 'node_modules/meshoptimizer/package.json'))).version})`,
      extras: { source: { file: path.basename(sourceFile), bytes: sourceBytes.length, sha256: sha256(sourceBytes), generator: json.asset?.generator } }
    },
    extensionsUsed: [...new Set([...(json.extensionsUsed || []), 'KHR_mesh_quantization', 'EXT_meshopt_compression'])],
    extensionsRequired: [...new Set([...(json.extensionsRequired || []), 'KHR_mesh_quantization', 'EXT_meshopt_compression'])],
    scene: 0,
    scenes: [{ ...scene, nodes: nodes.map((_, index) => index) }],
    nodes,
    meshes,
    materials,
    ...(textureOut.length ? { textures: textureOut, images: imageOut } : {}),
    ...(json.samplers ? { samplers: json.samplers } : {}),
    accessors: accessors.map(({ stream, ...accessor }) => ({ ...accessor, bufferView: stream.view })),
    bufferViews,
    buffers: [{ byteLength: binLength }, { byteLength: fallbackLength, extensions: { EXT_meshopt_compression: { fallback: true } } }]
  };
  for (const accessor of output.accessors) if (!accessor.byteOffset) delete accessor.byteOffset;
  let jsonBytes = Buffer.from(JSON.stringify(output));
  jsonBytes = Buffer.concat([jsonBytes, Buffer.alloc((4 - (jsonBytes.length % 4)) % 4, 0x20)]);
  const header = Buffer.alloc(20);
  const total = 12 + 8 + jsonBytes.length + 8 + binLength;
  header.writeUInt32LE(GLB_MAGIC, 0); header.writeUInt32LE(2, 4); header.writeUInt32LE(total, 8);
  header.writeUInt32LE(jsonBytes.length, 12); header.writeUInt32LE(CHUNK_JSON, 16);
  const binHeader = Buffer.alloc(8);
  binHeader.writeUInt32LE(binLength, 0); binHeader.writeUInt32LE(CHUNK_BIN, 4);
  const glb = Buffer.concat([header, jsonBytes, binHeader, ...chunks]);
  if (glb.length !== total) throw new Error('GLB length mismatch');
  const temporary = `${targetFile}.tmp-${process.pid}`;
  writeFileSync(temporary, glb);
  renameSync(temporary, targetFile);
  const brotli = zlib.brotliCompressSync(glb, { params: { [zlib.constants.BROTLI_PARAM_QUALITY]: 9, [zlib.constants.BROTLI_PARAM_LGWIN]: 24, [zlib.constants.BROTLI_PARAM_SIZE_HINT]: glb.length } });
  writeFileSync(temporary, brotli);
  renameSync(temporary, `${targetFile}.br`);

  const megabytes = bytes => `${(bytes / 1e6).toFixed(1)} MB`;
  console.log(`${path.relative(ROOT, sourceFile)} (${megabytes(sourceBytes.length)}, ${json.nodes.length} nodes) -> ${path.relative(ROOT, targetFile)} (${megabytes(glb.length)}, Brotli ${megabytes(brotli.length)})`);
  const sourceTriangles = groupList.flat().reduce((sum, node) => sum + json.meshes[node.mesh].primitives.reduce((total, primitive) => total + json.accessors[primitive.indices].count / 3, 0), 0);
  console.log(`  ${nodes.length} nodes for ${groups.size} visibility groups (${sharedNodes} on ${sharedMeshes.size} shared meshes), ${meshes.length} meshes, ${primitivesOut} primitives`);
  console.log(`  ${triangles} stored triangles for ${sourceTriangles} source triangles, ${imageOut.length}/${json.images.length} images, ${textureOut.length}/${json.textures.length} textures`);
  console.log(`  max error: position ${(maxPositionError * 1000).toFixed(4)} mm, normal ${maxNormalError.toFixed(4)}°, texcoord ${maxTexCoordError.toExponential(2)}`);
  for (const stream of streams.map.values()) {
    const view = bufferViews[stream.view];
    console.log(`  ${stream.key.padEnd(14)} ${megabytes(stream.length).padStart(9)} -> ${megabytes(view.extensions.EXT_meshopt_compression.byteLength).padStart(9)}`);
  }
  console.log(`  images ${megabytes(imageBytes.reduce((sum, bytes) => sum + bytes.byteLength, 0))}, JSON ${megabytes(jsonBytes.length)}, ${((Date.now() - started) / 1000).toFixed(1)} s`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) await main(...process.argv.slice(2).map(file => path.resolve(file)));
