# Power tree — OpenSFP-USB rev2

Generated numbers live in `scripts/power_budget.py` (run it for the table); the sheet is
`sch/sheets/power.py`; tests are `tests/test_power.py`. This page records the datasheet pass.

## Topology

```
VBUS ─┬─ B5819W ─ VBUS_AON ─ XC6206P332MR (3V3_AON_REG) ─0R─ 3V3_AON ─ RP2040, boot flash, PG pull-up
      └─ TPS22918 #1 (ON = VBUS, CT 1 nF soft start) ─ VBUS_SW
           ├─ TLV62569P #1  EN=PWR_EN_AUX   3V3_REG  ─0R─ 3V3 ─ VCCX, VCCIO1-4, config flash, oscillators,
           │                                                    TPS7A2018 (1V8_SDS), TPS22918 #2 (SFP)
           ├─ TLV62569P #2  EN=PWR_EN_AUX   1V8_REG  ─0R─ 1V8 ─ VCCLDO, VDDXM (FB), VEFUSE (DNP 0R),
           │                                                    TLV75801 0V9_AQ, TPS7A2009 0V9_TQ, TLV75801 1V2
           └─ TLV62569P #3  EN=PWR_EN_CORE  0V9_CORE_REG ─0R─ 0V9_CORE ─ VCC x8, VDDAM (FB)
3V3 ─ TPS7A2018 (EN = IN)          1V8_SDS_REG ─0R─ 1V8_SDS ─ VDDHAQ0 x2
1V8 ─ TLV75801 (EN = PWR_EN_CORE)  0V9_AQ_REG  ─0R─ 0V9_AQ  ─ VDDAQ0 x4
1V8 ─ TPS7A2009 (EN = PWR_EN_CORE) 0V9_TQ_REG  ─0R─ 0V9_TQ  ─ VDDTQ0
1V8 ─ TLV75801 (EN = PWR_EN_CORE)  1V2_REG     ─0R─ 1V2 ─FB─ VDD12M
3V3 ─ TPS22918 #2 (ON = PWR_EN_SFP) ─ 3V3_SFP ─ SFF-8431 filter x2 ─ 3V3_SFP_T / 3V3_SFP_R   (sheet sfp)
```

PWR_PG = wired-AND of the three TLV62569P PG pins (open drain, 10 k to 3V3_AON). PG is low while a
converter is disabled (TLV62569 Table 1 "PG Pin Logic"), so PWR_PG goes high only after both
PWR_EN_AUX and PWR_EN_CORE are on and all three bucks are in regulation (VFB ≥ 95 %).
The LDOs have no PG pin (TPS7A20/TLV758P in DBV); they are fed from monitored buck rails.

## Changes from the plan's topology (datasheet pass)

1. **0V9_AQ / 0V9_TQ / 1V2 are fed from 1V8, not 1V2.** TPS7A20 needs VIN ≥ 1.6 V (SBVS338H 5.3) and
   TLV758P VIN ≥ 1.5 V (5.3). Neither can run from 1.2 V. The second buck now makes 1V8 (VCCLDO, VDDXM,
   LDO inputs); 1V8_SDS stays a low-noise TPS7A2018 from 3V3 (UG984 Table 2-3); 1V2 (VDD12M, MIPI LP) is a
   TLV75801 from 1V8.
2. **Bucks are TLV62569P (DDC, with PG)**, not TLV62569DBV (no PG pin), so PWR_PG exists in hardware.
3. **VBUS inrush limiter.** USB 2.0 sec 7.2.4.1 limits capacitance directly on VBUS to 10 µF. Buck input
   capacitors sit behind TPS22918 #1 (ON tied to VBUS, CT = 1 nF → tR 2.54 ms at 5 V). Directly on VBUS:
   1 µF + 100 nF (connector), 1 µF (switch CIN), 4.7 µF (AON, behind the diode) = 6.8 µF.
4. **SFF-8431 filter is 4.7 µH**, per SFF-8431 rev 4.1 Fig. 56 (0.1 µF ‖ 4.7 µH ‖ 22 µF + damping, sum of
   ESR 0.5 Ω; 0.1 µF at the connector), not the plan's 1 µH.
5. **No VBUS sense divider** (firmware track needs GPIO28 for USB_LANE_SEL; ledger ruling).

## Datasheet values used

| Item | Value | Source |
|---|---|---|
| TLV62569 VFB | 0.588 / 0.6 / 0.612 V | TI SLVSDG1C 6.5 Electrical Characteristics |
| TLV62569 L, COUT, CIN | 2.2 µH; 10–47 µF; ≥ 4.7 µF | SLVSDG1C 8.2 (typical application, output capacitor 10–47 µF) |
| TLV62569P tSS | 900 µs | SLVSDG1C 6.5 (PDDC) |
| TLV62569 R2 | ≤ 200 kΩ | SLVSDG1C 8.2.2.2 |
| TPS7A20 VIN min, VDO, RθJA, tSTR | 1.6 V; 205 mV (1.8 V, 300 mA, DBV), 690 mV (0.9 V, 300 mA); 187.1 °C/W; 750 µs | TI SBVS338H 5.3, 5.5, 5.4, 5.6 |
| TLV758P VFB, VIN min, RθJA, tSTR | 0.55 V; 1.5 V; 176.9 °C/W; 500 µs | TI TLV758P 5.5, 5.3, 5.4 |
| XC6206P33 Vdif, Pd | 680 mV max at 100 mA; 250 mW (SOT-23) | Torex XC6206 electrical characteristics chart E-5; absolute max |
| B5819W VF | ≈ 0.3 V at 50 mA | JCET B5817W-B5819W forward characteristics |
| TPS22918 tR | 2540 µs (5 V), 1680 µs (3.3 V), CT 1 nF | TI TPS22918 6.6 |
| TPS22918 CIN | 1 µF | TI TPS22918 6.3 |
| SFF-8431 hot plug | 400 mA instantaneous, 330 mA sustained (> 50 µs), per VccT/VccR; 1.5 W Level II | SFF-8431 rev 4.1 Table 8 |
| GW5AT-15 ranges | VCC 0.87–1.03, VCCX 1.71–3.465 (≥ 3.0 for internal diff termination), VCCLDO 1.14–2.75, VDDHAQ 1.71–1.89, VDDAQ/VDDTQ 0.87–1.03, VDDAM 0.855–1.08, VDDXM 1.71–3.465, VDD12M 1.14–1.32, VEFUSE 1.62–1.98 | Gowin UG1224E 1.2.1E "Power" |
| Ramp rate | ≤ 15 mV/µs (VCC ≥ 0.1, VCCLDO ≥ 0.09, VCCX ≥ 0.005, VCCIO ≥ 0.06 mV/µs) | Gowin UG984 Table 2-2 |
| Static current | ICC 40 mA, ICCX 4.8 mA (1.8 V), ICCIO 5 mA | Gowin DS981 Table 3-24 |
| CO53D6 supply | 100 mA max | HCI CO53D6 datasheet |
| SX3M25 supply | ≤ 10 mA (< 40 MHz) | SCTF SX3M datasheet p.1 |

**Unused MIPI rails.** Neither UG984 nor UG1224 says VDDAM/VDDXM/VDD12M may be grounded when MIPI is unused
(UG1224 only allows that for VEFUSE). They are powered: VDDAM from 0V9_CORE, VDDXM from 1V8 and VDD12M from
1V2, each through a 600 Ω bead (UG984 Fig. 2-1/2-2, Table 2-3 "combine with ferrite isolation").

**FPGA current is an estimate** (spec sec 5: FPGA 0.6–1.0 W): DS981 static plus a dynamic core allowance
(300 mA typ / 600 mA max at 0.9 V) and 0.4 W for the transceivers split VDDAQ 200 mA, VDDTQ 100 mA,
VDDHAQ 70 mA. Re-run with the Gowin Power Analyzer on Plan 01's final P&R before order.

## Budget (from `power_budget.py`)

| Case | VBUS current at 4.75 V |
|---|---|
| typical: FPGA typ + 1.0 W SR optic | ≈ 626 mA (≤ 900 mA default USB) |
| worst: FPGA max + 1.5 W optic | ≈ 1027 mA (≤ 1.5 A) |

**Policy (Plan 03 firmware):** the RP2040 refuses to enable a module whose SFF-8472 power class is
above 1.0 W unless CC advertises ≥ 1.5 A, and refuses anything above 1.5 W outright (spec sec 5).

## Sequencing (C3)

1. VBUS present → TPS22918 #1 soft-starts VBUS_SW; XC6206 brings up 3V3_AON; RP2040 boots.
   PWR_EN_AUX/PWR_EN_CORE have 100 k pull-downs so the FPGA rails stay off meanwhile.
2. PWR_EN_AUX → 3V3 (VCCX, VCCIO) and 1V8 (VCCLDO) ramp (900 µs soft start); 1V8_SDS follows 3V3.
3. PWR_EN_CORE → 0V9_CORE, 0V9_AQ, 0V9_TQ, 1V2. VCCX before VCC (UG984 2.3).
4. RP2040 waits for PWR_PG, then releases FPGA_RECONFIG_N (held ≥ 1 ms after power is stable, UG984 3.1).

Ramp rates (V / start-up time): 3V3 3.7, 1V8 2.0, 0V9 1.1, 1V8_SDS 2.4, 0V9_AQ 1.9, 0V9_TQ 1.9,
1V2 2.4 mV/µs — all within 0.1–15 mV/µs.

## SFP hot plug (Review Focus 2)

- Switch ramp: 22.2 µF per rail × (0.8 × 3.3 V / 1680 µs) = 35 mA; + 330 mA module sustained peak
  = 365 mA ≤ 400 mA instantaneous (SFF-8431 Table 8).
- Bulk energy: 2 × 330 mA at 3.3 V for 50 µs drawn from 50 µF on VBUS_SW starting at 4.2 V
  (4.4 V − 0.2 V cable) leaves VBUS_SW ≈ 3.7 V; 3V3_AON then stays ≥ 2.7 V (W25Q128JV VCC min) and the
  RP2040 (IOVDD ≥ 1.62 V) does not reset. The B5819W stops the AON hold-up cap feeding the load.
- Static: VBUS 4.4 − 0.2 cable − 0.33 diode = 3.87 V into the XC6206; at 80 mA its dropout is ≤ 0.55 V,
  so 3V3_AON ≥ 3.3 V (≥ 3.0 V required).

## Decoupling at the BGA (sheet `power`, `BGA_DECOUPLING`)

UG984 Fig. 2-1: each voltage gets its own filter (bead + ceramic, ±10 %). Per ball one 100 nF 0402,
plus bulk per group:

| Group | Balls | 100 nF | Bulk |
|---|---|---|---|
| VCC (0V9_CORE) | 8 | 8 | 2 × 10 µF |
| VDDAQ0 (0V9_AQ) | 4 | 4 | 10 µF |
| VDDTQ0 (0V9_TQ) | 1 | 1 | 10 µF |
| VDDHAQ0 (1V8_SDS) | 2 | 2 | 10 µF |
| VCCX (3V3) | 3 | 3 | 10 µF |
| VCCIO1–4 (3V3) | 5 | 5 | 10 µF |
| VCCLDO (1V8) | 1 | 1 | 1 µF |
| VDD12M (1V2 via bead) | 1 | 1 | 1 µF |
| VDDAM (0V9_CORE via bead) | 2 | 2 | 1 µF |
| VDDXM (1V8 via bead) | 1 | 1 | 1 µF |
| VEFUSE | 1 | 1 | — |

Placement rule (Task 12): each 100 nF within 2 mm (via-to-ball path) of its ball, on the bottom side
under the BGA.

## Schematic review 2026-12-16 (applied)

| Item | Change | Evidence |
|---|---|---|
| Core/SerDes rails at the bottom of 0.87–1.03 V | 0V9_CORE 12k/20k → 0.96 V; 0V9_AQ 33k/47k → 0.936 V; U108 is now a TLV75801 with the same divider (0.936 V). R1 of all three is taken **after** the 0R link (remote sense); a 1k bridge across each link keeps the loop closed (≈ +3 %) if the link is lifted for bring-up | UG1224E Power table; Gowin DK runs 0.95 V; `test_feedback_dividers`, `test_power_sheet_netlist` |
| Core buck COUT | 2 × 22 µF | TLV62569 SLVSDG1C Table 4 (VOUT < 1.2 V) |
| 3V3 nominal | 45.3k/10k → 3.318 V (E24 Basic values only reach 3.327 V; 45.3k C26980 is Extended) | `power_budget.FEEDBACK` |
| 3V3 / 0V9_CORE isolation links | 0805 0R (C17477, 2 A) | `test_power_sheet_netlist` |
| VCCX / VCCIO feeds | own 600 Ω beads (GZ1608D601TF, 200 mA, Basic) from 3V3 → `3V3_VCCX`, `3V3_VCCIO`; BGA decaps moved behind them | UG984 2.4 Fig 2-1/2-2 |
| Shared config flash | RP2040-side series 33 → 100 Ω | see timing below |
| Flash/MSPI on AUX | flash VCC = 3V3 (TLV62569 #1, PWR_EN_AUX); MSPI balls K13/K14/L13/L14/M13/M14 are bank 2, VCCIO2 = 3V3_VCCIO ← 3V3 (AUX). With PWR_EN_CORE off the FPGA core is unpowered and its IO are hot-socket Hi-Z (DS981 Table 3-10) | pinout CSV bank column |

**SPI timing at 20 MHz through 100 Ω.** Load on each RP2040-driven line: flash input ≤ 6 pF (W25Q128JV
CIN), FPGA IO ≈ 5 pF (estimate, DS981 gives none for GW5AT-15), ~30 mm trace ≈ 3 pF → ≈ 14 pF.
τ = 100 Ω × 14 pF = 1.4 ns, 10–90 % = 3.1 ns. Read path: SCK edge delay 3.1 ns + flash tCLQV 6 ns
(W25Q128JV 9.6) + MISO through 100 Ω into the RP2040 pin (≈ 8 pF, τ 0.8 ns, 1.8 ns) ≈ 11 ns < 25 ns
(half period at 20 MHz), so 20 MHz holds with > 2× margin. Firmware may run up to 20 MHz; no drop needed.

**VBUS TVS (justified, kept SMF5.0A).** Every 5 V-standoff TVS has VBR ≥ 6.0 V (SMF5.0A: 6.4–7.0 V), so
none clamps below the 6 V absolute maximum of TPS22918/TLV62569 at surge current. The threat at a USB-C
receptacle is ESD (IEC 61000-4-2, ns) and hot-plug ringing, not 8/20 µs surge: the 220 Ω bead and
1 µF + 100 nF after the TVS, and TPS22918's own 2 kV HBM rating, take the residual ns pulse. A
"flat-clamp" part would only lower the clamp at tens of amps, which this port never sees.
