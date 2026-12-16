#
# OpenSFP-USB rev2: datapath throughput at the product clock ratio (sys 125 MHz : eth 161 MHz
# simulated as 12 : 16 time units), 32-bit USB side. Host side always ready (USB link not modelled:
# Gen 1 practical ceiling ~3.2-3.6 Gb/s); the datapath must not be the bottleneck.
# MIT License.

import os
import sys
import random
import unittest

from migen import *

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))

from test_datapath10g import DUT, pad60
from test.test_core_cdc_ncm import ntb16_linux, parse_ntb16

SYS_HZ = 125e6

def measure(nntb=3, frame=1514, per_ntb=5):
    rng  = random.Random(20)
    dut  = DUT(bank_words=1024, ring_words=2048, ntb_in=16384, dw=32)
    frames = [[rng.randrange(256) for _ in range(frame)] for _ in range(nntb*per_ntb)]
    ntbs = [ntb16_linux(frames[i:i+per_ntb], pad_to=8192) for i in range(0, len(frames), per_ntb)]
    res = {"out_cycles": 0, "in_first": None, "in_last": None, "in_bytes": 0, "ntbs": []}
    cyc = [0]
    def clock():
        yield "passive"
        while True:
            cyc[0] += 1
            yield
    def host_out():
        yield dut.ep0.configured.eq(1)
        yield dut.ep0.interface.eq(1)
        yield dut.ep0.alt_setting.eq(1)
        yield dut.ep0.set_interface.eq(1)
        yield
        yield dut.ep0.set_interface.eq(0)
        for _ in range(4000):
            if (yield dut.dp.link_up):
                break
            yield
        src = dut.bout.source
        t0 = cyc[0]
        for ntb in ntbs:
            for p in [ntb[i:i+1024] for i in range(0, len(ntb), 1024)]:
                words = [p[i:i+4] for i in range(0, len(p), 4)]
                for j, w in enumerate(words):
                    yield src.valid.eq(1)
                    yield src.data.eq(int.from_bytes(bytes(w), "little"))
                    yield src.be.eq(0xf)
                    yield src.last.eq(j == len(words) - 1)
                    yield
                    while not (yield src.ready):
                        yield
        yield src.valid.eq(0)
        res["out_cycles"] = cyc[0] - t0
    def host_in():
        sink = dut.bin.sink
        yield sink.ready.eq(1)
        cur = []
        while True:
            yield
            if (yield sink.valid):
                if res["in_first"] is None:
                    res["in_first"] = cyc[0]
                cur += list((yield sink.data).to_bytes(4, "little"))
                if (yield sink.last):
                    res["ntbs"].append(cur)
                    res["in_bytes"] += len(cur)
                    res["in_last"] = cyc[0]
                    cur = []
                    if sum(len(parse_ntb16(n)) for n in res["ntbs"]) >= len(frames):
                        break
    run_simulation(dut, [clock(), host_out(), host_in()],
        clocks={"sys": 12, "eth_tx": 16, "eth_rx": 16})
    got = [d for n in res["ntbs"] for d in parse_ntb16(n)]
    assert got == [pad60(f) for f in frames]
    out_gbps = 8*sum(len(n) for n in ntbs)/(res["out_cycles"]/SYS_HZ)/1e9
    payload = 8*sum(len(f) for f in frames)
    in_gbps = payload/((res["in_last"] - res["in_first"])/SYS_HZ)/1e9
    return out_gbps, in_gbps, res

@unittest.skipUnless(os.environ.get("OPENSFP_SLOW"), "slow (set OPENSFP_SLOW=1)")
class TestThroughput(unittest.TestCase):
    def test_datapath_not_the_bottleneck(self):
        out_gbps, in_gbps, res = measure()
        print(f"\nOUT (host->wire) accepted: {out_gbps:.2f} Gb/s of NTB bytes; "
              f"IN (wire->host) delivered: {in_gbps:.2f} Gb/s of datagram payload "
              f"({len(res['ntbs'])} NTBs)")
        # USB 3.2 Gen 1 payload ceiling ~3.9 Gb/s (500 MB/s line, 1024 B DPP framing): the datapath
        # must sustain more than the >= 3.0 Gb/s target in both directions.
        self.assertGreater(out_gbps, 3.2)
        self.assertGreater(in_gbps, 3.2)

if __name__ == "__main__":
    unittest.main()
