#
# OpenSFP-USB rev2: NCM10GDatapath throughput at the product clocks, both directions at once.
#
# Clocks: sys 125 MHz (8.000 ns, USB Gen 1 32-bit core and endpoints), eth_tx 161.13 MHz (6.206 ns,
# 10.3125 Gb/s / 64, gearbox clock enable 32/33), eth_rx 156.25 MHz (6.400 ns = 6.206 x 33/32: the
# 64b/66b payload rate without the gearbox gap). Simulated in ps.
#
# Host model (Linux cdc_ncm, USB 3.2 Gen 1 link):
#   - OUT: NTB16s as Linux builds them (NDP16 first with room for 40 entries, padded to
#     dwNtbOutMaxSize 8192 when longer than tx_max - 3 x 1024, no ZLP: 5 x 1514-byte frames per NTB);
#   - IN: transfers of dwNtbInMaxSize 16384 (Linux CDC_NCM_NTB_DEF_SIZE_RX, SET_NTB_INPUT_SIZE);
#   - link pacing per 1024-byte data packet, each direction: 256 words + LINK_GAP idle cycles
#     (DPH 20 B + DPP framing/CRC 12 B = 8 cycles, ACK TP + LGOOD/LCRD of the opposite direction's
#     packet ~36 B = 9 cycles, SKP ordered sets ~0.6 % = 2 cycles): 3.72 Gb/s of NTB bytes per
#     direction while both directions run (the bidirectional worst case of Gen 1's 4.0 Gb/s).
#     IN_XFER_GAP idle cycles after each IN transfer (xHCI TD completion -> next queued TD).
# Line: the link partner sends 1514-byte frames back to back (12-byte IFG, ~9.7 Gb/s) as scrambled
# Clause 49 blocks; TX blocks are decoded (Clause 49 block types) and FCS-checked (zlib).
# Payload = Ethernet frame bytes without FCS (NCM datagrams). iperf3 TCP goodput at MTU 1500 is
# x 1448/1514.
# MIT License.

import os
import sys
import random
import unittest
import zlib

from migen import *

from litex.gen import *

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))


from test_datapath10g import EP0Stub, EPStub, pad60
from test.test_core_cdc_ncm import ntb16_linux, parse_ntb16

from ip.datapath10g import NCM10GDatapath

SYS_PS, ETH_TX_PS, ETH_RX_PS = 8000, 6206, 6400
LINK_GAP    = 19   # Idle sys cycles per 1024-byte data packet (see header).
IN_XFER_GAP = 125  # Idle sys cycles after each IN transfer (1 us).
FRAME       = 1514
NTB_OUT     = 8192
NTB_IN      = 16384

class PMAModel(LiteXModule):
    """PMA stand-in: tx_ce (gearbox 32/33), rx_data/rx_header driven by the line model (one block
    per eth_rx cycle). Blocks are encoded/scrambled/decoded in Python (IEEE 802.3 Clause 49): the
    LiteEth XGMII encoder/decoder in a Migen simulation is ~100x slower than the DUT."""
    def __init__(self):
        self.cd_eth_tx = ClockDomain("eth_tx")
        self.cd_eth_rx = ClockDomain("eth_rx")
        self.tx_data, self.tx_header, self.tx_ce = Signal(64), Signal(2), Signal()
        self.rx_data, self.rx_header, self.rx_ce = Signal(64), Signal(2), Signal(reset=1)
        self.rx_slip = Signal()
        count = Signal(6)
        self.sync.eth_tx += If(count == 32, count.eq(0)).Else(count.eq(count + 1))
        self.comb += self.tx_ce.eq(count != 32)

SYNC_DATA, SYNC_CTRL = 0b10, 0b01 # Encoded-level headers (ip/eth10g.py convention).
BT_START_0, BT_START_4, BT_IDLE = 0x78, 0x33, 0x1e
BT_TERM = [0x87, 0x99, 0xaa, 0xb4, 0xcc, 0xd2, 0xe1, 0xff]

def frame_blocks(frame):
    """Clause 49 blocks (header, 64-bit payload, lane 0 in bits 0-7) of one frame with its FCS,
    Start in lane 0, Terminate, then idle blocks for a >= 12-byte IFG."""
    fcs = zlib.crc32(bytes(frame)).to_bytes(4, "little")
    b = [0x55]*6 + [0xd5] + list(frame) + list(fcs)
    blocks = [(SYNC_CTRL, BT_START_0 | (int.from_bytes(bytes(b[:7]), "little") << 8))]
    b = b[7:]
    while len(b) >= 8:
        blocks.append((SYNC_DATA, int.from_bytes(bytes(b[:8]), "little")))
        b = b[8:]
    k = len(b)
    blocks.append((SYNC_CTRL, BT_TERM[k] | (int.from_bytes(bytes(b), "little") << 8)))
    if 7 - k < 12:
        blocks.append((SYNC_CTRL, BT_IDLE))
        if 7 - k + 8 < 12:
            blocks.append((SYNC_CTRL, BT_IDLE))
    return blocks

class Scrambler:
    """Clause 49.2.6 self-synchronizing scrambler (1 + x^39 + x^58), payload LSB first, then the
    bit reversal of LiteEth's PCSTXInterface (serdes order)."""
    def __init__(self):
        self.s = 2**58 - 1
    def __call__(self, hdr, data):
        out, s = 0, self.s
        for i in range(64):
            o = ((data >> i) & 1) ^ ((s >> 38) & 1) ^ ((s >> 57) & 1)
            s = ((s << 1) | o) & (2**58 - 1)
            out |= o << (63 - i)        # Bit reversed.
        self.s = s
        return ((hdr & 1) << 1) | (hdr >> 1), out

class DUT(LiteXModule):
    def __init__(self):
        self.ep0   = EP0Stub()
        self.bin   = EPStub(32)
        self.bout  = EPStub(32)
        self.notif = EPStub(32)
        self.pma   = pma = PMAModel()
        self.dp = dp = NCM10GDatapath(self.ep0, self.bin, self.bout, self.notif, pma,
            bank_words=1024, ring_words=2048, ntb_in_default=NTB_IN, count_125us=256) # > one frame of blocks

def measure(nntb=8, nin=60, link_gap=LINK_GAP, in_xfer_gap=IN_XFER_GAP, seed=20, max_cycles=200000):
    rng = random.Random(seed)
    dut = DUT()
    out_frames = [[rng.randrange(256) for _ in range(FRAME)] for _ in range(5*nntb)]
    ntbs = [ntb16_linux(out_frames[i:i+5], seq=i//5, pad_to=NTB_OUT)
        for i in range(0, len(out_frames), 5)]
    assert all(len(n) == NTB_OUT for n in ntbs)
    res = dict(t=[0], out_t0=None, out_t1=None, out_stall=0, in_t=[], in_ntbs=[], wire_out=[],
        wire_out_t=[], line_sent=[], done=False)
    t = res["t"]
    def clock():
        yield "passive"
        while True:
            t[0] += 1
            yield
    def configure():
        yield dut.ep0.configured.eq(1)
        yield dut.ep0.interface.eq(1)
        yield dut.ep0.alt_setting.eq(1)
        yield dut.ep0.set_interface.eq(1)
        yield
        yield dut.ep0.set_interface.eq(0)
    def host_out():
        yield from configure()
        while not (yield dut.dp.link_up):
            yield
        for _ in range(500):
            yield
        src = dut.bout.source
        res["out_t0"] = t[0]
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
                        res["out_stall"] += 1
                        yield
                yield src.valid.eq(0)
                for _ in range(link_gap):
                    yield
        res["out_t1"] = t[0]
    def host_in():
        sink = dut.bin.sink
        cur, words = [], 0
        while sum(len(parse_ntb16(n)) for n in res["in_ntbs"]) < nin:
            yield sink.ready.eq(1)
            yield
            if (yield sink.valid):
                cur += list((yield sink.data).to_bytes(4, "little")[:bin((yield sink.be)).count("1")])
                words += 1
                last = (yield sink.last)
                if words == 256 or last:
                    yield sink.ready.eq(0)
                    for _ in range(link_gap + (in_xfer_gap if last else 0)):
                        yield
                    words = 0
                if last:
                    res["in_ntbs"].append(cur)
                    res["in_t"].append(t[0])
                    cur = []
        res["done"] = True
    def notif():
        yield "passive"
        yield dut.notif.sink.ready.eq(1)
    def line_rx():
        # Link partner: back to back frames (12-byte IFG), scrambled blocks every eth_rx cycle.
        yield "passive"
        scr = Scrambler()
        while True:
            f = [rng.randrange(256) for _ in range(FRAME)]
            res["line_sent"].append(f)
            for h, d in frame_blocks(f):
                h, d = scr(h, d)
                yield dut.pma.rx_header.eq(h)
                yield dut.pma.rx_data.eq(d)
                yield
    def wire_tx():
        # DUT blocks (encoded level, before its scrambler) decoded per Clause 49.
        yield "passive"
        cur, prev_ce = None, 0
        txf = dut.dp.txf
        while True:
            yield
            ce = (yield dut.pma.tx_ce)
            if prev_ce:
                h, d = (yield txf.block_hdr), (yield txf.block_data)
                by = list(d.to_bytes(8, "little"))
                if h == SYNC_CTRL and by[0] in (BT_START_0, BT_START_4):
                    cur = by[1:] if by[0] == BT_START_0 else by[5:]
                elif h == SYNC_DATA and cur is not None:
                    cur += by
                elif h == SYNC_CTRL and by[0] in BT_TERM and cur is not None:
                    cur += by[1:1 + BT_TERM.index(by[0])]
                    fr = bytes(cur)
                    assert fr[:7] == bytes([0x55]*6 + [0xd5]), "preamble"
                    fr = fr[7:]
                    assert zlib.crc32(fr[:-4]).to_bytes(4, "little") == fr[-4:], "TX FCS"
                    res["wire_out"].append(list(fr[:-4]))
                    res["wire_out_t"].append(t[0])
                    cur = None
            prev_ce = ce
    def stop():
        while not (res["done"] and res["out_t1"] is not None and
                   len(res["wire_out"]) >= len(out_frames)):
            assert t[0] < max_cycles, (f"timeout: link_up {(yield dut.dp.link_up)} out_t1 "
                f"{res['out_t1']} wire_out {len(res['wire_out'])}/{len(out_frames)} in_ntbs "
                f"{len(res['in_ntbs'])} line_sent {len(res['line_sent'])}")
            yield
    run_simulation(dut, {"sys": [clock(), host_out(), host_in(), notif(), stop()],
                         "eth_rx": [line_rx()], "eth_tx": [wire_tx()]},
        clocks={"sys": SYS_PS, "eth_tx": ETH_TX_PS, "eth_rx": ETH_RX_PS})
    # Host -> wire: every frame on the wire, in order, intact (FCS checked above).
    assert res["wire_out"] == out_frames
    out_payload = 8*FRAME*len(out_frames)
    out_s = (res["out_t1"] - res["out_t0"])*SYS_PS*1e-12
    # Wire -> host: delivered datagrams are line frames in order (drops allowed: ring full);
    # rate over the NTBs after the first (steady state).
    got = [d for n in res["in_ntbs"] for d in parse_ntb16(n)]
    it = iter(res["line_sent"])
    assert all(any(g == pad60(s) for s in it) for g in got), "IN datagrams not in line order"
    in_payload = 8*sum(len(d) for n in res["in_ntbs"][1:] for d in parse_ntb16(n))
    in_s = (res["in_t"][-1] - res["in_t"][0])*SYS_PS*1e-12
    return dict(out_gbps=out_payload/out_s/1e9, in_gbps=in_payload/in_s/1e9,
        out_stall=res["out_stall"], in_ntbs=len(res["in_ntbs"]),
        in_dg_per_ntb=len(got)/len(res["in_ntbs"]), line_sent=len(res["line_sent"]),
        in_frames=len(got))

def link_ceiling(gap):
    return 4.0*1024/(1024 + 4*gap)

@unittest.skipUnless(os.environ.get("OPENSFP_SLOW"), "slow (set OPENSFP_SLOW=1)")
class TestThroughput(unittest.TestCase):
    def test_both_directions_3gbps(self):
        r = measure()
        print(f"\nlink model: {link_ceiling(LINK_GAP):.2f} Gb/s of NTB bytes per direction "
              f"(gap {LINK_GAP} cycles/packet, IN transfer gap {IN_XFER_GAP} cycles)\n"
              f"host->wire: {r['out_gbps']:.3f} Gb/s payload (Linux 8192-byte NTBs, 5 x {FRAME}), "
              f"{r['out_stall']} stall cycles\n"
              f"wire->host: {r['in_gbps']:.3f} Gb/s payload ({r['in_ntbs']} NTBs, "
              f"{r['in_dg_per_ntb']:.1f} datagrams/NTB, {r['in_frames']} of {r['line_sent']} line "
              f"frames delivered)\n"
              f"iperf3 TCP goodput equivalent: {r['out_gbps']*1448/1514:.2f} / "
              f"{r['in_gbps']*1448/1514:.2f} Gb/s")
        self.assertGreaterEqual(r["out_gbps"], 3.0)
        self.assertGreaterEqual(r["in_gbps"], 3.0)

if __name__ == "__main__":
    unittest.main()
