#
# OpenSFP-USB rev2: P&R sweep helpers (tools/gowin_sweep.py): option-set names, SDC
# over-constraint (P&R target above the nominal clocks) and the budget against nominal clocks.
# MIT License.

import os
import sys
import json
import shutil
import tempfile
import unittest
from dataclasses import replace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

from gowin_sweep import parse_set, overconstrain_sdc
from gowin_budget import parse_gowin_reports, check_budget, check_margin

SDC = """create_clock -name clk_fabric -period 40.0 [get_ports {clk_fabric}]
create_clock -name eth_tx_clk -period 6.206 [get_nets {eth_tx_clk}]
create_generated_clock -name sys_clk -source [get_ports {clk_fabric}] -divide_by 11 -multiply_by 55 [get_pins {pll/CLKOUT0}]
set_false_path -from [get_clocks {eth_tx_clk}] -to [get_clocks {sys_clk}]
"""

class TestSweep(unittest.TestCase):
    def test_parse_set(self):
        self.assertEqual(parse_set("p3r2"), {"place_option": "3", "route_option": "2"})
        self.assertEqual(parse_set("p4r1+retiming=1+maxfan=32"),
            {"place_option": "4", "route_option": "1", "retiming": "1", "maxfan": "32"})
        with self.assertRaises(ValueError):
            parse_set("x3")

    def test_overconstrain_sdc(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "x.sdc")
            open(p, "w").write(SDC)
            nominal = overconstrain_sdc(p, 1.04, clocks=["sys_clk", "eth_tx_clk"])
            s = open(p).read()
            self.assertEqual(nominal, {"sys_clk": 125.0, "eth_tx_clk": round(1e3/6.206, 3)})
            self.assertIn("-period 5.967", s)                 # 6.206/1.04
            self.assertIn("-period 40.0", s)                  # clk_fabric untouched
            # 25 MHz x 26/5 = 130 MHz (125 x 1.04).
            self.assertIn("-divide_by 5 -multiply_by 26", s)
            self.assertEqual(json.load(open(os.path.join(d, "timing_nominal.json"))), nominal)
            # Idempotent: a second call keeps the first nominal values and periods.
            overconstrain_sdc(p, 1.04, clocks=["sys_clk", "eth_tx_clk"])
            self.assertEqual(open(p).read(), s)
        finally:
            shutil.rmtree(d)

    def test_budget_uses_nominal_clocks(self):
        fx = os.path.join(HERE, "fixtures", "gowin")
        d = tempfile.mkdtemp()
        try:
            shutil.copytree(fx, d, dirs_exist_ok=True)
            # tx_clk constrained (over) at 125 MHz, nominal 120 MHz: fmax 125.985 is +4.99 %.
            json.dump({"tx_clk": 120.0}, open(os.path.join(d, "timing_nominal.json"), "w"))
            r = parse_gowin_reports(d)
            tx = next(c for c in r.clocks if c.name == "tx_clk")
            self.assertEqual(tx.constraint_mhz, 120.0)
            self.assertAlmostEqual(tx.setup_slack_ns, 1e3/120 - 1e3/125.985, places=3)
            self.assertEqual(check_margin(r, clocks=["tx_clk"]), [])
        finally:
            shutil.rmtree(d)

if __name__ == "__main__":
    unittest.main()
