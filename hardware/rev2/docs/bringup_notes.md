# Bring-up notes — OpenSFP-USB rev2

## Tag-Connect TC2050-IDC-NL (J on sheet `mgmt`)

One 10-pad footprint carries both the FPGA JTAG and the RP2040 SWD. The RP2040 keeps its JTAG GPIOs
Hi-Z whenever an external probe is used (C1); TCK and TDO have 33 Ω at their sources so the two masters
cannot fight. VREF is the always-on 3.3 V rail.

| Pad | Net | Use |
|---|---|---|
| 1 | 3V3_AON | VREF (probe sense only) |
| 2 | SWDIO | RP2040 SWD |
| 3 | GND | |
| 4 | SWCLK | RP2040 SWD |
| 5 | JTAG_TMS | FPGA JTAG |
| 6 | JTAG_TDO | FPGA JTAG (after 33 Ω) |
| 7 | JTAG_TCK | FPGA JTAG (4.7 k pull-down, UG984 Fig 4-1) |
| 8 | JTAG_TDI | FPGA JTAG |
| 9 | NC | spare |
| 10 | RUN | RP2040 reset (10 k pull-up) |

Pads 1–5 are one row and 6–10 the other, 1 opposite 10 (KiCad `Tag-Connect_TC2050-IDC-NL_2x05_P1.27mm_Vertical`).
A standard ARM-10 SWD TC2050 cable reaches pads 2/4 (SWDIO/SWCLK), 3 (GND) and 10 (reset) in the usual places.

## BOOTSEL

Two pads on sheet `mgmt`: BOOTSEL (QSPI_SS through 1 k) and GND. Short them while releasing RUN (or while
plugging in) to enter the RP2040 USB bootloader.
