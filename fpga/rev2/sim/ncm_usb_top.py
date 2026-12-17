#!/usr/bin/env python3
#
# OpenSFP-USB rev2: transaction-level simulation top for the USB/IP kernel harness (sim/ncm_dut,
# Plan 04 Task 7): the product USB3DeviceCore (Protocol Layer, USB3EndpointControl with its
# descriptor/request ROM and the product ROM patches, Bulk IN/OUT and notification endpoints, all
# with the product overlays/source patches of ip/usb3_overlay.py) + the CDC-NCM function and
# 10GBASE-R frame engines (ip/datapath10g.py), as built by ncm_bridge.py. Only the USB3 Link Layer
# (and below: LTSSM, PIPE, SerDes) is replaced: LinkStandIn exposes the Link Layer <-> Protocol
# Layer interface (Header Packets, Data Packet Payloads) as ports, driven by the C++ host
# controller model of sim/ncm_dut/harness.cpp. The GTR12 is replaced by XGMII words (LiteEth
# 64b/66b encoder/decoder + scrambler around the datapath's own PCS interfaces, sim/ncm_endpoints_top.py
# XGMIIPMA).
#
# Clocks: clk (sys, 125 MHz in the harness), eth_clk (eth_tx = eth_rx). rst: both domains.
# Ports (sys domain unless noted):
#   link_ready (i)        U0 (Link Layer ready).
#   link_reset (i)        Link reset (Polling/Hot Reset: Protocol Layer, Control Endpoint, endpoints).
#   hh_* (i, stream)      Host -> device Header Packets (dw0/dw1/dw2), 4 Rx Header Buffers (ready:
#                         buffer free, the credit of a real link).
#   hd_* (i)              Host -> device DPP words (data/bytes/first/last/ept/setup, valid), sent
#                         after their DPH was accepted; hd_done/hd_ok: DPP end (pulse).
#   dh_* (o, stream)      Device -> host Header Packets (dw0/dw1/dw2, dpp: DPP follows).
#   dd_* (o, stream)      Device -> host DPP words (data/bytes/last), in the DPHs order.
#   xgmii_tx* (o, eth)    Frames to the line; xgmii_rx* (i, eth): frames from the line.
#   line_up (i, eth)      0: RX blocks with invalid sync headers (line errors, partner gone).
#   eth_rx_rst (i)        eth_rx domain reset (the PMA's on CDR lock loss: no light).
#   serial0/serial1 (i)   usb_serial0/1 CSR storage (runtime iSerialNumber).
#   link_up, configured, active (o), ev_* (o): datapath event pulses (product CSR counters).
#
# Usage: python3 sim/ncm_usb_top.py [--output build/sim_usb/ncm_usb_top.v]
# MIT License.

import os
import sys
import argparse

from migen import *

from litex.gen import *
from litex.gen.fhdl.verilog import convert
from litex.soc.interconnect import stream

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

from usb3_core.common import header_layout, tx_header_layout, dpp_layout

LINK_HP_BUFFERS = 4 # Rx Header Buffers (USB 3.2 7.2.4.1: 4 at Gen 1).

class PHYCaps:
    """USB3DeviceCore PHY capabilities (Gen 1, no SuperSpeedPlus): the Link Layer is replaced."""
    ssp_capable = False

class LinkStandIn(LiteXModule):
    """USB3LinkLayer stand-in (same constructor and Link <-> Protocol Layer interface): received
    Header Packets through 4 Rx Header Buffers (reset with the link), DPPs and transmitted Header
    Packets/DPPs as ports."""
    def __init__(self, phy, sys_clk_freq, timer_scale=1, ssp_tt=None, crc32_cascade=False):
        dw = 32
        self.data_width  = dw
        self.rx_hp       = stream.Endpoint(header_layout())
        self.rx_dpp      = stream.Endpoint(dpp_layout(dw) + [("ept", 4), ("setup", 1)])
        self.rx_dpp_done = Signal()
        self.rx_dpp_ok   = Signal()
        self.tx_hp       = stream.Endpoint(tx_header_layout())
        self.tx_dpp      = stream.Endpoint(dpp_layout(dw))
        self.lpm_enable  = Signal()
        self.pm_busy     = Signal()
        self.ready       = Signal()
        self.reset       = Signal()
        # Host side.
        self.hh = stream.Endpoint(header_layout()) # Host Header Packets.

        # # #

        self.rx_buffer = rx_buffer = ResetInserter()(stream.SyncFIFO(header_layout(), LINK_HP_BUFFERS))
        self.comb += [
            rx_buffer.reset.eq(self.reset),
            self.hh.connect(rx_buffer.sink),
            rx_buffer.source.connect(self.rx_hp),
        ]

class LinePMA(LiteXModule):
    """PMA stand-in (as ncm_endpoints_top.XGMIIPMA): TX blocks -> descrambled -> XGMII (LiteEth
    decoder); XGMII -> LiteEth encoder -> scrambled RX blocks, one block per cycle. line_up (eth_rx)
    = 0: RX sync headers forced invalid (00), the datapath's PCS loses block lock (cable pulled)."""
    def __init__(self):
        from liteeth.phy.serial.baser.pcs.tx      import PCSTXInterface
        from liteeth.phy.serial.baser.pcs.rx      import PCSRXInterface
        from liteeth.phy.serial.baser.pcs.decoder import XGMIIBaseRDecoder
        from liteeth.phy.serial.baser.pcs.encoder import XGMIIBaseREncoder
        self.cd_eth_tx = ClockDomain("eth_tx")
        self.cd_eth_rx = ClockDomain("eth_rx")
        self.tx_data, self.tx_header, self.tx_ce = Signal(64), Signal(2), Signal(reset=1)
        self.rx_data, self.rx_header, self.rx_ce = Signal(64), Signal(2), Signal(reset=1)
        self.rx_slip = Signal()
        self.line_up = Signal(reset=1)
        self.xgmii_txd, self.xgmii_txc = Signal(64), Signal(8)
        self.xgmii_rxd, self.xgmii_rxc = Signal(64, reset=0x0707070707070707), Signal(8, reset=0xff)
        self.comb += self.tx_ce.eq(1), self.rx_ce.eq(1)
        self.tx_desc = rx = ClockDomainsRenamer("eth_tx")(PCSRXInterface(count_125us=16))
        self.tx_dec  = dec = ClockDomainsRenamer("eth_tx")(XGMIIBaseRDecoder())
        self.comb += [
            rx.serdes_rx_data.eq(self.tx_data), rx.serdes_rx_hdr.eq(self.tx_header),
            dec.encoded_rx_data.eq(rx.encoded_rx_data), dec.encoded_rx_hdr.eq(rx.encoded_rx_hdr),
            self.xgmii_txd.eq(dec.xgmii_rxd), self.xgmii_txc.eq(dec.xgmii_rxc),
        ]
        self.rx_enc  = enc = ClockDomainsRenamer("eth_rx")(XGMIIBaseREncoder())
        self.rx_scr  = tx  = ClockDomainsRenamer("eth_rx")(PCSTXInterface())
        self.comb += [
            enc.xgmii_txd.eq(self.xgmii_rxd), enc.xgmii_txc.eq(self.xgmii_rxc),
            tx.encoded_tx_data.eq(enc.encoded_tx_data), tx.encoded_tx_hdr.eq(enc.encoded_tx_hdr),
            self.rx_data.eq(tx.serdes_tx_data),
            self.rx_header.eq(Mux(self.line_up, tx.serdes_tx_hdr, 0)),
        ]

class NCMUSBTop(LiteXModule):
    def __init__(self, cfg=None):
        from ncm_bridge import ncm_descriptors, NCMBridgeConfig, REVA
        from ip import usb3_overlay
        usb3_overlay.install() # Product overlays/source patches (before the core classes are used).
        import usb3_core.device
        from usb3_core.device import USB3DeviceCore
        from usb3_core.bulk   import USB3BulkIN, USB3BulkOUT
        from ip.datapath10g   import NCM10GDatapath
        from ip.csr_regs      import add_runtime_serial, add_runtime_mac
        from ip.ncm           import add_ntb_input_size_readback

        cfg = cfg or REVA
        assert cfg.link_words == 1 and not cfg.eth_1g
        self.cd_sys = ClockDomain("sys")
        self.eth_clk = Signal()
        self.eth_rx_rst = Signal() # CDR lock lost (no light): the PMA's eth_rx domain reset.

        # USB3 Device Core (as ncm_bridge.NCMBridge), Link Layer replaced ------------------------
        descriptors = ncm_descriptors(cfg)
        links = []
        def link_stand_in(*args, **kwargs):
            links.append(LinkStandIn(*args, **kwargs))
            return links[-1]
        orig = usb3_core.device.USB3LinkLayer
        usb3_core.device.USB3LinkLayer = link_stand_in
        try:
            self.usb3_core = core = USB3DeviceCore(PHYCaps(), 125e6, descriptors, endpoints=[
                USB3BulkIN(ept=1,  max_burst=cfg.max_burst, data_width=32),
                USB3BulkOUT(ept=2, max_burst=cfg.max_burst, data_width=32, with_zlp=True),
                USB3BulkIN(ept=3,  max_burst=2),
            ], crc32_cascade=cfg.crc32_cascade)
        finally:
            usb3_core.device.USB3LinkLayer = orig
        link = links[0]
        eps  = core.endpoints

        # CDC-NCM <-> 10GBASE-R datapath (as ncm_bridge.NCMBridge) ---------------------------------
        self.pma = pma = LinePMA()
        self.line_up = pma.line_up
        self.comb += [
            pma.cd_eth_tx.clk.eq(self.eth_clk), pma.cd_eth_tx.rst.eq(self.cd_sys.rst),
            pma.cd_eth_rx.clk.eq(self.eth_clk), pma.cd_eth_rx.rst.eq(self.cd_sys.rst | self.eth_rx_rst),
        ]
        self.ncm = ncm = NCM10GDatapath(core.ep0, eps[0], eps[1], eps[2], pma,
            bank_words=cfg.bank_words, ring_words=cfg.ring_words,
            ntb_in_default=cfg.ntb_in_max, max_datagrams=cfg.max_datagrams, count_125us=64)
        self.serial0 = Signal(32)
        self.serial1 = Signal(32)
        chars = add_runtime_serial(self, core.ep0, descriptors, self.serial0, self.serial1)
        add_runtime_mac(self, core.ep0, descriptors, chars)
        add_ntb_input_size_readback(self, core.ep0, descriptors, ncm.control.ntb_in_size)

        self.link_ready = Signal(reset=1)
        self.link_reset = Signal()
        self.comb += [link.ready.eq(self.link_ready), link.reset.eq(self.link_reset)]

        # Ports ------------------------------------------------------------------------------------
        self.ports = {
            "clk": self.cd_sys.clk, "rst": self.cd_sys.rst, "eth_clk": self.eth_clk,
            "link_ready": self.link_ready, "link_reset": self.link_reset,
            "line_up": self.line_up, "eth_rx_rst": self.eth_rx_rst, "serial0": self.serial0, "serial1": self.serial1,
            "link_up": ncm.link_up, "configured": core.configured, "active": ncm.active,
            "xgmii_txd": pma.xgmii_txd, "xgmii_txc": pma.xgmii_txc,
            "xgmii_rxd": pma.xgmii_rxd, "xgmii_rxc": pma.xgmii_rxc,
        }
        for n in ["valid", "ready", "dw0", "dw1", "dw2"]:
            self.ports[f"hh_{n}"] = getattr(link.hh, n)
        for n in ["valid", "ready", "first", "last", "data", "bytes", "ept", "setup"]:
            self.ports[f"hd_{n}"] = getattr(link.rx_dpp, n)
        self.ports["hd_done"] = link.rx_dpp_done
        self.ports["hd_ok"]   = link.rx_dpp_ok
        for n in ["valid", "ready", "dw0", "dw1", "dw2", "dpp"]:
            self.ports[f"dh_{n}"] = getattr(link.tx_hp, n)
        for n in ["valid", "ready", "first", "last", "data", "bytes"]:
            self.ports[f"dd_{n}"] = getattr(link.tx_dpp, n)
        for k, sig in ncm.ev.items():
            self.ports[f"ev_{k}"] = sig
        for name, sig in self.ports.items():
            sig.name_override = name

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", default=os.path.join(HERE, "..", "build", "sim_usb", "ncm_usb_top.v"))
    a = p.parse_args()
    top = NCMUSBTop()
    os.makedirs(os.path.dirname(os.path.abspath(a.output)), exist_ok=True)
    out = convert(top, ios=set(top.ports.values()), name="ncm_usb_top")
    out.write(a.output)
    for name, content in out.data_files.items():
        open(os.path.join(os.path.dirname(os.path.abspath(a.output)), name), "w").write(content)
    print("wrote", a.output)

if __name__ == "__main__":
    main()
