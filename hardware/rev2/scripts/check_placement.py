#!/usr/bin/env python3
"""Placement checks independent of the placer (MIT): decoupling distance to the FPGA balls of the same
net, oscillator distance to their clock balls, edge connector datum/mating direction, single-sided
assembly and the SFP cage keep-out. Geometry comes from the saved .kicad_pcb only."""
import math
import sys
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
PCB = HW / "opensfp_rev2.kicad_pcb"
sys.path[:0] = [str(HW / "pcb")]

# footprint-local mating direction (unit vector pointing out of the mating face) and the name of the
# footprint's own PCB-edge datum line (User.Drawings), per the manufacturer drawings (lib/README.md):
#   USB-C  Molex SD-105450-001: receptacle mouth toward +y, PCB edge line y = +4.33
#   SFP+   TE 2007194 / SFF-8431: cage mouth toward -x, datum X (PCB edge) x = -41.6
EDGE_PARTS = {"J401": ((0.0, 1.0), "y", 4.33), "J502": ((-1.0, 0.0), "x", -41.6)}
# The host connector's card slot faces the cage mouth (same origin as the cage, Molex 74441 / SFF-8431);
# contacts 1-10 (VeeT..VeeR row) on the mouth side, 11-20 at the rear (lib/README, KiCad stock layout).
SLOT_PARTS = {"J501": (-1.0, 0.0)}
DECAP_MAX_MM = 6.5          # cap pad centre to the nearest same-net FPGA ball. Single-sided ruling: caps ring the
                            # BGA courtyard (IPC +1 mm), so ring 0 is >= 2.3 mm away; the cage (x-) and the SerDes
                            # escapes (y+) leave two free sides, so the far balls see ~6 mm
OSC_MAX_MM = 10.0
# SerDes analog rails: their balls sit on the SerDes (escape) side, which carries the lane breakouts, so
# single-sided placement puts their caps at the nearest free perimeter spot, fed by the plane under the BGA
SERDES_DECAP_MAX_MM = 8.0
SERDES_RAILS = ("0V9_AQ", "0V9_TQ", "1V8_SDS")
B_ONLY_PREFIX = ("TP", "J601", "J602", "H")


def load(path=PCB):
    return pcbnew.LoadBoard(str(path))


def mmxy(v):
    return pcbnew.ToMM(v.x), pcbnew.ToMM(v.y)


def fp_dir(fp, local):
    a = math.radians(fp.GetOrientationDegrees())
    x, y = local
    return (x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a))


def edge_box(board):
    bb = board.GetBoardEdgesBoundingBox()
    return [pcbnew.ToMM(bb.GetLeft()), pcbnew.ToMM(bb.GetTop()), pcbnew.ToMM(bb.GetRight()), pcbnew.ToMM(bb.GetBottom())]


def decap_distances(board):
    u1 = board.FindFootprintByReference("U1")
    balls = {}
    for p in u1.Pads():
        balls.setdefault(p.GetNetname(), []).append(mmxy(p.GetPosition()))
    out = {}
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if not ref.startswith("C") or fp.GetValue() != "100n":
            continue
        for p in fp.Pads():
            n = p.GetNetname()
            if n in balls and n != "GND" and n.startswith(("0V9", "1V8", "1V2", "3V3", "VEFUSE")):
                x, y = mmxy(p.GetPosition())
                out[ref] = (n, min(math.hypot(x - bx, y - by) for bx, by in balls[n]))
    return out


def osc_distances(board):
    u1 = board.FindFootprintByReference("U1")
    ball = {p.GetNumber(): mmxy(p.GetPosition()) for p in u1.Pads()}
    res = {}
    for osc, balls in (("Y301", ("A7", "A8")), ("Y303", ("N9",))):
        o = mmxy(board.FindFootprintByReference(osc).GetPosition())
        res[osc] = max(math.hypot(o[0] - ball[b][0], o[1] - ball[b][1]) for b in balls)
    return res


def edge_checks(board):
    """-> list of problems (empty = pass)"""
    errs = []
    x0, y0, x1, y1 = edge_box(board)
    for ref, (vec, axis, datum) in EDGE_PARTS.items():
        fp = board.FindFootprintByReference(ref)
        d = fp_dir(fp, vec)
        o = mmxy(fp.GetPosition())
        # datum line position in board coords
        dx, dy = fp_dir(fp, (datum, 0.0) if axis == "x" else (0.0, datum))
        line = (o[0] + dx, o[1] + dy)
        # the edge the mouth faces
        if abs(d[0]) > 0.9:
            edge = x1 if d[0] > 0 else x0
            err = abs(line[0] - edge)
        else:
            edge = y1 if d[1] > 0 else y0
            err = abs(line[1] - edge)
        if err > 0.1:
            errs.append(f"{ref}: PCB-edge datum {err:.3f} mm off the board edge it faces")
        # every pad must lie inside the board, behind the datum (mouth outward)
        for p in fp.Pads():
            px, py = mmxy(p.GetPosition())
            if (px - line[0]) * d[0] + (py - line[1]) * d[1] > 0.01:
                errs.append(f"{ref}: pad {p.GetNumber()} beyond the PCB-edge datum (mouth would face inward)")
                break
    for ref, vec in SLOT_PARTS.items():
        fp = board.FindFootprintByReference(ref)
        d = fp_dir(fp, vec)
        cage = fp_dir(board.FindFootprintByReference("J502"), EDGE_PARTS["J502"][0])
        if d[0] * cage[0] + d[1] * cage[1] < 0.99:
            errs.append(f"{ref}: card slot does not face the cage mouth")
        pads = {p.GetNumber(): mmxy(p.GetPosition()) for p in fp.Pads() if p.GetNumber()}
        front = sum((pads[str(i)][0] * d[0] + pads[str(i)][1] * d[1]) for i in range(1, 11)) / 10
        rear = sum((pads[str(i)][0] * d[0] + pads[str(i)][1] * d[1]) for i in range(11, 21)) / 10
        if front <= rear:
            errs.append(f"{ref}: contacts 1-10 are not on the cage-mouth side")
    return errs


def side_checks(board):
    errs = []
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if fp.IsFlipped() and not ref.startswith(B_ONLY_PREFIX):
            errs.append(f"{ref} on B.Cu (single-sided assembly ruling)")
    cage = board.FindFootprintByReference("J502").GetCourtyard(pcbnew.F_CrtYd).BBox()
    for fp in board.GetFootprints():
        if fp.GetReference() in ("J501", "J502") or fp.IsFlipped():
            continue
        cy = fp.GetCourtyard(pcbnew.F_CrtYd)
        if cy.OutlineCount() and cy.BBox().Intersects(cage):
            errs.append(f"{fp.GetReference()} inside the SFP cage keep-out")
    return errs


if __name__ == "__main__":
    b = load()
    dd = decap_distances(b)
    worst = sorted(dd.items(), key=lambda kv: -kv[1][1])[:8]
    print("decaps:", len(dd), "worst:", [(r, n, round(d, 2)) for r, (n, d) in worst])
    print("osc:", {k: round(v, 2) for k, v in osc_distances(b).items()})
    print("edges:", edge_checks(b) or "ok")
    print("sides:", side_checks(b) or "ok")
