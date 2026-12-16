#
# OpenSFP-USB rev2: USB-C orientation lane selector (ip/lane_select.py) and its wiring.
# LFPS stimulus per USB 3.2 6.9 (Polling.LFPS bursts: tBurst ~1 us, tRepeat 6-14 us), scaled.
# MIT License.

import os
import sys
import unittest

from migen import *

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from ip.lane_select import LaneSelector

CLK = 1e6 # 1 cycle = 1 us (scaled for simulation).

def lfps(dut, lane, cycles, burst=1, period=10):
    sig = dut.act0 if lane == 0 else dut.act1
    for c in range(cycles):
        yield sig.eq(int((c % period) < burst))
        yield
    yield sig.eq(0)

def run(dut, scenario):
    trace = {"sel": [], "reset": 0, "switches": 0}
    def mon():
        yield "passive"
        while True:
            trace["sel"].append((yield dut.sel))
            trace["reset"] += (yield dut.phy_reset)
            trace["switches"] += (yield dut.switch)
            yield
    run_simulation(dut, [scenario(), mon()])
    return trace

def selector():
    return LaneSelector(CLK, window=200e-6, min_bursts=8, hold=2000e-6, reset_time=4e-6)

class TestLaneSelector(unittest.TestCase):
    def test_stays_on_lane0_with_host_on_lane0(self):
        dut = selector()
        def sc():
            yield from lfps(dut, 0, 3000)
        t = run(dut, sc)
        self.assertEqual(t["switches"], 0)
        self.assertEqual(t["sel"][-1], 0)

    def test_switches_to_lane1_flipped(self):
        dut = selector()
        def sc():
            yield from lfps(dut, 1, 3000)
        t = run(dut, sc)
        self.assertEqual(t["switches"], 1)
        self.assertEqual(t["sel"][-1], 1)
        self.assertTrue(t["reset"] >= 4)

    def test_no_switch_in_u0_then_reinsert_other_orientation(self):
        dut = selector()
        def sc():
            yield from lfps(dut, 0, 500)
            yield dut.u0.eq(1)
            # Crosstalk/noise on the other lane while in U0: ignored.
            yield from lfps(dut, 1, 1000)
            # Unplug, re-plug flipped.
            yield dut.u0.eq(0)
            for _ in range(100):
                yield
            yield from lfps(dut, 1, 3000)
        t = run(dut, sc)
        self.assertEqual(t["switches"], 1)
        self.assertEqual(t["sel"][-1], 1)

    def test_hold_off_then_back(self):
        # Training fails on the new lane (no U0), host still on the first lane: back after the
        # hold-off.
        dut = selector()
        def sc():
            yield from lfps(dut, 1, 600)
            yield from lfps(dut, 0, 4000)
        t = run(dut, sc)
        self.assertEqual(t["switches"], 2)
        self.assertEqual(t["sel"][-1], 0)
        first, second = [i for i in range(1, len(t["sel"])) if t["sel"][i] != t["sel"][i - 1]][:2]
        self.assertGreaterEqual(second - first, 2000)

    def test_lane_force_overrides_auto(self):
        dut = selector()
        def sc():
            yield dut.force.eq(2)
            yield from lfps(dut, 0, 1000)
            yield dut.force.eq(1)
            yield from lfps(dut, 1, 1000)
            yield dut.force.eq(0)
            yield from lfps(dut, 0, 1000)
        t = run(dut, sc)
        self.assertEqual(t["sel"][900], 1)
        self.assertEqual(t["sel"][1900], 0)
        self.assertEqual(t["sel"][-1], 0)

class TestLaneSelectWiring(unittest.TestCase):
    def test_gtr12_lane1_ports_and_upar(self):
        # Elaborate the product top and check the quad instance drives lane 1 from the PHY.
        import ncm_bridge as nb
        from ncm_bridge_estimate import gw5at15_platform
        nb.gw5at15_liteeth()
        top = nb.NCMBridge(gw5at15_platform(), cfg=nb.REVA, eth_lane=2,
            csr_config=open(nb.REV2_QUAD_CSR).read())
        p = top.usb3_serdes_raw.gtr12.gtr12_params
        self.assertIs(p["i_FABRIC_LN1_TXDATA_I"], p["i_FABRIC_LN0_TXDATA_I"])
        self.assertIn("o_FABRIC_LN1_RXDATA_O", p)
        self.assertEqual(len(top.usb3_serdes_raw.upar_ports), 2)

if __name__ == "__main__":
    unittest.main()
