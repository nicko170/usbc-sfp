// Vector pan/zoom for an <svg> by rewriting its viewBox (stays crisp at any zoom).
export function panZoom(host, svgArg, { onClick, minScale = 0.02, maxScale = 400 } = {}) {
  // svgArg: an <svg> element or a function returning the current one (the schematic swaps sheets)
  const target = typeof svgArg === 'function' ? svgArg : () => svgArg;
  let vb = { x: 0, y: 0, w: 100, h: 100 };
  let content = { x: 0, y: 0, w: 100, h: 100 };
  let drag = null;
  const pointers = new Map();
  let pinch = null;
  let lastFit = null, moved = false; // re-fit on resize until the user pans or zooms

  function apply() { target()?.setAttribute('viewBox', `${vb.x} ${vb.y} ${vb.w} ${vb.h}`); }
  function rect() { return host.getBoundingClientRect(); }
  function aspectFix() {
    const r = rect();
    if (!r.width || !r.height) return;
    const a = r.width / r.height;
    const cx = vb.x + vb.w / 2, cy = vb.y + vb.h / 2;
    if (vb.w / vb.h > a) vb.h = vb.w / a; else vb.w = vb.h * a;
    vb.x = cx - vb.w / 2; vb.y = cy - vb.h / 2;
  }
  function toWorld(clientX, clientY) {
    const r = rect();
    return { x: vb.x + (clientX - r.left) / r.width * vb.w, y: vb.y + (clientY - r.top) / r.height * vb.h };
  }
  function zoomAt(clientX, clientY, f) {
    const r = rect();
    const p = toWorld(clientX, clientY);
    const nw = Math.min(Math.max(vb.w / f, content.w * minScale), content.w * maxScale);
    const k = nw / vb.w;
    vb.x = p.x - (p.x - vb.x) * k; vb.y = p.y - (p.y - vb.y) * k;
    vb.w *= k; vb.h *= k;
    apply();
    void r;
  }
  function fit(box = content, margin = 0.06) {
    lastFit = [box, margin]; moved = false;
    vb = { x: box.x - box.w * margin, y: box.y - box.h * margin, w: box.w * (1 + 2 * margin), h: box.h * (1 + 2 * margin) };
    aspectFix(); apply();
  }
  function focus(x, y, w = content.w / 6) {
    moved = true;
    const r = rect();
    const h = r.width && r.height ? w * (r.height / r.width) : w * 0.62;
    vb = { x: x - w / 2, y: y - h / 2, w, h };
    apply();
  }

  host.addEventListener('wheel', (e) => {
    e.preventDefault();
    moved = true;
    const f = Math.exp(-(e.deltaMode ? e.deltaY * 16 : e.deltaY) * 0.0016);
    zoomAt(e.clientX, e.clientY, f);
  }, { passive: false });
  host.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 && e.pointerType === 'mouse') return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    host.setPointerCapture(e.pointerId);
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2 };
      drag = null;
    } else drag = { x: e.clientX, y: e.clientY, vx: vb.x, vy: vb.y, moved: false, target: e.target, shift: e.shiftKey };
  });
  host.addEventListener('pointermove', (e) => {
    if (!pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      moved = true;
      zoomAt(pinch.cx, pinch.cy, d / pinch.d);
      pinch.d = d;
      return;
    }
    if (!drag) return;
    const r = rect();
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) { drag.moved = true; moved = true; host.classList.add('dragging'); }
    vb.x = drag.vx - dx / r.width * vb.w;
    vb.y = drag.vy - dy / r.height * vb.h;
    apply();
  });
  const end = (e) => {
    pointers.delete(e.pointerId);
    if (pointers.size < 2) pinch = null;
    host.classList.remove('dragging');
    if (drag && !drag.moved && onClick && e.type === 'pointerup') {
      const w = toWorld(e.clientX, e.clientY);
      onClick({ x: w.x, y: w.y, target: drag.target, shift: drag.shift, event: e });
    }
    drag = null;
  };
  host.addEventListener('pointerup', end);
  host.addEventListener('pointercancel', end);
  host.addEventListener('dblclick', (e) => zoomAt(e.clientX, e.clientY, 2));
  new ResizeObserver(() => { if (lastFit && !moved) fit(...lastFit); else { aspectFix(); apply(); } }).observe(host);

  return {
    setContent(box) { content = box; },
    fit, focus, toWorld,
    zoom(f) { const r = rect(); zoomAt(r.left + r.width / 2, r.top + r.height / 2, f); },
    get viewBox() { return vb; },
    pxPerUnit() { return rect().width / vb.w; },
  };
}
