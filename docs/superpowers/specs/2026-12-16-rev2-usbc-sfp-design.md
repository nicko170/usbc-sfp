# OpenSFP-USB rev2 — USB-C → SFP+ on a single Gowin GW5AT-15

Status: draft for owner approval (rev A = GW5AT-15, Gen 1) · 2026-12-16 · branch `rev2-gw5at`

## 1. Intent

An open-hardware USB-C network adapter with an SFP+ cage that small buyers can afford: **< $100 landed per board at qty 5–20**, JLCPCB-assembled from parts JLC stocks, passing DRC, with firmware/gateware we write and test ourselves. Owner priorities: own as much of the stack as possible ("more fun, that's the challenge"), no closed device firmware, recoverable/updatable over the same USB-C cable, and a proper debug header.

Rev1 (FX20 + ECP5-5G-25F + TLK10232, ~$275/board) is abandoned: its BGA ball maps were invented, firmware wrote to fictional registers, the 25F lacks the 4 SERDES lanes XAUI needs, and the BOM omitted buck feedback networks and most decoupling. Salvageable: Rust `opensfp-ctl`, SFF-8472 parser, enclosure concept.

## 2. Goals / non-goals / anti-goals

**Goals**
- Host sees a standard **USB CDC-NCM** network adapter → driverless on Linux, Windows 10/11, macOS.
- **SFP+ links at 10GBASE-R** (10.3125 Gbps); also 1000BASE-X for 1G optics.
- Real throughput, **rev A: USB 3.2 Gen 1 (5 Gbps) → ~3.2 Gbps real**, on the $28 GW5AT-15. Owner decision 2026-12-16: "stay on 15 for now and we test on the cheap chip and scale up if it all works out". Gowin synthesis of the full datapath (usb3_core + upstream CDC-NCM + LiteEth 10G MAC/PCS): Gen 1 = 20,394 LUT / 46 BSRAM; Gen 2 @ ~4 Gbps = 46,895 / 86; Gen 2 @ ~7 Gbps = 55,664 / 88 — vs GW5AT-15's 15,120 / 35. Gen 2 therefore moves to the scale-up board (GW5AST-138 PG484, $150 JLC stock, or GW5AT-60 if sourceable); gateware is kept device-portable so it carries over.
- Works on any USB-C port with SuperSpeed; bus-powered.
- RP2040 on the USB 2.0 pair: FPGA JTAG probe, config-flash update, console, SFP DDM/management. Board is unbrickable from the host.
- Debug header for bring-up independent of USB.
- Everything scripted and reproducible: gateware build, firmware build, sims, KiCad DRC/ERC, BOM/CPL generation.

**Non-goals**: USB4/Thunderbolt, PCIe, 25G/100G, full 10G real throughput.

**Anti-goals** (failure even if it "works"): any invented pinout/footprint; any closed device-side firmware; parts JLC can't source; tests that only check the design against itself.

## 3. Constraints

- FPGA: **Gowin GW5AT-LV15MG132** (LCSC C54067362, ~$28.6, 333 in stock). 4× GTR12 lanes (one quad), ≤10.3125 Gbps, Gowin rates >8 Gbps for "on-board (chip-chip)" only → keep high-speed traces short, no mux in path. 15,120 LUT4, 35 BSRAM, 53 user IO, 0.5 mm pitch MBGA.
- Toolchain: Gowin EDA **Standard** (closed, free MAC-locked licence; Education lacks SerDes IP). Apicula has no GW5AT-15/GTR12 support. All our RTL/Python is open.
- JLCPCB 6-layer (via-in-pad free; needed for 0.5 mm BGA), impedance-controlled stackup.
- USB default power 4.5 W (900 mA) unless Type-C advertises 1.5/3 A.

## 4. Approaches considered

| | Design | Verdict |
|---|---|---|
| A | ECP5-5G-45F, usb3_pipe Gen1 + LiteEth 1G/2.5G | Fully open toolchain but ≤2.5G and 5G-ECP5 out of stock at JLC |
| B | GW5AT-15 direct USB Gen1 → SFP+ | Subsumed by chosen route |
| C | USB4 → ASM2464PDX → GW5AT-15 PCIe NIC → SFP+ | Rejected: bridge not stocked, 0.46 mm BGA, NDA datasheet, unlicensed firmware, USB4-only, macOS driver + PCI vendor ID |
| D | USB4 → Kintex US+ KU3P/KU5P, 25G/100G | $1,650–2,500/board |
| **Chosen** | **USB-C SS pairs direct into GW5AT-15 (usb3_pipe Gen1 → our Gen2 port) + CDC-NCM + LiteEth 10GBASE-R** | Meets every constraint; ~$60–80/board |

Owner chose the no-bridge route on 2026-12-16 with a 7 Gbps target.

## 5. Architecture

```
USB-C ─ SS pair A ─(AC caps, ESD)─ GTR12 lane0 ┐
      ─ SS pair B ─(AC caps, ESD)─ GTR12 lane1 ┤ GW5AT-15: usb3_pipe PHY (Gen2/Gen1, orientation = active lane)
      ─ CC1/CC2 ─ Rd 5.1k + RP2040 ADC (orientation + current advert)
      ─ D+/D− ─ ESD ─ RP2040 (USB 2.0 FS composite device)
GTR12 lane2 ── 10.3125G ── SFP+ host conn + cage    GTR12 lane3: spare (test/loopback)
GW5AT-15 fabric: usb3_core → CDC-NCM (NTB16) ↔ BSRAM FIFOs ↔ LiteEth 10G MAC ↔ 10GBASE-R PCS
RP2040: JTAG→FPGA, SPI flash mux/update, SFP I2C + GPIO, UART/SPI side-channel to FPGA, LEDs, PG monitor
```

**Orientation without a mux**: each Type-C SS TX/RX pair goes to its own GTR12 lane; gateware runs the link on whichever lane trains (RP2040 also reports orientation from CC). Avoids mux loss, which matters given the >8 Gbps "on-board" limit. Owner confirmed 2026-12-16 (vs. HD3SS3220 + dropped lane): both pairs wired also keeps USB 3.2 x2 (Gen 1x2 / Gen 2x2, both lanes at once) open for the scale-up board — the realistic path to full 10G on x2-capable hosts. FPGA cost: lane select feeding one PHY datapath (measured in the gate 2 spike).

**Clocking**: two LVDS oscillators. REFCLK0 125 MHz → USB lanes at 5.0 Gbps (usb3_pipe's validated GW5AT-15 Gen 1 config: QPLL0; CPLL also generated and P&R-checked for a later Gen 2 on the scale-up board). REFCLK1 156.25 MHz → lane2 CPLL for 10.3125 Gbps SFP+. Each lane owns a CPLL, so the three links don't share a PLL; gate 1 confirms the tool accepts the mixed-refclk quad.

**Supported modules** (builder's call): SFF-8472 power class 1 (≤1.5 W) — SR/LR optics, passive DAC, 1G SX/LX optics. RP2040 reads the module's power class and refuses to enable >1.5 W modules (10GBASE-T copper, ER/ZR) with a host-visible reason. Unconfigured-state 150 mA rule: not enforced (matches real-host behaviour); FPGA powers on attach.

**Power** (estimate, verify with Gowin power analyser): FPGA 0.6–1.0 W, SFP+ SR 1.0–1.5 W, RP2040 + misc 0.2 W → ~2.5–3.5 W incl. conversion. Rails: 0.9 V core; 0.9 V transceiver (VDDAQ/VDDTQ) from a low-noise LDO; 1.2 V (VDD12M); 1.8 V (VDDHAQ, REFRES 3 kΩ); 3.3 V (VCCX ≥ 3 V for internal diff termination, IO, flash, RP2040, SFP VccT/VccR via SFF-8431 filters). RP2040 enables SFP TX only when power-good and CC advert permit.

**Programming / debug**
- Normal: host → RP2040 (USB 2.0) → (a) JTAG to FPGA via openFPGALoader-compatible probe, (b) vendor interface writes FPGA SPI config flash (RP2040 holds FPGA in reconfig and takes the flash bus), (c) UF2 BOOTSEL for RP2040 itself.
- Recovery: BOOTSEL button/pad; FPGA golden/update images in flash if GW5A multi-boot permits.
- Header: Tag-Connect TC2050-NL footprint (zero BOM cost) carrying FPGA JTAG + RP2040 SWD + RUN + GND/3V3; RP2040 tristates JTAG when an external probe is used.

**Host software**: `opensfp-ctl` (Rust) talks to the RP2040 vendor interface for DDM, link stats, flash update.

## 6. Gateware blocks

| Block | Source | Status |
|---|---|---|
| GTR12 SerDes wrapper, USB Gen1 | usb3_pipe `gw5` | Validated on GW5AT-15 (~400 MB/s) |
| USB Gen2 on GTR12 | upstream bring-up on GW5AST-138 | scale-up board only (doesn't fit GW5AT-15) |
| usb3_core device stack | usb3_pipe/usb3_core | exists |
| CDC-NCM class | upstream `usb3_core.cdc_ncm` (USB3CDCNCMFunction) | exists; we harden/test it |
| **Area reduction to fit GW5AT-15** (FIFOs → BSRAM, width trims, drop unused features) | — | **ours, gate 2** |
| 10GBASE-R PHY + MAC | LiteEth `GW5_10G_BASER` | validated on GW5AST-138 |
| 1000BASE-X | LiteEth PCS on GTR12 | **ours** |
| RP2040 side-channel, stats, LEDs | — | **ours** |

**Closed code in the FPGA image** (builder's call, from the owner's "no closed source" rule): vendor-generated SerDes/PLL configuration values are acceptable (configuration, not code); encrypted or netlist-only Gowin IP cores are not used, including as fallbacks.

**Licence/build host**: Gowin Standard licence obtained 2026-12-16, node-locked to this build VM (eth0 `bc:24:11:c8:8b:4e`, Proxmox-assigned; keep it pinned in VM config). Gowin builds run only here; everything else (sims, RP2040, KiCad) runs anywhere.

## 7. Verification

- **Scope**: 1000BASE-X and the USB/IP sim harness are in scope, not stretch (owner: no phase-2 cuts); both count against the gate 2 resource budget.
- **Sim**: cocotb/Verilator unit tests per block; NTB16 pack/unpack vs. Linux `cdc_ncm` behaviour; end-to-end USB-transaction → Ethernet frame loopback; LiteEth 10G loopback. Verilator model exported via USB/IP so the real Linux `cdc_ncm` driver enumerates the simulated device.
- **Tool gates**: Gowin P&R of combined quad config + timing closure; resource fit.
- **Board**: KiCad ERC/DRC clean with JLC rules; every symbol/footprint traced to datasheet (lib README); JLC BOM/CPL generated from the KiCad project; stock re-checked at order time.
- **Firmware**: RP2040 builds to UF2; host-side unit tests (SFF-8472, JTAG core, update framing CRC).
- **Test platform** (owner, 2026-12-16): no dev boards; the first JLC batch is the test platform, budget for a respin. Link partner: owner's existing Mellanox ConnectX NIC (SFP+ 10G) for packet send/receive tests (iperf3, PRBS-free traffic tests, DDM checks).
- **Hardware bring-up plan** written before order (rail sequence, JTAG ID, PRBS on lane loopback, USB Gen1 then Gen2, SFP DAC loopback, iperf3).

## 8. Gates (each could change the design)

1. **Quad config**: Gowin tool accepts USB (QPLL, lanes 0–1) + 10G (CPLL, lane 2) in one quad and closes timing. Needs the Standard licence. Fail → re-evaluate (single-orientation + mux, or different FPGA).
2. **Resource fit** (now the main gate): Gen 1 datapath from 20,394 LUT / 46 BSRAM to ≤ ~13.5k LUT (≤ 90%) / ≤ 35 BSRAM, timing closed. Fail → scale-up board now.
3. **Gen 2**: deferred to the scale-up board by owner decision (doesn't fit GW5AT-15).
4. **Power** at 900 mA default.

## 9. Cost target (qty 10, estimate)

FPGA $28.6 · RP2040 + flashes $4 · oscillators $3–6 · USB-C $0.7 · SFP conn + cage $1.5–6 · regulators/LDOs $2–3 · ESD $1–2 · passives ~$5 → **parts ≈ $50**; 6L PCB ≈ $4–6; assembly (setup, stencil, extended-part fees, X-ray) ≈ $10–15 → **≈ $65–75/board** excl. enclosure and optic.

**Connector** (builder's call, pending owner override): USB-C receptacle + user cable. If Gen2 proves marginal on rev A boards, rev B moves to a short captive cable.

**Design for bring-up** (because rev A is the test platform): test points on every rail and PG signal, the FPGA UART/SPI side channel, CC1/CC2, and SFP sideband pins; per-rail 0 Ω/jumper isolation where cheap so rails can be brought up one at a time; GTR12 lane 3 wired as a PRBS/loopback test lane (AC-coupled to pads for a solder-in loopback or coax pigtail) so the transceivers can be characterised without USB or SFP.

## 10. Left to the builder

Exact rail regulators/LDO picks, stackup choice and trace geometry, connector/cage selection between the stocked options, enclosure/heatsink, flash layout (golden/update), RP2040 pin map, LED set.
