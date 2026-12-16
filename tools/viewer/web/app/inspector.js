// Right-hand inspector for the current selection (component or net).
import { el, esc, sheetLabel, lcscUrl, jlcUrl, fmtInt, fmtUSD } from './ui.js';

export function createInspector(root, app) {
  function bomRow(ref) {
    return app.data?.bom?.rows?.find((r) => r.refs.includes(ref));
  }
  function pinsOf(ref) {
    const out = [];
    for (const [name, n] of Object.entries(app.data?.nets || {})) {
      for (const [r, pin, fn] of n.nodes) if (r === ref) out.push({ pin, fn, net: name });
    }
    out.sort((a, b) => a.pin.localeCompare(b.pin, 'en', { numeric: true }));
    return out;
  }

  function locator(fp) {
    const b = app.data?.pcb?.board;
    if (!b?.has_outline || !fp) return null;
    const [x, y, w, h] = b.outline;
    const pad = Math.max(w, h) * 0.04;
    const svg = `<svg class="locator" viewBox="${x - pad} ${y - pad} ${w + 2 * pad} ${h + 2 * pad}" aria-label="Position on the board">
      <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="1" fill="#1F3A2C" stroke="#E2B655" stroke-opacity=".5" stroke-width="${w / 220}"/>
      ${(app.data.pcb.footprints || []).filter((f) => f.inside).map((f) => `<rect x="${f.bbox[0]}" y="${f.bbox[1]}" width="${f.bbox[2]}" height="${f.bbox[3]}" fill="#ECEDE6" fill-opacity="${f.side === 'F' ? 0.16 : 0.06}"/>`).join('')}
      <rect x="${fp.bbox[0]}" y="${fp.bbox[1]}" width="${fp.bbox[2]}" height="${fp.bbox[3]}" fill="#E2B655"/>
      <circle cx="${fp.x}" cy="${fp.y}" r="${Math.max(w, h) / 22}" fill="none" stroke="#E2B655" stroke-width="${w / 200}"/>
    </svg>`;
    return el('div', { html: svg });
  }

  function actions(sel) {
    const has3d = !!app.manifest?.glb;
    const hasLayers = !!app.manifest?.layers?.length;
    const isComp = sel.type === 'comp';
    const fp = isComp ? app.fps.get(sel.ref) : null;
    const go = (view) => () => app.focusOn(view, sel);
    return el('div', { class: 'insp-actions' },
      isComp ? el('button', { class: 'btn' + (app.current !== 'board' && has3d && fp ? ' primary' : ''), disabled: !(has3d && fp) || undefined, onclick: go('board'), title: has3d ? '' : 'No 3D model yet: layout in progress' }, 'Show in 3D') : null,
      el('button', { class: 'btn', disabled: !(hasLayers && (fp || !isComp)) || undefined, onclick: go('layers') }, isComp ? 'Show on layers' : 'Highlight on layers'),
      el('button', { class: 'btn', onclick: go('schematic') }, 'Show in schematic'),
    );
  }

  function renderComp(ref) {
    const c = app.comps.get(ref);
    const fp = app.fps.get(ref);
    if (!c && !fp) return el('p', { class: 'insp-desc' }, `${ref} is not in the schematic or on the board.`);
    const row = bomRow(ref);
    const lcsc = c?.lcsc || fp?.fields?.LCSC;
    const mpn = c?.mpn || fp?.fields?.MPN;
    const ds = c?.datasheet && /^https?:/i.test(c.datasheet) ? c.datasheet : null;
    const kv = [];
    const add = (k, v) => { if (v !== null && v !== undefined && v !== '') kv.push(el('dt', {}, k), el('dd', {}, v)); };
    add('MPN', mpn ? el('span', { class: 'mono' }, mpn) : null);
    add('Maker', c?.manufacturer);
    add('LCSC', lcsc ? el('span', {}, el('a', { href: lcscUrl(lcsc), target: '_blank', rel: 'noopener', class: 'mono' }, lcsc), ' ', el('a', { href: jlcUrl(lcsc), target: '_blank', rel: 'noopener', class: 'dim' }, 'JLC')) : el('span', { class: 'dim' }, 'none'));
    add('Datasheet', ds ? el('a', { href: ds, target: '_blank', rel: 'noopener' }, new URL(ds).hostname.replace(/^www\./, '')) : el('span', { class: 'dim' }, 'not linked'));
    add('Footprint', el('span', { class: 'mono' }, (c?.footprint || fp?.fpid || '').split(':').pop()));
    add('Sheet', c ? el('a', { href: '#', onclick: (e) => { e.preventDefault(); app.focusOn('schematic', { type: 'comp', ref }); } }, sheetLabel(c.sheet)) : null);
    if (row?.stock !== undefined) add('JLC stock', el('span', { class: row.stock < (row.need || 0) ? 'stock-low' : '' }, fmtInt(row.stock) + (row.basic ? ' · basic' : ' · extended')));
    if (row?.unit_usd !== undefined) add('Unit price', fmtUSD(row.unit_usd, 4));
    if (fp) add('Placed', fp.inside ? `${fp.x.toFixed(2)}, ${fp.y.toFixed(2)} mm · ${fp.rot}° · ${fp.side === 'F' ? 'top' : 'bottom'}` : el('span', { class: 'dim' }, 'not yet on the board'));
    else if (app.data?.pcb) add('Placed', el('span', { class: 'dim' }, 'not on the board yet'));
    if (c?.dnp) add('Fit', el('span', { class: 'tag dnp' }, 'do not populate'));

    const pins = pinsOf(ref);
    const sec = pins.length ? el('div', { class: 'insp-section' },
      el('h3', {}, `Pins and nets (${pins.length})`),
      el('ul', { class: 'pinlist' }, pins.slice(0, 400).map((p) => el('li', {},
        el('button', { onclick: () => app.select({ type: 'net', name: p.net }) },
          el('span', { class: 'mono dim' }, p.pin.padEnd(4, ' ')), ' ', el('span', { class: 'mono' }, p.net.split('/').pop())),
        el('span', { class: 'pf', title: p.fn }, p.fn))))) : null;

    return [
      el('p', { class: 'insp-kind' }, c ? `${sheetLabel(c.sheet)} sheet` : 'Board only'),
      el('h2', { class: 'insp-ref' }, ref),
      el('p', { class: 'insp-value' }, c?.value || fp?.value || ''),
      el('p', { class: 'insp-desc' }, c?.description || ''),
      actions({ type: 'comp', ref }),
      fp?.inside ? locator(fp) : null,
      el('dl', { class: 'kv', style: 'margin-top:16px' }, kv),
      sec,
    ];
  }

  function renderNet(name) {
    const n = app.data?.nets?.[name];
    const g = app.data?.pcb?.nets?.[name];
    const kv = [];
    const add = (k, v) => { if (v !== null && v !== undefined && v !== '') kv.push(el('dt', {}, k), el('dd', {}, v)); };
    add('Path', el('span', { class: 'mono' }, name));
    add('Class', n?.class);
    if (g) {
      const len = {};
      for (const [layer, x1, y1, x2, y2] of g.t) len[layer] = (len[layer] || 0) + Math.hypot(x2 - x1, y2 - y1);
      const tot = Object.values(len).reduce((a, b) => a + b, 0);
      add('Routed', tot ? `${tot.toFixed(2)} mm` : el('span', { class: 'dim' }, 'no tracks yet'));
      if (tot) add('Layers', Object.entries(len).map(([l, v]) => `${l} ${v.toFixed(1)}`).join(', '));
      add('Vias', String(g.v.length));
      if (g.z.length) add('Zones', [...new Set(g.z.map((z) => z[0]))].join(', '));
    }
    const nodes = n?.nodes || [];
    return [
      el('p', { class: 'insp-kind' }, 'Net'),
      el('h2', { class: 'insp-ref net' }, name.split('/').pop() || name),
      el('p', { class: 'insp-desc' }, `${nodes.length} pins${name.includes('/') && name.split('/').length > 2 ? ` · ${sheetLabel('/' + name.split('/')[1] + '/')} sheet` : ''}`),
      actions({ type: 'net', name }),
      el('dl', { class: 'kv' }, kv),
      el('div', { class: 'insp-section' }, el('h3', {}, 'Connected pins'),
        el('ul', { class: 'pinlist' }, nodes.map(([ref, pin, fn]) => el('li', {},
          el('button', { onclick: () => app.select({ type: 'comp', ref }) }, el('span', { class: 'mono' }, `${ref}.${pin}`), ' ', el('span', { class: 'dim' }, app.comps.get(ref)?.value || '')),
          el('span', { class: 'pf', title: fn }, fn))))),
    ];
  }

  return {
    render(sel) {
      root.innerHTML = '';
      if (!sel) { root.hidden = true; window.dispatchEvent(new Event('resize')); return; }
      const wasHidden = root.hidden;
      root.hidden = false;
      root.append(el('button', { class: 'insp-close', 'aria-label': 'Close', title: 'Close (Esc)', onclick: () => app.select(null) }, '×'));
      const body = sel.type === 'comp' ? renderComp(sel.ref) : renderNet(sel.name);
      root.append(...[body].flat().filter(Boolean));
      if (wasHidden) window.dispatchEvent(new Event('resize'));
    },
  };
}
