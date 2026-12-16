#
# OpenSFP-USB rev2: 1000BASE-X MAC (ip/mac1g.py) against IEEE 802.3 framing with zlib's CRC-32:
# TX byte stream = 7 x 0x55, 0xD5, datagram zero padded to 60, FCS (LE), >= 12 idle cycles;
# RX frames written to the ring with their FCS, descriptors for good frames only.
# MIT License.

import os
import sys
import random
import unittest
import zlib

from migen import *

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from ip.mac1g import MAC1GTX, MAC1GRX
from ip.eth10g import rx_descriptor_layout

def fcs(b):
    return list(zlib.crc32(bytes(b)).to_bytes(4, "little"))

def eth_bytes(frame):
    f = list(frame) + [0]*max(0, 60 - len(frame))
    return [0x55]*7 + [0xd5] + f + fcs(f)

class TestMAC1GTX(unittest.TestCase):
    def test_frames_padding_fcs_gap(self):
        rng = random.Random(1)
        frames = [[rng.randrange(256) for _ in range(n)] for n in
            [14, 59, 60, 61, 62, 63, 64, 100, 1514, 1518, 17, 18, 19]]
        dut = MAC1GTX()
        out = []
        def src():
            for f in frames:
                words = [f[i:i+4] for i in range(0, len(f), 4)]
                for j, w in enumerate(words):
                    yield dut.sink.valid.eq(1)
                    yield dut.sink.data.eq(int.from_bytes(bytes(w) + bytes(4 - len(w)), "little"))
                    yield dut.sink.be.eq((1 << len(w)) - 1)
                    yield dut.sink.last.eq(j == len(words) - 1)
                    yield
                    while not (yield dut.sink.ready):
                        yield
                yield dut.sink.valid.eq(0)
                for _ in range(rng.randrange(3)):
                    yield
        def snk():
            # PCS-like ready: 1 (a /S/ cycle consumes the first preamble byte, as LiteEth PCSTX).
            yield dut.source.ready.eq(1)
            gap = 100
            for _ in range(len(frames)*2000):
                yield
                if (yield dut.source.valid):
                    if gap:
                        out.append(("gap", gap))
                        out.append([])
                    gap = 0
                    out[-1].append((yield dut.source.data))
                    self.assertEqual((yield dut.ev_underrun), 0)
                else:
                    gap += 1
                if sum(isinstance(x, list) for x in out) == len(frames) and gap > 20:
                    break
        run_simulation(dut, [src(), snk()])
        got  = [x for x in out if isinstance(x, list)]
        gaps = [x[1] for x in out if isinstance(x, tuple)]
        self.assertEqual(got, [eth_bytes(f) for f in frames])
        self.assertTrue(all(g >= 12 for g in gaps), gaps)

class TestMAC1GRX(unittest.TestCase):
    def run_rx(self, streams, ring_words=512, rel_free=True):
        # rel_free: the reader consumes each frame at its descriptor; else 99 free words.
        dut = MAC1GRX(ring_words)
        aw = log2_int(ring_words)
        ring = [0]*ring_words
        descs = []
        ev = {"crc": 0, "error": 0, "drop": 0, "frame": 0}
        lay = rx_descriptor_layout(aw)
        def drive():
            yield dut.desc_room.eq(1)
            yield dut.rel_adr.eq(0 if rel_free else 100)
            for _ in range(3):
                yield
            for s, err in streams:
                for i, b in enumerate(s):
                    yield dut.sink.valid.eq(1)
                    yield dut.sink.data.eq(b)
                    yield dut.sink.last.eq(i == len(s) - 1)
                    yield dut.sink.error.eq(int(err and i == len(s)//2))
                    yield
                yield dut.sink.valid.eq(0)
                for _ in range(12):
                    yield
            for _ in range(5):
                yield
        def mon():
            yield "passive"
            while True:
                yield
                if (yield dut.wr_we):
                    ring[(yield dut.wr_adr)] = (yield dut.wr_dat)
                if (yield dut.desc_valid):
                    d, o, x = (yield dut.desc_data), 0, {}
                    for n, w in lay:
                        x[n] = (d >> o) & ((1 << w) - 1); o += w
                    descs.append(x)
                    if rel_free:
                        yield dut.rel_adr.eq((x["start"] + x["words"]) % ring_words)
                for k in ev:
                    ev[k] += (yield getattr(dut, "ev_" + k))
        run_simulation(dut, [drive(), mon()])
        frames = []
        for x in descs:
            b = b"".join(ring[(x["start"] + i) % ring_words].to_bytes(8, "little") for i in range(x["words"]))
            frames.append(list(b[:x["len"]]))
        return descs, frames, ev

    def test_good_bad_frames(self):
        rng = random.Random(2)
        good = [[rng.randrange(256) for _ in range(n)] for n in [60, 61, 64, 100, 1514, 1518, 67]]
        def wire(f, bad_fcs=False):
            b = list(f) + fcs(f)
            if bad_fcs:
                b[-1] ^= 1
            return [0x55]*7 + [0xd5] + b
        streams = [(wire(good[0]), 0), (wire(good[1]), 0), (wire(good[2], True), 0),
                   (wire(good[2]), 0), (wire(good[3]), 1), (wire(good[3]), 0),
                   (wire([1]*40), 0),                       # runt (44 bytes with FCS)
                   (wire([2]*1519), 0),                     # oversize (1523 with FCS)
                   ([0x55, 0x12, 0x34], 0),                 # garbage
                   (wire(good[4]), 0), (wire(good[5]), 0), (wire(good[6]), 0)]
        descs, frames, ev = self.run_rx(streams)
        want = [good[i] for i in [0, 1, 2, 3, 4, 5, 6]]
        self.assertEqual(frames, [f + fcs(f) for f in want])
        self.assertTrue(all(x["ok"] == 1 and x["s4"] == 0 for x in descs))
        self.assertEqual((ev["frame"], ev["crc"], ev["error"], ev["drop"]), (7, 1, 3, 0))
        # Frames packed word aligned one after the other (bad ones rewound).
        starts = [x["start"] for x in descs]
        self.assertEqual(starts[1:], [s + x["words"] for s, x in zip(starts, descs)][:-1])

    def test_no_room_drops_whole_frame(self):
        f = list(range(100))
        descs, frames, ev = self.run_rx([([0x55]*7 + [0xd5] + f + fcs(f), 0)], rel_free=False)
        self.assertEqual((descs, ev["drop"], ev["frame"]), ([], 1, 0))

if __name__ == "__main__":
    unittest.main()
