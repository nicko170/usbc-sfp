#
# OpenSFP-USB rev2: Bulk OUT endpoint across a link reset (ip/usb3_srcpatch.py, usb3_core.bulk).
#
# Regression (found by the cdc_ncm kernel harness, sim/ncm_dut, test_link_reset_racing_bulk_out):
# a link reset (Hot/Warm Reset, re-enumeration) between a DPP landing in a slot and the Protocol
# Layer dispatching its DPH left that slot landed but never decided: every later DPH decided the
# previous slot, every host -> device packet was delivered one packet late (a single ping waited
# for the next OUT packet: RTT = ping interval), cumulating per such reset, until the FPGA reload.
# MIT License.

import os
import sys
import unittest

from migen import *

from litex.gen import *

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "third_party", "usb3_pipe"))

from ip import usb3_overlay
usb3_overlay.install()

from usb3_core.bulk   import USB3BulkOUT
from usb3_core.common import TYPE_DP, dph_dw1

def words(payload):
    p = list(payload) + [0]*((-len(payload)) % 4)
    return [int.from_bytes(bytes(p[i:i+4]), "little") for i in range(0, len(p), 4)]

class TestBulkOutLinkReset(unittest.TestCase):
    def run_case(self, reset_between):
        ep = USB3BulkOUT(ept=2, max_burst=4, data_width=32, with_zlp=True)
        stale = list(range(0x10, 0x18))
        fresh = list(range(0xa0, 0xa8))
        out = []

        def land(payload):
            ws = words(payload)
            for i, w in enumerate(ws):
                yield ep.rx_dpp.valid.eq(1)
                yield ep.rx_dpp.first.eq(i == 0)
                yield ep.rx_dpp.last.eq(i == len(ws) - 1)
                yield ep.rx_dpp.data.eq(w)
                yield ep.rx_dpp.bytes.eq(4)
                yield
            yield ep.rx_dpp.valid.eq(0)
            yield ep.rx_dpp_done.eq(1)
            yield ep.rx_dpp_ok.eq(1)
            yield
            yield ep.rx_dpp_done.eq(0)
            yield ep.rx_dpp_ok.eq(0)
            yield

        def dispatch(seq, length):
            yield ep.hdr_dw0.eq(TYPE_DP)
            yield ep.hdr_dw1.eq(dph_dw1(seq=seq, ept=2, direction=0, length=length))
            yield ep.dpp_ok.eq(1)
            yield ep.dpp_landed.eq(1)
            yield ep.hdr_strobe.eq(1)
            yield
            yield ep.hdr_strobe.eq(0)
            yield

        def host():
            yield ep.source.ready.eq(1)
            # Packet of the previous session: landed, its DPH never dispatched (link reset).
            yield from land(stale)
            if reset_between:
                yield ep.link_reset.eq(1)
                yield ep.reset_seq.eq(1)
                for _ in range(4):
                    yield
                yield ep.link_reset.eq(0)
                yield ep.reset_seq.eq(0)
                for _ in range(4):
                    yield
            # First packet after re-enumeration.
            yield from land(fresh)
            yield from dispatch(0, len(fresh))
            for _ in range(64):
                yield

        def monitor():
            for _ in range(200):
                if (yield ep.source.valid) and (yield ep.source.ready):
                    be = yield ep.source.be
                    d  = yield ep.source.data
                    out.extend(d.to_bytes(4, "little")[:bin(be).count("1")])
                yield

        run_simulation(ep, [host(), monitor()])
        return out, fresh, stale

    def test_packet_after_link_reset_is_the_new_one(self):
        out, fresh, stale = self.run_case(reset_between=True)
        self.assertEqual(out, fresh, "stale slot from before the link reset delivered instead")

    def test_reference_without_reset(self):
        # Without a link reset the landed slot is the next decided one (the DPH order): sanity of
        # the test sequence itself (the first DPH decides the first landed DPP).
        out, fresh, stale = self.run_case(reset_between=False)
        self.assertEqual(out, stale)

if __name__ == "__main__":
    unittest.main()
