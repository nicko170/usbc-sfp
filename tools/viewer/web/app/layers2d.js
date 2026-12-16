// 2D layer stack: per-layer SVGs from kicad-cli pcb export svg, tinted with currentColor at build time,
// composed in board coordinates, with opacity, active layer, flip, net and part highlight from pcbnew geometry.
import { el, svgEl, esc } from './ui.js';
import { panZoom } from './panzoom.js';

const PRESETS = {
  'Front': ['F.Cu', 'F.Silkscreen', 'F.Mask', 'Edge.Cuts'],
  'Back': ['B.Cu', 'B.Silkscreen', 'B.Mask', 'Edge.Cuts'],
  'All copper': ['F.Cu', 'In1.Cu', 'In2.Cu', 'In3.Cu', 'In4.Cu', 'B.Cu', 'Edge.Cuts'],
  'Inner planes': ['In1.Cu', 'In2.Cu', 'In3.Cu', 'In4.Cu', 'Edge.Cuts'],
  'Assembly': ['F.Fab', 'F.Courtyard', 'F.Silkscreen', 'Edge.Cuts'],
};
const DEFAULT_OPACITY = { 'F.Mask': 0.35, 'B.Mask': 0.35, 'F.Paste': 0.6, 'B.Paste': 0.6 };

export function create(root, app) {
  const rail = el('nav', { class: 'rail', 'aria-label': 'Layers' });
  const host = el('div', { class: 'canvas2d' });
  const tag = el('div', { class: 'hover-tag', hidden: true });
  const svg = svgEl('svg', { class: 'layers-svg', preserveAspectRatio: 'xMidYMid meet' });
  const content = svgEl('g');
  const stack = svgEl('g', { class: 'stack' });
  const hl = svgEl('g', { class: 'net-hl', 'pointer-events': 'none' });
  content.append(stack, hl);
  svg.append(content);
  host.append(svg, tag, el('div', { class: 'dock zoom-ctl' },
    el('button', { onclick: () => pz.zoom(1.5), title: 'Zoom in (+)' }, '+'), el('button', { onclick: () => pz.zoom(1 / 1.5), title: 'Zoom out (−)' }, '−'),
    el('button', { class: 'only-mobile', onclick: () => document.body.classList.toggle('layers-open') }, 'Layers'),
    el('button', { onclick: () => fit(), title: 'Fit (0)' }, 'Fit'), el('button', { 'data-flip': '', onclick: () => setFlip(!flipped), 'aria-pressed': 'false', title: 'View from the bottom' }, 'Flip')));
  root.append(el('div', { class: 'pane' }, rail, host));
  const empty = el('div', { class: 'empty-state', hidden: true });
  root.append(empty);

  const pz = panZoom(host, svg, { onClick: click });
  const svgCache = new Map();
  let layers = [];            // manifest layers
  const st = new Map();       // id -> {on, opacity, color, g}
  let active = null, flipped = false, boardBox = null, loadedKey = null;

  function fit() { if (boardBox) pz.fit(boardBox, 0.05); }
  function setFlip(f) {
    flipped = f;
    host.querySelector('[data-flip]').setAttribute('aria-pressed', String(f));
    applyFlip();
  }
  function applyFlip() {
    if (!boardBox) return;
    const cx = boardBox.x + boardBox.w / 2;
    content.setAttribute('transform', flipped ? `translate(${2 * cx} 0) scale(-1 1)` : '');
  }

  async function fetchSvg(url) {
    if (!svgCache.has(url)) svgCache.set(url, fetch(url).then((r) => r.text()));
    return svgCache.get(url);
  }

  async function build(m) {
    const pcb = app.data?.pcb;
    layers = m.layers || [];
    const key = layers.map((l) => l.svg).join('|');
    if (!pcb || !layers.length || !pcb.footprints?.length) {
      empty.hidden = false;
      empty.innerHTML = '';
      empty.append(el('div', { class: 'empty-card' }, el('div', { class: 'outline' }), el('h2', {}, 'Layout in progress'),
        el('p', {}, m.has_pcb ? 'The board file exists but no layers were exported yet. This view fills in when the build reaches the PCB phase.' : 'There is no board file yet. Copper, silkscreen and mask layers appear here once layout starts.')));
      root.querySelector('.pane').hidden = true;
      return;
    }
    empty.hidden = true;
    root.querySelector('.pane').hidden = false;
    const [ox, oy] = pcb.board.plot_origin;
    const [pw, ph] = pcb.board.plot_size;
    boardBox = pcb.board.has_outline ? { x: pcb.board.outline[0], y: pcb.board.outline[1], w: pcb.board.outline[2], h: pcb.board.outline[3] } : { x: ox, y: oy, w: pw, h: ph };
    pz.setContent(boardBox);
    if (key === loadedKey) { drawHL(); return; }
    const firstLoad = loadedKey === null;
    loadedKey = key;
    const texts = await Promise.all(layers.map((l) => fetchSvg(l.svg)));
    stack.innerHTML = '';
    const parser = new DOMParser();
    layers.forEach((l, i) => {
      const prev = st.get(l.id);
      const g = svgEl('g', { 'data-layer': l.id, transform: `translate(${ox} ${oy})` });
      const doc = parser.parseFromString(texts[i], 'image/svg+xml');
      for (const ch of [...doc.documentElement.childNodes]) if (ch.nodeType === 1 && ch.tagName !== 'title' && ch.tagName !== 'desc') g.append(document.importNode(ch, true));
      st.set(l.id, { on: prev?.on ?? l.visible, opacity: prev?.opacity ?? DEFAULT_OPACITY[l.id] ?? 0.85, color: prev?.color ?? l.color, g, name: l.name });
    });
    order();
    renderRail();
    applyFlip();
    if (firstLoad) fit();
    drawHL();
  }

  function order() {
    // draw bottom of the list first; the active layer last (on top)
    const ids = layers.map((l) => l.id);
    const drawOrder = [...ids].reverse().filter((id) => id !== active);
    if (active) drawOrder.push(active);
    for (const id of drawOrder) {
      const s = st.get(id);
      stack.append(s.g);
      s.g.style.color = s.color;
      s.g.style.opacity = s.on ? (id === active ? Math.max(s.opacity, 0.95) : s.opacity) : 0;
      s.g.style.display = s.on ? '' : 'none';
    }
  }

  function renderRail() {
    rail.innerHTML = '';
    rail.append(el('h3', {}, 'Presets'), el('div', { class: 'presets' }, Object.entries(PRESETS).map(([name, ids]) =>
      el('button', { onclick: () => { for (const [id, s] of st) s.on = ids.includes(id); active = ids[0]; if (name === 'Back') setFlip(true); else if (flipped) setFlip(false); order(); renderRail(); } }, name))));
    rail.append(el('h3', {}, 'Layers'));
    const cuMap = Object.fromEntries((app.data.pcb.board.copper_canonical || []).map((c, i) => [c, app.data.pcb.board.copper_layers[i]]));
    for (const l of layers) {
      const s = st.get(l.id);
      const row = el('div', { class: 'layer-row', 'data-layer': l.id },
        el('input', { type: 'checkbox', checked: s.on || undefined, 'aria-label': `Show ${l.id}`, onchange: (e) => { s.on = e.target.checked; order(); } }),
        el('input', { type: 'color', class: 'sw', value: s.color, 'aria-label': `${l.id} colour`, oninput: (e) => { s.color = e.target.value; order(); } }),
        el('button', { class: 'nm', style: `background:none;border:0;padding:0;text-align:left;color:${active === l.id ? 'var(--enig)' : 'inherit'};font-weight:${active === l.id ? 600 : 400}`, title: 'Bring to the top of the stack',
          onclick: () => { active = active === l.id ? null : l.id; s.on = true; order(); renderRail(); } },
          l.id, cuMap[l.id] && cuMap[l.id] !== l.id ? el('small', {}, cuMap[l.id]) : null),
        el('input', { type: 'range', min: 0.05, max: 1, step: 0.05, value: s.opacity, 'aria-label': `${l.id} opacity`, oninput: (e) => { s.opacity = Number(e.target.value); order(); } }));
      rail.append(row);
    }
    rail.append(el('p', { class: 'dim', style: 'font-size:12px;margin:14px 6px 0' }, 'Click a layer name to bring it to the top. Click copper to highlight its net, a part to inspect it. Shift-click prefers parts.'));
  }

  // ------------------------------------------------------------------ highlight
  function drawHL() {
    hl.innerHTML = '';
    svg.classList.remove('net-on');
    const sel = app.selection;
    const pcb = app.data?.pcb;
    if (!sel || !pcb) return;
    if (sel.type === 'net') {
      const g = pcb.nets?.[sel.name];
      if (!g) return;
      svg.classList.add('net-on');
      const C = '#FFD27A';
      for (const [, pts] of g.z) hl.append(svgEl('polygon', { points: pts.map((p) => p.join(',')).join(' '), fill: C, 'fill-opacity': 0.14, stroke: C, 'stroke-opacity': 0.5, 'stroke-width': 0.08 }));
      for (const [, x1, y1, x2, y2, w] of g.t) hl.append(svgEl('line', { x1, y1, x2, y2, stroke: C, 'stroke-width': Math.max(w, 0.08), 'stroke-linecap': 'round' }));
      for (const [, x1, y1, xm, ym, x2, y2, w] of g.a) hl.append(svgEl('path', { d: arcPath(x1, y1, xm, ym, x2, y2), fill: 'none', stroke: C, 'stroke-width': w, 'stroke-linecap': 'round' }));
      for (const [x, y, d] of g.v) hl.append(svgEl('circle', { cx: x, cy: y, r: d / 2, fill: C }));
      for (const [, , x, y, w, h, rot, shape] of g.p) {
        if (shape === 'c') hl.append(svgEl('circle', { cx: x, cy: y, r: w / 2, fill: C }));
        else hl.append(svgEl('rect', { x: x - w / 2, y: y - h / 2, width: w, height: h, rx: shape === 'o' ? Math.min(w, h) / 2 : Math.min(w, h) * 0.15, fill: C, transform: `rotate(${-rot} ${x} ${y})` }));
      }
    } else if (sel.type === 'comp') {
      const f = app.fps.get(sel.ref);
      if (!f) return;
      const [x, y, w, h] = f.bbox;
      const k = Math.max(boardBox.w, boardBox.h) / 400;
      hl.append(svgEl('rect', { x: x - k, y: y - k, width: w + 2 * k, height: h + 2 * k, fill: 'rgba(226,182,85,.18)', stroke: '#E2B655', 'stroke-width': k * 0.8, rx: k }));
      const t = svgEl('text', { x: x + w / 2, y: y - 2.2 * k, 'text-anchor': 'middle', fill: '#E2B655', 'font-size': Math.max(1.1, k * 4.5), 'font-family': 'Martian Mono, monospace', 'font-weight': 600 });
      if (flipped) t.setAttribute('transform', `translate(${2 * (x + w / 2)} 0) scale(-1 1)`);
      t.textContent = sel.ref;
      hl.append(t);
    }
  }
  function arcPath(x1, y1, xm, ym, x2, y2) {
    // circle through three points
    const d = 2 * (x1 * (ym - y2) + xm * (y2 - y1) + x2 * (y1 - ym));
    if (Math.abs(d) < 1e-9) return `M${x1} ${y1}L${x2} ${y2}`;
    const ux = ((x1 * x1 + y1 * y1) * (ym - y2) + (xm * xm + ym * ym) * (y2 - y1) + (x2 * x2 + y2 * y2) * (y1 - ym)) / d;
    const uy = ((x1 * x1 + y1 * y1) * (x2 - xm) + (xm * xm + ym * ym) * (x1 - x2) + (x2 * x2 + y2 * y2) * (xm - x1)) / d;
    const r = Math.hypot(x1 - ux, y1 - uy);
    const cross = (xm - x1) * (y2 - y1) - (ym - y1) * (x2 - x1);
    const large = 0;
    return `M${x1} ${y1}A${r} ${r} 0 ${large} ${cross < 0 ? 1 : 0} ${x2} ${y2}`;
  }

  // ------------------------------------------------------------------ hit testing
  function visibleCopper() {
    return new Set([...st].filter(([id, s]) => s.on && /\.Cu$/.test(id)).map(([id]) => {
      const i = app.data.pcb.board.copper_canonical.indexOf(id);
      return app.data.pcb.board.copper_layers[i] || id;
    }));
  }
  function what(x, y, preferComp) {
    const pcb = app.data?.pcb;
    if (!pcb) return null;
    if (flipped) x = 2 * (boardBox.x + boardBox.w / 2) - x;
    const cu = visibleCopper();
    let net = null, bd = Infinity;
    if (!preferComp) {
      for (const [name, n] of Object.entries(pcb.nets)) {
        for (const [l, x1, y1, x2, y2, w] of n.t) {
          if (!cu.has(l)) continue;
          const d = segDist(x, y, x1, y1, x2, y2) - w / 2;
          if (d < bd) { bd = d; net = name; }
        }
        for (const [vx, vy, dia] of n.v) { const d = Math.hypot(vx - x, vy - y) - dia / 2; if (d < bd) { bd = d; net = name; } }
        for (const [, , px, py, w, h, rot, , ls] of n.p) {
          if (!ls.some((l) => cu.has(l))) continue;
          const a = rot * Math.PI / 180, dx = x - px, dy = y - py;
          const u = dx * Math.cos(a) - dy * Math.sin(a), v = dx * Math.sin(a) + dy * Math.cos(a);
          const d = Math.max(Math.abs(u) - w / 2, Math.abs(v) - h / 2);
          if (d < bd) { bd = d; net = name; }
        }
      }
      const tol = 2 / pz.pxPerUnit();
      if (bd <= tol) return { type: 'net', name: net };
    }
    let comp = null, area = Infinity;
    for (const f of pcb.footprints) {
      const [bx, by, bw, bh] = f.bbox;
      if (x >= bx && x <= bx + bw && y >= by && y <= by + bh && bw * bh < area) { area = bw * bh; comp = f.ref; }
    }
    if (comp) return { type: 'comp', ref: comp };
    for (const [name, n] of Object.entries(pcb.nets)) for (const [l, pts] of n.z) if (cu.has(l) && inPoly(x, y, pts)) return { type: 'net', name };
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
  function click({ x, y, shift }) {
    if (document.body.classList.contains('layers-open')) { document.body.classList.remove('layers-open'); return; }
    const w = what(x, y, shift);
    app.select(w);
  }
  let ht = 0;
  host.addEventListener('pointermove', (e) => {
    if (e.buttons) { tag.hidden = true; return; }
    const now = performance.now();
    if (now - ht < 60) return;
    ht = now;
    const p = pz.toWorld(e.clientX, e.clientY);
    const w = what(p.x, p.y, e.shiftKey);
    if (!w) { tag.hidden = true; host.style.cursor = ''; return; }
    const r = host.getBoundingClientRect();
    tag.style.left = `${e.clientX - r.left}px`; tag.style.top = `${e.clientY - r.top}px`;
    tag.innerHTML = w.type === 'net' ? `<span class="ref">${esc(w.name.split('/').pop())}</span>net` : `<span class="ref">${esc(w.ref)}</span>${esc(app.comps.get(w.ref)?.value || app.fps.get(w.ref)?.value || '')}`;
    tag.hidden = false;
    host.style.cursor = 'pointer';
  });
  host.addEventListener('pointerleave', () => { tag.hidden = true; });

  return {
    async update(m) { await build(m); },
    show() { if (boardBox && loadedKey) applyFlip(); },
    select() { drawHL(); },
    focusComp(ref) {
      drawHL();
      const f = app.fps.get(ref);
      if (!f) return;
      if (f.side === 'B' && !flipped) setFlip(true);
      if (f.side === 'F' && flipped) setFlip(false);
      let cx = f.x;
      if (flipped) cx = 2 * (boardBox.x + boardBox.w / 2) - cx;
      pz.focus(cx, f.y, Math.max(f.bbox[2], f.bbox[3]) * 6 + 4);
    },
    focusNet() { drawHL(); fit(); },
    key(e) {
      if (e.key === '0') { fit(); return true; }
      if (e.key === '+' || e.key === '=') { pz.zoom(1.4); return true; }
      if (e.key === '-') { pz.zoom(1 / 1.4); return true; }
      if (e.key.toLowerCase() === 'b') { setFlip(!flipped); return true; }
      return false;
    },
  };
}
