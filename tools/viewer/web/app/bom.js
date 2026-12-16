// Grouped BOM with LCSC links, JLC stock/price (from hardware/rev2/generated) and the landed-cost estimate.
import { el, esc, fmtInt, fmtUSD, lcscUrl, sheetLabel } from './ui.js';

const COLS = [
  ['refs', 'Designators'], ['qty', 'Qty', 'num'], ['value', 'Value'], ['footprint', 'Footprint'], ['mpn', 'MPN'],
  ['lcsc', 'LCSC'], ['type', 'Type'], ['stock', 'JLC stock', 'num'], ['unit_usd', 'Unit', 'num'], ['ext_usd', 'Per board', 'num'],
  ['sheets', 'Sheet'],
];

export function create(root, app) {
  const doc = el('div', { class: 'doc' });
  root.append(doc);
  let sortKey = 'refs', sortDir = 1, filter = '', grouping = 'line';

  function rowsFiltered() {
    const rows = app.data?.bom?.rows || [];
    const q = filter.trim().toLowerCase();
    let out = q ? rows.filter((r) => [r.refs.join(' '), r.value, r.footprint, r.mpn, r.lcsc, r.description, r.sheets.join(' ')].join(' ').toLowerCase().includes(q)) : rows.slice();
    const val = (r) => {
      if (sortKey === 'refs') return r.refs[0].replace(/\d+/, (d) => d.padStart(5, '0'));
      if (sortKey === 'type') return r.basic ? 0 : r.lcsc ? 1 : 2;
      if (sortKey === 'sheets') return r.sheets.join(',');
      return r[sortKey] ?? (typeof r.qty === 'number' ? -1 : '');
    };
    out.sort((a, b) => { const x = val(a), y = val(b); return (x < y ? -1 : x > y ? 1 : 0) * sortDir; });
    if (grouping === 'sheet') out.sort((a, b) => a.sheets[0].localeCompare(b.sheets[0]));
    return out;
  }

  function render() {
    const bom = app.data?.bom;
    doc.innerHTML = '';
    if (!bom) return;
    const rows = rowsFiltered();
    const parts = bom.rows.filter((r) => !r.dnp);
    const perBoard = parts.reduce((a, r) => a + (r.ext_usd || 0), 0);
    const lowStock = parts.filter((r) => r.stock !== undefined && r.need && r.stock < r.need).length;
    const ext = parts.filter((r) => r.lcsc && r.basic === false).length;
    const cost10 = bom.cost?.table?.find((t) => String(t.Qty) === '10');

    doc.append(el('div', { class: 'doc-head' },
      el('div', {}, el('h1', {}, 'Bill of materials'),
        el('p', { class: 'lede' }, `Grouped from the schematic. Stock and prices come from ${bom.stock_source ? `hardware/rev2/${bom.stock_source}` : 'nowhere yet: run make -C hardware/rev2 stock'}.`)),
      el('div', { class: 'figures' },
        fig(String(bom.unique), 'unique lines'), fig(fmtInt(bom.parts), 'parts per board'),
        fig(fmtUSD(perBoard), 'parts per board at JLC'), fig(String(ext), 'extended parts'),
        cost10 ? fig(cost10['Per board'] || '–', 'landed per board at 10') : null,
        lowStock ? fig(String(lowStock), 'lines short on stock') : null)));

    const tb = el('div', { class: 'toolbar' },
      el('input', { class: 'filter', type: 'search', placeholder: 'Filter by value, MPN, LCSC, designator…', value: filter,
        oninput: (e) => { filter = e.target.value; renderTable(); } }),
      el('div', { class: 'seg', role: 'group', 'aria-label': 'Order' },
        el('button', { 'aria-pressed': String(grouping === 'line'), onclick: () => { grouping = 'line'; render(); } }, 'By designator'),
        el('button', { 'aria-pressed': String(grouping === 'sheet'), onclick: () => { grouping = 'sheet'; render(); } }, 'By sheet')),
      el('a', { class: 'btn', href: csvHref(bom.rows), download: 'opensfp-rev2-bom.csv' }, 'Download CSV'));
    doc.append(tb);
    const tableHost = el('div', { class: 'table-scroll' });
    doc.append(tableHost);

    function renderTable() {
      const rs = rowsFiltered();
      const t = el('table', { class: 'grid', id: 'bom-table' });
      const thead = el('thead', {}, el('tr', {}, COLS.map(([k, label, cls]) => {
        const th = el('th', { class: cls || '', 'data-sort': k, 'aria-sort': sortKey === k ? (sortDir > 0 ? 'ascending' : 'descending') : undefined }, label);
        th.addEventListener('click', () => { if (sortKey === k) sortDir = -sortDir; else { sortKey = k; sortDir = 1; } renderTable(); });
        return th;
      })));
      const tbody = el('tbody');
      let lastSheet = null;
      for (const r of rs) {
        if (grouping === 'sheet' && r.sheets[0] !== lastSheet) {
          lastSheet = r.sheets[0];
          tbody.append(el('tr', {}, el('td', { colspan: COLS.length, style: 'color:var(--enig);font-weight:600;padding-top:16px' }, sheetLabel('/' + lastSheet + '/'))));
        }
        const low = r.stock !== undefined && r.need && r.stock < r.need;
        tbody.append(el('tr', { 'data-lcsc': r.lcsc || '' },
          el('td', { class: 'refcell' }, refChips(r.refs)),
          el('td', { class: 'num', 'data-l': 'Qty' }, String(r.qty)),
          el('td', { 'data-l': 'Value' }, r.value, r.description ? el('div', { class: 'dim', style: 'font-size:12px' }, r.description) : null),
          el('td', { class: 'mono dim fp', 'data-l': 'Footprint' }, r.footprint),
          el('td', { class: 'mono mpn', 'data-l': 'MPN' }, r.mpn || el('span', { class: 'dim' }, '–')),
          el('td', { 'data-l': 'LCSC' }, r.lcsc ? el('a', { class: 'mono', href: lcscUrl(r.lcsc), target: '_blank', rel: 'noopener' }, r.lcsc) : el('span', { class: 'dim' }, '–')),
          el('td', { 'data-l': 'Type' }, r.dnp ? el('span', { class: 'tag dnp' }, 'DNP') : !r.lcsc ? el('span', { class: 'tag' }, 'no LCSC') :
            r.basic === undefined ? el('span', { class: 'dim' }, '–') : el('span', { class: 'tag ' + (r.basic ? 'basic' : 'ext') }, r.basic ? 'Basic' : r.preferred ? 'Preferred' : 'Extended')),
          el('td', { class: 'num' + (low ? ' stock-low' : ''), 'data-l': 'JLC stock' }, r.stock !== undefined ? fmtInt(r.stock) : '–'),
          el('td', { class: 'num', 'data-l': 'Unit' }, fmtUSD(r.unit_usd, 4)),
          el('td', { class: 'num', 'data-l': 'Per board' }, fmtUSD(r.ext_usd, 3)),
          el('td', { class: 'dim sheets', 'data-l': 'Sheet' }, r.sheets.map((s) => sheetLabel('/' + s + '/')).join(', '))));
      }
      const tot = rs.filter((r) => !r.dnp);
      const tfoot = el('tfoot', {}, el('tr', {},
        el('td', {}, `${rs.length} lines`), el('td', { class: 'num' }, String(tot.reduce((a, r) => a + r.qty, 0))),
        el('td', { colspan: 7 }), el('td', { class: 'num' }, fmtUSD(tot.reduce((a, r) => a + (r.ext_usd || 0), 0))), el('td')));
      t.append(thead, tbody, tfoot);
      tableHost.innerHTML = '';
      tableHost.append(t);
    }
    renderTable();

    if (bom.cost?.table?.length) {
      const head = Object.keys(bom.cost.table[0]);
      doc.append(el('div', { class: 'card', style: 'margin-top:28px;max-width:980px' },
        el('h2', {}, 'Landed cost estimate', el('span', { class: 'verdict none' }, 'hardware/rev2/generated/cost.md')),
        el('table', { class: 'grid' }, el('thead', {}, el('tr', {}, head.map((h) => el('th', { class: /Qty|Parts|PCB$|Assembly|Total|Per board/.test(h) ? 'num' : '' }, h)))),
          el('tbody', {}, bom.cost.table.map((row) => el('tr', {}, head.map((h) => el('td', { class: /Qty|Parts|PCB$|Assembly|Total|Per board/.test(h) ? 'num' : 'dim', style: h === 'Per board' ? 'color:var(--enig);font-weight:650' : '' }, row[h])))))),
        el('div', { style: 'margin-top:10px;color:var(--fr4);font-size:12.5px', html: bom.cost.notes.map((n) => esc(n).replace(/(https?:\/\/[^\s,)]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>')).join('<br>') })));
    }
  }

  function ranges(refs) {
    // C116 C117 C118 -> one "C116–C118" chip
    const out = [];
    for (const ref of refs) {
      const m = /^([A-Za-z_]+)(\d+)$/.exec(ref);
      const last = out[out.length - 1];
      if (m && last && last.p === m[1] && last.n2 + 1 === Number(m[2])) { last.n2 += 1; last.refs.push(ref); continue; }
      out.push(m ? { p: m[1], n1: Number(m[2]), n2: Number(m[2]), refs: [ref] } : { p: ref, n1: null, n2: null, refs: [ref] });
    }
    return out.map((g) => ({ label: g.n1 === null ? g.p : g.n1 === g.n2 ? `${g.p}${g.n1}` : `${g.p}${g.n1}–${g.n2}`, refs: g.refs }));
  }
  function refChips(refs) {
    const gs = ranges(refs);
    const box = el('div', { class: 'refs' });
    const chip = (g) => el('button', { class: 'refchip', title: g.refs.length > 1 ? g.refs.join(', ') : '', onclick: () => app.select({ type: 'comp', ref: g.refs[0] }) }, g.label);
    const LIMIT = 8;
    gs.slice(0, LIMIT).forEach((g) => box.append(chip(g)));
    if (gs.length > LIMIT) {
      const more = el('button', { class: 'refchip more', onclick: () => { more.remove(); gs.slice(LIMIT).forEach((g) => box.append(chip(g))); } }, `+${gs.length - LIMIT} more`);
      box.append(more);
    }
    return box;
  }

  function fig(v, label) { return el('div', { class: 'figure' }, el('b', {}, v), el('span', {}, label)); }

  function csvHref(rows) {
    const q = (s) => `"${String(s ?? '').replace(/"/g, '""')}"`;
    const lines = [['Designators', 'Qty', 'Value', 'Footprint', 'MPN', 'LCSC', 'Stock', 'Unit USD'].join(',')];
    for (const r of rows) lines.push([q(r.refs.join(',')), r.qty, q(r.value), q(r.footprint), q(r.mpn), q(r.lcsc), r.stock ?? '', r.unit_usd ?? ''].join(','));
    return 'data:text/csv;charset=utf-8,' + encodeURIComponent(lines.join('\n'));
  }

  return {
    update() { render(); },
    select() {},
    key(e) { if (e.key === 'f') { doc.querySelector('.filter')?.focus(); return true; } return false; },
  };
}
