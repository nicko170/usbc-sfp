#
# OpenSFP-USB rev2: 10GBASE-R frame engines (no XGMII, no separate MAC): NTB OUT buffer -> 64b/66b
# blocks and 64b/66b blocks -> RX frame ring, with the FCS generated/checked on 64-bit words.
# MIT License.
#
# Replaces LiteEth's LiteEthMACCore + LiteEthPHYXGMII + XGMIIBaseREncoder/Decoder on this design
# (their generality - any XGMII control character in any lane, 32<->64 conversions, CDC FIFOs,
# per-byte-count CRC equations - is ~3k LUT on the GW5AT-15). LiteEth's PCS interface parts are
# reused unmodified: scrambler/descrambler, block synchronization, BER monitor, watchdog
# (liteeth.phy.serial.baser.pcs.{tx.PCSTXInterface, rx.PCSRXInterface}).
#
# Block convention ("encoded" level of LiteEth's PCS): data[0:8] = block type field / lane 0,
# bits in transmission order, header SYNC_DATA = 0b10, SYNC_CTRL = 0b01.
#
# Frames are kept 64-bit word aligned end to end: a frame starts at byte 0 or 4 of a memory word
# (NTB datagrams are 4-byte aligned) and is sent with a Start in lane 0 or lane 4 (block types 0x78
# or 0x33) so that no byte shifter is needed; received frames are written as they come (Start lane
# 0 -> frame at byte 0, Start lane 4 -> byte 4).

from migen import *
from migen.genlib.cdc import MultiReg, PulseSynchronizer

from litex.gen import *

from ip.crc import CRC32Gen64, CRC32Check64, init_for_leading

SYNC_DATA = 0b10
SYNC_CTRL = 0b01

BT_CTRL    = 0x1e
BT_START_0 = 0x78
BT_START_4 = 0x33
BT_OS_ST   = 0x66
BT_OS_4    = 0x2d
BT_OS_04   = 0x55
BT_OS_0    = 0x4b
BT_TERM    = [0x87, 0x99, 0xaa, 0xb4, 0xcc, 0xd2, 0xe1, 0xff]

PREAMBLE = [0x55]*7 + [0xd5]                       # Bytes S..SFD (S replaced by the block type).
IDLE_BLOCK   = BT_CTRL                             # Type + 8 idle codes (0x00).
START0_BLOCK = BT_START_0 | (int.from_bytes(bytes(PREAMBLE[1:]), "little") << 8)
START4_BLOCK = BT_START_4 | (int.from_bytes(bytes([0x55]*3), "little") << 40)
PRE4_WORD    = int.from_bytes(bytes([0x55, 0x55, 0x55, 0xd5]), "little") # Lanes 0-3 after 0x33.

NCMH = 0x484d434e
NCM0 = 0x304d434e

ETH_MIN_LEN  = 60   # Without FCS (shorter datagrams are zero padded).
ETH_MAX_DLEN = 1518 # Datagram (frame without FCS), VLAN tagged frames included.
ETH_MAX_LEN  = ETH_MAX_DLEN + 4

def byte_mask_from(lo, hi, i):
    """1 when lo <= byte i < hi (lo/hi: expressions, byte positions in a word, hi may be 8+)."""
    return (lo <= i) & (i < hi)

# TX: NTB OUT banks -> blocks ----------------------------------------------------------------------

class NTBTXFramer(LiteXModule):
    """Parses the NTB16 of a received OUT bank (NTH16, NDP16 chain) and transmits its datagrams
    as 10GBASE-R frames (preamble, zero padding to 60 bytes, FCS), in order.

    Runs in the (clock-enabled) eth_tx domain: one block out per cycle (block_data/block_hdr,
    registered). Bank interface: bank_valid (a bank is ready, bank_sel/bank_len valid), bank_done
    (pulse: bank released). Memory: rd_adr/rd_dat (synchronous read, one cycle latency, the
    caller ties the port read enable to the clock enable); rd_dat is registered here (data two
    cycles after its address: 161 MHz timings), decisions are taken on registered values.

    Two passes per datagram (FCS on the first, blocks on the second): ~5 Gb/s with 1514-byte
    frames, above the USB Gen 1 rate. Malformed NTBs/datagrams are dropped and counted, the bank
    is always released.
    """
    def __init__(self, bank_words=1024, nbanks=2, mode="blocks"):
        assert mode in ["blocks", "stream32"]
        aw = log2_int(bank_words) + max(1, log2_int(nbanks, need_pow2=False))
        bw = log2_int(bank_words)
        self.bank_valid = Signal()
        self.bank_sel   = Signal(max=max(nbanks, 2))
        self.bank_len   = Signal(bw + 4)  # Bytes received in the bank.
        self.bank_done  = Signal()
        self.rd_adr     = Signal(aw)
        self.rd_dat     = Signal(64)
        self.enable     = Signal(reset=1) # Transmit datagrams (else parsed and dropped).

        self.block_data = Signal(64, reset=IDLE_BLOCK)
        self.block_hdr  = Signal(2,  reset=SYNC_CTRL)

        # Events (pulses).
        self.ev_frame     = Signal() # Datagram transmitted.
        self.ev_bad_ntb   = Signal() # NTH16/NDP16 invalid (rest of the NTB dropped).
        self.ev_bad_dg    = Signal() # Datagram invalid (index/length/alignment/size), dropped.
        self.ev_drop      = Signal() # Valid datagram dropped (not enabled: link down/inactive).

        # # #

        bank_bytes = 8*bank_words
        w     = Signal(64) # Read data, registered.
        self.sync += w.eq(self.rd_dat)
        base  = Signal(aw)
        self.comb += base.eq(self.bank_sel << bw)
        radr  = Signal(bw) # Word address in the bank.
        self.comb += self.rd_adr.eq(base | radr)

        blen     = Signal(16)
        ndp      = Signal(16)
        ndp_end  = Signal(17)    # NDP16 end - 4 (last entry start; hdr_len >= 16 checked).
        ndp_next = Signal(16)
        ndp_cnt  = Signal(3)
        hdr_len  = Signal(16)
        sig_ok   = Signal()
        ent      = Signal(17)    # Next NDP16 entry byte index.
        idx      = Signal(16)
        dlen     = Signal(16)
        s4       = Signal()
        nwords   = Signal(9)     # Index of the last word of the frame (padded).
        e        = Signal(3)     # (4*s4 + padded length) % 8 (0: last word full).
        dend     = Signal(12)    # 4*s4 + dlen: data bytes end (byte position from the first word).

        # Read pipeline: word index/mask/last/valid of the word issued (widx) follow it to w.
        widx  = Signal(9)
        p1_last = Signal()       # Pass 1: widx == nwords (registered with widx; 0 at DG: nwords >= 7).
        iss   = Signal()         # Address issued this cycle (pass 1/2).
        wj1, wj = Signal(9), Signal(9)
        mask1, mask = Signal(8), Signal(8)
        last1, last = Signal(), Signal()
        v1, v2 = Signal(), Signal()
        w0  = Signal()
        wlt = Signal()
        weq = Signal()
        self.comb += [
            w0.eq(widx == 0),
            wlt.eq(widx < dend[3:]),
            weq.eq(widx == dend[3:]),
        ]
        self.sync += [
            wj1.eq(widx), wj.eq(wj1),
            [mask1[i].eq((~w0 | ~s4 | (i >= 4)) & (wlt | (weq & (dend[:3] > i)))) for i in range(8)],
            mask.eq(mask1),
            last1.eq(widx == nwords), last.eq(last1),
            v1.eq(iss), v2.eq(v1),
        ]
        # w & mask, registered with w (w <= rd_dat, mask <= mask1 on the same cycles): the byte
        # masks off the FCS contribution path (timings).
        wm = Signal(64)
        self.sync += wm.eq(Cat(*[self.rd_dat[8*i:8*(i + 1)] & Replicate(mask1[i], 8) for i in range(8)]))

        if mode == "blocks": # (stream32: no FCS/blocks logic, the MAC adds them.)
            # FCS ----------------------------------------------------------------------------------
            self.crc = crc = CRC32Gen64()
            p1 = Signal() # Pass 1 words to the CRC (registered: set entering P1, cleared leaving P1-WAIT).
            p1_first = Signal() # First P1 cycle (registered: widx == 0 in P1).
            self.comb += crc.init.eq(p1_first)
            self.comb += [
                crc.data.eq(wm),
                crc.mask.eq(0xff), # Masked here (shared with the blocks).
                crc.s4.eq(s4),
                crc.pad.eq((8 - e)[:3]),
                crc.valid.eq(v2 & p1),
                crc.last.eq(v2 & p1 & last),
            ]
            # FCS placed at byte v = e or 8 of a 12-byte window (fwin), shifted in during pass 2: load
            # at lanes 1-4, v-1 shifts.
            fwin   = Signal(96)
            fshift = Signal(3)
            v      = Signal(4)
            self.comb += v.eq(Mux(e == 0, 8, e))

            # Block output -----------------------------------------------------------------------------
            K_IDLE, K_START, K_DATA, K_LAST, K_TA, K_TB = range(6)
            kind  = Signal(3)
            x     = Signal(64)
            ttype = Signal(8)
            # Two stages (161 MHz: the kind decode of the FSM state fans out to 64 bits): kind and
            # the data word registered, then the block (one cycle of latency). fwin and v are
            # stable from the last word of a frame until the next frame's P2-START.
            kind_r = Signal(3)
            wp_r   = Signal(64)
            self.sync += [
                kind_r.eq(kind),
                wp_r.eq(wm | Mux((wj == 0) & s4, PRE4_WORD, 0)),
            ]
            self.comb += Case(Mux(kind_r == K_TA, (v + 4)[:3], (v - 4)[:3]),
                {k: ttype.eq(BT_TERM[k]) for k in range(8)})
            self.comb += x.eq(wp_r | Mux(kind_r == K_LAST, fwin[:64], 0))
            self.sync += [
                Case(kind_r, {
                    K_IDLE  : [self.block_data.eq(IDLE_BLOCK), self.block_hdr.eq(SYNC_CTRL)],
                    K_START : [self.block_data.eq(Mux(s4, START4_BLOCK, START0_BLOCK)),
                               self.block_hdr.eq(SYNC_CTRL)],
                    K_DATA  : [self.block_data.eq(x), self.block_hdr.eq(SYNC_DATA)],
                    K_LAST  : [self.block_data.eq(x), self.block_hdr.eq(SYNC_DATA)],
                    K_TA    : [self.block_data.eq(Cat(ttype, (wp_r | fwin[:64])[:56])),
                               self.block_hdr.eq(SYNC_CTRL)],
                    K_TB    : [self.block_data.eq(Cat(ttype, fwin[64:96], C(0, 24))),
                               self.block_hdr.eq(SYNC_CTRL)],
                }),
            ]

        # Parser / framer FSM (reads: address, wait, data in w) ------------------------------------
        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            If(self.bank_valid,
                NextValue(radr, 0),
                NextState("NTH0")
            )
        )
        fsm.act("NTH0", NextValue(radr, 1), NextState("NTH1"))
        bank_len = Signal(bw + 4) # Registered (bank_valid: bank_len stable until bank_done).
        fsm.act("NTH1", NextValue(bank_len, self.bank_len), NextState("NTH2"))
        # Decisions on registered flags (161 MHz): compares registered in the state before.
        sig_a  = Signal()
        blen_bad = Signal()
        fsm.act("NTH2", # w: word 0.
            NextValue(sig_a, w[0:32] == NCMH),
            NextValue(sig_ok, w[32:48] == 12),
            NextState("NTH3")
        )
        fsm.act("NTH3", # w: word 1.
            NextValue(blen, w[0:16]),
            NextValue(ndp, w[16:32]),
            NextValue(blen_bad, (w[0:16] > bank_len) | (w[0:16] > bank_bytes)),
            NextState("NTH4")
        )
        fsm.act("NTH4",
            NextValue(ndp_cnt, 0),
            If(~sig_a | ~sig_ok | blen_bad,
                NextState("BAD")
            ).Else(
                NextState("NDP")
            )
        )
        # NDP: check the NDP16 index (registered first), read its header (two words when at
        # byte 4 of a word).
        ndp_bad  = Signal()
        ndp_bada = Signal()
        ndp16    = Signal(17)
        fsm.act("NDP",
            NextValue(ndp_bada, (ndp[0:2] != 0) | (ndp < 12) | (ndp_cnt == 7)),
            NextValue(ndp16, ndp + 16),
            NextState("NDPB")
        )
        fsm.act("NDPB",
            NextValue(ndp_bad, ndp_bada | (ndp16 > blen)),
            NextState("NDPC")
        )
        fsm.act("NDPC",
            If(ndp_bad,
                NextState("BAD")
            ).Else(
                NextValue(radr, ndp[3:]),
                NextState("NDP0")
            )
        )
        fsm.act("NDP0", NextValue(radr, radr + 1), NextState("NDP1"))
        fsm.act("NDP1", NextState("NDP2"))
        fsm.act("NDP2", # w: word at ndp.
            If(ndp[2],
                NextValue(sig_ok, w[32:64] == NCM0)
            ).Else(
                NextValue(sig_ok, w[0:32] == NCM0),
                NextValue(hdr_len, w[32:48]),
                NextValue(ndp_next, w[48:64]),
            ),
            NextState("NDP3")
        )
        fsm.act("NDP3", # w: next word (wLength/wNextNdpIndex at byte 0 when ndp at byte 4).
            If(ndp[2],
                NextValue(hdr_len, w[0:16]),
                NextValue(ndp_next, w[16:32]),
            ),
            NextState("NDP4")
        )
        ndp_over = Signal()
        fsm.act("NDP4",
            NextValue(ndp_end, ndp + hdr_len - 4),
            NextValue(ndp_over, (ndp + hdr_len) > blen),
            NextValue(ent, ndp + 8),
            NextValue(ndp_cnt, ndp_cnt + 1),
            If(~sig_ok | (hdr_len < 16) | (hdr_len[0:2] != 0),
                NextState("BAD")
            ).Else(
                NextState("NDP5")
            )
        )
        fsm.act("NDP5",
            If(ndp_over, NextState("BAD")).Else(NextState("ENT"))
        )
        # ENT: read the entry at ent (end of the NDP16 without terminator: end).
        ent_over = Signal()
        fsm.act("ENT",
            NextValue(radr, ent[3:]),
            NextValue(ent_over, ent > ndp_end), # (ent + 4) > NDP16 end.
            NextState("ENTB")
        )
        fsm.act("ENTB",
            If(ent_over,
                NextState("NDP-END")
            ).Else(
                NextState("ENT1")
            )
        )
        fsm.act("ENT1", NextState("ENT2"))
        ent_zero = Signal()
        fsm.act("ENT2", # w: entry word.
            NextValue(idx,  Mux(ent[2], w[32:48], w[0:16])),
            NextValue(dlen, Mux(ent[2], w[48:64], w[16:32])),
            NextValue(ent_zero, Mux(ent[2], (w[32:48] == 0) | (w[48:64] == 0),
                                            (w[0:16] == 0)  | (w[16:32] == 0))),
            NextValue(ent, ent + 4),
            NextState("ENT3")
        )
        fsm.act("ENT3",
            If(ent_zero,
                NextState("NDP-END")
            ).Else(
                NextState("DG0")
            )
        )
        fsm.act("NDP-END",
            If(ndp_next == 0,
                NextState("DONE")
            ).Else(
                NextValue(ndp, ndp_next),
                NextState("NDP")
            )
        )
        # DG0/DG1/DG: datagram checks, frame geometry (registered steps).
        padlen = Signal(11)
        dg_ok0 = Signal()
        dg_end = Signal(17)
        dg_ok  = Signal()
        fsm.act("DG0",
            NextValue(padlen, Mux(dlen < ETH_MIN_LEN, ETH_MIN_LEN, dlen)),
            NextValue(dg_ok0, (idx >= 12) & (idx[0:2] == 0) & (dlen >= 14) & (dlen <= ETH_MAX_DLEN)),
            NextValue(dg_end, idx + dlen),
            NextState("DG1")
        )
        fsm.act("DG1",
            NextValue(dg_ok, dg_ok0 & (dg_end <= blen)),
            NextState("DG")
        )
        frame_base = Signal(bw)
        fsm.act("DG",
            NextValue(s4, idx[2]),
            NextValue(dend, Cat(C(0, 2), idx[2]) + dlen),
            NextValue(e, (Cat(C(0, 2), idx[2]) + padlen)[:3]),
            NextValue(nwords, ((Cat(C(0, 2), idx[2]) + padlen + 7) >> 3) - 1),
            NextValue(radr, idx[3:]),
            NextValue(frame_base, idx[3:]),
            NextValue(widx, 0),
            NextValue(p1_last, 0),
            If(~dg_ok,
                self.ev_bad_dg.eq(1),
                NextState("ENT")
            ).Elif(~self.enable,
                self.ev_drop.eq(1),
                NextState("ENT")
            ).Else(
                [NextValue(p1, 1), NextValue(p1_first, 1)] if mode == "blocks" else [],
                NextState("P1" if mode == "blocks" else "S0")
            )
        )
        if mode == "stream32":
            self.add_stream32(fsm, w, radr, idx, dlen)
        if mode == "blocks":
            # P1: pass 1, words to the FCS.
            fsm.act("P1",
                NextValue(p1_first, 0), # crc.init (s4 registered in DG).
                iss.eq(1),
                NextValue(radr, radr + 1),
                NextValue(widx, widx + 1),
                NextValue(p1_last, (widx + 1) == nwords),
                If(p1_last,
                    NextValue(p1_last, 0),
                    NextState("P1-WAIT")
                )
            )
            fsm.act("P1-WAIT",
                NextValue(radr, frame_base),
                NextValue(widx, 0),
                If(crc.done & ~v1 & ~v2,
                    NextValue(p1, 0),
                    NextState("P2-PRE")
                )
            )
            # P2: word 0 issued, Start block (word 1 issued), then the words as blocks, terminate.
            fw_load = Signal() # In P2-START (registered from P2-PRE): FCS window load.
            fsm.act("P2-PRE",
                iss.eq(1),
                NextValue(radr, radr + 1),
                NextValue(widx, 1),
                NextValue(fw_load, 1),
                NextState("P2-START")
            )
            fsm.act("P2-START",
                kind.eq(K_START),
                iss.eq(1),
                NextValue(fw_load, 0),
                NextValue(radr, radr + 1),
                NextValue(widx, widx + 1),
                NextState("P2")
            )
            self.sync += If(fw_load,
                fwin.eq(Cat(C(0, 8), crc.value, C(0, 56))),
                fshift.eq((v - 1)[:3]),
            ).Elif(fshift != 0,
                fwin.eq(Cat(C(0, 8), fwin[:88])),
                fshift.eq(fshift - 1),
            )
            fsm.act("P2", # w: word wj.
                iss.eq(1),
                NextValue(radr, radr + 1),
                NextValue(widx, widx + 1),
                If(last,
                    If(v <= 3,
                        kind.eq(K_TA),
                        NextState("P2-END")
                    ).Else(
                        kind.eq(K_LAST),
                        NextState("P2-TB")
                    )
                ).Else(
                    kind.eq(K_DATA)
                )
            )
            fsm.act("P2-TB",
                kind.eq(K_TB),
                NextState("P2-END")
            )
            fsm.act("P2-END",
                self.ev_frame.eq(1),
                NextState("ENT")
            )
        fsm.act("BAD",
            self.ev_bad_ntb.eq(1),
            NextState("DONE")
        )
        fsm.act("DONE",
            self.bank_done.eq(1),
            NextState("IDLE")
        )


    def add_stream32(self, fsm, w, radr, idx, dlen):
        """stream32 mode (1000BASE-X variant, MAC adds padding/FCS): datagrams as a 32-bit frame
        stream on source (data, last, be: valid bytes mask, as LiteEth's eth_phy_description), byte 0 first, one memory read per 64-bit word (3 cycles/word: ~2.7 Gb/s
        at 125 MHz, above 1 Gb/s)."""
        from litex.soc.interconnect import stream
        from liteeth.common import eth_phy_description
        self.source = source = stream.Endpoint(eth_phy_description(32))
        rem   = Signal(16)  # Datagram bytes left to output.
        carry = Signal(32)  # Upper half of the previous word (datagram at byte 4).
        cur   = Signal(64)  # Output word (8 datagram bytes).
        first = Signal()
        s4    = Signal()
        half  = Signal()
        n     = Signal(4)
        self.comb += n.eq(Mux(rem >= 4, 4, rem))
        # rem <= 4/8/12 registered with rem (timings, 125 MHz sys in the 1G image).
        le4, le8, le12 = Signal(), Signal(), Signal()
        fsm.act("S0",
            NextValue(radr, idx[3:]),
            NextValue(rem, dlen),
            NextValue(le4, dlen <= 4), NextValue(le8, dlen <= 8), NextValue(le12, dlen <= 12),
            NextValue(s4, idx[2]),
            NextValue(first, 1),
            NextState("S1")
        )
        fsm.act("S1", NextState("S2"))            # Read in flight.
        fsm.act("S2", NextState("S3"))
        fsm.act("S3", # w: memory word.
            NextValue(radr, radr + 1),
            NextValue(carry, w[32:64]),
            NextValue(first, 0),
            If(s4,
                NextValue(cur, Cat(carry, w[0:32])),
                If(first, NextState("S1")).Else(NextState("OUT"))
            ).Else(
                NextValue(cur, w),
                NextState("OUT")
            )
        )
        last_word = Signal()
        self.comb += last_word.eq(le4)
        fsm.act("OUT", # Low then high half of cur.
            source.valid.eq(1),
            source.data.eq(Mux(half, cur[32:64], cur[0:32])),
            source.last.eq(last_word),
            source.be.eq(Mux(last_word, (1 << n) - 1, 0b1111)),
            If(source.ready,
                # Not the last word: 4 bytes out (rem > 4); the last word ends the datagram.
                NextValue(rem, rem - 4),
                NextValue(le4, le8), NextValue(le8, le12), NextValue(le12, rem <= 16),
                NextValue(half, ~half),
                If(last_word,
                    NextValue(half, 0),
                    self.ev_frame.eq(1),
                    NextState("ENT")
                ).Elif(half,
                    # 8 bytes out: next word (datagram at byte 4: the carry has 4 of them).
                    If(s4 & le8, # rem - 4 <= 4
                        NextValue(cur, Cat(carry, C(0, 32))),
                    ).Else(
                        NextState("S1")
                    )
                )
            )
        )

# RX: blocks -> frame ring -------------------------------------------------------------------------

def rx_descriptor_layout(aw):
    return [("start", aw), ("words", 8), ("len", 11), ("s4", 1), ("ok", 1)]

class RXFramer(LiteXModule):
    """Received 64b/66b blocks (descrambled, block_valid with the clock enable) -> frames in a ring
    of 64-bit words (wr_adr/wr_dat/wr_we), one descriptor per frame written (desc_*, ok=0: bad
    frame, its ring words still to be released by the reader).

    A frame is written only when the ring has room for a maximum size frame at its Start (else it
    is dropped whole and counted). FCS checked (residue), length 64..1522 bytes with the FCS,
    errors (invalid/unexpected blocks, lock loss) make the frame bad. rel_adr: ring address released
    by the reader (frames before it consumed), synchronized by the caller.
    """
    def __init__(self, ring_words=2048):
        aw = log2_int(ring_words)
        self.block_valid = Signal()
        self.block_data  = Signal(64)
        self.block_hdr   = Signal(2)
        self.block_lock  = Signal()
        self.enable      = Signal(reset=1)
        self.rel_adr     = Signal(aw)

        self.wr_adr = Signal(aw)
        self.wr_dat = Signal(64)
        self.wr_we  = Signal()

        self.desc_valid = Signal()
        self.desc_data  = Signal(len(Cat(*[Signal(n) for _, n in rx_descriptor_layout(aw)])))
        self.desc_room  = Signal() # Descriptor FIFO can take 2 more entries.

        self.rx_bad_block      = Signal() # For the PCS watchdog.
        self.rx_sequence_error = Signal()

        self.ev_frame   = Signal() # Good frame written.
        self.ev_crc     = Signal() # FCS error.
        self.ev_error   = Signal() # Other bad frame (length, block errors).
        self.ev_drop    = Signal() # Frame dropped at its Start (ring/descriptors full, disabled).

        # # #

        # Input stage (timings, 161 MHz): block and its decodes registered with block_valid.
        di, hi_ = self.block_data, self.block_hdr
        bt_i  = di[0:8]
        ctl_i = (hi_ == SYNC_CTRL)
        tk_i  = Signal(3)
        tm_i  = Signal()
        self.comb += Case(bt_i, {**{t: [tk_i.eq(k), tm_i.eq(ctl_i)] for k, t in enumerate(BT_TERM)},
            "default": tm_i.eq(0)})
        d       = Signal(64)
        dsel    = Signal(64)  # Word to write/CRC: T blocks shifted by one byte (registered mux).
        h       = Signal(2)
        is_data = Signal()
        is_ctrl = Signal()
        is_s0   = Signal()
        is_s4   = Signal()
        is_term = Signal()
        term_k  = Signal(3)
        pre0_ok = Signal()
        pre4_ok = Signal()
        pre4w   = Signal()  # Lanes 0-3 = 55 55 55 D5 (first word after a Start in lane 4).
        v       = Signal()
        self.sync += [
            v.eq(self.block_valid),
            If(self.block_valid,
                d.eq(di), h.eq(hi_),
                dsel.eq(Mux(tm_i, Cat(di[8:64], C(0, 8)), di)),
                is_data.eq(hi_ == SYNC_DATA),
                is_ctrl.eq(ctl_i),
                is_s0.eq(ctl_i & (bt_i == BT_START_0)),
                is_s4.eq(ctl_i & ((bt_i == BT_START_4) | (bt_i == BT_OS_ST))),
                is_term.eq(tm_i),
                term_k.eq(tk_i),
                pre0_ok.eq(di[8:64] == int.from_bytes(bytes(PREAMBLE[1:]), "little")),
                pre4_ok.eq(di[40:64] == 0x555555),
                pre4w.eq(di[0:32] == PRE4_WORD),
            ),
        ]

        wptr   = Signal(aw)
        start  = Signal(aw)
        words  = Signal(8)
        flen   = Signal(12)   # Bytes received (with FCS).
        s4     = Signal()
        err    = Signal()
        first  = Signal()     # Next data block is the first of the frame.
        active = Signal()     # In a frame being written.
        free   = Signal(aw)
        self.comb += free.eq(self.rel_adr - wptr - 1)
        room = Signal()
        self.sync += room.eq((free >= ((ETH_MAX_LEN + 8 + 7)//8 + 3)) & self.desc_room & self.enable)

        # CRC (residue) on the written words; T blocks: payload shifted by one byte (zeros after
        # the data: idle codes), pad = 8 - k (k = 0: a zero word, pad 8).
        self.crc = crc = CRC32Check64([init_for_leading([]), init_for_leading([0x55, 0x55, 0x55, 0xd5])],
            pad0_is_8=True)
        self.comb += [
            crc.data.eq(dsel),
            crc.sel.eq(s4),
            crc.pad.eq((8 - term_k)[:3]),
        ]

        # Pending descriptor (FCS result two cycles after the terminate).
        p_valid = Signal()
        p_start = Signal(aw)
        p_words = Signal(8)
        p_len   = Signal(11)
        p_s4    = Signal()
        p_err   = Signal()
        p_wait  = Signal(2)

        bad_seq = Signal()
        self.sync += [
            self.wr_dat.eq(dsel),
            self.wr_adr.eq(wptr),
        ]
        len_ok = Signal()
        self.comb += len_ok.eq((flen + term_k >= 64) & (flen + term_k <= ETH_MAX_LEN))
        self.sync += [
            # Descriptor push (after the FCS result for terminated frames): first, so that a new
            # pending descriptor set in the same cycle wins.
            If(p_valid,
                If(p_wait != 0,
                    p_wait.eq(p_wait - 1)
                ).Else(
                    p_valid.eq(0)
                )
            ),
        ]
        self.sync += [
            # Frame start.
            If(v & ~self.block_lock,
                If(active,
                    # Lock lost in a frame: bad frame.
                    p_valid.eq(1), p_start.eq(start), p_words.eq(words), p_len.eq(0),
                    p_s4.eq(s4), p_err.eq(1), p_wait.eq(0),
                ),
                active.eq(0),
            ).Elif(v & (is_s0 | is_s4),
                If(active,
                    # Start in a frame: the current frame is bad.
                    p_valid.eq(1), p_start.eq(start), p_words.eq(words), p_len.eq(0),
                    p_s4.eq(s4), p_err.eq(1), p_wait.eq(0),
                ),
                active.eq(room),
                start.eq(wptr),
                words.eq(0),
                flen.eq(0),
                s4.eq(is_s4),
                err.eq(Mux(is_s4, ~pre4_ok, ~pre0_ok)),
                first.eq(1),
            ).Elif(v & active & is_data,
                first.eq(0),
                wptr.eq(wptr + 1),
                words.eq(words + 1),
                flen.eq(Mux(first & s4, 4, flen + 8)),
                If(first & s4 & ~pre4w, err.eq(1)),
                If(flen > ETH_MAX_LEN, active.eq(0),
                    p_valid.eq(1), p_start.eq(start), p_words.eq(words + 1), p_len.eq(0),
                    p_s4.eq(s4), p_err.eq(1), p_wait.eq(0)),
            ).Elif(v & active & is_term,
                active.eq(0),
                If(term_k != 0,
                    wptr.eq(wptr + 1),
                ),
                p_valid.eq(1), p_start.eq(start), p_words.eq(words + (term_k != 0)),
                p_len.eq(flen + term_k), p_s4.eq(s4),
                p_err.eq(err | first | ~len_ok),
                p_wait.eq(1),
            ).Elif(v & active,
                # Any other block in a frame.
                active.eq(0),
                p_valid.eq(1), p_start.eq(start), p_words.eq(words), p_len.eq(0),
                p_s4.eq(s4), p_err.eq(1), p_wait.eq(0),
            ),
        ]
        self.sync += self.wr_we.eq(v & active & (is_data | (is_term & (term_k != 0))))
        self.comb += [
            crc.init.eq(v & active & is_data & first),
            crc.valid.eq(v & active & (is_data | is_term)),
            crc.last.eq(v & active & is_term),
        ]
        # The FCS result (crc.done/ok) is with the descriptor push of a terminated frame (p_wait:
        # 2 cycles after the terminate).
        push = Signal()
        self.comb += push.eq(p_valid & (p_wait == 0))
        ok = Signal()
        term_push = Signal()
        self.sync += If(v & active & is_term, term_push.eq(1)).Elif(push, term_push.eq(0))
        crc_good = Signal()
        self.comb += crc_good.eq(crc.done & crc.ok)
        self.comb += ok.eq(~p_err & term_push & crc_good)
        self.comb += [
            self.desc_valid.eq(push),
            self.desc_data.eq(Cat(p_start, p_words, p_len, p_s4, ok)),
            self.ev_frame.eq(push & ok),
            self.ev_crc.eq(push & ~p_err & term_push & ~crc_good),
            self.ev_error.eq(push & (p_err | ~term_push)),
            self.ev_drop.eq(v & (is_s0 | is_s4) & ~room & self.block_lock),
            self.rx_bad_block.eq(v & ~is_data & ~is_ctrl),
            self.rx_sequence_error.eq(0),
        ]
