# Bring-up bitstreams (rev A)

Small images for the first board power-ups, before the product image (`make product`). All use the
rev A platform (C1 pin map: 25 MHz CLK_FABRIC → PLL → sys 125 MHz, UART pins, LEDs), UARTBone at
3 Mbaud on `FPGA_UART_*` (C2: the RP2040 bridges it to its second CDC-ACM port) and the C4 ctrl
block. `ctrl_id` tells the images apart:

| Image | `ctrl_id` | Make target | Output | Source |
|---|---|---|---|---|
| Heartbeat + CSR-ID (first JTAG load) | `0x0F5FB001` | `make -C fpga/rev2 bringup-heartbeat` | `fpga/rev2/build/bringup/heartbeat.fs` | `bringup.py --image heartbeat` |
| PRBS31, GTR12 lanes 2 and 3 | `0x0F5FB002` | `make -C fpga/rev2 bringup-prbs` | `fpga/rev2/build/bringup/prbs.fs` | `bringup.py --image prbs` |
| USB 3.2 Gen 1 Bulk loopback | `0x0F5FB003` | `make -C fpga/rev2 bringup-usbloop` | `fpga/rev2/build/bringup/usbloop.fs` | `bringup.py --image usbloop` |
| Product (NCM bridge, 10G) | `0x0F5F0002` | `make -C fpga/rev2 product` | `fpga/rev2/build/product/opensfp_rev2.fs` | `opensfp_rev2.py` |

`make -C fpga/rev2 bringup` builds the three. Builds (Gowin 1.9.12.04, p3r2): heartbeat 686 logic,
sys 214.5 MHz; prbs 5,019 logic, eth2/eth3 TX 209/227 MHz, RX 182/183 MHz, sys 160 MHz; usbloop
7,956 logic / 14 BSRAM, sys 125.3 MHz (+0.018 ns: the USB core's own limit, docs/TIMING.md). Each target runs the Gowin build and
`tools/gowin_budget.py` (device capacity, timing met), and writes the image's CSR map next to it
(`build/bringup/<image>/csr.csv`: the addresses differ from the product map).

Load into SRAM over JTAG (RP2040 dirtyJtag, BRINGUP step 4 onwards):

    openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5 fpga/rev2/build/bringup/heartbeat.fs

Register access (any image): `litex_server --uart --uart-port <RP2040 bridge ACM port>
--uart-baudrate 3000000`, then `litex_cli --csr-csv fpga/rev2/build/bringup/<image>/csr.csv
--regs` (or `--read ctrl_id`).

## Heartbeat (`ctrl_id 0x0F5FB001`)

Nothing but the clock, reset, UART and LEDs: the first image to load once JTAG IDCODE reads.
- `LED_LINK_FPGA` blinks at 1 Hz (PLL locked, design running), `LED_ACT_FPGA` lights on UART
  activity (50 ms stretch), `leds_override` forces either LED (C4 layout).
- `ctrl_id` = `0x0F5FB001`, `ctrl_scratch` (reset `0x12345678`, read/write),
  `ctrl_cycles`: free-running sys cycle counter. Two reads one second apart differ by
  125,000,000 ± the host's timing error: checks the 25 MHz oscillator and the PLL.

Pass: `ctrl_id` reads `0x0F5FB001`, a scratch write reads back, `ctrl_cycles` advances at 125 MHz.

## PRBS31 (`ctrl_id 0x0F5FB002`)

PRBS31 (IEEE 802.3 Clause 49.2.8 generator / 49.2.12 checker, LiteEth's GW5 10GBASE-R PCS) at
10.3125 Gb/s, lane 2 (SFP+: fit a DAC loopback plug or a DAC/optic looped through the link partner
in PRBS loopback) and lane 3 (`TEST_LANE3_*`: fit the loopback link on the pads). Quad
configuration `fpga/gowin_serdes/rev2_quad_prbs.csr` (`gen.sh` profile `prbs`: lanes 2 and 3 as the
product's lane 2, CPLL from the 125 MHz REFCLK0).

Per lane `n` (2, 3):
- `eth<n>_control`: bit 3 TX PRBS31 enable, bit 4 RX PRBS31 check enable, bit 5 pause (freeze the
  counter; wait for `eth<n>_status` paused before reading);
- `eth<n>_rx_prbs_errors`: checker error flags (saturating; an isolated bit error counts 3: 49.2.12);
- `prbs<n>_status`: bit 0 block lock, bit 1 PCS link (both meaningful with PRBS off: idles);
- `prbs<n>_blocks`: received blocks (66 bits each, wraps at 2^32): bits checked = 66 × Δblocks.

`fpga/rev2/tools/bringup_prbs.py --csr-csv fpga/rev2/build/bringup/prbs/csr.csv --lanes 3
--duration 200` enables both directions, samples every 10 s and prints errors, bits and the BER
bound; PASS = 0 errors over ≥ 10^12 bits (BRINGUP step 5: ~100 s at 10.3125 Gb/s, run 200 s).
`LED_LINK_FPGA` is on when both lanes have PCS link (idles, PRBS off), else the 1 Hz heartbeat.

## USB 3.2 Gen 1 Bulk loopback (`ctrl_id 0x0F5FB003`)

usb3_pipe's loopback example (EP2 Bulk OUT → EP1 Bulk IN, usb3_pipe default VID:PID `1d50:605a`)
on the product's USB path: GTR12 lane 0/1 lane select (both USB-C orientations, `usb_ctrl`
lane_force), PHY at 125 MHz (link_words=1), product overlays/patches. Isolates the USB link from
the NCM function: if this enumerates at 5000M in both orientations and loops data, a product
image failure is above the link layer.
- `usb_status`: bit 0 U0, bit 1 lane (C4 bit positions); `usb_ctrl` bits 2:1 lane_force;
- `usb3_core_*`: link diagnostics (LBAD/retry/recovery counters and causes, link state).
- `LED_LINK_FPGA` on in U0, else the heartbeat.

Pass: `lsusb -t` shows `1d50:605a` at 5000M in both orientations (`usb_status.lane` toggles);
`third_party/usb3_pipe/bench/usb3_bulk.py loopback --size 1024 --count 1000` (pyusb; udev rule
`bench/99-usb3-pipe.rules`) returns the data intact, and `--random-sizes` too.
