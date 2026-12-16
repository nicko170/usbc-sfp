# Rev A bring-up procedure

Rev A is the test platform. Work top to bottom; stop at the first failed pass criterion and capture evidence before changing anything.

**Needs:** bench supply (current-limited 5 V), DMM, scope, hot-air or iron for 0 ohm isolation links, a Tag-Connect or USB-C cable, a host PC with Linux and `opensfp-ctl`, `openFPGALoader`, `iperf3`, `ethtool`, and a link partner with a Mellanox ConnectX NIC (plus a DAC or SR optic).

**Evidence:** after each numbered step run
`tools/bringup/capture.sh --out bringup-logs --iface <opensfp-if> [--peer-iface <mlx-if> [--peer-ssh <host>]]`
and keep the directory with the board serial.

Test points, isolation links and the lane-3 loopback pads are named by the schematic (`hardware/rev2/`, Plan 02). This document does not repeat them; BLOCKED-ON Plan 02 for the final TP/link names, which get listed in a table here once the schematic is frozen.

## Steps

1. **Visual and X-ray report check.** Compare the assembler's X-ray report (BGA voids, bridging) and photos with the CPL and the BOM. Pass: no bridging, no missing parts, pin-1 orientation matches the silkscreen on U-FPGA, RP2040, connectors.

2. **Rails, one at a time.** Feed 5 V from the bench supply into VBUS, current limit **0.3 A**, then repeat at **0.6 A**, with only one isolation link closed at a time (RP2040 3V3 always-on first, then AUX 3V3/1V8, then 0V9 core and transceiver). Pass: each rail within **+/-3 %** of nominal (3.3 V, 1.8 V, 0.9 V), no supply current above the limit, nothing warm to the touch. Record the measured value per rail. Sequence expected per C3: PWR_EN_AUX, then PWR_EN_CORE, then PWR_PG (debounced), then READY released ≥ 1 ms later (RECONFIG_N stays high throughout, amended C3).

3. **RP2040 enumerates.** Plug into the host with no FPGA bitstream. Pass: `lsusb -d 1209:f1a5` shows "OpenSFP-USB Mgmt" and `opensfp-ctl status` prints `proto 2` (the CLI refuses a mismatched firmware with a clear message) and `fpga unconfigured` or `off`. If the board is blank: hold BOOTSEL and copy `opensfp_mgmt.uf2` to the RPI-RP2 drive.

4. **JTAG IDCODE.** `openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5 --detect`. Pass: IDCODE `0x0001681b` (GW5AT-15).

4b. **Heartbeat image.** `openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5 fpga/rev2/build/bringup/heartbeat.fs` (SRAM load). Pass: status LED blinks and `opensfp-ctl reg read ctrl_id` returns `0x0F5FB001` (fabric clock, PLL, UARTBone side channel all alive).
5. **PRBS31 loopback (lanes 3 and 2).** Fit the lane-3 loopback bridges (R301/R302) and, for lane 2, plug a passive SFP+ DAC looped back (or an SR optic with a fibre loopback). SRAM-load `fpga/rev2/build/bringup/prbs.fs` (`ctrl_id` `0x0F5FB002`), then run `python3 fpga/rev2/tools/bringup_prbs.py` (reads the error counters over UARTBone). Pass: **0 errors over 10^12 bits per lane** (about 100 s at 10.3125 Gbps, run at least 200 s). Record counters at start and end.
5b. **USB Gen 1 loopback (optional, before the product image).** SRAM-load `fpga/rev2/build/bringup/usbloop.fs` (`ctrl_id` `0x0F5FB003`), plug into a USB 3 host, and run usb3_pipe's bench (`usb3_bench.py`). Pass: SuperSpeed enumeration in both cable orientations, bulk IN/OUT ≥ 350 MB/s with no data errors.

6. **Flash program and golden fallback (C5, GW5A multi boot).** The FPGA loads the image at 0x000000 and falls back to the golden image at 0x800000 if that load fails. Write the golden image first, then the update image: `opensfp-ctl flash write opensfp_rev2.fs --golden`, then `opensfp-ctl flash write opensfp_rev2.fs`, then power-cycle. Pass: `opensfp-ctl status` shows `fpga running`, `ctrl_id 0x0F5F0002`, and `update image: valid`. **Fallback proof (this is what hardware must still confirm):** unplug USB during a second `flash write` (or write an update image with a corrupted CRC), then power-cycle with the cable in: the board must boot the golden image (`fpga running`, `ctrl_id 0x0F5F0002`) and report `update image: invalid (interrupted)` or `none`. If the FPGA does *not* come up (DONE low), the fallback does not work as documented (UG720 6.1): rebuild the firmware with `-DFLASH_MULTIBOOT=0` (single image at 0x000000, every write then needs `--golden`), recover the board with JTAG (`openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5 opensfp_rev2.fs`) or `opensfp-ctl flash write opensfp_rev2.fs --golden` over the RP2040 (the RP2040 can write the config flash with the FPGA unconfigured), and record the failure in the gateware ledger.

7. **SFP+ link to the Mellanox NIC.** Fit a DAC or SR optic between the board and the NIC. On the Mellanox host: `mlx4_en` (ConnectX-3) or `mlx5_core` (ConnectX-4 and later); note which. Pass: `ethtool <mlx-if>` shows `10000baseSR/Full` or `10000baseCR/Full` advertised and `Link detected: yes`; `ethtool -m <mlx-if>` DDM agrees with `opensfp-ctl sfp ddm` within **+/-1 dB** and **+/-3 C**. If the module draws more than the budget, `opensfp-ctl sfp info` must say why it was refused.

8. **USB Gen 1 enumeration, both orientations.** Pass: `lsusb -t` shows the NCM device at `5000M`, driver `cdc_ncm`, a new `enx...` interface appears; repeat with the cable flipped. `usb_status` (see `opensfp-ctl reg read usb_status`) shows the lane in use toggling between 0 and 1.

9. **Traffic.** Address both ends (for example 10.77.0.1/24 and 10.77.0.2/24), start `iperf3 -s` on the Mellanox host, then run `tools/bringup/iperf_matrix.sh --out bringup-logs/iperf --iface <opensfp-if> --server 10.77.0.2`. Pass: **at least 3.0 Gbps in at least one direction** (spec target about 3.2 Gbps real on USB Gen 1x1; no higher claim is made for rev A). Record both directions and both MTUs.

10. **Windows 11 and macOS.** Plug in and record whether the device enumerates and passes traffic with the inbox drivers. Recorded only; not blocking rev A.

11. **1000BASE-X.** Fit a 1G SX optic. Pass: link up at 1 Gbps (`eth_status` speed field, `ethtool` on the partner), ping works.

12. **Power.** Measure VBUS current at idle and at full iperf load with a USB power meter. Pass: stays within the 4.5 W budget (900 mA at 5 V). Record both numbers; if the module is refused for power, `opensfp-ctl sfp info` shows the reason.

## Failure notes

- Step 2 fails: do not close the next isolation link. Measure the rail at the regulator and compare feedback divider values with the schematic.
- Step 4 reads all ones or zeros: check VCCIO on the JTAG bank, TCK pull-down, and the Tag-Connect orientation.
- Step 8 enumerates only in one orientation: suspect the lane mux or the SS AC caps on the other lane.
