#
# OpenSFP-USB rev2: forked 8b/10b checker (ip/usb3_coding.py) vs upstream RX8b10bChecker, all 1024
# codes (external reference: usb3_pipe.coding).
# MIT License.

import os
import sys
import unittest

from migen import *

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from usb3_pipe.coding import RX8b10bChecker
from ip.usb3_coding import RX8b10bValidChecker

class _Dec:
    def __init__(self):
        self.input = Signal(10)

class DUT(Module):
    def __init__(self):
        self.decs = [_Dec() for _ in range(4)]
        self.submodules.ref  = RX8b10bChecker(self.decs)
        self.submodules.fork = RX8b10bValidChecker(self.decs)

class TestChecker(unittest.TestCase):
    def test_all_codes(self):
        dut = DUT()
        mism = []
        def gen():
            for base in range(0, 1024, 4):
                for i in range(4):
                    yield dut.decs[i].input.eq(base + i)
                yield
                yield
                ref, got = (yield dut.ref.invalid), (yield dut.fork.invalid)
                if ref != got:
                    mism.append((base, ref, got))
        run_simulation(dut, gen())
        self.assertEqual(mism, [])

if __name__ == "__main__":
    unittest.main()
