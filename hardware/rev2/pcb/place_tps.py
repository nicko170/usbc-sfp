#!/usr/bin/env python3
"""Place the bring-up test points (MIT): each TP pad goes on the bottom side next to copper of its own net.

  place_tps.py BOARD            BOARD = a board built --upto zones (has the fan-out and plane vias)

For every test point (except the lane-3 pads fixed by pcb/routes.yaml) the nearest spot to a pad / via of its
net is taken that keeps 0.25 mm from all other bottom copper and through vias, 2.3 mm from other test points
and 0.8 mm from the board edge; rail test points sit on a via of their rail where one is free. The result
replaces the TP rows in pcb/placement.yaml (review the diff; the build itself never moves parts).
"""
import math
import re
import sys
from pathlib import Path

import numpy as np
import pcbnew
from scipy import ndimage

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb")]
from pcbgeom import H, W, to_board  # noqa: E402

G = 0.05
NX, NY = int(W / G) + 1, int(H / G) + 1
FIXED = {"TP301", "TP302", "TP303", "TP304"}
PAD_R, CLR, PITCH, EDGE = 0.5, 0.25, 2.3, 0.8
BGA = (46.4, 4.0, 55.7, 14.3)       # no test pads under the ball field (escape routing)


def disk(arr, x, y, r, val):
    x0, x1 = max(0, int((x - r) / G)), min(NX - 1, int((x + r) / G) + 1)
    y0, y1 = max(0, int((y - r) / G)), min(NY - 1, int((y + r) / G) + 1)
    if x1 < x0 or y1 < y0:
        return
    yy, xx = np.mgrid[y0:y1 + 1, x0:x1 + 1]
    arr[y0:y1 + 1, x0:x1 + 1][(xx * G - x) ** 2 + (yy * G - y) ** 2 <= r * r] = val


def main(path):
    board = pcbnew.LoadBoard(path)
    ids = {}
    nid = lambda n: ids.setdefault(n, len(ids) + 1)                                   # noqa: E731
    bcu = np.zeros((NY, NX), np.int32)
    spots = {}                                    # net -> [(x, y)] own copper to sit next to
    tps = {}
    for t in board.GetTracks():
        n = t.GetNetname()
        if t.GetClass() == "PCB_VIA":
            x, y = to_board(t.GetPosition())
            disk(bcu, x, y, pcbnew.ToMM(t.GetWidth(pcbnew.B_Cu)) / 2, nid(n))
            spots.setdefault(n, []).append((x, y, 0))
        elif t.GetLayerName() == "B.Cu":
            a, b = to_board(t.GetStart()), to_board(t.GetEnd())
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            for i in range(int(L / (G / 2)) + 2):
                f = min(1.0, i * (G / 2) / L) if L else 0
                disk(bcu, a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, pcbnew.ToMM(t.GetWidth()) / 2, nid(n))
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if ref.startswith("TP") and ref not in FIXED:
            tps[ref] = fp.Pads()[0].GetNetname()
            continue
        for p in fp.Pads():
            n = p.GetNetname() or f"~{ref}{p.GetNumber()}"
            bb = p.GetBoundingBox()
            x0, y0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
            x1, y1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
            if p.GetDrillSize().x > 0 or p.IsOnLayer(pcbnew.B_Cu):
                bcu[max(0, int(y0 / G)):int(y1 / G) + 2, max(0, int(x0 / G)):int(x1 / G) + 2] = nid(n)
            elif ref != "U1":
                x, y = to_board(p.GetPosition())
                spots.setdefault(n, []).append((x, y, 1))
    ys, xs = np.mgrid[0:NY, 0:NX]
    inside = (xs * G > EDGE) & (xs * G < W - EDGE) & (ys * G > EDGE) & (ys * G < H - EDGE)
    inside &= ~((xs * G > BGA[0]) & (xs * G < BGA[2]) & (ys * G > BGA[1]) & (ys * G < BGA[3]))
    bb = board.FindFootprintByReference("U601").GetBoundingBox(False, False)        # nor under the QFN's pin escapes
    qx0, qy0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
    qx1, qy1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
    inside &= ~((xs * G > qx0 - 1.5) & (xs * G < qx1 + 1.5) & (ys * G > qy0 - 1.5) & (ys * G < qy1 + 1.5))
    step = 5                                       # candidate lattice 0.25 mm
    cand = np.zeros((NY, NX), bool)
    cand[::step, ::step] = True
    placed = {}
    taken = np.zeros((NY, NX), bool)
    for fp in board.GetFootprints():              # courtyards of the other bottom-side parts (Tag-Connect, lane-3 pads)
        if fp.IsFlipped() and fp.GetReference() not in tps:
            bb = fp.GetCourtyard(pcbnew.B_CrtYd).BBox()
            x0, y0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
            x1, y1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
            m = 1.1
            taken[max(0, int((y0 - m) / G)):int((y1 + m) / G) + 2, max(0, int((x0 - m) / G)):int((x1 + m) / G) + 2] = True
    order = sorted(tps, key=lambda r: (len(spots.get(tps[r], [])), r))
    for ref in order:
        net = tps[ref]
        own = ids.get(net, -1)
        free = ndimage.distance_transform_edt((bcu == 0) | (bcu == own)) * G >= PAD_R + CLR
        ok = free & inside & cand & ~taken
        sp = spots.get(net, [])
        if not sp or not ok.any():
            raise SystemExit(f"{ref} ({net}): no spot")
        cy, cx = np.nonzero(ok)
        px, py = cx * G, cy * G
        # distance to own copper; a via is preferred over a top-side pad (which still needs a via)
        d = np.min([np.hypot(px - x, py - y) + 0.6 * k for x, y, k in sp], axis=0)
        i = int(np.argmin(d))
        x, y = round(float(px[i]), 2), round(float(py[i]), 2)
        placed[ref] = (x, y, round(float(d[i]), 2))
        disk(taken, x, y, PITCH, True)
        disk(bcu, x, y, PAD_R, nid(net))
    src = (HW / "pcb" / "placement.yaml").read_text().split("\n")
    out = []
    for line in src:
        m = re.match(r"  (TP\d+):", line)
        if m and m.group(1) in placed:
            x, y, d = placed[m.group(1)]
            line = f"  {m.group(1)}: [{x}, {y}, 0.0, B]   # {tps[m.group(1)]}"
        out.append(line)
    (HW / "pcb" / "placement.yaml").write_text("\n".join(out))
    far = {r: v for r, v in placed.items() if v[2] > 3.0}
    print(f"placed {len(placed)} test points; farther than 3 mm from their net: {far}")


if __name__ == "__main__":
    main(sys.argv[1])
