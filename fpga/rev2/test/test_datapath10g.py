#
# OpenSFP-USB rev2: NCM10GDatapath with endpoint stand-ins (no USB core: fast), 10GBASE-R loopback.
# NTBs from the upstream usb3_pipe CDC-NCM test helpers, IN NTBs parsed with its parse_ntb16.
# MIT License.

import os
import sys
import random
import struct
import unittest

from migen import *

from litex.gen import *
from litex.soc.interconnect import stream

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "third_party", "usb3_pipe"))

from usb3_core.common import endpoint_layout
from test.test_core_cdc_ncm import ntb16, ntb16_linux, parse_ntb16

from ip.datapath10g import NCM10GDatapath

class EP0Stub:
    def __init__(self):
        self.configured    = Signal()
        self.set_interface = Signal()
        self.interface     = Signal(8)
        self.alt_setting   = Signal(8)
        self.req_type      = Signal(8)
        self.req_request   = Signal(8)
        self.req_done      = Signal()
        self.rx_dpp        = stream.Endpoint(endpoint_layout(32))
        self.rx_dpp_setup  = Signal()

class EPStub:
    def __init__(self, dw):
        self.sink   = stream.Endpoint(endpoint_layout(dw))
        self.source = stream.Endpoint(endpoint_layout(dw))
        self.flush  = Signal()

class LoopbackPMA(LiteXModule):
    def __init__(self):
        self.cd_eth_tx = ClockDomain("eth_tx")
        self.cd_eth_rx = ClockDomain("eth_rx")
        self.tx_data   = Signal(64)
        self.tx_header = Signal(2)
        self.tx_ce     = Signal()
        self.rx_data   = Signal(64)
        self.rx_header = Signal(2)
        self.rx_ce     = Signal()
        self.rx_slip   = Signal()
        self.link      = Signal(reset=1)
        count = Signal(6)
        self.sync.eth_tx += If(count == 32, count.eq(0)).Else(count.eq(count + 1))
        self.comb += self.tx_ce.eq(count != 32)
        self.sync.eth_rx += [
            self.rx_data.eq(Mux(self.link, self.tx_data, 0)),
            self.rx_header.eq(Mux(self.link, self.tx_header, 0)),
            self.rx_ce.eq(self.tx_ce),
        ]

class DUT(LiteXModule):
    def __init__(self, bank_words=256, ring_words=512, ntb_in=4096, dw=64):
        self.ep0 = EP0Stub()
        self.bin = EPStub(dw)
        self.bout = EPStub(dw)
        self.notif = EPStub(32)
        self.pma = pma = LoopbackPMA()
        self.dp = NCM10GDatapath(self.ep0, self.bin, self.bout, self.notif, pma,
            bank_words=bank_words, ring_words=ring_words, ntb_in_default=ntb_in, count_125us=16)

def pad60(d):
    return list(d) + [0]*max(0, 60 - len(d))

def run_dp(ntbs, nframes, dut=None, in_ready=1.0, seed=0, timeout=60000, extra=None, dw=64):
    rng = random.Random(seed)
    dut = dut or DUT(dw=dw)
    wb = dw//8
    res = {"ntbs": [], "link": 0, "notif": []}
    def host_out():
        yield dut.ep0.configured.eq(1)
        yield dut.ep0.interface.eq(1)
        yield dut.ep0.alt_setting.eq(1)
        yield dut.ep0.set_interface.eq(1)
        yield
        yield dut.ep0.set_interface.eq(0)
        for _ in range(5000):
            if (yield dut.dp.link_up):
                break
            yield
        res["link"] = (yield dut.dp.link_up)
        src = dut.bout.source
        for ntb in ntbs:
            # 1024-byte packets, 8 bytes per word, short packet or ZLP marker at the end.
            pk = [ntb[i:i+1024] for i in range(0, len(ntb), 1024)]
            zlp = (len(ntb) % 1024 == 0) and len(ntb) < 256*8*4 # (bank size test param)
            for p in pk:
                words = [p[i:i+wb] for i in range(0, len(p), wb)]
                for j, w in enumerate(words):
                    yield src.valid.eq(1)
                    yield src.data.eq(int.from_bytes(bytes(w) + bytes(wb - len(w)), "little"))
                    yield src.be.eq((1 << len(w)) - 1)
                    yield src.last.eq(j == len(words) - 1)
                    yield
                    while not (yield src.ready):
                        yield
            yield src.valid.eq(0)
            if extra:
                yield from extra(dut)
        yield src.valid.eq(0)
    def host_in():
        sink = dut.bin.sink
        cur = []
        pkt = 0
        for _ in range(timeout):
            r = int(rng.random() < in_ready)
            yield sink.ready.eq(r)
            yield
            if r and (yield sink.valid):
                d = (yield sink.data)
                be = (yield sink.be)
                n = bin(be).count("1")
                cur += list(d.to_bytes(wb, "little")[:n])
                if (yield sink.last):
                    res["ntbs"].append(cur)
                    cur = []
                    if sum(len(parse_ntb16(x)) for x in res["ntbs"]) >= nframes:
                        break
    def notif():
        yield "passive"
        yield dut.notif.sink.ready.eq(1)
        while True:
            if (yield dut.notif.sink.valid):
                res["notif"].append((yield dut.notif.sink.data))
            yield
    run_simulation(dut, [host_out(), host_in(), notif()], clocks={"sys": 16, "eth_tx": 16, "eth_rx": 16})
    return res

class TestDatapath10G(unittest.TestCase):
    dw = 64
    def test_round_trip(self):
        rng = random.Random(11)
        frames = [[rng.randrange(256) for _ in range(n)] for n in [100, 42, 61, 300, 64, 65, 1514]]
        bad = ntb16(frames[1:2]); bad[0] ^= 0xff
        ntbs = [bad, ntb16_linux(frames[:4], pad_to=2048), ntb16(frames[4:], split=2)]
        res = run_dp(ntbs, len(frames), dw=self.dw)
        self.assertEqual(res["link"], 1)
        got = [d for n in res["ntbs"] for d in parse_ntb16(n)]
        self.assertEqual(got, [pad60(f) for f in frames])
        seqs = [struct.unpack_from("<H", bytes(n), 6)[0] for n in res["ntbs"]]
        self.assertEqual(seqs, list(range(len(res["ntbs"]))))
        for n in res["ntbs"]:
            self.assertTrue(len(n) <= 4096 and len(n) % 1024 != 0)

    def test_backpressure_multi_datagram_ntbs(self):
        rng = random.Random(12)
        frames = [[rng.randrange(256) for _ in range(rng.randrange(60, 400))] for _ in range(10)]
        ntbs = [ntb16_linux(frames[i:i+5]) for i in range(0, 10, 5)]
        res = run_dp(ntbs, len(frames), in_ready=0.3, dw=self.dw)
        got = [d for n in res["ntbs"] for d in parse_ntb16(n)]
        self.assertEqual(got, [pad60(f) for f in frames])
        self.assertTrue(any(len(parse_ntb16(n)) > 1 for n in res["ntbs"]))

class TestDatapath10G32(TestDatapath10G):
    dw = 32

if __name__ == "__main__":
    unittest.main()

class TestDatapathPolicy(unittest.TestCase):
    """Task 5 policies: whole-frame drops on overrun, flush on link down / USB inactive."""
    def run_policy(self, scenario, dw=32):
        dut = DUT(dw=dw, ring_words=512)
        wb = dw//8
        res = {"ntbs": []}
        def send(ntb):
            src = dut.bout.source
            pk = [ntb[i:i+1024] for i in range(0, len(ntb), 1024)]
            for p in pk:
                words = [p[i:i+wb] for i in range(0, len(p), wb)]
                for j, w in enumerate(words):
                    yield src.valid.eq(1)
                    yield src.data.eq(int.from_bytes(bytes(w) + bytes(wb - len(w)), "little"))
                    yield src.be.eq((1 << len(w)) - 1)
                    yield src.last.eq(j == len(words) - 1)
                    yield
                    while not (yield src.ready):
                        yield
            yield src.valid.eq(0)
        def read(cycles):
            sink = dut.bin.sink
            cur = []
            yield sink.ready.eq(1)
            for _ in range(cycles):
                yield
                if (yield sink.valid):
                    d = (yield sink.data)
                    cur += list(d.to_bytes(wb, "little"))
                    if (yield sink.last):
                        res["ntbs"].append(cur)
                        cur = []
            yield sink.ready.eq(0)
        def activate():
            yield dut.ep0.configured.eq(1)
            yield dut.ep0.interface.eq(1)
            yield dut.ep0.alt_setting.eq(1)
            yield dut.ep0.set_interface.eq(1)
            yield
            yield dut.ep0.set_interface.eq(0)
            for _ in range(3000):
                yield
        def gen():
            yield from activate()
            yield from scenario(dut, send, read, res)
        run_simulation(dut, gen(), clocks={"sys": 16, "eth_tx": 16, "eth_rx": 16})
        return [d for n in res["ntbs"] for d in parse_ntb16(n)], dut

    def test_ingress_overrun_drops_whole_frames(self):
        rng = random.Random(14)
        frames = [[rng.randrange(256) for _ in range(400)] for _ in range(12)]
        def sc(dut, send, read, res):
            # Host not reading: 12 frames of 400 B into a 4 KB ring, then read everything.
            for i in range(0, 12, 4):
                yield from send(ntb16_linux(frames[i:i+4], max_datagrams=4))
            for _ in range(4000):
                yield
            res["drops"] = 0
            yield from read(6000)
        got, _ = self.run_policy(sc)
        self.assertTrue(0 < len(got) < len(frames), len(got))
        for g in got:
            self.assertIn(g, [pad60(f) for f in frames]) # Intact frames only.

    def test_link_down_flushes(self):
        rng = random.Random(15)
        old = [[rng.randrange(256) for _ in range(200)] for _ in range(3)]
        new = [[rng.randrange(256) for _ in range(150)] for _ in range(2)]
        def sc(dut, send, read, res):
            yield from send(ntb16(old))   # Queued in the ring (host not reading).
            for _ in range(2000):
                yield
            yield dut.pma.link.eq(0)      # Line down: block lock and PCS status lost.
            for _ in range(3000):
                yield
            yield dut.pma.link.eq(1)
            for _ in range(5000):
                if (yield dut.dp.link_up):
                    break
                yield
            yield from send(ntb16(new))
            for _ in range(2000):
                yield
            yield from read(4000)
        got, _ = self.run_policy(sc)
        self.assertEqual(got, [pad60(f) for f in new])

    # Regressions (cdc_ncm kernel harness, sim/ncm_dut: RX dead after a replug/re-enumeration): the
    # function reset (IN builder abort) put the ring release pointer back to 0 while the RX
    # framer's write pointer stayed; with the write pointer in the last max-size frame of the
    # ring, the computed room stayed below one frame and every received frame was dropped for
    # good. Also an eth_rx-only reset (CDR lock loss on the board) left the descriptor FIFO read
    # pointer behind its reset write pointer (garbage level). Ring: 512 words, 7 x 400 B frames
    # consumed first (write pointer ~360, in the last 195 words).
    def ring_end_case(self, event):
        rng = random.Random(17)
        warm = [[rng.randrange(256) for _ in range(400)] for _ in range(7)]
        new  = [[rng.randrange(256) for _ in range(150)] for _ in range(2)]
        def sc(dut, send, read, res):
            yield from send(ntb16(warm[:4]))
            yield from send(ntb16(warm[4:]))
            for _ in range(2000):
                yield
            yield from read(4000)           # Consumed: the ring is empty, its pointers ~360.
            res["warm"] = len(res["ntbs"])
            yield from event(dut)
            for _ in range(5000):
                if (yield dut.dp.link_up) and (yield dut.dp.active):
                    break
                yield
            for _ in range(100):            # Host: next transfer after the Status stage.
                yield
            yield from send(ntb16(new))
            for _ in range(2000):
                yield
            yield from read(4000)
        got, _ = self.run_policy(sc)
        self.assertEqual(got[:len(warm)], [pad60(f) for f in warm])
        self.assertEqual(got[len(warm):], [pad60(f) for f in new])

    def test_reenumerate_with_ring_pointers_at_end(self):
        def event(dut):
            yield dut.ep0.configured.eq(0)
            for _ in range(500):
                yield
            yield dut.ep0.configured.eq(1)
            yield dut.ep0.set_interface.eq(1)
            yield
            yield dut.ep0.set_interface.eq(0)
        self.ring_end_case(event)

    def test_alt_setting_reselected_with_ring_pointers_at_end(self):
        def event(dut):
            # SET_INTERFACE(1, 1) again (a function reset without an alternate setting change).
            yield dut.ep0.set_interface.eq(1)
            yield
            yield dut.ep0.set_interface.eq(0)
        self.ring_end_case(event)

    def test_line_errors_with_ring_pointers_at_end(self):
        def event(dut):
            yield dut.pma.link.eq(0)      # Block lock lost, CDR still locked (no eth_rx reset).
            for _ in range(3000):
                yield
            yield dut.pma.link.eq(1)
        self.ring_end_case(event)

    def test_cdr_loss_resets_ring_with_pointers_at_end(self):
        def event(dut):
            yield dut.pma.link.eq(0)      # No light: CDR lock lost, eth_rx domain in reset.
            yield dut.pma.cd_eth_rx.rst.eq(1)
            for _ in range(3000):
                yield
            yield dut.pma.cd_eth_rx.rst.eq(0)
            yield dut.pma.link.eq(1)
        self.ring_end_case(event)

    def test_usb_reenumerate_flushes(self):
        rng = random.Random(16)
        old = [[rng.randrange(256) for _ in range(200)] for _ in range(3)]
        new = [[rng.randrange(256) for _ in range(150)] for _ in range(2)]
        def sc(dut, send, read, res):
            yield from send(ntb16(old))
            for _ in range(2000):
                yield
            # Re-enumeration: unconfigured, configured, alternate setting 1 again.
            yield dut.ep0.configured.eq(0)
            for _ in range(500):
                yield
            yield dut.ep0.configured.eq(1)
            yield dut.ep0.set_interface.eq(1)
            yield
            yield dut.ep0.set_interface.eq(0)
            for _ in range(500):
                yield
            yield from send(ntb16(new))
            for _ in range(2000):
                yield
            yield from read(4000)
        got, _ = self.run_policy(sc)
        self.assertEqual(got, [pad60(f) for f in new])
