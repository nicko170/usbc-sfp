# Architecture (rev A)

Derived from `docs/superpowers/specs/2026-12-16-rev2-usbc-sfp-design.md`. Numbers marked "estimate" are not measured.

## Block diagram

```
USB-C  SS pair A -(AC caps, ESD)- GTR12 lane 0 --+
       SS pair B -(AC caps, ESD)- GTR12 lane 1 --+  GW5AT-15: usb3_pipe PHY, link runs on the lane that trains
       CC1/CC2  -- Rd 5.1k + RP2040 ADC (orientation, current advert)
       D+/D-    -- ESD -- RP2040 (USB 2.0 full-speed composite device)
GTR12 lane 2 -- 10.3125 Gbps -- SFP+ host connector + cage       GTR12 lane 3: test/loopback pads
GW5AT-15 fabric: usb3_core -> CDC-NCM (NTB16) <-> BSRAM FIFOs <-> LiteEth 10G MAC <-> 10GBASE-R PCS
RP2040: JTAG to FPGA, config-flash update, SFP I2C and GPIO, UART side channel to FPGA, LEDs, power-good
```

Orientation needs no mux: each Type-C pair goes to its own lane, and the gateware uses whichever trains. This avoids mux loss on lanes Gowin rates as chip-to-chip only above 8 Gbps.

## Clocking

One 125 MHz LVDS oscillator on REFCLK0 drives every GTR12 lane: the USB lanes at 5.0 Gbps (QPLL0) and lane 2 at 10.3125 Gbps (lane CPLL, ×82.5 from 125 MHz, as LiteEth's GW5 10GBASE-R does). REFCLK1 (C10/B10) is unused and left unconnected; the 156.25 MHz option was removed in rev A to meet JLC's inner-layer clearance rule under the BGA. A 25 MHz LVCMOS oscillator feeds the fabric PLL.

## Power (estimate)

FPGA 0.6 to 1.0 W, SFP+ SR 1.0 to 1.5 W, RP2040 and misc 0.2 W: about 2.5 to 3.5 W including conversion. Rails: 0.9 V core, 0.9 V transceiver (low-noise), 1.2 V, 1.8 V, 3.3 V. The RP2040 runs from an always-on 3.3 V LDO and sequences AUX, then CORE, then reads power-good, then releases FPGA reconfig (contract C3). SFP power is enabled only after the module power class and the Type-C advertisement allow it.

## Management

The RP2040 exposes a vendor bulk interface (VID/PID `1209:F1A5`, pid.codes request pending) with CRC-framed commands (`firmware/rp2040/src/frame.h`, `mgmt_proto.h`). FPGA registers are reached through UARTBone (3 Mbaud) behind `FPGA_REG_READ/WRITE`. Config flash layout (C5, W25Q128JV 16 MB): the GW5A loads the bitstream at 0x000000 and, if that load fails, falls back to the golden bitstream at the fixed address 0x800000 (Gowin UG720 6.1; `fpga/rev2/docs/MULTIBOOT.md`). So the **update image lives at 0x000000** and the **golden image at 0x800000** (written only with the `GOLDEN` flag / `--golden`); the image header sector at 0xFFF000 describes the update image and is written last by the firmware. An update only erases and writes [0, 0x800000) and drops the header first, so an interrupted update leaves the golden image intact and bootable and the FPGA falls back to it. Firmware `FLASH_MULTIBOOT` defaults to 1; `FLASH_MULTIBOOT=0` is a single image at 0x000000 (every write needs the golden flag) kept as the fallback if the hardware fallback check fails. Recovery stays available either way: the RP2040 can rewrite the flash while the FPGA is unconfigured, and the RP2040 JTAG path (`openFPGALoader -c dirtyJtag`) loads the FPGA without any flash content; BOOTSEL recovers the RP2040 itself (`firmware/rp2040/docs/MGMT_PROTOCOL.md` sections 5 and 7).

## Gate status

| Gate | Status |
|---|---|
| 1 Quad config accepted by Gowin tools, P&R | passed in tools (2026-12-16); hardware lock pending boards |
| 2 Resource fit (at most 13,500 LUT, 35 BSRAM, timing met) | passed: 13,414 logic / 31 BSRAM, timing met (own NCM and 10GBASE-R frame engines); `fpga/rev2/docs/AREA.md` |
| 3 USB Gen 2 | deferred to the scale-up board |
| 4 Power at 900 mA | to be checked in bring-up (step 12 of `docs/BRINGUP.md`) |

## Verification approach

Tests run against external references: C headers compiled by a C compiler, the Linux `cdc_ncm` driver (through USB/IP and `vhci_hcd`), the USB/IP protocol document, KiCad ERC/DRC, live JLC stock data. The simulation harness is described in `sim/README.md`; `docs/BRINGUP.md` is the hardware procedure.
