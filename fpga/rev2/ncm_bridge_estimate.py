#!/usr/bin/env python3
#
# OpenSFP-USB rev2: resource-estimate elaboration of the full USB3 <-> 10GbE NCM bridge datapath.
# MIT License.
#
# Not a product design: it elaborates the blocks the product needs, with the upstream cores as they
# are today, for Gowin synthesis + P&R (authoritative) or Yosys synth_gowin -family gw5a counts
# against the GW5AT-15 (15,120 LUT4 / 35 BSRAM). Both PHYs share ONE GTR12 quad instance and one
# CSR (merge_liteeth_lane_into_quad). --device gw5at15: the real part (Gen 1 only, LiteEth device
# check bypassed by monkeypatch, fpga/gowin_serdes/rev2_quad.csr). Default GW5AST-138B: needed for
# Gen 2, since usb3_pipe's Gen 2 GTR12 path (serdes.py:677) and LiteEth's GW5_10G_BASER
# (gw5_serdes.py:11-15) are Q1/GW5AST-138B-only upstream; same GW5A fabric, so counts carry over.
#
#   USB-C <-> GTR12 Q1 ln0 <-> GW5USB3SerDes <-> USB3PHY (PIPE @125MHz, pipe_cd) <-> USB3DeviceCore
#     <-> USB3CDCNCMFunction (32-bit, upstream) <-> 32<->64 converters <-> LiteEthMACCore (64-bit,
#     CRC/preamble/padding, CDC FIFOs) <-> GW5_10G_BASER (PCS + soft gearboxes, 161.13 MHz) <-> SFP+
#
# Variants: --gen 1 (Gen 1, 64-bit Link Layer words), --gen 2 (Gen 2 capable, 64-bit words),
#           --gen 2 --link-words 4 (Gen 2, 128-bit words: needed for ~7 Gb/s at 62.5 MHz).

import os
import argparse

from migen import *
from migen.genlib.resetsync import AsyncResetSynchronizer

from litex.gen import *

from litex.build.generic_platform import Pins, IOStandard
from litex.build.gowin.platform   import GowinPlatform

from litex.soc.interconnect           import stream
from litex.soc.cores.clock.gowin_gw5a import GW5APLL
from litex.soc.integration.soc_core   import SoCMini
from litex.soc.integration.builder    import Builder

from usb3_pipe             import GW5USB3SerDes
from usb3_pipe.phy         import USB3PHY
from usb3_core.common      import endpoint_layout
from usb3_core.device      import USB3DeviceCore
from usb3_core.bulk        import USB3BulkIN, USB3BulkOUT, bulk_endpoint_32
from usb3_core.descriptors import USB3Descriptors, DEVICE_CLASS_IAD
from usb3_core.cdc_ecm     import add_cdc_ecm_strings
from usb3_core.cdc_ncm     import USB3CDCNCMFunction, cdc_ncm_interfaces, add_cdc_ncm_requests

from liteeth.common   import eth_phy_description
from liteeth.phy      import GW5_10G_BASER
from liteeth.mac.core import LiteEthMACCore

_io = [
    ("clk50",    0, Pins("P16"), IOStandard("LVCMOS33")),
    ("user_led", 0, Pins("L16"), IOStandard("LVCMOS33")), # Ablation keep outputs (syn-only).
    ("user_led", 1, Pins("L14"), IOStandard("LVCMOS33")),
]

class Platform(GowinPlatform):
    def __init__(self):
        GowinPlatform.__init__(self, "GW5AST-LV138FPG676AC1/I0", _io, toolchain="gowin",
            devicename="GW5AST-138B")

def gw5at15_platform():
    from usb3_gen1_loopback import Platform as RevPlatform # GW5AT-LV15MG132C1/I0, placeholder I/O.
    return RevPlatform()

REV2_QUAD_CSR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gowin_serdes",
    "rev2_quad.csr")

def merge_liteeth_lane_into_quad(platform, owner_gtr12, pma, lane, tcl_start):
    """Single-quad build (P&R-able): LiteEth's own GTR12_QUAD instance (pma/gw5.py:200-220) is
    removed and its lane ports moved into the usb3_pipe/LiteICLink quad instance (as usb3_pipe's
    gw5_gtr12_share_quad does for Gen 1x2 lanes), and LiteEth's set_csr dropped: the quad owner's
    configuration (one CSR for the quad) is loaded. Done here, upstream code untouched."""
    from migen.fhdl.specials import Instance
    insts = [sp for sp in pma._fragment.specials if isinstance(sp, Instance)]
    assert len(insts) == 1
    inst = insts[0]
    pma._fragment.specials.discard(inst)
    prefix = {Instance.Input: "i_", Instance.Output: "o_", Instance.InOut: "io_"}
    for item in inst.items:
        if isinstance(item, Instance.Parameter):
            continue
        if (f"LN{lane}_" in item.name) or (f"LANE{lane}_" in item.name):
            owner_gtr12.gtr12_params[prefix[type(item)] + item.name] = item.expr
    del platform.toolchain.additional_tcl_commands[tcl_start:]

class _CRG(LiteXModule):
    def __init__(self, platform, sys_clk_freq):
        self.cd_sys = ClockDomain()
        clk50 = platform.request("clk50")
        platform.add_period_constraint(clk50, 1e9/50e6)
        self.pll = pll = GW5APLL(devicename=platform.devicename, device=platform.device, name="pll")
        pll.register_clkin(clk50, 50e6)
        pll.create_clkout(self.cd_sys, sys_clk_freq)
        pll.add_generated_clock_constraints(platform)

class NCMBridge(SoCMini):
    def __init__(self, platform, gen=2, link_words=2, sys_clk_freq=62.5e6, mac_dw=64,
        single_quad=False, eth_lane=1, csr_config=None):
        usb3_clk_freq = 125e6
        self.crg = _CRG(platform, sys_clk_freq)
        SoCMini.__init__(self, platform, sys_clk_freq, ident="ncm-bridge-estimate", ident_version=False)

        # USB3 SerDes / PHY ------------------------------------------------------------------------
        gen2 = (gen == 2)
        serdes = GW5USB3SerDes(platform,
            sys_clk       = self.crg.cd_sys.clk,
            sys_clk_freq  = usb3_clk_freq,
            lane          = 0,
            refclk        = "125M",
            pll           = "CPLL" if gen2 else None, # Gen 2 on GTR12 requires the lane CPLL (gw5/__init__.py:44-50).
            upar_clk      = self.crg.cd_sys.clk,
            xcvr_cd       = "gtr12",
            xcvr_clk_freq = sys_clk_freq,
            tx_cdc        = False,
            csr_config    = csr_config,
            gen2_capable  = gen2)
        usb3_serdes_raw = serdes
        self.cd_gtr12 = ClockDomain()
        self.comb += self.cd_gtr12.clk.eq(self.crg.cd_sys.clk)
        self.usb3_serdes = serdes = ClockDomainsRenamer({"sys": "tx"})(serdes)
        self.usb3_phy = phy = USB3PHY(serdes,
            sys_clk_freq  = sys_clk_freq,
            role          = "device",
            gen2_capable  = gen2,
            link_words    = link_words,
            pipe_cd       = "tx",
            pipe_clk_freq = usb3_clk_freq,
            with_u1u2     = False)
        if gen2:
            self.comb += phy.ssp.gen2_capable.eq(1)

        # USB3 Device Core + CDC-NCM (upstream usb3_core/cdc_ncm.py, 32-bit user side) -------------
        descriptors = USB3Descriptors(device_class=DEVICE_CLASS_IAD, product="OpenSFP-USB")
        mac_string  = add_cdc_ecm_strings(descriptors, 0x02eccc000001)
        descriptors.interfaces = cdc_ncm_interfaces(0, notif_ept=3, in_ept=1, out_ept=2,
            mac_string=mac_string, max_burst=8)
        add_cdc_ncm_requests(descriptors)
        # Bulk endpoints at the Link Layer width (Bulk OUT must not be adapted by the Protocol Layer,
        # protocol.py:59-63), 32-bit NCM function through the usb3_core endpoint converters
        # (bulk_endpoint_32, as cdc_acm.py/msc.py do).
        dw = 32*link_words
        self.usb3_core = core = USB3DeviceCore(phy, sys_clk_freq, descriptors, endpoints=[
            USB3BulkIN(ept=1,  max_burst=8, data_width=dw),
            USB3BulkOUT(ept=2, max_burst=8, data_width=dw, with_zlp=True),
            USB3BulkIN(ept=3,  max_burst=2),
        ], with_ep0_handler=True)
        eps = core.endpoints
        self.ncm = ncm = USB3CDCNCMFunction(core.ep0,
            bulk_endpoint_32(self, eps[0]), bulk_endpoint_32(self, eps[1]), eps[2],
            speed=0xffffffff) # CONNECTION_SPEED_CHANGE bit rates are 32-bit: 10 Gb/s does not fit.

        # LiteEth 10GBASE-R PHY + MAC core (64-bit, CDC FIFOs to sys) ------------------------------
        tcl_start = len(platform.toolchain.additional_tcl_commands)
        self.ethphy = ethphy = GW5_10G_BASER(platform, lane=eth_lane, with_csr=False)
        if single_quad:
            merge_liteeth_lane_into_quad(platform, usb3_serdes_raw.gtr12, ethphy.pma, eth_lane,
                tcl_start)
        platform.add_period_constraint(ethphy.cd_eth_tx.clk, 1e9/ethphy.tx_clk_freq)
        platform.add_period_constraint(ethphy.cd_eth_rx.clk, 1e9/ethphy.rx_clk_freq)
        platform.add_false_path_constraints(self.crg.cd_sys.clk, ethphy.cd_eth_tx.clk,
            ethphy.cd_eth_rx.clk, usb3_serdes_raw.gtr12.cd_tx.clk, usb3_serdes_raw.gtr12.cd_rx.clk)
        self.ethmac = mac = LiteEthMACCore(ethphy, dw=mac_dw, sys_clk_freq=sys_clk_freq,
            tx_cdc_depth=64, rx_cdc_depth=64)
        self.comb += ncm.link.eq(ethphy.link_up)

        # NCM (32-bit) <-> MAC (64-bit) adapters + frame FIFOs ------------------------
        self.to_mac   = to_mac   = stream.Converter(32, mac_dw)
        self.from_mac = from_mac = stream.Converter(mac_dw, 32)
        self.tx_fifo  = tx_fifo  = stream.SyncFIFO(eth_phy_description(mac_dw), 512, buffered=True)
        self.rx_fifo  = rx_fifo  = stream.SyncFIFO(endpoint_layout(32), 1024, buffered=True)
        self.comb += [
            # Host -> wire.
            to_mac.sink.valid.eq(ncm.source.valid),
            to_mac.sink.data.eq(ncm.source.data),
            to_mac.sink.last.eq(ncm.source.last),
            ncm.source.ready.eq(to_mac.sink.ready),
            tx_fifo.sink.valid.eq(to_mac.source.valid),
            tx_fifo.sink.data.eq(to_mac.source.data),
            tx_fifo.sink.last.eq(to_mac.source.last),
            tx_fifo.sink.be.eq(2**(mac_dw//8) - 1),
            to_mac.source.ready.eq(tx_fifo.sink.ready),
            tx_fifo.source.connect(mac.sink),
            # Wire -> host.
            from_mac.sink.valid.eq(mac.source.valid),
            from_mac.sink.data.eq(mac.source.data),
            from_mac.sink.last.eq(mac.source.last),
            mac.source.ready.eq(from_mac.sink.ready),
            rx_fifo.sink.valid.eq(from_mac.source.valid),
            rx_fifo.sink.data.eq(from_mac.source.data),
            rx_fifo.sink.be.eq(0b1111),
            rx_fifo.sink.last.eq(from_mac.source.last),
            from_mac.source.ready.eq(rx_fifo.sink.ready),
            rx_fifo.source.connect(ncm.sink),
        ]

def main():
    parser = argparse.ArgumentParser(description="NCM bridge resource-estimate elaboration.")
    parser.add_argument("--gen",        default=2, type=int, choices=[1, 2])
    parser.add_argument("--link-words", default=2, type=int, choices=[2, 4])
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--device",     default="gw5ast138", choices=["gw5ast138", "gw5at15"],
        help="gw5at15: the real rev2 part, single shared quad (USB Q0 ln0 + LiteEth Q0 ln2, "
             "fpga/gowin_serdes/rev2_quad.csr), Gen 1 only (usb3_pipe Gen 2 is Q1/GW5AST-138B only).")
    parser.add_argument("--build",      action="store_true", help="Run Gowin synthesis + P&R.")
    args = parser.parse_args()
    name = f"ncm_bridge_gen{args.gen}_lw{args.link_words}"
    if args.device == "gw5at15":
        assert args.gen == 1, "usb3_pipe Gen 2 on GTR12 is Q1 (GW5AST-138B) only (serdes.py:677)."
        # LiteEth GW5_10G_BASER refuses non GW5AST-138B devices (gw5_serdes.py:11-15): bypassed for
        # this build only (monkeypatch, no upstream edit).
        import liteeth.phy.serial.baser.pma.gw5 as liteeth_gw5_pma
        liteeth_gw5_pma.gw5_check_lane = lambda platform, lane, name: None
        liteeth_gw5_pma._serdes_csr[2] = "" # LiteEth's own CSR is dropped (single-quad merge).
        name    += "_gw5at15"
        platform = gw5at15_platform()
        kwargs   = dict(single_quad=True, eth_lane=2, csr_config=open(REV2_QUAD_CSR).read())
    else:
        platform = Platform()
        kwargs   = dict(single_quad=True, eth_lane=1)
    out  = args.output_dir or os.path.join("build", name)
    soc  = NCMBridge(platform, gen=args.gen, link_words=args.link_words, **kwargs)
    Builder(soc, output_dir=out, compile_software=False).build(run=args.build, build_name=name)

if __name__ == "__main__":
    main()
