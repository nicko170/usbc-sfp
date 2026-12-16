#
# OpenSFP-USB rev2: Gowin report parser/budget check against real report fixtures (copied verbatim
# from the Gen 1 loopback build: test/fixtures/gowin).
# MIT License.

import os
import sys
import unittest
from dataclasses import replace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

from gowin_budget import parse_gowin_reports, check_budget, check_margin

FIXTURES = os.path.join(HERE, "fixtures", "gowin")

def with_clock_slack(r, slack, hold=False):
    clocks = [replace(c, **{("hold_slack_ns" if hold else "setup_slack_ns"): slack}) if i == 0 else c
        for i, c in enumerate(r.clocks)]
    return replace(r, clocks=clocks)

class TestGowinBudget(unittest.TestCase):
    def test_parses_logic_and_bsram(self):
        r = parse_gowin_reports(FIXTURES)
        self.assertEqual(r.source, "pnr")
        self.assertEqual((r.logic, r.lut, r.alu, r.ssram, r.bsram, r.registers),
            (10901, 9247, 784, 145, 32, 4887))
        self.assertEqual(r.logic, r.lut + r.alu + r.rom16 + 6*r.ssram)

    def test_parses_every_clock_with_slack(self):
        r = parse_gowin_reports(FIXTURES)
        self.assertEqual({c.name for c in r.clocks}, {"clk50", "tx_clk", "rx_clk", "sys_clk"})
        tx = next(c for c in r.clocks if c.name == "tx_clk")
        self.assertEqual((tx.constraint_mhz, tx.fmax_mhz), (125.0, 125.985))
        self.assertAlmostEqual(tx.setup_slack_ns, 0.063, places=3)
        self.assertAlmostEqual(tx.hold_slack_ns, 0.181, places=3)

    def test_fixture_passes(self):
        self.assertEqual(check_budget(parse_gowin_reports(FIXTURES)), [])

    def test_budget_flags_logic_and_bsram_overrun(self):
        r = parse_gowin_reports(FIXTURES)
        self.assertTrue(any("logic" in v for v in check_budget(replace(r, logic=13501))))
        self.assertTrue(any("bsram" in v for v in check_budget(replace(r, bsram=36))))

    def test_budget_flags_negative_slack(self):
        r = parse_gowin_reports(FIXTURES)
        self.assertTrue(check_budget(with_clock_slack(r, -0.001)))
        self.assertTrue(check_budget(with_clock_slack(r, -0.001, hold=True)))

    def test_margin_needs_slack_or_fmax_headroom(self):
        # tx_clk in the fixture: 125.985 MHz on 125 MHz = +0.063 ns, 0.8 % headroom -> fails the
        # robust-timing margin (>= 0.3 ns or >= 3 % fmax headroom).
        r = parse_gowin_reports(FIXTURES)
        self.assertTrue(any("tx_clk" in v for v in check_margin(r)))
        ok = replace(r, clocks=[replace(c, fmax_mhz=c.constraint_mhz*1.031, setup_slack_ns=0.2)
            for c in r.clocks])
        self.assertEqual(check_margin(ok), [])                         # 3.1 % headroom, 0.2 ns
        ok = replace(r, clocks=[replace(c, fmax_mhz=c.constraint_mhz*1.01, setup_slack_ns=0.31)
            for c in r.clocks])
        self.assertEqual(check_margin(ok), [])                         # 0.31 ns slack
        self.assertEqual(check_margin(r, clocks=["sys_clk", "clk50"]), [])  # only the listed clocks

if __name__ == "__main__":
    unittest.main()
