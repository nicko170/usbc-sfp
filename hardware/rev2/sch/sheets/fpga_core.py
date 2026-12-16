"""Sheet `fpga_core`: GW5AT-15 config straps, JTAG, shared MSPI config flash, bank-1 user IO (MIT).

References: Gowin UG984 sec 3 (RECONFIG_N/READY/DONE Fig 3-1, MODE 4.7k pull-up, SSPI_CS_N pull-up,
JTAG Fig 4-1 TCK 4.7k pull-down), UG720 Table 3-1 (MSPI = MODE[1:0] 11; CLKHOLD_N held high) and
sec 3.2 (MI2/MI3 4.7k pull-ups), UG1224 pin list (MG132 bonds no MODE2, PUDC_B or CFGBVS).
"""
from common import NC, Builder, fpga_part, fpga_rows

# Bank-1 user IO (UG1224 MG132; all bank 1, VCCIO1 = 3V3). IOB31A-IOB45B are real IO on GW5AT
# (NC only on the GW5ART dev kit, which uses them for PSRAM).
BANK1_IO = {
    "J12": "FPGA_UART_TX",     # IOB31A  RP2040 UART0 TX -> FPGA UARTBone RX
    "J13": "FPGA_UART_RX",     # IOB41A  FPGA UARTBone TX -> RP2040 UART0 RX
    "J14": "FPGA_IRQ_N",       # IOB41B  open drain, pull-up on mgmt sheet
    "D13": "USB_LANE_SEL",     # IOB36A  RP2040 -> FPGA (CONTRACT-ADD 2026-12-16)
    "H14": "LED_LINK_FPGA",    # IOB45A
    "C13": "LED_ACT_FPGA",     # IOB36B
    "N9": "CLK_FABRIC",        # IOB24A/GCLKT_2/BPLL_T_IN0: dedicated PLL input (UG984 sec 5), not Q0REF/SSPI
}

CONFIG = {
    "G2": "JTAG_TCK", "G3": "JTAG_TMS", "J3": "JTAG_TDI", "J2": "JTAG_TDO_FPGA",
    "L13": "FLASH_CS_N", "L14": "FLASH_SCK", "M13": "FLASH_MOSI", "K14": "FLASH_MISO",
    "K13": "FLASH_WP_N", "M14": "FLASH_HOLD_N",            # MI2 / MI3 (x4-capable, pulled up)
    "L3": "FPGA_DONE", "M3": "FPGA_RECONFIG_N", "M12": "FPGA_READY",
    "N1": "FPGA_MODE1", "N2": "FPGA_MODE0",
}

BANK34 = {"K3": "FPGA_CLKHOLD_N", "P1": "FPGA_SSPI_CS_N"}

# nets on the RP2040 side of the 33R flash series resistors (C1: shared bus, 33R on RP2040 side)
FLASH_SHARED = ["FLASH_CS_N", "FLASH_SCK", "FLASH_MOSI", "FLASH_MISO"]


def _unit_pins(unit, named):
    return {r["ball"]: named.get(r["ball"], NC) for r in fpga_rows() if r["symbol_unit"] == unit}


def sheet():
    b = Builder("fpga_core", 200)
    b.note("GW5AT-15 MG132: MODE2, PUDC_B and CFGBVS are not bonded (UG1224 MG132 pin list), so UG984 3.2/3.3 "
           "need no strap; config banks are 3V3 (CFGBVS would be 1).")
    b.note("MSPI boot: MODE[1:0] = 11 (UG720 Table 3-1) via 4.7k pull-ups (UG984 3.5.1). After MSPI the device "
           "enters SSPI: SSPI_CS_N (P1) and CLKHOLD_N (K3) pulled up (UG984 3.5.1, UG720 Table 3-1).")
    b.note("Bank-1 IOB31A-IOB45B are ordinary IO on GW5AT (NC only on the GW5ART dev kit).")
    b.note("Config flash shared with the RP2040 through 33R on the RP2040 side (C1). The RP2040 drives it only "
           "with the FPGA held in RECONFIG_N/READY low, and only when 3V3 is up (flash VCC is the FPGA 3V3 rail).")

    b.add(fpga_part("BANK1", _unit_pins("BANK1", BANK1_IO)))
    b.add(fpga_part("CONFIG_JTAG_BANK2", _unit_pins("CONFIG_JTAG_BANK2", CONFIG)))
    b.add(fpga_part("BANK3_4", _unit_pins("BANK3_4", BANK34)))
    b.add(fpga_part("MIPI", _unit_pins("MIPI", {})))

    # ---- straps / pull-ups (UG984 Fig 3-1, 3.5, Fig 4-1) -------------------------------------------
    for n in ("FPGA_MODE1", "FPGA_MODE0"):
        b.R("4.7k", n, "3V3", note="MODE pull-up 4.7k (UG984 3.5.1) -> MSPI")
    b.R("4.7k", "FPGA_SSPI_CS_N", "3V3", note="UG984 3.5.1: SSPI_CSN pull-up when SSPI unused")
    b.R("4.7k", "FPGA_CLKHOLD_N", "3V3", note="UG720 Table 3-1: CLKHOLD_N held high")
    for n in ("FPGA_DONE", "FPGA_READY", "FPGA_RECONFIG_N"):
        b.R("4.7k", n, "3V3", note="UG984 Fig 3-1 4.7k pull-up to 3.3 V")
    b.R("1k", "FPGA_RECONFIG_N_MCU", "FPGA_RECONFIG_N", note="UG984 Fig 3-1 1k series on RECONFIG_N")
    b.R("4.7k", "JTAG_TCK", "GND", note="UG984 Fig 4-1 TCK 4.7k pull-down")
    b.R("33", "JTAG_TDO_FPGA", "JTAG_TDO", note="33R at the TDO source (FPGA): RP2040 vs external probe")

    # ---- config flash W25Q128JVSIQ (C97521) ---------------------------------------------------------
    b.ic("W25Q128JVSIQ", {"1": "FLASH_CS_N", "2": "FLASH_MISO", "3": "FLASH_WP_N", "4": "GND",
                          "5": "FLASH_MOSI", "6": "FLASH_SCK", "7": "FLASH_HOLD_N", "8": "3V3"},
         note="FPGA MSPI config flash (C5 layout)")
    b.C("100n", "3V3", note="flash VCC decoupling")
    b.R("10k", "FLASH_CS_N", "3V3", note="CS pull-up: bus idle while both masters are Hi-Z")
    b.R("4.7k", "FLASH_WP_N", "3V3", note="UG720 3.2 MI2 4.7k pull-up (WP# high)")
    b.R("4.7k", "FLASH_HOLD_N", "3V3", note="UG720 3.2 MI3 4.7k pull-up (HOLD# high)")
    for n in FLASH_SHARED:
        b.R("100", f"{n}_MCU", n, note="100R series on the RP2040 branch of the shared flash bus (review "
                                         "2026-12-16: contention limit; 20 MHz timing in docs/power.md)")
    return b.sheet
