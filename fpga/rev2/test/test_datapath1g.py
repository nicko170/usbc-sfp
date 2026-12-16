#
# OpenSFP-USB rev2: 1000BASE-X variant datapath (ip/datapath1g.py) with endpoint stand-ins and a GMII
# loopback PHY model under LiteEth's MAC (external reference: LiteEth MAC preamble/FCS/padding,
# usb3_pipe NTB16 helpers/parse_ntb16).
# MIT License.

import os
import sys
import random
import unittest

from migen import *

from litex.gen import *
from litex.soc.interconnect import stream

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))

from liteeth.common import eth_phy_description

from test_datapath10g import EP0Stub, EPStub, pad60
from test.test_core_cdc_ncm import ntb16, ntb16_linux, parse_ntb16

from ip.datapath1g import NCM1GDatapath

class LoopbackPHY(LiteXModule):
    dw = 8
    def __init__(self):
        self.cd_eth_tx = ClockDomain("eth_tx")
        self.cd_eth_rx = ClockDomain("eth_rx")
        self.sink   = stream.Endpoint(eth_phy_description(8))
        self.source = stream.Endpoint(eth_phy_description(8))
        self.link_up = Signal(reset=1)
        self.comb += self.sink.ready.eq(1)
        self.sync.eth_rx += [
            self.source.valid.eq(self.sink.valid),
            self.source.data.eq(self.sink.data),
            self.source.last.eq(self.sink.last),
            self.source.be.eq(self.sink.be),
        ]

class DUT(LiteXModule):
    def __init__(self):
        self.ep0, self.bin, self.bout, self.notif = EP0Stub(), EPStub(32), EPStub(32), EPStub(32)
        self.phy = LoopbackPHY()
        self.dp = NCM1GDatapath(self.ep0, self.bin, self.bout, self.notif, self.phy, 125e6,
            bank_words=256, ring_words=512, ntb_in_default=4096)

class TestDatapath1G(unittest.TestCase):
    def test_round_trip(self):
        rng = random.Random(30)
        frames = [[rng.randrange(256) for _ in range(n)] for n in [100, 42, 61, 300, 64, 65, 1000, 47, 63, 18]]
        bad = ntb16(frames[1:2]); bad[0] ^= 0xff
        ntbs = [bad, ntb16_linux(frames[:4], pad_to=2048), ntb16(frames[4:], split=2)]
        dut = DUT()
        res = {"ntbs": []}
        def host():
            yield dut.ep0.configured.eq(1)
            yield dut.ep0.interface.eq(1)
            yield dut.ep0.alt_setting.eq(1)
            yield dut.ep0.set_interface.eq(1)
            yield
            yield dut.ep0.set_interface.eq(0)
            for _ in range(20):
                yield
            src = dut.bout.source
            for ntb in ntbs:
                for p in [ntb[i:i+1024] for i in range(0, len(ntb), 1024)]:
                    words = [p[i:i+4] for i in range(0, len(p), 4)]
                    for j, w in enumerate(words):
                        yield src.valid.eq(1)
                        yield src.data.eq(int.from_bytes(bytes(w) + bytes(4 - len(w)), "little"))
                        yield src.be.eq((1 << len(w)) - 1)
                        yield src.last.eq(j == len(words) - 1)
                        yield
                        while not (yield src.ready):
                            yield
                yield src.valid.eq(0)
        def host_in():
            sink = dut.bin.sink
            yield sink.ready.eq(1)
            cur = []
            for _ in range(60000):
                yield
                if (yield sink.valid):
                    cur += list((yield sink.data).to_bytes(4, "little"))
                    if (yield sink.last):
                        res["ntbs"].append(cur); cur = []
                        if sum(len(parse_ntb16(n)) for n in res["ntbs"]) >= len(frames):
                            break
        run_simulation(dut, [host(), host_in()], clocks={"sys": 8, "eth_tx": 8, "eth_rx": 8})
        got = [d for n in res["ntbs"] for d in parse_ntb16(n)]
        self.assertEqual(got, [pad60(f) for f in frames])

if __name__ == "__main__":
    unittest.main()
