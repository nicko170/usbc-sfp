#
# OpenSFP-USB rev2: USB CDC-NCM <-> 1000BASE-X datapath (separate bitstream, --eth 1g).
# MIT License.
#
# Same NCM function as the 10G datapath (NCMControl, NCMOutWriter, NCMInBuilder, descriptors, ring,
# notifications at 1 Gb/s); the line side is LiteEth's MAC (padding, FCS, preamble, 32-bit in sys)
# on a 1000BASE-X PHY (LiteEth GW5_1000BASEX: PCS/autonegotiation, GTR12 raw 10-bit). The NTB
# parser streams datagrams to the MAC (NTBTXFramer mode stream32); received frames are written to
# the ring by RingWriter1G (whole frames, FCS checked by the MAC).

from migen import *
from migen.genlib.cdc import MultiReg

from litex.gen import *

from liteeth.mac.core import LiteEthMACCore

from usb3_core.cdc_ecm import CDCNetworkNotifications

from ip.eth10g import NTBTXFramer, ETH_MAX_DLEN, rx_descriptor_layout
from ip.ncm    import NCMControl, NCMOutWriter, NCMInBuilder, AsyncDescFIFO

class RingWriter1G(LiteXModule):
    """MAC frames (32-bit, last/last_be one-hot/error, FCS stripped) -> ring words + descriptors.
    Whole frames: no room at the first word (ring, descriptors) -> dropped; error/runt/oversize ->
    write pointer rewound (sys domain only: no delayed check)."""
    def __init__(self, sink, ring_words=2048):
        aw = log2_int(ring_words)
        self.wr_adr = Signal(aw)
        self.wr_dat = Signal(64)
        self.wr_we  = Signal(2)
        self.rel_adr = Signal(aw)
        self.desc_valid = Signal()
        self.desc_data  = Signal(len(Cat(*[Signal(n) for _, n in rx_descriptor_layout(aw)])))
        self.desc_room  = Signal()
        self.enable     = Signal(reset=1)
        self.ev_frame   = Signal()
        self.ev_error   = Signal()
        self.ev_drop    = Signal()

        # # #

        wptr  = Signal(aw)
        start = Signal(aw)
        nb    = Signal(12)   # Bytes written.
        half  = Signal()
        busy  = Signal()     # In a frame (first word seen).
        skip  = Signal()     # Frame dropped (until its last word).
        err   = Signal()
        free  = Signal(aw)
        self.comb += free.eq(self.rel_adr - start - 1)
        room  = Signal()
        self.comb += room.eq((free >= ((ETH_MAX_DLEN + 8 + 7)//8 + 2)) & self.desc_room & self.enable)
        lb = Signal(3)
        self.comb += lb.eq(Mux(sink.last, Mux(sink.be[3], 4, Mux(sink.be[2], 3,
            Mux(sink.be[1], 2, 1))), 4))
        nb_next = Signal(12)
        self.comb += nb_next.eq(nb + lb)
        accept = Signal()
        self.comb += [
            sink.ready.eq(1),
            accept.eq(sink.valid & ~skip & (busy | room)),
            self.wr_adr.eq(start + nb[3:]),
            self.wr_dat.eq(Cat(sink.data, sink.data)),
            self.wr_we.eq(Mux(nb[2], Cat(0, accept), Cat(accept, 0))),
        ]
        words = Signal(9)
        self.comb += words.eq((nb_next + 7) >> 3)
        ok = Signal()
        self.comb += ok.eq(~err & ~sink.error & (nb_next >= 60) & (nb_next <= ETH_MAX_DLEN) &
            (nb_next <= 8*((ETH_MAX_DLEN + 8 + 7)//8)))
        self.comb += [
            self.desc_valid.eq(accept & sink.last & ok),
            self.desc_data.eq(Cat(start, words[:8], (nb_next + 4)[:11], C(0, 1), C(1, 1))),
            self.ev_frame.eq(accept & sink.last & ok),
            self.ev_error.eq(accept & sink.last & ~ok),
            self.ev_drop.eq(sink.valid & ~busy & ~skip & ~room),
        ]
        self.sync += [
            If(sink.valid,
                If(skip,
                    If(sink.last, skip.eq(0))
                ).Elif(~busy & ~room,
                    skip.eq(~sink.last),
                ).Else(
                    busy.eq(~sink.last),
                    nb.eq(Mux(sink.last, 0, nb_next)),
                    If(sink.error | (nb_next > ETH_MAX_DLEN), err.eq(1)),
                    If(sink.last,
                        err.eq(0),
                        If(ok, start.eq(start + words)), # Else rewound (start kept).
                    )
                )
            )
        ]

class NCM1GDatapath(LiteXModule):
    def __init__(self, ep0, bulk_in, bulk_out, notif_in, phy, sys_clk_freq, data_interface=1,
        comm_interface=0, bank_words=1024, ring_words=2048, ntb_in_default=16384, max_datagrams=15,
        speed=1_000_000_000):
        aw = log2_int(ring_words)
        self.link_up = Signal()
        self.active  = Signal()

        # # #

        self.control = control = NCMControl(ep0, data_interface, ntb_in_default)
        self.comb += self.active.eq(control.active)
        notif_link = Signal()
        self.comb += notif_link.eq(self.link_up & control.active)
        self.notify = CDCNetworkNotifications(ep0, notif_in, notif_link, comm_interface, speed)

        obuf = Memory(64, 2*bank_words, name="ncm_out_banks")
        ow   = obuf.get_port(write_capable=True, we_granularity=32)
        orp  = obuf.get_port(has_re=True)
        ring = Memory(64, ring_words, name="ncm_rx_ring")
        rw   = ring.get_port(write_capable=True, we_granularity=32)
        rrp  = ring.get_port(has_re=True)
        self.specials += obuf, ow, orp, ring, rw, rrp

        # Host -> wire.
        self.outw = outw = NCMOutWriter(bulk_out.source, bank_words=bank_words, ntb_out_max=8*bank_words)
        self.txf  = txf  = NTBTXFramer(bank_words, mode="stream32")
        rd_cnt = Signal(2)
        self.sync += If(txf.bank_done, rd_cnt.eq(rd_cnt + 1))
        self.comb += [
            ow.adr.eq(outw.wr_adr), ow.dat_w.eq(outw.wr_dat), ow.we.eq(outw.wr_we),
            outw.enable.eq(control.active), outw.flush.eq(control.reset),
            orp.adr.eq(txf.rd_adr), orp.re.eq(1), txf.rd_dat.eq(orp.dat_r),
            outw.rd_count.eq(rd_cnt),
            txf.bank_valid.eq(outw.wr_count != rd_cnt),
            txf.bank_sel.eq(rd_cnt[0]),
            txf.bank_len.eq(Mux(rd_cnt[0], outw.bank_len[1], outw.bank_len[0])),
            txf.enable.eq(control.active & self.link_up),
        ]
        self.mac = mac = LiteEthMACCore(phy, dw=32, sys_clk_freq=sys_clk_freq,
            with_sys_datapath=True, tx_cdc_depth=16, rx_cdc_depth=16)
        self.comb += txf.source.connect(mac.sink)

        # Wire -> host.
        self.rxw  = rxw  = RingWriter1G(mac.source, ring_words)
        self.desc = desc = AsyncDescFIFO(len(rxw.desc_data), 16, "sys")
        self.comb += [
            rw.adr.eq(rxw.wr_adr), rw.dat_w.eq(rxw.wr_dat), rw.we.eq(rxw.wr_we),
            desc.we.eq(rxw.desc_valid), desc.din.eq(rxw.desc_data),
            rxw.desc_room.eq(desc.room2),
            rxw.enable.eq(control.active & self.link_up),
        ]
        self.inb = inb = ResetInserter()(NCMInBuilder(desc, bulk_in.sink, ring_words,
            max_datagrams=max_datagrams, ntb_in_size=control.ntb_in_size))
        in_en_d = Signal()
        abort   = Signal()
        self.sync += in_en_d.eq(inb.enable)
        self.comb += [
            abort.eq(control.reset | (in_en_d & ~inb.enable)),
            inb.reset.eq(abort), inb.reset_seq.eq(control.reset),
            rrp.adr.eq(inb.ring_adr), rrp.re.eq(inb.ring_re), inb.ring_dat.eq(rrp.dat_r),
            bulk_in.flush.eq(abort),
            rxw.rel_adr.eq(inb.rel_adr),
            inb.enable.eq(control.active & self.link_up),
        ]
        self.specials += MultiReg(phy.link_up, self.link_up)

        ev = {
            "eth_tx_frames": txf.ev_frame, "ncm_bad_ntb": txf.ev_bad_ntb, "ncm_bad_dg": txf.ev_bad_dg,
            "eth_tx_drops": txf.ev_drop, "eth_rx_frames": rxw.ev_frame, "eth_crc_errors": Constant(0, 1),
            "eth_rx_errors": rxw.ev_error, "eth_rx_drops": rxw.ev_drop, "usb_rx_ntbs": outw.ev_ntb,
            "usb_tx_ntbs": inb.ev_ntb, "usb_tx_frames": inb.ev_frame,
        }
        self.ev = {}
        for k, sig in ev.items():
            r = Signal(name=f"ev_{k}")
            self.sync += r.eq(sig)
            self.ev[k] = r
