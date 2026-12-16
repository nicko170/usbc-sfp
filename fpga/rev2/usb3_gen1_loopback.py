#!/usr/bin/env python3
#
# OpenSFP-USB rev2: minimal USB3 Gen 1 (5 Gb/s) Bulk loopback on a Gowin GW5AT-LV15MG132.
# MIT License.
#
# usb3_pipe has the GW5AT-15 GTR12 SerDes support (usb3_pipe/serdes.py GW5USB3SerDes, Q0 lane 0,
# QPLL0, 125 MHz REFCLK0, configuration usb3_pipe/gw5/usb3_5g_q0_ln0_ref125_qpll0.csr) but no
# GW5AT-15 target, so this is a minimal LiteX top wired as usb3_pipe's Tang Mega 138K Pro target
# (bench/sipeed_tang_mega_138k_pro.py, validated Gen 1 on GTR12):
#   - GTR12 Q0 lane 0 (dedicated pads A1/A2 RX, B3/C3 TX) <- USB-C SuperSpeed pair (via a Type-C mux).
#   - PIPE + SerDes datapath on the GTR12 TX clock (125 MHz, "tx" domain, USB3PHY pipe_cd).
#   - LTSSM / Link Layer / Device Core in sys at 62.5 MHz, 64-bit Link Layer words (link_words=2).
#   - usb3_core "loopback" example: Bulk OUT EP2 -> 512x64b FIFO -> Bulk IN EP1.
#
# Board I/O below is a PLACEHOLDER until the rev2 schematic exists: clk50 on N9 (GCLK-capable, the
# 50 MHz oscillator pin of Gowin's DK_USB_GW5ART-LV15MG132P), LEDs on G14/G13, serial F14/E14 (all
# bank 1, as on Sipeed's SLogic16U3, a GW5AT-LV15MG132 USB3 board). The GTR12 lane and
# reference clock pads are dedicated (no constraints needed). 125 MHz must be fed to Q0 REFCLK0.
#
# Usage (from repo root, after tools/bootstrap-gateware.sh): make -C fpga/rev2
#   --build runs the Gowin toolchain (gw_sh) as well; without it only Verilog/TCL/CST/SDC are made.

import os
import argparse

from migen import *
from migen.genlib.resetsync import AsyncResetSynchronizer
from migen.genlib.cdc import MultiReg

from litex.gen import *

from litex.build.generic_platform import Pins, IOStandard, Subsignal
from litex.build.gowin.platform   import GowinPlatform

from litex.soc.cores.clock.gowin_gw5a import GW5APLL
from litex.soc.integration.soc_core   import SoCMini
from litex.soc.integration.builder    import Builder

from usb3_pipe          import GW5USB3SerDes
from usb3_pipe.phy      import USB3PHY
from usb3_core.examples import add_usb3_example

# Platform (placeholder I/O) -----------------------------------------------------------------------

_io = [
    ("clk50",    0, Pins("N9"),  IOStandard("LVCMOS33")), # All placeholder pins in bank 1 (3.3V).
    ("user_led", 0, Pins("G14"), IOStandard("LVCMOS33")), # SerDes ready.
    ("user_led", 1, Pins("G13"), IOStandard("LVCMOS33")), # LTSSM in U0.
    ("usb_orient", 0, Pins("E13"), IOStandard("LVCMOS33")), # Lane select (RP2040 from CC1/CC2), placeholder.
    ("serial",   0,
        Subsignal("tx", Pins("F14")),
        Subsignal("rx", Pins("E14")),
        IOStandard("LVCMOS33")),
]

class Platform(GowinPlatform):
    def __init__(self, toolchain="gowin"):
        GowinPlatform.__init__(self,
            device     = "GW5AT-LV15MG132C1/I0",
            io         = _io,
            toolchain  = toolchain,
            devicename = "GW5AT-15B") # Device version B: Gowin >= 1.9.12 (gw5/ TOMLs use its schema).
        self.toolchain.options["bit_security"] = 0
        self.toolchain.options["bit_encrypt"]  = 0
        self.toolchain.options["bit_compress"] = 0

# CRG ----------------------------------------------------------------------------------------------

class _CRG(LiteXModule):
    def __init__(self, platform, sys_clk_freq):
        self.rst    = Signal()
        self.cd_sys = ClockDomain()
        self.cd_por = ClockDomain(reset_less=True)

        # # #

        clk50 = platform.request("clk50")
        platform.add_period_constraint(clk50, 1e9/50e6)
        por_count = Signal(16, reset=2**16 - 1)
        por_done  = Signal()
        self.comb += [self.cd_por.clk.eq(clk50), por_done.eq(por_count == 0)]
        self.sync.por += If(~por_done, por_count.eq(por_count - 1))

        self.pll = pll = GW5APLL(devicename=platform.devicename, device=platform.device, name="pll")
        self.comb += pll.reset.eq(~por_done | self.rst)
        pll.register_clkin(clk50, 50e6)
        pll.create_clkout(self.cd_sys, sys_clk_freq)
        pll.add_generated_clock_constraints(platform)

# SoC ----------------------------------------------------------------------------------------------

class USB3Gen1LoopbackSoC(SoCMini):
    def __init__(self, platform, sys_clk_freq=62.5e6, with_uartbone=False, max_burst=8, lanes=1,
        lane_select=False):
        usb3_clk_freq = 125e6 # GTR12 TX fabric clock at 5 Gb/s with 40-bit words.
        phy_cd        = "tx"
        if lanes == 2:
            return self.init_two_lanes(platform, sys_clk_freq, usb3_clk_freq, with_uartbone, max_burst)

        self.crg = _CRG(platform, sys_clk_freq)
        SoCMini.__init__(self, platform, sys_clk_freq, ident="OpenSFP-USB rev2 USB3 Gen1 loopback")
        if with_uartbone:
            self.add_uartbone(baudrate=115200)

        # USB3 SerDes: GW5AT-15 -> Q0 / QPLL0 defaults (gtr12_primitives -> GTR12_QUADB).
        serdes = GW5USB3SerDes(platform,
            sys_clk       = self.crg.cd_sys.clk,
            sys_clk_freq  = usb3_clk_freq,
            lane          = 0,
            refclk        = "125M",
            upar_clk      = self.crg.cd_sys.clk,
            xcvr_cd       = "gtr12",
            xcvr_clk_freq = sys_clk_freq,
            tx_cdc        = False)
        self.cd_gtr12 = ClockDomain()
        self.comb += [
            self.cd_gtr12.clk.eq(self.crg.cd_sys.clk),
            self.cd_gtr12.rst.eq(self.crg.cd_sys.rst),
        ]
        if lane_select:
            self.add_lane_select(platform, serdes.gtr12)
        self.usb3_serdes = serdes = ClockDomainsRenamer({"sys": phy_cd})(serdes)

        # USB3 PHY (PIPE in pipe_cd, LTSSM in sys) + Device Core loopback example.
        self.usb3_phy = phy = USB3PHY(
            serdes        = serdes,
            sys_clk_freq  = sys_clk_freq,
            role          = "device",
            link_words    = 2,
            pipe_cd       = phy_cd,
            pipe_clk_freq = usb3_clk_freq,
            with_u1u2     = False)
        add_usb3_example(self, phy, sys_clk_freq, example="loopback", max_burst=max_burst,
            with_trace=False)

        leds = [platform.request("user_led", i) for i in range(2)]
        self.comb += [leds[0].eq(serdes.ready), leds[1].eq(phy.u0)]

    def add_lane_select(self, platform, gtr12):
        """AREA PROTOTYPE (not functionally validated): one USB3 PHY datapath steered onto GTR12 lane 0
        or lane 1 (USB-C orientation, one lane per orientation, no mux) by a static select pin (RP2040
        from CC1/CC2; the PHY is held in reset while it changes): both lanes get the same TX words
        and controls, the RX words/status of the selected lane are muxed, the two recovered RX
        clocks through a glitch-free DCS. Missing for a real implementation (upstream liteiclink
        GTR12/usb3_pipe GW5USB3SerDes patch): TX Electrical Idle UPAR address bit 9 from the select
        (gw5_tx_idle_reg: 0x200 per lane), unselected lane TX kept in electrical idle, PHY reset
        on select changes, lane 1 in the quad CSR (rev2_quad.csr has it)."""
        sel   = Signal()
        self.specials += MultiReg(platform.request("usb_orient"), sel, "gtr12")
        p     = gtr12.gtr12_params
        for name in ["FABRIC_LN{}_RSTN_I", "LANE{}_PCS_TX_RST", "LANE{}_PCS_RX_RST",
                     "LANE{}_FABRIC_TX_CLK", "FABRIC_LN{}_TXDATA_I", "FABRIC_LN{}_TX_VLD_IN",
                     "LANE{}_ALIGN_TRIGGER"]:
            p["i_" + name.format(1)] = p["i_" + name.format(0)]
        rx_clk = p["o_LANE0_PCS_RX_O_FABRIC_CLK"]
        rx0, rx1 = Signal(), Signal()
        p["o_LANE0_PCS_RX_O_FABRIC_CLK"] = rx0
        p["o_LANE1_PCS_RX_O_FABRIC_CLK"] = rx1
        self.specials += Instance("DCS", p_DCS_MODE="RISING", i_CLKIN0=rx0, i_CLKIN1=rx1,
            i_CLKIN2=0, i_CLKIN3=0, i_CLKSEL=Cat(~sel, sel, C(0, 2)), i_SELFORCE=0, o_CLKOUT=rx_clk)
        p["i_LANE1_FABRIC_RX_CLK"] = p["i_LANE0_FABRIC_RX_CLK"]
        empty = p["o_LANE0_RX_IF_FIFO_EMPTY"]
        for name in ["FABRIC_LN{}_RXDATA_O", "FABRIC_LN{}_RX_VLD_OUT", "LANE{}_RX_IF_FIFO_EMPTY",
                     "FABRIC_LN{}_PMA_RX_LOCK_O", "LANE{}_ALIGN_LINK", "LANE{}_K_LOCK",
                     "FABRIC_LN{}_RXELECIDLE_O", "FABRIC_LN{}_ASTAT_O", "FABRIC_LN{}_STAT_O"]:
            k0, k1 = "o_" + name.format(0), "o_" + name.format(1)
            out = p[k0]
            s0, s1 = Signal(len(out)), Signal(len(out))
            p[k0], p[k1] = s0, s1
            self.comb += out.eq(Mux(sel, s1, s0))
            if "EMPTY" in name:
                p["i_LANE0_RX_IF_FIFO_RDEN"] = ~s0
                p["i_LANE1_RX_IF_FIFO_RDEN"] = ~s1

    def init_two_lanes(self, platform, sys_clk_freq, usb3_clk_freq, with_uartbone, max_burst):
        """USB-C orientation by the PHY, one GTR12 lane per plug orientation (Q0 ln0: CC1 pair, Q0
        ln1: CC2 pair, no mux): usb3_pipe's upstream two-lane device (as bench/
        sipeed_tang_mega_138k_pro.py USB3X2SoC --lanes-core --no-x2): USB3PHY(lanes=2,
        x2_capable=False) with the Configuration Lane detected from the host, USB3PHYX2Link, Gen 1x1."""
        from migen.genlib.resetsync import AsyncResetSynchronizer
        from usb3_pipe.phy import USB3PHYX2Link
        self.crg = _CRG(platform, sys_clk_freq)
        SoCMini.__init__(self, platform, sys_clk_freq, ident="OpenSFP-USB rev2 USB3 Gen1 loopback x2 lanes")
        if with_uartbone:
            self.add_uartbone(baudrate=115200)
        self.cd_gtr12 = ClockDomain()
        self.cd_pipe  = ClockDomain()
        self.comb += [self.cd_gtr12.clk.eq(self.crg.cd_sys.clk), self.cd_gtr12.rst.eq(self.crg.cd_sys.rst)]
        serdes = []
        for lane in range(2):
            serdes.append(GW5USB3SerDes(platform,
                sys_clk       = self.crg.cd_sys.clk,
                sys_clk_freq  = usb3_clk_freq,
                lane          = lane,
                refclk        = "125M",
                upar_clk      = self.crg.cd_sys.clk,
                xcvr_cd       = "gtr12",
                xcvr_clk_freq = sys_clk_freq,
                tx_cdc        = False,
                quad_owner    = None if lane == 0 else serdes[0],
                tx_clk        = None if lane == 0 else serdes[0].gtr12.cd_tx.clk))
        gtr12 = serdes[0].gtr12
        self.cd_pipe.clk = gtr12.cd_tx.clk
        platform.add_false_path_constraints(gtr12.cd_tx.clk, *[s.gtr12.cd_rx.clk for s in serdes])
        self.specials += AsyncResetSynchronizer(self.cd_pipe, self.crg.cd_sys.rst | ~gtr12.pll_lock)
        serdes = [ClockDomainsRenamer({"sys": "pipe"})(s) for s in serdes]
        self.usb3_serdes, self.usb3_serdes1 = serdes
        self.usb3_phy = phy = USB3PHY(
            serdes               = serdes,
            sys_clk_freq         = sys_clk_freq,
            role                 = "device",
            with_endianness_swap = False,
            lanes                = 2,
            x2_capable           = False,
            pipe_cd              = "pipe",
            pipe_clk_freq        = usb3_clk_freq)
        self.usb3_link = link = USB3PHYX2Link(phy, rx_buffer_depth=512)
        add_usb3_example(self, link, sys_clk_freq, example="loopback", max_burst=max_burst,
            with_trace=False)
        leds = [platform.request("user_led", i) for i in range(2)]
        self.comb += [leds[0].eq(phy.ready), leds[1].eq(phy.u0)]

# Build --------------------------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="OpenSFP-USB rev2: USB3 Gen1 loopback (GW5AT-15).")
    parser.add_argument("--output-dir",    default="build/usb3_gen1_loopback")
    parser.add_argument("--build",         action="store_true", help="Also run the Gowin toolchain.")
    parser.add_argument("--with-uartbone", action="store_true", help="UARTBone on the serial pins.")
    parser.add_argument("--sys-clk-freq",  default=62.5e6, type=float)
    parser.add_argument("--max-burst",     default=8, type=int, choices=[2, 4, 8, 16],
        help="Bulk max burst (upstream GW5AT-15 validation used 16: +8 BSRAM).")
    parser.add_argument("--lanes",         default=1, type=int, choices=[1, 2],
        help="2: one GTR12 lane per USB-C orientation, upstream two-lane PHY (Gen 1x1).")
    parser.add_argument("--lane-select",   action="store_true",
        help="AREA PROTOTYPE: one PHY datapath steered onto lane 0/1 by the usb_orient pin.")
    parser.add_argument("--syn-only",      action="store_true", help="Gowin synthesis only.")
    args = parser.parse_args()

    platform = Platform()
    soc      = USB3Gen1LoopbackSoC(platform, sys_clk_freq=args.sys_clk_freq,
        with_uartbone=args.with_uartbone, max_burst=args.max_burst, lanes=args.lanes,
        lane_select=args.lane_select)
    builder  = Builder(soc, output_dir=args.output_dir,
        csr_csv=os.path.join(args.output_dir, "csr.csv"), compile_software=False)
    builder.build(run=args.build, build_name="usb3_gen1_loopback")
    if args.syn_only:
        from ncm_bridge import gowin_syn_only
        raise SystemExit(gowin_syn_only(builder.gateware_dir))

if __name__ == "__main__":
    main()
