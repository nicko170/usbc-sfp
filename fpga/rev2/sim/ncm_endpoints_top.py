#!/usr/bin/env python3
#
# OpenSFP-USB rev2: endpoint-level simulation top for the USB/IP harness (Plan 04): the product
# CDC-NCM function and 10GBASE-R datapath (ip/datapath10g.py) with USB endpoint streams instead of
# the USB3 PHY/Link/Protocol layers, XGMII words instead of the GTR12. See sim/README.md.
# MIT License.
#
# Control endpoint: a simulation responder answering SETUPs from the product's own descriptor and
# request tables (ncm_bridge.ncm_descriptors -> USB3Descriptors.get_requests(), the table the
# USB3EndpointControl ROM is built from), with the control endpoint signals the NCM function uses
# (configured, set_interface, interface/alt_setting, req_*, rx_dpp). The USB3EndpointControl itself
# works on DPPs/TPs (protocol layer) and is covered by the usb3_pipe host-model tests
# (test/test_e2e_ncm10g.py).
#
# Usage: python3 sim/ncm_endpoints_top.py [--output build/sim/ncm_endpoints_top.v]

import os
import sys
import argparse

from migen import *

from litex.gen import *
from litex.gen.fhdl.verilog import convert
from litex.soc.interconnect import stream

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from usb3_core.common import endpoint_layout

from liteeth.phy.serial.baser.pcs.tx      import PCSTXInterface
from liteeth.phy.serial.baser.pcs.rx      import PCSRXInterface
from liteeth.phy.serial.baser.pcs.decoder import XGMIIBaseRDecoder
from liteeth.phy.serial.baser.pcs.encoder import XGMIIBaseREncoder

from ncm_bridge import ncm_descriptors, NCMBridgeConfig
from ip.datapath10g import NCM10GDatapath

KIND_STALL, KIND_IN, KIND_OUT, KIND_ADDR, KIND_CONF, KIND_SETIF, KIND_GETIF = range(7)

class ControlResponder(LiteXModule):
    def __init__(self, descriptors):
        self.setup_valid = Signal()
        self.setup_data  = Signal(64)
        self.ctrl_out = stream.Endpoint(endpoint_layout(32)) # i
        self.ctrl_in  = stream.Endpoint(endpoint_layout(32)) # o
        self.ctrl_status = Signal(2) # 0 ACK, 1 STALL (valid with ctrl_done).
        self.ctrl_done   = Signal()

        # Control endpoint signals (as USB3EndpointControl).
        self.configured    = Signal()
        self.set_interface = Signal()
        self.interface     = Signal(8)
        self.alt_setting   = Signal(8)
        self.req_type      = Signal(8)
        self.req_request   = Signal(8)
        self.req_done      = Signal()
        self.rx_dpp        = stream.Endpoint(endpoint_layout(32))
        self.rx_dpp_setup  = Signal()

        # # #

        self.ntb_in_size = Signal(17) # GET_NTB_INPUT_SIZE answer (as add_ntb_input_size_readback).
        rom, entries = [], []
        ntb_in_off = None
        for bmRequestType, bRequest, wValue, response, kind in descriptors.get_requests():
            offset = len(rom)
            if (bmRequestType, bRequest) == (0xa1, 0x85):
                ntb_in_off = offset
            length = 0
            if response is not None:
                data = list(response) + [0]*((-len(response)) % 4)
                rom += [int.from_bytes(bytes(data[i:i+4]), "little") for i in range(0, len(data), 4)]
                length = len(response)
            k = {"in": KIND_IN, "device_status": KIND_IN, "get_interface": KIND_GETIF,
                 "set_address": KIND_ADDR, "set_configuration": KIND_CONF}.get(kind, KIND_OUT)
            if (bmRequestType, bRequest) == (0x01, 0x0b):
                k = KIND_SETIF
            entries.append((bmRequestType, bRequest, wValue, offset, length, k))
        mem = Memory(32, max(len(rom), 1), init=rom)
        rp  = mem.get_port(async_read=True)
        self.specials += mem, rp

        s = self.setup_data
        bm, br, wv, wi, wl = s[0:8], s[8:16], s[16:32], s[32:48], s[48:64]
        kind   = Signal(3)
        offset = Signal(16)
        length = Signal(16)
        match = If(0)
        for bmRequestType, bRequest, wValue, off, ln, k in reversed(entries):
            cond = (bm == bmRequestType) & (br == bRequest)
            if wValue is not None:
                cond = cond & (wv == wValue)
            match = If(cond, kind.eq(k), offset.eq(off), length.eq(ln)).Else(match)
        r_bm, r_br, r_wv, r_wi, r_wl = Signal(8), Signal(8), Signal(16), Signal(16), Signal(16)
        r_kind, r_off, r_len = Signal(3), Signal(16), Signal(16)
        self.comb += [
            kind.eq(KIND_STALL),
            match,
            self.req_type.eq(r_bm),
            self.req_request.eq(r_br),
        ]
        alts = {}
        for i in range(16):
            alts[i] = Signal(8, name=f"alt{i}")
        cur_alt = Signal(8)
        self.comb += Case(r_wi[:4], {i: cur_alt.eq(a) for i, a in alts.items()})
        count = Signal(16)
        total = Signal(16)
        self.comb += total.eq(Mux(r_wl < r_len, r_wl, r_len))
        self.comb += rp.adr.eq(r_off + count[2:])
        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            If(self.setup_valid,
                NextValue(r_bm, bm), NextValue(r_br, br), NextValue(r_wv, wv),
                NextValue(r_wi, wi), NextValue(r_wl, wl),
                NextValue(r_kind, kind), NextValue(r_off, offset), NextValue(r_len, length),
                NextValue(count, 0),
                NextState("DECODE")
            )
        )
        fsm.act("DECODE",
            If(r_kind == KIND_STALL,
                NextState("STALL")
            ).Elif((r_kind == KIND_IN) | (r_kind == KIND_GETIF),
                NextState("IN")
            ).Elif(r_wl != 0,
                NextState("OUT")
            ).Else(
                NextState("STATUS")
            )
        )
        nbytes = Signal(16)
        self.comb += nbytes.eq(total - count)
        fsm.act("IN",
            If(total == 0,
                # Zero-length data stage: a word without valid bytes.
                self.ctrl_in.valid.eq(1),
                self.ctrl_in.be.eq(0),
                self.ctrl_in.last.eq(1),
                If(self.ctrl_in.ready, NextState("STATUS"))
            ).Else(
                self.ctrl_in.valid.eq(1),
                self.ctrl_in.data.eq(Mux(r_kind == KIND_GETIF, cur_alt,
                    Mux(rp.adr == ntb_in_off, self.ntb_in_size, rp.dat_r))),
                self.ctrl_in.be.eq(Mux(nbytes >= 4, 0b1111, (1 << nbytes[:2]) - 1)),
                self.ctrl_in.last.eq(nbytes <= 4),
                If(self.ctrl_in.ready,
                    NextValue(count, count + 4),
                    If(nbytes <= 4, NextState("STATUS"))
                )
            )
        )
        fsm.act("OUT",
            self.ctrl_out.ready.eq(1),
            self.rx_dpp.valid.eq(self.ctrl_out.valid),
            self.rx_dpp.data.eq(self.ctrl_out.data),
            self.rx_dpp.last.eq(self.ctrl_out.last),
            If(self.ctrl_out.valid & self.ctrl_out.last, NextState("STATUS"))
        )
        fsm.act("STATUS",
            self.ctrl_done.eq(1),
            self.ctrl_status.eq(0),
            self.req_done.eq(1),
            If(r_kind == KIND_CONF, NextValue(self.configured, r_wv != 0)),
            If(r_kind == KIND_SETIF,
                self.set_interface.eq(1),
                Case(r_wi[:4], {i: NextValue(a, r_wv[:8]) for i, a in alts.items()}),
            ),
            NextState("IDLE")
        )
        fsm.act("STALL",
            self.ctrl_done.eq(1),
            self.ctrl_status.eq(1),
            NextState("IDLE")
        )
        self.comb += [self.interface.eq(r_wi[:8]), self.alt_setting.eq(r_wv[:8])]

class EP:
    def __init__(self, dw):
        self.sink   = stream.Endpoint(endpoint_layout(dw))
        self.source = stream.Endpoint(endpoint_layout(dw))
        self.flush  = Signal()

class XGMIIPMA(LiteXModule):
    """PMA stand-in: TX blocks -> descrambled -> XGMII (LiteEth decoder); XGMII -> LiteEth encoder
    -> scrambled RX blocks. One block per cycle (no gearbox gaps)."""
    def __init__(self):
        self.cd_eth_tx = ClockDomain("eth_tx")
        self.cd_eth_rx = ClockDomain("eth_rx")
        self.tx_data, self.tx_header, self.tx_ce = Signal(64), Signal(2), Signal(reset=1)
        self.rx_data, self.rx_header, self.rx_ce = Signal(64), Signal(2), Signal(reset=1)
        self.rx_slip = Signal()
        self.xgmii_txd, self.xgmii_txc = Signal(64), Signal(8)
        self.xgmii_rxd, self.xgmii_rxc = Signal(64, reset=0x0707070707070707), Signal(8, reset=0xff)
        self.comb += self.tx_ce.eq(1), self.rx_ce.eq(1)
        # TX side.
        self.tx_desc = rx = ClockDomainsRenamer("eth_tx")(PCSRXInterface(count_125us=16))
        self.tx_dec  = dec = ClockDomainsRenamer("eth_tx")(XGMIIBaseRDecoder())
        self.comb += [
            rx.serdes_rx_data.eq(self.tx_data), rx.serdes_rx_hdr.eq(self.tx_header),
            dec.encoded_rx_data.eq(rx.encoded_rx_data), dec.encoded_rx_hdr.eq(rx.encoded_rx_hdr),
            self.xgmii_txd.eq(dec.xgmii_rxd), self.xgmii_txc.eq(dec.xgmii_rxc),
        ]
        # RX side.
        self.rx_enc  = enc = ClockDomainsRenamer("eth_rx")(XGMIIBaseREncoder())
        self.rx_scr  = tx  = ClockDomainsRenamer("eth_rx")(PCSTXInterface())
        self.comb += [
            enc.xgmii_txd.eq(self.xgmii_rxd), enc.xgmii_txc.eq(self.xgmii_rxc),
            tx.encoded_tx_data.eq(enc.encoded_tx_data), tx.encoded_tx_hdr.eq(enc.encoded_tx_hdr),
            self.rx_data.eq(tx.serdes_tx_data), self.rx_header.eq(tx.serdes_tx_hdr),
        ]

class NCMEndpointsTop(LiteXModule):
    def __init__(self, cfg=None):
        cfg = cfg or NCMBridgeConfig(bank_words=1024, ring_words=2048)
        self.cd_sys = ClockDomain("sys")
        self.ctrl  = ctrl  = ControlResponder(ncm_descriptors(cfg))
        self.bin   = bin_  = EP(32)
        self.bout  = bout  = EP(32)
        self.intr  = intr  = EP(32)
        self.pma   = pma   = XGMIIPMA()
        self.comb += [
            pma.cd_eth_tx.clk.eq(self.cd_sys.clk), pma.cd_eth_tx.rst.eq(self.cd_sys.rst),
            pma.cd_eth_rx.clk.eq(self.cd_sys.clk), pma.cd_eth_rx.rst.eq(self.cd_sys.rst),
        ]
        self.ncm = NCM10GDatapath(ctrl, bin_, bout, intr, pma, bank_words=cfg.bank_words,
            ring_words=cfg.ring_words, ntb_in_default=cfg.ntb_in_max, count_125us=16)
        self.comb += ctrl.ntb_in_size.eq(self.ncm.control.ntb_in_size)
        # Ports.
        self.clk = self.cd_sys.clk
        self.rst = self.cd_sys.rst
        def ep_ports(prefix, ep, direction):
            return {f"{prefix}_{n}": getattr(ep, n) for n in ["valid", "ready", "data", "last", "be"]}
        self.ports = {
            "clk": self.clk, "rst": self.rst,
            "setup_valid": ctrl.setup_valid, "setup_data": ctrl.setup_data,
            "ctrl_status": ctrl.ctrl_status, "ctrl_done": ctrl.ctrl_done,
            **ep_ports("ctrl_out", ctrl.ctrl_out, 0), **ep_ports("ctrl_in", ctrl.ctrl_in, 1),
            **ep_ports("bulk_out", bout.source, 0), **ep_ports("bulk_in", bin_.sink, 1),
            **ep_ports("intr_in", intr.sink, 1),
            "xgmii_txd": pma.xgmii_txd, "xgmii_txc": pma.xgmii_txc,
            "xgmii_rxd": pma.xgmii_rxd, "xgmii_rxc": pma.xgmii_rxc,
            "link_up": self.ncm.link_up,
        }
        for name, sig in self.ports.items():
            sig.name_override = name

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", default=os.path.join(HERE, "..", "build", "sim", "ncm_endpoints_top.v"))
    a = p.parse_args()
    from ip import usb3_overlay
    usb3_overlay.install()
    top = NCMEndpointsTop()
    os.makedirs(os.path.dirname(os.path.abspath(a.output)), exist_ok=True)
    out = convert(top, ios=set(top.ports.values()), name="ncm_endpoints_top")
    out.write(a.output)
    for name, content in out.data_files.items():
        open(os.path.join(os.path.dirname(os.path.abspath(a.output)), name), "w").write(content)
    print("wrote", a.output)

if __name__ == "__main__":
    main()
