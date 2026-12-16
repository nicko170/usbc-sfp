# OpenSFP-USB System Architecture & Hardware Design Specification

## 1. Design Goals & Architectural Rationale

Designing a truly open-source **USB-C to 10GbE SFP+ optical bridge** faces three real-world silicon constraints:
1. **Commercial USB-to-10GbE NIC ASICs** (e.g., Realtek RTL8159) are under strict NDA, unavailable as bare ICs from public distributors, and target copper RJ45 rather than optical SFI.
2. **USB4/Thunderbolt-to-PCIe bridges** (e.g., ASMedia ASM2464PD, Intel JHL7440/JHL8440) require NDAs, signed vendor firmware blobs, and restrict host compatibility to Thunderbolt/USB4 ports.
3. **Open-toolchain FPGAs** (Lattice ECP5-5G) top out at 5.0 Gbps per SERDES lane, below the 10.3125 Gbps single-lane line rate of 10GBASE-R SFI.

**OpenSFP-USB solves all three cleanly using 100% publicly documented, distributor-stocked silicon and zero licensed IP cores:**

| Stage | Part Number | Package | Key Function | Toolchain / License |
|---|---|---|---|---|
| **USB-C Controller** | Infineon **CYUSB4024-FCAXI** (EZ-USB FX20) | 169-TFBGA (0.75 mm pitch) | USB 3.2 Gen 2x2 (20 Gbps) + integrated Type-C orientation mux + Dual ARM Cortex-M4F/M0+ + 1 MB HB-DMA SRAM | `arm-none-eabi-gcc` (MIT) + standard USB CDC-NCM |
| **10GbE MAC/PCS Bridge** | Lattice **LFE5UM5G-25F-8BG381C** | 381-caBGA (0.8 mm pitch) | Open-source 64-bit XGMII 10GbE MAC, 4-lane XAUI PCS (4×3.125G), packet FIFOs, GPIF III 32-bit DDR bridge, MDIO/I2C/SPI masters | Yosys + `nextpnr-ecp5` + Project Trellis (100% open-source, zero licensed IP) |
| **XAUI ↔ SFI 10G PHY** | Texas Instruments **TLK10232CTR** | 144-PBGA (1.0 mm pitch) | Converts 4-lane XAUI (4×3.125 Gbps) ↔ single-lane 10GBASE-R SFI (10.3125 Gbps) or 1000BASE-X (1.25 Gbps) with integrated EDC | IEEE 802.3 Clause 45 MDIO (public datasheet SLLSEE1) |
| **Optical Interface** | Molex **74441-0010** + TE **2007198-1** | 20-pin SMT + Press-fit 1×1 Cage | SFF-8431 compliant SFP+ cage accepting 10GBASE-SR/LR/ER/ZR optics, DAC cables, and 1GBASE-SX/LX SFP optics | SFF-8431 / SFF-8472 MSA |

---

## 2. Bandwidth & Dataflow Budget

- **Optical Line Rate (SFP+ SFI)**:
  - 10GBASE-R: `10.3125 Gbps` (64b/66b) → `10.000 Gbps` Ethernet MAC payload.
  - 1000BASE-X fallback: `1.250 Gbps` (8b/10b) → `1.000 Gbps` Ethernet MAC payload.
- **PHY ↔ FPGA Interface (XAUI)**:
  - 4 lanes × `3.125 Gbps` (8b/10b) = `10.000 Gbps` full-duplex simultaneous TX + RX.
  - Internal FPGA datapath: 64-bit XGMII @ `156.25 MHz` (`10.000 Gbps`).
- **FPGA ↔ FX20 Interface (32-bit WideLink LVCMOS 1.8V DDR / GPIF III Slave FIFO)**:
  - RX direction (Optical → Host): `32-bit × DDR × 160 MHz = 10.24 Gbps` burst rate (~9.4 Gbps sustained Ethernet over CDC-NCM).
  - TX direction (Host → Optical): `32-bit × DDR × 80 MHz = 5.12 Gbps` burst rate (~4.8 Gbps sustained Ethernet over CDC-NCM).
  - All 32 data traces are routed as 16 matched 1.8V differential-capable pairs (`50 Ω` SE / `100 Ω` diff), also allowing an alternate Gateware profile with Port 0 in 8-lane LVDS RX (`10.0 Gbps` continuous) + Port 1 in 16-bit LVCMOS DDR TX (`2.56 Gbps` simultaneous full-duplex).
- **USB-C Host Link**:
  - USB 3.2 Gen 2x2: `20 Gbps` raw (`~16.8 Gbps` usable bulk bandwidth).
  - USB 3.2 Gen 2: `10 Gbps` raw (`~8.4 Gbps` usable bulk bandwidth).
  - USB 3.2 Gen 1: `5 Gbps` raw (`~3.8 Gbps` usable bulk bandwidth).
  - USB 2.0 High-Speed: `480 Mbps` fallback (management + low-rate traffic).

---

## 3. Power Tree & Budget (USB-C Bus Powered, 5V @ 3.0A = 15.0W)

All power is supplied from the USB-C `VBUS` rail (5.0V nominal, 3.0A advertised via Type-C CC Rp/Rd detection on FX20; 5.1 kΩ Rd pull-downs on CC1/CC2). A Texas Instruments **TPS259630** eFuse provides 3.2A current limiting, reverse-current blocking, over-voltage clamp (5.7V), and controlled slew-rate inrush protection.

| Rail | Regulator IC | Nominal | Max Load | Typical Load | Consumers |
|---|---|---:|---:|---:|---|
| `VBUS_PROT` | TI `TPS259630DDAR` eFuse | `5.0 V` | `3.0 A` | `1.35 A` | Input to all buck converters |
| `+3V3_SYS` | TI `TPS62827DMQR` (4A Buck) | `3.30 V` | `2.5 A` | `0.85 A` | FX20 `VDD`/`VUSB`, SFP+ `VccT`/`VccR` (via SFF-8431 Pi-filter), 156.25 MHz XO, CDCLVD1204, W25Q64JV, LEDs |
| `+2V5_AUX` | TI `TPS62825DMQR` (2A Buck) | `2.50 V` | `0.8 A` | `0.25 A` | ECP5 `VCCAUX`, `VCCAUXA0/1` (filtered via BLM18PG121 ferrite), Bank 8 |
| `+1V8_IO` | TI `TPS62827DMQR` (4A Buck) | `1.80 V` | `1.5 A` | `0.45 A` | FX20 `VDDIO_0/1/2`, ECP5 Banks 0/1/2/3/6/7 `VCCIO`, TLK10232 `VDDO`, I2C/MDIO pull-ups |
| `+1V1_FPGA` | TI `TPS62827DMQR` (4A Buck) | `1.10 V` | `3.0 A` | `0.95 A` | ECP5 `VCC` core + `VCCA0/1` SERDES analog (via dedicated ferrite + LC filter) |
| `+1V0_PHY` | TI `TPS62827DMQR` (4A Buck) | `1.00 V` | `2.0 A` | `0.85 A` | TLK10232 `VDD` core + `VDDA_LS`/`VDDA_HS` SERDES analog (via Pi-filters) |

**Total Power Dissipation**:
- Typical with 10GBASE-SR optical transceiver (~1.0W): **`5.8 W`** (~1.16 A @ 5V)
- Heavy traffic with 10GBASE-LR / long-reach module (~1.5W): **`6.8 W`** (~1.36 A @ 5V)
- Absolute worst-case peak (2.0W ER optic + 100% traffic): **`8.4 W`** (~1.68 A @ 5V — **44% margin** under USB-C 5V/3A 15W spec!).
- Power-good daisy chain: `VBUS_PROT` → `+3V3_SYS PG` → `+1V8_IO` & `+2V5_AUX PG` → `+1V1_FPGA` & `+1V0_PHY PG` → `SYS_PWRGD` releasing FX20 & ECP5 reset supervisor (`TPS3808G01`).

---

## 4. Clock Tree & Jitter Architecture

1. **Primary 10GbE Reference Clock (`156.25 MHz`)**:
   - **SiTime `SiT9121AI-1B2-33E156.250000`** (MEMS LVDS Oscillator, `±25 ppm`, `0.6 ps` RMS phase jitter 12 kHz–20 MHz, 3.3V).
   - Feeds **TI `CDCLVD1204RGTT`** (2:4 ultra-low additive jitter `< 50 fs` LVDS fanout buffer):
     - **OUT0**: `TLK10232` `REFCLK0_P/N` (100Ω diff, AC-coupled 0.1 µF) — drives both 10.3125G SFI PLL and 3.125G XAUI PLL!
     - **OUT1**: `ECP5-5G` `DCUA0` `REFCLK_P/N` (100Ω diff, AC-coupled 0.1 µF) — drives XAUI Lanes 0–1 + internal 156.25 MHz XGMII fabric clock.
     - **OUT2**: `ECP5-5G` `DCUA1` `REFCLK_P/N` (100Ω diff, AC-coupled 0.1 µF) — drives XAUI Lanes 2–3.
     - **OUT3**: `ECP5-5G` Bank 2 global clock pin (`PCLKC2_0/PCLKT2_0`) — drives FPGA PLL for 160 MHz GPIF III / 100 MHz control clocks.
   - Because TLK10232 and ECP5 share a **common synchronous 156.25 MHz clock source**, XAUI clock-compensation CTC elastic buffers experience zero ppm frequency drift!
2. **USB 3.2 Gen 2x2 Reference Crystal (`24.000 MHz`)**:
   - **Abracon `ABM8G-24.000MHZ-18-D2Y-T`** (`±10 ppm`, 18 pF, 3.2×2.5 mm SMD) directly on FX20 `ECO_IN` / `ECO_OUT` with `22 pF` C0G load caps.

---

## 5. PCB Stackup & Signal Integrity Rules (6-Layer JLCPCB `JLC06161H-3313`)

Board outline: **`96.0 mm × 44.0 mm × 1.60 mm`**, 2.0 mm corner radii, 4× M2.5 mounting holes (`3.2 mm` NPTH/grounded pads) for direct thermal coupling to the CNC aluminum heatsink enclosure.

| Layer | Name | Thickness | Copper | Function |
|---|---|---:|---:|---|
| L1 | `F.Cu` (Top) | 0.035 mm | 1 oz | High-speed differential pairs (USB 3.2 Gen 2x2, 10.3125G SFI, 3.125G XAUI), SMD components |
| Dielec 1-2 | Prepreg 3313 (Er = 4.05) | 0.100 mm | — | Controlled-impedance reference dielectric for L1 |
| L2 | `In1.Cu` (GND1) | 0.0175 mm | 0.5 oz | Solid unbroken Ground Plane (primary return path for L1 high-speed signals) |
| Dielec 2-3 | Core (Er = 4.6) | 0.550 mm | — | Core |
| L3 | `In2.Cu` (SIG1) | 0.0175 mm | 0.5 oz | 32-bit WideLink GPIF III bus (`DQ[31:0]`, `CTL[6:0]`), SPI/I2C/MDIO routing |
| Dielec 3-4 | Prepreg 2116 (Er = 4.16) | 0.120 mm | — | Coupling dielectric between L3 and L4 |
| L4 | `In3.Cu` (PWR) | 0.0175 mm | 0.5 oz | Split Power Planes (`+3V3_SYS`, `+1V8_IO`, `+2V5_AUX`, `+1V1_FPGA`, `+1V0_PHY`) + GND pour |
| Dielec 4-5 | Core (Er = 4.6) | 0.550 mm | — | Core |
| L5 | `In4.Cu` (GND2) | 0.0175 mm | 0.5 oz | Solid unbroken Ground Plane (shielding & return path for L4/L6) |
| Dielec 5-6 | Prepreg 3313 (Er = 4.05) | 0.100 mm | — | Reference dielectric for L6 |
| L6 | `B.Cu` (Bottom) | 0.035 mm | 1 oz | BGA decoupling capacitors, QSPI flash, thermal relief pads, test points, secondary routing |

### Controlled Impedance Geometries (JLCPCB `JLC06161H-3313`, 1 oz outer)
- **90 Ω Differential (USB 3.2 Gen 2x2 TX1/RX1/TX2/RX2 & USB 2.0 D+/D- on L1 over L2 GND)**:
  - Trace width `W = 0.145 mm` (5.7 mil), spacing `S = 0.145 mm` (5.7 mil), intra-pair skew `< 0.15 mm`.
- **100 Ω Differential (10.3125G SFI, 3.125G XAUI, 156.25 MHz LVDS on L1 over L2 GND)**:
  - Trace width `W = 0.125 mm` (4.9 mil), spacing `S = 0.175 mm` (6.9 mil), intra-pair skew `< 0.10 mm` (SFI) / `< 0.25 mm` (XAUI).
  - Anti-pad clearance cutouts on L2 directly beneath 0402 AC-coupling capacitors (`0.1 µF`) and SFP+ pads to minimize parasitic pad capacitance (`< 80 fF`).
- **50 Ω Single-Ended (32-bit WideLink GPIF III on L3/L1)**:
  - Trace width `W = 0.165 mm` (L1) / `0.135 mm` (L3), bus length matched within `±2.5 mm` (`< 15 ps` skew).
- **Via Design (Standard Mechanical Drilling — Zero HDI surcharge!)**:
  - `0.20 mm` drill / `0.45 mm` pad fits cleanly inside `0.75 mm` (FX20), `0.80 mm` (ECP5 BG381), and `1.00 mm` (TLK10232) BGA pitches with `≥ 0.125 mm` copper clearance!
  - All high-speed differential transitions (if any) accompanied by symmetric GND stitching vias spaced `≤ 0.8 mm` from signal vias.
