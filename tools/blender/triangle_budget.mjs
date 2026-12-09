/* Error-bounded simplification for tools/blender/triangle_budget.py.
 *
 * Reads the pieces Blender wrote (world positions, triangles over split
 * vertices, attributes, locks) and simplifies each one with meshoptimizer.
 * Every result is measured against the original both ways: removed vertices,
 * and points spread over every changed original triangle and every new one,
 * coarsely everywhere, then finely where the coarse peaks near the limit.
 * Wherever the surface strays further than the tolerance, its shading normal,
 * texture coordinates or colours drift past their limits, or a triangle folds
 * back onto another, the removed vertices there are kept and the piece is
 * simplified again. Only index buffers come back: every kept vertex is an
 * original one, with its exact attributes.
 *
 * Usage: node triangle_budget.mjs <jobs.bin> <results.bin>
 * TRIANGLE_BUDGET_WORKERS caps the worker threads.
 */
import { closeSync, openSync, readSync, writeFileSync } from 'node:fs';
import { availableParallelism } from 'node:os';
import { pathToFileURL } from 'node:url';
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';
import { MeshoptSimplifier } from 'meshoptimizer';

const DEGREES = 180 / Math.PI;

function readHeader(file) {
  const fd = openSync(file, 'r');
  const size = Buffer.alloc(4);
  readSync(fd, size, 0, 4, 0);
  const text = Buffer.alloc(size.readUInt32LE(0));
  readSync(fd, text, 0, text.length, 4);
  return { fd, base: 4 + text.length, jobs: JSON.parse(text.toString('utf8')).jobs };
}

function loadJob({ fd, base }, job) {
  const view = (offset, Type, count) => {
    const array = new Type(count);
    readSync(fd, new Uint8Array(array.buffer), 0, array.byteLength, base + offset);
    return array;
  };
  return {
    ...job,
    positions: view(job.positions, Float32Array, job.vertices * 3),
    indices: view(job.indices, Uint32Array, job.triangles * 3),
    attributes: view(job.attributes, Float32Array, job.vertices * job.stride),
    lock: view(job.lock, Uint8Array, job.vertices)
  };
}

export function readJobs(file) {
  const header = readHeader(file);
  const jobs = header.jobs.map((job) => loadJob(header, job));
  closeSync(header.fd);
  return jobs;
}

/* Squared distance from p to triangle f; barycentrics of the closest point in `bary`. */
const bary = new Float64Array(3);
function closest(P, T, f, px, py, pz) {
  const ia = T[3 * f] * 3, ib = T[3 * f + 1] * 3, ic = T[3 * f + 2] * 3;
  const ax = P[ia], ay = P[ia + 1], az = P[ia + 2];
  const abx = P[ib] - ax, aby = P[ib + 1] - ay, abz = P[ib + 2] - az;
  const acx = P[ic] - ax, acy = P[ic + 1] - ay, acz = P[ic + 2] - az;
  const apx = px - ax, apy = py - ay, apz = pz - az;
  const bpx = px - P[ib], bpy = py - P[ib + 1], bpz = pz - P[ib + 2];
  const cpx = px - P[ic], cpy = py - P[ic + 1], cpz = pz - P[ic + 2];
  const d1 = abx * apx + aby * apy + abz * apz, d2 = acx * apx + acy * apy + acz * apz;
  const d3 = abx * bpx + aby * bpy + abz * bpz, d4 = acx * bpx + acy * bpy + acz * bpz;
  const d5 = abx * cpx + aby * cpy + abz * cpz, d6 = acx * cpx + acy * cpy + acz * cpz;
  const vc = d1 * d4 - d3 * d2, vb = d5 * d2 - d1 * d6, va = d3 * d6 - d5 * d4;
  let v, w;
  if (d1 <= 0 && d2 <= 0) { v = 0; w = 0; }
  else if (d3 >= 0 && d4 <= d3) { v = 1; w = 0; }
  else if (vc <= 0 && d1 >= 0 && d3 <= 0) { v = d1 / (d1 - d3); w = 0; }
  else if (d6 >= 0 && d5 <= d6) { v = 0; w = 1; }
  else if (vb <= 0 && d2 >= 0 && d6 <= 0) { v = 0; w = d2 / (d2 - d6); }
  else if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) { w = (d4 - d3) / ((d4 - d3) + (d5 - d6)); v = 1 - w; }
  else { const s = 1 / (va + vb + vc); v = vb * s; w = vc * s; }
  if (!Number.isFinite(v + w)) { v = 0; w = 0; }
  bary[0] = 1 - v - w; bary[1] = v; bary[2] = w;
  const qx = ax + abx * v + acx * w - px, qy = ay + aby * v + acy * w - py, qz = az + abz * v + acz * w - pz;
  return qx * qx + qy * qy + qz * qz;
}

/* Sparse uniform grid over triangles: each one is entered in every cell its
 * bounding box, grown by the tolerance, touches. */
class Grid {
  constructor(job, indices, cell) {
    const { positions, tolerance: pad } = job;
    this.job = job; this.t = indices; this.cell = cell;
    const n = indices.length / 3;
    const lo = [Infinity, Infinity, Infinity];
    for (let i = 0; i < positions.length; i += 3) for (let k = 0; k < 3; k++) lo[k] = Math.min(lo[k], positions[i + k]);
    this.lo = lo.map((v) => v - pad - 4 * cell);
    const ranges = new Int32Array(n * 6);
    let pairs = 0;
    for (let f = 0; f < n; f++) {
      for (let k = 0; k < 3; k++) {
        let a = Infinity, b = -Infinity;
        for (let c = 0; c < 3; c++) { const v = positions[indices[3 * f + c] * 3 + k]; a = Math.min(a, v); b = Math.max(b, v); }
        ranges[6 * f + k] = Math.floor((a - pad - this.lo[k]) / cell);
        ranges[6 * f + 3 + k] = Math.floor((b + pad - this.lo[k]) / cell);
      }
      pairs += (ranges[6 * f + 3] - ranges[6 * f] + 1) * (ranges[6 * f + 4] - ranges[6 * f + 1] + 1) * (ranges[6 * f + 5] - ranges[6 * f + 2] + 1);
    }
    // Dense ids for the occupied cells, then one counting sort of the pairs.
    this.index = new Map();
    const cellOf = new Int32Array(pairs);
    const counts = [];
    let j = 0;
    for (let f = 0; f < n; f++) {
      for (let x = ranges[6 * f]; x <= ranges[6 * f + 3]; x++)
        for (let y = ranges[6 * f + 1]; y <= ranges[6 * f + 4]; y++)
          for (let z = ranges[6 * f + 2]; z <= ranges[6 * f + 5]; z++) {
            const key = (x * 65536 + y) * 65536 + z;
            let id = this.index.get(key);
            if (id === undefined) { id = counts.length; this.index.set(key, id); counts.push(0); }
            counts[id]++;
            cellOf[j++] = id;
          }
    }
    this.starts = new Int32Array(counts.length + 1);
    for (let i = 0; i < counts.length; i++) this.starts[i + 1] = this.starts[i] + counts[i];
    const fill = this.starts.slice(0, counts.length);
    this.ids = new Int32Array(pairs);
    for (let i = 0, f = 0; f < n; f++) {
      const cells = (ranges[6 * f + 3] - ranges[6 * f] + 1) * (ranges[6 * f + 4] - ranges[6 * f + 1] + 1) * (ranges[6 * f + 5] - ranges[6 * f + 2] + 1);
      for (let c = 0; c < cells; c++, i++) this.ids[fill[cellOf[i]]++] = f;
    }
  }

  /* Nearest triangle to p within `reach` cells (out.hit, out.distance), and
   * how far the attributes `want` are from the closest match on the surface
   * within tolerance (out.drift: normal turn in degrees, texture shift,
   * colour shift). */
  query(px, py, pz, want, out, reach) {
    const { positions: P, attributes: A, stride: S, layout, tolerance } = this.job;
    const T = this.t, tol2 = tolerance * tolerance;
    const cx = Math.floor((px - this.lo[0]) / this.cell), cy = Math.floor((py - this.lo[1]) / this.cell), cz = Math.floor((pz - this.lo[2]) / this.cell);
    const drift = out.drift;
    let best = Infinity;
    drift[0] = drift[1] = drift[2] = Infinity;
    for (let dx = -reach; dx <= reach; dx++) for (let dy = -reach; dy <= reach; dy++) for (let dz = -reach; dz <= reach; dz++) {
      const id = this.index.get(((cx + dx) * 65536 + (cy + dy)) * 65536 + cz + dz);
      if (id === undefined) continue;
      for (let i = this.starts[id]; i < this.starts[id + 1]; i++) {
        const f = this.ids[i];
        const d = closest(P, T, f, px, py, pz);
        if (d < best) { best = d; out.hit = f; }
        if (d > tol2) continue;
        const a = T[3 * f] * S, b = T[3 * f + 1] * S, c = T[3 * f + 2] * S;
        const [u, v, w] = bary;
        const x = u * A[a] + v * A[b] + w * A[c], y = u * A[a + 1] + v * A[b + 1] + w * A[c + 1], z = u * A[a + 2] + v * A[b + 2] + w * A[c + 2];
        const cos = (x * want[0] + y * want[1] + z * want[2]) / (Math.sqrt((x * x + y * y + z * z) * (want[0] ** 2 + want[1] ** 2 + want[2] ** 2)) || 1);
        drift[0] = Math.min(drift[0], Math.acos(Math.max(-1, Math.min(1, cos))) * DEGREES);
        let uv = 0, colour = 0;
        for (const [kind, start, size] of layout) {
          if (kind === 'normal') continue;
          for (let k = start; k < start + size; k++) {
            const delta = Math.abs(u * A[a + k] + v * A[b + k] + w * A[c + k] - want[k]);
            if (kind === 'uv') uv = Math.max(uv, delta); else colour = Math.max(colour, delta);
          }
        }
        drift[1] = Math.min(drift[1], uv);
        drift[2] = Math.min(drift[2], colour);
      }
    }
    out.distance = Math.sqrt(best);
  }

  /* Like query, widening the search while nothing lies within tolerance. */
  near(px, py, pz, want, out) {
    this.query(px, py, pz, want, out, 0);
    for (let r = 1; out.distance > this.job.tolerance && r <= 3; r++) this.query(px, py, pz, want, out, r);
  }
}

/* Order-independent key of triangle f over n vertices. */
function keyOf(T, f, n) {
  let a = T[3 * f], b = T[3 * f + 1], c = T[3 * f + 2];
  if (a > b) [a, b] = [b, a];
  if (b > c) [b, c] = [c, b];
  if (a > b) [a, b] = [b, a];
  return n < 200000 ? (a * n + b) * n + c : `${a},${b},${c}`;
}

function triangleKeys(T, n) {
  const keys = new Set();
  for (let f = 0; f < T.length / 3; f++) keys.add(keyOf(T, f, n));
  return keys;
}

/* Triangles over the same positions as another one: two-sided cards in the
 * original, a flap folded flat once simplified. */
function doubledKeys(T, n, remap) {
  const corners = Uint32Array.from(T, (v) => remap[v]);
  const seen = new Map(), doubled = new Map();
  for (let f = 0; f < T.length / 3; f++) {
    const key = keyOf(corners, f, n);
    if (seen.has(key)) doubled.set(key, [seen.get(key), f]); else seen.set(key, f);
  }
  return doubled;
}

/* Neighbours of every vertex in the original triangles (CSR). */
function neighbourhood(T, n) {
  const starts = new Int32Array(n + 1);
  for (let i = 0; i < T.length; i++) starts[T[i] + 1] += 2;
  for (let i = 0; i < n; i++) starts[i + 1] += starts[i];
  const fill = starts.slice(0, n), ids = new Int32Array(starts[n]);
  for (let f = 0; f < T.length / 3; f++) for (let c = 0; c < 3; c++) {
    const v = T[3 * f + c];
    ids[fill[v]++] = T[3 * f + (c + 1) % 3];
    ids[fill[v]++] = T[3 * f + (c + 2) % 3];
  }
  return { starts, ids };
}

/* Points spread over triangle (ia, ib, ic) at most `step` apart, corners left
 * out, edge midpoints and centroid always in: cb(u, v, w, x, y, z). */
function spread(P, ia, ib, ic, step, cb) {
  let longest = 0;
  for (const [p, q] of [[ia, ib], [ib, ic], [ic, ia]]) longest = Math.max(longest, Math.hypot(P[3 * p] - P[3 * q], P[3 * p + 1] - P[3 * q + 1], P[3 * p + 2] - P[3 * q + 2]));
  const m = Math.max(2, Math.ceil(Math.min(longest / step, 48)));
  const at = (u, v, w) => cb(u, v, w, u * P[3 * ia] + v * P[3 * ib] + w * P[3 * ic], u * P[3 * ia + 1] + v * P[3 * ib + 1] + w * P[3 * ic + 1],
    u * P[3 * ia + 2] + v * P[3 * ib + 2] + w * P[3 * ic + 2]);
  for (let i = 0; i <= m; i++) for (let j = 0; j <= m - i; j++) {
    const k = m - i - j;
    if (i !== m && j !== m && k !== m) at(i / m, j / m, k / m);
  }
  if (m % 2) { at(.5, .5, 0); at(0, .5, .5); at(.5, 0, .5); }
  if (m % 3) at(1 / 3, 1 / 3, 1 / 3);
}

/* Worst deviations both ways between the original surface and `simplified`,
 * sampled `step` apart, the number of samples past a limit (`margin` below
 * the tolerance), the removed vertices to keep, and each triangle's peak.
 * With `focus`, only triangles whose earlier peak reached `focus.floor`. */
export function measure(job, simplified, [step, margin], focus = null) {
  const { positions: P, indices: T, attributes: A, stride: S, tolerance: tol, limits } = job;
  const n = job.vertices;
  const cell = Math.max(2 * tol, Math.min(job.cell / 2, .004));
  const bound = tol - margin;
  const kept = triangleKeys(simplified, n), used = new Uint8Array(n);
  for (const i of simplified) used[i] = 1;
  const worst = { forward: 0, backward: 0, normal: 0, uv: 0, colour: 0 };
  const out = { hit: -1, distance: 0, drift: new Float64Array(3) };
  const want = new Float64Array(S);
  const lock = new Set();
  let violations = 0;
  const broken = (side) => {
    worst[side] = Math.max(worst[side], out.distance);
    if (out.distance <= bound) {
      worst.normal = Math.max(worst.normal, out.drift[0]);
      worst.uv = Math.max(worst.uv, out.drift[1]);
      worst.colour = Math.max(worst.colour, out.drift[2]);
      if (out.drift[0] <= limits.normal && out.drift[1] <= limits.uv && out.drift[2] <= limits.colour) return false;
    }
    violations++;
    return true;
  };
  const blend = (ia, ib, ic, u, v, w) => { for (let c = 0; c < S; c++) want[c] = u * A[ia * S + c] + v * A[ib * S + c] + w * A[ic * S + c]; };
  const peaks = { original: new Float32Array(T.length / 3), simplified: new Float32Array(simplified.length / 3) };
  // The original surface against the simplified one: removed vertices, then
  // points spread over every changed triangle. Each removed vertex belongs
  // to the simplified triangle nearest to it.
  const grid = new Grid(job, simplified, cell);
  const owner = new Int32Array(n).fill(-1);
  for (let i = 0; i < n; i++) {
    if (used[i]) continue;
    for (let k = 0; k < S; k++) want[k] = A[i * S + k];
    grid.near(P[3 * i], P[3 * i + 1], P[3 * i + 2], want, out);
    owner[i] = out.hit;
    if (broken('forward')) lock.add(i);
  }
  const owned = new Map();
  for (let i = 0; i < n; i++) if (owner[i] >= 0) {
    if (!owned.has(owner[i])) owned.set(owner[i], []);
    owned.get(owner[i]).push(i);
  }
  const keep = (f) => { for (const i of owned.get(f) || []) lock.add(i); };
  for (let f = 0; f < T.length / 3; f++) {
    if (kept.has(keyOf(T, f, n)) || (focus && focus.original[f] < focus.floor)) continue;
    const ia = T[3 * f], ib = T[3 * f + 1], ic = T[3 * f + 2];
    spread(P, ia, ib, ic, step, (u, v, w, x, y, z) => {
      blend(ia, ib, ic, u, v, w);
      grid.near(x, y, z, want, out);
      peaks.original[f] = Math.max(peaks.original[f], out.distance);
      if (!broken('forward')) return;
      let removed = false;
      for (const i of [ia, ib, ic]) if (!used[i]) { lock.add(i); removed = true; }
      if (!removed) keep(out.hit);
    });
  }
  // A new triangle that strays keeps the removed vertex next to its corners
  // that lies nearest to the stray point.
  const ring = job.ring || (job.ring = neighbourhood(T, n));
  const around = (f, x, y, z) => {
    let best = -1, nearest = Infinity;
    for (let c = 0; c < 3; c++) {
      const v = simplified[3 * f + c];
      for (let k = ring.starts[v]; k < ring.starts[v + 1]; k++) {
        const u = ring.ids[k];
        if (used[u]) continue;
        const d = (P[3 * u] - x) ** 2 + (P[3 * u + 1] - y) ** 2 + (P[3 * u + 2] - z) ** 2;
        if (d < nearest) { nearest = d; best = u; }
      }
    }
    if (best >= 0) lock.add(best);
    return best >= 0;
  };
  // Two triangles over the same positions that the original did not double
  // are a flap folded flat: no normal can shade it.
  const doubled = job.doubled || (job.doubled = doubledKeys(T, n, job.remap));
  for (const [key, pair] of doubledKeys(simplified, n, job.remap)) {
    if (doubled.has(key)) continue;
    for (const g of pair) {
      violations++;
      const [a, b, c] = [simplified[3 * g], simplified[3 * g + 1], simplified[3 * g + 2]];
      around(g, (P[3 * a] + P[3 * b] + P[3 * c]) / 3, (P[3 * a + 1] + P[3 * b + 1] + P[3 * c + 1]) / 3, (P[3 * a + 2] + P[3 * b + 2] + P[3 * c + 2]) / 3);
    }
  }
  // Points spread over every new triangle against the original surface.
  const source = job.grid || (job.grid = new Grid(job, T, cell));
  const original = job.keys || (job.keys = triangleKeys(T, n));
  for (let f = 0; f < simplified.length / 3; f++) {
    if (original.has(keyOf(simplified, f, n)) || (focus && focus.simplified[f] < focus.floor)) continue;
    const ia = simplified[3 * f], ib = simplified[3 * f + 1], ic = simplified[3 * f + 2];
    spread(P, ia, ib, ic, step, (u, v, w, x, y, z) => {
      blend(ia, ib, ic, u, v, w);
      source.near(x, y, z, want, out);
      peaks.simplified[f] = Math.max(peaks.simplified[f], out.distance);
      if (broken('backward') && !around(f, x, y, z)) {
        keep(f);
        if (out.distance < Infinity) for (let c = 0; c < 3; c++) if (!used[T[3 * out.hit + c]]) lock.add(T[3 * out.hit + c]);
      }
    });
  }
  return { ...worst, error: Math.max(worst.forward, worst.backward), violations, lock, peaks };
}

/* Lightest simplification within every limit, or none. */
export function simplify(job) {
  const lock = Uint8Array.from(job.lock);
  // Copies of one position (seams) are kept or dropped together.
  const remap = job.remap = MeshoptSimplifier.generatePositionRemap(job.positions, 3);
  const twins = new Map();
  for (let i = 0; i < remap.length; i++) {
    if (remap[i] === i) continue;
    if (!twins.has(remap[i])) twins.set(remap[i], [remap[i]]);
    twins.get(remap[i]).push(i);
  }
  const tries = [];
  let target = job.tolerance;
  for (let round = 0; round < job.rounds; round++) {
    const [simplified] = MeshoptSimplifier.simplifyWithAttributes(
      job.indices, job.positions, 3, job.attributes, job.stride, job.weights, lock, 0, target, ['ErrorAbsolute']);
    if (simplified.length >= job.indices.length * job.keep) { tries.push({ triangles: simplified.length / 3 }); break; }
    // A coarse look everywhere first; once it passes, a fine one where the
    // coarse peaks came within `focus` of the limit.
    let measured = measure(job, simplified, job.sampling[0]);
    for (const sampling of job.sampling.slice(1)) {
      if (measured.violations) break;
      const floor = job.tolerance - sampling[1] - job.focus;
      const coarse = measured;
      measured = measure(job, simplified, sampling, { ...coarse.peaks, floor });
      for (const side of ['forward', 'backward', 'normal', 'uv', 'colour']) measured[side] = Math.max(measured[side], coarse[side]);
      measured.error = Math.max(measured.forward, measured.backward);
    }
    let added = 0;
    for (const i of measured.lock) for (const j of twins.get(remap[i]) || [i]) if (!lock[j]) { lock[j] = 1; added++; }
    tries.push({ triangles: simplified.length / 3, target, violations: measured.violations, locks: added, forward: measured.forward,
      backward: measured.backward, normal: measured.normal, uv: measured.uv, colour: measured.colour });
    if (!measured.violations) return { simplified, measured, tries };
    // Nothing left to keep there: aim lower instead.
    if (!added) target *= .7;
  }
  return { tries };
}

function run(job) {
  const started = performance.now();
  const { simplified, measured, tries } = simplify(job);
  const { lock, peaks, ...figures } = measured || {};
  return { result: { id: job.id, triangles: simplified ? simplified.length / 3 : job.triangles, tries, ...figures,
    ms: Math.round(performance.now() - started) }, simplified };
}

/* Jobs go to a pool of worker threads, heaviest first. */
async function main(input, output) {
  const header = readHeader(input);
  const order = header.jobs.map((job, index) => index).sort((a, b) => header.jobs[b].triangles - header.jobs[a].triangles);
  const count = Math.max(1, Math.min(order.length, Number(process.env.TRIANGLE_BUDGET_WORKERS) || availableParallelism() - 2));
  const done = new Array(header.jobs.length);
  if (order.length) await new Promise((resolve, reject) => {
    let next = 0, busy = 0;
    const feed = (worker) => {
      if (next < order.length) { worker.postMessage(order[next++]); busy++; }
      else worker.terminate();
      if (!busy && next >= order.length) resolve();
    };
    for (let i = 0; i < count; i++) {
      const worker = new Worker(new URL(import.meta.url), { workerData: { input } });
      worker.on('message', ({ index, result, simplified }) => { done[index] = { result, simplified }; busy--; feed(worker); });
      worker.on('error', reject);
      feed(worker);
    }
  });
  closeSync(header.fd);
  const results = [], chunks = [];
  let offset = 0;
  for (const { result, simplified } of done) {
    results.push({ ...result, offset });
    if (simplified) { chunks.push(Buffer.from(simplified.buffer, simplified.byteOffset, simplified.byteLength)); offset += simplified.byteLength; }
  }
  const text = Buffer.from(JSON.stringify({ results }));
  const pad = (8 - ((4 + text.length) % 8)) % 8;
  const size = Buffer.alloc(4);
  size.writeUInt32LE(text.length + pad);
  writeFileSync(output, Buffer.concat([size, text, Buffer.alloc(pad, 32), ...chunks]));
}

if (!isMainThread && workerData?.input) {
  await MeshoptSimplifier.ready;
  const header = readHeader(workerData.input);
  parentPort.on('message', (index) => {
    const { result, simplified } = run(loadJob(header, header.jobs[index]));
    parentPort.postMessage({ index, result, simplified }, simplified ? [simplified.buffer] : []);
  });
} else if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  await main(...process.argv.slice(2));
}
