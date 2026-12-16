"""Layout checker for emitted .kicad_sch files (MIT).

Reads a schematic file on its own (library graphics from its embedded lib_symbols) and reports:
  * anything outside the drawing frame or on the title block,
  * overlapping text (fields, labels, power-symbol values, notes),
  * text on a symbol, symbols on symbols, wires through text or symbols,
  * off-grid items, diagonal wires and upside-down field text.
Text extents use geom's stroke-font metrics.

  python3 sch/sheetgeom.py [file.kicad_sch ...]   -> prints problems, exit 1 if any
"""
import sys
from pathlib import Path

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "scripts"), str(HW / "sch")]
import geom  # noqa: E402
import sexp  # noqa: E402

FIELD_OK = {0: 0, 90: 270, 180: 0, 270: 90}      # symbol rotation -> field angle that reads horizontally


def _f(n, i):
    return float(n[i])


def _just(eff):
    j = sexp.kid(eff, "justify") if eff else None
    hj, vj = "center", "center"
    for t in (j or [])[1:]:
        if t in ("left", "right"):
            hj = t
        if t in ("top", "bottom"):
            vj = t
    return hj, vj


def _hidden(node):
    eff = sexp.kid(node, "effects")
    return bool(eff and (any(c == "hide" for c in eff) or any(isinstance(c, list) and c[0] == "hide"
                                                              and c[1] == "yes" for c in eff)))


def _size(node):
    eff = sexp.kid(node, "effects")
    f = sexp.kid(eff, "font") if eff else None
    s = sexp.kid(f, "size") if f else None
    return float(s[1]) if s else 1.27


def _lib_pins(lsym, unit):
    out = []
    base = str(lsym[1]).split(":")[-1]
    for sub in sexp.kids(lsym, "symbol"):
        name = str(sub[1])
        tail = name[len(base) + 1:] if name.startswith(base + "_") else "0_1"
        try:
            u, st = (int(t) for t in tail.split("_"))
        except ValueError:
            continue
        if u not in (0, unit) or st not in (0, 1):
            continue
        for p in sexp.kids(sub, "pin"):
            at = sexp.kid(p, "at")
            ln = sexp.kid(p, "length")
            L = float(ln[1]) if ln else 0
            a = float(at[3]) if len(at) > 3 else 0
            dx, dy = geom.dir_vec(a)
            x, y = float(at[1]), float(at[2])
            out.append(((x, y), (x + dx * L, y - dy * L)))      # dir_vec is y-down; library is y-up
    return out


def items(path):
    """-> dict(frame, tb, texts[(box, what)], bodies[(box, what)], wires[(a, b)], grid[(pt, what)], bad[])"""
    tree = sexp.parse(Path(path).read_text())[0]
    paper = str(sexp.kid(tree, "paper")[1])
    frame, tb = geom.frame(paper)
    libs = {str(s[1]): s for s in sexp.kids(sexp.kid(tree, "lib_symbols") or [], "symbol")}
    texts, bodies, wires, grid, bad, graphics = [], [], [], [], [], []
    pinpts = {}
    lines = []
    for s in sexp.kids(tree, "symbol"):
        lib_id = str(sexp.kid(s, "lib_id")[1])
        at = sexp.kid(s, "at")
        x, y, rot = _f(at, 1), _f(at, 2), int(_f(at, 3)) % 360
        unit = int(sexp.kid(s, "unit")[1])
        mir = bool(sexp.kid(s, "mirror"))
        props = {str(p[1]): p for p in sexp.kids(s, "property")}
        ref = str(props["Reference"][2])
        lsym = libs[lib_id]
        box = geom.lib_graphics_box(lsym, unit, sexp.kids, sexp.kid) or (0, 0, 0, 0)
        ext = list(box)
        for a, b in _lib_pins(lsym, unit):
            for px, py in (a, b):
                ext = [min(ext[0], px), min(ext[1], py), max(ext[2], px), max(ext[3], py)]
        bodies.append((geom.place_box(ext, x, y, rot, mir), ref))
        pinpts[len(bodies) - 1] = {tuple(round(v, 2) for v in geom.to_sch(x, y, rot, a[0], a[1], mir))
                                   for a, _b in _lib_pins(lsym, unit)}
        grid.append(((x, y), ref))
        for name, p in props.items():
            if _hidden(p):
                continue
            pa = sexp.kid(p, "at")
            fang = int(_f(pa, 3)) % 360 if len(pa) > 3 else 0
            if not ref.startswith("#") and FIELD_OK[rot] != fang:
                bad.append(f"{ref} {name}: field angle {fang} on a symbol rotated {rot} (not horizontal/upright)")
            hj, vj = _just(sexp.kid(p, "effects"))
            if (((rot + fang) % 360 == 180) != mir) and hj != "center":
                hj = {"left": "right", "right": "left"}[hj]
            texts.append((geom.text_box(str(p[2]), _f(pa, 1), _f(pa, 2), _size(p), hj, vj), f"{ref}.{name}"))
    for w in sexp.kids(tree, "wire"):
        pts = sexp.kids(sexp.kid(w, "pts"), "xy")
        a, b = (_f(pts[0], 1), _f(pts[0], 2)), (_f(pts[1], 1), _f(pts[1], 2))
        if a[0] != b[0] and a[1] != b[1]:
            bad.append(f"diagonal wire {a}->{b}")
        wires.append((a, b))
        grid += [(a, "wire"), (b, "wire")]
    for kind in ("label", "global_label"):
        for l in sexp.kids(tree, kind):
            at = sexp.kid(l, "at")
            x, y, ang = _f(at, 1), _f(at, 2), int(_f(at, 3)) % 360
            texts.append((geom.label_box(kind, str(l[1]), x, y, ang, _size(l)), f"{kind} {l[1]}"))
            grid.append(((x, y), f"{kind} {l[1]}"))
    for t in sexp.kids(tree, "text"):
        at = sexp.kid(t, "at")
        hj, vj = _just(sexp.kid(t, "effects"))
        ang = int(_f(at, 3)) % 360
        if ang not in (0, 90):
            bad.append(f"text '{t[1]}' at angle {ang}")
        texts.append((geom.text_box(str(t[1]), _f(at, 1), _f(at, 2), _size(t), hj, vj, ang), f"text '{t[1][:30]}'"))
    for r in sexp.kids(tree, "rectangle"):
        s, e = sexp.kid(r, "start"), sexp.kid(r, "end")
        graphics.append(((min(_f(s, 1), _f(e, 1)), min(_f(s, 2), _f(e, 2)), max(_f(s, 1), _f(e, 1)),
                          max(_f(s, 2), _f(e, 2))), "rectangle"))
    for pl in sexp.kids(tree, "polyline"):
        pts = [(_f(p, 1), _f(p, 2)) for p in sexp.kids(sexp.kid(pl, "pts"), "xy")]
        graphics.append(((min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts),
                          max(p[1] for p in pts)), "polyline"))
        lines += [(a, b) for a, b in zip(pts, pts[1:]) if a[0] == b[0] or a[1] == b[1]]
    for sh in sexp.kids(tree, "sheet"):
        at, sz = sexp.kid(sh, "at"), sexp.kid(sh, "size")
        bodies.append(((_f(at, 1), _f(at, 2), _f(at, 1) + _f(sz, 1), _f(at, 2) + _f(sz, 2)), "sheet"))
        for p in sexp.kids(sh, "property"):
            pa = sexp.kid(p, "at")
            hj, vj = _just(sexp.kid(p, "effects"))
            texts.append((geom.text_box(str(p[2]), _f(pa, 1), _f(pa, 2), _size(p), hj, vj), f"sheet {p[2]}"))
    for kind in ("junction", "no_connect"):
        for j in sexp.kids(tree, kind):
            at = sexp.kid(j, "at")
            grid.append(((_f(at, 1), _f(at, 2)), kind))
    return dict(frame=frame, tb=tb, texts=texts, bodies=bodies, wires=wires, grid=grid, bad=bad,
                graphics=graphics, pinpts=pinpts, lines=lines)


def check(path):
    it = items(path)
    out = list(it["bad"])
    fr, tb = it["frame"], it["tb"]

    def inside(b):
        return fr[0] <= b[0] and fr[1] <= b[1] and b[2] <= fr[2] and b[3] <= fr[3]

    for b, what in it["texts"] + it["bodies"] + it["graphics"]:
        if not inside(b):
            out.append(f"outside frame: {what} {tuple(round(v, 1) for v in b)}")
        elif geom.overlap(b, tb):
            out.append(f"on title block: {what}")
    for a, b in it["wires"]:
        bb = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        if not inside(bb):
            out.append(f"wire outside frame {a}->{b}")
    for pt, what in it["grid"]:
        if not (geom.on_grid(pt[0]) and geom.on_grid(pt[1])):
            out.append(f"off grid: {what} at {pt}")
    T, B = it["texts"], it["bodies"]
    for i in range(len(T)):
        for j in range(i + 1, len(T)):
            if geom.overlap(T[i][0], T[j][0]):
                out.append(f"text overlap: {T[i][1]} / {T[j][1]}")
        for b, what in B:
            t = T[i][0]
            if what == "sheet" and b[0] < t[0] and b[1] < t[1] and t[2] < b[2] and t[3] < b[3]:
                continue      # a description written inside a hierarchical sheet box
            if geom.overlap(T[i][0], b):
                out.append(f"text on symbol: {T[i][1]} / {what}")
        for a, b in it["wires"] + it["lines"]:
            if geom.seg_hits_box((a, b), T[i][0], eps=0.15):
                out.append(f"wire through text: {T[i][1]} {a}->{b}")
    R = [b for b, what in it["graphics"] if what == "rectangle"]
    for i in range(len(R)):
        for j in range(i + 1, len(R)):
            if geom.overlap(R[i], R[j]):
                out.append(f"group boxes overlap: {R[i]} / {R[j]}")
    edges = [(a, b) for x0, y0, x1, y1 in R
             for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x0, y1), (x1, y1)), ((x0, y0), (x0, y1)))]
    for box, what in T + B:
        for e in edges:
            if geom.seg_hits_box(e, box, eps=0.05):
                out.append(f"group box edge through {what}")
    for i in range(len(B)):
        for j in range(i + 1, len(B)):
            if geom.overlap(B[i][0], B[j][0]):
                out.append(f"symbol overlap: {B[i][1]} / {B[j][1]}")
        own = it["pinpts"].get(i, set())
        for a, b in it["wires"]:
            if tuple(round(v, 2) for v in a) in own or tuple(round(v, 2) for v in b) in own:
                continue      # a wire leaving this symbol's own pin (library art may overhang the pin)
            if geom.seg_hits_box((a, b), B[i][0], eps=0.15):
                out.append(f"wire through symbol: {B[i][1]} {a}->{b}")
    return out


def main(paths):
    bad = 0
    for p in paths:
        probs = check(p)
        bad += len(probs)
        print(f"{Path(p).name}: {len(probs)} problems")
        for x in probs[:60]:
            print("   ", x)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or sorted(str(p) for p in HW.glob("*.kicad_sch"))))
