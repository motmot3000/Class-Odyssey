import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";
import { visiblePiece } from "../src/wardrobe-viewer.mjs";

const GENDERS = ["male", "female"];
const OUTFITS = ["base", "explorer", "traveller"];
const ITEMS = ["none", "satchel", "lantern"];
const VARIANTS = { core: ["all"], gender: GENDERS, outfit: OUTFITS, item: ["satchel", "lantern"], pack: ["on"] };
const LOOKS = GENDERS.flatMap(gender => OUTFITS.flatMap(outfit => ITEMS.flatMap(item =>
  [false, true].map(pack => ({ gender, outfit, item, pack, dye: "sage" })))));

function readGlb(url) {
  const data = readFileSync(url);
  assert.equal(data.readUInt32LE(0), 0x46546c67);
  const length = data.readUInt32LE(12);
  const json = JSON.parse(data.subarray(20, 20 + length).toString("utf8"));
  const start = 20 + length + 8;
  return { json, bin: data.subarray(start, start + data.readUInt32LE(20 + length)), data };
}

function accessor(gltf, index) {
  const { componentType, count, type, bufferView, byteOffset = 0 } = gltf.json.accessors[index];
  const view = gltf.json.bufferViews[bufferView];
  const Type = { 5121: Uint8Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array }[componentType];
  const size = { SCALAR: 1, VEC3: 3 }[type];
  assert.ok(!view.byteStride || view.byteStride === size * Type.BYTES_PER_ELEMENT);
  const offset = gltf.bin.byteOffset + (view.byteOffset || 0) + byteOffset;
  return new Type(gltf.bin.buffer.slice(offset, offset + count * size * Type.BYTES_PER_ELEMENT));
}

function local(node) {
  if (node.matrix) return node.matrix;
  const [x, y, z, w] = node.rotation || [0, 0, 0, 1];
  const [a, b, c] = node.scale || [1, 1, 1];
  const [tx, ty, tz] = node.translation || [0, 0, 0];
  return [(1 - 2 * (y * y + z * z)) * a, 2 * (x * y + z * w) * a, 2 * (x * z - y * w) * a, 0,
    2 * (x * y - z * w) * b, (1 - 2 * (x * x + z * z)) * b, 2 * (y * z + x * w) * b, 0,
    2 * (x * z + y * w) * c, 2 * (y * z - x * w) * c, (1 - 2 * (x * x + y * y)) * c, 0, tx, ty, tz, 1];
}

function multiply(p, q) {
  return Array.from({ length: 16 }, (_, i) => [0, 1, 2, 3].reduce((sum, k) => sum + p[k * 4 + i % 4] * q[Math.floor(i / 4) * 4 + k], 0));
}

// Every mesh of the default scene, in world coordinates (glTF: +Y up, +Z front).
function pieces(gltf) {
  const out = [];
  const walk = (index, parent) => {
    const node = gltf.json.nodes[index];
    const m = multiply(parent, local(node));
    if (node.mesh !== undefined) {
      const positions = []; const triangles = [];
      for (const primitive of gltf.json.meshes[node.mesh].primitives) {
        const p = accessor(gltf, primitive.attributes.POSITION); const base = positions.length / 3;
        for (let i = 0; i < p.length; i += 3) {
          positions.push(m[0] * p[i] + m[4] * p[i + 1] + m[8] * p[i + 2] + m[12],
            m[1] * p[i] + m[5] * p[i + 1] + m[9] * p[i + 2] + m[13], m[2] * p[i] + m[6] * p[i + 1] + m[10] * p[i + 2] + m[14]);
        }
        for (const i of accessor(gltf, primitive.indices)) triangles.push(base + i);
      }
      out.push({ name: node.name, data: node.extras || {}, mesh: node.mesh, materials: gltf.json.meshes[node.mesh].primitives.map(p => gltf.json.materials[p.material].name),
        positions: Float64Array.from(positions), triangles: Uint32Array.from(triangles) });
    }
    for (const child of node.children || []) walk(child, m);
  };
  for (const root of gltf.json.scenes[gltf.json.scene ?? 0].nodes) walk(root, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  return out;
}

const vertex = (piece, i) => [piece.positions[3 * i], piece.positions[3 * i + 1], piece.positions[3 * i + 2]];
const vertices = piece => Array.from({ length: piece.positions.length / 3 }, (_, i) => vertex(piece, i));
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

function bounds(points) {
  const min = [Infinity, Infinity, Infinity]; const max = [-Infinity, -Infinity, -Infinity];
  for (const p of points) for (let k = 0; k < 3; k++) { min[k] = Math.min(min[k], p[k]); max[k] = Math.max(max[k], p[k]); }
  return { min, max };
}

// Triangles as flat coordinates (9 per triangle), optionally only those touching a box.
function triangleList(list, box) {
  const out = [];
  for (const piece of list) for (let t = 0; t < piece.triangles.length; t += 3) {
    const corners = [0, 1, 2].map(k => vertex(piece, piece.triangles[t + k]));
    if (box && [0, 1, 2].some(k => Math.max(...corners.map(p => p[k])) < box.min[k] || Math.min(...corners.map(p => p[k])) > box.max[k])) continue;
    out.push(...corners.flat());
  }
  return Float64Array.from(out);
}

const CELL = 0.01;
const cellKey = (x, y, z) => ((x + 600) * 1200 + (y + 600)) * 1200 + (z + 600);

function grid(triangles) {
  const cells = new Map();
  for (let i = 0; i < triangles.length / 9; i++) {
    const lo = [0, 1, 2].map(k => Math.floor(Math.min(triangles[9 * i + k], triangles[9 * i + 3 + k], triangles[9 * i + 6 + k]) / CELL));
    const hi = [0, 1, 2].map(k => Math.floor(Math.max(triangles[9 * i + k], triangles[9 * i + 3 + k], triangles[9 * i + 6 + k]) / CELL));
    for (let x = lo[0]; x <= hi[0]; x++) for (let y = lo[1]; y <= hi[1]; y++) for (let z = lo[2]; z <= hi[2]; z++) {
      const key = cellKey(x, y, z); if (!cells.has(key)) cells.set(key, []); cells.get(key).push(i);
    }
  }
  return cells;
}

function segmentHitsTriangle(p, q, triangles, i) {
  const a = [triangles[9 * i], triangles[9 * i + 1], triangles[9 * i + 2]];
  const e1 = sub([triangles[9 * i + 3], triangles[9 * i + 4], triangles[9 * i + 5]], a);
  const e2 = sub([triangles[9 * i + 6], triangles[9 * i + 7], triangles[9 * i + 8]], a);
  const d = sub(q, p); const h = cross(d, e2); const det = dot(e1, h);
  if (Math.abs(det) < 1e-14) return false;
  const s = sub(p, a); const u = dot(s, h) / det;
  if (u < 0 || u > 1) return false;
  const r = cross(s, e1); const v = dot(d, r) / det;
  if (v < 0 || u + v > 1) return false;
  const t = dot(e2, r) / det;
  return t > 0 && t < 1;
}

function edgesThrough(edges, faces, cells) {
  let count = 0;
  for (let i = 0; i < edges.length / 9; i++) for (const [m, n] of [[0, 1], [1, 2], [2, 0]]) {
    const p = edges.slice(9 * i + 3 * m, 9 * i + 3 * m + 3); const q = edges.slice(9 * i + 3 * n, 9 * i + 3 * n + 3);
    const lo = [0, 1, 2].map(k => Math.floor(Math.min(p[k], q[k]) / CELL)); const hi = [0, 1, 2].map(k => Math.floor(Math.max(p[k], q[k]) / CELL));
    const seen = new Set();
    for (let x = lo[0]; x <= hi[0]; x++) for (let y = lo[1]; y <= hi[1]; y++) for (let z = lo[2]; z <= hi[2]; z++) {
      for (const j of cells.get(cellKey(x, y, z)) || []) {
        if (seen.has(j)) continue; seen.add(j);
        if (segmentHitsTriangle(p, q, faces, j)) count++;
      }
    }
  }
  return count;
}

// Proper crossings between a piece and the layers under it: edges of each through the faces of the other.
function crossings(piece, layers, layerCells) {
  const own = triangleList([piece]); const box = bounds(vertices(piece));
  const near = triangleList(layers, { min: box.min.map(c => c - CELL), max: box.max.map(c => c + CELL) });
  return edgesThrough(own, layerCells.faces, layerCells.cells) + edgesThrough(near, own, grid(own));
}

function layered(list) {
  const faces = triangleList(list);
  return { list, faces, cells: grid(faces) };
}

const wardrobe = readGlb(new URL("../assets/wardrobe/wardrobe.glb", import.meta.url));
const all = pieces(wardrobe);
const shown = look => all.filter(piece => visiblePiece(piece.data, look));
const named = (list, pattern) => list.filter(piece => pattern.test(piece.name));
const BODY = /Skin__Mt_Upper_Skin|Lower_Skin|Pant_043|Plain shirt/;

test("the wardrobe exports one scene of tagged pieces", () => {
  assert.equal(wardrobe.json.scenes.length, 1);
  assert.equal(all.length, wardrobe.json.nodes.filter(node => node.mesh !== undefined).length, "no mesh outside the scene");
  for (const piece of all) {
    const { wardrobe_slot: slot, wardrobe_variant: variant, wardrobe_persona: persona, wardrobe_outfit: outfits } = piece.data;
    assert.ok(VARIANTS[slot], `${piece.name}: slot ${slot}`);
    for (const value of String(variant).split("|")) assert.ok(VARIANTS[slot].includes(value), `${piece.name}: ${value}`);
    if (persona) assert.ok(GENDERS.includes(persona), piece.name);
    if (outfits) for (const outfit of outfits.split("|")) assert.ok(OUTFITS.includes(outfit), piece.name);
  }
  assert.deepEqual(wardrobe.json.materials.map(material => material.name).filter(name => name.startsWith("Dye")), ["Dye • Base cotton"]);
});

test("Noa and Mila stand on their own game bodies, arms lowered", () => {
  const bodies = GENDERS.map(gender => named(shown({ gender, outfit: "base", item: "none", pack: false }), /Skin__Mt_Upper_Skin/));
  for (const body of bodies) assert.equal(body.length, 1);
  const [noa, mila] = bodies.map(body => body[0]);
  assert.notEqual(noa.mesh, mila.mesh, "Mila no longer wears Noa's body");
  for (const body of [noa, mila]) {
    const { min, max } = bounds(vertices(body));
    assert.ok(max[0] - min[0] > 0.5 && max[0] - min[0] < 0.62, `${body.name}: ${max[0] - min[0]} m wide, the A-pose was 1.28 m`);
    assert.ok(min[1] < 0.7, `${body.name}: hands hang beside the thighs`);
  }
  // Noa is the game's base, vertex for vertex.
  const base = pieces(readGlb(new URL("../assets/characters-base/boy-medium.glb", import.meta.url))).find(piece => piece.name === "boy • continuous skin");
  const cells = new Map(); const cellOf = p => p.map(c => Math.floor(c / 0.002)).join();
  for (const p of vertices(base)) { const k = cellOf(p); if (!cells.has(k)) cells.set(k, []); cells.get(k).push(p); }
  for (const p of vertices(noa).filter(p => p[1] < 1.44)) {
    const [x, y, z] = p.map(c => Math.floor(c / 0.002)); let best = Infinity;
    for (let i = -1; i <= 1; i++) for (let j = -1; j <= 1; j++) for (let k = -1; k <= 1; k++) {
      for (const q of cells.get([x + i, y + j, z + k].join()) || []) best = Math.min(best, Math.hypot(...sub(p, q)));
    }
    assert.ok(best < 0.0001, `Noa's body leaves the game base by ${best} m at ${p}`);
  }
  // Mila's torso is the game's female refit: a fuller bust than Noa's.
  const bust = body => Math.max(...vertices(body).filter(([x, y]) => y > 1.24 && y < 1.30 && Math.abs(x) > 0.04 && Math.abs(x) < 0.09).map(p => p[2]));
  assert.ok(bust(mila) - bust(noa) > 0.006, `bust ${bust(mila)} vs ${bust(noa)}`);
});

test("fitted pieces are clean and shared where the visibility contract allows it", () => {
  const signatures = new Map();
  for (const piece of all) {
    let flat = 0;
    for (let t = 0; t < piece.triangles.length; t += 3) {
      const [a, b, c] = [0, 1, 2].map(k => vertex(piece, piece.triangles[t + k]));
      if (Math.hypot(...cross(sub(b, a), sub(c, a))) / 2 < 1e-10) flat++;
    }
    assert.equal(flat, 0, `${piece.name}: degenerate triangles`);
    const hash = createHash("sha1").update(Buffer.from(piece.positions.map(c => Math.round(c * 1e5)).buffer)).update(Buffer.from(piece.triangles.buffer)).digest("hex");
    assert.ok(!signatures.has(hash), `${piece.name} duplicates ${signatures.get(hash)}`);
    signatures.set(hash, piece.name);
  }
  const belts = all.filter(piece => piece.data.wardrobe_slot === "item" && ["satchel", "lantern"].every(item => piece.data.wardrobe_variant.split("|").includes(item)));
  assert.equal(belts.length, 1, "one waist belt serves the satchel and the lantern");
  assert.ok(belts[0].triangles.length / 3 <= 1500);
  for (const hem of named(all, /Explorer • bound hem/)) assert.ok(hem.triangles.length / 3 <= 2000, hem.name);
  for (const gender of GENDERS) {
    const shirts = all.filter(piece => piece.data.wardrobe_slot === "outfit" && OUTFITS.every(outfit => visiblePiece(piece.data, { gender, outfit })));
    assert.equal(shirts.length, 1, `${gender}: one shirt for the three outfits`);
    assert.deepEqual(shirts[0].materials, ["Dye • Base cotton"]);
    assert.deepEqual(Object.keys(shirts[0].data.wardrobe_outfit_tints).sort(), ["explorer", "traveller"]);
  }
});

test("every look shows one body, one shirt and only its own fitted pieces", () => {
  for (const look of LOOKS) {
    const visible = shown(look);
    const label = JSON.stringify(look);
    assert.equal(named(visible, /Skin__Mt_Upper_Skin/).length, 1, label);
    assert.equal(named(visible, /Plain shirt/).length, 1, label);
    assert.ok(visible.every(piece => !piece.data.wardrobe_persona || piece.data.wardrobe_persona === look.gender), label);
    assert.equal(named(visible, /Backpack • canvas body/).length, look.pack ? 1 : 0, label);
    assert.equal(named(visible, /Backpack • shoulder strap/).length, look.pack ? 2 : 0, label);
    assert.equal(named(visible, /waist strap/).length, look.item === "none" ? 0 : 1, label);
    assert.equal(named(visible, /^(Satchel|Lantern) •/).length > 0, look.item !== "none", label);
    assert.ok(named(visible, /^(Satchel|Lantern) •/).every(piece => piece.name.toLowerCase().startsWith(look.item)), label);
  }
});

test("the backpack rests on the outermost back layer of each outfit", () => {
  for (const gender of GENDERS) for (const outfit of OUTFITS) {
    const visible = shown({ gender, outfit, item: "none", pack: true });
    const [pack] = named(visible, /Backpack • canvas body/);
    const { min, max } = bounds(vertices(pack));
    const back = visible.filter(piece => ["core", "gender", "outfit"].includes(piece.data.wardrobe_slot))
      .flatMap(vertices).filter(([x, y]) => x > min[0] && x < max[0] && y > min[1] && y < max[1]);
    const gap = Math.min(...back.map(p => p[2])) - max[2];
    assert.ok(gap >= 0 && gap <= 0.003, `${gender} ${outfit}: ${(gap * 1000).toFixed(1)} mm between the pack and the back`);
  }
});

test("belt items, straps and outfit details never cut through the body or the clothes", () => {
  for (const gender of GENDERS) {
    for (const outfit of OUTFITS) {
      const visible = shown({ gender, outfit, item: "none", pack: true });
      const layers = layered(visible.filter(piece => BODY.test(piece.name) || /open waistcoat/.test(piece.name)));
      for (const piece of named(visible, /Backpack • (shoulder strap|canvas body)|Traveller •/)) {
        assert.equal(crossings(piece, layers.list, layers), 0, `${gender} ${outfit}: ${piece.name}`);
      }
    }
    for (const item of ["satchel", "lantern"]) {
      const visible = shown({ gender, outfit: "base", item, pack: false });
      const layers = layered(visible.filter(piece => BODY.test(piece.name)));
      for (const piece of named(visible, /^(Satchel|Lantern) •|waist strap/)) {
        assert.equal(crossings(piece, layers.list, layers), 0, `${gender} ${item}: ${piece.name}`);
      }
    }
  }
});

test("provenance records the exported model and the game bodies it follows", () => {
  const provenance = JSON.parse(readFileSync(new URL("../assets/wardrobe/provenance.json", import.meta.url), "utf8"));
  assert.equal(provenance.build.model.sha256, createHash("sha256").update(wardrobe.data).digest("hex"));
  assert.deepEqual(provenance.gameBodies.pose, { armsFromT: 82, elbowFlexion: 8, fingerFlexion: 10, palms: "toward thighs" });
});
