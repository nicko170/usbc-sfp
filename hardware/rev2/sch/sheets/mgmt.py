"""Sheet `mgmt`: RP2040 management MCU, boot flash, crystal, Tag-Connect TC2050 (MIT).

Minimum system per the Raspberry Pi "Hardware design with RP2040" guide (minimal design example) and the
RP2040 datasheet. GPIO allocation = firmware track's board_pins.h (ledger ruling 2026-12-16); this sheet is
the source for board_pins_generated.h (C1, scripts/export_pinmap.py).
"""
import re

from common import NC, Builder, FP_TC2050, lib_part

# GPIO -> net (RP2040 side). *_MCU nets reach their C1 net through a series resistor.
GPIO = {
    0: "FPGA_UART_TX", 1: "FPGA_UART_RX", 2: "FPGA_IRQ_N", 3: "FPGA_DONE_MCU",
    4: "SFP_SDA", 5: "SFP_SCL", 6: "SFP_MOD_ABS", 7: "SFP_TX_FAULT",
    8: "FLASH_MISO_MCU", 9: "FLASH_CS_N_MCU", 10: "FLASH_SCK_MCU", 11: "FLASH_MOSI_MCU",
    12: "SFP_RX_LOS", 13: "SFP_TX_DISABLE", 14: "SFP_RS0", 15: "SFP_RS1",
    16: "JTAG_TCK_MCU", 17: "JTAG_TMS", 18: "JTAG_TDI", 19: "JTAG_TDO",
    20: "FPGA_RECONFIG_N_MCU", 21: "FPGA_READY_MCU", 22: "PWR_EN_SFP", 23: "PWR_EN_AUX",
    24: "PWR_EN_CORE", 25: "LED_STATUS", 26: "USB_CC1_SENSE", 27: "USB_CC2_SENSE",
    28: "USB_LANE_SEL", 29: "PWR_PG",
}
ADC_NETS = {"USB_CC1_SENSE", "USB_CC2_SENSE"}

# Tag-Connect TC2050-IDC-NL pad -> net: the standard ARM Cortex 10-pin SWD header (review 2026-12-16;
# a stock TC2050-ARM2010 cable grounds pins 3/5/9): RP2040 only. Pinout in docs/bringup_notes.md.
TC2050 = {"1": "3V3_AON", "2": "SWDIO", "3": "GND", "4": "SWCLK", "5": "GND",
          "6": NC, "7": NC, "8": NC, "9": "GND", "10": "RUN"}
# Tag-Connect TC2030-IDC-NL pad -> net: FPGA JTAG (own pinout, silk-labelled), 33R series on TCK/TMS/TDI
TC2030 = {"1": "3V3_VCCIO", "2": "JTAG_TMS_TC", "3": "GND", "4": "JTAG_TCK_TC", "5": "JTAG_TDO",
          "6": "JTAG_TDI_TC"}
FP_TC2030 = "Connector:Tag-Connect_TC2030-IDC-NL_2x03_P1.27mm_Vertical"


def rp2040_pin_map():
    """RP2040 pin number -> GPIO number, from the datasheet pin table in lib/parts.py."""
    out = {}
    for num, name in lib_part("RP2040")["ds_pins"].items():
        m = re.match(r"GPIO(\d+)", name)
        if m:
            out[num] = int(m.group(1))
    return out


def sheet():
    b = Builder("mgmt", 600)
    b.note("RP2040 minimal design (Raspberry Pi 'Hardware design with RP2040' 2.x): 100 nF per IOVDD/DVDD pin, "
           "1 uF on VREG_VIN and VREG_VOUT, 12 MHz ABM8-272-T3 with 15 pF loads ((10 pF - 3 pF stray) x 2 = 14 pF) "
           "and 1k in series with XOUT, 27R on USB D+/D- (sheet usbc), W25Q128JV on QSPI, BOOTSEL = QSPI_SS via 1k.")
    b.note("All FPGA-facing GPIOs stay Hi-Z until the FPGA rails are up (no back-powering, C1). JTAG: 33R at the "
           "TCK source here and at TDO on fpga_core; firmware keeps JTAG Hi-Z when a probe is on the TC2050.")
    gp = {v: k for k, v in rp2040_pin_map().items()}
    pins = {}
    for num, name in lib_part("RP2040")["ds_pins"].items():
        if name == "IOVDD" or name == "USB_VDD" or name == "ADC_AVDD" or name == "VREG_VIN":
            pins[num] = "3V3_AON"
        elif name in ("DVDD", "VREG_VOUT"):
            pins[num] = "RP_1V1"
        elif name == "GND":
            pins[num] = "GND"
        elif name == "TESTEN":
            pins[num] = "GND"
        elif name in ("XIN", "XOUT"):
            pins[num] = f"RP_{name}"
        elif name in ("SWCLK", "SWDIO", "RUN"):
            pins[num] = name
        elif name in ("USB_DM", "USB_DP"):
            pins[num] = name
        elif name.startswith("QSPI") or name == "~{QSPI_SS}":
            pins[num] = "QSPI_SS" if "SS" in name else name.replace("QSPI_", "QSPI_")
        elif name.startswith("GPIO"):
            pins[num] = GPIO[int(re.match(r"GPIO(\d+)", name).group(1))]
    assert len(pins) == 57, len(pins)
    b.ic("RP2040", pins)

    # ---- decoupling (guide: one 100 nF per IOVDD (x6) and DVDD (x2), 1 uF VREG_VIN / VREG_VOUT) ----------
    names = lib_part("RP2040")["ds_pins"]
    for n in names.values():
        if n in ("IOVDD", "USB_VDD", "ADC_AVDD"):
            b.C("100n", "3V3_AON", note=f"{n} decoupling")
    for _ in [n for n in names.values() if n == "DVDD"]:
        b.C("100n", "RP_1V1", note="DVDD decoupling")
    b.C("1u", "3V3_AON", note="VREG_VIN 1 uF")
    b.C("1u", "RP_1V1", note="VREG_VOUT 1 uF")

    # ---- crystal ABM8-272-T3 (C20625731): CL 10 pF, stray ~3 pF -> 2 x (10 - 3) = 14 pF -> 15 pF ----------
    b.ic("ABM8-272-T3", {"1": "RP_XIN", "3": "RP_XTAL_OUT", "2": "GND", "4": "GND"}, prefix="Y")
    b.R("1k", "RP_XOUT", "RP_XTAL_OUT", note="guide: 1k in series with XOUT (limits drive level)")
    b.C("15p", "RP_XIN", note="load cap")
    b.C("15p", "RP_XTAL_OUT", note="load cap")

    # ---- boot flash on QSPI ---------------------------------------------------------------------------
    b.ic("W25Q128JVSIQ", {"1": "QSPI_SS", "2": "QSPI_SD1", "3": "QSPI_SD2", "4": "GND", "5": "QSPI_SD0",
                          "6": "QSPI_SCLK", "7": "QSPI_SD3", "8": "3V3_AON"}, note="RP2040 boot flash")
    b.C("100n", "3V3_AON", note="boot flash decoupling")
    b.R("1k", "QSPI_SS", "BOOTSEL", note="guide: BOOTSEL pulls QSPI_SS low through 1k")
    b.TP("BOOTSEL", note="BOOTSEL pad: short to the adjacent GND pad at reset")
    b.TP("GND", note="BOOTSEL GND pad")

    # ---- RUN ---------------------------------------------------------------------------------------------
    b.R("10k", "RUN", "3V3_AON", note="RUN pull-up")
    b.TP("RUN")

    # ---- FPGA-facing pulls -------------------------------------------------------------------------------
    b.R("33", "JTAG_TCK_MCU", "JTAG_TCK", note="33R at the TCK source (C1 / plan Task 10)")
    b.R("10k", "FPGA_UART_RX", "3V3", note="UART idle-high (to the FPGA rail: no back-power when it is off)")
    b.R("10k", "FPGA_IRQ_N", "3V3", note="open-drain IRQ pull-up")
    b.R("100k", "USB_LANE_SEL", "GND", note="defined lane (0 = CC1) while the RP2040 is Hi-Z")

    # ---- Tag-Connect TC2050-IDC-NL: FPGA JTAG + RP2040 SWD + RUN + GND + VREF -----------------------------
    b.add(__import__("netlist_model").Part(
        b.ref("J"), "Connector_Generic:Conn_02x05_Odd_Even", "TC2050-IDC-NL",
        {"Footprint": FP_TC2050, "LCSC": ""}, dict(TC2050), note="Tag-Connect, no BOM part"))
    # ---- review 2026-12-16 additions (appended so earlier refs stay stable) --------------------------
    b.R("1k", "FPGA_DONE_MCU", "FPGA_DONE", note="1k series (UG984 Fig 3-1 style) between FPGA DONE and the RP2040")
    b.R("1k", "FPGA_READY_MCU", "FPGA_READY", note="1k series: RP2040 holds READY low to delay configuration")
    b.add(__import__("netlist_model").Part(
        b.ref("J"), "Connector_Generic:Conn_02x03_Odd_Even", "TC2030-IDC-NL",
        {"Footprint": FP_TC2030, "LCSC": ""}, dict(TC2030), note="Tag-Connect FPGA JTAG, no BOM part"))
    for n in ("JTAG_TCK", "JTAG_TMS", "JTAG_TDI"):
        b.R("33", f"{n}_TC", n, note="33R series at the TC2030 JTAG probe pad")
    b.flag("RP_1V1")
    return b.sheet
