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
from pcbgeom import H, LAYER, W, mm, net, pt  # noqa: E402

EDGE_IN = 0.3            # JLC copper-to-edge (DRU)
ZONE_CLR = 0.2           # signal-layer GND pours
MIN_W = 0.15
# inner planes: JLC "inner layer via hole to copper 0.2 mm" (DRU hole_clearance, no BGA exception) sets the
# antipads: 0.55 mm circles round 0.15 mm holes. At 0.5 mm pitch two neighbouring vias close the gap between
# them, so a plane crosses the ball field only through via-free ball sites (0.45 mm web between the vias either
# side) and diagonally between two vias (0.157 mm web); pcb/routes.yaml keeps those sites free on L4 for the core
# plane. The zone's own clearance (to tracks, pads, other planes) is 0.15 mm = the same antipad for a 0.25 mm
# via pad, well above JLC's 0.09 mm spacing.
PLANE_CLR = 0.15
PLANE_MIN_W = 0.1         # narrowest web that is kept: above JLC's 0.09 mm track, below the 0.157 mm diagonal web
# BGA_FANOUT rule area: ball field + 0.65 mm, so it encloses the ring-0 dog-bone vias (0.5 mm out, r 0.125). The
# .kicad_dru only relaxes outer-layer track width / spacing inside it (JLC: 3 mil in BGA fan-outs); every hole
# rule is the same inside and outside.
BGA_MARGIN = 0.65

# L4 power regions (board mm polygons, non-overlapping: the layer is a planar partition, GND fill between)
#   0V9_CORE  ball field, its decap pockets (north, east arm, south) and a 6 mm arm south to the core buck's
#             rail link (R117) at (42-46, 32): ~20 mm, 6 mm wide, 0.5 oz -> ~3 mOhm. Into the ball field: from the
#             south pocket up a corridor west of the field (x 46.3 - 47.0, outside the ring-0 dog-bone column)
#             and through the west door (via-free sites C14 / D14 -> E13 / E14 -> F12 - F14, >= 0.45 mm of copper
#             between the antipads) into the empty 8 x 8 centre, which every third-row VCC ball faces; the
#             corridor runs on to the north pocket, which meets the centre again through the north door M8.
#   0V9_AQ    strip under ball row A (from A12 east: A13 / A14 are the core plane's way to ball B13), its decap
#             row, and a tongue east to meet the AQ LDO's output
#   3V3       west block (3V3 buck R115, SFP load switch, flash, straps) -> lane south of the CORE arm's end
#             -> column up the arm's east side (SDS LDO, REFCLK0 bead) -> strip south of the SerDes decaps
#             -> finger north between FPGA and USB-C -> top strip (VCCX / VCCIO / oscillator beads, and a
#             pocket under the mode straps R201-R203)
#   1V8       band under the LDO row + riser down to the 1V8 buck's rail link (R116)
#   3V3_AON   RP2040 corner and the always-on LDO on the east edge
#   VBUS_C    USB-C VBUS contacts to the TVS and the input bead
# VBUS / VBUS_SW (1 A) run on the 1 oz bottom layer as two bands along the board edge (pcb/routes.yaml).
CORE = [(46.9, 0.9), (50.2, 0.9), (50.2, 5.1), (55.1, 5.1), (55.1, 5.6), (62.5, 5.6), (62.5, 4.1), (64.9, 4.1),
        (64.9, 7.05), (55.1, 7.05), (55.1, 11.2), (53.5, 11.2), (53.5, 12.3), (55.1, 12.3), (55.1, 14.0), (55.4, 14.0), (55.4, 18.4), (46.4, 18.4), (46.4, 34.4),
        (40.4, 34.4), (40.4, 14.0), (46.3, 14.0), (46.3, 5.1), (46.9, 5.1)]
# The notch at (53.5 - 55.1, 11.2 - 12.3) keeps the plane off ball B2: no copper path reaches it on L4 (it would be
# an island of its own), it joins the south pocket through its L6 link (pcb/routes.yaml).
# AQ's west edge steps round A13 / A14 (core plane to B13) and leaves A12 a 0.22 mm web past the RD_P crossover via.
# AQ's decap leg starts at x 55.45 so the CORE decaps C131/C128 (x 53.95/54.95) stay on the CORE plane
AQ = [(48.5, 12.12), (57.5, 12.12), (57.5, 15.15), (59.7, 15.15), (59.7, 16.4), (65.9, 16.4), (65.9, 21.0),
      (63.9, 21.0), (63.9, 17.6), (55.45, 17.6), (55.45, 14.0), (48.1, 14.0), (48.1, 13.0), (48.5, 12.6)]
P3V3 = [(6.0, 20.6), (40.2, 20.6), (40.2, 35.0), (46.55, 35.0), (46.55, 21.3), (69.8, 21.3), (69.8, 2.75),
        (62.35, 2.75), (62.35, 5.35), (59.3, 5.35), (59.3, 4.9), (56.2, 4.9), (56.2, 0.4), (73.6, 0.4), (73.6, 2.75), (71.8, 2.75),
        (71.8, 22.75), (49.6, 22.75), (49.6, 36.6), (6.0, 36.6)]
P1V8 = [(51.5, 23.0), (67.3, 23.0), (67.3, 29.2), (61.2, 29.2), (61.2, 40.0), (59.0, 40.0), (59.0, 29.2),
        (51.5, 29.2)]
AON = [(72.8, 23.6), (79.4, 23.6), (79.4, 41.4), (62.0, 41.4), (62.0, 29.4), (72.8, 29.4)]
VBUS_C = [(71.9, 9.1), (77.0, 9.1), (77.0, 17.6), (74.9, 17.6), (74.9, 21.1), (73.4, 21.1), (73.4, 12.9),
          (71.9, 12.9)]
# (net, polygon, priority) of the L4 power polygons; plane fan-out drops a via on every pad inside its region
L4_PLANES = [("0V9_CORE", CORE, 2), ("0V9_AQ", AQ, 3), ("3V3", P3V3, 1), ("1V8", P1V8, 1), ("3V3_AON", AON, 1),
             ("VBUS_C", VBUS_C, 1)]
# Top-layer pours that carry a rail between neighbouring parts (anchor = a pad of the net; board mm)
LOCAL_POURS = [
    ("F.Cu", (32.3, 21.45), [(31.7, 21.1), (33.3, 21.1), (33.3, 19.9), (36.65, 19.9), (36.65, 27.65), (33.7, 27.65),
                             (33.7, 22.75), (31.7, 22.75)]),                                  # 3V3_SFP: switch -> filters
    ("F.Cu", (39.1, 21.0), [(38.55, 18.75), (42.95, 18.75), (42.95, 19.45), (39.65, 19.45), (39.65, 22.85),
                            (38.55, 22.85)]),                                                 # 3V3_SFP_R filter output
    ("F.Cu", (39.1, 25.8), [(38.55, 23.95), (39.65, 23.95), (39.65, 24.62), (42.95, 24.62), (42.95, 25.22),
                            (41.6, 25.22), (41.6, 26.3), (39.65, 26.3), (39.65, 27.65), (38.55, 27.65)]),  # _T
    ("F.Cu", (24.92, 34.6), [(22.5, 32.4), (23.2, 32.4), (23.2, 34.1), (25.4, 34.1), (25.4, 36.8), (22.75, 36.8),
                             (22.75, 34.6), (22.5, 34.6)]),                                   # VBUS_SW at the inrush switch
    ("F.Cu", (74.1, 22.76), [(73.5, 22.35), (76.25, 22.35), (76.25, 20.2), (79.25, 20.2), (79.25, 23.2),
                             (73.5, 23.2)]),                                                  # VBUS behind the input bead
]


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
    from pcbgeom import to_board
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
    """the rule area the .kicad_dru's BGA_FANOUT rules refer to (JLC: 3 mil track / space in BGA fan-outs); it
    restricts nothing itself"""
    from pcbgeom import to_board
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


def local_pours(board):
    """top-layer rail shapes: the regulator cells' output bars (pcb/cells.py) and LOCAL_POURS; solid pad
    connections, priority above the GND pours"""
    import yaml
    import cells
    import place
    shapes = [(layer, a, poly) for layer, a, poly in LOCAL_POURS]
    for cell in yaml.safe_load(place.YAML.read_text()).get("cells") or []:
        shapes += [("F.Cu", a, poly) for kind, a, poly in cells.copper(cell) if kind == "zone"]
    for i, (layer, a, poly) in enumerate(shapes):
        z = _zone(board, cells.pad_net_at(board, *a, layer=layer), layer, poly, 5 + i, f"POUR_{i}", clr=ZONE_CLR, min_w=0.15)
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)


def apply(board, fps):
    planes(board)
    local_pours(board)
    bga_area(board, fps)
    ac_cap_voids(board, fps)
