# Pre-order audit checklist (rev A)

A fresh reviewer, who has not seen the design discussion, audits `release/rev-a/` against this list and writes findings (blocking / major / minor) to `docs/audits/<date>-rev-a.md`. Each item names its independent reference; "the generator agrees with itself" never counts.

| # | Item | Independent reference / how verified | Result |
|---|---|---|---|
| 1 | Every GW5AT-15 net-to-ball assignment in `pinmap.csv` | Reviewer's own script against `vendor/gowin/UG1224E.pdf`, not `gen_gw5at15.py` | |
| 2 | Bank VCCIO voltages vs IO standards; config banks 3.3 V with CFGBVS high | Gowin UG984 and the schematic | |
| 3 | MODE[1:0]=11, PUDC_B, SSPI_CS_N, JTAG TCK pull-down | UG984 | |
| 4 | Every regulator feedback divider gives target rail within 2 % | Recompute from the datasheet Vref | |
| 5 | Decoupling vs Gowin hardware design guide and the GW5ART-15 dev-kit schematic | Vendor documents | |
| 6 | Power sequencing matches C3 and UG984 section 2.3 | Schematic enables + `fpga_ctrl.c` | |
| 7 | USB-C pinout both rows; lane0 = CC1 orientation, lane1 = CC2; SuperSpeed TX AC-coupling caps on the device side within the USB 3.2 limits, 75-265 nF (C_AC_COUPLING, USB 3.2 Rev 1.0 chapter 6 transmitter electrical parameters; the board uses 100 nF, C301-C304, which is valid - an earlier draft of this item wrongly asked for 220 nF) | Molex 105450 drawing, Type-C spec, USB 3.2 spec | |
| 8 | SFP+ 20-pin assignment; TD AC coupling on host side; VccT/VccR filters; pull-ups on MOD_ABS, TX_FAULT, RX_LOS, SDA, SCL | SFF-8431 host connector table | |
| 9 | REFCLK0/1 frequencies, LVDS termination, oscillator enable polarity (lib README flagged it unverified) | Oscillator datasheets | |
| 10 | CPL rotations and polarity (diodes, LEDs, ICs, BGA pin 1) | JLC preview after mock upload without ordering, else rendered overlay | |
| 11 | Trace widths for 90 ohm USB, 100 ohm SFP/REFCLK on the chosen stackup | JLC impedance calculator | |
| 12 | DRC with JLC 6-layer rules: 0 violations, 0 unconnected; ERC: 0. Via hole to copper 0.2 mm on every layer with no BGA exception: after a refill with an independent 0.2 mm inner-layer rule every plane is still one island and every plane-fed FPGA ball stands in it | `make -C hardware/rev2 check`; `tests/test_plane_refill.py`; pictures `hardware/rev2/review/u1_In1.Cu.png` ... `u1_In4.Cu.png` | |
| 13 | Live stock >= qty x 1.2 for every line, no consigned parts | `tools/jlc_stock.py` re-run on the day of order | |
| 14 | Gowin build of the shipped `.fs` meets timing; at most 13,500 LUT and 35 BSRAM | Gowin reports in `fpga/rev2/build/` | |
| 15 | Every RP2040 GPIO in `board_pins_generated.h` matches the schematic | Netlist | |
| 16 | Licences present (`LICENSE`, CERN-OHL-S text in `hardware/`, `THIRD_PARTY.md`); no Gowin licence or vendor PDF in git | `git ls-files` | |
| 17 | Owner-gated items still open: pid.codes PIDs, JLC order | `docs/OWNER_ACTIONS.md` | |

Procedure: run `make all && python3 tools/make_order_pack.py`, then hand `release/rev-a/` and this file to the reviewer with no other conclusions. Fix every blocking and major finding in the owning track, rebuild, and repeat until there are none.
