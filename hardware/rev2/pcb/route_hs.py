"""Explicit high-speed routing from pcb/routes.yaml (MIT).

Every high-speed pair (USB SS, SFP+ TD/RD, lane-3 loopback, REFCLK0) is laid from reviewable waypoint
data, never by an autorouter. A pair's `path` is a list of steps, applied in order to its two legs P and N:

  {layer: L, p: [[x,y]..], n: [[x,y]..]}    explicit points for either leg (first point of a leg = its pad)
  {layer: L, c: [[x,y]..], side: L|R, gap}  coupled centreline: P is offset to the Left/Right of travel by
                                            (w+gap)/2, N to the other side (miter joints); gap defaults to
                                            the class gap from scripts/impedance.GEOMETRY
  {via: pn|p|n, stitch: [[x,y]..]}          via at the current end of the leg(s) (layer change), plus GND
                                            stitching vias (owner rule: a return via at every layer change)
  {jump: {p: [x,y], n: [x,y]}, p_net, n_net} through a series part (AC cap, 0R): no copper; optional
                                            new net names after the part. `bridge: true`: flow-through ESD
                                            (TPD4E05U06 NC pins carry the line, TI SLVSBO7O layout): straight
                                            copper under the body from pad to pad
  {vip: pn}                                 via-in-pad at the leg end (connector pads reached from L6)
  `tune: true` on a straight 2-point `c` step: intra-pair skew is removed there by 45-degree bumps on the
  shorter leg, pointing away from its partner (the pair is laid once, measured, then laid for real)

Top-level `power:` / `escapes:` are plain tracks {net, layer, width, pts} with optional vias at their ends
(`via_start` / `via_end`: true = 0.6/0.3 mm, s = via-in-pad size); `escapes:` are the FPGA balls whose way out of
the ball field is fixed by hand (listed in `u1_balls` so pcb/fanout.py leaves them alone).
Top-level `dogbones:` move power balls that sit on a high-speed escape lane off the lane: F.Cu stub from
the ball to an interior via (pcb/fanout.py skips their via-in-pad).
Tracks and vias are locked (Freerouting leaves them alone; Task 15 checks they are untouched).
"""
import math
import sys
from pathlib import Path

import pcbnew
import yaml

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb"), str(HW / "scripts")]
import impedance  # noqa: E402
from pcbgeom import LAYER, track, via  # noqa: E402

YAML = HW / "pcb" / "routes.yaml"
DOGBONE_W = 0.09


def load(path=YAML):
    return yaml.safe_load(Path(path).read_text())


def offset_polyline(pts, d):
    """Offset a polyline by d (positive = left of travel, KiCad y-down screen), mitred joints."""
    out = []
    n = len(pts)
    for i in range(n):
        if i == 0:
            dx, dy = pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]
            L = math.hypot(dx, dy)
            nx, ny = dy / L, -dx / L
            out.append((pts[0][0] + d * nx, pts[0][1] + d * ny))
            continue
        ax, ay = pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]
        la = math.hypot(ax, ay)
        n1 = (ay / la, -ax / la)
        if i == n - 1:
            out.append((pts[i][0] + d * n1[0], pts[i][1] + d * n1[1]))
            continue
        bx, by = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
        lb = math.hypot(bx, by)
        n2 = (by / lb, -bx / lb)
        mx, my = n1[0] + n2[0], n1[1] + n2[1]
        lm = math.hypot(mx, my)
        mx, my = mx / lm, my / lm
        k = d / (mx * n1[0] + my * n1[1])
        out.append((pts[i][0] + k * mx, pts[i][1] + k * my))
    return out


def octify(pts, bend="do"):
    """make a polyline octilinear: a segment off the 0/45/90-degree directions becomes a 45-degree piece plus
    an orthogonal piece (bend "do": diagonal first, "od": orthogonal first)"""
    out = [tuple(pts[0])]
    for b in pts[1:]:
        a = out[-1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        ax, ay = abs(dx), abs(dy)
        d = min(ax, ay)
        if d > 0.004 and abs(ax - ay) > 0.004:
            sx, sy = math.copysign(d, dx), math.copysign(d, dy)
            m = (a[0] + sx, a[1] + sy) if bend == "do" else (b[0] - sx, b[1] - sy)
            out.append((round(m[0], 5), round(m[1], 5)))
        out.append(tuple(b))
    return out


class Leg:
    def __init__(self, net):
        self.net = net
        self.pos = None
        self.layer = None
        self.free_layer = False     # True right after a via: next layer step may switch
        self.vias = 0
        self.length = 0.0


BUMP_H, BUMP_TOP, BUMP_GAP, BUMP_MARGIN = 0.4, 0.1, 0.15, 0.15


def bumps(a, b, outward, extra):
    """polyline a -> b with 45-degree bumps of height <= BUMP_H toward `outward`, adding `extra` mm"""
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    per = 2 * BUMP_H * (math.sqrt(2) - 1)
    k = max(1, math.ceil(extra / per - 1e-9))
    h = extra / (k * 2 * (math.sqrt(2) - 1))
    pitch = 2 * h + BUMP_TOP + BUMP_GAP
    kmax = max(1, int((L - 2 * BUMP_MARGIN + BUMP_GAP) / (2 * BUMP_H + BUMP_TOP + BUMP_GAP)))
    if k > kmax:                         # run too short: add what fits, the residue shows in check_hs
        print(f"route_hs: tune run {L:.2f} mm fits {kmax} bumps, {extra - kmax * per:.3f} mm skew left")
        k, h = kmax, BUMP_H
        pitch = 2 * h + BUMP_TOP + BUMP_GAP
    s0 = (L - (k * pitch - BUMP_GAP)) / 2
    out = []
    for i in range(k):
        s = s0 + i * pitch
        for t, o in ((s, 0), (s + h, h), (s + h + BUMP_TOP, h), (s + 2 * h + BUMP_TOP, 0)):
            out.append((a[0] + ux * t + outward[0] * o, a[1] + uy * t + outward[1] * o))
    return out + [b]


def find_net(board, name):
    """exact name, else the unique net whose last path component equals name"""
    if board.FindNet(name):
        return name
    hits = [n for n in board.GetNetsByName().keys() if str(n).split("/")[-1] == name]
    hits = [str(h) for h in hits]
    if len(hits) != 1:
        raise KeyError(f"net {name}: {hits}")
    return hits[0]


def lay_pair(board, name, spec, report, tune=None, dry=False):
    """tune: {"leg": "p"|"n", "extra": mm} adds that much length to one leg in the `tune` steps"""
    g = impedance.GEOMETRY[spec["class"]]
    w = g["width_mm"]
    legs = {"p": Leg(find_net(board, spec["p"])), "n": Leg(find_net(board, spec["n"]))}
    made = []
    tune_steps = [i for i, st in enumerate(spec["path"]) if st.get("tune")]
    tune_left = dict(tune or {})

    def add_points(k, layer, pts, bend="do"):
        leg = legs[k]
        pts = [tuple(map(float, p)) for p in pts]
        if leg.pos is not None and pts:
            pts = octify([leg.pos] + pts, bend)[1:]
        elif pts:
            pts = octify(pts, bend)
        if leg.pos is None:
            leg.pos, leg.layer = pts[0], layer
            pts = pts[1:]
        if leg.layer != layer:
            if not leg.free_layer:
                raise ValueError(f"{name}.{k}: layer change {leg.layer}->{layer} without a via")
            leg.layer = layer
        leg.free_layer = False
        if pts:
            seq = [leg.pos] + pts
            leg.length += sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(seq, seq[1:]))
            if not dry:
                made.extend(track(board, leg.net, layer, seq, w, locked=True))
            leg.pos = pts[-1]

    for i, st in enumerate(spec["path"]):
        if "c" in st:
            gap = st.get("gap", g["gap_mm"])
            d = (w + gap) / 2
            sgn = 1 if st["side"] == "L" else -1
            c = octify([tuple(map(float, p)) for p in st["c"]], st.get("cbend", "do"))
            # consecutive coupled steps (a tuned straight between two bends) share mitred joints: offset the
            # run with its neighbours' adjoining points, then drop them again
            def nb(j, first):
                o = spec["path"][j] if 0 <= j < len(spec["path"]) else {}
                if "c" not in o or o["layer"] != st["layer"] or o["side"] != st["side"] or \
                        o.get("gap", g["gap_mm"]) != gap:
                    return []
                oc = octify([tuple(map(float, p)) for p in o["c"]], o.get("cbend", "do"))
                e, q = (oc[-1], oc[-2]) if first else (oc[0], oc[1])
                me = c[0] if first else c[-1]
                return [q] if math.hypot(e[0] - me[0], e[1] - me[1]) < 1e-6 else []
            pre, post = nb(i - 1, True), nb(i + 1, False)
            ext = pre + c + post
            off = {k: offset_polyline(ext, s_ * d)[len(pre):len(ext) - len(post)] for k, s_ in (("p", sgn), ("n", -sgn))}
            if i in tune_steps and tune_left.get("extra", 0) > 1e-3:
                k = tune_left["leg"]
                a, b = off[k]
                L = math.hypot(b[0] - a[0], b[1] - a[1])
                ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
                s_ = (sgn if k == "p" else -sgn)            # +1: leg on the left of travel
                outward = (uy * s_, -ux * s_)
                cap = 2 * (math.sqrt(2) - 1) * BUMP_H * max(0, int((L - 2 * BUMP_MARGIN + BUMP_GAP) /
                                                               (2 * BUMP_H + BUMP_TOP + BUMP_GAP)))
                take = tune_left["extra"] if i == tune_steps[-1] else min(tune_left["extra"], cap)
                if take > 1e-3:
                    off[k] = [a] + bumps(a, b, outward, take)
                    tune_left["extra"] -= take
            add_points("p", st["layer"], off["p"], st.get("bend_p", st.get("bend", "do")))
            add_points("n", st["layer"], off["n"], st.get("bend_n", st.get("bend", "do")))
        elif "layer" in st:
            for k in ("p", "n"):
                if k in st:
                    add_points(k, st["layer"], st[k], st.get(f"bend_{k}", st.get("bend", "do")))
        elif "via" in st or "vip" in st:
            for k in st.get("via") or st.get("vip"):
                leg = legs[k]
                if not dry:
                    made.append(via(board, leg.net, *leg.pos, locked=True))
                leg.vias += 1
                leg.free_layer = True
            for s in st.get("stitch") or []:
                if not dry:
                    made.append(via(board, "GND", *s, locked=True))
        elif "jump" in st:
            for k in ("p", "n"):
                if st.get("bridge"):            # flow-through part: the line continues under the body
                    add_points(k, legs[k].layer, [st["jump"][k]], st.get("bend", "do"))
                legs[k].pos = tuple(map(float, st["jump"][k]))
                if st.get(f"{k}_net"):
                    legs[k].net = find_net(board, st[f"{k}_net"])
        else:
            raise ValueError(f"{name}: unknown step {st}")
    report[name] = {"vias": {k: legs[k].vias for k in legs}, "length": {k: round(legs[k].length, 4) for k in legs}}
    return made


def dogbones(board, spec, fps):
    u1 = fps["U1"]
    for db in spec.get("dogbones") or []:
        pad = next(p for p in u1.Pads() if p.GetNumber() == db["ball"])
        from pcbgeom import to_board
        x, y = to_board(pad.GetPosition())
        track(board, pad.GetNetname(), "F.Cu", [(x, y), tuple(db["to"])], DOGBONE_W, locked=True)
        via(board, pad.GetNetname(), *db["to"], locked=True)


def apply(board, fps, path=YAML):
    spec = load(path)
    report = {}
    dogbones(board, spec, fps)
    for pw in (spec.get("power") or []) + (spec.get("escapes") or []):
        track(board, pw["net"], pw["layer"], [tuple(q) for q in pw["pts"]], pw["width"], locked=True)
        for key, q in (("via_start", pw["pts"][0]), ("via_end", pw["pts"][-1])):
            if pw.get(key) == "s":                   # via-in-pad size (ball, 0402 pad)
                via(board, pw["net"], *q, locked=True)
            elif pw.get(key):
                via(board, pw["net"], *q, d=0.6, drill=0.3, locked=True)
        for q in pw.get("vias") or []:
            via(board, pw["net"], *q, d=0.6, drill=0.3, locked=True)
    import cells
    import place
    import yaml as _yaml
    cells.lay_tracks(board, _yaml.safe_load(place.YAML.read_text()))
    for name, p in spec["pairs"].items():
        lay_pair(board, name, p, report, dry=True)
        lp, ln = report[name]["length"]["p"], report[name]["length"]["n"]
        tune = None
        if any(st.get("tune") for st in p["path"]) and abs(lp - ln) > 0.005:
            tune = {"leg": "n" if lp > ln else "p", "extra": abs(lp - ln)}
        lay_pair(board, name, p, report, tune=tune)
    return report


def hs_balls(path=YAML):
    """U1 balls owned by routes.yaml (pairs + dogbones): fanout.py leaves them alone."""
    spec = load(path)
    return set(spec.get("u1_balls") or []) | {d["ball"] for d in spec.get("dogbones") or []}


def locked_nets(board, path=YAML):
    """hs_nets plus the nets of the hand-made ball escapes: copper pcb/cleanup.py must not trim"""
    return hs_nets(board, path, escapes=True)


def hs_nets(board, path=YAML, escapes=False):
    """nets with copper laid by this module (pairs incl. the nets behind their series parts, power strips):
    pcb/cleanup.py never trims their locked copper (dogbones of plane / low-speed balls stay trimmable)"""
    spec = load(path)
    names = {pw["net"] for pw in (spec.get("power") or []) + (spec.get("escapes") or [] if escapes else [])}
    for p in spec["pairs"].values():
        names |= {p["p"], p["n"]}
        for st in p["path"]:
            names |= {st[k] for k in ("p_net", "n_net") if st.get(k)}
    return {find_net(board, n) for n in names}
