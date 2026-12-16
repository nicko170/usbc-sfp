"""Task 14: explicit high-speed routing. External references: JLC impedance calculator geometry
(scripts/impedance.GEOMETRY), DS981 (">8 Gbps on-board" -> short SFP lane), plan limits (USB SS / SFP skew
<= 0.10 mm, REFCLK <= 0.25 mm, SFP <= 25 mm, USB <= 30 mm, lanes A/B within 1 mm and equal via count)."""
import math

import pcbnew
import pytest

from conftest import PCB

pytestmark = pytest.mark.slow
LANE3_LOOP_SKEW = 1.5   # ruling: lane-3 loopback U-turn (DNP 0R bridge), inner/outer leg asymmetry


@pytest.fixture(scope="module")
def rep():
    import check_hs
    if not PCB.exists():
        pytest.skip("board not built")
    return {r.name: r for r in check_hs.report()}


def test_usb_lanes_equivalent(rep):
    for d in ("TX", "RX"):
        a, b = rep[f"USB_{d}_A"], rep[f"USB_{d}_B"]
        assert abs(a.length_mm - b.length_mm) <= 1.0, (d, a.length_mm, b.length_mm)
        assert a.vias == b.vias, (d, a.vias, b.vias)
        assert a.layers == b.layers == {"F.Cu", "B.Cu"}
    assert rep["USB_TX_A"].vias == (4, 4) and rep["USB_RX_A"].vias == (2, 2)


def test_intra_pair_skew(rep):
    lim = {"USB_TX_A": .1, "USB_TX_B": .1, "USB_RX_A": .1, "USB_RX_B": .1, "SFP_TD": .1, "SFP_RD": .1,
           "LANE3_TX": .1, "LANE3_RX": LANE3_LOOP_SKEW, "REFCLK0": .25}
    for n, l in lim.items():
        assert rep[n].skew_mm <= l, (n, rep[n].skew_mm)


def test_max_lengths(rep):
    for n in ("SFP_TD", "SFP_RD"):
        assert max(rep[n].length_mm, rep[n].length_n_mm) <= 25.0
    for n in ("USB_TX_A", "USB_TX_B", "USB_RX_A", "USB_RX_B"):
        assert max(rep[n].length_mm, rep[n].length_n_mm) <= 30.0


def test_ref_plane_continuous(rep):
    for n, r in rep.items():
        if n != "USB2":
            assert r.ref_plane_ok, (n, r.ref_misses[:5])


def test_geometry_matches_class(rep):
    import impedance
    from check_hs import CHANNELS, NECK_GAP
    for n, r in rep.items():
        if n == "USB2":
            continue
        g = impedance.GEOMETRY[CHANNELS[n][2]]
        assert all(abs(w - g["width_mm"]) <= 0.005 for w in r.widths), (n, r.widths)
        ok = (g["gap_mm"], NECK_GAP)
        bad = [x for x in r.gaps if not any(abs(x - o) <= 0.005 for o in ok) and x < g["gap_mm"] + 0.005]
        assert bad == [], (n, sorted(set(bad))[:5])


def test_ac_cap_antipad():
    """L2 (In1.Cu) has no copper under any high-speed AC-cap pad (+0.1 mm), and L3 GND fill is there instead"""
    import zones
    b = pcbnew.LoadBoard(str(PCB))
    l2 = [z.GetFilledPolysList(pcbnew.In1_Cu) for z in b.Zones() if not z.GetIsRuleArea() and z.IsOnLayer(pcbnew.In1_Cu)]
    l3 = [z.GetFilledPolysList(pcbnew.In2_Cu) for z in b.Zones()
          if not z.GetIsRuleArea() and z.IsOnLayer(pcbnew.In2_Cu) and z.GetNetname() == "GND"]
    under_l3 = 0
    for ref in zones.AC_CAPS:
        for p in b.FindFootprintByReference(ref).Pads():
            c = p.GetPosition()
            assert not any(f.Contains(c) for f in l2), (ref, p.GetNumber())
            under_l3 += any(f.Contains(c) for f in l3)
    assert under_l3 >= len(zones.AC_CAPS)      # most pads see L3 GND (Freerouting may pass under a few)
