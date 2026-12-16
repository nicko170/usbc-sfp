#
# OpenSFP-USB rev2: 10GBASE-R frame engines (ip/eth10g.py) against LiteEth's 64b/66b decoder and
# encoder (external reference: liteeth.phy.serial.baser.pcs XGMIIBaseRDecoder/Encoder), zlib FCS,
# and NTB16s from the upstream usb3_pipe CDC-NCM test helpers (ntb16, ntb16_linux).
# MIT License.

import os
import sys
import random
import struct
import zlib
import unittest

from migen import *

from litex.gen import *

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "third_party", "usb3_pipe"))

from liteeth.phy.serial.baser.pcs.decoder import XGMIIBaseRDecoder
from liteeth.phy.serial.baser.pcs.encoder import XGMIIBaseREncoder

from test.test_core_cdc_ncm import ntb16, ntb16_linux

from ip.eth10g import NTBTXFramer, RXFramer, rx_descriptor_layout

XGMII_IDLE, XGMII_START, XGMII_TERM = 0x07, 0xfb, 0xfd

def frames_from_xgmii(words):
    """XGMII (data, ctrl) words -> list of (frame bytes without FCS, fcs_ok, start lane)."""
    out = []
    cur = None
    for d, c in words:
        for lane in range(8):
            byte = (d >> (8*lane)) & 0xff
            ctl  = (c >> lane) & 1
            if cur is None:
                if ctl and byte == XGMII_START:
                    cur = {"bytes": [], "lane": lane}
                elif not ctl:
                    raise AssertionError("data outside a frame")
                continue
            if ctl:
                assert byte == XGMII_TERM, f"unexpected control {byte:#x} in frame"
                b = bytes(cur["bytes"])
                assert b[:7] == bytes([0x55]*6 + [0xd5]), b[:8].hex()
                body = b[7:]
                out.append((body[:-4], zlib.crc32(body[:-4]) == int.from_bytes(body[-4:], "little"),
                    cur["lane"]))
                cur = None
            else:
                cur["bytes"].append(byte)
    return out

class TXDUT(LiteXModule):
    def __init__(self, ntbs, bank_words=256):
        words = []
        for ntb in ntbs:
            buf = bytes(ntb) + bytes(8*bank_words - len(ntb))
            words += [int.from_bytes(buf[i:i+8], "little") for i in range(0, len(buf), 8)]
        self.mem = mem = Memory(64, len(words), init=words)
        port = mem.get_port(has_re=True)
        self.specials += mem, port
        self.framer = framer = CEInserter()(NTBTXFramer(bank_words=bank_words, nbanks=len(ntbs)))
        self.decoder = decoder = CEInserter()(XGMIIBaseRDecoder())
        self.comb += [
            port.adr.eq(framer.rd_adr),
            port.re.eq(framer.ce),
            framer.rd_dat.eq(port.dat_r),
            decoder.ce.eq(framer.ce),
            decoder.encoded_rx_data.eq(framer.block_data),
            decoder.encoded_rx_hdr.eq(framer.block_hdr),
        ]

def run_tx(ntbs, bank_words=256, ce_gaps=False, seed=0):
    rng = random.Random(seed)
    dut = TXDUT(ntbs, bank_words)
    xgmii, events = [], {"frame": 0, "bad_ntb": 0, "bad_dg": 0, "bad_block": 0}
    def gen():
        for b, ntb in enumerate(ntbs):
            yield dut.framer.bank_sel.eq(b)
            yield dut.framer.bank_len.eq(len(ntb))
            yield dut.framer.bank_valid.eq(1)
            done = False
            for _ in range(20000):
                ce = 1 if not ce_gaps else int(rng.random() > 0.3)
                yield dut.framer.ce.eq(ce)
                yield
                if ce:
                    for k in ["frame", "bad_ntb", "bad_dg"]:
                        events[k] += (yield getattr(dut.framer, "ev_" + k))
                    if (yield dut.framer.bank_done):
                        done = True
                        break
            assert done
            yield dut.framer.bank_valid.eq(0)
        # Drain.
        for _ in range(40):
            yield dut.framer.ce.eq(1)
            yield
    def mon():
        yield "passive"
        while True:
            if (yield dut.framer.ce):
                xgmii.append(((yield dut.decoder.xgmii_rxd), (yield dut.decoder.xgmii_rxc)))
                events["bad_block"] += (yield dut.decoder.rx_bad_block)
            yield
    run_simulation(dut, [gen(), mon()])
    # First words: decoder pipeline reset values.
    while xgmii and xgmii[0][1] != 0xff:
        xgmii.pop(0)
    return frames_from_xgmii(xgmii), events

def pad60(d):
    return bytes(d) + bytes(max(0, 60 - len(d)))

class TestTXFramer(unittest.TestCase):
    def check(self, ntbs, expected, **kw):
        frames, ev = run_tx(ntbs, **kw)
        self.assertEqual(ev["bad_block"], 0)
        self.assertEqual([f[0] for f in frames], [pad60(d) for d in expected])
        self.assertTrue(all(f[1] for f in frames))
        return frames, ev

    def test_linux_batched(self):
        rng = random.Random(3)
        dgs = [bytes(rng.randrange(256) for _ in range(n)) for n in [60, 1514, 61, 62, 63, 100, 777, 1000]]
        ntb = ntb16_linux(dgs, max_datagrams=16)
        frames, ev = self.check([ntb], dgs, bank_words=1024)
        self.assertEqual(ev["frame"], len(dgs))
        # Both start lanes used (4-byte aligned datagrams at byte 0 or 4 of a word).
        self.assertEqual({f[2] for f in frames}, {0, 4})

    def test_ndp_at_end_chained_and_short_datagrams(self):
        rng = random.Random(4)
        dgs = [bytes(rng.randrange(256) for _ in range(n)) for n in [14, 42, 59, 60, 64, 65, 66, 67, 68, 69, 70, 71]]
        ntb = ntb16(dgs, split=5)
        self.check([ntb], dgs, bank_words=256, ce_gaps=True)

    def test_every_length_both_alignments(self):
        rng = random.Random(5)
        ntbs = []
        expected = []
        for base in range(56, 76, 8):
            dgs = [bytes(rng.randrange(256) for _ in range(base + k)) for k in range(8)]
            ntbs.append(ntb16(dgs, split=8))
            expected += dgs
        self.check(ntbs, expected, bank_words=128)

    def test_malformed_dropped_next_ok(self):
        rng = random.Random(6)
        good = [bytes(rng.randrange(256) for _ in range(100))]
        bad_sig = ntb16(good); bad_sig[0] ^= 0xff
        bad_ndp = ntb16(good); bad_ndp[struct.unpack_from("<H", bytes(bad_ndp), 10)[0]] ^= 0xff
        long_blk = bytearray(ntb16(good)); struct.pack_into("<H", long_blk, 8, 4000)
        past = bytearray(ntb16(good))
        ndp = struct.unpack_from("<H", past, 10)[0]
        struct.pack_into("<H", past, ndp + 8, len(past) - 10) # Datagram index past the block.
        over = [bytes(1519)]
        ntbs = [bad_sig, bad_ndp, list(long_blk), list(past), ntb16(over), ntb16(good)]
        frames, ev = run_tx(ntbs, bank_words=256)
        self.assertEqual([f[0] for f in frames], [pad60(good[0])])
        self.assertEqual(ev["bad_ntb"], 3)
        self.assertEqual(ev["bad_dg"], 2)

# RX -----------------------------------------------------------------------------------------------

def xgmii_frame_words(frames, rng, lane4_ratio=0.5, corrupt=()):
    """XGMII words carrying frames (bytes without FCS: FCS appended), start lane 0 or 4, random
    IFG (>= 12 bytes), idles before/after."""
    stream = [(XGMII_IDLE, 1)]*24
    for n, f in enumerate(frames):
        body = bytearray(f) + zlib.crc32(f).to_bytes(4, "little")
        if n in corrupt:
            body[rng.randrange(len(body))] ^= 0x10
        # Align the start: lane 0 or 4.
        lane = 4 if rng.random() < lane4_ratio else 0
        while (len(stream) % 8) != lane:
            stream.append((XGMII_IDLE, 1))
        stream += [(XGMII_START, 1)] + [(0x55, 0)]*6 + [(0xd5, 0)] + [(b, 0) for b in body]
        stream += [(XGMII_TERM, 1)] + [(XGMII_IDLE, 1)]*(11 + rng.randrange(8))
    while len(stream) % 8:
        stream.append((XGMII_IDLE, 1))
    stream += [(XGMII_IDLE, 1)]*64
    words = []
    for i in range(0, len(stream), 8):
        d = sum(b << (8*k) for k, (b, c) in enumerate(stream[i:i+8]))
        c = sum(c << k for k, (b, c) in enumerate(stream[i:i+8]))
        words.append((d, c))
    return words

class RXDUT(LiteXModule):
    def __init__(self, ring_words=512):
        self.encoder = encoder = XGMIIBaseREncoder()
        self.framer  = framer  = RXFramer(ring_words)
        self.mem = mem = Memory(64, ring_words)
        port = mem.get_port(write_capable=True)
        self.specials += mem, port
        self.comb += [
            framer.block_data.eq(encoder.encoded_tx_data),
            framer.block_hdr.eq(encoder.encoded_tx_hdr),
            framer.block_lock.eq(1),
            framer.desc_room.eq(1),
            port.adr.eq(framer.wr_adr), port.dat_w.eq(framer.wr_dat), port.we.eq(framer.wr_we),
        ]

def run_rx(words, ring_words=512, release=True, gaps=False, seed=0):
    rng = random.Random(seed)
    dut = RXDUT(ring_words)
    aw = log2_int(ring_words)
    descs = []
    ring = {}
    ev = {"frame": 0, "crc": 0, "error": 0, "drop": 0}
    def gen():
        yield dut.framer.rel_adr.eq(ring_words - 1)
        for d, c in words:
            # Encoder input registered: block valid one cycle later; gaps between blocks.
            yield dut.encoder.xgmii_txd.eq(d)
            yield dut.encoder.xgmii_txc.eq(c)
            yield dut.framer.block_valid.eq(1)
            yield
            if gaps and rng.random() < 0.3:
                yield dut.framer.block_valid.eq(0)
                yield
        yield dut.framer.block_valid.eq(0)
        for _ in range(8):
            yield
    def mon():
        yield "passive"
        rel = ring_words - 1
        while True:
            if (yield dut.framer.wr_we):
                ring[(yield dut.framer.wr_adr)] = (yield dut.framer.wr_dat)
            if (yield dut.framer.desc_valid):
                raw = (yield dut.framer.desc_data)
                f = {}
                for name, n in rx_descriptor_layout(aw):
                    f[name] = raw & ((1 << n) - 1); raw >>= n
                # Frame bytes from the ring.
                buf = b"".join(ring.get((f["start"] + k) % ring_words, 0).to_bytes(8, "little")
                    for k in range(f["words"]))
                f["bytes"] = buf[4*f["s4"]:4*f["s4"] + f["len"]]
                descs.append(f)
                if release:
                    rel = (f["start"] + f["words"] - 1) % ring_words
                    yield dut.framer.rel_adr.eq(rel)
            for k in ev:
                ev[k] += (yield getattr(dut.framer, "ev_" + k))
            yield
    run_simulation(dut, [gen(), mon()])
    return descs, ev

class TestRXFramer(unittest.TestCase):
    def test_frames_both_lanes_all_lengths(self):
        rng = random.Random(7)
        frames = [bytes(rng.randrange(256) for _ in range(n)) for n in list(range(60, 76)) + [1514, 1518, 333]]
        descs, ev = run_rx(xgmii_frame_words(frames, rng), gaps=True)
        self.assertEqual(len(descs), len(frames))
        for f, d in zip(frames, descs):
            self.assertEqual(d["ok"], 1)
            self.assertEqual(d["bytes"][:-4], f)
        self.assertEqual({d["s4"] for d in descs}, {0, 1})
        self.assertEqual(ev["frame"], len(frames))

    def test_crc_runt_oversize_flagged(self):
        rng = random.Random(8)
        frames = [bytes(rng.randrange(256) for _ in range(n)) for n in [100, 100, 59, 1519, 200]]
        descs, ev = run_rx(xgmii_frame_words(frames, rng, corrupt=(1,)))
        self.assertEqual([d["ok"] for d in descs], [1, 0, 0, 0, 1])
        self.assertEqual(ev["crc"], 1)
        self.assertEqual(ev["error"], 2)
        self.assertEqual(descs[4]["bytes"][:-4], frames[4])

    def test_ring_full_drops_whole_frames(self):
        rng = random.Random(9)
        frames = [bytes(rng.randrange(256) for _ in range(1000)) for _ in range(6)]
        descs, ev = run_rx(xgmii_frame_words(frames, rng), ring_words=512, release=False)
        # 512 words: 3 frames of 126 words fit with room for a maximum frame at each start.
        self.assertTrue(ev["drop"] > 0)
        self.assertEqual(len(descs) + ev["drop"], len(frames))
        for d in descs:
            self.assertEqual(d["ok"], 1)
            self.assertIn(d["bytes"][:-4], frames)

if __name__ == "__main__":
    unittest.main()
