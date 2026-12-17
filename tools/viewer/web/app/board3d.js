// 3D board: KiCad GLB (restructured per copper layer at build time) with PBR materials, an environment map,
// soft shadows, preset views, exploded copper stack, picking, net highlight, measuring and PNG export.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { VRMLLoader } from 'three/addons/loaders/VRMLLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { LineSegments2 } from 'three/addons/lines/LineSegments2.js';
import { LineSegmentsGeometry } from 'three/addons/lines/LineSegmentsGeometry.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { el, download, toast } from './ui.js';

const LAYER_RE = /^(copper|pad|padtht|via|silk|mask|board)(\d*)$/;
const MASKS = { green: '#0E4A28', black: '#0D0F11', blue: '#123A6E', purple: '#3A1F62', red: '#701818', yellow: '#B8961A', white: '#E8E8E2' };
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

export function create(root, app) {
  // ---------------------------------------------------------------- DOM
  const canvas = el('canvas', { tabindex: '0', 'aria-label': '3D view of the board. Drag to orbit, scroll to zoom, click a part to inspect it.' });
  const panel = el('div', { class: 'layer-panel', hidden: true });
  const viewsDock = el('div', { class: 'dock dock-views', role: 'toolbar', 'aria-label': 'Camera presets', hidden: true });
  const toolsDock = el('div', { class: 'dock dock-tools', role: 'toolbar', 'aria-label': 'Tools', hidden: true });
  const banner = el('div', { class: 'board-banner', hidden: true });
  const veil = el('div', { class: 'loading-veil', hidden: true }, el('span', { class: 'veil-text' }, 'Loading the board…'), el('div', { class: 'meter' }, el('i')));
  const empty = el('div', { class: 'empty-state', hidden: true });
  const hoverTag = el('div', { class: 'hover-tag', hidden: true });
  const hint = el('div', { class: 'hint', hidden: true });
  const readout = el('div', { class: 'measure-readout', hidden: true });
  root.append(canvas, panel, viewsDock, toolsDock, banner, veil, empty, hoverTag, hint, readout);

  // ---------------------------------------------------------------- three
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: false, powerPreference: 'high-performance' });
  const mobile = matchMedia('(pointer: coarse)').matches || Math.min(screen.width, screen.height) < 600;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, mobile ? 1.75 : 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = mobile ? THREE.PCFShadowMap : THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.035).texture;
  pmrem.dispose();
  scene.environmentIntensity = 0.85;

  const camera = new THREE.PerspectiveCamera(32, 1, 0.5, 6000);
  camera.position.set(60, 70, 90);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.09;
  controls.screenSpacePanning = true;
  controls.zoomToCursor = true;
  controls.minDistance = 4;
  controls.maxDistance = 1500;

  const hemi = new THREE.HemisphereLight(0xdfe8f0, 0x2a2418, 0.35);
  scene.add(hemi);
  const key = new THREE.DirectionalLight(0xfff4e6, 2.2);
  key.castShadow = true;
  key.shadow.mapSize.set(mobile ? 1024 : 2048, mobile ? 1024 : 2048);
  key.shadow.radius = 6;
  key.shadow.blurSamples = 16;
  key.shadow.bias = -0.0004;
  key.shadow.normalBias = 0.02;
  scene.add(key, key.target);
  const rim = new THREE.DirectionalLight(0xbfd4ff, 0.7);
  scene.add(rim);

  const ground = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShadowMaterial({ opacity: 0.32, color: 0x05070a }));
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);

  const grid = new THREE.GridHelper(400, 80, 0x3a4550, 0x2c353e);
  grid.material.transparent = true;
  grid.material.opacity = 0.55;
  grid.position.y = -6;
  scene.add(grid);

  const world = new THREE.Group();   // board space in mm, centred on the outline
  scene.add(world);
  const overlay = new THREE.Group(); // net highlight, selection box, measurement
  world.add(overlay);

  // ---------------------------------------------------------------- state
  let model = null;          // gltf.scene (scaled to mm)
  let glbUrl = null;
  let board = { cx: 0, cy: 0, w: 60, h: 40, t: 1.6 };
  const layers = { copper: [], pad: [], silk: [], mask: [], via: [], padtht: [], board: [] };
  const comps = new Map();   // ref -> {obj, side, baseY}
  let slots = [];            // copper layer heights (mm), top to bottom
  let explode = 0, explodeTarget = 0;
  let maskColor = 'green', userMask = false;
  let visible = true;
  let dirty = true;
  let tween = null;
  let measuring = false, measurePts = [], measureObjs = [];
  let selected = null, selBox = null, netLines = null;
  let loading = false;
  const state = { glbLoaded: false, error: null, components: 0, layerCounts: {} };

  // ---------------------------------------------------------------- materials
  const M = {
    copper: new THREE.MeshStandardMaterial({ color: 0xc27a43, metalness: 1, roughness: 0.34 }),
    inner: new THREE.MeshStandardMaterial({ color: 0xb87545, metalness: 1, roughness: 0.42 }),
    enig: new THREE.MeshStandardMaterial({ color: 0xe8c370, metalness: 1, roughness: 0.2 }),
    silk: new THREE.MeshStandardMaterial({ color: 0xf2f2ec, roughness: 0.72, metalness: 0 }),
    mask: new THREE.MeshPhysicalMaterial({ color: MASKS.green, roughness: 0.42, metalness: 0, clearcoat: 0.18, clearcoatRoughness: 0.45, transparent: true, opacity: 0.93 }),
    fr4: new THREE.MeshStandardMaterial({ color: 0x5c5438, roughness: 0.85, metalness: 0, transparent: true, opacity: 1 }),
  };
  M.mask.depthWrite = true;

  function setMask(name) {
    maskColor = name;
    M.mask.color.set(MASKS[name] || name);
    M.mask.opacity = name === 'white' ? 0.97 : 0.93;
    M.silk.color.set(name === 'white' ? 0x15171a : 0xf2f2ec);
    dirty = true;
  }

  // ---------------------------------------------------------------- loading
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);

  async function load(url) {
    if (loading) return;
    loading = true;
    veil.hidden = false;
    veil.querySelector('.veil-text').textContent = 'Loading the 3D board…';
    const meter = veil.querySelector('.meter i');
    try {
      const gltf = await loader.loadAsync(url, (e) => { if (e.total) meter.style.width = `${Math.round(e.loaded / e.total * 100)}%`; });
      install(gltf.scene);
      await addVrml(app.manifest?.glb?.vrml || []);
      glbUrl = url;
      state.glbLoaded = true;
      state.error = null;
    } catch (e) {
      state.error = String(e.message || e);
      console.error('GLB load failed', e);
      veil.querySelector('.veil-text').textContent = 'The 3D model failed to load: ' + state.error;
      loading = false;
      return;
    }
    veil.hidden = true;
    loading = false;
  }

  function install(gscene) {
    if (model) { world.remove(model); disposeTree(model); }
    for (const k of Object.keys(layers)) layers[k] = [];
    comps.clear();
    model = gscene;
    world.position.set(0, 0, 0);
    for (const h of [...world.children]) if (h.userData.vrml) world.remove(h);
    model.scale.setScalar(1000);
    world.add(model);
    model.updateMatrixWorld(true);

    const pcb = app.data?.pcb;
    const refs = new Set([...app.fps.keys(), ...app.comps.keys()]);
    const box = new THREE.Box3();
    const tmp = [];
    model.traverse((o) => {
      const m = LAYER_RE.exec(o.name);
      if (m && (o.isMesh || o.children.some((c) => c.isMesh))) { tmp.push([m[1], m[2] === '' ? 0 : Number(m[2]), o]); return; }
    });
    // components: highest ancestor whose name is a known reference
    model.traverse((o) => {
      if (!refs.has(o.name) || comps.has(o.name)) return;
      for (let p = o.parent; p; p = p.parent) if (comps.has(p.name)) return;
      comps.set(o.name, { obj: o });
    });
    for (const [kind, idx, o] of tmp) {
      box.setFromObject(o);
      const ymm = (box.min.y + box.max.y) / 2;
      layers[kind][idx] = { obj: o, y: ymm, baseY: o.position.y, baseSY: o.scale.y, kind, idx };
      o.traverse((m) => {
        if (!m.isMesh) return;
        m.material = kind === 'copper' ? (idx === 0 || idx === countOf(tmp, 'copper') - 1 ? M.copper : M.inner)
          : kind === 'pad' || kind === 'via' || kind === 'padtht' ? M.enig
          : kind === 'silk' ? M.silk : kind === 'mask' ? M.mask : M.fr4;
        m.castShadow = kind === 'board' || kind === 'mask';
        m.receiveShadow = true;
      });
    }
    for (const k of Object.keys(layers)) layers[k] = layers[k].filter(Boolean);
    // copper slots (top to bottom): copper meshes when the board has tracks/zones, else the pad layers
    const ys = [...layers.copper, ...layers.pad].map((l) => l.y).sort((a, b) => b - a);
    slots = [];
    for (const y of ys) if (!slots.length || Math.abs(slots[slots.length - 1] - y) > 0.05) slots.push(y);
    for (const k of ['copper', 'pad', 'silk', 'mask']) for (const l of layers[k]) l.slot = nearestCu(l.y);

    // board extents: prefer the outline from pcbnew, fall back to the board mesh
    const all = new THREE.Box3().setFromObject(layers.board[0]?.obj || model);
    const thick = all.max.y - all.min.y;
    if (pcb?.board?.has_outline) {
      const [x, y, w, h] = pcb.board.outline;
      board = { cx: x + w / 2, cy: y + h / 2, w, h, t: pcb.board.thickness || thick, ymid: (all.min.y + all.max.y) / 2 };
    } else {
      board = { cx: (all.min.x + all.max.x) / 2, cy: (all.min.z + all.max.z) / 2, w: all.max.x - all.min.x, h: all.max.z - all.min.z, t: thick, ymid: (all.min.y + all.max.y) / 2 };
    }
    world.position.set(-board.cx, -board.ymid, -board.cy);
    world.updateMatrixWorld(true);
    { const sph = new THREE.Box3().setFromObject(model).getBoundingSphere(new THREE.Sphere()); board.r = sph.radius; board.center = sph.center; }

    for (const [ref, c] of comps) {
      box.setFromObject(c.obj);
      c.side = (box.min.y + box.max.y) / 2 >= board.ymid ? 'F' : 'B';
      c.baseY = c.obj.position.y;
      c.obj.traverse((m) => {
        if (!m.isMesh) return;
        m.castShadow = true;
        m.receiveShadow = true;
        if (Array.isArray(m.material)) return;
        const mat = m.material;
        // primitives KiCad/STEP left without a colour get a material by part type
        if (!mat || (!mat.name && mat.color?.r === 1 && mat.color?.g === 1 && mat.color?.b === 1)) m.material = fallbackMat(ref);
        else if (mat.isMeshStandardMaterial && mat.roughness < 0.08) mat.roughness = 0.12;
      });
    }
    state.components = comps.size;
    state.layerCounts = Object.fromEntries(Object.entries(layers).map(([k, v]) => [k, v.length]));

    // lights and ground sized to the board
    const R = Math.max(board.w, board.h);
    key.position.set(R * 0.55, R * 1.4, R * 0.75);
    key.target.position.set(0, 0, 0);
    const sc = key.shadow.camera;
    sc.left = -R; sc.right = R; sc.top = R; sc.bottom = -R; sc.near = R * 0.2; sc.far = R * 4;
    sc.updateProjectionMatrix();
    rim.position.set(-R, R * 0.6, -R * 1.2);
    ground.scale.set(R * 8, R * 8, 1);
    ground.position.y = -board.t / 2 - Math.max(3, R * 0.06);
    grid.position.y = ground.position.y - 0.01;
    grid.scale.setScalar(Math.max(0.25, R * 4 / 400));
    controls.maxDistance = R * 12;
    controls.minDistance = R * 0.05;

    buildPanel();
    applyVisibility();
    applyExplode();
    if (!userMask) {
      const mc = (pcb?.board?.mask_color || '').toLowerCase();
      maskColor = MASKS[mc] ? mc : /^#/.test(mc) ? mc.slice(0, 7) : 'green';
    }
    setMask(maskColor);
    resize();
    if (!camera.userData.placed) { preset('iso-front', true); camera.userData.placed = true; }
    if (selected) select(app.selection);
    dirty = true;
  }

  const FALLBACK = {};
  function fallbackMat(ref) {
    const p = (/^[A-Za-z]+/.exec(ref) || ['X'])[0].toUpperCase();
    const spec = { U: [0x1d1f22, 0, 0.5], Y: [0xb9bcc2, 0.9, 0.3], X: [0xb9bcc2, 0.9, 0.3], J: [0xc4c8ce, 0.9, 0.3],
      P: [0xc4c8ce, 0.9, 0.3], C: [0xb79a6c, 0, 0.6], R: [0x18191b, 0, 0.55], L: [0x2a2b2e, 0, 0.6], FB: [0x2a2b2e, 0, 0.6],
      D: [0x1d1f22, 0, 0.5], LED: [0xeeeeea, 0, 0.3], Q: [0x1d1f22, 0, 0.5], SW: [0x2b2d31, 0, 0.5], TP: [0xe8c370, 1, 0.25],
      H: [0xe8c370, 1, 0.25], F: [0x2a2b2e, 0, 0.6] }[p] || [0x2a2c30, 0, 0.55];
    if (!FALLBACK[p]) FALLBACK[p] = new THREE.MeshStandardMaterial({ color: spec[0], metalness: spec[1], roughness: spec[2] });
    return FALLBACK[p];
  }

  // VRML-only models (KiCad's GLB export skips them): place them with KiCad's model transform
  async function addVrml(list) {
    if (!list.length || !model) return;
    const loader = new VRMLLoader();
    const all = new THREE.Box3().setFromObject(layers.board[0]?.obj || model);
    const D = THREE.MathUtils.degToRad;
    for (const v of list) {
      let obj;
      try { obj = await loader.loadAsync(v.url); } catch (e) { console.warn('VRML', v.file, e); continue; }
      obj.traverse((m) => {
        if (!m.isMesh) return;
        const c = m.material?.color || new THREE.Color(0x888888);
        const metal = c.r > 0.5 && Math.abs(c.r - c.g) < 0.08 && Math.abs(c.g - c.b) < 0.08;
        m.material = new THREE.MeshStandardMaterial({ color: c, metalness: metal ? 0.85 : 0, roughness: metal ? 0.32 : 0.55, side: THREE.DoubleSide });
        m.castShadow = m.receiveShadow = true;
      });
      const holder = new THREE.Group();                 // footprint position / rotation / side
      holder.name = v.ref;
      holder.userData.vrml = true;
      // `all` is a world-space box and `world` is already shifted by -board.ymid: convert to world-local,
      // otherwise every VRML model sinks into the board by ymid
      holder.position.set(v.x, (v.side === 'B' ? all.min.y : all.max.y) - world.position.y, v.y);
      holder.rotation.y = D(v.rot);
      const flip = new THREE.Group();
      if (v.side === 'B') flip.rotation.z = Math.PI;
      const off = new THREE.Group();                    // model offset (KiCad x, y-north, z-up) -> (x, z, -y)
      off.position.set(v.offset[0], v.offset[2], -v.offset[1]);
      const rz = new THREE.Group(); rz.rotation.y = D(-v.rotation[2]);
      const ry = new THREE.Group(); ry.rotation.z = D(v.rotation[1]);
      const rx = new THREE.Group(); rx.rotation.x = D(-v.rotation[0]);
      const sc = new THREE.Group(); sc.scale.set(v.scale[0], v.scale[2], v.scale[1]);
      const unit = new THREE.Group();                   // VRML: 1 unit = 0.1 in, y-north / z-up
      unit.scale.setScalar(2.54);
      unit.rotation.x = -Math.PI / 2;
      unit.add(obj); sc.add(unit); rx.add(sc); ry.add(rx); rz.add(ry); off.add(rz); flip.add(off); holder.add(flip);
      world.add(holder);
      comps.set(v.ref, { obj: holder, side: v.side, baseY: holder.position.y, unit: 1 });
    }
    state.components = comps.size;
    world.updateMatrixWorld(true);
    const bb = new THREE.Box3().setFromObject(model);
    for (const h of world.children) if (h.userData.vrml) bb.expandByObject(h);
    { const sph = bb.getBoundingSphere(new THREE.Sphere()); board.r = sph.radius; board.center = sph.center; }
    if (!userMoved && currentPreset) preset(currentPreset, true);
    buildPanel();
    applyVisibility();
    applyExplode();
    dirty = true;
  }

  function countOf(list, kind) { return list.filter(([k]) => k === kind).length; }

  function disposeTree(o) {
    o.traverse((m) => {
      if (m.geometry) m.geometry.dispose();
      const mats = Array.isArray(m.material) ? m.material : [m.material];
      for (const mat of mats) if (mat && !Object.values(M).includes(mat)) mat.dispose?.();
    });
  }

  // ---------------------------------------------------------------- layer panel
  const vis = { top: true, bottom: true, silk: true, mask: true, board: true, copper: [] };

  function cuName(i) {
    const names = app.data?.pcb?.board?.copper_layers;
    return names?.[i] || (i === 0 ? 'F.Cu' : i === slots.length - 1 ? 'B.Cu' : `In${i}.Cu`);
  }
  function cuCanon(i) { return app.data?.pcb?.board?.copper_canonical?.[i] || cuName(i); }

  function buildPanel() {
    panel.innerHTML = '';
    panel.hidden = false;
    const row = (label, checked, on, sw, sub) => {
      const id = 'tg-' + Math.random().toString(36).slice(2, 8);
      return el('label', { class: 'toggle-row', for: id },
        el('input', { type: 'checkbox', id, checked: checked || undefined, onchange: (e) => { on(e.target.checked); applyVisibility(); } }),
        sw ? el('span', { class: 'sw', style: `background:${sw}` }) : null, label, sub ? el('span', { class: 'sub' }, sub) : null);
    };
    panel.append(el('button', { class: 'insp-close only-mobile', 'aria-label': 'Close layers', onclick: () => document.body.classList.remove('panel-open') }, '×'));
    const nTop = [...comps.values()].filter((c) => c.side === 'F').length;
    panel.append(el('h3', {}, 'Parts'), el('div', { class: 'rows' },
      row('Top side', vis.top, (v) => { vis.top = v; }, null, String(nTop)),
      row('Bottom side', vis.bottom, (v) => { vis.bottom = v; }, null, String(comps.size - nTop))));
    const cu = el('div', { class: 'rows' });
    vis.copper = slots.map((_, i) => vis.copper[i] ?? true);
    slots.forEach((_, i) => {
      const nm = cuName(i), canon = cuCanon(i);
      cu.append(row(nm, vis.copper[i], (v) => { vis.copper[i] = v; }, i === 0 || i === slots.length - 1 ? '#C27A43' : '#9C6A44', nm !== canon ? canon : `L${i + 1}`));
    });
    panel.append(el('h3', {}, layers.copper.length ? `Copper (${slots.length} layers)` : `Copper (${slots.length} layers, pads only: not routed yet)`), cu);
    panel.append(el('h3', {}, 'Board'), el('div', { class: 'rows' },
      row('Silkscreen', vis.silk, (v) => { vis.silk = v; }),
      row('Soldermask', vis.mask, (v) => { vis.mask = v; }),
      row('Substrate', vis.board, (v) => { vis.board = v; })));
    const slider = el('input', { type: 'range', min: 0, max: 1, step: 0.01, value: explodeTarget, 'aria-label': 'Explode copper layers',
      oninput: (e) => { explodeTarget = Number(e.target.value); } });
    panel.append(el('div', { class: 'explode' }, el('label', {}, el('span', {}, 'Explode stack'), el('kbd', {}, 'E')), slider));
    panel.append(el('div', { class: 'explode', style: 'margin-top:8px' }, el('label', {}, el('span', {}, 'Soldermask colour')),
      el('div', { style: 'display:flex;gap:5px' }, Object.entries(MASKS).map(([k, c]) => el('button', {
        title: k, 'aria-label': `${k} soldermask`, style: `width:20px;height:20px;border-radius:50%;border:2px solid ${k === maskColor ? '#E2B655' : 'transparent'};background:${c};padding:0`,
        onclick: (e) => { userMask = true; setMask(k); buildPanel(); [...e.target.parentNode.children].forEach((b) => { b.style.borderColor = b === e.target ? '#E2B655' : 'transparent'; }); },
      })))));
    panel.querySelector('input[type=range]').dataset.role = 'explode';
  }

  function applyVisibility() {
    for (const [, c] of comps) c.obj.visible = c.side === 'F' ? vis.top : vis.bottom;
    for (const l of layers.copper) l.obj.visible = vis.copper[l.slot] !== false;
    // pads and silk follow their copper layer
    for (const l of [...layers.pad, ...layers.silk, ...layers.mask]) {
      const i = l.slot;
      const cuOn = vis.copper[i] !== false;
      l.obj.visible = l.kind === 'silk' ? vis.silk && cuOn : l.kind === 'mask' ? vis.mask : cuOn;
    }
    for (const l of layers.board) l.obj.visible = vis.board;
    dirty = true;
  }

  function nearestCu(y) {
    let best = 0, d = Infinity;
    slots.forEach((sy, i) => { const dd = Math.abs(sy - y); if (dd < d) { d = dd; best = i; } });
    return best;
  }

  // ---------------------------------------------------------------- explode
  function layerOffset(i) {
    const n = slots.length || 2;
    const gap = Math.max(4, Math.max(board.w, board.h) * 0.09);
    return ((n - 1) / 2 - i) * gap * explode;
  }
  function applyExplode() {
    const n = slots.length || 2;
    const s = 1 / 1000; // model is scaled to mm
    for (const l of [...layers.copper, ...layers.pad, ...layers.silk, ...layers.mask]) l.obj.position.y = l.baseY + layerOffset(l.slot) * s;
    for (const [, c] of comps) c.obj.position.y = c.baseY + layerOffset(c.side === 'F' ? 0 : n - 1) * (c.unit ?? s);
    // vias and through-hole barrels stretch to keep joining the layers
    const span = (layerOffset(0) - layerOffset(n - 1));
    for (const l of [...layers.via, ...layers.padtht]) {
      const k = (board.t + span) / board.t;
      const mid = board.ymid / 1000;
      l.obj.scale.y = l.baseSY * k;
      l.obj.position.y = mid + (l.baseY - mid) * k;
    }
    M.fr4.opacity = 1 - 0.88 * Math.min(1, explode * 2.5);
    M.fr4.depthWrite = M.fr4.opacity > 0.9;
    for (const ov of overlay.children) if (ov.userData.layer !== undefined) ov.position.y = layerOffset(ov.userData.layer);
    if (selBox && selected?.type === 'comp') placeSelBox(selected.ref);
    dirty = true;
  }

  // ---------------------------------------------------------------- camera presets
  function edgeDir(re) {
    // the board edge nearest to (or overhung by) the connector's footprint
    const o = app.data?.pcb?.board?.outline;
    let best = null; // over all matching connectors (a cage overhangs its edge more than its host connector)
    for (const f of app.data?.pcb?.footprints || []) {
      const c = app.comps.get(f.ref);
      const hay = `${f.fpid.split(':').pop()} ${f.value} ${c?.description || ''} ${c?.mpn || ''}`; // not the library name
      if (!re.test(hay) || !/^J/i.test(f.ref) || !o) continue;
      const [bx, by, bw, bh] = f.bbox;
      const gaps = [
        [bx - o[0], new THREE.Vector3(-1, 0, 0)], [o[0] + o[2] - (bx + bw), new THREE.Vector3(1, 0, 0)],
        [by - o[1], new THREE.Vector3(0, 0, -1)], [o[1] + o[3] - (by + bh), new THREE.Vector3(0, 0, 1)],
      ];
      for (const g of gaps) if (!best || g[0] < best[0]) best = g;
    }
    return best ? best[1] : null;
  }
  function sfpDir() { return edgeDir(/sfp|74441/i) || new THREE.Vector3(1, 0, 0); }
  function usbDir() { return edgeDir(/usb.?c|type.?c|105450|USB_C/i) || sfpDir().clone().negate(); }

  function preset(name, instant = false) {
    const R = Math.max(board.w, board.h);
    // distance that fits the board's bounding sphere in the narrower field of view (portrait phones too)
    const vfov = THREE.MathUtils.degToRad(camera.fov);
    const hfov = 2 * Math.atan(Math.tan(vfov / 2) * camera.aspect);
    const r = board.r || 0.5 * Math.hypot(board.w, board.h, 6);
    const d = (r / Math.sin(Math.min(vfov, hfov) / 2)) * 0.95;
    const portrait = camera.aspect < 0.9 && board.w > board.h;
    const target = new THREE.Vector3(0, 0, 0);
    const ctr = board.center ? new THREE.Vector3(board.center.x, 0, board.center.z) : new THREE.Vector3();
    let pos;
    const elev = (dir, deg, yaw, dist) => {
      const v = dir.clone().applyAxisAngle(new THREE.Vector3(0, 1, 0), THREE.MathUtils.degToRad(yaw));
      const e = THREE.MathUtils.degToRad(deg);
      return v.multiplyScalar(Math.cos(e) * dist).add(new THREE.Vector3(0, Math.sin(e) * dist, 0));
    };
    switch (name) {
      case 'top': pos = portrait ? new THREE.Vector3(0.001, d * 0.62, 0) : new THREE.Vector3(0, d, 0.001); break;
      case 'bottom': pos = portrait ? new THREE.Vector3(0.001, -d * 0.62, 0) : new THREE.Vector3(0, -d, -0.001); break;
      case 'iso-front': pos = elev(sfpDir(), portrait ? 42 : 36, portrait ? -14 : -38, d); break;
      case 'iso-rear': pos = elev(usbDir(), portrait ? 42 : 36, portrait ? -14 : -38, d); break;
      case 'sfp': { const dir = sfpDir(); pos = elev(dir, 14, 0, R * 0.95); target.copy(dir).multiplyScalar(dir.x ? board.w * 0.3 : board.h * 0.3); pos.add(target); break; }
      case 'usb': { const dir = usbDir(); pos = elev(dir, 14, 0, R * 0.95); target.copy(dir).multiplyScalar(dir.x ? board.w * 0.3 : board.h * 0.3); pos.add(target); break; }
      default: return;
    }
    if (name !== 'sfp' && name !== 'usb') { pos.add(ctr); target.add(ctr); }
    flyTo(pos, target, instant);
    currentPreset = name;
    userMoved = false;
    for (const b of viewsDock.querySelectorAll('button[data-preset]')) b.setAttribute('aria-pressed', String(b.dataset.preset === name));
  }
  let currentPreset = null, userMoved = false;

  function flyTo(pos, target, instant) {
    if (instant || reduceMotion) {
      camera.position.copy(pos); controls.target.copy(target); controls.update(); dirty = true; return;
    }
    tween = { t0: performance.now(), dur: 650, p0: camera.position.clone(), p1: pos, q0: controls.target.clone(), q1: target };
  }

  function frameBox(b3, zoom = 3.2) {
    const c = b3.getCenter(new THREE.Vector3());
    const vfov = THREE.MathUtils.degToRad(camera.fov);
    const minFov = Math.min(vfov, 2 * Math.atan(Math.tan(vfov / 2) * camera.aspect));
    // distance that shows about zoom/1.6 part-diameters of context in the narrower field of view
    const radius = Math.max(3, b3.getSize(new THREE.Vector3()).length() / 2);
    const dist = (radius / Math.sin(minFov / 2)) * (zoom / 1.6);
    const dir = camera.position.clone().sub(controls.target).normalize();
    if (Math.abs(dir.y) < 0.25) dir.y = 0.6;
    dir.normalize();
    flyTo(c.clone().add(dir.multiplyScalar(dist)), c, false);
    userMoved = true;
  }

  // ---------------------------------------------------------------- selection
  function clearSel() {
    if (selBox) { overlay.remove(selBox); selBox.geometry.dispose(); selBox = null; }
    if (netLines) { for (const o of netLines) { overlay.remove(o); o.geometry.dispose(); } netLines = null; }
    for (const [, c] of comps) if (c.hl) { restoreMats(c); }
    dirty = true;
  }
  function restoreMats(c) {
    c.obj.traverse((m) => { if (m.isMesh && m.userData.origMat) { m.material = m.userData.origMat; delete m.userData.origMat; } });
    c.hl = false;
  }
  function placeSelBox(ref) {
    const c = comps.get(ref);
    if (!c || !selBox) return;
    const b = new THREE.Box3().setFromObject(c.obj);
    world.worldToLocal(b.min); world.worldToLocal(b.max);
    const pad = 0.25;
    b.min.addScalar(-pad); b.max.addScalar(pad);
    selBox.box = b;
  }
  function select(sel) {
    clearSel();
    selected = sel;
    if (!sel || !model) return;
    if (sel.type === 'comp') {
      const c = comps.get(sel.ref);
      if (!c) return;
      c.obj.traverse((m) => {
        if (!m.isMesh) return;
        m.userData.origMat = m.material;
        const mk = (mat) => { const x = mat.clone(); if (x.emissive) { x.emissive.set(0xe2b655); x.emissiveIntensity = 0.35; } return x; };
        m.material = Array.isArray(m.material) ? m.material.map(mk) : mk(m.material);
      });
      c.hl = true;
      selBox = new THREE.Box3Helper(new THREE.Box3(), 0xe2b655);
      selBox.material.depthTest = false;
      selBox.renderOrder = 10;
      overlay.add(selBox);
      placeSelBox(sel.ref);
    } else if (sel.type === 'net') {
      drawNet(sel.name);
    }
    dirty = true;
  }

  function drawNet(name) {
    const g = app.data?.pcb?.nets?.[name];
    if (!g) return;
    const byLayer = new Map();
    const names = app.data.pcb.board.copper_layers;
    const push = (layer, arr) => { if (!byLayer.has(layer)) byLayer.set(layer, []); byLayer.get(layer).push(...arr); };
    const res = new THREE.Vector2(); renderer.getSize(res);
    for (const [layer, x1, y1, x2, y2] of g.t) push(layer, [x1, 0, y1, x2, 0, y2]);
    for (const [layer, x1, y1, xm, ym, x2, y2] of g.a) push(layer, [x1, 0, y1, xm, 0, ym, xm, 0, ym, x2, 0, y2]);
    for (const [ref, , x, y, w, h, rot, , ls] of g.p) {
      void ref;
      const a = THREE.MathUtils.degToRad(-rot);
      const cs = Math.cos(a), sn = Math.sin(a);
      const pts = [[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]].map(([u, v]) => [x + u * cs - v * sn, y + u * sn + v * cs]);
      const seg = [];
      for (let i = 0; i < 4; i++) { const p = pts[i], q = pts[(i + 1) % 4]; seg.push(p[0], 0, p[1], q[0], 0, q[1]); }
      for (const l of ls) if (l === ls[0] || l === ls[ls.length - 1]) push(l, seg);
    }
    netLines = [];
    for (const [layer, arr] of byLayer) {
      const i = Math.max(0, names.indexOf(layer));
      const y = (slots[i] ?? board.ymid) + (i === 0 ? 0.08 : i === names.length - 1 ? -0.08 : 0.04);
      for (let k = 1; k < arr.length; k += 3) arr[k] = y;
      const geo = new LineSegmentsGeometry().setPositions(arr);
      const mat = new LineMaterial({ color: 0xffd27a, linewidth: 2.4, worldUnits: false, depthTest: false, transparent: true, opacity: 0.95 });
      mat.resolution.copy(res);
      const ls = new LineSegments2(geo, mat);
      ls.renderOrder = 20;
      ls.userData.layer = i;
      ls.position.y = layerOffset(i);
      overlay.add(ls);
      netLines.push(ls);
    }
    dirty = true;
  }

  // ---------------------------------------------------------------- picking
  const ray = new THREE.Raycaster();
  const ndc = new THREE.Vector2();
  function pick(ev, { compsOnly = false } = {}) {
    const r = canvas.getBoundingClientRect();
    ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, camera);
    const targets = [];
    for (const [, c] of comps) if (c.obj.visible) targets.push(c.obj);
    if (!compsOnly) for (const k of ['copper', 'pad', 'mask', 'board', 'silk']) for (const l of layers[k]) if (l.obj.visible) targets.push(l.obj);
    const hits = ray.intersectObjects(targets, true);
    for (const h of hits) {
      if (h.object.material === M.mask && M.mask.opacity < 1 && hits.length > 1) {
        // look through the soldermask to the copper underneath when it is directly below
      }
      let o = h.object;
      while (o && !comps.has(o.name) && !LAYER_RE.test(o.name)) o = o.parent;
      if (!o) continue;
      if (comps.has(o.name)) return { type: 'comp', ref: o.name, point: h.point };
      const m = LAYER_RE.exec(o.name);
      return { type: 'layer', kind: m[1], idx: Number(m[2] || 0), point: h.point };
    }
    return null;
  }

  function netAt(worldPt, idx) {
    const g = app.data?.pcb?.nets;
    if (!g) return null;
    const p = world.worldToLocal(worldPt.clone());
    const x = p.x, y = p.z;
    const layer = app.data.pcb.board.copper_layers[idx];
    let best = null, bd = Infinity;
    for (const [name, n] of Object.entries(g)) {
      for (const [l, x1, y1, x2, y2, w] of n.t) {
        if (l !== layer) continue;
        const d = segDist(x, y, x1, y1, x2, y2) - w / 2;
        if (d < bd) { bd = d; best = name; }
      }
      for (const [, , px, py, w, h, , , ls] of n.p) {
        if (!ls.includes(layer)) continue;
        const d = Math.hypot(px - x, py - y) - Math.min(w, h) / 2;
        if (d < bd) { bd = d; best = name; }
      }
    }
    if (bd < 0.15) return best;
    for (const [name, n] of Object.entries(g)) for (const [l, pts] of n.z) if (l === layer && inPoly(x, y, pts)) return name;
    return null;
  }
  function segDist(px, py, x1, y1, x2, y2) {
    const dx = x2 - x1, dy = y2 - y1;
    const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy || 1)));
    return Math.hypot(px - x1 - t * dx, py - y1 - t * dy);
  }
  function inPoly(x, y, pts) {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const [xi, yi] = pts[i], [xj, yj] = pts[j];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }

  let down = null, lastTap = null;
  canvas.addEventListener('dblclick', (e) => { const h = model && pick(e, { compsOnly: true }); if (h) { app.select({ type: 'comp', ref: h.ref }); api.focusComp(h.ref); } });
  canvas.addEventListener('pointerdown', (e) => { down = { x: e.clientX, y: e.clientY, t: performance.now() }; tween = null; });
  canvas.addEventListener('pointerup', (e) => {
    if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 4 || !model) { down = null; return; }
    down = null;
    if (measuring) { measureClick(e); return; }
    document.body.classList.remove('panel-open');
    if (e.pointerType === 'touch') {
      const now = performance.now();
      if (lastTap && now - lastTap.t < 320 && Math.hypot(e.clientX - lastTap.x, e.clientY - lastTap.y) < 30) {
        lastTap = null;
        const h2 = pick(e, { compsOnly: true });
        if (h2) { app.select({ type: 'comp', ref: h2.ref }); api.focusComp(h2.ref); return; }
      } else lastTap = { t: now, x: e.clientX, y: e.clientY };
    }
    const h = pick(e);
    if (!h) { app.select(null); return; }
    if (h.type === 'comp' && !e.altKey) app.select({ type: 'comp', ref: h.ref });
    else if (h.type === 'layer' && (h.kind === 'copper' || h.kind === 'pad' || h.kind === 'mask')) {
      const idx = h.kind === 'mask' ? (h.idx === 0 ? 0 : slots.length - 1) : (layers[h.kind][h.idx]?.slot ?? 0);
      const net = netAt(h.point, idx);
      if (net) app.select({ type: 'net', name: net }); else app.select(null);
    } else app.select(null);
  });
  let hoverT = 0;
  canvas.addEventListener('pointermove', (e) => {
    if (e.buttons || !model || measuring) { hoverTag.hidden = true; return; }
    const now = performance.now();
    if (now - hoverT < 70) return;
    hoverT = now;
    const h = pick(e, { compsOnly: true });
    if (h?.type === 'comp') {
      const c = app.comps.get(h.ref);
      const r = root.getBoundingClientRect();
      hoverTag.innerHTML = `<span class="ref">${h.ref}</span>${c?.value || app.fps.get(h.ref)?.value || ''}`;
      hoverTag.style.left = `${e.clientX - r.left}px`; hoverTag.style.top = `${e.clientY - r.top}px`;
      hoverTag.hidden = false;
      canvas.style.cursor = 'pointer';
    } else { hoverTag.hidden = true; canvas.style.cursor = ''; }
  });
  canvas.addEventListener('pointerleave', () => { hoverTag.hidden = true; });

  // ---------------------------------------------------------------- measuring
  function setMeasuring(on) {
    measuring = on;
    toolsDock.querySelector('[data-tool="measure"]')?.setAttribute('aria-pressed', String(on));
    hint.hidden = !on;
    hint.textContent = 'Click two points to measure. Esc to stop.';
    if (!on) clearMeasure();
  }
  function clearMeasure() {
    for (const o of measureObjs) { overlay.remove(o); o.geometry?.dispose(); }
    measureObjs = []; measurePts = [];
    readout.hidden = true;
    dirty = true;
  }
  function measureClick(e) {
    const r = canvas.getBoundingClientRect();
    ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, camera);
    const hits = ray.intersectObjects([model], true).filter((h) => h.object.visible);
    if (!hits.length) return;
    if (measurePts.length === 2) clearMeasure();
    const p = world.worldToLocal(hits[0].point.clone());
    measurePts.push(p);
    const dot = new THREE.Mesh(new THREE.SphereGeometry(Math.max(board.w, board.h) / 300, 16, 12), new THREE.MeshBasicMaterial({ color: 0xe2b655, depthTest: false }));
    dot.position.copy(p); dot.renderOrder = 30;
    overlay.add(dot); measureObjs.push(dot);
    if (measurePts.length === 2) {
      const [a, b] = measurePts;
      const geo = new LineSegmentsGeometry().setPositions([a.x, a.y, a.z, b.x, b.y, b.z]);
      const mat = new LineMaterial({ color: 0xe2b655, linewidth: 2, depthTest: false, transparent: true });
      renderer.getSize(mat.resolution);
      const line = new LineSegments2(geo, mat);
      line.renderOrder = 30;
      overlay.add(line); measureObjs.push(line);
      const d = a.distanceTo(b);
      readout.textContent = `${d.toFixed(2)} mm   Δx ${Math.abs(b.x - a.x).toFixed(2)}  Δy ${Math.abs(b.z - a.z).toFixed(2)}  Δz ${Math.abs(b.y - a.y).toFixed(2)}`;
      readout.hidden = false;
      hint.textContent = 'Click again to start a new measurement. Esc to stop.';
    }
    dirty = true;
  }
  function placeReadout() {
    if (readout.hidden || measurePts.length < 2) return;
    const mid = measurePts[0].clone().add(measurePts[1]).multiplyScalar(0.5);
    world.localToWorld(mid);
    mid.project(camera);
    const r = canvas.getBoundingClientRect();
    readout.style.left = `${(mid.x + 1) / 2 * r.width}px`;
    readout.style.top = `${(1 - mid.y) / 2 * r.height}px`;
  }

  // ---------------------------------------------------------------- screenshot
  function screenshot() {
    renderer.render(scene, camera);
    const w = canvas.width, h = canvas.height;
    const c2 = document.createElement('canvas');
    c2.width = w; c2.height = h;
    const g = c2.getContext('2d');
    const grd = g.createRadialGradient(w / 2, h * 0.38, 0, w / 2, h * 0.38, Math.max(w, h) * 0.75);
    grd.addColorStop(0, '#34404B'); grd.addColorStop(0.48, '#222B33'); grd.addColorStop(1, '#161C22');
    g.fillStyle = grd; g.fillRect(0, 0, w, h);
    g.drawImage(canvas, 0, 0);
    c2.toBlob((b) => {
      const sha = app.manifest?.git?.short || 'build';
      download(b, `opensfp-rev2-${currentPreset || 'view'}-${sha}.png`);
      toast('Saved a PNG of the current view');
    }, 'image/png');
  }

  // ---------------------------------------------------------------- docks
  const ICON = {
    top: '<svg viewBox="0 0 20 20"><rect x="3" y="5" width="14" height="10" rx="1"/><path d="M10 1v3M8.5 2.5L10 4l1.5-1.5"/></svg>',
    bottom: '<svg viewBox="0 0 20 20"><rect x="3" y="5" width="14" height="10" rx="1" stroke-dasharray="2 1.6"/><path d="M10 19v-3M8.5 17.5L10 16l1.5 1.5"/></svg>',
    iso: '<svg viewBox="0 0 20 20"><path d="M2.5 11l7.5-4 7.5 4-7.5 4z"/><path d="M2.5 11v1.6l7.5 4 7.5-4V11"/></svg>',
    edge: '<svg viewBox="0 0 20 20"><rect x="2.5" y="8.5" width="15" height="3" rx=".6"/><path d="M14 8.5V6h3v2.5"/></svg>',
    ruler: '<svg viewBox="0 0 20 20"><path d="M2.5 13.5l11-11 4 4-11 11z"/><path d="M6 10l1.5 1.5M8.5 7.5L10 9M11 5l1.5 1.5"/></svg>',
    cam: '<svg viewBox="0 0 20 20"><path d="M3 6.5h3l1.5-2h5L14 6.5h3v9H3z"/><circle cx="10" cy="11" r="3"/></svg>',
    parts: '<svg viewBox="0 0 20 20"><rect x="5" y="5" width="10" height="10" rx="1"/><path d="M7 2.5V5M10 2.5V5M13 2.5V5M7 15v2.5M10 15v2.5M13 15v2.5"/></svg>',
    explode: '<svg viewBox="0 0 20 20"><path d="M3 4.5h14M3 10h14M3 15.5h14"/><path d="M10 6.5v1.5M10 12v1.5"/></svg>',
  };
  function dockButton(label, icon, onclick, attrs = {}) {
    const b = el('button', { type: 'button', title: label, ...attrs, onclick });
    b.innerHTML = `${ICON[icon] || ''}<span>${label}</span>`;
    return b;
  }
  viewsDock.append(
    dockButton('Top', 'top', () => preset('top'), { 'data-preset': 'top', 'aria-keyshortcuts': 'T' }),
    dockButton('Bottom', 'bottom', () => preset('bottom'), { 'data-preset': 'bottom', 'aria-keyshortcuts': 'B' }),
    el('span', { class: 'sep' }),
    dockButton('Iso front', 'iso', () => preset('iso-front'), { 'data-preset': 'iso-front', 'aria-keyshortcuts': 'F' }),
    dockButton('Iso rear', 'iso', () => preset('iso-rear'), { 'data-preset': 'iso-rear', 'aria-keyshortcuts': 'R' }),
    el('span', { class: 'sep' }),
    dockButton('SFP+ edge', 'edge', () => preset('sfp'), { 'data-preset': 'sfp', 'aria-keyshortcuts': 'S' }),
    dockButton('USB-C edge', 'edge', () => preset('usb'), { 'data-preset': 'usb', 'aria-keyshortcuts': 'U' }),
  );
  const panelBtn = dockButton('Layers', 'parts', () => { document.body.classList.toggle('panel-open'); panelBtn.setAttribute('aria-pressed', String(document.body.classList.contains('panel-open'))); }, { class: 'only-mobile', 'aria-pressed': 'false' });
  toolsDock.append(
    panelBtn,
    dockButton('Explode', 'explode', () => toggleExplode(), { 'data-tool': 'explode', 'aria-pressed': 'false' }),
    dockButton('Measure', 'ruler', () => setMeasuring(!measuring), { 'data-tool': 'measure', 'aria-pressed': 'false' }),
    dockButton('PNG', 'cam', () => screenshot(), { 'data-tool': 'png', title: 'Save a PNG of this view (P)' }),
  );
  function toggleExplode() {
    explodeTarget = explodeTarget > 0.5 ? 0 : 1;
    const s = panel.querySelector('input[data-role=explode]');
    if (s) s.value = explodeTarget;
  }

  // ---------------------------------------------------------------- render loop
  function resize() {
    const r = root.getBoundingClientRect();
    if (!r.width || !r.height) return;
    renderer.setSize(r.width, r.height, false);
    camera.aspect = r.width / r.height;
    // phones: the part sheet covers the lower part of the canvas, so lift the scene into the visible part
    const insp = document.getElementById('inspector');
    const sheetH = innerWidth <= 760 && insp && !insp.hidden ? Math.min(insp.offsetHeight, r.height * 0.7) : 0;
    if (sheetH) camera.setViewOffset(r.width, r.height, 0, sheetH / 2, r.width, r.height);
    else camera.clearViewOffset();
    camera.updateProjectionMatrix();
    if (!userMoved && currentPreset && model && !tween) preset(currentPreset, true);
    for (const o of overlay.children) if (o.material?.isLineMaterial) o.material.resolution.set(r.width, r.height);
    dirty = true;
  }
  new ResizeObserver(resize).observe(root);
  addEventListener('resize', resize);
  controls.addEventListener('change', () => { dirty = true; });
  controls.addEventListener('start', () => { userMoved = true; });

  let raf = 0;
  function loop(now) {
    raf = requestAnimationFrame(loop);
    if (tween) {
      const k = Math.min(1, (now - tween.t0) / tween.dur);
      const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
      camera.position.lerpVectors(tween.p0, tween.p1, e);
      controls.target.lerpVectors(tween.q0, tween.q1, e);
      if (k >= 1) tween = null;
      dirty = true;
    }
    const dt = Math.min(100, now - (loop.last || now));
    loop.last = now;
    if (Math.abs(explode - explodeTarget) > 0.001) {
      explode += (explodeTarget - explode) * (reduceMotion ? 1 : 1 - Math.exp(-dt / 110));
      if (Math.abs(explode - explodeTarget) < 0.002) explode = explodeTarget;
      applyExplode();
      toolsDock.querySelector('[data-tool="explode"]')?.setAttribute('aria-pressed', String(explodeTarget > 0));
    }
    controls.update();
    if (!dirty) return;
    dirty = false;
    ground.visible = camera.position.y > ground.position.y + 1 && explode < 0.05;
    grid.visible = camera.position.y > grid.position.y;
    renderer.render(scene, camera);
    placeReadout();
  }
  function start() { if (!raf) { resize(); raf = requestAnimationFrame(loop); } }
  function stop() { cancelAnimationFrame(raf); raf = 0; }

  // ---------------------------------------------------------------- empty / in-progress states
  function renderState(m) {
    const lay = m.layout || {};
    empty.hidden = true; banner.hidden = true;
    if (!m.has_pcb || lay.state === 'empty') {
      empty.hidden = false;
      empty.innerHTML = '';
      empty.append(el('div', { class: 'empty-card', 'data-state': 'layout-in-progress' },
        el('div', { class: 'outline' }, el('span', { style: 'left:12px;top:10px' }, 'Edge.Cuts'), el('span', { style: 'right:12px;bottom:10px' }, 'opensfp_rev2.kicad_pcb')),
        el('h2', {}, 'Layout in progress'),
        el('p', {}, m.has_pcb ? 'The board file exists but has no footprints yet (it is being regenerated). The 3D board appears here as soon as parts land on it; this page reloads by itself.'
          : `There is no board file in ${m.source.mode === 'live' ? 'the PCB worktree' : 'this checkout'} yet. The 3D board appears here as soon as hardware/rev2/opensfp_rev2.kicad_pcb exists; this page reloads it by itself.`),
        el('p', {}, `The schematic (${m.sheets?.length || 0} sheets, ${app.data?.components?.length || 0} parts), the BOM and the checks are up to date.`),
        el('div', { class: 'insp-actions', style: 'margin-top:16px' },
          el('button', { class: 'btn primary', onclick: () => app.show('schematic') }, 'Open the schematic'),
          el('button', { class: 'btn', onclick: () => app.show('bom') }, 'Open the BOM'))));
      panel.hidden = viewsDock.hidden = toolsDock.hidden = true;
      return;
    }
    panel.hidden = !model;
    viewsDock.hidden = toolsDock.hidden = !model;
    if (lay.state !== 'routed') {
      const pct = Math.round((lay.placed_frac || 0) * 100);
      banner.hidden = false;
      banner.innerHTML = '';
      banner.append(el('b', {}, 'Layout in progress'),
        el('span', {}, `${lay.placed ?? 0} of ${lay.footprints ?? 0} parts placed`), el('span', { class: 'bar-meter' }, el('i', { style: `width:${pct}%` })),
        el('span', {}, lay.tracks ? `${lay.tracks} tracks, ${lay.unrouted ?? '?'} unrouted` : 'no tracks yet'));
    }
    if (!m.glb && !model) {
      veil.hidden = false;
      veil.querySelector('.veil-text').textContent = m.phase === 'complete' ? 'No 3D model was produced. See Checks for the build problem.' : 'Exporting the 3D model from KiCad…';
    }
  }

  // ---------------------------------------------------------------- public
  const api = {
    async update(m) {
      renderState(m);
      if (m.glb?.url && m.glb.url !== glbUrl) await load(m.glb.url);
      else if (model && app.data?.pcb) { /* data changed: rebuild labels */ buildPanel(); applyVisibility(); }
      renderState(m);
      dirty = true;
    },
    show() { visible = true; start(); },
    hide() { visible = false; stop(); hoverTag.hidden = true; },
    select(sel) { select(sel); },
    focusComp(ref) {
      const c = comps.get(ref);
      if (!c) return;
      if (!c.obj.visible) { if (c.side === 'F') vis.top = true; else vis.bottom = true; buildPanel(); applyVisibility(); }
      frameBox(new THREE.Box3().setFromObject(c.obj), 3.5);
    },
    focusNet() { if (selected?.type === 'net') preset(currentPreset || 'top'); },
    key(e) {
      const k = e.key.toLowerCase();
      const map = { t: 'top', b: 'bottom', f: 'iso-front', r: 'iso-rear', s: 'sfp', u: 'usb' };
      if (map[k] && model) { preset(map[k]); return true; }
      if (k === 'e') { toggleExplode(); return true; }
      if (k === 'c') { vis.top = vis.bottom = !(vis.top || vis.bottom); buildPanel(); applyVisibility(); return true; }
      if (k === 'm') { setMeasuring(!measuring); return true; }
      if (k === 'p') { screenshot(); return true; }
      if (e.key === 'Escape' && measuring) { setMeasuring(false); return true; }
      return false;
    },
    // used by the headless check
    stats() {
      resize();
      renderer.render(scene, camera);
      const gl = renderer.getContext();
      const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
      const px = new Uint8Array(4 * w * h);
      gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
      let covered = 0, n = 0;
      const distinct = new Set();
      for (let y = 0; y < h; y += 4) for (let x = 0; x < w; x += 4) {
        const i = 4 * (y * w + x);
        n++;
        if (px[i + 3] > 8) { covered++; distinct.add((px[i] >> 3) << 10 | (px[i + 1] >> 3) << 5 | (px[i + 2] >> 3)); }
      }
      return { ...state, nonBlank: covered / Math.max(1, n), distinctColors: distinct.size, drawCalls: renderer.info.render.calls, triangles: renderer.info.render.triangles };
    },
    setExplode(v) {
      explodeTarget = v; explode = v; applyExplode();
      const sl = panel.querySelector('input[data-role=explode]'); if (sl) sl.value = v;
      toolsDock.querySelector('[data-tool="explode"]')?.setAttribute('aria-pressed', String(v > 0));
    },
    preset,
    _debug: () => ({ layers, comps, model, board, camera, controls }),
  };
  return api;
}
