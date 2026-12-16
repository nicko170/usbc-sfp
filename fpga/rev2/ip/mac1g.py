#
# OpenSFP-USB rev2: minimal 1000BASE-X MAC for the --eth 1g variant, byte-serial in the PHY clock
# domains (125 MHz, 8-bit, LiteEth 1000BASE-X PCS stream: frame = valid run, PCS /S/ replaces the
# first preamble byte, /T/ when valid drops). Replaces LiteEthMACCore (32-bit sys datapath, CDC and
# width converters: ~1.5k logic, sys 99.5 MHz on the GW5AT-15) for this design.
#
# TX: 32-bit datagram words (be on the last word, low bytes first) -> preamble/SFD, datagram, zero
#     padding to 60 bytes, FCS, >= 12 idle cycles.
# RX: preamble/SFD, frame bytes (with the FCS) written to the 64-bit frame ring (same ring and
#     descriptors as the 10G RXFramer: whole frames, room for a maximum frame checked at the SFD),
#     FCS residue/length/PCS error checked at the end: good -> descriptor, bad -> write pointer
#     rewound (no descriptor).
# MIT License.

from migen import *

from litex.gen import *

from litex.soc.interconnect import stream

from liteeth.mac.crc import LiteEthMACCRCEngine

from ip.eth10g import ETH_MAX_LEN, rx_descriptor_layout

CRC_POLY    = 0x04c11db7
CRC_RESIDUE = 0xc704dd7b # LiteEthMACCRC32.check: crc_next after the FCS bytes of a good frame.
IFG_CYCLES  = 12

class _CRC8(LiteXModule):
    """CRC-32 (IEEE 802.3) one byte per enabled cycle: init (pulse, before the first byte),
    ce + data; fcs: FCS of the bytes so far (byte 0 = fcs[0:8]); good: residue after the FCS."""
    def __init__(self):
        self.init = Signal()
        self.ce   = Signal()
        self.data = Signal(8)
        self.fcs  = Signal(32)
        self.good = Signal()
        self.engine = eng = LiteEthMACCRCEngine(8, 32, CRC_POLY)
        reg = Signal(32, reset=2**32 - 1)
        self.comb += [
            eng.data.eq(self.data),
            eng.crc_prev.eq(reg),
            self.fcs.eq(reg[::-1] ^ (2**32 - 1)),
            self.good.eq(eng.crc_next == CRC_RESIDUE),
        ]
        self.sync += If(self.init, reg.eq(2**32 - 1)).Elif(self.ce, reg.eq(eng.crc_next))

class MAC1GTX(LiteXModule):
    """sink: 32-bit words (data, be, last) of whole datagrams (no underrun within a datagram: the
    caller's producer is faster than 1 byte/cycle). source: PCS byte stream (valid, data)."""
    def __init__(self):
        self.sink   = sink   = stream.Endpoint([("data", 32), ("be", 4)])
        self.source = source = stream.Endpoint([("data", 8)])
        self.ev_underrun = Signal()

        # # #

        self.crc = crc = _CRC8()
        cnt  = Signal(4)   # Preamble byte / FCS byte / gap counter.
        bi   = Signal(2)   # Byte index in the sink word.
        nb   = Signal(6)   # Frame bytes sent (saturates at 60).
        byte = Signal(8)
        self.comb += Case(bi, {i: byte.eq(sink.data[8*i:8*(i + 1)]) for i in range(4)})
        be_next   = Signal()
        last_byte = Signal()
        self.comb += Case(bi, {i: be_next.eq(sink.be[i + 1] if i < 3 else 0) for i in range(4)})
        self.comb += last_byte.eq((bi == 3) | (sink.last & ~be_next))
        nb_inc = If(nb != 60, NextValue(nb, nb + 1))

        self.fsm = fsm = FSM(reset_state="GAP")
        fsm.act("IDLE",
            NextValue(cnt, 0),
            NextValue(nb, 0),
            NextValue(bi, 0),
            If(sink.valid, NextState("PRE"))
        )
        fsm.act("PRE",
            source.valid.eq(1),
            source.data.eq(Mux(cnt == 7, 0xd5, 0x55)),
            crc.init.eq(1),
            If(source.ready,
                NextValue(cnt, cnt + 1),
                If(cnt == 7, NextState("DATA"))
            )
        )
        fsm.act("DATA",
            source.valid.eq(1),
            source.data.eq(byte),
            crc.data.eq(byte),
            self.ev_underrun.eq(~sink.valid),
            If(source.ready,
                crc.ce.eq(1),
                nb_inc,
                NextValue(bi, bi + 1),
                If(last_byte,
                    sink.ready.eq(1),
                    NextValue(bi, 0),
                    If(sink.last,
                        NextValue(cnt, 0),
                        If(nb < 59, NextState("PAD")).Else(NextState("FCS"))
                    )
                )
            )
        )
        fsm.act("PAD",
            source.valid.eq(1),
            source.data.eq(0),
            crc.data.eq(0),
            If(source.ready,
                crc.ce.eq(1),
                nb_inc,
                If(nb == 59, NextState("FCS"))
            )
        )
        fcs_q = Signal(32)
        fsm.act("FCS",
            source.valid.eq(1),
            source.data.eq(Mux(cnt == 0, crc.fcs[0:8], fcs_q[8:16])),
            source.last.eq(cnt == 3),
            If(source.ready,
                NextValue(cnt, cnt + 1),
                If(cnt == 0, NextValue(fcs_q, crc.fcs)).Else(NextValue(fcs_q, fcs_q >> 8)),
                If(cnt == 3, NextValue(cnt, 0), NextState("GAP"))
            )
        )
        fsm.act("GAP",
            NextValue(cnt, cnt + 1),
            If(cnt == IFG_CYCLES - 1, NextState("IDLE"))
        )

class MAC1GRX(LiteXModule):
    """sink: PCS byte stream (valid, data, last, error; preamble included). Frames -> ring words
    (wr_adr/wr_dat/wr_we, one cycle after their last byte) + descriptors (desc_valid/desc_data,
    10G RXFramer layout, ok=1 only). rel_adr: first ring word still owned by the reader (sync'd by
    the caller)."""
    def __init__(self, ring_words=2048):
        aw = log2_int(ring_words)
        self.sink = sink = stream.Endpoint([("data", 8), ("error", 1)])
        self.enable  = Signal(reset=1)
        self.rel_adr = Signal(aw)
        self.wr_adr  = Signal(aw)
        self.wr_dat  = Signal(64)
        self.wr_we   = Signal()
        self.desc_valid = Signal()
        self.desc_data  = Signal(len(Cat(*[Signal(n) for _, n in rx_descriptor_layout(aw)])))
        self.desc_room  = Signal()
        self.ev_frame = Signal()
        self.ev_crc   = Signal()
        self.ev_error = Signal()
        self.ev_drop  = Signal()

        # # #

        self.comb += sink.ready.eq(1)
        self.crc = crc = _CRC8()
        maxw  = (ETH_MAX_LEN + 7)//8
        start = Signal(aw)
        nb    = Signal(11)  # Frame bytes (with FCS) so far.
        err   = Signal()
        free  = Signal(aw)
        room  = Signal()
        self.comb += free.eq(self.rel_adr - start - 1)
        self.sync += room.eq((free >= maxw + 2) & self.desc_room & self.enable)
        acc   = Signal(64)
        lane  = nb[:3]
        b     = sink.data
        self.comb += crc.data.eq(b)
        # Ring write: the word completed in the previous cycle (acc holds it).
        we_d  = Signal()
        adr_d = Signal(aw)
        self.comb += [self.wr_we.eq(we_d), self.wr_adr.eq(adr_d), self.wr_dat.eq(acc)]
        nwords = Signal(9)
        self.comb += nwords.eq((nb + 1 + 7) >> 3)
        len_ok = Signal()
        self.comb += len_ok.eq((nb + 1 >= 64) & (nb + 1 <= ETH_MAX_LEN))

        PRE, DATA, WAIT = range(3)
        state = Signal(2, reset=PRE)
        v     = Signal()
        wr    = Signal()
        good  = Signal()
        self.comb += [
            v.eq((state == DATA) & sink.valid),
            wr.eq(v & ((lane == 7) | sink.last)),
            good.eq(~err & ~sink.error & len_ok),
            crc.init.eq(state == PRE),
            crc.ce.eq(v),
            # Good frame: descriptor (FCS bytes included in len and words).
            self.desc_valid.eq(v & sink.last & good & crc.good),
            self.ev_frame.eq(self.desc_valid),
            self.ev_crc.eq(v & sink.last & good & ~crc.good),
            self.ev_error.eq(v & (sink.last | (nb == ETH_MAX_LEN)) & ~good),
            self.ev_drop.eq((state == PRE) & sink.valid & ~sink.last & (b == 0xd5) & ~room),
            self.desc_data.eq(Cat(start, nwords[:8], (nb + 1)[:11], C(0, 1), C(1, 1))),
        ]
        self.sync += [
            we_d.eq(wr),
            If(wr, adr_d.eq(start + nb[3:])),
            If(v,
                Case(lane, {i: acc[8*i:8*(i + 1)].eq(b) for i in range(8)}),
                nb.eq(nb + 1),
                If(sink.error, err.eq(1)),
            ),
            If(self.desc_valid, start.eq(start + nwords)), # Else rewound (start kept).
            Case(state, {
                PRE: [
                    nb.eq(0),
                    err.eq(0),
                    If(sink.valid & ~sink.last,
                        If(b == 0xd5,
                            state.eq(Mux(room, DATA, WAIT))
                        ).Elif(b != 0x55,
                            state.eq(WAIT)
                        )
                    )
                ],
                DATA: If(sink.valid,
                    If(sink.last,
                        state.eq(PRE)
                    ).Elif(nb == ETH_MAX_LEN, # Oversize: stop writing (room: one maximum frame).
                        state.eq(WAIT)
                    )
                ),
                WAIT: If(sink.valid & sink.last, state.eq(PRE)),
            }),
        ]
