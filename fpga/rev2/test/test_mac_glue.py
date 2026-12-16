#
# OpenSFP-USB rev A: NCM-side frames (endpoint_layout(32)) -> MACGlue -> LiteEthMACCore (rev A config:
# 32-bit, with_sys_datapath, 16-deep CDC, store-and-forward) -> 64-bit PHY loopback (eth_tx -> eth_rx,
# the GW5_10G_BASER user width) -> LiteEthMACCore RX (preamble/CRC checked) -> MACGlue -> NCM-side
# frames, compared byte for byte, odd lengths included (last word byte enables). MIT License.

import os
import sys
import random
import unittest

from migen import *
from litex.gen import *
from litex.gen.sim import run_simulation
from litex.soc.interconnect import stream

REV2 = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, REV2)

from liteeth.common   import eth_phy_description
from liteeth.mac.core import LiteEthMACCore
from usb3_core.common import endpoint_layout

from ncm_bridge import MACGlue, REVA

class LoopbackPHY(LiteXModule):
    """64-bit PHY stand-in: eth_tx sink looped to eth_rx source (as GW5_10G_BASER's user side)."""
    dw = 64
    def __init__(self):
        self.sink   = stream.Endpoint(eth_phy_description(64))
        self.source = stream.Endpoint(eth_phy_description(64))
        self.cd_eth_tx = ClockDomain()
        self.cd_eth_rx = ClockDomain()
        fifo = ClockDomainsRenamer("eth_tx")(stream.SyncFIFO(eth_phy_description(64), 16))
        self.submodules += fifo
        self.comb += [self.sink.connect(fifo.sink), fifo.source.connect(self.source)]

class DUT(LiteXModule):
    def __init__(self, cfg):
        self.phy  = phy = LoopbackPHY()
        self.mac  = mac = LiteEthMACCore(phy, dw=cfg.mac_dw, sys_clk_freq=62.5e6,
            with_sys_datapath=cfg.mac_sys_datapath, tx_cdc_depth=cfg.mac_cdc_depth,
            rx_cdc_depth=cfg.mac_cdc_depth)
        self.glue = glue = MACGlue(cfg)
        self.comb += [glue.h2w_source.connect(mac.sink), mac.source.connect(glue.w2h_sink)]

class TestMACGlue(unittest.TestCase):
    cfg = REVA

    def test_frames(self):
        random.seed(1)
        dut    = DUT(self.cfg)
        frames = [[random.randrange(256) for _ in range(n)] for n in [60, 61, 62, 63, 64, 101, 1514, 333]]
        out    = []

        def source():
            for f in frames:
                words = [f[i:i+4] for i in range(0, len(f), 4)]
                for i, w in enumerate(words):
                    yield dut.glue.h2w_sink.valid.eq(1)
                    yield dut.glue.h2w_sink.data.eq(int.from_bytes(bytes(w + [0]*(4 - len(w))), "little"))
                    yield dut.glue.h2w_sink.be.eq((1 << len(w)) - 1)
                    yield dut.glue.h2w_sink.last.eq(i == len(words) - 1)
                    yield
                    while not (yield dut.glue.h2w_sink.ready):
                        yield
                yield dut.glue.h2w_sink.valid.eq(0)
                for _ in range(20):
                    yield

        def sink():
            cur = []
            yield dut.glue.w2h_source.ready.eq(1)
            for _ in range(40000):
                yield
                if (yield dut.glue.w2h_source.valid):
                    d  = (yield dut.glue.w2h_source.data)
                    be = (yield dut.glue.w2h_source.be)
                    cur += [(d >> 8*i) & 0xff for i in range(4) if (be >> i) & 1]
                    if (yield dut.glue.w2h_source.last):
                        out.append(cur)
                        cur = []
                        if len(out) == len(frames):
                            return

        run_simulation(dut, {"sys": [source(), sink()]},
            clocks={"sys": 16, "eth_tx": 6, "eth_rx": 6})
        self.assertEqual(len(out), len(frames))
        for f, o in zip(frames, out):
            self.assertEqual(o, f)

if __name__ == "__main__":
    unittest.main()
