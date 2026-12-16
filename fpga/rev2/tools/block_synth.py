#!/usr/bin/env python3
# Per-block Gowin synthesis (syn only) of the NCM bridge building blocks, each block alone with its
# interface signals as top-level ports (as usb3_pipe's bench/usb3_resources.py does for Vivado), to
# split the USB device core / NCM / LiteEth logic finer than the ncm_bridge.py ablations.
# Usage: block_synth.py [--part GW5AT-LV15MG132C1/I0 --device GW5AT-15B] [--blocks ...] [--jobs N]
# MIT License.
import os, sys, argparse, subprocess, html, re
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(ROOT, "third_party", "usb3_pipe"),
    os.path.join(ROOT, "third_party", "usb3_pipe", "bench")]

from migen import *
from litex.gen import *
from litex.gen.fhdl.verilog import convert
from litex.soc.interconnect import stream

from usb3_core.host_model  import PHYStandIn
from usb3_core.link        import USB3LinkLayer
from usb3_core.control     import USB3EndpointControl
from usb3_core.bulk        import (USB3BulkIN, USB3BulkOUT, USB3EndpointUpConverter,
                                   USB3EndpointDownConverter)
from usb3_core.descriptors import USB3Descriptors, DEVICE_CLASS_IAD
from usb3_core.cdc_ecm     import add_cdc_ecm_strings, USB3BulkTransferTX
from usb3_core.cdc_ncm     import (cdc_ncm_interfaces, add_cdc_ncm_requests, NCMTransferRX,
                                   NCMNTBParser, NCMNTBBuilder)
from usb3_pipe.crc         import CRC32

from liteeth.phy.serial.baser.pcs    import PCS
from liteeth.phy.serial.baser.pma.gw5 import GW5BASERTXGearbox, GW5BASERRXGearbox
from liteeth.phy.parallel.xgmii      import LiteEthPHYXGMIITX, LiteEthPHYXGMIIRX, LiteEthPHYXGMIIPads

from ncm_bridge import REVA

def ncm_descriptors(cfg):
    d = USB3Descriptors(device_class=DEVICE_CLASS_IAD, product="OpenSFP-USB")
    m = add_cdc_ecm_strings(d, 0x02eccc000001)
    d.interfaces = cdc_ncm_interfaces(0, notif_ept=3, in_ept=1, out_ept=2, mac_string=m,
        max_burst=cfg.max_burst)
    add_cdc_ncm_requests(d, cfg.ntb_in_max_size, cfg.ntb_out_max_size)
    return d

def wide_phy(n=2):
    phy = PHYStandIn()
    from usb3_pipe.framing import gen2_link_layout
    phy.link_words = n
    phy.source = stream.Endpoint(gen2_link_layout(n))
    phy.sink   = stream.Endpoint(gen2_link_layout(n))
    return phy

def ios_of(obj, depth=0):
    sigs = set()
    for name, v in vars(obj).items():
        if name.startswith("_"):
            continue
        if isinstance(v, Signal):
            sigs.add(v)
        elif isinstance(v, Record):
            sigs.update(v.flatten())
    return sigs

class Top(LiteXModule):
    def __init__(self, block, extra=()):
        self.cd_sys = ClockDomain()
        self.block  = block
        self.ios    = {self.cd_sys.clk, self.cd_sys.rst} | ios_of(block)
        for e in extra:
            self.ios |= ios_of(e)
        for cd in getattr(block, "_extra_cds", []):
            setattr(self, f"cd_{cd}", ClockDomain(cd))
            self.ios |= {getattr(self, f"cd_{cd}").clk, getattr(self, f"cd_{cd}").rst}

def blk_link(cfg, crc32_cascade=False):
    phy = wide_phy()
    return USB3LinkLayer(phy, sys_clk_freq=62.5e6, crc32_cascade=crc32_cascade), [phy]

def blk_ep0(cfg):
    return USB3EndpointControl(ncm_descriptors(cfg), with_handler=True), []

def xgmii_tx():
    pads = LiteEthPHYXGMIIPads()
    m = LiteEthPHYXGMIITX(pads, 64)
    return m, [pads]

def xgmii_rx():
    pads = LiteEthPHYXGMIIPads()
    m = LiteEthPHYXGMIIRX(pads, 64, with_pipelining=True)
    return m, [pads]

BLOCKS = {
    "usb_link64"        : lambda c: blk_link(c),
    "usb_link64_casc"   : lambda c: blk_link(c, True),
    "usb_ep0_ncm"       : blk_ep0,
    "usb_bulk_in64"     : lambda c: (USB3BulkIN(ept=1, max_burst=c.max_burst, data_width=64), []),
    "usb_bulk_out64"    : lambda c: (USB3BulkOUT(ept=2, max_burst=c.max_burst, data_width=64, with_zlp=True), []),
    "usb_bulk_in32_ep3" : lambda c: (USB3BulkIN(ept=3, max_burst=2), []),
    "usb_conv_up"       : lambda c: (USB3EndpointUpConverter(64), []),
    "usb_conv_down"     : lambda c: (USB3EndpointDownConverter(64), []),
    "usb_crc32_64"      : lambda c: (CRC32(64) if "data_width" in CRC32.__init__.__code__.co_varnames else CRC32(), []),
    "ncm_parser"        : lambda c: (NCMNTBParser(max_size=c.ntb_out_max_size), []),
    "ncm_builder"       : lambda c: (NCMNTBBuilder(fifo_depth=c.builder_depth), []),
    "eth_pcs"           : lambda c: (ClockDomainsRenamer({"eth_tx": "sys", "eth_rx": "sys"})(PCS(dw=64, count_125us=int(125e-6*10.3125e9/66), with_pipelining=2)), []),
    "eth_tx_gearbox"    : lambda c: (GW5BASERTXGearbox(), []),
    "eth_rx_gearbox"    : lambda c: (GW5BASERRXGearbox(), []),
    "eth_xgmii_tx"      : lambda c: xgmii_tx(),
    "eth_xgmii_rx"      : lambda c: xgmii_rx(),
}

def synth(name, outdir, part, device):
    d = os.path.join(outdir, name)
    os.makedirs(d, exist_ok=True)
    tcl = f"""set_device -name {device} {part}
add_file {name}.v
set_option -top_module {name}
set_option -output_base_name {name}
set_option -verilog_std sysv2017
run syn
"""
    open(os.path.join(d, "syn.tcl"), "w").write(tcl)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
        PATH="/opt/gowin/current/IDE/bin:" + os.environ["PATH"])
    subprocess.run(["gw_sh", "syn.tcl"], cwd=d, env=env, stdout=open(os.path.join(d, "gw.log"), "w"),
        stderr=subprocess.STDOUT)
    rpt = [os.path.join(dp, f) for dp, _, fs in os.walk(d) for f in fs if f.endswith("_syn.rpt.html")]
    if not rpt:
        err = re.findall(r"ERROR.*", open(os.path.join(d, "gw.log")).read())
        return name, f"FAILED {err[:1]}"
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", open(rpt[0], errors="replace").read())))
    t = t[t.rfind("Resource Utilization Summary"):]
    lg = re.search(r"Logic (\d+)\(([^)]*)\)", t); rg = re.search(r"Register (\d+)", t)
    bs = re.search(r"BSRAM (\d+)", t)
    return name, f"logic {lg.group(1):>6s} ({lg.group(2)}) reg {rg.group(1):>5s} bsram {bs.group(1) if bs else 0}"

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--part",   default="GW5AT-LV15MG132C1/I0")
    p.add_argument("--device", default="GW5AT-15B")
    p.add_argument("--blocks", nargs="+", default=list(BLOCKS))
    p.add_argument("--outdir", default=os.path.join(HERE, "..", "build", "blocks"))
    p.add_argument("--jobs",   default=6, type=int)
    a = p.parse_args()
    for name in a.blocks:
        block, extra = BLOCKS[name](REVA)
        top = Top(block, extra)
        os.makedirs(os.path.join(a.outdir, name), exist_ok=True)
        convert(top, ios=top.ios, name=name).write(os.path.join(a.outdir, name, f"{name}.v"))
    with ThreadPoolExecutor(a.jobs) as ex:
        for name, res in ex.map(lambda n: synth(n, a.outdir, a.part, a.device), a.blocks):
            print(f"{name:20s} {res}", flush=True)

if __name__ == "__main__":
    main()
