#
# OpenSFP-USB rev2: Gowin GW5AT-LV15MG132 platform from the C1 pin map.
# MIT License.
#
# Source of truth: hardware/rev2/generated/pinmap.csv (exported from the KiCad schematic by Plan 02,
# columns net,refdes,pin,ball_or_gpio,bank,iostandard); until it exists, pinmap_placeholder.csv
# (same columns, every FPGA user net of the C1 table). Resources are the lower-cased C1 nets:
# fpga_uart (tx: FPGA -> RP2040, rx: RP2040 -> FPGA), fpga_irq_n, led_link_fpga, led_act_fpga,
# clk_fabric (25 MHz, GCLKT/PLL input ball). GTR12 lanes/refclks are dedicated pads (quad CSR).

import csv
import os
from collections import namedtuple

from litex.build.generic_platform import Pins, IOStandard, Subsignal, Misc
from litex.build.gowin.platform   import GowinPlatform

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PINMAP_PCB         = os.path.join(ROOT, "hardware", "rev2", "generated", "pinmap.csv")
PINMAP_PLACEHOLDER = os.path.join(HERE, "pinmap_placeholder.csv")
PINOUT             = os.path.join(ROOT, "hardware", "rev2", "lib", "gw5at15_mg132_pinout.csv")

FPGA_NETS = ["FPGA_UART_TX", "FPGA_UART_RX", "FPGA_IRQ_N", "LED_LINK_FPGA", "LED_ACT_FPGA",
             "CLK_FABRIC"]
CLK_FABRIC_FREQ = 25e6

PinRow = namedtuple("PinRow", "net refdes pin ball bank iostandard")

def default_pinmap():
    return PINMAP_PCB if os.path.exists(PINMAP_PCB) else PINMAP_PLACEHOLDER

def load_pinmap(path=None):
    """FPGA user nets of the C1 table -> PinRow (other nets of a full board pin map ignored)."""
    rows = {}
    for r in csv.DictReader(open(path or default_pinmap())):
        if r["net"] in FPGA_NETS:
            rows[r["net"]] = PinRow(r["net"], r["refdes"], r["pin"], r["ball_or_gpio"], r["bank"],
                r["iostandard"])
    return rows

def io_from_pinmap(rows):
    def pin(net):
        return Pins(rows[net].ball), IOStandard(rows[net].iostandard)
    return [
        ("clk_fabric",    0, *pin("CLK_FABRIC")),
        ("fpga_uart",     0,
            Subsignal("tx", Pins(rows["FPGA_UART_TX"].ball)),
            Subsignal("rx", Pins(rows["FPGA_UART_RX"].ball)),
            IOStandard(rows["FPGA_UART_TX"].iostandard)),
        ("fpga_irq_n",    0, *pin("FPGA_IRQ_N"), Misc("OPEN_DRAIN=ON")),
        ("led_link_fpga", 0, *pin("LED_LINK_FPGA")),
        ("led_act_fpga",  0, *pin("LED_ACT_FPGA")),
    ]

class Platform(GowinPlatform):
    default_clk_name   = "clk_fabric"
    default_clk_period = 1e9/CLK_FABRIC_FREQ

    def __init__(self, pinmap=None, toolchain="gowin"):
        self.pinmap = load_pinmap(pinmap)
        GowinPlatform.__init__(self,
            device     = "GW5AT-LV15MG132C1/I0",
            io         = io_from_pinmap(self.pinmap),
            toolchain  = toolchain,
            devicename = "GW5AT-15B")
        self.toolchain.options["bit_security"] = 0
        self.toolchain.options["bit_encrypt"]  = 0
        self.toolchain.options["bit_compress"] = 0
