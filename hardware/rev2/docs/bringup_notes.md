# Bring-up notes — OpenSFP-USB rev2

## Tag-Connect TC2050-IDC-NL: RP2040 SWD (J601, sheet `mgmt`)

Ruling (schematic review 2026-12-16): the TC2050 is the **standard ARM Cortex 10-pin SWD** header for the
RP2040 only. A stock TC2050-ARM2010 cable grounds pads 3, 5 and 9, so no signal may sit on them (the old
pinout put JTAG_TMS on pad 5).

| Pad | Net | Use |
|---|---|---|
| 1 | 3V3_AON | VTref |
| 2 | SWDIO | RP2040 SWD |
| 3 | GND | |
| 4 | SWCLK | RP2040 SWD |
| 5 | GND | |
| 6 | NC | SWO (not used) |
| 7 | NC | key |
| 8 | NC | TDI (not used) |
| 9 | GND | GNDDetect |
| 10 | RUN | nRESET |

Pads 1–5 are one row and 6–10 the other, 1 opposite 10 (KiCad `Tag-Connect_TC2050-IDC-NL_2x05_P1.27mm_Vertical`).

## Tag-Connect TC2030-IDC-NL: FPGA JTAG (sheet `mgmt`)

Own pinout, printed on the silkscreen next to the footprint. 33 Ω series sits at the pads on TCK/TMS/TDI;
TDO already has 33 Ω at the FPGA. The RP2040 keeps its JTAG GPIOs Hi-Z while an external probe is used.
VREF is the FPGA bank rail (3V3_VCCIO).

| Pad | Net | Use |
|---|---|---|
| 1 | 3V3_VCCIO | VREF |
| 2 | JTAG_TMS_TC | TMS (33 Ω to JTAG_TMS) |
| 3 | GND | |
| 4 | JTAG_TCK_TC | TCK (33 Ω to JTAG_TCK; 4.7 k pull-down, UG984 Fig 4-1) |
| 5 | JTAG_TDO | TDO (after 33 Ω at the FPGA) |
| 6 | JTAG_TDI_TC | TDI (33 Ω to JTAG_TDI) |

## BOOTSEL

Two pads on sheet `mgmt`: BOOTSEL (QSPI_SS through 1 k) and GND. Short them while releasing RUN (or while
plugging in) to enter the RP2040 USB bootloader.
