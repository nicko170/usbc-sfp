// Schematic sheets (kicad-cli sch export svg), recoloured at build time, with pan/zoom, refdes/net hit-testing
// and cross-probing to the board.
import { el, svgEl, sheetLabel } from './ui.js';
import { panZoom } from './panzoom.js';

export function create(root, app) {
  const list = el('ol', { class: 'sheet-list' });
  const host = el('div', { class: 'canvas2d sheet-host' });
  const note = el('div', { class: 'sch-note' }, 'Click a reference to find it on the board, or a net label to trace it');
  const tag = el('div', { class: 'hover-tag', hidden: true });
  root.append(el('div', { class: 'pane' }, el('nav', { class: 'rail', 'aria-label': 'Sheets' }, el('h3', {}, 'Sheets'), list), host), );
  host.append(note, tag);

  const cache = new Map(); // svg url -> text
  let sheets = [];
  let current = null;      // sheet path
  let svg = null, hits = null, hl = null, hoverRect = null;
  const pz = panZoom(host, () => svg, { onClick: click });

  function partsOn(path) {
    return (app.data?.components || []).filter((c) => c.sheet === path && !c.ref.startsWith('#')).length;
  }

  function renderList() {
    list.innerHTML = '';
    sheets.forEach((s, i) => {
      list.append(el('li', {}, el('button', {
        'aria-current': String(s.path === current), onclick: () => openSheet(s.path),
      }, el('span', { class: 'num' }, String(i + 1)), el('span', {}, s.path === '/' ? 'Top level' : sheetLabel(s.path)),
      el('span', { class: 'parts' }, String(partsOn(s.path) || '')))));
    });
  }

  async function load(url) {
    if (!cache.has(url)) {
      const r = await fetch(url);
      if (!r.ok) throw new Error(`sheet ${url}: HTTP ${r.status}`);
      cache.set(url, await r.text());
    }
    return cache.get(url);
  }

  async function openSheet(path, { keepView = false } = {}) {
    const s = sheets.find((x) => x.path === path) || sheets[0];
    if (!s) return;
    const prevVB = keepView && current === s.path && svg ? { ...pz.viewBox } : null;
    current = s.path;
    renderList();
    const text = await load(s.svg);
    if (current !== s.path) return;
    svg?.remove();
    host.insertAdjacentHTML('afterbegin', text);
    svg = host.querySelector(':scope > svg');
    svg.removeAttribute('width'); svg.removeAttribute('height');
    svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    svg.setAttribute('data-sheet', s.path);
    hl = svgEl('g', { class: 'hl', 'pointer-events': 'none' });
    hoverRect = svgEl('rect', { fill: 'rgba(226,182,85,.18)', stroke: '#E2B655', 'stroke-width': 0.25, rx: 0.4, visibility: 'hidden' });
    svg.append(hl, hoverRect);
    hits = null;
    const [x, y, w, h] = s.content || s.viewBox || [0, 0, 420, 297];
    pz.setContent({ x, y, w, h });
    if (prevVB) pz.fit(prevVB, 0); else fitContent();
    if (app.selection) markSelection(app.selection, false);
  }

  function fitContent() {
    // generated sheets are tall single columns: fit the width and start at the top rather than shrinking to a sliver
    const s = sheets.find((x) => x.path === current);
    if (!s) return;
    const [x, y, w, h] = s.content || s.viewBox;
    const r = host.getBoundingClientRect();
    const aspect = r.width && r.height ? r.height / r.width : 0.62;
    const fitW = Math.max(w * 1.05, 180);
    if (h / fitW > aspect * 1.6) pz.fit({ x: x + w / 2 - fitW / 2, y, w: fitW, h: fitW * aspect }, 0.03);
    else pz.fit({ x, y, w, h }, 0.02);
  }

  function buildHits() {
    if (hits || !svg) return hits;
    hits = [];
    const refs = app.comps, nets = new Map();
    for (const name of Object.keys(app.data?.nets || {})) {
      const short = name.split('/').pop();
      if (!nets.has(short)) nets.set(short, []);
      nets.get(short).push(name);
    }
    for (const t of svg.querySelectorAll('text')) {
      const s = t.textContent.trim();
      let kind = null, id = null;
      if (refs.has(s)) { kind = 'comp'; id = s; }
      else if (/^[A-Z]+\d+[A-Z]$/.test(s) && refs.has(s.slice(0, -1))) { kind = 'comp'; id = s.slice(0, -1); } // unit of a multi-unit part
      else if (nets.has(s)) {
        kind = 'net';
        const sheetNets = nets.get(s);
        id = sheetNets.find((n) => n.startsWith(current)) || sheetNets.find((n) => !n.startsWith('/')) || sheetNets[0];
      }
      if (!kind) {
        const sh = sheets.find((x) => x.path !== current && x.name === s);
        if (sh) { kind = 'sheet'; id = sh.path; }
      }
      if (!kind) continue;
      const b = t.getBBox();
      hits.push({ kind, id, x: b.x, y: b.y, w: b.width, h: b.height, label: s });
    }
    return hits;
  }

  function hitAt(x, y) {
    const pad = 0.6;
    let best = null;
    for (const h of buildHits() || []) {
      if (x >= h.x - pad && x <= h.x + h.w + pad && y >= h.y - pad && y <= h.y + h.h + pad) {
        if (!best || h.w * h.h < best.w * best.h) best = h;
      }
    }
    return best;
  }

  function click({ x, y }) {
    const h = hitAt(x, y);
    if (!h) return;
    if (h.kind === 'sheet') { openSheet(h.id); return; }
    if (h.kind === 'comp') {
      const view = app.bestViewFor(h.id);
      if (view === 'schematic') app.select({ type: 'comp', ref: h.id });
      else app.focusOn(view, { type: 'comp', ref: h.id });
    } else app.select({ type: 'net', name: h.id });
  }

  host.addEventListener('pointermove', (e) => {
    if (!svg || e.buttons) return;
    const p = pz.toWorld(e.clientX, e.clientY);
    const h = hitAt(p.x, p.y);
    if (h) {
      hoverRect.setAttribute('x', h.x - 0.5); hoverRect.setAttribute('y', h.y - 0.4);
      hoverRect.setAttribute('width', h.w + 1); hoverRect.setAttribute('height', h.h + 0.8);
      hoverRect.setAttribute('visibility', 'visible');
      host.style.cursor = 'pointer';
      const r = host.getBoundingClientRect();
      tag.hidden = false;
      tag.style.left = (e.clientX - r.left) + 'px'; tag.style.top = (e.clientY - r.top) + 'px';
      if (h.kind === 'sheet') tag.innerHTML = `<span class="ref">${h.label}</span>open this sheet`;
      else if (h.kind === 'comp') {
        const c = app.comps.get(h.id);
        const placed = app.fps.get(h.id)?.inside;
        tag.innerHTML = `<span class="ref">${h.id}</span>${c?.value || ''}${placed ? ' · click to see on the board' : ''}`;
      } else tag.innerHTML = `<span class="ref">${h.label}</span>net · ${app.data.nets[h.id]?.nodes.length || 0} pins`;
    } else {
      hoverRect.setAttribute('visibility', 'hidden');
      host.style.cursor = '';
      tag.hidden = true;
    }
  });
  host.addEventListener('pointerleave', () => { tag.hidden = true; hoverRect?.setAttribute('visibility', 'hidden'); });

  function markSelection(sel, zoom) {
    if (!hl) return;
    hl.innerHTML = '';
    if (!sel) return;
    const targets = (buildHits() || []).filter((h) => (sel.type === 'comp' ? h.kind === 'comp' && h.id === sel.ref : h.kind === 'net' && h.id === sel.name));
    for (const h of targets) {
      hl.append(svgEl('rect', { x: h.x - 1, y: h.y - 0.8, width: h.w + 2, height: h.h + 1.6, rx: 0.6, fill: 'rgba(226,182,85,.25)', stroke: '#E2B655', 'stroke-width': 0.35 }));
      if (zoom) hl.append(svgEl('circle', { class: 'flash', cx: h.x + h.w / 2, cy: h.y + h.h / 2, r: 9, fill: 'none', stroke: '#E2B655', 'stroke-width': 0.6 }));
    }
    if (zoom && targets.length) {
      const h = targets[0];
      pz.focus(h.x + h.w / 2, h.y + h.h / 2, Math.max(60, (pz.viewBox.w > 140 ? 110 : pz.viewBox.w)));
    }
  }

  function sheetsWithRef(ref) {
    const re = new RegExp(`^${ref}[A-Z]?$`);
    return sheets.filter((s) => s.texts?.some((t) => re.test(t[3]))).map((s) => s.path);
  }
  function sheetFor(sel) {
    if (sel.type === 'comp') {
      const on = sheetsWithRef(sel.ref);
      if (on.includes(current)) return current;
      const home = app.comps.get(sel.ref)?.sheet;
      return on.includes(home) ? home : on[0] || home;
    }
    const name = sel.name;
    const parts = name.split('/');
    if (parts.length > 2) return '/' + parts[1] + '/';
    // global net: first sheet that has a label for it
    const short = parts.pop();
    return sheets.find((s) => s.texts?.some((t) => t[3] === short))?.path;
  }

  return {
    async update(m) {
      const prev = current;
      sheets = m.sheets || [];
      if (!sheets.length) {
        host.innerHTML = '';
        host.append(el('div', { class: 'empty-state' }, el('div', { class: 'empty-card' }, el('h2', {}, 'No schematic found'), el('p', {}, 'The build did not find hardware/rev2/opensfp_rev2.kicad_sch.'))));
        return;
      }
      cache.clear();
      if (!root.hidden || prev) await openSheet(prev && sheets.some((s) => s.path === prev) ? prev : sheets[0].path, { keepView: true });
      else renderList();
    },
    show() { if (!svg && sheets.length) openSheet(current || sheets[0].path); },
    openSheet,
    select(sel) { markSelection(sel, false); },
    async focusComp(ref) {
      const sh = sheetFor({ type: 'comp', ref });
      if (sh && sh !== current) await openSheet(sh);
      markSelection({ type: 'comp', ref }, true);
    },
    async focusNet(name) {
      const sh = sheetFor({ type: 'net', name });
      if (sh && sh !== current) await openSheet(sh);
      markSelection({ type: 'net', name }, true);
    },
    key(e) {
      const i = sheets.findIndex((s) => s.path === current);
      if (e.key === ']') { openSheet(sheets[(i + 1) % sheets.length].path); return true; }
      if (e.key === '[') { openSheet(sheets[(i - 1 + sheets.length) % sheets.length].path); return true; }
      if (e.key === '0') { fitContent(); return true; }
      if (e.key === ')') { const [x, y, w, h] = sheets[i].viewBox; pz.fit({ x, y, w, h }, 0.01); return true; }
      if (e.key === '+' || e.key === '=') { pz.zoom(1.4); return true; }
      if (e.key === '-') { pz.zoom(1 / 1.4); return true; }
      return false;
    },
  };
}
