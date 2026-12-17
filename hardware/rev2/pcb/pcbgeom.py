"""Small pcbnew helpers (named pcbgeom: sch/geom.py is a different module on the same test path) shared by the layout stages (MIT).

Board coordinates: mm, origin at the board's top-left corner, x right, y down. ORIGIN is where that
corner sits on the KiCad page.
"""
import math

import pcbnew

ORIGIN = (100.0, 100.0)
W, H = 80.0, 42.0

LAYER = {"F.Cu": pcbnew.F_Cu, "In1.Cu": pcbnew.In1_Cu, "In2.Cu": pcbnew.In2_Cu, "In3.Cu": pcbnew.In3_Cu,
         "In4.Cu": pcbnew.In4_Cu, "B.Cu": pcbnew.B_Cu}
LNAME = {v: k for k, v in LAYER.items()}

VIA_D, VIA_DRILL = 0.25, 0.15          # JLC 6L minimum, via-in-pad (POFV)


def mm(v):
    return pcbnew.FromMM(v)


def pt(x, y):
    """board mm -> KiCad VECTOR2I"""
    return pcbnew.VECTOR2I(mm(ORIGIN[0] + x), mm(ORIGIN[1] + y))


def to_board(v):
    return (pcbnew.ToMM(v.x) - ORIGIN[0], pcbnew.ToMM(v.y) - ORIGIN[1])


def net(board, name):
    n = board.FindNet(name)
    if n is None:
        raise KeyError(f"net {name} not on board")
    return n


def track(board, netname, layer, pts, width, locked=False):
    out = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if abs(x0 - x1) < 1e-6 and abs(y0 - y1) < 1e-6:
            continue
        t = pcbnew.PCB_TRACK(board)
        t.SetStart(pt(x0, y0))
        t.SetEnd(pt(x1, y1))
        t.SetWidth(mm(width))
        t.SetLayer(LAYER[layer])
        t.SetNet(net(board, netname))
        t.SetLocked(locked)
        board.Add(t)
        out.append(t)
    return out


def via(board, netname, x, y, d=VIA_D, drill=VIA_DRILL, locked=False):
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(pt(x, y))
    v.SetWidth(mm(d))
    v.SetDrill(mm(drill))
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    v.SetNet(net(board, netname))
    v.SetLocked(locked)
    board.Add(v)
    return v


def rot(x, y, deg):
    """rotate a footprint-local vector the way KiCad does (positive = CCW on screen, y down)."""
    a = math.radians(deg)
    return (x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a))


def pad_xy(fp, number):
    """board-mm centre of a pad (first match)."""
    for p in fp.Pads():
        if p.GetNumber() == number:
            return to_board(p.GetPosition())
    raise KeyError(f"{fp.GetReference()} has no pad {number}")


def pads(fp, number):
    return [p for p in fp.Pads() if p.GetNumber() == number]
