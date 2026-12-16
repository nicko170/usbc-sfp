// Raytraced renders from kicad-cli pcb render.
import { el } from './ui.js';

export function create(root, app) {
  const doc = el('div', { class: 'doc' });
  root.append(doc);
  let idx = -1;
  let box = null;

  function open(i) {
    const rs = app.manifest.renders || [];
    if (!rs.length) return;
    idx = (i + rs.length) % rs.length;
    box?.remove();
    const r = rs[idx];
    box = el('div', { class: 'lightbox', onclick: close }, el('img', { src: r.url, alt: r.label }), el('p', {}, `${r.label} · ← → to browse, Esc to close`));
    document.body.append(box);
  }
  function close() { box?.remove(); box = null; idx = -1; }
  document.addEventListener('keydown', (e) => {
    if (!box) return;
    if (e.key === 'Escape') close();
    else if (e.key === 'ArrowRight') open(idx + 1);
    else if (e.key === 'ArrowLeft') open(idx - 1);
  });

  function render() {
    const m = app.manifest;
    doc.innerHTML = '';
    doc.append(el('div', { class: 'doc-head' }, el('div', {}, el('h1', {}, 'Raytraced renders'),
      el('p', { class: 'lede' }, 'kicad-cli pcb render at high quality. They are regenerated only when the board file changes.'))));
    const rs = m.renders || [];
    if (!rs.length) {
      const why = !m.has_pcb ? 'There is no board file yet. Renders appear once layout starts.' :
        m.layout?.state === 'unplaced' ? 'The board is not placed yet. Renders appear once most parts sit inside the outline.' :
        m.phase !== 'complete' ? 'Rendering now. This page updates by itself.' : 'No renders were produced. See Checks for build problems.';
      doc.append(el('div', { class: 'empty-card', style: 'margin-top:30px' }, el('div', { class: 'outline' }), el('h2', {}, 'Nothing to show yet'), el('p', {}, why)));
      return;
    }
    doc.append(el('div', { class: 'gallery' }, rs.map((r, i) => el('figure', { onclick: () => open(i) },
      el('img', { src: r.url, alt: r.label, loading: 'lazy' }), el('figcaption', {}, el('span', {}, r.label), el('a', { href: r.url, download: `opensfp-rev2-${r.name}.png`, onclick: (e) => e.stopPropagation() }, 'PNG'))))));
  }
  return { update() { render(); } };
}
