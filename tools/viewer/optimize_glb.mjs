// Restructure + compress a KiCad GLB for the viewer.
//
//   node optimize_glb.mjs in.glb out.glb
//
// KiCad 9 writes all copper (tracks + zones) of every layer into one mesh with thousands of primitives,
// and likewise pads and vias. The viewer needs one object per copper layer (layer toggles, exploded
// stack), and few draw calls. So: split the copper/pad primitives by their height (each copper layer
// sits at its own Y), join each group into a single primitive, keep component nodes (named by refdes)
// separate for picking, then weld + meshopt-compress. Prints one JSON line describing the layers.
import { NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { dedup, join, prune, weld, meshopt } from '@gltf-transform/functions';
import { MeshoptEncoder } from 'meshoptimizer';

const [, , inPath, outPath] = process.argv;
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
  dedup(),
  join({ keepNamed: true }),
  weld(),
  prune(),
  meshopt({ encoder: MeshoptEncoder, level: 'medium' }),
);
await io.write(outPath, doc);
const comps = root.listNodes().filter((n) => n.getName() && !n.getName().includes(':') && n.getMesh()).length;
console.log(JSON.stringify({ layers, components: comps }));
