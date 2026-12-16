# OpenSFP-USB Rev 1.0 — Full Bill of Materials & Cost Breakdown

All component prices reflect verified authorized distributor pricing (DigiKey / Mouser) for active, in-stock, publicly documented silicon — zero NDA parts and zero licensed IP fees.

## Executive Cost Summary (USD per Board)

| Cost Item | Qty 1 Prototype | Qty 5 Batch | Qty 25 Batch | Supplier / Notes |
|---|---:|---:|---:|---|
| **6-Layer Controlled-Impedance PCB** (`96×44mm`, ENIG, `JLC06161H-3313` VIPPO) | $58.00 | $11.60 | $4.20 | JLCPCB (5-board min = $58 total; ENIG + VIPPO + impedance included) |
| **Electronic Components (118 parts)** | $255.37 | $228.75 | $198.27 | DigiKey & Mouser (see line-by-line BOM below) |
| **SMT Assembly + Stencil / BGA X-Ray** | $42.00 | $19.50 | $9.80 | JLCPCB PCBA Standard + X-ray BGA inspection |
| **CNC 6061-T6 Aluminum Heatsink Enclosure** | $28.00 | $18.00 | $11.50 | JLCPCB CNC / PCBWay CNC + 1.5mm 6W/mK thermal pads |
| **Total Turnkey Cost / Unit** | **$383.37** | **$277.85** | **$223.77** | Ready to plug into USB-C & insert SFP+ optic |

> **Note on Optical Transceiver (Not Included in Bridge BOM):** Standard off-the-shelf 10GBASE-SR (850nm MMF) or 10GBASE-LR (1310nm SMF) SFP+ optics cost **$14–$24** from FS.com / Finisar / Ubiquiti, and passive SFP+ DAC cables cost **$12**.

## Line-by-Line Electronic BOM (`hardware/bom/bom_priced.csv`)

| Designators | Qty | MPN | Manufacturer | Distributor PN | Description | Q1 Ext | Q5 Ext | Q25 Ext |
|---|---:|---|---|---|---|---:|---:|---:|
| `U1` | 1 | `CYUSB4024FCAXIXQMA1` | Infineon | `726-CYUSB4024FCAXIX.Q` | EZ-USB FX20 USB 3.2 Gen 2x2 20Gbps Peripheral Controller | $106.81 | $96.20 | $84.50 |
| `U2` | 1 | `LFE5UM5G-25F-8BG381C` | Lattice Semiconductor | `220-2645-ND` | ECP5-5G 24K LUT FPGA with 4x 5Gbps SERDES (Open Toolchain) | $52.40 | $47.80 | $41.20 |
| `U4` | 1 | `TLK10232CTR` | Texas Instruments | `595-TLK10232CTR` | Dual-Ch 10GbE XAUI-to-SFI (10GBASE-R / 1000BASE-X) PHY w/ EDC | $36.90 | $34.50 | $31.80 |
| `U5` | 1 | `CDCLVD1204RGTT` | Texas Instruments | `595-CDCLVD1204RGTT` | 2:4 Ultra-Low Additive Jitter (<50fs) LVDS Clock Buffer | $11.01 | $8.60 | $7.33 |
| `Y2` | 1 | `SIT9121AI-1B2-33E156.250000` | SiTime | `1473-SIT9121AI-1B2-33E156.250000-ND` | 156.25 MHz Ultra-Low-Jitter (0.6ps RMS) LVDS MEMS Oscillator | $8.45 | $7.60 | $6.50 |
| `U7, U9, U10, U11` | 4 | `TPS62827DMQR` | Texas Instruments | `595-TPS62827DMQR` | Synchronous Buck Converter (+3V3_SYS) | $5.80 | $5.12 | $4.20 |
| `J2` | 1 | `74441-0010` | Molex | `538-74441-0010` | SFP+ 10Gbps 20-Position Right-Angle SMT Host Connector | $5.25 | $4.70 | $3.95 |
| `J3` | 1 | `2007198-1` | TE Connectivity | `571-2007198-1` | SFP+ 1x1 Press-Fit EMI Cage (48.7mm SFF-8432) w/ Spring Fingers | $4.50 | $3.95 | $3.30 |
| `U3` | 1 | `W25Q64JVSSIM` | Winbond | `W25Q64JVSSIM-ND` | 64Mbit 133MHz Quad-SPI NOR Flash (FPGA Bitstream + Config) | $4.13 | $3.85 | $3.27 |
| `C10, C11, C12, C13, C14, C15, C16, C17, C18, C19, C20, C21, C22, C23, C24, C25, C26, C27, C28, C29, C30, C31, C32, C33, C34, C35, C36, C37, C38, C39, C40, C41, C60, C61, C62, C63, C64, C65, C66, C67, C68, C69, C70, C71, C72, C73, C74, C75, C76, C77, C78, C79, C80, C81, C82, C83` | 56 | `GRM155R71C104KA88D` | Murata | `490-3261-1-ND` | USB SSTX1+ AC Cap | $2.80 | $2.24 | $1.12 |
| `D1, D2` | 2 | `TPD4E05U06DQAR` | Texas Instruments | `595-TPD4E05U06DQAR` | 4-Ch 0.4pF 20Gbps USB-C ESD Array (Lane 1) | $2.64 | $1.70 | $1.06 |
| `J4` | 1 | `FTSH-105-01-L-DV-K` | Samtec | `SAM8796-ND` | 10-pin 1.27mm Combined Cortex-M SWD + Lattice JTAG Header | $2.35 | $2.10 | $1.85 |
| `L1, L2, L3, L4, L5` | 5 | `DFE252012F-1R0M=P2` | Murata | `490-14161-1-ND` | 1.0uH 4.2A Shielded Power Inductor (+3V3_SYS) | $2.10 | $1.80 | $1.40 |
| `J1` | 1 | `12401832E402A` | Amphenol | `609-5253-1-ND` | USB 3.2 Gen 2x2 Type-C 24-pin Receptacle | $1.95 | $1.72 | $1.48 |
| `U6` | 1 | `TPS259630DDAR` | Texas Instruments | `296-TPS259630DDARCT-ND` | 5V 3.2A USB-C Input eFuse with OVP & Reverse Blocking | $1.65 | $1.45 | $1.18 |
| `C50, C51, C52, C53, C54, C55, C56, C57, C58, C59` | 10 | `GRM188R61A226ME15D` | Murata | `490-10474-1-ND` | USB-C VBUS Input Bulk | $1.20 | $0.90 | $0.60 |
| `U12` | 1 | `TPS3808G01DBVR` | Texas Instruments | `296-17556-1-ND` | Precision Power-Good Reset Supervisor (200ms Delay) | $1.18 | $1.02 | $0.85 |
| `U8` | 1 | `TPS62825DMQR` | Texas Instruments | `595-TPS62825DMQR` | Synchronous Buck Converter (+2V5_AUX) | $1.15 | $1.02 | $0.84 |
| `Y1` | 1 | `ABM8G-24.000MHZ-18-D2Y-T` | Abracon | `535-10644-1-ND` | 24.000 MHz +/-10ppm 18pF Crystal for FX20 USB PLL | $0.78 | $0.65 | $0.52 |
| `FB1, FB2, FB3, FB4, FB5` | 5 | `BLM18PG121SN1D` | Murata | `490-1044-1-ND` | SFP+ VccT SFF-8431 Pi-Filter | $0.70 | $0.55 | $0.40 |
| `LED1, LED3` | 2 | `LTST-C190KGKT` | Lite-On | `160-1431-1-ND` | Status LED (PWR Green) | $0.44 | $0.36 | $0.28 |
| `R3, R4, R5, R6, R7, R8` | 6 | `RC0402FR-074K7L` | Yageo | `311-RC0402FR-074K7L-ND` | SFP+ I2C SCL Pull-Up | $0.24 | $0.18 | $0.12 |
| `LED4` | 1 | `LTST-C190KFKT` | Lite-On | `160-1434-1-ND` | Status LED (ACT/LOS Amb) | $0.22 | $0.18 | $0.14 |
| `LED2` | 1 | `LTST-C190TBKT` | Lite-On | `160-1432-1-ND` | Status LED (USB20G Blue) | $0.22 | $0.18 | $0.14 |
| `R_LED1, R_LED2, R_LED3, R_LED4` | 4 | `RC0402FR-07330RL` | Yageo | `311-330LRCT-ND` | LED Current Limiter (PWR Green) | $0.16 | $0.12 | $0.08 |
| `C1, C2` | 2 | `GRM1555C1H220JA01D` | Murata | `490-1412-1-ND` | 24MHz Crystal Load Capacitor | $0.10 | $0.08 | $0.04 |
| `R10, R11` | 2 | `RC0402FR-0710KL` | Yageo | `311-RC0402FR-0710KL-ND` | System Reset Pull-Up | $0.08 | $0.06 | $0.04 |
| `R1, R2` | 2 | `RC0402FR-075K1L` | Yageo | `311-RC0402FR-075K1L-ND` | USB-C CC1 Rd Pull-Down | $0.08 | $0.06 | $0.04 |
| `R9` | 1 | `RC0402FR-071K5L` | Yageo | `311-RC0402FR-071K5L-ND` | IEEE 802.3 Clause 45 MDIO Pull-Up | $0.04 | $0.03 | $0.02 |
| `R12` | 1 | `RC0402FR-07499RL` | Yageo | `311-RC0402FR-07499RL-ND` | eFuse 3.2A Current Limit Set | $0.04 | $0.03 | $0.02 |
| **TOTAL COMPONENTS** | **118** | | | | | **$255.37** | **$228.75** | **$198.27** |
