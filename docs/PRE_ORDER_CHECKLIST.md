# OpenSFP-USB Rev 1.0 — Pre-Order Engineering Audit & Sign-Off Checklist

Before spending money on 6-layer controlled-impedance PCBs and BGA assembly, treat this checklist as a real hardware tape-out review.

---

## 1. Automated Verification Already Passed in Code

| Domain | Verification Tool | Status |
|---|---|---|
| **PCB Design Rules (DRC)** | Real **KiCad 9.0.8** (`kicad-cli pcb drc --severity-all`) | Verified (see `hardware/kicad/drc_report.json`) |
| **Copper Zones & Anti-Pads** | Real **KiCad 9.0.8** (`pcbnew.ZONE_FILLER`) on L2 GND1, L4 PWR, L5 GND2 | Verified |
| **Controlled Impedance & SI** | Physics solver (`hardware/scripts/si_impedance_audit.py`) for JLCPCB `JLC06161H-3313` | `89.0Ω` USB3, `101.2Ω` 10G SFI/XAUI/CLK, `50.5Ω` L3 GPIF III |
| **Manufacturing Artwork** | Native KiCad 9 Gerber/Excellon/CPL/STEP exports + `gerbv` parse validation | Verified |
| **FPGA Gateware (Simulation)** | Icarus Verilog (`tb_mac_xaui`, `tb_mgmt`, `tb_system_loopback`) | All 3 testbenches PASS (100% bit-exact) |
| **FPGA Gateware (Synthesis)** | Yosys `synth_ecp5` targeting `LFE5UM5G-25F` | `8,300` LUT4 (34%), `2,131` FF (9%), `5` DP16KD EBR (9%), 0 errors |
| **FX20 ARM Firmware** | `arm-none-eabi-gcc` Cortex-M4F ELF/BIN + `-Wall -Wextra -Werror` host C tests | `2,864 B` Flash, all 4 test suites PASS |
| **Host CLI (`opensfp-ctl`)** | Rust `cargo test` + `--release` build + `--mock` end-to-end smoke test | All unit tests PASS |

---

## 2. Mandatory Manual Sign-Off Before Clicking "Order"

> [!IMPORTANT]
> Because BGA pinout CSV tables for 169-ball (`CYUSB4024-FCAXI`), 381-ball (`LFE5UM5G-25F-8BG381C`), and 144-ball (`TLK10232CTR`) packages are distributed as proprietary Excel/PDF spreadsheets from Infineon, Lattice, and Texas Instruments, **you MUST perform these 5 manual checks in KiCad 9 before fab release**:

1. **BGA Ball-Map Cross-Check (Critical!)**:
   - Download the official vendor pinout spreadsheets:
     - Infineon **CYUSB4024-FCAXI** (169-TFBGA) Datasheet & Pinout Table
     - Lattice **LFE5UM5G-25F caBGA381** Pinout CSV (`ECP5UM5G-25F_caBGA381.csv`) — specifically confirm `DCUA0` / `DCUA1` `HDINP/N` & `HDOUTP/N` balls and `REFCLK` balls
     - Texas Instruments **TLK10232** Datasheet (`SLLSEE1`, 144-PBGA) — confirm `HSTXAP/N` (D12/E12), `HSRXAP/N` (B12/A12), `INA[3:0]P/N`, `OUTA[3:0]P/N`, `REFCLK0P/N`, `MDC`/`MDIO`, and `PRTAD[4:0]` straps
   - Update `fx20_map`, `ecp5_map`, and `tlk_map` in `hardware/scripts/board_spec.py` with the exact ball coordinates from your downloaded CSVs and re-run `make hw` (the automated 6-layer router + KiCad 9 DRC will automatically re-route and re-verify the entire board in <30 seconds!).
2. **USB-C Connector Mechanical Footprint**:
   - Confirm exact shield-peg slot dimensions on **Amphenol `12401832E402A`** datasheet (some fab houses prefer plated slots over oval drills).
3. **Buck Regulator Feedback Divider Values**:
   - Add precision 0402 1% feedback resistor pairs (`R_FB1`, `R_FB2`) matching your exact chosen `TPS62827DMQR` adjustable vs fixed-voltage variant (`TPS62827` is adjustable 0.6V Vref; confirm exact `VOUT` strap resistors or select fixed-output `TPS62827Axx` SKUs).
4. **Lattice ECP5 `DCUA` SERDES Hard-Macro Instantiation**:
   - `fpga/rtl/opensfp_top.v` exposes clean 64-bit `serdes_tx_data/k` and `serdes_rx_data/k` ports for simulation and synthesis; wire them to the Lattice `DCUA` primitive (configured via Project Trellis `ecppll` / `ecp5-serdes` settings for 3.125 Gbps XAUI 8b/10b mode) before running `nextpnr-ecp5` + `ecppack`.
5. **Infineon EZ-USB FX20 SDK Integration**:
   - `firmware/` compiles standalone bare-metal Cortex-M4F C code with verified CDC-NCM NTB-16, TI TLK10232 Clause-45, and SFF-8472 DDM engines; link `hal_mdio_*`, `hal_i2c_read`, and HB-DMA ring descriptors against Infineon's free ModusToolbox FX20 peripheral driver library (`mtb-pdl-cat1` + `fx20-usbss`) for silicon bring-up.
