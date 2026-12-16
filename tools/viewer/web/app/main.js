// App shell: build polling, view switching, selection, search palette, keyboard.
import { el, esc, fmtAgo, toast, sheetLabel } from './ui.js';
import { createInspector } from './inspector.js';

const VIEWS = ['board', 'layers', 'schematic', 'bom', 'checks', 'renders'];
const loaders = {
  board: () => import('./board3d.js'),
  layers: () => import('./layers2d.js'),
  schematic: () => import('./schematic.js'),
  bom: () => import('./bom.js'),
  checks: () => import('./checks.js'),
  renders: () => import('./renders.js'),
};

export const app = {
  manifest: null,
  data: null,
  comps: new Map(),     // ref -> schematic component
  fps: new Map(),       // ref -> pcb footprint
  views: {},            // name -> instance (lazy)
  current: null,
  selection: null,      // {type:'comp', ref} | {type:'net', name}
  server: null,
  errors: [],
};
window.__viewer = app; // for the headless check

const $ = (s) => document.querySelector(s);
const inspector = createInspector($('#inspector'), app);

// ------------------------------------------------------------------ data
let pollTimer = null;
async function fetchJSON(url) {
  const r = await fetch(url, { cache: 'no-store' });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

async function poll() {
  try {
    const m = await fetchJSON('build.json?t=' + Date.now());
    const changed = !app.manifest || m.build_id !== app.manifest.build_id || m.phase !== app.manifest.phase ||
      m.data !== app.manifest.data;
    if (changed) await applyManifest(m);
  } catch (e) {
    if (!app.manifest) showFatal(e);
  }
  try { app.server = await fetchJSON('_server.json?t=' + Date.now()); } catch { app.server = null; }
  if (app.server?.static) app.server = null;
  renderChip();
  clearTimeout(pollTimer);
  pollTimer = setTimeout(poll, app.server?.building ? 2000 : 4000);
}

async function applyManifest(m) {
  const prev = app.manifest;
  let data = app.data;
  if (!prev || prev.data !== m.data) data = await fetchJSON(m.data);
  app.manifest = m;
  app.data = data;
  app.comps = new Map(data.components.map((c) => [c.ref, c]));
  app.fps = new Map((data.pcb?.footprints || []).map((f) => [f.ref, f]));
  updateTabCounts();
  for (const [name, v] of Object.entries(app.views)) {
    try { await v.update?.(m, data, prev); } catch (e) { reportError(`${name} update`, e); }
  }
  if (app.selection) inspector.render(app.selection);
  if (prev && prev.build_id !== m.build_id) toast(`New build loaded: ${m.git?.short || ''} ${m.phase === 'complete' ? '' : '(' + m.phase + ')'}`);
  document.body.dataset.phase = m.phase;
  document.body.dataset.layout = m.layout?.state || 'none';
}

function showFatal(e) {
  const v = $('#view-board');
  v.innerHTML = '';
  v.append(el('div', { class: 'empty-state' }, el('div', { class: 'empty-card' },
    el('h2', {}, 'No build yet'),
    el('p', {}, 'Run tools/viewer/build.py to generate the viewer assets, then reload. ' + esc(String(e.message || e))))));
}

export function reportError(where, e) {
  console.warn(where, e);
  app.errors.push(`${where}: ${e?.message || e}`);
}

function renderChip() {
  const chip = $('#build-chip');
  const m = app.manifest;
  if (!m) return;
  const s = app.server;
  chip.classList.toggle('building', !!s?.building || m.phase !== 'complete');
  chip.classList.toggle('ok', !s?.building && m.phase === 'complete' && !(m.problems || []).length);
  chip.classList.toggle('stale', !!(m.problems || []).length && !s?.building);
  const what = s?.building ? 'Rebuilding' : m.phase !== 'complete' ? `Building ${m.phase}` : 'Built';
  chip.querySelector('.chip-text').innerHTML =
    `${m.source?.mode === 'live' ? 'live' : esc(m.git?.branch || 'main')} <span class="mono">${esc(m.git?.short || '?')}</span>` +
    `${m.git?.dirty_files ? ` +${m.git.dirty_files}` : ''} · ${what} ${fmtAgo(m.built_at)}`;
  chip.title = `Source ${m.source?.path}\nCommit ${m.git?.commit} (${m.git?.branch})\n${m.git?.subject || ''}\nBuild ${m.build_id}`;
}
setInterval(renderChip, 15000);

function updateTabCounts() {
  const d = app.data, m = app.manifest;
  const set = (view, html) => {
    const b = document.querySelector(`.tabs [data-view="${view}"]`);
    let c = b.querySelector('.count');
    if (!c) { c = el('span', { class: 'count' }); b.insertBefore(c, b.querySelector('kbd')); }
    c.innerHTML = html;
  };
  set('schematic', String(m.sheets?.length || 0));
  set('bom', String(d.bom?.unique || 0));
  const viol = (d.erc?.total || 0) + (d.pcb?.drc?.total || 0);
  set('checks', viol ? `<span class="badge-bad">${viol}</span>` : '0');
  set('renders', String(m.renders?.length || 0));
  set('layers', String(m.layers?.length || 0));
}

// ------------------------------------------------------------------ views
export async function show(name, { push = true } = {}) {
  if (!VIEWS.includes(name)) name = 'board';
  for (const b of document.querySelectorAll('.tabs [role="tab"]')) b.setAttribute('aria-selected', String(b.dataset.view === name));
  for (const s of document.querySelectorAll('.view')) s.hidden = s.dataset.view !== name;
  const prev = app.current;
  app.current = name;
  document.body.classList.remove('panel-open', 'layers-open');
  if (prev && app.views[prev]) app.views[prev].hide?.();
  const v = await getView(name);
  v?.show?.();
  if (push) syncHash();
  return v;
}

const pending = {};
export async function getView(name) {
  if (app.views[name]) return app.views[name];
  if (!pending[name]) {
    pending[name] = (async () => {
      const mod = await loaders[name]();
      const v = mod.create(document.getElementById('view-' + name), app);
      app.views[name] = v;
      if (app.manifest) await v.update?.(app.manifest, app.data, null);
      if (app.selection) v.select?.(app.selection);
      return v;
    })().catch((e) => { reportError(`load ${name}`, e); return null; });
  }
  return pending[name];
}

function syncHash() {
  const sel = app.selection ? (app.selection.type === 'comp' ? `/${app.selection.ref}` : `/net:${app.selection.name}`) : '';
  const h = `#${app.current}${sel}`;
  if (location.hash !== h) history.replaceState(null, '', h);
}

// ------------------------------------------------------------------ selection
export function select(sel, opts = {}) {
  app.selection = sel;
  inspector.render(sel);
  for (const v of Object.values(app.views)) v.select?.(sel, opts);
  syncHash();
}
export async function focusOn(view, sel) {
  select(sel);
  const v = await show(view);
  if (sel.type === 'comp') v?.focusComp?.(sel.ref);
  else v?.focusNet?.(sel.name);
}
app.select = select;
app.show = show;
app.focusOn = focusOn;
app.getView = getView;

// ------------------------------------------------------------------ search palette
const palette = $('#palette'), pin = $('#palette-input'), pres = $('#palette-results');
let results = [], cursor = 0;
function openPalette() {
  palette.hidden = false;
  pin.value = '';
  runSearch('');
  pin.focus();
}
function closePalette() { palette.hidden = true; }
function score(hay, q) {
  if (!hay) return 0;
  const h = hay.toLowerCase();
  if (h === q) return 100;
  if (h.startsWith(q)) return 80 - Math.min(20, h.length - q.length);
  const i = h.indexOf(q);
  if (i >= 0) return 50 - Math.min(30, i);
  return 0;
}
function runSearch(q) {
  q = q.trim().toLowerCase();
  const out = [];
  if (app.data) {
    for (const c of app.data.components) {
      if (c.ref.startsWith('#')) continue;
      const s = q ? Math.max(score(c.ref, q) * 1.2, score(c.value, q), score(c.mpn, q) * 0.9, score(c.lcsc, q) * 0.9, score(c.description, q) * 0.5) : 1;
      if (s > 0) out.push({ s, kind: 'Part', title: `<b>${esc(c.ref)}</b>${esc(c.value)}`, sub: esc(sheetLabel(c.sheet)), act: () => focusOn(bestViewFor(c.ref), { type: 'comp', ref: c.ref }) });
    }
    for (const [name, n] of Object.entries(app.data.nets || {})) {
      const short = name.split('/').pop();
      const s = q ? Math.max(score(short, q) * 1.1, score(name, q)) : 0;
      if (s > 0) out.push({ s, kind: 'Net', title: `<b>${esc(short)}</b><span class="dim">${esc(name)}</span>`, sub: `${n.nodes.length} pins`, act: () => focusOn(app.manifest.layers?.length ? 'layers' : 'schematic', { type: 'net', name }) });
    }
    for (const sh of app.manifest.sheets || []) {
      const s = q ? Math.max(score(sh.name, q), score(sh.title, q)) * 1.3 : 2;
      if (s > 0) out.push({ s, kind: 'Sheet', title: `<b>${esc(sh.name)}</b>${esc(sh.title)}`, sub: '', act: async () => { const v = await show('schematic'); v?.openSheet(sh.path); } });
    }
  }
  out.sort((a, b) => b.s - a.s);
  results = out.slice(0, 60);
  cursor = 0;
  pres.innerHTML = '';
  results.forEach((r, i) => {
    const li = el('li', { role: 'option', 'aria-selected': String(i === 0) });
    li.innerHTML = `<span class="k">${r.kind}</span><span class="t">${r.title}</span><span class="s">${r.sub}</span>`;
    li.addEventListener('click', () => { closePalette(); r.act(); });
    pres.append(li);
  });
}
function moveCursor(d) {
  if (!results.length) return;
  cursor = (cursor + d + results.length) % results.length;
  [...pres.children].forEach((li, i) => li.setAttribute('aria-selected', String(i === cursor)));
  pres.children[cursor].scrollIntoView({ block: 'nearest' });
}
export function bestViewFor(ref) {
  const f = app.fps.get(ref);
  if (f && app.manifest.glb && f.inside) return 'board';
  if (f && app.manifest.layers?.length) return 'layers';
  return 'schematic';
}
app.bestViewFor = bestViewFor;
pin.addEventListener('input', () => runSearch(pin.value));
pin.addEventListener('keydown', (e) => {
  if (e.key === 'ArrowDown') { moveCursor(1); e.preventDefault(); }
  else if (e.key === 'ArrowUp') { moveCursor(-1); e.preventDefault(); }
  else if (e.key === 'Enter') { const r = results[cursor]; closePalette(); r?.act(); e.preventDefault(); }
  else if (e.key === 'Escape') { closePalette(); e.preventDefault(); }
});
palette.addEventListener('mousedown', (e) => { if (e.target === palette) closePalette(); });
$('#search-trigger').addEventListener('click', openPalette);

// ------------------------------------------------------------------ keyboard
const help = $('#help');
help.addEventListener('mousedown', () => { help.hidden = true; });
document.addEventListener('keydown', (e) => {
  const t = e.target;
  const typing = t instanceof HTMLInputElement && t.type !== 'range' && t.type !== 'checkbox' || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement;
  if ((e.key === 'k' && (e.ctrlKey || e.metaKey))) { openPalette(); e.preventDefault(); return; }
  if (typing) { if (e.key === 'Escape') t.blur(); return; }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === 'Escape') {
    if (!help.hidden) { help.hidden = true; return; }
    if (document.querySelector('.lightbox')) return;
    select(null);
    return;
  }
  if (e.key === '/') { openPalette(); e.preventDefault(); return; }
  if (e.key === '?') { help.hidden = !help.hidden; return; }
  const n = Number(e.key);
  if (n >= 1 && n <= 6 && String(n) === e.key) { show(VIEWS[n - 1]); return; }
  const v = app.views[app.current];
  if (v?.key?.(e)) e.preventDefault();
});

for (const b of document.querySelectorAll('.tabs [role="tab"]')) b.addEventListener('click', () => show(b.dataset.view));
$('#build-chip').addEventListener('click', () => show('checks'));

// ------------------------------------------------------------------ boot
(async function boot() {
  await poll();
  const [view, selPart] = (location.hash.slice(1) || 'board').split('/');
  await show(VIEWS.includes(view) ? view : 'board', { push: false });
  if (selPart && app.data) {
    const sel = selPart.startsWith('net:') ? { type: 'net', name: decodeURIComponent(selPart.slice(4)) } : { type: 'comp', ref: selPart };
    focusOn(app.current, sel);
  }
  document.body.dataset.ready = '1';
})();
