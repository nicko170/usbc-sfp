#!/usr/bin/env python3
#
# OpenSFP-USB rev2 bring-up bitstreams (docs/BRINGUP_IMAGES.md, docs/BRINGUP.md), all on the rev A
# platform (C1 pin map, 25 MHz CLK_FABRIC -> PLL -> sys 125 MHz) with UARTBone at 3 Mbaud (C2) and
# the C4 ctrl registers (ctrl_id tells the images apart):
#
#   heartbeat  first JTAG load: ctrl_id 0x0F5FB001, scratch, sys cycle counter (clock check),
#              LED_LINK 1 Hz heartbeat, LED_ACT on UART activity, leds_override.
#   prbs       ctrl_id 0x0F5FB002: PRBS31 (IEEE 802.3 49.2.8/49.2.12, LiteEth GW5_10G_BASER PCS) at
#              10.3125 Gb/s on GTR12 Q0 lane 2 (SFP+, DAC loopback) and lane 3 (TEST_LANE3 loopback
#              pads); per lane: eth<n>_control (tx/rx PRBS enable, counter pause), error counter,
#              block lock / link status, sys-domain block counter (bits checked = 66 x blocks).
#   usbloop    ctrl_id 0x0F5FB003: USB 3.2 Gen 1 Bulk loopback (usb3_pipe example, EP1 IN / EP2 OUT,
#              usb3_pipe default VID:PID 1d50:605a) with the product's lane select (both USB-C orientations), PHY at
#              125 MHz (link_words=1) as the product; usb_status (u0, lane).
#
# Usage: bringup.py --image heartbeat|prbs|usbloop [--build] [--output-dir build/bringup/<image>]
# MIT License.

import os
import sys
import argparse
import subprocess

from migen import *
from migen.genlib.cdc import MultiReg

from litex.gen import *

from litex.soc.interconnect.csr import CSRStatus, CSRStorage, CSRField
from litex.soc.integration.soc_core import SoCMini
from litex.soc.integration.builder  import Builder

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
from gowin_sweep import overconstrain_gateware, PNR_OVERCONSTRAIN

from rev2_platform import Platform
from ncm_bridge import _CRG, gw5at15_liteeth, REV2_QUAD_CSR
from ncm_bridge_estimate import merge_liteeth_lane_into_quad
from ip.csr_regs import LEDs, RegisteredCSRBridge

SYS_CLK_FREQ = 125e6
IMAGE_IDS = {"heartbeat": 0x0F5FB001, "prbs": 0x0F5FB002, "usbloop": 0x0F5FB003}
REV2_QUAD_CSR_PRBS = os.path.join(os.path.dirname(REV2_QUAD_CSR), "rev2_quad_prbs.csr")

class BringupCtrl(LiteXModule):
    """C4 ctrl block of the bring-up images: id (image), scratch, cycles (sys cycle counter)."""
    def __init__(self, ident):
        self._id      = CSRStatus(32, reset=ident, description="Bring-up image identifier.")
        self._scratch = CSRStorage(32, reset=0x12345678, description="Scratch register.")
        self._cycles  = CSRStatus(32, description="sys clock cycles (free running, 125 MHz).")
        self.sync += self._cycles.status.eq(self._cycles.status + 1)

class BringupSoC(RegisteredCSRBridge, SoCMini):
    def __init__(self, platform, image):
        assert image in IMAGE_IDS
        self.crg = _CRG(platform, SYS_CLK_FREQ)
        SoCMini.__init__(self, platform, SYS_CLK_FREQ, ident="", with_ctrl=False, csr_data_width=32)
        self.add_uartbone(name="uartbone", uart_name="fpga_uart", baudrate=3_000_000)
        self.ctrl = BringupCtrl(IMAGE_IDS[image])

        # LEDs: heartbeat (1 Hz) on LED_LINK unless the image has a better status, UART activity.
        hb = Signal(max=int(SYS_CLK_FREQ))
        hb_led = Signal()
        self.sync += If(hb == int(SYS_CLK_FREQ/2) - 1, hb.eq(0), hb_led.eq(~hb_led)).Else(hb.eq(hb + 1))
        uart_rx = Signal()
        self.specials += MultiReg(platform.lookup_request("fpga_uart").rx, uart_rx)
        uart_rx_d = Signal()
        self.sync += uart_rx_d.eq(uart_rx)
        self.link_led = hb_led
        self.comb += platform.request("fpga_irq_n").eq(1)

        if image == "prbs":
            self.add_prbs(platform)
        if image == "usbloop":
            self.add_usbloop(platform)
        self.leds = LEDs(SYS_CLK_FREQ, self.link_led, uart_rx != uart_rx_d,
            pads=[platform.request("led_link_fpga"), platform.request("led_act_fpga")])

    def quad_owner(self, platform, csr_config):
        """GW5USB3SerDes on lane 0: the GTR12 quad instance (as the product), quad CSR."""
        from usb3_pipe import GW5USB3SerDes
        serdes = GW5USB3SerDes(platform,
            sys_clk       = self.crg.cd_sys.clk,
            sys_clk_freq  = SYS_CLK_FREQ,
            lane          = 0,
            refclk        = "125M",
            upar_clk      = self.crg.cd_sys.clk,
            xcvr_cd       = "gtr12",
            xcvr_clk_freq = SYS_CLK_FREQ,
            tx_cdc        = True,
            csr_config    = csr_config)
        self.cd_gtr12 = ClockDomain()
        self.comb += [self.cd_gtr12.clk.eq(self.crg.cd_sys.clk), self.cd_gtr12.rst.eq(ResetSignal("sys"))]
        self.usb3_serdes = serdes
        return serdes

    def add_prbs(self, platform):
        from liteeth.phy.serial.baser.wrappers.gw5 import GW5_10G_BASER
        gw5at15_liteeth()
        import liteeth.phy.serial.baser.pma.gw5 as pma
        pma._serdes_csr.setdefault(3, "")
        owner = self.quad_owner(platform, open(REV2_QUAD_CSR_PRBS).read())
        clocks = []
        links = []
        for lane in (2, 3):
            tcl_start = len(platform.toolchain.additional_tcl_commands)
            phy = GW5_10G_BASER(platform, lane=lane, with_csr=True, with_prbs=True)
            phy = ClockDomainsRenamer({"eth_tx": f"eth{lane}_tx", "eth_rx": f"eth{lane}_rx"})(phy)
            merge_liteeth_lane_into_quad(platform, owner.gtr12, phy.pma, lane, tcl_start)
            self.add_module(f"eth{lane}", phy)
            st = PRBSStatus(phy, f"eth{lane}_rx")
            self.add_module(f"prbs{lane}", st)
            for cd in (phy.cd_eth_tx, phy.cd_eth_rx):
                platform.add_period_constraint(cd.clk, 1e9/(10.3125e9/64))
                clocks.append(cd.clk)
            links.append(st.link)
        platform.add_false_path_constraints(self.crg.cd_sys.clk, owner.gtr12.cd_tx.clk,
            owner.gtr12.cd_rx.clk, *clocks)
        self.link_led = Mux(links[0] & links[1], 1, self.link_led)

    def add_usbloop(self, platform):
        from usb3_pipe.phy import USB3PHY
        from usb3_core.examples import add_usb3_example
        from ip import usb3_overlay
        from ip.lane_select import add_lane_select
        usb3_overlay.install()
        serdes = self.quad_owner(platform, open(REV2_QUAD_CSR).read())
        self.usb3_phy = phy = USB3PHY(serdes, sys_clk_freq=SYS_CLK_FREQ, role="device",
            link_words=1, with_u1u2=False)
        ls = add_lane_select(self, serdes, phy, SYS_CLK_FREQ)
        rst = Signal()
        self.sync += rst.eq(ls.phy_reset)
        self.comb += phy.reset_sys.eq(rst)
        add_usb3_example(self, phy, SYS_CLK_FREQ, example="loopback", max_burst=4, with_trace=False)
        self.usb = usb = UsbLoopCSR()
        self.comb += [usb._status.fields.u0.eq(phy.u0), usb._status.fields.lane.eq(ls.sel),
            ls.force.eq(usb._ctrl.fields.lane_force)]
        platform.add_false_path_constraints(self.crg.cd_sys.clk, serdes.gtr12.cd_tx.clk,
            serdes.gtr12.cd_rx.clk)
        self.link_led = Mux(phy.u0, 1, self.link_led)

class UsbLoopCSR(LiteXModule):
    """usb_status / usb_ctrl, C4 bit positions (u0, lane / lane_force)."""
    def __init__(self):
        self._status = CSRStatus(fields=[
            CSRField("u0",   size=1, offset=0, description="Link in U0."),
            CSRField("lane", size=1, offset=1, description="0: CC1/lane 0, 1: CC2/lane 1."),
        ])
        self._ctrl = CSRStorage(fields=[
            CSRField("lane_force", size=2, offset=1, description="0 auto, 1 lane 0, 2 lane 1."),
        ])

class PRBSStatus(LiteXModule):
    """PRBS lane status in sys: link (PCS block lock and status), blocks received (eth_rx cycles with
    a block, sys-synchronized gray count: bits checked = 66 x blocks)."""
    def __init__(self, phy, cd_rx):
        self.link = Signal()
        self._status = CSRStatus(fields=[
            CSRField("block_lock", size=1, offset=0),
            CSRField("link_up",    size=1, offset=1),
        ])
        self._blocks = CSRStatus(32, description="Blocks received (66 bits each), wraps.")
        lock = Signal()
        self.specials += [
            MultiReg(phy.pcs.rx_block_lock, lock),
            MultiReg(phy.link_up, self.link),
        ]
        self.comb += [self._status.fields.block_lock.eq(lock), self._status.fields.link_up.eq(self.link)]
        cnt = Signal(32)
        g   = Signal(32)
        gs  = Signal(32)
        sync = getattr(self.sync, cd_rx)
        sync += [If(phy.pma.rx_ce, cnt.eq(cnt + 1)), g.eq(cnt ^ (cnt >> 1))]
        self.specials += MultiReg(g, gs)
        b = [gs[31]]
        for i in reversed(range(31)):
            b.insert(0, b[0] ^ gs[i])
        self.sync += self._blocks.status.eq(Cat(*b))

def build_args():
    p = argparse.ArgumentParser(description="OpenSFP-USB rev2 bring-up bitstreams.")
    p.add_argument("--image", required=True, choices=list(IMAGE_IDS))
    p.add_argument("--build", action="store_true")
    p.add_argument("--overconstrain", type=float, default=PNR_OVERCONSTRAIN,
        help="P&R target = nominal sys/eth clocks x F (judged against nominal; 1: nominal).")
    p.add_argument("--output-dir", default=None)
    return p.parse_args()

def main():
    a = build_args()
    out = a.output_dir or os.path.join(HERE, "build", "bringup", a.image)
    platform = Platform()
    platform.toolchain.options.update({"place_option": 3, "route_option": 2})
    top = BringupSoC(platform, a.image)
    builder = Builder(top, output_dir=out, compile_software=False, compile_gateware=False,
        csr_csv=os.path.join(out, "csr.csv"))
    builder.build(build_name=f"opensfp_{a.image}", run=False)
    # P&R target above the nominal clocks (tools/gowin_sweep.py PNR_OVERCONSTRAIN, docs/TIMING.md).
    overconstrain_gateware(os.path.join(out, "gateware"), a.overconstrain)
    if a.build:
        gw = os.path.join(out, "gateware")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
            PATH="/opt/gowin/current/IDE/bin:" + os.environ["PATH"])
        rc = subprocess.run(["gw_sh", "run.tcl"], cwd=gw, env=env,
            stdout=open(os.path.join(gw, "gowin.log"), "w"), stderr=subprocess.STDOUT).returncode
        sys.exit(rc)

if __name__ == "__main__":
    main()
