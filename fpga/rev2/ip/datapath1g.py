#
# OpenSFP-USB rev2: USB CDC-NCM <-> 1000BASE-X datapath (separate bitstream, --eth 1g).
# MIT License.
#
# Same NCM function as the 10G datapath (NCMControl, NCMOutWriter, NCMInBuilder, descriptors, ring,
# notifications at 1 Gb/s), same clock-domain structure: the NTB parser (NTBTXFramer mode stream32,
# sys) streams datagrams through a small async FIFO to the byte-serial MAC (ip/mac1g.py MAC1GTX,
# eth_tx: preamble, padding, FCS); MAC1GRX (eth_rx) writes received frames into the ring and their
# descriptors into the async descriptor FIFO, as the 10G RXFramer. PHY: LiteEth GW5_1000BASEX
# (PCS/autonegotiation, GTR12 raw 10-bit).

from migen import *
from migen.genlib.cdc import MultiReg

from litex.gen import *

from litex.soc.interconnect import stream

from usb3_core.cdc_ecm import CDCNetworkNotifications

from ip.eth10g      import NTBTXFramer
from ip.ncm         import NCMControl, NCMOutWriter, NCMInBuilder, AsyncDescFIFO, gray, ungray
from ip.mac1g       import MAC1GTX, MAC1GRX
from ip.datapath10g import Events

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
        rw   = ring.get_port(write_capable=True, clock_domain="eth_rx")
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
        # Datagram words -> eth_tx (the framer streams 8 bytes per 3 cycles: faster than the MAC's
        # 1 byte/cycle, no underrun within a datagram), MAC -> PHY.
        self.tx_cdc = tx_cdc = ClockDomainsRenamer({"write": "sys", "read": "eth_tx"})(
            stream.AsyncFIFO([("data", 32), ("be", 4)], 8))
        self.mac_tx = mac_tx = ClockDomainsRenamer("eth_tx")(MAC1GTX())
        self.comb += [
            txf.source.connect(tx_cdc.sink, omit={"error"}),
            tx_cdc.source.connect(mac_tx.sink),
            phy.sink.valid.eq(mac_tx.source.valid),
            phy.sink.data.eq(mac_tx.source.data),
            phy.sink.last.eq(mac_tx.source.last),
            mac_tx.source.ready.eq(phy.sink.ready),
        ]

        # Wire -> host.
        self.mac_rx = rxw = ClockDomainsRenamer("eth_rx")(MAC1GRX(ring_words))
        self.desc = desc = AsyncDescFIFO(len(rxw.desc_data), 16, "eth_rx")
        self.comb += [
            rxw.sink.valid.eq(phy.source.valid),
            rxw.sink.data.eq(phy.source.data),
            rxw.sink.last.eq(phy.source.last),
            rxw.sink.error.eq(phy.source.error != 0),
            phy.source.ready.eq(1),
            rw.adr.eq(rxw.wr_adr), rw.dat_w.eq(rxw.wr_dat), rw.we.eq(rxw.wr_we),
            desc.we.eq(rxw.desc_valid), desc.din.eq(rxw.desc_data),
            rxw.desc_room.eq(desc.room2),
        ]
        self.inb = inb = ResetInserter()(NCMInBuilder(desc, bulk_in.sink, ring_words,
            max_datagrams=max_datagrams, ntb_in_size=control.ntb_in_size))
        in_en_d = Signal()
        abort   = Signal()
        self.sync += in_en_d.eq(inb.enable)
        # Ring reset with the eth_rx domain (as NCM10GDatapath).
        ring_reset = Signal()
        self.specials += MultiReg(ResetSignal("eth_rx"), ring_reset, "sys", reset=1)
        self.comb += [
            inb.ring_reset.eq(ring_reset),
            desc.rd_reset.eq(ring_reset),
        ]
        self.comb += [
            abort.eq(control.reset | (in_en_d & ~inb.enable)),
            inb.reset.eq(abort | ring_reset), inb.reset_seq.eq(control.reset),
            rrp.adr.eq(inb.ring_adr), rrp.re.eq(inb.ring_re), inb.ring_dat.eq(rrp.dat_r),
            bulk_in.flush.eq(abort),
            inb.enable.eq(control.active & self.link_up),
        ]
        rel_g = Signal(aw)
        rel_s = Signal(aw)
        self.sync += rel_g.eq(gray(inb.rel_adr))
        self.specials += MultiReg(rel_g, rel_s, "eth_rx")
        # Gray decode registered (timings: the decode ripple was the head of the ring room path);
        # one more cycle of lag on the released address only underestimates the room.
        self.sync.eth_rx += rxw.rel_adr.eq(ungray(rel_s, aw))
        rx_en   = Signal()
        rx_en_s = Signal()
        self.sync += rx_en_s.eq(control.active & self.link_up)
        self.specials += MultiReg(rx_en_s, rx_en, "eth_rx")
        self.comb += rxw.enable.eq(rx_en)
        self.specials += MultiReg(phy.link_up, self.link_up)

        self.ev_rx = Events("eth_rx", {
            "frame": rxw.ev_frame, "crc": rxw.ev_crc, "error": rxw.ev_error, "drop": rxw.ev_drop,
        })
        ev = {
            "eth_tx_frames": txf.ev_frame, "ncm_bad_ntb": txf.ev_bad_ntb, "ncm_bad_dg": txf.ev_bad_dg,
            "eth_tx_drops": txf.ev_drop, "eth_rx_frames": self.ev_rx.out["frame"],
            "eth_crc_errors": self.ev_rx.out["crc"], "eth_rx_errors": self.ev_rx.out["error"],
            "eth_rx_drops": self.ev_rx.out["drop"], "usb_rx_ntbs": outw.ev_ntb,
            "usb_tx_ntbs": inb.ev_ntb, "usb_tx_frames": inb.ev_frame,
        }
        self.ev = {}
        for k, sig in ev.items():
            r = Signal(name=f"ev_{k}")
            self.sync += r.eq(sig)
            self.ev[k] = r
