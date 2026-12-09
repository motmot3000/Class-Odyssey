import assert from 'node:assert/strict';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import test from 'node:test';
import { Box3, Matrix4, Quaternion, Vector3 } from 'three';

const assets = new URL('../assets/', import.meta.url);
const TONES = ['light', 'medium', 'tan', 'brown', 'dark'];

function readGlb(file) {
  const data = readFileSync(new URL(file, assets));
  assert.equal(data.readUInt32LE(0), 0x46546c67, file);
  assert.equal(data.readUInt32LE(8), data.length, file);
  return JSON.parse(data.subarray(20, 20 + data.readUInt32LE(12)));
}

function glbs(folder) {
  return readdirSync(new URL(folder, assets)).filter(name => name.endsWith('.glb')).map(name => folder + name);
}

function localMatrix(node) {
  if (node.matrix) return new Matrix4().fromArray(node.matrix);
  return new Matrix4().compose(new Vector3().fromArray(node.translation || [0, 0, 0]),
    new Quaternion().fromArray(node.rotation || [0, 0, 0, 1]), new Vector3().fromArray(node.scale || [1, 1, 1]));
}

// Default-scene nodes with their world matrix, in hierarchy order.
function sceneNodes(gltf) {
  const nodes = [];
  const visit = (index, parent) => {
    const world = parent.clone().multiply(localMatrix(gltf.nodes[index]));
    nodes.push({ index, node: gltf.nodes[index], world });
    for (const child of gltf.nodes[index].children || []) visit(child, world);
  };
  for (const root of gltf.scenes[gltf.scene || 0].nodes) visit(root, new Matrix4());
  return nodes;
}

// What three.js shows for static meshes: accessor bounds placed by node transforms.
function sceneBounds(gltf) {
  const world = new Box3(), local = new Box3();
  for (const { node, world: matrix } of sceneNodes(gltf)) {
    for (const primitive of gltf.meshes?.[node.mesh]?.primitives || []) {
      const { min, max } = gltf.accessors[primitive.attributes.POSITION];
      const box = new Box3(new Vector3().fromArray(min), new Vector3().fromArray(max));
      local.union(box);
      world.union(box.applyMatrix4(matrix));
    }
  }
  return { world, local };
}

function triangles(gltf, node) {
  return gltf.meshes[node.mesh].primitives.reduce((sum, primitive) =>
    sum + gltf.accessors[primitive.indices ?? primitive.attributes.POSITION].count / 3, 0);
}

// Everything the file stores but the default scene never reaches.
function unreachable(gltf) {
  const used = { nodes: new Set(), meshes: new Set(), skins: new Set(), materials: new Set(), textures: new Set(),
    images: new Set(), samplers: new Set(), accessors: new Set(), bufferViews: new Set() };
  for (const { index, node } of sceneNodes(gltf)) {
    used.nodes.add(index);
    if (node.mesh !== undefined) used.meshes.add(node.mesh);
    if (node.skin !== undefined) used.skins.add(node.skin);
  }
  for (const index of used.skins) {
    const skin = gltf.skins[index];
    if (skin.inverseBindMatrices !== undefined) used.accessors.add(skin.inverseBindMatrices);
  }
  for (const index of used.meshes) for (const primitive of gltf.meshes[index].primitives) {
    for (const accessor of Object.values(primitive.attributes)) used.accessors.add(accessor);
    if (primitive.indices !== undefined) used.accessors.add(primitive.indices);
    if (primitive.material !== undefined) used.materials.add(primitive.material);
  }
  const textureInfos = value => value && typeof value === 'object' ? Object.entries(value).flatMap(([key, item]) =>
    [...(key.endsWith('Texture') && Number.isInteger(item?.index) ? [item.index] : []), ...textureInfos(item)]) : [];
  for (const index of used.materials) for (const texture of textureInfos(gltf.materials[index])) used.textures.add(texture);
  for (const index of used.textures) {
    if (gltf.textures[index].source !== undefined) used.images.add(gltf.textures[index].source);
    if (gltf.textures[index].sampler !== undefined) used.samplers.add(gltf.textures[index].sampler);
  }
  for (const index of used.accessors) if (gltf.accessors[index].bufferView !== undefined) used.bufferViews.add(gltf.accessors[index].bufferView);
  for (const index of used.images) used.bufferViews.add(gltf.images[index].bufferView);
  return Object.fromEntries(Object.entries(used).map(([name, set]) => [name, (gltf[name]?.length || 0) - set.size]).filter(([, count]) => count));
}

test('standalone models ship only the scene three.js renders', () => {
  const files = [...glbs('characters-base/'), ...glbs('characters-refined/'), ...glbs('character-lab/'),
    ...glbs('neutral-hero/'), ...glbs('mini-hero/'), ...glbs('items-3d/sources/held/'), 'pets/catalogue.glb'];
  assert.ok(files.length >= 34);
  for (const file of files) {
    const gltf = readGlb(file);
    assert.equal(gltf.scenes.length, 1, `${file}: dead scenes`);
    assert.equal(gltf.scene || 0, 0, file);
    assert.deepEqual(unreachable(gltf), {}, `${file}: resources outside the default scene`);
    assert.equal(gltf.animations?.length || 0, 0, file);
    for (const { node } of sceneNodes(gltf)) assert.notEqual(node.name, 'Cube', `${file}: Blender startup cube`);
  }
});

test('each base character file holds that character only, as authored', () => {
  const manifest = JSON.parse(readFileSync(new URL('characters-base/manifest.json', assets)));
  for (const [gender, other] of [['boy', 'girl'], ['girl', 'boy']]) for (const tone of TONES) {
    const gltf = readGlb(`characters-base/${gender}-${tone}.glb`);
    // Every node of the file, not only the rendered scene: no other character hides in it.
    const meshes = gltf.nodes.filter(node => node.mesh !== undefined);
    for (const node of meshes) {
      assert.ok(node.name.startsWith(`${gender} • `) || node.name.startsWith('Hair • '), `${gender}-${tone}: foreign part ${node.name}`);
      assert.ok(!node.name.startsWith(`${other} • `));
      assert.equal(node.extras?.character_gender, gender, node.name);
    }
    // The manifest counts the triangles of the Blender collection the file is exported from.
    assert.equal(meshes.reduce((sum, node) => sum + triangles(gltf, node), 0), manifest.characters[gender].triangles, `${gender}-${tone}`);
  }
});

test('refined characters keep every base part: same triangles per part', () => {
  for (const gender of ['boy', 'girl']) for (const tone of TONES) {
    const perPart = file => {
      const gltf = readGlb(file);
      const counts = {};
      for (const { node } of sceneNodes(gltf)) if (node.mesh !== undefined) counts[node.extras.part] = (counts[node.extras.part] || 0) + triangles(gltf, node);
      return counts;
    };
    const base = perPart(`characters-base/${gender}-${tone}.glb`);
    assert.deepEqual(Object.keys(base).sort(), ['clothes', 'eyes', 'hair', 'skin']);
    // Surface-v3 joins the hair locks into one mesh; nothing is dropped.
    assert.deepEqual(perPart(`characters-refined/${gender}-${tone}.glb`), base, `${gender}-${tone}`);
  }
});

test('both character-lab models stand on the ground', () => {
  for (const file of ['character-lab/ranger.glb', 'character-lab/ranger-playful.glb']) {
    const { world } = sceneBounds(readGlb(file));
    assert.ok(Math.abs(world.min.y) < 1e-4, `${file} floats ${world.min.y.toFixed(5)} m above the ground`);
    assert.ok(world.max.y > 1.7 && world.max.y < 2, file);
  }
});

test('the neutral hero ships a real T-pose next to its relaxed pose', () => {
  const joints = file => Object.fromEntries(sceneNodes(readGlb(file))
    .filter(({ node }) => /^(Arm_1|Wrist)_[LR]$/.test(node.name))
    .map(({ node, world }) => [node.name, new Vector3().setFromMatrixPosition(world)]));
  const tpose = joints('neutral-hero/neutral-tpose.glb');
  const relaxed = joints('neutral-hero/neutral-hero.glb');
  for (const side of ['L', 'R']) {
    assert.ok(Math.abs(tpose[`Wrist_${side}`].y - tpose[`Arm_1_${side}`].y) < .001, `T-pose ${side} arm is horizontal`);
    assert.ok(relaxed[`Wrist_${side}`].y < relaxed[`Arm_1_${side}`].y - .3, `relaxed ${side} arm hangs down`);
  }
});

test('supplied shield boards ship at their real size, with no stray node transform', () => {
  const files = glbs('items-3d/sources/held/');
  assert.ok(files.length >= 8);
  for (const file of files) {
    const { world, local } = sceneBounds(readGlb(file));
    for (const axis of ['x', 'y', 'z']) {
      assert.ok(Math.abs(world.min[axis] - local.min[axis]) < 1e-4 && Math.abs(world.max[axis] - local.max[axis]) < 1e-4,
        `${file}: world bounds differ from its mesh data on ${axis}`);
    }
    const size = world.getSize(new Vector3());
    const span = Math.max(size.x, size.y, size.z);
    assert.ok(span > .3 && span < .7, `${file}: implausible board size ${span.toFixed(4)} m`);
  }
});

test('mini hero materials are named after what they dress', () => {
  const gltf = readGlb('mini-hero/sunlit-adventurer.glb');
  for (const { node } of sceneNodes(gltf)) {
    if (node.mesh === undefined || !/boot/i.test(node.name)) continue;
    for (const primitive of gltf.meshes[node.mesh].primitives) {
      assert.doesNotMatch(gltf.materials[primitive.material].name, /^Hair/, `${node.name} borrows a hair material`);
    }
  }
});

test('the workshop reference link downloads the delivered base bodies', () => {
  const html = readFileSync(new URL('../items-3d.html', import.meta.url), 'utf8');
  const href = html.match(/id="reference-link" href="([^"]+)"/)[1];
  assert.equal(href, '/assets/characters-base/boy-medium.glb');
  const script = readFileSync(new URL('../src/items-3d.mjs', import.meta.url), 'utf8');
  assert.match(script, /#reference-link'\)\.href = `\/assets\/characters-base\/\$\{referenceFile\}`/);
  for (const gender of ['boy', 'girl']) assert.ok(existsSync(new URL(`characters-base/${gender}-medium.glb`, assets)));
});
