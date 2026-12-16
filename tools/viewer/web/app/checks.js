// Build status, ERC/DRC, layout progress and any high-speed / placement reports hardware/rev2 publishes.
import { el, esc, fmtTime, fmtAgo, fmtInt } from './ui.js';

export function create(root, app) {
  const doc = el('div', { class: 'doc', id: 'status-panel' });
  root.append(doc);

  function verdict(n, none) {
    if (n === null || n === undefined) return el('span', { class: 'verdict none' }, none || 'not run');
    return el('span', { class: 'verdict ' + (n === 0 ? 'pass' : 'fail') }, n === 0 ? 'clean' : `${n} to fix`);
  }

  function violationCard(title, rep, extra) {
    const card = el('section', { class: 'card', 'data-check': title.toLowerCase() });
    if (!rep) {
      card.append(el('h2', {}, title, verdict(null, extra?.none)), el('p', { class: 'dim' }, extra?.why || 'No report.'));
      return card;
    }
    const sev = rep.by_severity || {};
    const total = rep.total + (rep.unconnected || 0) + (rep.parity || 0);
    card.append(el('h2', {}, title, verdict(total)));
    card.append(el('div', { class: 'bignums' },
      num(sev.error || 0, 'errors', sev.error ? 'bad' : 'ok'),
      num(sev.warning || 0, 'warnings', sev.warning ? 'warn' : 'ok'),
      rep.unconnected !== undefined ? num(rep.unconnected, 'unconnected', rep.unconnected ? 'warn' : 'ok') : null,
      rep.parity !== undefined ? num(rep.parity, 'parity', rep.parity ? 'bad' : 'ok') : null,
      sev.excluded ? num(sev.excluded, 'excluded', '') : null));
    const types = Object.entries(rep.by_type || {});
    if (types.length) card.append(el('dl', { class: 'kv' }, types.slice(0, 12).flatMap(([t, n]) => [el('dt', {}, t.replace(/_/g, ' ')), el('dd', {}, String(n))])));
    const items = [
      ...(rep.items || []).map((v) => ({ sev: v.excluded ? 'excluded' : v.severity, d: v.description, sub: (v.items || []).map((i) => i.description).join(' · ') })),
      ...(rep.unconnected_items || []).map((v) => ({ sev: 'warning', d: v.description, sub: (v.items || []).join(' · ') })),
      ...(rep.parity_items || []).map((v) => ({ sev: 'error', d: v.description, sub: (v.items || []).join(' · ') })),
    ];
    if (items.length > 3) card.classList.add('span2');
    if (items.length) card.append(el('ul', { class: 'viol' }, items.slice(0, 300).map((v) => el('li', {}, el('span', { class: 'sev ' + v.sev }, v.sev), v.d, v.sub ? el('span', { class: 'sub' }, v.sub) : null))));
    return card;
  }

  function num(n, label, cls) { return el('div', { class: cls }, el('b', {}, fmtInt(n)), el('span', {}, label)); }

  function hsCard(item) {
    const card = el('section', { class: 'card wide' }, el('h2', {}, item.name, el('span', { class: 'verdict none' }, `updated ${fmtAgo(item.mtime)}`)));
    const d = item.data;
    const asRows = Array.isArray(d) ? d : Array.isArray(d?.pairs) ? d.pairs : Array.isArray(d?.results) ? d.results : Array.isArray(d?.checks) ? d.checks : item.rows;
    if (asRows && asRows.length && typeof asRows[0] === 'object') {
      const cols = Object.keys(asRows[0]).slice(0, 12);
      const passCol = cols.find((c) => /^(pass|ok|passed|status|result)$/i.test(c));
      if (passCol) {
        const bad = asRows.filter((r) => !(r[passCol] === true || /^(pass|ok|true)$/i.test(String(r[passCol])))).length;
        card.querySelector('h2 .verdict').replaceWith(el('span', { class: 'verdict ' + (bad ? 'fail' : 'pass') }, bad ? `${bad} of ${asRows.length} failing` : `all ${asRows.length} pass`));
      }
      card.append(el('div', { style: 'overflow-x:auto' }, el('table', { class: 'grid' },
        el('thead', {}, el('tr', {}, cols.map((c) => el('th', {}, c)))),
        el('tbody', {}, asRows.slice(0, 300).map((r) => el('tr', {}, cols.map((c) => {
          const v = r[c];
          const s = typeof v === 'number' ? (Number.isInteger(v) ? String(v) : v.toFixed(3)) : Array.isArray(v) ? v.join(', ') : typeof v === 'object' && v ? JSON.stringify(v) : String(v ?? '');
          const cls = c === passCol ? (v === true || /^(pass|ok|true)$/i.test(s) ? 'color:var(--ok)' : 'color:var(--bad)') : '';
          return el('td', { class: typeof v === 'number' ? 'num' : '', style: cls }, s);
        })))))));
    } else if (d) card.append(el('pre', { class: 'report' }, JSON.stringify(d, null, 1).slice(0, 20000)));
    else card.append(el('pre', { class: 'report' }, (item.text || '').slice(0, 20000)));
    return card;
  }

  function render() {
    const m = app.manifest, d = app.data;
    if (!m) return;
    doc.innerHTML = '';
    const lay = m.layout || {};
    const pcb = d.pcb;
    const ercN = d.erc ? d.erc.total : null;
    const drcN = pcb?.drc ? pcb.drc.total + (pcb.drc.unconnected || 0) + (pcb.drc.parity || 0) : null;
    doc.append(el('div', { class: 'doc-head' },
      el('div', {}, el('h1', {}, 'Checks and build'),
        el('p', { class: 'lede' }, `Built from ${m.source.mode === 'live' ? 'the live PCB worktree' : 'the main checkout'} at ${fmtTime(m.built_at)}.`)),
      el('div', { class: 'figures' },
        figure(ercN === null ? '–' : String(ercN), 'ERC violations'),
        figure(drcN === null ? '–' : String(drcN), 'DRC issues'),
        figure(stateLabel(lay.state), 'layout'))));

    const cards = el('div', { class: 'cards' });
    doc.append(cards);

    const g = m.git || {};
    cards.append(el('section', { class: 'card', 'data-check': 'build' }, el('h2', {}, 'Build', el('span', { class: 'verdict ' + ((m.problems || []).length ? 'warn' : 'pass') }, (m.problems || []).length ? `${m.problems.length} problems` : m.phase)),
      el('dl', { class: 'kv' },
        el('dt', {}, 'Commit'), el('dd', {}, el('span', { class: 'mono' }, g.short || '?'), ' ', g.subject || ''),
        el('dt', {}, 'Branch'), el('dd', {}, g.branch || '?', g.dirty_files ? el('span', { class: 'dim' }, ` · ${g.dirty_files} uncommitted files in hardware/rev2`) : ''),
        el('dt', {}, 'Committed'), el('dd', {}, g.commit_time ? new Date(g.commit_time).toLocaleString() : '–'),
        el('dt', {}, 'Built'), el('dd', {}, `${fmtTime(m.built_at)} (${fmtAgo(m.built_at)})`),
        el('dt', {}, 'Source'), el('dd', { class: 'mono' }, m.source.path + (m.source.pcb_override ? ` (board override: ${m.source.pcb_override})` : '')),
        el('dt', {}, 'KiCad'), el('dd', {}, m.kicad || '?'),
        el('dt', {}, 'Build id'), el('dd', { class: 'mono' }, m.build_id),
        el('dt', {}, 'Timings'), el('dd', {}, Object.entries(m.timings || {}).map(([k, v]) => `${k} ${v}s`).join(', ') || '–'),
        app.server ? el('dt', {}, 'Watcher') : null,
        app.server ? el('dd', {}, app.server.building ? 'rebuilding now' : app.server.pending ? 'change seen, rebuild queued' : `idle, watching ${app.server.watching} files`) : null),
      (m.problems || []).length ? el('ul', { class: 'viol' }, m.problems.map((p) => el('li', {}, el('span', { class: 'sev warning' }, 'build'), p))) : null));

    // layout progress
    const lc = el('section', { class: 'card', 'data-check': 'layout' }, el('h2', {}, 'Layout progress', el('span', { class: 'verdict ' + (lay.state === 'routed' ? 'pass' : lay.state === 'no-board' ? 'none' : 'warn') }, stateLabel(lay.state))));
    if (!m.has_pcb) lc.append(el('p', { class: 'dim' }, 'No hardware/rev2/opensfp_rev2.kicad_pcb in this source yet.'));
    else {
      const placedPct = Math.round((lay.placed_frac || 0) * 100);
      lc.append(
        el('div', { class: 'dim', style: 'font-size:12.5px' }, `Placed ${lay.placed ?? 0} of ${lay.footprints ?? 0} footprints inside the outline`),
        el('div', { class: 'progress-track' }, el('i', { style: `width:${placedPct}%` })),
        el('dl', { class: 'kv' },
          el('dt', {}, 'Tracks'), el('dd', {}, `${fmtInt(lay.tracks)} segments, ${fmtInt(lay.track_length_mm)} mm`),
          el('dt', {}, 'Vias'), el('dd', {}, fmtInt(lay.vias)),
          el('dt', {}, 'Zones'), el('dd', {}, fmtInt(lay.zones)),
          el('dt', {}, 'Unrouted'), el('dd', {}, lay.unrouted === null || lay.unrouted === undefined ? '–' : `${fmtInt(lay.unrouted)} connections`),
          el('dt', {}, 'Outline'), el('dd', {}, pcb?.board?.has_outline ? `${pcb.board.outline[2].toFixed(1)} × ${pcb.board.outline[3].toFixed(1)} mm, ${pcb.board.thickness} mm thick` : 'not drawn yet'),
          el('dt', {}, 'Copper'), el('dd', {}, (pcb?.board?.copper_layers || []).join(', '))));
    }
    cards.append(lc);
    cards.append(violationCard('ERC', d.erc, { why: 'ERC did not run.' }));
    cards.append(violationCard('DRC', pcb?.drc, { none: m.has_pcb ? 'not run' : 'no board', why: m.has_pcb ? 'DRC did not produce a report.' : 'DRC runs once the board file exists.' }));

    const hs = d.hs || [];
    if (hs.length) for (const item of hs) cards.append(hsCard(item));
    else cards.append(el('section', { class: 'card', 'data-check': 'hs' }, el('h2', {}, 'High-speed checks', el('span', { class: 'verdict none' }, 'not published')),
      el('p', { class: 'dim' }, 'Length, skew and reference-plane results appear here when hardware/rev2/generated publishes a check_hs report.')));
  }

  function figure(v, label) { return el('div', { class: 'figure' }, el('b', {}, v), el('span', {}, label)); }
  function stateLabel(s) { return { routed: 'routed', placed: 'placed, routing', unplaced: 'placing', empty: 'board empty', 'no-board': 'not started', pending: 'reading board' }[s] || '–'; }

  return { update() { render(); }, show() { render(); } };
}
