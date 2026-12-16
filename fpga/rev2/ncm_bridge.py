#!/usr/bin/env python3
#
# OpenSFP-USB rev A gateware: USB3 Gen 1 <-> CDC-NCM <-> 10GBASE-R bridge on GW5AT-LV15MG132.
# MIT License.
#
#   USB-C <-> GTR12 Q0 ln0 (QPLL0, 125 MHz REFCLK0) <-> GW5USB3SerDes <-> USB3PHY (PIPE @125 MHz,
#   pipe_cd) <-> USB3DeviceCore (64-bit Link Layer words @62.5 MHz) <-> NCM function (upstream
#   usb3_core.cdc_ncm building blocks, sized here) <-> LiteEthMACCore <-> GW5_10G_BASER
#   (GTR12 Q0 ln2, same quad instance) <-> SFP+
#
# All area choices are knobs of NCMBridgeConfig (defaults = rev A choices, "baseline" = the upstream
# defaults used by ncm_bridge_estimate.py). Nothing in third_party/ is edited: LiteEth's GW5AST-138B
# device check is bypassed by monkeypatch for the GW5AT-15 (see gw5at15_liteeth()) and the LiteEth
# lane is merged into the usb3_pipe quad instance (merge_liteeth_lane_into_quad).
#
# --part selects an ablation for the per-module breakdown (cut streams fed by LFSRs / folded into
# XOR registers so nothing is trimmed): full, or usbphy[+core[+ncm]][+ethphy[+mac]].
#
# Usage: ncm_bridge.py [--config revA|baseline] [--part full] [--device gw5at15|gw5ast138]
#                      [--build | --syn-only] [--output-dir DIR]

import os
import sys
import argparse
import subprocess
from dataclasses import dataclass, replace, asdict

from migen import *

from litex.gen import *

from litex.soc.interconnect           import stream
from litex.soc.integration.soc_core   import SoCMini
from litex.soc.integration.builder    import Builder

from usb3_pipe             import GW5USB3SerDes
from usb3_pipe.phy         import USB3PHY
from usb3_core.common      import endpoint_layout
from usb3_core.device      import USB3DeviceCore
from usb3_core.bulk        import USB3BulkIN, USB3BulkOUT, bulk_endpoint_32
from usb3_core.descriptors import USB3Descriptors, DEVICE_CLASS_IAD
from usb3_core.cdc_ecm     import add_cdc_ecm_strings, USB3BulkTransferTX, CDCNetworkNotifications
from usb3_core.cdc_ncm     import (cdc_ncm_interfaces, add_cdc_ncm_requests, NCMTransferRX,
                                   NCMNTBParser, NCMNTBBuilder)

from liteeth.common   import eth_phy_description
from liteeth.mac.core import LiteEthMACCore

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ncm_bridge_estimate import (Platform as GW5AST138Platform, gw5at15_platform, REV2_QUAD_CSR,
                                 merge_liteeth_lane_into_quad, _CRG)

# Configuration ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class NCMBridgeConfig:
    max_burst        : int  = 4      # Bulk IN/OUT max burst: 1 KiB BSRAM slot per packet.
    ntb_out_max_size : int  = 8192   # NTB OUT buffer (NCMNTBParser BSRAM) and dwNtbOutMaxSize.
    ntb_in_max_size  : int  = 8192   # dwNtbInMaxSize advertised (one datagram per NTB anyway).
    builder_depth    : int  = 512    # NCMNTBBuilder frame FIFO (32-bit words): one 1518 B frame.
    with_tx_fifo     : bool = False  # Extra 64-bit frame FIFO NCM -> MAC (parser already buffers).
    with_rx_fifo     : bool = False  # Extra 32-bit frame FIFO MAC -> NCM (builder already buffers).
    mac_dw           : int  = 32     # LiteEthMACCore user width (NCM is 32-bit: no 32<->64 in sys).
    mac_cdc_depth    : int  = 16     # MAC TX/RX AsyncFIFO depth (16: SSRAM, not 3 BSRAM each).
    mac_sys_datapath : bool = True   # LiteEth with_sys_datapath (CRC/padding/preamble at 32-bit in sys: -1.7k logic).
    pipe_rx_depth    : int  = None   # USB3PHY pipe_rx_depth (None: upstream 256 word pairs).
    crc32_cascade    : bool = True   # USB3DeviceCore crc32_cascade (less logic, deeper paths: -0.4k).
    ep0_handler      : bool = False  # USB3DeviceCore with_ep0_handler (NCM requests are constant: not needed).

BASELINE = NCMBridgeConfig(max_burst=8, ntb_out_max_size=16384, ntb_in_max_size=16384,
    builder_depth=1024, with_tx_fifo=True, with_rx_fifo=True, mac_dw=64, mac_cdc_depth=64,
    mac_sys_datapath=False, crc32_cascade=False, ep0_handler=True)
REVA = NCMBridgeConfig()
CONFIGS = {"baseline": BASELINE, "revA": REVA}

# Ablation helpers ---------------------------------------------------------------------------------

class LFSRSource(LiteXModule):
    """Stream source with pseudo-random payload/valid/last (keeps the sink logic from being
    trimmed in ablation builds)."""
    def __init__(self, layout, cd="sys"):
        self.source = source = stream.Endpoint(layout)
        n     = len(Cat(*source.flatten())) + 2
        state = Signal(max(n, 16), reset=1)
        sync  = getattr(self.sync, cd)
        sync += If(source.ready | ~source.valid,
            state.eq(Cat(state[1:], state[0] ^ state[1] ^ state[3] ^ state[len(state) - 1])))
        sigs = [s for s in source.flatten() if s is not source.ready]
        self.comb += Cat(*sigs).eq(state)

class XORSink(LiteXModule):
    """Stream sink folding everything into one registered bit (o)."""
    def __init__(self, layout, cd="sys"):
        self.sink = sink = stream.Endpoint(layout)
        self.o    = Signal()
        self.comb += sink.ready.eq(1)
        sync = getattr(self.sync, cd)
        sigs = [s for s in sink.flatten() if s is not sink.ready]
        sync += self.o.eq(self.o ^ (Cat(*sigs) != 0) ^ Reduce("XOR", Cat(*sigs)))

# NCM function (upstream blocks, sized) ------------------------------------------------------------

class NCMFunction(LiteXModule):
    """usb3_core.cdc_ncm.USB3CDCNCMFunction with the NTB OUT buffer and frame FIFO sizes as
    parameters (the upstream class instantiates its parser/builder with fixed defaults)."""
    def __init__(self, ep0, bulk_in, bulk_out, notif_in, cfg, speed=0xffffffff):
        self.sink   = sink   = stream.Endpoint(endpoint_layout(32))
        self.source = source = stream.Endpoint(endpoint_layout(32))
        self.link   = Signal(reset=1)
        self.rx      = rx      = NCMTransferRX(bulk_out, max_size=cfg.ntb_out_max_size)
        self.parser  = parser  = NCMNTBParser(max_size=cfg.ntb_out_max_size)
        self.builder = builder = NCMNTBBuilder(fifo_depth=cfg.builder_depth)
        self.tx      = tx      = USB3BulkTransferTX(bulk_in)
        # CONNECTION_SPEED_CHANGE bit rates are 32-bit (10 Gb/s does not fit): 0xffffffff.
        self.notify  = CDCNetworkNotifications(ep0, notif_in, self.link, 0, speed)
        self.comb += [
            rx.source.connect(parser.sink),
            parser.source.connect(source),
            sink.connect(builder.sink),
            builder.source.connect(tx.sink),
        ]

# NCM <-> MAC glue ---------------------------------------------------------------------------------

class MACGlue(LiteXModule):
    """Frames between the NCM function (endpoint_layout(32): data, be valid bytes of the last word,
    last) and LiteEthMACCore (eth_phy_description(mac_dw): data, be, error, last), optional 32<->64
    converters (mac_dw=64) and extra frame FIFOs (with_tx_fifo/with_rx_fifo)."""
    def __init__(self, cfg):
        dw = cfg.mac_dw
        self.h2w_sink   = h2w = stream.Endpoint(endpoint_layout(32))    # i: from NCM.
        self.h2w_source = stream.Endpoint(eth_phy_description(dw))      # o: to MAC.
        self.w2h_sink   = w2h_in = stream.Endpoint(eth_phy_description(dw)) # i: from MAC.
        self.w2h_source = stream.Endpoint(endpoint_layout(32))          # o: to NCM.
        full = 2**(dw//8) - 1

        # Host -> wire.
        mac_in = stream.Endpoint(eth_phy_description(dw))
        if dw != 32:
            self.to_mac = to_mac = stream.Converter(32, dw, report_valid_token_count=True)
            self.comb += [
                to_mac.sink.valid.eq(h2w.valid), to_mac.sink.data.eq(h2w.data),
                to_mac.sink.last.eq(h2w.last), h2w.ready.eq(to_mac.sink.ready),
                mac_in.valid.eq(to_mac.source.valid), mac_in.data.eq(to_mac.source.data),
                mac_in.last.eq(to_mac.source.last), to_mac.source.ready.eq(mac_in.ready),
                # (Estimate only: last word byte enables of the 64-bit word not reconstructed.)
                mac_in.be.eq(full),
            ]
        else:
            self.comb += [
                mac_in.valid.eq(h2w.valid), mac_in.data.eq(h2w.data), mac_in.last.eq(h2w.last),
                mac_in.be.eq(Mux(h2w.last, h2w.be, full)), h2w.ready.eq(mac_in.ready),
            ]
        if cfg.with_tx_fifo:
            self.tx_fifo = tx_fifo = stream.SyncFIFO(eth_phy_description(dw), 512, buffered=True)
            self.comb += [mac_in.connect(tx_fifo.sink), tx_fifo.source.connect(self.h2w_source)]
        else:
            self.comb += mac_in.connect(self.h2w_source)

        # Wire -> host (MAC RX error frames are dropped by the MAC with preamble/CRC checks).
        w2h = stream.Endpoint(endpoint_layout(32))
        if dw != 32:
            self.from_mac = from_mac = stream.Converter(dw, 32)
            self.comb += [
                from_mac.sink.valid.eq(w2h_in.valid), from_mac.sink.data.eq(w2h_in.data),
                from_mac.sink.last.eq(w2h_in.last), w2h_in.ready.eq(from_mac.sink.ready),
                w2h.valid.eq(from_mac.source.valid), w2h.data.eq(from_mac.source.data),
                w2h.be.eq(0b1111), w2h.last.eq(from_mac.source.last),
                from_mac.source.ready.eq(w2h.ready),
            ]
        else:
            self.comb += [
                w2h.valid.eq(w2h_in.valid), w2h.data.eq(w2h_in.data),
                w2h.be.eq(Mux(w2h_in.last, w2h_in.be, 0b1111)),
                w2h.last.eq(w2h_in.last), w2h_in.ready.eq(w2h.ready),
            ]
        if cfg.with_rx_fifo:
            self.rx_fifo = rx_fifo = stream.SyncFIFO(endpoint_layout(32), 1024, buffered=True)
            self.comb += [w2h.connect(rx_fifo.sink), rx_fifo.source.connect(self.w2h_source)]
        else:
            self.comb += w2h.connect(self.w2h_source)

# Bridge -------------------------------------------------------------------------------------------

def gw5at15_liteeth():
    """LiteEth GW5_10G_BASER refuses non GW5AST-138B devices and has CSRs for Q1 lanes 0/1 only
    (gw5_serdes.py:11-15, gw5_config.py): bypassed here, its CSR is dropped anyway (one CSR per quad,
    fpga/gowin_serdes/rev2_quad.csr)."""
    import liteeth.phy.serial.baser.pma.gw5 as pma
    pma.gw5_check_lane = lambda platform, lane, name: None
    pma._serdes_csr.setdefault(2, "")

class NCMBridge(LiteXModule):
    def __init__(self, platform, cfg=REVA, part="full", sys_clk_freq=62.5e6, eth_lane=2,
        csr_config=None):
        usb3_clk_freq = 125e6
        # part: "full" or "+"-joined blocks among usbphy, core, ncm, ethphy, mac (each needs the
        # previous one of its chain; on the GW5AT-15 the Ethernet parts need usbphy: quad owner).
        blocks    = {"usbphy", "core", "ncm", "ethphy", "mac"} if part == "full" else set(part.split("+"))
        with_usb  = "usbphy" in blocks
        with_core = "core"   in blocks
        with_ncm  = "ncm"    in blocks
        with_eth  = "ethphy" in blocks
        with_mac  = "mac"    in blocks
        # Plain LiteXModule top (no SoC/CSR bus: rev A has no bus master; LiteEth's status/error
        # CSR counters are then unread and trimmed). Management/telemetry: RP2040 side.
        self.platform = platform
        self.crg = _CRG(platform, sys_clk_freq)
        keep = [] # Ablation XOR outputs.

        # USB3 -------------------------------------------------------------------------------------
        if with_usb:
            serdes = GW5USB3SerDes(platform,
                sys_clk       = self.crg.cd_sys.clk,
                sys_clk_freq  = usb3_clk_freq,
                lane          = 0,
                refclk        = "125M",
                upar_clk      = self.crg.cd_sys.clk,
                xcvr_cd       = "gtr12",
                xcvr_clk_freq = sys_clk_freq,
                tx_cdc        = False,
                csr_config    = csr_config)
            self.usb3_serdes_raw = serdes
            self.cd_gtr12 = ClockDomain()
            self.comb += self.cd_gtr12.clk.eq(self.crg.cd_sys.clk)
            self.usb3_serdes = serdes = ClockDomainsRenamer({"sys": "tx"})(serdes)
            self.usb3_phy = phy = USB3PHY(serdes,
                sys_clk_freq  = sys_clk_freq,
                role          = "device",
                link_words    = 2,
                pipe_cd       = "tx",
                pipe_clk_freq = usb3_clk_freq,
                pipe_rx_depth = cfg.pipe_rx_depth,
                with_u1u2     = False)
            if not with_core:
                self.phy_src = LFSRSource(phy.sink.description)
                self.phy_snk = XORSink(phy.source.description)
                self.comb += [self.phy_src.source.connect(phy.sink), phy.source.connect(self.phy_snk.sink)]
                keep.append(self.phy_snk.o)

        if with_core:
            descriptors = USB3Descriptors(device_class=DEVICE_CLASS_IAD, product="OpenSFP-USB")
            mac_string  = add_cdc_ecm_strings(descriptors, 0x02eccc000001)
            descriptors.interfaces = cdc_ncm_interfaces(0, notif_ept=3, in_ept=1, out_ept=2,
                mac_string=mac_string, max_burst=cfg.max_burst)
            add_cdc_ncm_requests(descriptors, ntb_in_max_size=cfg.ntb_in_max_size,
                ntb_out_max_size=cfg.ntb_out_max_size)
            self.usb3_core = core = USB3DeviceCore(phy, sys_clk_freq, descriptors, endpoints=[
                USB3BulkIN(ept=1,  max_burst=cfg.max_burst, data_width=64),
                USB3BulkOUT(ept=2, max_burst=cfg.max_burst, data_width=64, with_zlp=True),
                USB3BulkIN(ept=3,  max_burst=2),
            ], with_ep0_handler=cfg.ep0_handler, crc32_cascade=cfg.crc32_cascade)
            eps = core.endpoints
            bulk_in  = bulk_endpoint_32(self, eps[0])
            bulk_out = bulk_endpoint_32(self, eps[1])
            if with_ncm:
                self.ncm = ncm = NCMFunction(core.ep0, bulk_in, bulk_out, eps[2], cfg)
                usb_sink, usb_source = ncm.sink, ncm.source
            else:
                usb_sink, usb_source = bulk_in.sink, bulk_out.source
                self.notif_src = LFSRSource(eps[2].sink.description)
                self.comb += self.notif_src.source.connect(eps[2].sink)
                self.comb += core.ep0.req_ready.eq(1) if hasattr(core.ep0, "req_ready") else []
            if not with_mac:
                self.usb_src = LFSRSource(usb_sink.description)
                self.usb_snk = XORSink(usb_source.description)
                self.comb += [self.usb_src.source.connect(usb_sink), usb_source.connect(self.usb_snk.sink)]
                keep.append(self.usb_snk.o)

        # 10GBASE-R --------------------------------------------------------------------------------
        if with_eth:
            from liteeth.phy import GW5_10G_BASER
            tcl_start = len(platform.toolchain.additional_tcl_commands)
            self.ethphy = ethphy = GW5_10G_BASER(platform, lane=eth_lane, with_csr=False)
            if with_usb:
                merge_liteeth_lane_into_quad(platform, self.usb3_serdes_raw.gtr12, ethphy.pma,
                    eth_lane, tcl_start)
            platform.add_period_constraint(ethphy.cd_eth_tx.clk, 1e9/ethphy.tx_clk_freq)
            platform.add_period_constraint(ethphy.cd_eth_rx.clk, 1e9/ethphy.rx_clk_freq)
            clks = [self.crg.cd_sys.clk, ethphy.cd_eth_tx.clk, ethphy.cd_eth_rx.clk]
            if with_usb:
                clks += [self.usb3_serdes_raw.gtr12.cd_tx.clk, self.usb3_serdes_raw.gtr12.cd_rx.clk]
            platform.add_false_path_constraints(*clks)
            if with_mac:
                self.ethmac = mac = LiteEthMACCore(ethphy, dw=cfg.mac_dw,
                    sys_clk_freq      = sys_clk_freq,
                    with_sys_datapath = cfg.mac_sys_datapath,
                    tx_cdc_depth      = cfg.mac_cdc_depth,
                    rx_cdc_depth      = cfg.mac_cdc_depth)
                eth_sink, eth_source, eth_cd = mac.sink, mac.source, "sys"
            else:
                eth_sink, eth_source = ethphy.sink, ethphy.source
                eth_cd = None
            if not with_ncm:
                if eth_cd is None:
                    self.eth_src = LFSRSource(eth_sink.description, cd="eth_tx")
                    self.eth_snk = XORSink(eth_source.description, cd="eth_rx")
                else:
                    self.eth_src = LFSRSource(eth_sink.description)
                    self.eth_snk = XORSink(eth_source.description)
                self.comb += [self.eth_src.source.connect(eth_sink), eth_source.connect(self.eth_snk.sink)]
                keep.append(self.eth_snk.o)

        # USB <-> Ethernet glue (frames: NCM 32-bit be/last <-> MAC be/last) ------------------------
        if with_eth and not with_mac and with_core:
            raise ValueError("core+ethphy without mac: not a meaningful part.")
        if with_mac and not with_ncm and with_usb and with_core:
            raise ValueError("mac with core but without ncm: not a meaningful part.")
        if with_ncm and with_mac:
            self.comb += ncm.link.eq(ethphy.link_up)
            self.glue = glue = MACGlue(cfg)
            self.comb += [
                ncm.source.connect(glue.h2w_sink),
                glue.h2w_source.connect(mac.sink),
                mac.source.connect(glue.w2h_sink),
                glue.w2h_source.connect(ncm.sink),
            ]

        # Ablation keep outputs (LED pins of the rev A placeholder platform).
        if keep:
            leds = [platform.request("user_led", i) for i in range(2)]
            o = Signal()
            self.sync += o.eq(Reduce("XOR", Cat(*keep)))
            self.comb += leds[0].eq(o)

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
    parser.add_argument("--part",       default="full",
        help="full, or blocks joined by + among usbphy, core, ncm, ethphy, mac (ablations).")
    parser.add_argument("--device",     default="gw5at15", choices=["gw5at15", "gw5ast138"])
    parser.add_argument("--set",        default=[], action="append", metavar="KNOB=VALUE",
        help="Override a NCMBridgeConfig knob (ex: --set max_burst=8).")
    parser.add_argument("--gowin-opt",  default=["opt_goal=area"], action="append", metavar="OPT=VALUE",
        help="Gowin set_option (default: opt_goal=area; ex: map_option=2).")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--build",      action="store_true", help="Gowin synthesis + P&R + bitstream.")
    parser.add_argument("--syn-only",   action="store_true", help="Gowin synthesis only.")
    args = parser.parse_args()

    cfg = CONFIGS[args.config]
    for kv in args.set:
        k, v = kv.split("=")
        cur = getattr(cfg, k)
        cfg = replace(cfg, **{k: (v == "True") if isinstance(cur, bool) else
            (None if v == "None" else int(v))})
    name = f"ncm_{args.config}_{args.part.replace('+', '-')}_{args.device}"
    out  = args.output_dir or os.path.join("build", name)
    if args.device == "gw5at15":
        gw5at15_liteeth()
        platform = gw5at15_platform()
        kwargs   = dict(eth_lane=2, csr_config=open(REV2_QUAD_CSR).read())
    else:
        platform = GW5AST138Platform()
        kwargs   = dict(eth_lane=1)
    for kv in args.gowin_opt:
        k, v = kv.split("=")
        platform.toolchain.options[k] = v
    print("config:", asdict(cfg), "gowin:", args.gowin_opt)
    top = NCMBridge(platform, cfg=cfg, part=args.part, **kwargs)
    gateware_dir = os.path.join(out, "gateware")
    platform.build(top, build_dir=gateware_dir, build_name="ncm_bridge", run=False)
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
