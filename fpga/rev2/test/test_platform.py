#
# OpenSFP-USB rev2: platform/pin map checks against the C1 table and the datasheet-derived
# GW5AT-15 MG132 pinout (hardware/rev2/lib/gw5at15_mg132_pinout.csv).
# MIT License.

import csv
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import rev2_platform as plat

PCB_CST = os.path.join(plat.ROOT, "hardware", "rev2", "generated", "opensfp_rev2.cst")
RESERVED = re.compile(r"(TCK|TMS|TDI|TDO|MSPI|RECONFIG|DONE|READY|MODE\d|MCS_N|CCLK|EMCCLK|SSPI|"
    r"Q0REF|/D0\d|/D1\d|DIN|MISO|MOSI|CSO_B|CSI_B)")

def pinout():
    return {r["ball"]: r for r in csv.DictReader(open(plat.PINOUT))}

class TestPlatform(unittest.TestCase):
    def test_every_c1_fpga_net_has_a_ball(self):
        rows = plat.load_pinmap()
        self.assertEqual(set(rows), set(plat.FPGA_NETS))

    def test_no_ball_used_twice(self):
        balls = [r.ball for r in plat.load_pinmap().values()]
        self.assertEqual(len(balls), len(set(balls)))

    def test_balls_exist_in_gw5at15_pinout(self):
        p = pinout()
        for r in plat.load_pinmap().values():
            self.assertIn(r.ball, p, r)
            self.assertEqual(p[r.ball]["function"], "I/O")
            self.assertEqual(p[r.ball]["bank"], r.bank)

    def test_no_user_net_on_config_or_serdes_ball(self):
        p = pinout()
        for r in plat.load_pinmap().values():
            name = p[r.ball]["name"]
            self.assertFalse(name.startswith("Q0_"), r)
            self.assertIsNone(RESERVED.search(name), (r, name))

    def test_clk_fabric_on_gclkt(self):
        r = plat.load_pinmap()["CLK_FABRIC"]
        self.assertIn("GCLKT", pinout()[r.ball]["name"])

    def test_emitted_cst_matches_pcb_cst(self):
        if not os.path.exists(PCB_CST):
            self.skipTest("Plan 02 has not produced the CST yet")
        locs_pcb = {ball for _, ball in re.findall(r'IO_LOC\s+"([^"]+)"\s+(\w+)', open(PCB_CST).read())}
        ours = {r.ball for r in plat.load_pinmap().values()}
        self.assertEqual(ours, locs_pcb & ours)
        self.assertTrue(ours <= locs_pcb)

if __name__ == "__main__":
    unittest.main()
