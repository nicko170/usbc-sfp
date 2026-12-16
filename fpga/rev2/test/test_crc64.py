#
# OpenSFP-USB rev2: 64-bit CRC-32 engines vs zlib.crc32 (external reference).
# MIT License.

import os
import sys
import random
import zlib
import unittest

from migen import *

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ip.crc import CRC32Gen64, CRC32Check64, init_for_leading

def frame_words(frame, s, lead, trail=None):
    """Words (8 bytes) of a frame starting at byte s of its first word, lead(s)/trail(n) bytes
    around it."""
    trail = trail or lead
    buf = bytearray(lead(s)) + bytearray(frame)
    pad = (-len(buf)) % 8
    buf += bytearray(trail(pad))
    words = [int.from_bytes(buf[i:i+8], "little") for i in range(0, len(buf), 8)]
    e = (s + len(frame)) % 8
    masks = []
    for j in range(len(words)):
        m = 0xff
        if j == 0:
            m &= (0xff << s) & 0xff
        if j == len(words) - 1 and e:
            m &= (1 << e) - 1
        masks.append(m)
    return words, masks, (8 - e) % 8

class TestCRC64(unittest.TestCase):
    def test_generator(self):
        rng = random.Random(1)
        cases = [(rng.randrange(14, 400), rng.choice([0, 4])) for _ in range(12)] + [(1514, 0), (1518, 4)]
        cases += [(n, s) for n in range(14, 24) for s in (0, 4)]
        dut = CRC32Gen64()
        results = []
        def gen():
            for n, s in cases:
                frame = bytes(rng.randrange(256) for _ in range(n))
                words, masks, pad = frame_words(frame, s, lambda k: bytes(rng.randrange(256) for _ in range(k)))
                yield dut.s4.eq(s == 4)
                yield dut.init.eq(1)
                yield
                yield dut.init.eq(0)
                for j, (w, m) in enumerate(zip(words, masks)):
                    yield dut.valid.eq(1)
                    yield dut.data.eq(w)
                    yield dut.mask.eq(m)
                    yield dut.last.eq(j == len(words) - 1)
                    yield dut.pad.eq(pad)
                    # Random gaps.
                    yield
                    if rng.random() < 0.2:
                        yield dut.valid.eq(0)
                        yield
                yield dut.valid.eq(0)
                yield dut.last.eq(0)
                while not (yield dut.done):
                    yield
                results.append(((yield dut.value), zlib.crc32(frame)))
        run_simulation(dut, gen())
        for got, ref in results:
            self.assertEqual(got, ref)

    def test_checker(self):
        rng = random.Random(2)
        preamble = [0x55, 0x55, 0x55, 0xd5]
        inits = [init_for_leading([]), init_for_leading(preamble)]
        dut = CRC32Check64(inits)
        cases = []
        for _ in range(24):
            n = rng.randrange(60, 300) if _ else 1518
            s = rng.choice([0, 4])
            bad = rng.random() < 0.3
            cases.append((n, s, bad))
        results = []
        def gen():
            for n, s, bad in cases:
                frame = bytearray(rng.randrange(256) for _ in range(n))
                frame += zlib.crc32(frame).to_bytes(4, "little")
                if bad:
                    frame[rng.randrange(len(frame))] ^= 1 << rng.randrange(8)
                # Leading bytes: preamble (s=4), trailing bytes zero (as the RX framer produces).
                words, masks, pad = frame_words(frame, s, lambda k: bytes(preamble[:k]), lambda k: bytes(k))
                yield dut.sel.eq(s == 4)
                for j, w in enumerate(words):
                    yield dut.init.eq(j == 0)
                    yield dut.valid.eq(1)
                    yield dut.data.eq(w)
                    yield dut.last.eq(j == len(words) - 1)
                    yield dut.pad.eq(pad)
                    yield
                yield dut.valid.eq(0)
                yield dut.init.eq(0)
                yield dut.last.eq(0)
                while not (yield dut.done):
                    yield
                results.append(((yield dut.ok), not bad))
                # Back-to-back: the next frame init right after done.
        run_simulation(dut, gen())
        for got, ref in results:
            self.assertEqual(got, ref)

if __name__ == "__main__":
    unittest.main()
