# OpenSFP-USB — Open-Source USB-C (20 Gbps) to 10GbE SFP+ Optical Bridge

**OpenSFP-USB** is a completely open-source, zero-licensed-IP, off-the-shelf hardware and software design that bridges a host computer's **USB-C (USB 3.2 Gen 2x2 20 Gbps / Gen 2 10 Gbps / Gen 1 5 Gbps)** port to an **SFP+ 10GbE / 1GbE optical transceiver cage**.

- **100% Open-Source Silicon Path**: No NDA chips, no licensed FPGA IP cores, no proprietary OS kernel drivers.
- **100% Off-the-Shelf Stocked Components**: Every IC, connector, regulator, and passive is publicly documented and actively stocked at DigiKey, Mouser, and LCSC.
- **Plug-and-Play Host Networking**: Enumerates as standard **USB CDC-NCM** (works out of the box with Linux `cdc_ncm`, macOS `AppleUSBCDC`, and Windows 10/11 `UsbNcm`), plus a vendor control interface for full **SFF-8472 SFP+ DDM/DOM optical telemetry** and **IEEE 802.3 Clause 45 MDIO** diagnostics.
- **Order-Ready Manufacturing Pack**: KiCad 6/8 schematic and routed 6-layer controlled-impedance PCB (`96 × 44 mm`, JLCPCB `JLC06161H-3313`), verified RS-274X Gerbers, Excellon drills, pick-and-place CPL, full priced BOM, and anodized CNC aluminum heatsink enclosure CAD.

---

## System Architecture

```
┌──────────────────┐  USB 3.2 Gen 2x2   ┌───────────────────────────┐   32-bit WideLink    ┌─────────────────────────────┐  4×3.125G XAUI  ┌─────────────────────┐  10.3125G SFI  ┌─────────────────┐
│  Host Computer   │◄══════════════════►│   Infineon EZ-USB FX20    │◄════════════════════►│   Lattice ECP5-5G FPGA      │◄═══════════════►│   TI TLK10232       │◄══════════════►│  SFP+ Cage      │
│  USB-C Port      │  20 Gbps (2×10G)   │   CYUSB4024-FCAXI         │  1.8V LVCMOS DDR     │   LFE5UM5G-25F-8BG381C      │  DCUA0 + DCUA1  │   XAUI ↔ SFI PHY    │  10GBASE-R /   │  Molex 74441    │
│  CDC-NCM Driver  │  Integrated Mux    │   Cortex-M4F + M0+        │  10.24G RX / 5.12G TX│   Open-Source Verilog RTL:  │  8b/10b 10GbE   │   Integrated EDC    │  1000BASE-X    │  TE 2007198-1   │
│  opensfp-ctl CLI │  5V @ 3A Bus Power │   1 MB HB-DMA SRAM        │  + SPI Ctrl / IRQ    │   XAUI PCS · 10G MAC · FIFO │  MDIO Clause 45 │   144-PBGA 1.0mm    │  AC-Coupled    │  SR/LR/ER/DAC   │
└──────────────────┘                    └───────────────────────────┘                      └─────────────────────────────┘                 └─────────────────────┘                └─────────────────┘
                                                   │                                                      │                                        │
                                              24 MHz XTAL                                            W25Q64JV QSPI                           156.25 MHz Ultra-Low-Jitter
                                           USB-C ESD + eFuse                                        I2C → SFP+ DDM                          SiT9121 + CDCLVD1204 Fanout
```

---

## Repository Layout

| Path | Description |
|---|---|
| `docs/` | Architecture spec (`ARCHITECTURE.md`), pre-order tape-out checklist (`PRE_ORDER_CHECKLIST.md`), ordering & assembly guide (`ORDER_AND_BUILD.md`), full BOM pricing analysis (`PRICING.md`). |
| `hardware/kicad/` | KiCad 9 schematic (`opensfp_usb.kicad_sch` + PDF), routed 6-layer PCB (`opensfp_usb.kicad_pcb`), project (`opensfp_usb.kicad_pro`), and KiCad 9 DRC report (`drc_report.json`). |
| `hardware/scripts/` | Reproducible Python generators: 6-layer clearance-aware router + KiCad 9 zone filler (`route_and_build_kicad.py`), KiCad 9 export/raytrace runner (`kicad_build_and_render.py`), physics SI/impedance solver (`si_impedance_audit.py`), BOM/pricing generator (`generate_manufacturing.py`), and verification suite (`verify_pcb.py`). |
| `hardware/gerbers/` | Native KiCad 9 exported RS-274X Gerbers, Excellon drills, and ready-to-upload JLCPCB/PCBWay ZIP (`opensfp_usb_rev1_gerbers.zip`). |
| `hardware/3d/` | Mechanical 3D STEP assembly exported by KiCad 9 (`opensfp_usb.step`) + datasheet VRML models for Molex `74441-0010` & TE `2007198-1`. |
| `hardware/bom/` | Master priced BOM (`bom_priced.csv`), JLCPCB SMT BOM (`jlcpcb_bom.csv`), and KiCad 9 pick-and-place CPL (`kicad_cpl.csv`). |
| `enclosure/` | Parametric OpenSCAD + STL/OBJ machined aluminum heatsink enclosure (`opensfp_enclosure.scad`). |
| `fpga/rtl/` | Clean-room MIT-licensed Verilog RTL for Lattice ECP5-5G (`xaui_pcs.v`, `xgmii_mac_tx.v`, `xgmii_mac_rx.v`, `crc32_64b.v`, `async_fifo.v`, `gpif3_bridge.v`, `mdio_c45_master.v`, `i2c_sfp_master.v`, `spi_ctrl_slave.v`, `opensfp_top.v`). |
| `fpga/sim/` | Comprehensive Icarus Verilog testbenches for every RTL block + full end-to-end TX→XAUI→RX packet loopback. |
| `fpga/constraints/` | Lattice ECP5-5G `LFE5UM5G-25F-8BG381C` pin constraints (`.lpf`) and Yosys/nextpnr build scripts. |
| `firmware/` | Bare-metal ARM Cortex-M4F C firmware for Infineon `CYUSB4024` (USB CDC-NCM NTB-16 framing, TLK10232 Clause-45 MDIO init, SFF-8472 SFP+ DDM parser, GPIF III DMA descriptors, vendor control protocol) + host unit tests. |
| `software/opensfp-ctl/` | Cross-platform Rust CLI (`opensfp-ctl`) for live optical power/temperature/voltage DDM readout, EEPROM decoding, MDIO Clause-45 register access, PRBS/loopback testing, and mock hardware simulation. |
| `renders/` | Photorealistic **KiCad 9 raytraced 3D renders** (`opensfp_kicad_3d_iso_front.png`, `opensfp_kicad_3d_iso_rear.png`, `opensfp_kicad_3d_top.png`, `opensfp_kicad_3d_bottom.png`) with official KiCad 9 STEP/WRL component models, plus `gerbv` fabrication composite (`gerber_composite.png`). |

---

## Quick Verification (Build & Test Everything)

```bash
make all       # Verify PCB/Gerbers + simulate & synthesize FPGA RTL + compile & test ARM firmware + build & test Rust CLI
make test      # Run every automated test suite (PCB DRC, RTL sims, C firmware tests, Rust CLI tests)
```

---

## Estimated Unit Cost Summary

| Volume | Bare 6L Impedance PCB | Components (DigiKey/Mouser/LCSC) | PCBA / Stencil | CNC Enclosure | **Total / Unit** |
|---:|---:|---:|---:|---:|---:|
| **Qty 1 Prototype** | $58.00 (5 pcs min @ JLCPCB) | $249.85 | $42.00 (SMT + stencil) | $28.00 | **~$377.85** (1st unit; extra 4 bare PCBs on hand) |
| **Qty 5 Batch** | $11.60 / ea | $226.40 / ea | $19.50 / ea | $18.00 / ea | **~$275.50 / ea** |
| **Qty 25 Batch** | $4.20 / ea | $194.10 / ea | $9.80 / ea | $11.50 / ea | **~$219.60 / ea** |

See [docs/PRICING.md](docs/PRICING.md) and [hardware/bom/bom_priced.csv](hardware/bom/bom_priced.csv) for line-by-line verified part numbers and prices.

---

## Licensing

- **Hardware (Schematics, PCB, Enclosure, Renders)**: CERN Open Hardware Licence Version 2 — Strongly Reciprocal (`CERN-OHL-S-2.0`).
- **FPGA RTL, ARM Firmware, Host Software, Scripts**: MIT License.
