#
# OpenSFP-USB rev2: Gowin GW5AT-LV15MG132 platform from the C1 pin map.
# MIT License.
#
# Source of truth: hardware/rev2/generated/pinmap.csv (exported from the KiCad schematic by Plan 02,
# columns net,refdes,pin,ball_or_gpio,bank,iostandard). Resources are the lower-cased C1 nets:
# fpga_uart (tx: FPGA -> RP2040 = net FPGA_UART_RX, rx: RP2040 -> FPGA = net FPGA_UART_TX), fpga_irq_n, led_link_fpga, led_act_fpga,
# clk_fabric (25 MHz, GCLKT/PLL input ball). GTR12 lanes/refclks are dedicated pads (quad CSR).

import csv
import os
from collections import namedtuple

from litex.build.generic_platform import Pins, IOStandard, Subsignal, Misc
from litex.build.gowin.platform   import GowinPlatform

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PINMAP_PCB = os.path.join(ROOT, "hardware", "rev2", "generated", "pinmap.csv")
PINOUT     = os.path.join(ROOT, "hardware", "rev2", "lib", "gw5at15_mg132_pinout.csv")

# Refdes of the FPGA in the KiCad schematic (same constant as hardware/rev2/scripts/export_pinmap.py);
# pinmap.csv also holds the RP2040 (U601) end of shared nets, which must never be used as a ball.
FPGA_REFDES = "U1"
FPGA_NETS = ["FPGA_UART_TX", "FPGA_UART_RX", "FPGA_IRQ_N", "LED_LINK_FPGA", "LED_ACT_FPGA",
             "CLK_FABRIC", "USB_LANE_SEL"]
CLK_FABRIC_FREQ = 25e6

PinRow = namedtuple("PinRow", "net refdes pin ball bank iostandard")

def default_pinmap():
    return PINMAP_PCB   # no fallback: a stale hand-written pin list must never reach a bitstream

def load_pinmap(path=None):
    """FPGA (U1) user nets of the C1 table -> PinRow (RP2040 rows and other nets ignored)."""
    rows = {}
    for r in csv.DictReader(open(path or default_pinmap())):
        if r["refdes"] == FPGA_REFDES and r["net"] in FPGA_NETS:
            rows[r["net"]] = PinRow(r["net"], r["refdes"], r["pin"], r["ball_or_gpio"], r["bank"],
                r["iostandard"])
    return rows

def io_from_pinmap(rows):
    def pin(net):
        return Pins(rows[net].ball), IOStandard(rows[net].iostandard)
    return [
        ("clk_fabric",    0, *pin("CLK_FABRIC")),
        # C1 names the UART nets from the RP2040 side (FPGA_UART_TX = RP2040 UART0 TX = FPGA input).
        ("fpga_uart",     0,
            Subsignal("tx", Pins(rows["FPGA_UART_RX"].ball)),
            Subsignal("rx", Pins(rows["FPGA_UART_TX"].ball)),
            IOStandard(rows["FPGA_UART_RX"].iostandard)),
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
