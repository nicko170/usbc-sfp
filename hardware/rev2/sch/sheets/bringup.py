"""Sheet `bringup`: test points and LEDs (spec sec 9 'design for bring-up') (MIT)."""
from common import Builder
from power import ISOLATED

RAIL_TPS = [n for r in ISOLATED for n in (f"{r}_REG", r)] + ["VBUS", "VBUS_SW", "3V3_SFP", "3V3_SFP_T", "3V3_SFP_R"]
SIGNAL_TPS = ["PWR_PG", "PWR_EN_AUX", "PWR_EN_CORE", "PWR_EN_SFP", "FPGA_UART_TX", "FPGA_UART_RX", "FPGA_IRQ_N",
              "USB_CC1_SENSE", "USB_CC2_SENSE", "USB_LANE_SEL", "SFP_SDA", "SFP_SCL", "SFP_MOD_ABS",
              "SFP_TX_FAULT", "SFP_RX_LOS", "SFP_TX_DISABLE", "SFP_RS0", "SFP_RS1", "FPGA_DONE", "FPGA_READY",
              "FPGA_RECONFIG_N"]
# LED: (anode drive net, label). KT-0603R VF 1.8-2.4 V: (3.3 - 1.8) / 1k = 1.5 mA <= 2 mA
LEDS = [("3V3_AON", "PWR"), ("LED_STATUS", "STATUS"), ("LED_LINK_FPGA", "LINK"), ("LED_ACT_FPGA", "ACT")]


def sheet():
    b = Builder("bringup", 700)
    b.note("Test points (TestPoint_Pad_D1.0mm) on every rail on both sides of its 0R isolation link, PG/enables, "
           "FPGA UART/IRQ, CC sense, SFP sideband and FPGA config status. LEDs <= 2 mA (KT-0603R VF 1.8-2.4 V, 1k).")
    for n in RAIL_TPS + SIGNAL_TPS:
        b.TP(n)
    for _ in range(4):
        b.TP("GND", note="scope ground")
    for drive, label in LEDS:
        a = f"LED_{label}_A"
        b.R("1k", drive, a, note=f"{label} LED current limit")
        b.ic("KT-0603R", {"2": a, "1": "GND"}, prefix="D", note=f"{label} LED")
    # two M2 mounting holes, plated and GND-connected (plan Task 12); no BOM part. Plain 4.4 mm pad on every copper
    # layer, no via ring (re-audit N2: the _Pad_Via ring sat 0.35 mm from the 2.2 mm hole, JLC pad hole-to-hole
    # 0.45 mm); the pad itself joins the GND planes.
    from netlist_model import Part
    for _ in range(2):
        b.add(Part(b.ref("H"), "Mechanical:MountingHole_Pad", "M2",
                   {"Footprint": "MountingHole:MountingHole_2.2mm_M2_Pad", "LCSC": ""}, {"1": "GND"},
                   note="M2 mounting hole, GND"))
    return b.sheet
