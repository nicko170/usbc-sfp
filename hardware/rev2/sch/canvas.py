"""Drawing engine for the rev2 schematic sheets (MIT).

A `Page` holds the presentation of one electrical `Sheet` (netlist_model): where each symbol sits,
wires, power symbols, labels, no-connect flags, notes and group boxes. The electrical model is never
touched here. `Page.finish()` completes any pin the drawing left open (short stub + power symbol for
rails, + label for signals), splits wires at T-connections, adds junction dots, names unnamed wire
groups, and then proves the drawing's connectivity equals the declared model -- before KiCad ever
sees the file (tests then re-check with kicad-cli's netlist).
"""
import copy
import textwrap

import geom
from geom import snap, on_grid, to_sch, dir_vec

GND = "GND"
SIZE = 1.27


def _k(p):
    return (round(p[0], 3), round(p[1], 3))


class DrawError(Exception):
    pass


class Page:
    def __init__(self, sheet, paper="A3", title="", global_nets=frozenset(), rails=frozenset(), lib=None):
        self.sheet = sheet
        self.paper = paper
        self.title = title or sheet.name
        self.global_nets = set(global_nets)
        self.rails = set(rails) | {GND}
        self.lib = lib                                      # the emitter module (symbol_pins, units_of ...)
        self.parts = {}
        for p in sheet.parts:           # a multi-unit part may appear once per unit: merge them
            if p.ref in self.parts:
                q = self.parts[p.ref]
                q.pins = {**q.pins, **p.pins}
                q.units = sorted(set(lib.placed_units(q)) | set(lib.placed_units(p)))
            else:
                self.parts[p.ref] = copy.copy(p)
        self.placed = {}            # (ref, unit) -> dict(x, y, rot, fields)
        self.wires = []             # [((x1, y1), (x2, y2))]
        self.names = []             # [(net, x, y, angle)]   label / global label (kind chosen from net scope)
        self.powers = []            # [(net, x, y)]
        self.flags = []             # [(net, x, y)]          PWR_FLAG pin point
        self.ncs = []               # [(x, y)]
        self.texts = []             # [dict(text, x, y, size, bold, hj, vj)]
        self.rects = []             # [dict(x0, y0, x1, y1, width, dash)]
        self.lines = []             # graphic polylines [(pts, width)]
        self.junctions = []
        fr, tb = geom.frame(paper)
        self.flag_area = (snap(fr[0] + 7.62, 2.54), snap(fr[3] - 7.62, 2.54), 180.0)   # x, y, width of the PWR_FLAG strip
        self._pins = {}

    # ---- symbol queries ---------------------------------------------------------------------------
    def pins_of(self, ref):
        if ref not in self._pins:
            p = self.parts[ref]
            us = self.lib.placed_units(p)
            self._pins[ref] = {num: (nm, t, x, y, a, u) for num, nm, t, x, y, a, u, _h
                               in self.lib.symbol_pins(p.lib_id) if u in (0, *us)}
        return self._pins[ref]

    def _unit_of(self, ref, num):
        u = self.pins_of(ref)[num][5]
        if u == 0:
            u = min(uu for (r, uu) in self.placed if r == ref)
        return u

    def P(self, ref, num):
        """Schematic point of a pin."""
        nm, t, px, py, a, u = self.pins_of(ref)[str(num)]
        u = self._unit_of(ref, str(num))
        s = self.placed.get((ref, u))
        if s is None:
            raise DrawError(f"{ref} unit {u} not placed (pin {num})")
        return to_sch(s["x"], s["y"], s["rot"], px, py, s["mirror"])

    def out(self, ref, num):
        """Outward unit vector of a pin (away from the body)."""
        nm, t, px, py, a, u = self.pins_of(ref)[str(num)]
        s = self.placed[(ref, self._unit_of(ref, str(num)))]
        dx, dy = dir_vec((180 - a if s["mirror"] else a) + s["rot"])
        return -dx, -dy

    def net(self, ref, num):
        return self.parts[ref].pins[str(num)]

    def pins_on(self, ref, net):
        return sorted((n for n, v in self.parts[ref].pins.items() if v == net), key=lambda n: self.P(ref, n)[1])

    def body(self, ref, unit=None):
        """Schematic box of a placed unit's graphics."""
        unit = unit or min(u for (r, u) in self.placed if r == ref)
        s = self.placed[(ref, unit)]
        return geom.place_box(self.lib.body_box(self.parts[ref].lib_id, unit), s["x"], s["y"], s["rot"],
                              s["mirror"])

    # ---- placement --------------------------------------------------------------------------------
    def place(self, ref, x, y, rot=0, unit=None, fields="auto", mirror=False):
        p = self.parts[ref]
        us = self.lib.placed_units(p)
        unit = unit or us[0]
        if unit not in us:
            raise DrawError(f"{ref}: unit {unit} not on this sheet")
        if not (on_grid(x) and on_grid(y)):
            raise DrawError(f"{ref} at ({x}, {y}) is off the 50 mil grid")
        if mirror and rot % 360:
            raise DrawError(f"{ref}: mirror only supported unrotated")
        self.placed[(ref, unit)] = dict(x=round(x, 4), y=round(y, 4), rot=rot % 360, fields=fields, mirror=mirror)
        return self

    def place_pin(self, ref, num, at, rot=0, unit=None, fields="auto", mirror=False):
        """Place a symbol so that pin `num` lands on point `at`."""
        nm, t, px, py, a, u = self.pins_of(ref)[str(num)]
        dx, dy = to_sch(0, 0, rot, px, py, mirror)
        return self.place(ref, round(at[0] - dx, 4), round(at[1] - dy, 4), rot, unit or (u or None), fields, mirror)

    # ---- drawing ----------------------------------------------------------------------------------
    def _pt(self, p):
        if isinstance(p[0], str):
            return self.P(*p)
        return (round(p[0], 4), round(p[1], 4))

    def wire(self, *pts, first="h"):
        """Orthogonal polyline through points (x, y) or (ref, pin). A diagonal step becomes an L,
        horizontal-first (first="h") or vertical-first (first="v")."""
        pts = [self._pt(p) for p in pts]
        path = [pts[0]]
        for b in pts[1:]:
            a = path[-1]
            if abs(a[0] - b[0]) > 1e-6 and abs(a[1] - b[1]) > 1e-6:
                path.append((b[0], a[1]) if first == "h" else (a[0], b[1]))
            path.append(b)
        for a, b in zip(path, path[1:]):
            if _k(a) == _k(b):
                continue
            for v in (*a, *b):
                if not on_grid(v):
                    raise DrawError(f"wire {a}->{b} off grid")
            self.wires.append((a, b))
        return path[-1]

    def power(self, net, at):
        at = self._pt(at)
        if net not in self.rails:
            raise DrawError(f"power symbol for non-rail net {net}")
        self.powers.append((net, *at))
        return at

    def label(self, net, at, angle=None):
        """Label whose text runs in direction `angle` (0 right, 180 left, 90 up, 270 down)."""
        at = self._pt(at)
        self.names.append((net, at[0], at[1], 0 if angle is None else angle % 360))
        return at

    def nc(self, at):
        self.ncs.append(self._pt(at))

    def flag(self, net, at):
        self.flags.append((net, *self._pt(at)))

    def stub(self, ref, num, length=2.54, end=None, angle=None):
        """Wire straight out of a pin; end = 'label' | 'power' | None. Returns the far end."""
        a = self.P(ref, num)
        dx, dy = self.out(ref, num)
        b = (round(a[0] + dx * length, 4), round(a[1] + dy * length, 4))
        if length:
            self.wire(a, b)
        net = self.net(ref, num)
        if end == "label":
            ang = {(1, 0): 0, (-1, 0): 180, (0, -1): 90, (0, 1): 270}[(dx, dy)]
            self.label(net, b, ang if angle is None else angle)
        elif end == "power":
            self.power(net, b)
        return b

    def text(self, s, x, y, size=SIZE, bold=False, width=None, hj="left", pitch=None):
        """Note text, top-left anchored; wrapped to `width` mm. Returns the y below the last line."""
        lines = []
        for para in s.split("\n"):
            if width:
                n = max(8, int(width / (geom.CHAR_W * size)))
                lines += textwrap.wrap(para, n) or [""]
            else:
                lines.append(para)
        pitch = pitch or round(size * 1.6, 2)
        for i, ln in enumerate(lines):
            if ln:
                self.texts.append(dict(text=ln, x=x, y=round(y + i * pitch, 4), size=size, bold=bold, hj=hj,
                                       vj="top"))
        return round(y + len(lines) * pitch, 4)

    def box(self, x0, y0, x1, y1, title=None, size=1.8):
        self.rects.append(dict(x0=x0, y0=y0, x1=x1, y1=y1))
        if title:
            self.texts.append(dict(text=title, x=x0 + 1.27, y=y0 + 1.27, size=size, bold=True, hj="left",
                                   vj="top"))

    def line(self, *pts, width=0.3):
        self.lines.append(([self._pt(p) for p in pts], width))

    # ---- helpers for common shapes ----------------------------------------------------------------
    def shunt(self, ref, x, y_top, rot=0, top=None, bottom=None, fields="right"):
        """Vertical 2-pin part whose upper pin sits on (x, y_top); the lower pin gets its net's power
        symbol (GND) if it is a rail. Returns (top_pt, bottom_pt)."""
        p = self.parts[ref]
        # choose the rotation that puts the requested net on top
        if top is not None and p.pins["1"] != top and p.pins["2"] == top:
            rot = 180
        self.place_pin(ref, "1" if rot == 0 else "2", (x, y_top), rot, fields=fields)
        lo = "2" if rot == 0 else "1"
        b = self.P(ref, lo)
        if self.net(ref, lo) in self.rails and bottom != "none":
            if self.net(ref, lo) == GND:
                self.power(GND, b)
        return (x, y_top), b

    def series(self, ref, a, rot=None, fields="split"):
        """Horizontal 2-pin part with its left pin on point a; the pin nets decide rot 90/270 when the
        caller passes the left-hand net in `rot` as a string."""
        a = self._pt(a)
        if isinstance(rot, str):
            rot = 90 if self.net(ref, "1") == rot else 270
        rot = 90 if rot is None else rot
        left = "1" if rot == 90 else "2"
        self.place_pin(ref, left, a, rot, fields=fields)
        right = "2" if left == "1" else "1"
        return self.P(ref, left), self.P(ref, right)

    # ---- completion + verification ----------------------------------------------------------------
    def _all_pins(self):
        out = []
        for (ref, u), s in self.placed.items():
            seen = set()
            for num, (nm, t, px, py, a, pu) in self.pins_of(ref).items():
                if pu not in (0, u):
                    continue
                pt = to_sch(s["x"], s["y"], s["rot"], px, py, s["mirror"])
                stacked = _k(pt) in seen
                seen.add(_k(pt))
                out.append((ref, num, u, pt, stacked))
        return out

    def _touched(self):
        pts = set()
        for a, b in self.wires:
            pts.add(_k(a)), pts.add(_k(b))
        for n, x, y, *_ in self.names:
            pts.add(_k((x, y)))
        for n, x, y in self.powers + self.flags:
            pts.add(_k((x, y)))
        for p in self.ncs:
            pts.add(_k(p))
        return pts

    def _on_wire(self, pt):
        for a, b in self.wires:
            if _between(pt, a, b):
                return True
        return False

    def flag_strip(self):
        """PWR_FLAGs not drawn by the sheet: a tidy row of  rail-symbol -- flag  pairs."""
        done = {f[0] for f in self.flags}
        todo = [n for n in self.sheet.power_flags if n not in done]
        if not todo:
            return
        x0, y, w = self.flag_area
        x = x0
        self.text("ERC power flags (rails driven from another sheet or a passive source):", x0, y - 8.89,
                  size=1.0)
        for net in todo:
            step = snap(max(geom.text_w(net), 5.0) + 7.62, 2.54)
            if x + step > x0 + w:
                x, y = x0, y + 7.62
            self.power(net, (x, y))
            self.wire((x, y), (x + 3.81, y))
            self.flag(net, (x + 3.81, y))
            x += step

    def autocomplete(self):
        """Give every open pin a stub + power symbol / label, or a no-connect flag."""
        touched = self._touched()
        allpins = self._all_pins()
        count = {}
        for ref, num, u, pt, st in allpins:
            count[_k(pt)] = count.get(_k(pt), 0) + (0 if st else 1)
        for ref, num, u, pt, stacked in allpins:
            if stacked or _k(pt) in touched or count[_k(pt)] > 1 or self._on_wire(pt):
                continue
            net = self.net(ref, num)
            if net == "NC":
                self.nc(pt)
                continue
            dx, dy = self.out(ref, num)
            if net in self.rails:
                if net == GND and (dx, dy) == (0, 1) or net != GND and (dx, dy) == (0, -1):
                    self.power(net, pt)
                elif dy == 0:
                    self.power(net, self.stub(ref, num, 2.54))
                else:
                    self.stub(ref, num, 2.54, end="label")
            else:
                self.stub(ref, num, 2.54, end="label")
            touched.add(_k(pt))

    def _split_wires(self):
        pts = set()
        for a, b in self.wires:
            pts.add(_k(a)), pts.add(_k(b))
        for ref, num, u, pt, st in self._all_pins():
            pts.add(_k(pt))
        for n, x, y, *_ in self.names:
            pts.add(_k((x, y)))
        for n, x, y in self.powers + self.flags:
            pts.add(_k((x, y)))
        out = []
        seen = set()
        for a, b in self.wires:
            inner = sorted((p for p in pts if _between(p, a, b)),
                           key=lambda p: abs(p[0] - a[0]) + abs(p[1] - a[1]))
            chain = [_k(a), *inner, _k(b)]
            for p, q in zip(chain, chain[1:]):
                key = tuple(sorted((p, q)))
                if key in seen:
                    raise DrawError(f"wire {p}->{q} drawn twice / overlapping")
                seen.add(key)
                out.append((p, q))
        # collinear overlaps (partially overlapping wires) are drawing bugs
        hs = {}
        for p, q in out:
            if p[1] == q[1]:
                hs.setdefault(("h", p[1]), []).append(tuple(sorted((p[0], q[0]))))
            else:
                hs.setdefault(("v", p[0]), []).append(tuple(sorted((p[1], q[1]))))
        for k, segs in hs.items():
            segs.sort()
            for (a0, a1), (b0, b1) in zip(segs, segs[1:]):
                if b0 < a1 - 1e-6:
                    raise DrawError(f"overlapping wires on {k}: {a0}-{a1} and {b0}-{b1}")
        self.wires = out

    def _groups(self):
        parent = {}

        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a, b):
            parent[find(a)] = find(b)

        for a, b in self.wires:
            union(_k(a), _k(b))
        items = {}
        for ref, num, u, pt, st in self._all_pins():
            items.setdefault(_k(pt), []).append(("pin", ref, num))
        for n, x, y, *_ in self.names:
            items.setdefault(_k((x, y)), []).append(("name", n))
        for n, x, y in self.powers:
            items.setdefault(_k((x, y)), []).append(("name", n))
        for n, x, y in self.flags:
            items.setdefault(_k((x, y)), []).append(("flag", n))
        for p in self.ncs:
            items.setdefault(_k(p), []).append(("nc",))
        groups = {}
        for p, its in items.items():
            groups.setdefault(find(p), {"pts": set(), "items": []})
        for p in list(parent):
            groups.setdefault(find(p), {"pts": set(), "items": []})
        for p in set(parent) | set(items):
            g = groups[find(p)]
            g["pts"].add(p)
            g["items"] += items.get(p, [])
        return list(groups.values())

    def _autoname(self, g, net):
        segs = [(a, b) for a, b in self.wires if _k(a) in g["pts"]]
        hs = [s for s in segs if s[0][1] == s[1][1]]
        if hs:
            a, b = max(hs, key=lambda s: abs(s[0][0] - s[1][0]))
            x0, x1 = sorted((a[0], b[0]))
            w = geom.text_w(net) + 1.0
            x = snap(x0 + 1.27) if x1 - x0 >= w + 2.54 else x0
            self.names.append((net, x, a[1], 0))
            return
        vs = [s for s in segs if s[0][0] == s[1][0]]
        if vs:
            a, b = max(vs, key=lambda s: abs(s[0][1] - s[1][1]))
            y1 = max(a[1], b[1])
            self.names.append((net, a[0], snap(y1 - 1.27), 90))
            return
        raise DrawError(f"cannot name net {net}: pins joined without a wire")

    def verify(self):
        """Drawing connectivity == declared model (per sheet). Raises DrawError with the first problems."""
        errs = []
        for p in self.sheet.parts:
            for u in self.lib.placed_units(p):
                if (p.ref, u) not in self.placed:
                    errs.append(f"{p.ref} unit {u} not placed")
        if errs:
            raise DrawError("; ".join(errs[:10]))
        self._split_wires()
        named = False
        for _round in range(2):
            errs = []
            groups = self._groups()
            for g in groups:
                pins = [i for i in g["items"] if i[0] == "pin"]
                nets = {self.net(r, n) for _k_, r, n in pins}
                names = {i[1] for i in g["items"] if i[0] in ("name", "flag")}
                ncs = [i for i in g["items"] if i[0] == "nc"]
                where = sorted(g["pts"])[0]
                if ncs:
                    if nets != {"NC"} or len(pins) != 1 or names or len(g["pts"]) > 1:
                        errs.append(f"no-connect at {where} touches {pins} {names}")
                    continue
                if "NC" in nets:
                    errs.append(f"NC pin {pins} at {where} has no no-connect flag")
                    continue
                if len(nets) > 1:
                    errs.append(f"short at {where}: {sorted(nets)} {pins[:6]}")
                    continue
                if not pins and not any(i[0] == "flag" for i in g["items"]):
                    errs.append(f"dangling {names or 'wire'} at {where}")
                    continue
                net = next(iter(nets)) if nets else next(iter(names))
                if names - {net}:
                    errs.append(f"names {sorted(names)} on net {net} at {where}")
                if not names:
                    if _round == 0:
                        self._autoname(g, net)
                        named = True
                    else:
                        errs.append(f"unnamed group of {net} at {where}")
            if not named:
                break
            named = False
            self._split_wires()
        # every wire end must land on something (no dangling ends)
        ends = {}
        for a, b in self.wires:
            for p in (a, b):
                ends[_k(p)] = ends.get(_k(p), 0) + 1
        things = {_k(pt) for *_r, pt, st in self._all_pins()}
        things |= {_k((x, y)) for n, x, y, *_ in self.names}
        things |= {_k((x, y)) for n, x, y in self.powers + self.flags}
        for p, c in ends.items():
            if c == 1 and p not in things:
                errs.append(f"dangling wire end at {p}")
        if errs:
            raise DrawError(f"{self.sheet.name}: " + "; ".join(errs[:12]))
        # junction dots: three or more wire ends / pins meeting
        pinpts = {}
        for *_r, pt, st in self._all_pins():
            if not st:
                pinpts[_k(pt)] = pinpts.get(_k(pt), 0) + 1
        self.junctions = sorted(p for p in set(ends) if ends[p] + pinpts.get(p, 0) >= 3)

    def finish(self):
        self.flag_strip()
        self.autocomplete()
        self.verify()
        return self


def _between(p, a, b):
    """p strictly inside orthogonal segment a-b."""
    p, a, b = _k(p), _k(a), _k(b)
    if a[1] == b[1] == p[1]:
        return min(a[0], b[0]) < p[0] < max(a[0], b[0])
    if a[0] == b[0] == p[0]:
        return min(a[1], b[1]) < p[1] < max(a[1], b[1])
    return False
