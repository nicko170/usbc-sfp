"""Planes and pours (Task 15, MIT). Stackup JLC06161H-3313 (docs/stackup.md):

  L2 In1.Cu  GND, solid (reference for every L1 high-speed segment)
  L3 In2.Cu  signals (BGA escapes, Freerouting) + GND fill
  L4 In3.Cu  power: 0V9_CORE plane over the FPGA and its feed from the core regulator's 0R link (R126),
             0V9_AQ strip under ball row A to its decoupling row, VBUS strip from the USB-C filter to the
             inrush switch, GND fill elsewhere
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
ZONE_CLR = 0.2           # signal-layer GND pours
MIN_W = 0.15
# inner planes: the DRC rules set the real antipads (hole-to-copper 0.2 mm outside the BGA, 0.1 mm + 0.075 mm
# copper inside it); a 0.2 mm zone clearance would void the whole plane under the 0.5 mm-pitch ball field
# (0.65 mm antipads at 0.5 mm pitch) and cut every CORE ball off its plane
PLANE_CLR = 0.075         # = the DRU's BGA_FANOUT copper clearance; outside it the DRU rules dominate
PLANE_MIN_W = 0.08        # webs between 0.5 mm-pitch vias: 0.5 - 2 x (0.125 + 0.075) = 0.1 mm
# BGA_FANOUT rule area: ball field + 0.65 mm, so it encloses the ring-0 dog-bone vias (0.5 mm out, r 0.125). Outside
# the area a plane keeps 0.2 mm from a via hole (0.15 mm antipad gap), which at 0.5 mm pitch merges into a wall:
# the dog-bone column east of U1 cut the L4 CORE feed arm off the ball field. The router keeps the strict rules
# up to its own (smaller) BGA box, so only the plane antipads use the fan-out values around that ring.
BGA_MARGIN = 0.65

# L4 power regions (board mm polygons); priority: higher wins where they overlap
# CORE is kept compact (ball field, its decap pockets and the feed arm to R105/R126) so that L4 around the
# BGA stays free for routing; L4 GND fill takes the rest
CORE = [(46.9, 0.9), (50.2, 0.9), (50.2, 5.1), (55.1, 5.1), (55.1, 5.6), (62.5, 5.6), (62.5, 4.1), (64.9, 4.1),
        (64.9, 7.4), (55.1, 7.4), (55.1, 14.0), (55.4, 14.0), (55.4, 18.4), (42.6, 18.4), (42.6, 25.2),
        (40.4, 25.2), (40.4, 14.0), (46.9, 14.0)]
# AQ's decap leg starts at x 55.45 so the CORE decaps C131/C128 (x 53.95/54.95) stay on the CORE plane
AQ = [(47.9, 12.12), (57.5, 12.12), (57.5, 15.15), (59.7, 15.15), (59.7, 17.6), (55.45, 17.6), (55.45, 14.0),
      (47.9, 14.0)]
# VBUS (<= 1.03 A, docs/power.md) from the USB-C side (FB401 / C401 / C402, east riser) to the inrush switch U101
# and D101 (west riser) across the board: a 2.6 mm strip under the routing south of the CORE west arm (which ends
# at y 25.2). An outer-layer 0.35 mm trunk did not fit through the routing (Task 15 router residue); on 0.5 oz
# inner copper IPC-2221B needs ~1.5 mm for 1 A at 10 C, so the strip has margin for its via antipads.
VBUS = [(23.6, 19.0), (29.6, 19.0), (29.6, 25.8), (75.2, 25.8), (75.2, 21.0), (79.4, 21.0), (79.4, 28.4),
        (23.6, 28.4)]
# (net, polygon, priority) of the L4 power polygons; the router reaches them through vias (pcb/gridroute.py)
L4_PLANES = [("0V9_CORE", CORE, 2), ("0V9_AQ", AQ, 3), ("VBUS", VBUS, 1)]


def _zone(board, netname, layer, poly, prio=0, name=None, clr=ZONE_CLR, min_w=MIN_W):
    z = pcbnew.ZONE(board)
    z.SetLayer(LAYER[layer])
    z.SetNet(net(board, netname))
    ol = z.Outline()
    ol.NewOutline()
    for x, y in poly:
        ol.Append(pt(x, y))
    z.SetAssignedPriority(prio)
    z.SetLocalClearance(mm(clr))
    z.SetMinThickness(mm(min_w))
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
    pl = dict(clr=PLANE_CLR, min_w=PLANE_MIN_W)
    _zone(board, "GND", "In1.Cu", board_rect(), 0, "L2_GND", **pl)
    _zone(board, "GND", "In4.Cu", board_rect(), 0, "L5_GND", **pl)
    for netname, poly, prio in L4_PLANES:
        _zone(board, netname, "In3.Cu", poly, prio, f"L4_{netname}", **pl)


def pours(board):
    # L4 GND fill is added after routing: Specctra has no zone priority, so Freerouting must only see the
    # CORE / AQ planes on In3
    _zone(board, "GND", "In3.Cu", board_rect(), 0, "L4_GND", clr=PLANE_CLR, min_w=PLANE_MIN_W)
    for layer in ("F.Cu", "In2.Cu", "B.Cu"):
        _zone(board, "GND", layer, board_rect(), 0, f"{layer}_GND")


def bga_area(board, fps):
    """the rule area the .kicad_dru's BGA_FANOUT rules refer to (JLC: 3 mil and 0.1 mm hole clearance in BGA
    fan-outs); it restricts nothing itself"""
    from geom import to_board
    xs, ys = zip(*(to_board(p.GetPosition()) for p in fps["U1"].Pads()))
    m = BGA_MARGIN
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    for f in (z.SetDoNotAllowCopperPour, z.SetDoNotAllowTracks, z.SetDoNotAllowVias, z.SetDoNotAllowPads,
              z.SetDoNotAllowFootprints):
        f(False)
    z.SetLayerSet(pcbnew.LSET.AllCuMask())
    z.SetZoneName("BGA_FANOUT")
    ol = z.Outline()
    ol.NewOutline()
    for x, y in ((min(xs) - m, min(ys) - m), (max(xs) + m, min(ys) - m), (max(xs) + m, max(ys) + m),
                 (min(xs) - m, max(ys) + m)):
        ol.Append(pt(x, y))
    board.Add(z)


def apply(board, fps):
    planes(board)
    bga_area(board, fps)
    ac_cap_voids(board, fps)
