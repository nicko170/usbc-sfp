# OpenSFP-USB Rev 1.0 — Ordering, Assembly & Bring-Up Guide

## 1. Ordering the 6-Layer Controlled-Impedance PCB (JLCPCB / PCBWay)

Upload **`hardware/gerbers/opensfp_usb_rev1_gerbers.zip`** directly to JLCPCB or PCBWay with these exact parameters:

| Parameter | Setting |
|---|---|
| **Layers** | `6` |
| **Dimensions** | `96.0 mm × 44.0 mm` |
| **PCB Thickness** | `1.6 mm` |
| **Layer Stackup** | **`JLC06161H-3313`** (Controlled Impedance) |
| **Impedance Control** | **Yes** — `90 Ω ±10%` diff (L1: 0.155/0.135 mm), `100 Ω ±10%` diff (L1: 0.140/0.175 mm), `50 Ω ±10%` SE (L3: 0.135 mm) |
| **Outer / Inner Copper** | `1 oz` outer (`F.Cu`, `B.Cu`), `0.5 oz` inner (`In1`–`In4`) |
| **Surface Finish** | **ENIG (Electroless Nickel Immersion Gold)** — required for 0.75 mm / 0.80 mm BGA planarity |
| **Solder Mask / Silkscreen** | Matte Black / White |
| **Via Covering** | **Epoxy Filled & Capped (VIPPO / POFV)** (included standard on JLCPCB 6-layer!) |
| **Min Via / Trace** | `0.18 mm` drill / `0.36 mm` pad (`0.09 mm` annular ring), `0.100 mm` min trace / `0.09 mm` min clearance (JLCPCB 6L standard — zero HDI surcharge) |

> **Mandatory Pre-Fab Step:** Complete all 5 vendor pinout/schematic sign-off checks in [docs/PRE_ORDER_CHECKLIST.md](PRE_ORDER_CHECKLIST.md) before clicking Order.

---

## 2. Ordering Components & PCBA Assembly

1. **Electronic Components**: Upload **`hardware/bom/bom_priced.csv`** to DigiKey / Mouser BOM tool, or consign the 3 primary BGAs (`CYUSB4024FCAXIXQMA1`, `LFE5UM5G-25F-8BG381C`, `TLK10232CTR`) to JLCPCB/PCBWay PCBA alongside **`hardware/bom/jlcpcb_bom.csv`** and **`hardware/bom/jlcpcb_cpl.csv`**.
2. **BGA Reflow & Inspection**: Request standard lead-free SAC305 reflow with **X-ray inspection** on `U1` (169-TFBGA), `U2` (381-caBGA), and `U4` (144-PBGA).
3. **Through-Hole Press-Fit**: Press-fit `J3` (TE `2007198-1` SFP+ cage) after SMD reflow using a flat press block, and hand-solder `J1` shield pegs if not wave/selective soldered.
4. **Enclosure**: Upload **`enclosure/opensfp_enclosure.scad`** (exported to STEP/STL) for bead-blasted black-anodized 6061-T6 CNC milling. Install 1.5 mm 6 W/mK Fujipoly/Gelid silicone thermal pads on the three internal bosses (`U1`, `U2`, `U4`) and fasten with 4× `M2.5 × 8 mm` stainless flat-head screws.

---

## 3. First Power-On & Bring-Up Checklist

1. **Cold Short Check**: Measure resistance to `GND` on all 6 rails (`VBUS_PROT`, `+3V3_SYS`, `+2V5_AUX`, `+1V8_IO`, `+1V1_FPGA`, `+1V0_PHY`). Confirm `> 50 Ω` on all rails before applying power.
2. **Current-Limited 5V Bench Supply**: Connect USB-C via a current-limited 5.0V / 0.5A supply (with no SFP+ optic inserted):
   - Verify `LED1` (PWR Green) illuminates and idle draw is `~140–220 mA` prior to FPGA configuration.
   - Verify rail voltages: `+3.30V`, `+2.50V`, `+1.80V`, `+1.10V`, `+1.00V` within `±2%`, and `SYS_RST_N = 1.80V`.
3. **Program FPGA Bitstream (`openFPGALoader`)**:
   ```bash
   make -C fpga bitstream
   openFPGALoader -c ft2232 --external-flash fpga/build/opensfp_top.bit
   ```
4. **Program FX20 Firmware (SWD via `J4` or USB Bootloader)**:
   ```bash
   make -C firmware
   pyocd flash -t cyusb4024 firmware/build/opensfp_fx20.elf
   ```
5. **Verify Host Enumeration & Optical Link**:
   - Plug into any USB-C port (USB 3.2 Gen 2x2 recommended for full 10GbE headroom).
   - Verify Linux enumerates a standard `cdc_ncm` Ethernet interface (`ip link show`, `ethtool ethX`).
   - Insert a 10GBASE-SR / 10GBASE-LR SFP+ optical module or DAC cable and inspect live optical telemetry:
     ```bash
     opensfp-ctl status
     opensfp-ctl ddm --watch
     ```
