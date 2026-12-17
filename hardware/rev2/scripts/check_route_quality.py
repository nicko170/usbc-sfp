#!/usr/bin/env python3
"""Routing-quality checks independent of the router (MIT); geometry from the saved .kicad_pcb only.

  angles()    every track segment lies at 0 / 45 / 90 degrees (tolerance 0.5 degree; segments shorter than
              0.08 mm are joints, not directions), and no two segments of a net meet in an acute corner (a 45-degree
              branch off a straight trunk is a T-junction, not a corner)
  detours()   per low-speed net: routed length / half-perimeter of its pads' bounding box (a lower bound of
              the rectilinear Steiner tree for 2-3 pads; above that the larger of it and 2/3 of the rectilinear
              spanning tree, which bounds the Steiner tree from below)
  islands()   connected copper areas of each GND pour (filled polygons): count and the smallest area
  vias()      via count per class
"""
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
PCB = HW / "opensfp_rev2.kicad_pcb"
ANGLE_TOL_DEG, SHORT_MM = 0.5, 0.08
DETOUR_MAX = 1.5
# justified exceptions (net -> (limit, reason)); everything else must stay within DETOUR_MAX
DETOUR_EXCEPTIONS = {
    "RP_1V1": (1.75, "RP2040 core rail: DVDD pins on two sides of the QFN plus VREG_VOUT and their capacitors; the "
                     "tree has to go round the exposed pad, the bounding-box estimate cuts straight through it"),
}
# a pour island below this is a sliver: with 0.3 mm stitching vias it cannot hold a via plus its annulus and
# 0.2 mm of copper around it (0.7 x 0.7 mm), so it would float or hang on one neck
ISLAND_MIN_MM2 = 0.5


def _mm(v):
    return pcbnew.ToMM(v)


def segments(board):
    for t in board.GetTracks():
        if t.GetClass() == "PCB_TRACK":
            yield t


def angles(board):
    """[(net, layer, x, y, angle)] of segments off the octilinear directions"""
    bad = []
    for t in segments(board):
        dx, dy = _mm(t.GetEnd().x - t.GetStart().x), _mm(t.GetEnd().y - t.GetStart().y)
        if math.hypot(dx, dy) < SHORT_MM:
            continue
        a = math.degrees(math.atan2(dy, dx)) % 45.0
        if min(a, 45.0 - a) > ANGLE_TOL_DEG:
            bad.append((t.GetNetname(), t.GetLayerName(), round(_mm(t.GetStart().x) - 100, 2),
                        round(_mm(t.GetStart().y) - 100, 2), round(math.degrees(math.atan2(dy, dx)), 1)))
    return bad


def acute(board):
    """[(net, layer, x, y)] where two segments of a net meet end-to-end at less than 90 degrees"""
    ends = defaultdict(list)
    for t in segments(board):
        s, e = t.GetStart(), t.GetEnd()
        if _mm(math.hypot(e.x - s.x, e.y - s.y)) < SHORT_MM:
            continue
        ends[(t.GetNetCode(), t.GetLayer(), s.x, s.y)].append((e.x - s.x, e.y - s.y))
        ends[(t.GetNetCode(), t.GetLayer(), e.x, e.y)].append((s.x - e.x, s.y - e.y))
    bad = []
    for (net, layer, x, y), vs in ends.items():
        def cos(a, b):
            return (a[0] * b[0] + a[1] * b[1]) / (math.hypot(*a) * math.hypot(*b))
        # a branch leaving a straight trunk (T-junction: the trunk is broken at the joint so that every junction
        # is end-to-end) is not a corner: only joints without a straight-through pair are judged
        if any(cos(vs[i], vs[j]) < -0.999 for i in range(len(vs)) for j in range(i)):
            continue
        for i in range(len(vs)):
            for j in range(i):
                c = cos(vs[i], vs[j])
                if 0.05 < c < 0.999:        # between 0 and 90 degrees apart (a doubled-back stub is caught by DRC)
                    bad.append((net, pcbnew.LayerName(layer), round(_mm(x) - 100, 2), round(_mm(y) - 100, 2)))
    return bad


def detours(board, skip=()):
    """net -> (routed mm, estimate mm, ratio) for nets with unlocked (router) copper only"""
    length, locked = Counter(), set()
    for t in segments(board):
        length[t.GetNetname()] += _mm(t.GetLength())
        if t.IsLocked():
            locked.add(t.GetNetname())
    pads = defaultdict(list)
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname():
                pads[p.GetNetname()].append((_mm(p.GetPosition().x), _mm(p.GetPosition().y)))
    out = {}
    for net, L in length.items():
        if net in locked or net in skip or len(pads[net]) < 2:
            continue
        xs, ys = zip(*pads[net])
        est = (max(xs) - min(xs)) + (max(ys) - min(ys))
        if len(pads[net]) > 3:                       # many pads: 2/3 of the spanning tree is the Steiner lower bound
            pts, tree, mst = list(pads[net]), [pads[net][0]], 0.0
            rest = pts[1:]
            while rest:
                d, q = min((min(abs(q[0] - t[0]) + abs(q[1] - t[1]) for t in tree), q) for q in rest)
                mst += d
                tree.append(q)
                rest.remove(q)
            est = max(est, mst * 2 / 3)
        if est > 2.0:
            out[net] = (round(L, 2), round(est, 2), round(L / est, 2))
    return out


def detour_violations(d):
    """nets over DETOUR_MAX (or over their documented exception limit)"""
    return {n: v for n, v in d.items() if v[2] > DETOUR_EXCEPTIONS.get(n.rsplit("/", 1)[-1], (DETOUR_MAX,))[0]}


def islands(board):
    """zone name -> (number of filled islands, smallest area mm2) for the GND pours"""
    out = {}
    for z in board.Zones():
        if z.GetIsRuleArea() or z.GetNetname() != "GND" or z.GetZoneName().startswith("$teardrop"):
            continue
        for layer in z.GetLayerSet().Seq():
            ps = z.GetFilledPolysList(layer)
            areas = [ps.Outline(i).Area() / 1e12 for i in range(ps.OutlineCount())]
            if areas:
                out[f"{z.GetZoneName()}"] = (len(areas), round(min(areas), 3))
    return out


def vias(board):
    c = Counter()
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            c["locked (fan-out / HS)" if t.IsLocked() else "router"] += 1
    return dict(c)


def main(path=PCB):
    b = pcbnew.LoadBoard(str(path))
    a, ac, d, isl = angles(b), acute(b), detours(b), islands(b)
    print(f"non-octilinear segments: {len(a)}  {a[:5]}")
    print(f"acute joints: {len(ac)}  {ac[:5]}")
    over = detour_violations(d)
    print(f"detour > {DETOUR_MAX}: {len(over)} of {len(d)} nets; worst {sorted(over.items(), key=lambda kv: -kv[1][2])[:8]}")
    print(f"GND pour islands (count, smallest mm2): {isl}")
    print(f"vias: {vias(b)}")
    return 1 if a or ac else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else PCB))
