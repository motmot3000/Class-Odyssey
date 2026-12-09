/* The browser loads catalogue.runtime.glb, generated from the authoring
 * catalogue by tools/optimize-catalogue.mjs. Both files are decoded here
 * (meshopt streams with the decoder three.js ships) and compared part by
 * part and look by look: what each look shows must not change. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import test from 'node:test';
import { Matrix3, Matrix4, Quaternion, Vector3 } from 'three';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { getShopItems } from '../src/domain.mjs';
import { BASE_CATALOGUE_REVISION, DEFAULT_LOOK, PRESETS, RUNTIME_CATALOGUE_URL, modeledItemIds, visiblePart } from '../src/items-3d-model.mjs';
import { createItemsViewer } from '../src/items-3d-viewer.mjs';
import { RUNTIME_KEYS } from '../tools/optimize-catalogue.mjs';

const RAW = new URL('../assets/character-stylized/catalogue.glb', import.meta.url);
const RUNTIME = new URL('../assets/character-stylized/catalogue.runtime.glb', import.meta.url);
// Largest acceptable displacement of a vertex, in metres.
const TOLERANCE = 0.0002;
const COMPONENTS = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };
const TYPED = { 5120: Int8Array, 5121: Uint8Array, 5122: Int16Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
const NORMALIZE = { 5120: 127, 5121: 255, 5122: 32767, 5123: 65535 };

function parse(bytes) {
  assert.equal(bytes.readUInt32LE(0), 0x46546c67);
  const length = bytes.readUInt32LE(12);
  const json = JSON.parse(bytes.toString('utf8', 20, 20 + length));
  return { json, bin: bytes.subarray(28 + length, 28 + length + bytes.readUInt32LE(20 + length)), views: new Map() };
}

function view(gltf, index) {
  if (!gltf.views.has(index)) {
    const definition = gltf.json.bufferViews[index];
    const meshopt = definition.extensions?.EXT_meshopt_compression;
    let bytes;
    if (meshopt) {
      bytes = new Uint8Array(meshopt.count * meshopt.byteStride);
      const source = gltf.bin.subarray(meshopt.byteOffset || 0, (meshopt.byteOffset || 0) + meshopt.byteLength);
      MeshoptDecoder.decodeGltfBuffer(bytes, meshopt.count, meshopt.byteStride, source, meshopt.mode, meshopt.filter);
    } else {
      assert.equal(definition.buffer, 0);
      bytes = gltf.bin.subarray(definition.byteOffset || 0, (definition.byteOffset || 0) + definition.byteLength);
    }
    gltf.views.set(index, bytes);
  }
  return gltf.views.get(index);
}

/* Accessor values, normalized integers resolved like GLTFLoader does. */
function values(gltf, index) {
  const accessor = gltf.json.accessors[index];
  const definition = gltf.json.bufferViews[accessor.bufferView];
  const Typed = TYPED[accessor.componentType];
  const components = COMPONENTS[accessor.type];
  const stride = (definition.byteStride || components * Typed.BYTES_PER_ELEMENT) / Typed.BYTES_PER_ELEMENT;
  const bytes = view(gltf, accessor.bufferView);
  const source = new Typed(bytes.buffer, bytes.byteOffset + (accessor.byteOffset || 0), (accessor.count - 1) * stride + components);
  if (!accessor.normalized && stride === components) return source;
  const out = new Float64Array(accessor.count * components);
  const scale = accessor.normalized ? NORMALIZE[accessor.componentType] : 1;
  for (let i = 0; i < accessor.count; i++) for (let c = 0; c < components; c++) {
    out[i * components + c] = scale === 1 ? source[i * stride + c] : Math.max(source[i * stride + c] / scale, -1);
  }
  return out;
}

function nodeMatrix(node) {
  if (node.matrix) return new Matrix4().fromArray(node.matrix);
  return new Matrix4().compose(new Vector3().fromArray(node.translation || [0, 0, 0]), new Quaternion().fromArray(node.rotation || [0, 0, 0, 1]), new Vector3().fromArray(node.scale || [1, 1, 1]));
}

const groupKey = (extras = {}) => JSON.stringify(RUNTIME_KEYS.map(key => (key in extras ? extras[key] : null)));

/* Per node, per material: triangles, vertices, world bounds and the sums of
 * corner positions, normals and texture coordinates. Order-independent, so
 * merged and reordered geometry compares with its sources. */
const emptyStat = () => ({ triangles: 0, vertices: 0, min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity], corners: [0, 0, 0], normals: [0, 0, 0], uv: [0, 0] });

function measure(gltf) {
  const meshes = new Map();
  const nodes = [];
  for (const index of gltf.json.scenes[gltf.json.scene || 0].nodes) {
    const node = gltf.json.nodes[index];
    if (node.mesh === undefined) continue;
    const placement = JSON.stringify([node.mesh, node.translation, node.rotation, node.scale, node.matrix]);
    if (!meshes.has(placement)) {
      const matrix = nodeMatrix(node);
      const e = matrix.elements, n = new Matrix3().getNormalMatrix(matrix).elements;
      const parts = new Map();
      for (const primitive of gltf.json.meshes[node.mesh].primitives) {
        const position = values(gltf, primitive.attributes.POSITION);
        const normal = values(gltf, primitive.attributes.NORMAL);
        const uv = primitive.attributes.TEXCOORD_0 === undefined ? null : values(gltf, primitive.attributes.TEXCOORD_0);
        const indices = values(gltf, primitive.indices);
        const count = position.length / 3;
        const world = new Float64Array(position.length);
        const stat = parts.get(primitive.material) || emptyStat();
        const { min, max, normals } = stat;
        for (let i = 0; i < count; i++) {
          const x = position[3 * i], y = position[3 * i + 1], z = position[3 * i + 2];
          const px = e[0] * x + e[4] * y + e[8] * z + e[12], py = e[1] * x + e[5] * y + e[9] * z + e[13], pz = e[2] * x + e[6] * y + e[10] * z + e[14];
          world[3 * i] = px; world[3 * i + 1] = py; world[3 * i + 2] = pz;
          if (px < min[0]) min[0] = px; if (px > max[0]) max[0] = px;
          if (py < min[1]) min[1] = py; if (py > max[1]) max[1] = py;
          if (pz < min[2]) min[2] = pz; if (pz > max[2]) max[2] = pz;
          const a = normal[3 * i], b = normal[3 * i + 1], c = normal[3 * i + 2];
          const nx = n[0] * a + n[3] * b + n[6] * c, ny = n[1] * a + n[4] * b + n[7] * c, nz = n[2] * a + n[5] * b + n[8] * c;
          const length = Math.sqrt(nx * nx + ny * ny + nz * nz) || 1;
          normals[0] += nx / length; normals[1] += ny / length; normals[2] += nz / length;
          if (uv) { stat.uv[0] += uv[2 * i]; stat.uv[1] += uv[2 * i + 1]; }
        }
        let cx = 0, cy = 0, cz = 0;
        for (let t = 0; t < indices.length; t++) { const corner = 3 * indices[t]; cx += world[corner]; cy += world[corner + 1]; cz += world[corner + 2]; }
        stat.corners[0] += cx; stat.corners[1] += cy; stat.corners[2] += cz;
        stat.triangles += indices.length / 3;
        stat.vertices += count;
        parts.set(primitive.material, stat);
      }
      meshes.set(placement, parts);
    }
    nodes.push({ node, key: groupKey(node.extras), parts: meshes.get(placement) });
  }
  return nodes;
}

function sum(target, parts) {
  for (const [material, stat] of parts) {
    const into = target.get(material) || emptyStat();
    into.triangles += stat.triangles;
    into.vertices += stat.vertices;
    for (let k = 0; k < 3; k++) {
      into.min[k] = Math.min(into.min[k], stat.min[k]);
      into.max[k] = Math.max(into.max[k], stat.max[k]);
      into.corners[k] += stat.corners[k];
      into.normals[k] += stat.normals[k];
    }
    into.uv[0] += stat.uv[0]; into.uv[1] += stat.uv[1];
    target.set(material, into);
  }
  return target;
}

function byGroup(nodes) {
  const groups = new Map();
  for (const { key, parts } of nodes) groups.set(key, sum(groups.get(key) || new Map(), parts));
  return groups;
}

function looks() {
  const list = [];
  const outfits = getShopItems('outfit').map(item => item.id);
  const hairs = getShopItems('hair').map(item => item.id);
  const hats = getShopItems('hat').map(item => item.id);
  const accessories = getShopItems('accessory').map(item => item.id);
  const held = [['no-weapon', 'no-shield'], ['medieval-sword', 'no-shield'], ['wooden-staff', 'knight-shield'], ['hunting-bow', 'no-shield'], ['war-hammer', 'dragon-shield']];
  outfits.forEach((skin, o) => {
    for (const persona of ['male', 'female']) {
      held.forEach(([weapon, shield], h) => {
        const hair = hairs[(o + h) % hairs.length];
        const hat = hats[(o * 3 + h) % hats.length];
        const accessory = accessories[(o + 2 * h) % accessories.length];
        list.push({ ...DEFAULT_LOOK, persona, skin, weapon, shield, hair, hat, accessory, hairColor: 'blue-hair', tone: 'dark' });
      });
    }
  });
  for (const persona of ['male', 'female']) for (const hair of hairs) for (const hat of hats) for (const accessory of ['no-accessory', 'elf-ears', 'explorer-cap']) {
    list.push({ ...DEFAULT_LOOK, persona, hair, hat, accessory });
  }
  const shop = ['outfit', 'hat', 'hair', 'accessory', 'weapon', 'shield', 'shoes', 'pet'].flatMap(type => getShopItems(type).map(item => ({ slot: type, id: item.id })));
  for (const persona of ['male', 'female']) {
    for (const preview of shop) list.push({ ...DEFAULT_LOOK, persona, preview });
    for (const shoes of getShopItems('shoes').map(item => item.id)) list.push({ ...DEFAULT_LOOK, persona, shoes });
  }
  return list;
}

let fixture;
async function load() {
  if (!fixture) {
    await MeshoptDecoder.ready;
    const rawBytes = readFileSync(RAW);
    const raw = parse(rawBytes);
    const runtime = parse(readFileSync(RUNTIME));
    const rawSha256 = createHash('sha256').update(rawBytes).digest('hex');
    // Rebuilding the authoring GLB without `npm run build:runtime-catalogue` ships stale parts.
    assert.equal(runtime.json.asset.extras?.source?.sha256, rawSha256, 'catalogue.runtime.glb was built from another catalogue.glb: run npm run build:runtime-catalogue');
    fixture = { rawSha256, raw, runtime, rawNodes: measure(raw), runtimeNodes: measure(runtime) };
  }
  return fixture;
}

test('the runtime merge key covers every node extra the browser reads', () => {
  const read = new Set([...visiblePart.toString().matchAll(/\bdata\.(\w+)/g)].map(([, key]) => key));
  const viewer = readFileSync(new URL('../src/items-3d-viewer.mjs', import.meta.url), 'utf8');
  for (const [, key] of viewer.matchAll(/\bobj\.userData\.(\w+)/g)) read.add(key);
  assert.ok(read.size >= 10);
  for (const key of read) assert.ok(RUNTIME_KEYS.includes(key), `${key} decides what the browser shows but does not split runtime nodes`);
});

test('the viewer loads only a catalogue its caller names, and the live pages name the runtime one', async () => {
  await assert.rejects(createItemsViewer(null, DEFAULT_LOOK), TypeError);
  assert.match(RUNTIME_CATALOGUE_URL, new RegExp(`/assets/character-stylized/catalogue\\.runtime\\.glb\\?v=${BASE_CATALOGUE_REVISION}$`));
  const viewer = readFileSync(new URL('../src/items-3d-viewer.mjs', import.meta.url), 'utf8');
  assert.match(viewer, /\.setMeshoptDecoder\(MeshoptDecoder\)/);
  for (const page of ['../src/odyssey-runtime.mjs', '../src/items-3d.mjs']) {
    const source = readFileSync(new URL(page, import.meta.url), 'utf8');
    assert.match(source, /RUNTIME_CATALOGUE_URL/, page);
    assert.doesNotMatch(source, /\bBASE_CATALOGUE_URL\b/, page);
  }
});

test('the runtime catalogue is generated from the current authoring catalogue', async () => {
  const { raw, runtime } = await load();
  for (const extension of ['EXT_meshopt_compression', 'KHR_mesh_quantization']) assert.ok(runtime.json.extensionsRequired.includes(extension), extension);
  // Materials, their names and the extras the viewer tints by stay as authored.
  const texture = (gltf, info) => {
    const { source, sampler, extensions } = gltf.json.textures[info.index];
    const image = gltf.json.images[Number.isInteger(source) ? source : Object.values(extensions || {}).find(extension => Number.isInteger(extension?.source)).source];
    return { sampler: gltf.json.samplers?.[sampler], mime: image.mimeType, bytes: createHash('sha256').update(view(gltf, image.bufferView)).digest('hex'), texCoord: info.texCoord, scale: info.scale, strength: info.strength };
  };
  const resolve = (gltf, value, slot = '') => {
    if (Array.isArray(value)) return value.map(item => resolve(gltf, item));
    if (!value || typeof value !== 'object') return value;
    if (slot.endsWith('Texture')) return texture(gltf, value);
    return Object.fromEntries(Object.entries(value).map(([name, child]) => [name, resolve(gltf, child, name)]));
  };
  assert.equal(runtime.json.materials.length, raw.json.materials.length);
  raw.json.materials.forEach((material, index) => assert.deepEqual(resolve(runtime, runtime.json.materials[index]), resolve(raw, material), material.name));
  // One dequantizing transform for every node, fine enough for the tolerance.
  const [first] = runtime.json.nodes;
  for (const node of runtime.json.nodes) {
    assert.equal(node.children, undefined);
    assert.deepEqual([node.translation, node.rotation, node.scale, node.matrix], [first.translation, undefined, first.scale, undefined]);
  }
  assert.ok(first.scale[0] * Math.sqrt(3) / 2 < TOLERANCE / 2, `grid step ${first.scale[0]} m`);
});

test('every visibility group keeps its triangles, bounds, normals and texture coordinates', async () => {
  const { rawNodes, runtimeNodes } = await load();
  const before = byGroup(rawNodes), after = byGroup(runtimeNodes);
  assert.deepEqual([...after.keys()].sort(), [...before.keys()].sort());
  for (const [key, materials] of before) {
    const merged = after.get(key);
    assert.deepEqual([...merged.keys()].sort(), [...materials.keys()].sort(), key);
    for (const [material, stat] of materials) {
      const got = merged.get(material);
      const where = `${key} material ${material}`;
      assert.equal(got.triangles, stat.triangles, where);
      assert.equal(got.vertices, stat.vertices, where);
      for (let k = 0; k < 3; k++) {
        assert.ok(Math.abs(got.min[k] - stat.min[k]) <= TOLERANCE && Math.abs(got.max[k] - stat.max[k]) <= TOLERANCE, `${where}: bounds`);
        assert.ok(Math.abs(got.corners[k] - stat.corners[k]) / (3 * stat.triangles) <= TOLERANCE / 4, `${where}: mean corner`);
        assert.ok(Math.abs(got.normals[k] - stat.normals[k]) / stat.vertices <= 0.005, `${where}: mean normal`);
      }
      for (let k = 0; k < 2; k++) assert.ok(Math.abs(got.uv[k] - stat.uv[k]) / stat.vertices <= 1e-4, `${where}: mean texture coordinate`);
    }
  }
  // Each runtime node keeps only extras that all of its source parts share.
  const sources = new Map();
  for (const { node, key } of rawNodes) sources.set(key, [...(sources.get(key) || []), node.extras]);
  for (const { node, key } of runtimeNodes) {
    for (const [name, value] of Object.entries(node.extras)) {
      assert.ok(sources.get(key).every(extras => JSON.stringify(extras[name]) === JSON.stringify(value)), `${node.name}: ${name}`);
    }
  }
});

test('representative looks show the same parts, triangles and silhouette from both catalogues', async () => {
  const { rawNodes, runtimeNodes } = await load();
  const all = looks();
  assert.ok(all.length > 500);
  const exportLooks = Object.values(PRESETS).map(preset => ({ ...DEFAULT_LOOK, ...preset }));
  const shown = (nodes, look, itemsOnly) => {
    const keys = new Set(), materials = new Map();
    for (const entry of nodes) if (visiblePart(entry.node.extras, look, itemsOnly)) { keys.add(entry.key); sum(materials, entry.parts); }
    return { keys, materials };
  };
  let largest = 0;
  for (const [look, itemsOnly] of [...all.map(look => [look, false]), ...exportLooks.map(look => [look, true])]) {
    const before = shown(rawNodes, look, itemsOnly), after = shown(runtimeNodes, look, itemsOnly);
    const where = JSON.stringify(look) + (itemsOnly ? ' items only' : '');
    assert.deepEqual([...after.keys].sort(), [...before.keys].sort(), where);
    assert.deepEqual([...after.materials.keys()].sort(), [...before.materials.keys()].sort(), where);
    const bounds = materials => [...materials.values()].reduce((box, stat) => [0, 1, 2].map(k => [Math.min(box[k][0], stat.min[k]), Math.max(box[k][1], stat.max[k])]), [[Infinity, -Infinity], [Infinity, -Infinity], [Infinity, -Infinity]]);
    const box = bounds(before.materials), got = bounds(after.materials);
    for (const [material, stat] of before.materials) assert.equal(after.materials.get(material).triangles, stat.triangles, `${where} material ${material}`);
    if (before.materials.size) for (let k = 0; k < 3; k++) for (let side = 0; side < 2; side++) assert.ok(Math.abs(got[k][side] - box[k][side]) <= TOLERANCE, `${where}: bounds`);
    largest = Math.max(largest, runtimeNodes.filter(entry => visiblePart(entry.node.extras, look, itemsOnly)).reduce((count, entry) => count + entry.parts.size, 0));
  }
  // The point of merging: a dressed hero is a few dozen draw calls, not hundreds.
  assert.ok(largest <= 120, `${largest} draw calls for one look`);
  assert.ok(modeledItemIds().every(id => runtimeNodes.some(entry => entry.node.extras.shop_id === id) || getShopItems('pet').some(pet => pet.id === id)));
});
