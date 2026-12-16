// Restructure + compress a KiCad GLB for the viewer.
//
//   node optimize_glb.mjs in.glb out.glb [models.json cache-dir]
//
// models.json maps refdes -> [absolute STEP paths]. KiCad 9's GLB export drops the colours of STEP models
// (every component comes out untextured white), so each component mesh whose bounds match its STEP file is
// rebuilt from the STEP itself (occt-import-js, per-face colours) at build time. Models that carry no colour,
// or that cannot be matched, are left uncoloured and the viewer gives them a material by part type.
//
// KiCad 9 writes all copper (tracks + zones) of every layer into one mesh with thousands of primitives,
// and likewise pads and vias. The viewer needs one object per copper layer (layer toggles, exploded
// stack), and few draw calls. So: split the copper/pad primitives by their height (each copper layer
// sits at its own Y), join each group into a single primitive, keep component nodes (named by refdes)
// separate for picking, then weld + meshopt-compress. Prints one JSON line describing the layers.
import { NodeIO, PropertyType } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { dedup, join, prune, weld, meshopt } from '@gltf-transform/functions';
import { MeshoptEncoder } from 'meshoptimizer';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';

const [, , inPath, outPath, modelsPath, cacheDir] = process.argv;
if (!inPath || !outPath) {
  console.error('usage: node optimize_glb.mjs in.glb out.glb');
  process.exit(2);
}

const io = new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({ 'meshopt.encoder': MeshoptEncoder });
const doc = await io.read(inPath);
const root = doc.getRoot();
const scene = root.getDefaultScene() || root.listScenes()[0];

// Bring every node into world space so primitive bounds are comparable.
// KiCad puts the board meshes directly under the root with identity transforms, so accessor bounds are world bounds.

// ------------------------------------------------------------------ STEP colours
const colorStats = { replaced: 0, unmatched: [], nocolor: 0 };
if (modelsPath && fs.existsSync(modelsPath)) {
  const models = JSON.parse(fs.readFileSync(modelsPath, 'utf8'));
  const occt = await (await import('occt-import-js')).default();
  const converted = new Map();
  const lin = (c) => (c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
  const matCache = new Map();
  function material(rgb) {
    const key = rgb.map((v) => v.toFixed(3)).join(',');
    if (matCache.has(key)) return matCache.get(key);
    const [r, g, b] = rgb;
    const grey = Math.max(r, g, b) - Math.min(r, g, b) < 0.08;
    const metal = (grey && r > 0.55) || (r > 0.7 && g > 0.5 && b < 0.4); // tin/silver/gold finishes
    const m = doc.createMaterial(`step:${key}`).setBaseColorFactor([lin(r), lin(g), lin(b), 1])
      .setMetallicFactor(metal ? 0.85 : 0).setRoughnessFactor(metal ? 0.32 : 0.55);
    matCache.set(key, m);
    return m;
  }
  function convert(file) {
    if (converted.has(file)) return converted.get(file);
    let out = null;
    try {
      const buf = fs.readFileSync(file);
      const h = crypto.createHash('sha1').update(buf).digest('hex').slice(0, 16);
      const cfile = cacheDir ? path.join(cacheDir, `${h}.json`) : null;
      if (cfile && fs.existsSync(cfile)) out = JSON.parse(fs.readFileSync(cfile, 'utf8'));
      else {
        const r = occt.ReadStepFile(new Uint8Array(buf), { linearUnit: 'millimeter', linearDeflectionType: 'bounding_box_ratio', linearDeflection: 0.0025, angularDeflection: 0.35 });
        if (r.success) {
          // group triangles by face colour; STEP (x,y,z) mm -> KiCad GLB local (x,z,-y) m
          const groups = new Map();
          for (const m of r.meshes) {
            const P = m.attributes.position.array, N = m.attributes.normal?.array, I = m.index.array;
            const faces = m.brep_faces?.length ? m.brep_faces : [{ first: 0, last: I.length / 3 - 1, color: m.color }];
            for (const f of faces) {
              const col = f.color || m.color || null;
              const key = col ? col.map((v) => v.toFixed(3)).join(',') : 'none';
              if (!groups.has(key)) groups.set(key, { color: col, pos: [], nrm: [] });
              const g = groups.get(key);
              for (let t = f.first; t <= f.last; t++) for (let k = 0; k < 3; k++) {
                const v = I[3 * t + k];
                g.pos.push(P[3 * v] / 1000, P[3 * v + 2] / 1000, -P[3 * v + 1] / 1000);
                if (N) g.nrm.push(N[3 * v], N[3 * v + 2], -N[3 * v + 1]);
              }
            }
          }
          out = [...groups.values()];
          if (cfile) { fs.mkdirSync(cacheDir, { recursive: true }); fs.writeFileSync(cfile, JSON.stringify(out)); }
        }
      }
    } catch (e) { console.error(`STEP ${file}: ${e.message}`); }
    converted.set(file, out);
    return out;
  }
  const bounds = (pos) => {
    const mn = [Infinity, Infinity, Infinity], mx = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < pos.length; i += 3) for (let k = 0; k < 3; k++) { mn[k] = Math.min(mn[k], pos[i + k]); mx[k] = Math.max(mx[k], pos[i + k]); }
    return [mn, mx];
  };
  const isWhite = (c) => !c || (c[0] > 0.93 && c[1] > 0.93 && c[2] > 0.93);
  for (const node of root.listNodes()) {
    const files = models[node.getName()];
    const mesh = node.getMesh();
    if (!files || !mesh || files.length !== 1) continue;
    const groups = convert(files[0]);
    if (!groups || groups.every((g) => isWhite(g.color))) { if (groups) colorStats.nocolor++; continue; }
    const mn = [Infinity, Infinity, Infinity], mx = [-Infinity, -Infinity, -Infinity];
    for (const p of mesh.listPrimitives()) {
      const a = p.getAttribute('POSITION'); const pmn = a.getMin([]), pmx = a.getMax([]);
      for (let k = 0; k < 3; k++) { mn[k] = Math.min(mn[k], pmn[k]); mx[k] = Math.max(mx[k], pmx[k]); }
    }
    const [smn, smx] = bounds(groups.flatMap((g) => g.pos));
    const tol = 0.00008;
    if (![0, 1, 2].every((k) => Math.abs(smn[k] - mn[k]) < tol && Math.abs(smx[k] - mx[k]) < tol)) { colorStats.unmatched.push(node.getName()); continue; }
    const nm = doc.createMesh(mesh.getName());
    const buffer = root.listBuffers()[0];
    for (const g of groups) {
      const prim = doc.createPrimitive()
        .setAttribute('POSITION', doc.createAccessor().setType('VEC3').setArray(new Float32Array(g.pos)).setBuffer(buffer));
      if (g.nrm.length) prim.setAttribute('NORMAL', doc.createAccessor().setType('VEC3').setArray(new Float32Array(g.nrm)).setBuffer(buffer));
      if (!isWhite(g.color)) prim.setMaterial(material(g.color));
      nm.addPrimitive(prim);
    }
    node.setMesh(nm);
    colorStats.replaced++;
  }
}

const KINDS = [
  ['copper', /_copper$/],
  ['pad', /_pad$/],
  ['via', /_via$/],
  ['silk', /_silkscreen$/],
  ['mask', /_soldermask$/],
  ['board', /_PCB$/],
];

function primY(prim) {
  const pos = prim.getAttribute('POSITION');
  const min = pos.getMin([]), max = pos.getMax([]);
  return { lo: min[1], hi: max[1], mid: (min[1] + max[1]) / 2 };
}

const groups = new Map(); // key -> {kind, prims: [], y}
const consumed = [];
for (const node of root.listNodes()) {
  const mesh = node.getMesh();
  if (!mesh) continue;
  const name = mesh.getName() || '';
  const kind = KINDS.find(([, re]) => re.test(name));
  if (!kind) continue;
  const k = kind[0];
  for (const prim of mesh.listPrimitives()) {
    let key = k;
    let y = primY(prim);
    if (k === 'copper' || k === 'pad' || k === 'silk' || k === 'mask') {
      // cluster by height (0.02 mm buckets); THT pads spanning the board go to 'padtht'
      if (k === 'pad' && y.hi - y.lo > 0.0004) key = 'padtht';
      else key = `${k}@${Math.round(y.mid / 0.00002)}`;
    }
    if (!groups.has(key)) groups.set(key, { kind: key.split('@')[0], prims: [], ys: [] });
    const g = groups.get(key);
    g.prims.push(prim);
    g.ys.push(y.mid);
  }
  consumed.push(node);
}

// Merge buckets whose heights are within 0.06 mm (copper thickness variations) per kind.
const byKind = new Map();
for (const [key, g] of groups) {
  g.y = g.ys.reduce((a, b) => a + b, 0) / g.ys.length;
  if (!byKind.has(g.kind)) byKind.set(g.kind, []);
  byKind.get(g.kind).push(g);
}
const layers = [];
for (const [kind, list] of byKind) {
  list.sort((a, b) => b.y - a.y);
  const merged = [];
  for (const g of list) {
    const last = merged[merged.length - 1];
    if (last && Math.abs(last.y - g.y) < 0.00006 && kind !== 'padtht' && kind !== 'via' && kind !== 'board') {
      last.prims.push(...g.prims);
      last.ys.push(...g.ys);
    } else merged.push({ ...g, prims: [...g.prims], ys: [...g.ys] });
  }
  merged.forEach((g, i) => {
    const name = merged.length > 1 ? `${kind}:${i}` : `${kind}`;
    const mesh = doc.createMesh(name);
    for (const p of g.prims) mesh.addPrimitive(p);
    const node = doc.createNode(name).setMesh(mesh);
    scene.addChild(node);
    const y = g.ys.reduce((a, b) => a + b, 0) / g.ys.length;
    layers.push({ name, kind, index: i, y_mm: +(y * 1000).toFixed(4), prims: g.prims.length });
  });
}
for (const node of consumed) node.dispose();

await doc.transform(
  prune(),
  // accessor dedup is O(n^2)-ish on KiCad's ~100k accessors (80 s); materials are enough
  dedup({ propertyTypes: [PropertyType.MATERIAL, PropertyType.MESH] }),
  join({ keepNamed: true }),
  weld(),
  prune(),
  meshopt({ encoder: MeshoptEncoder, level: 'medium' }),
);
await io.write(outPath, doc);
const comps = root.listNodes().filter((n) => n.getName() && !n.getName().includes(':') && n.getMesh()).length;
console.log(JSON.stringify({ layers, components: comps, step_colours: { replaced: colorStats.replaced, uncoloured_models: colorStats.nocolor, unmatched: colorStats.unmatched.slice(0, 40) } }));
