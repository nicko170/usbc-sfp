"""Task 15: planes, power and low-speed routing. External references: KiCad DRC (unconnected items),
IPC-2221B current capacity (conservative vs IPC-2152), JLC06161H-3313 copper (outer 1 oz, inner 0.5 oz)."""
import json
import math

import pcbnew
import pytest

from conftest import HW, PCB, kicad_cli

pytestmark = pytest.mark.slow
OZ_MIL = {1: 1.378, 0.5: 0.689}
NECK_MM = 1.0


def ipc2221_amps(width_mm, oz, outer, dT=10.0):
    area = (width_mm / 0.0254) * OZ_MIL[oz]
    k = 0.048 if outer else 0.024
    return k * dT ** 0.44 * area ** 0.725


@pytest.fixture(scope="module")
def drc(tmp_path_factory):
    out = tmp_path_factory.mktemp("drc") / "drc.json"
    kicad_cli("pcb", "drc", "--severity-all", "--format", "json", "-o", out, PCB, check=False)
    return json.loads(out.read_text())


def test_unrouted_zero(drc):
    assert drc["unconnected_items"] == []


def test_hs_untouched_by_freerouting(tmp_path):
    import build_pcb
    import check_hs
    ref = build_pcb.build("hs", out=tmp_path / "hs.kicad_pcb")
    a = {r.name: (r.length_mm, r.length_n_mm, r.vias) for r in check_hs.report(ref) if r.name not in ("USB2",)}
    b = {r.name: (r.length_mm, r.length_n_mm, r.vias) for r in check_hs.report(PCB) if r.name not in ("USB2",)}
    assert a == b


@pytest.mark.parametrize("net,amps", [("3V3_SFP_T", 0.8), ("3V3_SFP_R", 0.8), ("3V3_SFP", 0.8), ("VBUS", 1.03),
                                      ("VBUS_C", 1.03), ("VBUS_SW", 1.03)])
def test_power_plane_current(net, amps):
    """narrowest track of each high-current net carries its current at <= 10 C rise (IPC-2221B; 0.8 A per SFP
    rail = SFF-8431 power class 1 1.5 W with margin; VBUS worst case from docs/power.md). Necks shorter than
    NECK_MM where a track enters a fine-pitch pad (USB-C VBUS 0.3 mm pads at 0.5 mm pitch, J501 pads) are
    exempt: a sub-mm neck sinks its heat into the pad and the wide track (IPC-2152 sec. 5 is for long
    conductors)."""
    b = pcbnew.LoadBoard(str(PCB))
    worst = None
    for t in b.GetTracks():
        if t.GetClass() == "PCB_VIA" or t.GetNetname() != net:
            continue
        if pcbnew.ToMM(t.GetLength()) < NECK_MM:
            continue
        outer = t.GetLayer() in (pcbnew.F_Cu, pcbnew.B_Cu)
        cap = ipc2221_amps(pcbnew.ToMM(t.GetWidth()), 1 if outer else 0.5, outer)
        worst = cap if worst is None else min(worst, cap)
    if worst is None:
        pytest.skip(f"{net}: carried by pads/zones only")
    assert worst >= amps, (net, round(worst, 2))


def test_no_plane_split_under_hs():
    """the only inner-layer HS segment (REFCLK0_P crossover on L3) lies over one L4 zone, not a split"""
    b = pcbnew.LoadBoard(str(PCB))
    l4 = [z for z in b.Zones() if not z.GetIsRuleArea() and z.IsOnLayer(pcbnew.In3_Cu)]
    for t in b.GetTracks():
        if t.GetClass() != "PCB_VIA" and t.GetLayer() == pcbnew.In2_Cu and t.GetNetname().endswith("REFCLK0_P"):
            nets = set()
            for k in range(11):
                p = t.GetStart() + (t.GetEnd() - t.GetStart()) * (k / 10)
                nets |= {z.GetNetname() for z in l4 if z.GetFilledPolysList(pcbnew.In3_Cu).Contains(p)}
            assert len(nets) == 1, nets
