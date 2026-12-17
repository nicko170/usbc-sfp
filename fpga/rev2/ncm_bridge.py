#!/usr/bin/env python3
#
# OpenSFP-USB rev A gateware: USB3 Gen 1 <-> CDC-NCM <-> 10GBASE-R bridge on GW5AT-LV15MG132.
# MIT License.
#
#   USB-C <-> GTR12 Q0 ln0 (QPLL0, 125 MHz REFCLK0) <-> GW5USB3SerDes <-> USB3PHY (PIPE @125 MHz,
#   "tx" domain) <-> USB3DeviceCore (64-bit Link Layer words @62.5 MHz, sys) <-> ip/ncm.py +
#   ip/datapath10g.py (CDC-NCM function and 10GBASE-R frame engines, 64-bit) <-> LiteEth GTR12 PMA
#   (Q0 ln2, same quad instance, CPLL from the 125 MHz REFCLK0) <-> SFP+
#
# Area history: docs/gateware/AREA.md (upstream cdc_ncm + LiteEth MAC/PCS: 15,634 logic, does not
# fit; this datapath replaces them).
#
# Usage: ncm_bridge.py [--set KNOB=VALUE] [--build | --syn-only] [--output-dir DIR]

import os
import sys
import argparse
import subprocess
from dataclasses import dataclass, replace, asdict

from migen import *

from litex.gen import *

from litex.soc.integration.soc_core import SoCMini
from litex.soc.integration.builder  import Builder

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
from gowin_sweep import overconstrain_gateware, PNR_OVERCONSTRAIN

from usb3_pipe             import GW5USB3SerDes
from usb3_pipe.phy         import USB3PHY
from usb3_core.device      import USB3DeviceCore
from usb3_core.bulk        import USB3BulkIN, USB3BulkOUT
from usb3_core.descriptors import USB3Descriptors, DEVICE_CLASS_IAD
from usb3_core.cdc_ecm     import add_cdc_ecm_strings
from usb3_core.cdc_ncm     import cdc_ncm_interfaces, add_cdc_ncm_requests

from migen.genlib.resetsync import AsyncResetSynchronizer
from litex.soc.cores.clock.gowin_gw5a import GW5APLL

from ncm_bridge_estimate import REV2_QUAD_CSR, merge_liteeth_lane_into_quad
from rev2_platform import Platform, CLK_FABRIC_FREQ

from ip.datapath10g import NCM10GDatapath
from ip import usb3_overlay
from ip.lane_select import add_lane_select
from ip.csr_regs    import CtrlCSR, USBCSR, ETHCSR, LEDs, add_runtime_serial, RegisteredCSRBridge
from ip.csr_regs    import add_runtime_mac, mac_from_serial
from ip.ncm         import add_ntb_input_size_readback

# Configuration ------------------------------------------------------------------------------------

USB_VID = 0x1209 # pid.codes (C6).
USB_PID = 0xf1be # pid.codes PR #1467 (C6, 2026-12-16).

@dataclass(frozen=True)
class NCMBridgeConfig:
    link_words     : int = 1      # 1: USB core 32-bit @125 MHz (no PIPE CDC/word pairs), 2: 64-bit @62.5 MHz.
    sys_mhz        : int = 0      # sys clock (0: 125/link_words); link_words=1 below 125 MHz: PIPE in pipe_cd.
    max_burst      : int = 4      # Bulk IN/OUT max burst (1 KiB slot per packet, 64-bit BSRAM).
    bank_words     : int = 1024   # NTB OUT bank (64-bit words): dwNtbOutMaxSize = 8*bank_words.
    ring_words     : int = 2048   # RX frame ring (64-bit words).
    ntb_in_max     : int = 16384  # dwNtbInMaxSize.
    max_datagrams  : int = 15     # Datagrams per IN NTB.
    pipe_rx_depth  : int = None   # USB3PHY pipe_rx_depth (None: upstream 256 word pairs).
    crc32_cascade  : bool = False # USB3DeviceCore crc32_cascade (cascade: less logic, too deep at 125 MHz).
    lane_select    : bool = True  # USB-C orientation: GTR12 lane 0/1 select (ip/lane_select.py).
    eth_1g         : bool = False # 1000BASE-X variant (separate bitstream, ip/datapath1g.py).

REVA    = NCMBridgeConfig()
CONFIGS = {"revA": REVA}

REV2_QUAD_CSR_1G = os.path.join(os.path.dirname(REV2_QUAD_CSR), "rev2_quad_1g.csr")

def gw5at15_liteeth():
    """LiteEth's GW5 PMA refuses non GW5AST-138B devices and has CSRs for Q1 lanes 0/1 only: bypassed
    here, its CSR is dropped anyway (one CSR per quad, fpga/gowin_serdes/rev2_quad.csr)."""
    import liteeth.phy.serial.baser.pma.gw5 as pma
    pma.gw5_check_lane = lambda platform, lane, name: None
    pma._serdes_csr.setdefault(2, "")
    import liteeth.phy.serial.basex.pma.gw5 as xpma
    import liteeth.phy.serial.basex.wrappers.gw5 as xwrap
    xpma.gw5_check_lane = xwrap.gw5_check_lane = lambda platform, lane, name: None
    xpma._serdes_csr.setdefault(2, "")

class BusPoweredDescriptors(USB3Descriptors):
    """Configuration bmAttributes 0x80: bus-powered (the adapter runs from VBUS only, spec), as
    GET_STATUS(Device) reports (Self Powered = 0); upstream sets 0xc0 (self-powered)."""
    def configuration(self):
        c = super().configuration()
        c[7] = 0x80
        return c

def ncm_descriptors(cfg):
    d = BusPoweredDescriptors(vid=USB_VID, pid=USB_PID, manufacturer="OpenSFP",
        product="OpenSFP-USB NCM", serial="0000000000000000", device_class=DEVICE_CLASS_IAD,
        max_power_ma=896)
    # iMACAddress: mac_from_serial(0) in the table, the board's own one patched in at run time
    # (add_runtime_mac, from the serial the RP2040 writes).
    mac_string = add_cdc_ecm_strings(d, mac_from_serial(0))
    d.interfaces = cdc_ncm_interfaces(0, notif_ept=3, in_ept=1, out_ept=2, mac_string=mac_string,
        max_burst=cfg.max_burst)
    add_cdc_ncm_requests(d, ntb_in_max_size=cfg.ntb_in_max, ntb_out_max_size=8*cfg.bank_words)
    return d

# CRG ----------------------------------------------------------------------------------------------

class _CRG(LiteXModule):
    """sys from the 25 MHz CLK_FABRIC oscillator (fabric PLL), power-on reset."""
    def __init__(self, platform, sys_clk_freq):
        self.cd_sys = ClockDomain()
        self.cd_por = ClockDomain(reset_less=True)
        clk = platform.request("clk_fabric")
        platform.add_period_constraint(clk, 1e9/CLK_FABRIC_FREQ)
        por = Signal(16, reset=2**16 - 1)
        self.comb += self.cd_por.clk.eq(clk)
        self.sync.por += If(por != 0, por.eq(por - 1))
        self.pll = pll = GW5APLL(devicename=platform.devicename, device=platform.device, name="pll")
        self.comb += pll.reset.eq(por != 0)
        pll.register_clkin(clk, CLK_FABRIC_FREQ)
        pll.create_clkout(self.cd_sys, sys_clk_freq)
        pll.add_generated_clock_constraints(platform)

# Bridge -------------------------------------------------------------------------------------------

class NCMBridge(RegisteredCSRBridge, SoCMini):
    def __init__(self, platform, cfg=REVA, eth_lane=2, csr_config=None):
        usb3_clk_freq = 125e6
        lw            = cfg.link_words
        sys_clk_freq  = cfg.sys_mhz*1e6 if cfg.sys_mhz else usb3_clk_freq/lw
        pipe_cd       = (lw == 2) or (sys_clk_freq != usb3_clk_freq)
        usb3_overlay.install() # usb3_pipe overlays (ip/usb3_overlay.py).
        self.crg = _CRG(platform, sys_clk_freq)
        SoCMini.__init__(self, platform, sys_clk_freq, ident="", with_ctrl=False,
            csr_data_width=32)

        # Side channel (C2): UARTBone at 3 Mbaud, C4 registers.
        self.add_uartbone(name="uartbone", uart_name="fpga_uart", baudrate=3_000_000)
        self.ctrl = CtrlCSR()

        # USB3 PHY ---------------------------------------------------------------------------------
        # link_words=1: PIPE, LTSSM, Link Layer and the core in sys at 125 MHz (SerDes TX CDC);
        # link_words=2: PIPE in the GTR12 TX domain ("tx"), core at 62.5 MHz on word pairs.
        serdes = GW5USB3SerDes(platform,
            sys_clk       = self.crg.cd_sys.clk,
            sys_clk_freq  = usb3_clk_freq,
            lane          = 0,
            refclk        = "125M",
            upar_clk      = self.crg.cd_sys.clk,
            xcvr_cd       = "gtr12",
            xcvr_clk_freq = sys_clk_freq,
            tx_cdc        = not pipe_cd,
            csr_config    = csr_config)
        self.usb3_serdes_raw = serdes
        self.cd_gtr12 = ClockDomain()
        self.comb += [
            self.cd_gtr12.clk.eq(self.crg.cd_sys.clk),
            self.cd_gtr12.rst.eq(ResetSignal("sys")),
        ]
        if not pipe_cd:
            self.usb3_serdes = serdes
            self.usb3_phy = phy = USB3PHY(serdes,
                sys_clk_freq = sys_clk_freq,
                role         = "device",
                link_words   = 1,
                with_u1u2    = False)
        else:
            self.usb3_serdes = serdes = ClockDomainsRenamer({"sys": "tx"})(serdes)
            self.usb3_phy = phy = USB3PHY(serdes,
                sys_clk_freq  = sys_clk_freq,
                role          = "device",
                link_words    = lw,
                pipe_cd       = "tx",
                pipe_clk_freq = usb3_clk_freq,
                pipe_rx_depth = cfg.pipe_rx_depth or (256 if lw == 1 else None),
                with_u1u2     = False)

        lane_sel = Constant(0, 1)
        phy_reset = []
        if cfg.lane_select:
            ls = add_lane_select(self, self.usb3_serdes_raw, phy, sys_clk_freq)
            lane_sel = ls.sel
            phy_reset.append(ls.phy_reset)

        # USB3 Device Core -------------------------------------------------------------------------
        descriptors = ncm_descriptors(cfg)
        self.usb3_core = core = USB3DeviceCore(phy, sys_clk_freq, descriptors, endpoints=[
            USB3BulkIN(ept=1,  max_burst=cfg.max_burst, data_width=32*lw),
            USB3BulkOUT(ept=2, max_burst=cfg.max_burst, data_width=32*lw, with_zlp=True),
            USB3BulkIN(ept=3,  max_burst=2),
        ], crc32_cascade=cfg.crc32_cascade)
        eps = core.endpoints

        if cfg.eth_1g:
            # 1000BASE-X PHY (LiteEth GW5_1000BASEX, lane merged into the USB quad instance) -------
            from liteeth.phy.serial.basex.wrappers.gw5 import GW5_1000BASEX
            from ip.datapath1g import NCM1GDatapath
            tcl_start = len(platform.toolchain.additional_tcl_commands)
            self.eth_phy = ephy = GW5_1000BASEX(platform, with_csr=False, lane=eth_lane,
                pcs_kwargs=dict(sys_clk_freq=sys_clk_freq))
            merge_liteeth_lane_into_quad(platform, serdes_owner(self).gtr12, ephy.serdes, eth_lane,
                tcl_start)
            eth_clk_freq = 125e6
            cd_tx, cd_rx = ephy.cd_eth_tx, ephy.cd_eth_rx
            self.ncm = ncm = NCM1GDatapath(core.ep0, eps[0], eps[1], eps[2], ephy, sys_clk_freq,
                bank_words=cfg.bank_words, ring_words=cfg.ring_words,
                ntb_in_default=cfg.ntb_in_max, max_datagrams=cfg.max_datagrams)
            block_lock = ephy.link_up
        else:
            # 10GBASE-R PMA (LiteEth GTR12 PMA, lane merged into the USB quad instance) ------------
            from liteeth.phy.serial.baser.pma.gw5 import PMA_GW5_10G_BASER
            tcl_start = len(platform.toolchain.additional_tcl_commands)
            self.eth_pma = pma = PMA_GW5_10G_BASER(platform, lane=eth_lane)
            merge_liteeth_lane_into_quad(platform, serdes_owner(self).gtr12, pma, eth_lane, tcl_start)
            eth_clk_freq = 10.3125e9/64
            cd_tx, cd_rx = pma.cd_eth_tx, pma.cd_eth_rx
            # CDC-NCM <-> 10GBASE-R datapath -------------------------------------------------------
            self.ncm = ncm = NCM10GDatapath(core.ep0, eps[0], eps[1], eps[2], pma,
                bank_words=cfg.bank_words, ring_words=cfg.ring_words,
                ntb_in_default=cfg.ntb_in_max, max_datagrams=cfg.max_datagrams)
            block_lock = ncm.pcs_rx.rx_block_lock
        self.cd_eth_tx = cd_tx
        self.cd_eth_rx = cd_rx
        platform.add_period_constraint(cd_tx.clk, 1e9/eth_clk_freq)
        platform.add_period_constraint(cd_rx.clk, 1e9/eth_clk_freq)
        platform.add_false_path_constraints(self.crg.cd_sys.clk, cd_tx.clk, cd_rx.clk,
            self.usb3_serdes_raw.gtr12.cd_tx.clk, self.usb3_serdes_raw.gtr12.cd_rx.clk)

        # Registers (C4), runtime serial, connect policy, LEDs -----------------------------------
        self.usb = usb = USBCSR(sys_clk_freq, core.ready, core.configured, ncm.active, lane_sel, ncm.ev)
        self.eth = ETHCSR(block_lock, ncm.link_up, ncm.ev, speed=int(cfg.eth_1g))
        chars = add_runtime_serial(self, core.ep0, descriptors, usb._serial0.storage,
            usb._serial1.storage)
        add_runtime_mac(self, core.ep0, descriptors, chars)
        add_ntb_input_size_readback(self, core.ep0, descriptors, ncm.control.ntb_in_size)
        phy_rst = Signal()
        self.sync += phy_rst.eq(Reduce("OR", phy_reset + [~usb.enabled])) # Registered (fanout).
        self.comb += phy.reset_sys.eq(phy_rst)
        if cfg.lane_select:
            self.comb += ls.force.eq(usb.lane_force)
        activity = Signal()
        self.comb += activity.eq(ncm.ev["usb_tx_frames"] | ncm.ev["eth_tx_frames"])
        self.leds = LEDs(sys_clk_freq, usb.stable.o & ncm.link_up, activity,
            pads=[platform.request("led_link_fpga"), platform.request("led_act_fpga")])
        # FPGA_IRQ_N: inactive on rev A (the RP2040 polls usb_status/eth_status).
        self.comb += platform.request("fpga_irq_n").eq(1)

def serdes_owner(top):
    return top.usb3_serdes_raw

# Build --------------------------------------------------------------------------------------------

def gowin_syn_only(gateware_dir, gowin_home="/opt/gowin/current"):
    """Run Gowin synthesis only (run.tcl with `run syn`): resource counts without P&R."""
    tcl = open(os.path.join(gateware_dir, "run.tcl")).read().replace("run all", "run syn")
    open(os.path.join(gateware_dir, "run_syn.tcl"), "w").write(tcl)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
        PATH=os.path.join(gowin_home, "IDE/bin") + ":" + os.environ["PATH"])
    with open(os.path.join(gateware_dir, "gowin_syn.log"), "w") as log:
        return subprocess.run(["gw_sh", "run_syn.tcl"], cwd=gateware_dir, env=env, stdout=log,
            stderr=subprocess.STDOUT).returncode

def main():
    parser = argparse.ArgumentParser(description="OpenSFP-USB rev A USB3 Gen1 <-> NCM <-> 10GBASE-R bridge.")
    parser.add_argument("--config",     default="revA", choices=list(CONFIGS))
    parser.add_argument("--set",        default=[], action="append", metavar="KNOB=VALUE",
        help="Override a NCMBridgeConfig knob (ex: --set max_burst=8).")
    parser.add_argument("--gowin-opt",  default=["place_option=3", "route_option=2"], action="append", metavar="OPT=VALUE",
        help="Gowin set_option (ex: opt_goal=area).")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--build",      action="store_true", help="Gowin synthesis + P&R + bitstream.")
    parser.add_argument("--syn-only",   action="store_true", help="Gowin synthesis only.")
    parser.add_argument("--overconstrain", type=float, default=PNR_OVERCONSTRAIN,
        help="P&R target = nominal sys/eth clocks x F (judged against nominal; 1: nominal).")
    args = parser.parse_args()

    cfg = CONFIGS[args.config]
    for kv in args.set:
        k, v = kv.split("=")
        cur = getattr(cfg, k)
        cfg = replace(cfg, **{k: (v == "True") if isinstance(cur, bool) else
            (None if v == "None" else int(v))})
    out = args.output_dir or os.path.join(HERE, "build", f"ncm_{args.config}")
    gw5at15_liteeth()
    platform = Platform()
    # Multi boot (docs/MULTIBOOT.md): golden fallback at 0x800000, next image at 0x000000.
    platform.toolchain.options.update({"multi_boot": 1, "multiboot_address_width": 24,
        "multiboot_spi_flash_address": "0x000000"})
    for kv in args.gowin_opt:
        k, v = kv.split("=")
        platform.toolchain.options[k] = v
    print("config:", asdict(cfg), "gowin:", args.gowin_opt)
    top = NCMBridge(platform, cfg=cfg, eth_lane=2,
        csr_config=open(REV2_QUAD_CSR_1G if cfg.eth_1g else REV2_QUAD_CSR).read())
    gen = os.path.join(HERE, "generated") if not cfg.eth_1g else os.path.join(out, "generated")
    os.makedirs(gen, exist_ok=True)
    builder = Builder(top, output_dir=out, compile_software=False, compile_gateware=False,
        csr_csv=os.path.join(gen, "csr.csv"), csr_json=os.path.join(out, "csr.json"))
    builder.build(build_name="ncm_bridge", run=False)
    from litex.soc.integration.export import get_csr_header
    open(os.path.join(gen, "csr.h"), "w").write(get_csr_header(top.csr_regions, top.constants,
        with_access_functions=False))
    # Reproducible generated files: no generation timestamp (LiteX writes "... on <date time>").
    import re
    for f in ("csr.csv", "csr.h"):
        p = os.path.join(gen, f)
        txt = open(p).read()
        open(p, "w").write(re.sub(r"(Auto-generated by LiteX \([0-9a-f]+\)) on [0-9-]+ [0-9:]+",
            r"\1", txt))
    gateware_dir = os.path.join(out, "gateware")
    # P&R target above the nominal clocks (tools/gowin_sweep.py PNR_OVERCONSTRAIN, docs/TIMING.md).
    overconstrain_gateware(gateware_dir, args.overconstrain)
    if args.build:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
            PATH="/opt/gowin/current/IDE/bin:" + os.environ["PATH"])
        rc = subprocess.run(["gw_sh", "run.tcl"], cwd=gateware_dir, env=env,
            stdout=open(os.path.join(gateware_dir, "gowin.log"), "w"),
            stderr=subprocess.STDOUT).returncode
        sys.exit(rc)
    if args.syn_only:
        sys.exit(gowin_syn_only(gateware_dir))

if __name__ == "__main__":
    main()
