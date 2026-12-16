"""Planes and pours (Task 15, MIT). Stackup JLC06161H-3313 (docs/stackup.md):

  L2 In1.Cu  GND, solid (reference for every L1 high-speed segment)
  L3 In2.Cu  signals (BGA escapes, Freerouting) + GND fill
  L4 In3.Cu  power: 0V9_CORE plane over the FPGA and its feed from the core regulator's 0R link (R126),
             0V9_AQ strip under ball row A to its decoupling row, GND fill elsewhere
  L5 In4.Cu  GND, solid (reference for every L6 high-speed segment)
  L1/L6      GND fill after routing (F.Cu under the SFP cage is chassis GND only)

In1/In3/In4 are marked as plane ("power") layers, so Freerouting routes signals on L1/L3/L6 only and
reaches GND / CORE / AQ through vias. Pads join zones solidly (reflow), THT pads (cage, USB shell) with
thermal spokes so they can be hand-soldered (owner rule: relief only where it helps soldering).
"""
import sys
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb")]
from geom import H, LAYER, W, mm, net, pt  # noqa: E402

EDGE_IN = 0.3            # JLC copper-to-edge (DRU)
ZONE_CLR = 0.2
MIN_W = 0.15

# L4 power regions (board mm polygons); priority: higher wins where they overlap
CORE = [(40.4, 0.4), (66.9, 0.4), (66.9, 7.3), (62.6, 7.3), (62.6, 11.6), (60.3, 11.6), (60.3, 19.0),
        (44.6, 19.0), (44.6, 25.2), (40.4, 25.2)]
AQ = [(47.9, 12.12), (54.05, 12.12), (54.05, 15.15), (59.7, 15.15), (59.7, 17.6), (53.4, 17.6), (53.4, 14.0),
      (47.9, 14.0)]


def _zone(board, netname, layer, poly, prio=0, name=None):
    z = pcbnew.ZONE(board)
    z.SetLayer(LAYER[layer])
    z.SetNet(net(board, netname))
    ol = z.Outline()
    ol.NewOutline()
    for x, y in poly:
        ol.Append(pt(x, y))
    z.SetAssignedPriority(prio)
    z.SetLocalClearance(mm(ZONE_CLR))
    z.SetMinThickness(mm(MIN_W))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THT_THERMAL)
    z.SetThermalReliefGap(mm(0.25))
    z.SetThermalReliefSpokeWidth(mm(0.3))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    if name:
        z.SetZoneName(name)
    board.Add(z)
    return z


# High-speed AC-coupling caps (0402 pads 0.56 x 0.62 on 0.14/0.125 mm traces): L2 is voided under each
# pad (+0.1 mm) so the pad's excess capacitance sees the L3 GND fill 0.66 mm down instead of L2 0.1 mm down
# (TI SPRAAR7 "High-Speed Interface Layout Guidelines", sec. 5, AC-coupling capacitors: "a void in the
# reference plane underneath the capacitor pads"). tests/test_hs.py::test_ac_cap_antipad checks it.
AC_CAPS = ["C301", "C302", "C303", "C304", "C305", "C306", "C307", "C308", "C309", "C310"]
AC_VOID_MARGIN = 0.1


def ac_cap_voids(board, fps):
    from geom import to_board
    for ref in AC_CAPS:
        for p in fps[ref].Pads():
            bb = p.GetBoundingBox()
            x0, y0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
            x1, y1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
            m = AC_VOID_MARGIN
            z = pcbnew.ZONE(board)
            z.SetIsRuleArea(True)
            z.SetDoNotAllowCopperPour(True)
            z.SetDoNotAllowTracks(False)
            z.SetDoNotAllowVias(False)
            z.SetDoNotAllowPads(False)
            z.SetDoNotAllowFootprints(False)
            z.SetLayer(pcbnew.In1_Cu)
            z.SetZoneName(f"ACVOID_{ref}_{p.GetNumber()}")
            ol = z.Outline()
            ol.NewOutline()
            for x, y in ((x0 - m, y0 - m), (x1 + m, y0 - m), (x1 + m, y1 + m), (x0 - m, y1 + m)):
                ol.Append(pt(x, y))
            board.Add(z)


def board_rect(inset=EDGE_IN):
    return [(inset, inset), (W - inset, inset), (W - inset, H - inset), (inset, H - inset)]


def planes(board):
    for lid in (pcbnew.In1_Cu, pcbnew.In3_Cu, pcbnew.In4_Cu):
        board.SetLayerType(lid, pcbnew.LT_POWER)
    _zone(board, "GND", "In1.Cu", board_rect(), 0, "L2_GND")
    _zone(board, "GND", "In4.Cu", board_rect(), 0, "L5_GND")
    _zone(board, "0V9_CORE", "In3.Cu", CORE, 2, "L4_0V9_CORE")
    _zone(board, "0V9_AQ", "In3.Cu", AQ, 3, "L4_0V9_AQ")


def pours(board):
    # L4 GND fill is added after routing: Specctra has no zone priority, so Freerouting must only see the
    # CORE / AQ planes on In3
    _zone(board, "GND", "In3.Cu", board_rect(), 0, "L4_GND")
    for layer in ("F.Cu", "In2.Cu", "B.Cu"):
        _zone(board, "GND", layer, board_rect(), 0, f"{layer}_GND")


def apply(board, fps):
    planes(board)
    ac_cap_voids(board, fps)
