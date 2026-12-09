import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const tool = fileURLToPath(new URL('../tools/prune-glb-scenes.py', import.meta.url));
const skip = spawnSync('python3', ['--version']).error ? 'python3 is required to run tools/prune-glb-scenes.py' : false;

function chunk(data, type) {
  const head = Buffer.alloc(8);
  head.writeUInt32LE(data.length, 0);
  head.writeUInt32LE(type, 4);
  return Buffer.concat([head, data]);
}

function glb(json, bin) {
  const text = Buffer.from(JSON.stringify(json));
  const chunks = Buffer.concat([
    chunk(Buffer.concat([text, Buffer.alloc((4 - text.length % 4) % 4, 0x20)]), 0x4e4f534a),
    chunk(Buffer.concat([bin, Buffer.alloc((4 - bin.length % 4) % 4)]), 0x004e4942)
  ]);
  const header = Buffer.alloc(12);
  header.writeUInt32LE(0x46546c67, 0);
  header.writeUInt32LE(2, 4);
  header.writeUInt32LE(12 + chunks.length, 8);
  return Buffer.concat([header, chunks]);
}

function readGlb(data) {
  assert.equal(data.readUInt32LE(0), 0x46546c67);
  assert.equal(data.readUInt32LE(8), data.length);
  const length = data.readUInt32LE(12);
  assert.equal(length % 4, 0);
  const json = JSON.parse(data.subarray(20, 20 + length));
  const bin = data.subarray(28 + length, 28 + length + data.readUInt32LE(20 + length));
  return { json, bin };
}

function view({ json, bin }, index) {
  const bufferView = json.bufferViews[index];
  return bin.subarray(bufferView.byteOffset || 0, (bufferView.byteOffset || 0) + bufferView.byteLength);
}

// Three scenes: the default one (index 1) shares an index accessor and a
// sampler with a dead scene; a third scene holds the usual Blender cube.
function sample() {
  const parts = [];
  let length = 0;
  const bufferViews = [];
  for (const data of [
    Buffer.from(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]).buffer),
    Buffer.from(new Uint16Array([0, 1, 2]).buffer),
    Buffer.from(new Float32Array([5, 5, 5, 6, 5, 5, 5, 6, 5]).buffer),
    Buffer.from('kept image bytes'),
    Buffer.from('dropped image'),
    Buffer.from(new Float32Array([-1, -1, -1, 1, 1, -1, 1, -1, 1]).buffer),
    Buffer.from(new Float32Array([9, 9, 9]).buffer)
  ]) {
    const padding = (4 - length % 4) % 4;
    parts.push(Buffer.alloc(padding), data);
    length += padding;
    bufferViews.push({ buffer: 0, byteOffset: length, byteLength: data.length });
    length += data.length;
  }
  const bin = Buffer.concat(parts);
  const position = (bufferView, min, max) => ({ bufferView, componentType: 5126, count: 3, type: 'VEC3', min, max });
  const json = {
    asset: { generator: 'prune test', version: '2.0' },
    extensionsUsed: ['KHR_materials_clearcoat', 'KHR_materials_emissive_strength'],
    scene: 1,
    scenes: [{ name: 'Other study', nodes: [0] }, { name: 'Kept scene', nodes: [1], extras: { keep: true } }, { name: 'Scene', nodes: [3] }],
    nodes: [
      { name: 'Dropped', mesh: 1 },
      { name: 'Root', translation: [0, 1, 0], children: [2] },
      { name: 'Kept', mesh: 0, scale: [2, 2, 2], extras: { part: 'skin' } },
      { name: 'Cube', mesh: 2 }
    ],
    meshes: [
      { name: 'Kept mesh', primitives: [{ attributes: { POSITION: 0 }, indices: 1, material: 0 }] },
      { name: 'Dropped mesh', primitives: [{ attributes: { POSITION: 2 }, indices: 1, material: 1 }] },
      { name: 'Cube', primitives: [{ attributes: { POSITION: 3 }, indices: 1 }] }
    ],
    materials: [
      { name: 'Kept material', pbrMetallicRoughness: { baseColorTexture: { index: 0 } }, extensions: { KHR_materials_emissive_strength: { emissiveStrength: 2 } } },
      { name: 'Dropped material', pbrMetallicRoughness: { baseColorTexture: { index: 1 } }, extensions: { KHR_materials_clearcoat: { clearcoatFactor: 1 } } }
    ],
    textures: [{ sampler: 0, source: 0 }, { sampler: 0, source: 1 }],
    samplers: [{ magFilter: 9729 }],
    images: [{ name: 'kept', mimeType: 'image/png', bufferView: 3 }, { name: 'dropped', mimeType: 'image/png', bufferView: 4 }],
    accessors: [
      position(0, [0, 0, 0], [1, 1, 0]),
      { bufferView: 1, componentType: 5123, count: 3, type: 'SCALAR' },
      position(2, [5, 5, 5], [6, 6, 5]),
      position(5, [-1, -1, -1], [1, 1, 1]),
      { bufferView: 6, componentType: 5126, count: 1, type: 'VEC3' }
    ],
    bufferViews,
    buffers: [{ byteLength: bin.length }]
  };
  return { json, bin, data: glb(json, bin) };
}

function prune(...args) {
  return spawnSync('python3', [tool, ...args], { encoding: 'utf8' });
}

test('the GLB pruner keeps only the default scene, byte for byte', { skip }, () => {
  const directory = mkdtempSync(path.join(tmpdir(), 'prune-glb-'));
  try {
    const original = sample();
    const file = path.join(directory, 'model.glb');
    writeFileSync(file, original.data);
    const dry = prune('--dry-run', file);
    assert.equal(dry.status, 0, dry.stderr);
    assert.deepEqual(readFileSync(file), original.data, '--dry-run must not write');

    const run = prune(file);
    assert.equal(run.status, 0, run.stderr);
    const report = JSON.parse(run.stdout);
    assert.deepEqual(report.droppedScenes, ['Other study', 'Scene']);
    assert.equal(report.keptScene, 'Kept scene');
    const pruned = readGlb(readFileSync(file));
    const { json } = pruned;
    assert.equal(json.scene, 0);
    assert.deepEqual(json.scenes, [{ name: 'Kept scene', nodes: [0], extras: { keep: true } }]);
    assert.deepEqual(json.nodes, [
      { name: 'Root', translation: [0, 1, 0], children: [1] },
      { name: 'Kept', mesh: 0, scale: [2, 2, 2], extras: { part: 'skin' } }
    ]);
    assert.deepEqual(json.meshes.map(mesh => mesh.name), ['Kept mesh']);
    assert.deepEqual(json.materials.map(material => material.name), ['Kept material']);
    assert.deepEqual(json.images.map(image => image.name), ['kept']);
    assert.equal(json.textures.length, 1);
    assert.equal(json.samplers.length, 1);
    assert.equal(json.accessors.length, 2);
    assert.deepEqual(json.extensionsUsed, ['KHR_materials_emissive_strength']);
    assert.equal(json.buffers[0].byteLength, pruned.bin.length);
    // Every kept buffer view keeps its exact bytes and alignment.
    const primitive = json.meshes[0].primitives[0];
    assert.deepEqual(view(pruned, json.accessors[primitive.attributes.POSITION].bufferView), view(original, 0));
    assert.deepEqual(view(pruned, json.accessors[primitive.indices].bufferView), view(original, 1));
    assert.deepEqual(view(pruned, json.images[0].bufferView), view(original, 3));
    assert.ok(json.bufferViews.every(bufferView => (bufferView.byteOffset || 0) % 4 === 0));
    assert.deepEqual(json.accessors[primitive.attributes.POSITION].min, [0, 0, 0]);

    const again = prune(file);
    assert.equal(again.status, 0, again.stderr);
    assert.equal(JSON.parse(again.stdout).changed, false, 'pruning is idempotent');
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

test('the GLB pruner refuses extensions it cannot remap and leaves the file untouched', { skip }, () => {
  const directory = mkdtempSync(path.join(tmpdir(), 'prune-glb-'));
  try {
    const { json, bin } = sample();
    json.extensionsUsed.push('KHR_lights_punctual');
    const data = glb(json, bin);
    const file = path.join(directory, 'lights.glb');
    writeFileSync(file, data);
    const run = prune(file);
    assert.notEqual(run.status, 0);
    assert.match(run.stderr, /KHR_lights_punctual/);
    assert.deepEqual(readFileSync(file), data);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
