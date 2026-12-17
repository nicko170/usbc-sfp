#
# OpenSFP-USB rev2: USB CDC-NCM <-> 10GBASE-R datapath (sys: USB side, eth_tx/eth_rx: PMA clocks).
# MIT License.
#
#   Bulk OUT -> NCMOutWriter -> OUT banks (BSRAM, sys write / eth_tx read) -> NTBTXFramer ->
#     PCSTXInterface (LiteEth: scrambler) -> PMA
#   PMA -> PCSRXInterface (LiteEth: descrambler, block sync, BER, watchdog) -> RXFramer ->
#     ring (BSRAM, eth_rx write / sys read) + descriptors (AsyncDescFIFO) -> NCMInBuilder -> Bulk IN
#
# pma: object with cd_eth_tx/cd_eth_rx clock domains (owned by the caller) and tx_data/tx_header/
# tx_ce, rx_data/rx_header/rx_ce/rx_slip (LiteEth PMA_GW5_10G_BASER interface, or a model).

from migen import *
from migen.genlib.cdc import MultiReg, PulseSynchronizer

from litex.gen import *

from litex.soc.interconnect import stream

from liteeth.phy.serial.baser.pcs.tx import PCSTXInterface
from liteeth.phy.serial.baser.pcs.rx import PCSRXInterface

from usb3_core.cdc_ecm import CDCNetworkNotifications

from ip.eth10g import NTBTXFramer, RXFramer
from ip.ncm    import NCMControl, NCMOutWriter, NCMInBuilder, AsyncDescFIFO, gray, ungray

class Events(LiteXModule):
    """Pulses from another clock domain -> sys pulses (toggle synchronizers), registered in the
    source domain first (timings: event decodes are deep)."""
    def __init__(self, cd, events):
        self.out = {}
        for name, sig in events.items():
            ps = PulseSynchronizer(cd, "sys")
            self.add_module(f"ps_{name}", ps)
            r = Signal(name=f"ev_{name}_r")
            sync = getattr(self.sync, cd)
            sync += r.eq(sig)
            self.comb += ps.i.eq(r)
            self.out[name] = ps.o

class NCM10GDatapath(LiteXModule):
    def __init__(self, ep0, bulk_in, bulk_out, notif_in, pma, data_interface=1, comm_interface=0,
        bank_words=1024, ring_words=2048, ntb_in_default=16384, max_datagrams=15,
        speed=4_000_000_000, linerate=10.3125e9, count_125us=None):
        aw = log2_int(ring_words)
        bw = log2_int(bank_words)
        self.link_up = Signal() # o (sys).
        self.active  = Signal() # o (sys).
        self.ev = {}            # sys pulses (counters).

        # # #

        # Control / notifications ------------------------------------------------------------------
        self.control = control = NCMControl(ep0, data_interface, ntb_in_default)
        self.comb += self.active.eq(control.active)
        notif_link = Signal()
        self.comb += notif_link.eq(self.link_up & control.active)
        self.notify = CDCNetworkNotifications(ep0, notif_in, notif_link, comm_interface, speed)

        # Memories ---------------------------------------------------------------------------------
        obuf = Memory(64, 2*bank_words, name="ncm_out_banks")
        ow   = obuf.get_port(write_capable=True, we_granularity=32)
        orp  = obuf.get_port(has_re=True, clock_domain="eth_tx")
        ring = Memory(64, ring_words, name="ncm_rx_ring")
        rw   = ring.get_port(write_capable=True, clock_domain="eth_rx")
        rrp  = ring.get_port(has_re=True)
        self.specials += obuf, ow, orp, ring, rw, rrp

        # Host -> wire -----------------------------------------------------------------------------
        self.outw = outw = NCMOutWriter(bulk_out.source, bank_words=bank_words,
            ntb_out_max=8*bank_words)
        self.comb += [
            ow.adr.eq(outw.wr_adr), ow.dat_w.eq(outw.wr_dat), ow.we.eq(outw.wr_we),
            outw.enable.eq(control.active),
            outw.flush.eq(control.reset),
        ]
        self.txf = txf = ClockDomainsRenamer("eth_tx")(CEInserter()(NTBTXFramer(bank_words)))
        tx_ce = pma.tx_ce
        self.comb += [
            txf.ce.eq(tx_ce),
            orp.adr.eq(txf.rd_adr),
            orp.re.eq(tx_ce),
            txf.rd_dat.eq(orp.dat_r),
        ]
        # Bank handover (gray counters).
        wr_g   = Signal(2)
        wr_s   = Signal(2)
        rd_cnt = Signal(2)
        rd_g   = Signal(2)
        rd_s   = Signal(2)
        self.sync += wr_g.eq(gray(outw.wr_count))
        self.sync.eth_tx += If(txf.bank_done & tx_ce, rd_cnt.eq(rd_cnt + 1))
        self.sync.eth_tx += rd_g.eq(gray(rd_cnt))
        self.specials += MultiReg(wr_g, wr_s, "eth_tx"), MultiReg(rd_g, rd_s, "sys")
        self.comb += [
            outw.rd_count.eq(ungray(rd_s, 2)),
            txf.bank_valid.eq(ungray(wr_s, 2) != rd_cnt),
            txf.bank_sel.eq(rd_cnt[0]),
            txf.bank_len.eq(Mux(rd_cnt[0], outw.bank_len[1], outw.bank_len[0])),
        ]
        self.pcs_tx = pcs_tx = ClockDomainsRenamer("eth_tx")(CEInserter()(PCSTXInterface()))
        self.comb += [
            pcs_tx.ce.eq(tx_ce),
            pcs_tx.encoded_tx_data.eq(txf.block_data),
            pcs_tx.encoded_tx_hdr.eq(txf.block_hdr),
            pma.tx_data.eq(pcs_tx.serdes_tx_data),
            pma.tx_header.eq(pcs_tx.serdes_tx_hdr),
        ]

        # Wire -> host -----------------------------------------------------------------------------
        self.pcs_rx = pcs_rx = ClockDomainsRenamer("eth_rx")(CEInserter()(PCSRXInterface(
            count_125us=count_125us or int(125e-6*linerate/66))))
        rx_ce = pma.rx_ce
        self.comb += [
            pcs_rx.ce.eq(rx_ce),
            pcs_rx.serdes_rx_data.eq(pma.rx_data),
            pcs_rx.serdes_rx_hdr.eq(pma.rx_header),
            pma.rx_slip.eq(pcs_rx.serdes_rx_bitslip & rx_ce),
        ]
        self.rxf = rxf = ClockDomainsRenamer("eth_rx")(RXFramer(ring_words))
        # Registered copy of the gearbox enable (fanout): the PCS output holds between enables, the
        # framer samples each block once one cycle later.
        rx_ce_r = Signal()
        self.sync.eth_rx += rx_ce_r.eq(rx_ce)
        self.desc = desc = AsyncDescFIFO(len(rxf.desc_data), 16, "eth_rx")
        self.comb += [
            rxf.block_valid.eq(rx_ce_r),
            rxf.block_data.eq(pcs_rx.encoded_rx_data),
            rxf.block_hdr.eq(pcs_rx.encoded_rx_hdr),
            rxf.block_lock.eq(pcs_rx.rx_block_lock),
            pcs_rx.rx_bad_block.eq(rxf.rx_bad_block),
            pcs_rx.rx_sequence_error.eq(rxf.rx_sequence_error),
            rw.adr.eq(rxf.wr_adr), rw.dat_w.eq(rxf.wr_dat), rw.we.eq(rxf.wr_we),
            desc.we.eq(rxf.desc_valid), desc.din.eq(rxf.desc_data),
            rxf.desc_room.eq(desc.room2),
        ]
        self.inb = inb = ResetInserter()(NCMInBuilder(desc, bulk_in.sink, ring_words,
            max_datagrams=max_datagrams, ntb_in_size=control.ntb_in_size, ring_reset_style="hold"))
        # Abort the NTB in progress (and its queued Bulk IN packets) on a function reset or when
        # the IN path gets disabled (link down, inactive): the frames are then discarded.
        in_en_d = Signal()
        abort   = Signal()
        self.sync += in_en_d.eq(inb.enable)
        self.comb += abort.eq(control.reset | (in_en_d & ~inb.enable))
        # Ring reset: the ring writer (RX framer, descriptor FIFO write side) is reset with the
        # eth_rx domain (CDR lock loss): the reader side pointers (release, descriptor FIFO read)
        # restart from 0 with it, the builder held in reset meanwhile (ring_reset_style "hold").
        ring_reset = Signal()
        self.specials += MultiReg(ResetSignal("eth_rx"), ring_reset, "sys", reset=1)
        self.comb += [
            inb.ring_reset.eq(ring_reset),
            desc.rd_reset.eq(ring_reset),
        ]
        self.comb += [
            inb.reset.eq(abort | ring_reset),
            inb.reset_seq.eq(control.reset),
            rrp.adr.eq(inb.ring_adr), rrp.re.eq(inb.ring_re), inb.ring_dat.eq(rrp.dat_r),
            bulk_in.flush.eq(abort),
        ]
        rel_g = Signal(aw)
        rel_s = Signal(aw)
        self.sync += rel_g.eq(gray(inb.rel_adr))
        self.specials += MultiReg(rel_g, rel_s, "eth_rx")
        # Gray decode registered (timings: the decode ripple was the head of the ring room path);
        # one more cycle of lag on the released address only underestimates the room.
        self.sync.eth_rx += rxf.rel_adr.eq(ungray(rel_s, aw))

        # Status / enables -------------------------------------------------------------------------
        link_rx = pcs_rx.rx_status
        self.specials += MultiReg(link_rx, self.link_up, "sys")
        act_rx  = Signal()
        act_tx  = Signal()
        link_tx = Signal()
        self.specials += [
            MultiReg(control.active, act_rx, "eth_rx"),
            MultiReg(control.active, act_tx, "eth_tx"),
            MultiReg(link_rx, link_tx, "eth_tx"),
        ]
        self.comb += [
            rxf.enable.eq(act_rx & link_rx),
            txf.enable.eq(act_tx & link_tx),
            inb.enable.eq(control.active & self.link_up),
        ]

        # Events (sys pulses) ----------------------------------------------------------------------
        self.ev_tx = Events("eth_tx", {
            "frame"  : txf.ev_frame   & tx_ce,
            "bad_ntb": txf.ev_bad_ntb & tx_ce,
            "bad_dg" : txf.ev_bad_dg  & tx_ce,
            "drop"   : txf.ev_drop    & tx_ce,
        })
        self.ev_rx = Events("eth_rx", {
            "frame": rxf.ev_frame,
            "crc"  : rxf.ev_crc,
            "error": rxf.ev_error,
            "drop" : rxf.ev_drop,
        })
        ev = {
            "eth_tx_frames"  : self.ev_tx.out["frame"],
            "ncm_bad_ntb"    : self.ev_tx.out["bad_ntb"],
            "ncm_bad_dg"     : self.ev_tx.out["bad_dg"],
            "eth_tx_drops"   : self.ev_tx.out["drop"],
            "eth_rx_frames"  : self.ev_rx.out["frame"],
            "eth_crc_errors" : self.ev_rx.out["crc"],
            "eth_rx_errors"  : self.ev_rx.out["error"],
            "eth_rx_drops"   : self.ev_rx.out["drop"],
            "usb_rx_ntbs"    : outw.ev_ntb,
            "usb_tx_ntbs"    : inb.ev_ntb,
            "usb_tx_frames"  : inb.ev_frame,
        }
        # Registered (timings: the counters' carry chains behind the endpoint ready paths).
        self.ev = {}
        for k, sig in ev.items():
            r = Signal(name=f"ev_{k}")
            self.sync += r.eq(sig)
            self.ev[k] = r
