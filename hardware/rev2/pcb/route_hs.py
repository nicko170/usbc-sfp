"""Explicit high-speed routing from pcb/routes.yaml (MIT).

Every high-speed pair (USB SS, SFP+ TD/RD, lane-3 loopback, REFCLK0) is laid from reviewable waypoint
data, never by an autorouter. A pair's `path` is a list of steps, applied in order to its two legs P and N:

  {layer: L, p: [[x,y]..], n: [[x,y]..]}    explicit points for either leg (first point of a leg = its pad)
  {layer: L, c: [[x,y]..], side: L|R, gap}  coupled centreline: P is offset to the Left/Right of travel by
                                            (w+gap)/2, N to the other side (miter joints); gap defaults to
                                            the class gap from scripts/impedance.GEOMETRY
  {via: pn|p|n, stitch: [[x,y]..]}          via at the current end of the leg(s) (layer change), plus GND
                                            stitching vias (owner rule: a return via at every layer change)
  {jump: {p: [x,y], n: [x,y]}, p_net, n_net} through a series part (AC cap, ESD, 0R): no copper; optional
                                            new net names after the part
  {vip: pn}                                 via-in-pad at the leg end (connector pads reached from L6)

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
from geom import LAYER, track, via  # noqa: E402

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


class Leg:
    def __init__(self, net):
        self.net = net
        self.pos = None
        self.layer = None
        self.free_layer = False     # True right after a via: next layer step may switch
        self.vias = 0


def find_net(board, name):
    """exact name, else the unique net whose last path component equals name"""
    if board.FindNet(name):
        return name
    hits = [n for n in board.GetNetsByName().keys() if str(n).split("/")[-1] == name]
    hits = [str(h) for h in hits]
    if len(hits) != 1:
        raise KeyError(f"net {name}: {hits}")
    return hits[0]


def lay_pair(board, name, spec, report):
    g = impedance.GEOMETRY[spec["class"]]
    w = g["width_mm"]
    legs = {"p": Leg(find_net(board, spec["p"])), "n": Leg(find_net(board, spec["n"]))}
    made = []

    def add_points(k, layer, pts):
        leg = legs[k]
        pts = [tuple(map(float, p)) for p in pts]
        if leg.pos is None:
            leg.pos, leg.layer = pts[0], layer
            pts = pts[1:]
        if leg.layer != layer:
            if not leg.free_layer:
                raise ValueError(f"{name}.{k}: layer change {leg.layer}->{layer} without a via")
            leg.layer = layer
        leg.free_layer = False
        if pts:
            made.extend(track(board, leg.net, layer, [leg.pos] + pts, w, locked=True))
            leg.pos = pts[-1]

    for st in spec["path"]:
        if "c" in st:
            gap = st.get("gap", g["gap_mm"])
            d = (w + gap) / 2
            sgn = 1 if st["side"] == "L" else -1
            c = [tuple(map(float, p)) for p in st["c"]]
            add_points("p", st["layer"], offset_polyline(c, sgn * d))
            add_points("n", st["layer"], offset_polyline(c, -sgn * d))
        elif "layer" in st:
            for k in ("p", "n"):
                if k in st:
                    add_points(k, st["layer"], st[k])
        elif "via" in st or "vip" in st:
            for k in st.get("via") or st.get("vip"):
                leg = legs[k]
                made.append(via(board, leg.net, *leg.pos, locked=True))
                leg.vias += 1
                leg.free_layer = True
            for s in st.get("stitch") or []:
                made.append(via(board, "GND", *s, locked=True))
        elif "jump" in st:
            for k in ("p", "n"):
                legs[k].pos = tuple(map(float, st["jump"][k]))
                if st.get(f"{k}_net"):
                    legs[k].net = find_net(board, st[f"{k}_net"])
        else:
            raise ValueError(f"{name}: unknown step {st}")
    report[name] = {k: legs[k].vias for k in legs}
    return made


def dogbones(board, spec, fps):
    u1 = fps["U1"]
    for db in spec.get("dogbones") or []:
        pad = next(p for p in u1.Pads() if p.GetNumber() == db["ball"])
        from geom import to_board
        x, y = to_board(pad.GetPosition())
        track(board, pad.GetNetname(), "F.Cu", [(x, y), tuple(db["to"])], DOGBONE_W, locked=True)
        via(board, pad.GetNetname(), *db["to"], locked=True)


def apply(board, fps, path=YAML):
    spec = load(path)
    report = {}
    dogbones(board, spec, fps)
    for name, p in spec["pairs"].items():
        lay_pair(board, name, p, report)
    return report


def hs_balls(path=YAML):
    """U1 balls owned by routes.yaml (pairs + dogbones): fanout.py leaves them alone."""
    spec = load(path)
    return set(spec.get("u1_balls") or []) | {d["ball"] for d in spec.get("dogbones") or []}
