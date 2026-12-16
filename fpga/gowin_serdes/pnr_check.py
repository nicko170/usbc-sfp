#!/usr/bin/env python3
# Toolchain check: P&R a GTR12_QUADB (lane 0, CPLL, 80-bit raw) on GW5AT-LV15MG132C1/I0 with the rev2 quad CSR
# loaded through set_csr, through bitstream. Proves the licensed Gowin flow accepts the CSR; NOT a functional test.
# Usage: PATH=/opt/gowin/current/IDE/bin:$PATH QT_QPA_PLATFORM=offscreen .venv/bin/python fpga/gowin_serdes/pnr_check.py fpga/gowin_serdes/rev2_quad.csr fpga/build/gowin_serdes_pnr
import sys
from migen import *
from litex.gen import LiteXModule
from litex.build.generic_platform import Pins, IOStandard
from litex_boards.platforms import sipeed_slogic16u3
from liteiclink.serdes.gtr12_gw5 import GTR12

csr = open(sys.argv[1]).read()
platform = sipeed_slogic16u3.Platform()
platform.add_extension([("sysclk", 0, Pins("N9"), IOStandard("LVCMOS33"))])

class Top(LiteXModule):
    def __init__(self):
        self.cd_sys = ClockDomain()
        sysclk = platform.request("sysclk")
        self.comb += self.cd_sys.clk.eq(sysclk)
        self.serdes = GTR12(platform, linerate=10e9, csr_config=csr, data_width=80, position="Q0", lane=0, pll="CPLL", csr_name="quad.csr")
        led = platform.request("user_led")
        cnt = Signal(24)
        self.sync.tx += cnt.eq(cnt + 1)
        # keep something observable: LED = tx clock divided & PLL lock
        self.comb += led.eq(cnt[23] & self.serdes.pll_lock)
        self.comb += self.serdes.tx_raw_enable.eq(1)
        self.comb += self.serdes.tx_raw.eq(Replicate(cnt[0], 80))
        platform.add_period_constraint(sysclk, 1e9/50e6)
        platform.add_period_constraint(self.serdes.cd_tx.clk, 1e9/125e6)
        platform.add_period_constraint(self.serdes.cd_rx.clk, 1e9/125e6)

platform.build(Top(), build_dir=sys.argv[2], build_name="gtr12_pnr", run=True)
