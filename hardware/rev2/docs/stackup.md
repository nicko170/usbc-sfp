# Stackup and impedance — JLC06161H-3313 (6 layers, 1.6 mm)

Source of the stackup: https://jlcpcb.com/impedance ("6-Layer Impedance Control Stackup",
item 2 "JLC06161H-3313"), accessed 2026-12-16. Outer copper 1 oz, inner 0.5 oz.

| Layer | KiCad | Use | Material | Thickness (mm) | Er |
|---|---|---|---|---|---|
| L1 | F.Cu | signal (HS pairs, part) | copper | 0.035 | |
| | | | prepreg 3313 x1 | 0.0994 | 4.1 |
| L2 | In1.Cu | GND (solid) | copper | 0.0152 | |
| | | | core | 0.55 | 4.6 |
| L3 | In2.Cu | signal + GND fill | copper | 0.0152 | |
| | | | prepreg 2116 x1 | 0.1088 | 4.16 |
| L4 | In3.Cu | power splits + GND fill | copper | 0.0152 | |
| | | | core | 0.55 | 4.6 |
| L5 | In4.Cu | GND (solid) | copper | 0.0152 | |
| | | | prepreg 3313 x1 | 0.0994 | 4.1 |
| L6 | B.Cu | signal (HS pairs, part) + GND fill | copper | 0.035 | |

Dielectric constants from the same page: prepreg 7628 4.4, 3313 4.1, 1080 3.91, 2116 4.16; core 4.6.
Solder mask (page and calculator config): C1 (above substrate) 1.0 mil, C2 (above trace) 0.6 mil,
C3 (between traces) 1.0 mil, CEr 3.8. (The static page lists 1.2/0.6/1.2 mil; the calculator's own
`impedance-config/coverlay/list` for outer 1 oz uses 1.0/0.6/1.0, which is what it computes with.)
Trace: T1 = 1.6 mil, W2 = W1 − 0.5 mil (calculator `copper-trace-width/list`, outer, 1 oz).

## Calculator results

All values are outputs of the JLCPCB impedance calculator (https://jlcpcb.com/pcb-impedance-calculator,
Polar SI9000 backend), queried headless on 2026-12-16 with `scripts/jlc_impedance.py`
(models `CoatedMicrostrip1B`, `DiffEdgeCoupledCoatedMicrostrip1B` with `dCalculateMode=3` = differential,
and the `Surface…` uncoated variants). Inputs: H1 = 0.0994 mm (3.913 mil), Er1 = 4.1, T1 = 1.6 mil.

| Class | Target | W (mm) | S (mm) | Z JLC, coated | Z JLC, uncoated | Wadell (uncoated) |
|---|---|---|---|---|---|---|
| USB_SS (USB 3.2 Gen1 SS) | 90 Ω diff | 0.140 | 0.150 | 90.38 | 97.78 | 99.0 |
| USB2 | 90 Ω diff | 0.140 | 0.150 | 90.38 | 97.78 | 99.0 |
| SFP_HS (SFF-8431 100 Ω) | 100 Ω diff | 0.125 | 0.200 | 99.56 | 107.37 | 109.6 |
| REFCLK (LVDS) | 100 Ω diff | 0.125 | 0.200 | 99.56 | 107.37 | 109.6 |
| SE50 | 50 Ω | 0.155 | — | 50.27 | 53.31 | 53.0 |

The board is built with solder mask over the pairs, so the coated value is the design value.
The independent Wadell closed form has no mask term; it is checked against the uncoated calculator
result for the same geometry (tests/test_impedance.py), and the mask factor (0.92–0.93) is checked to be
plausible.

The HS pairs are not all on L1: they run on both outer layers, L1 over the solid L2 GND and L6 over the solid
L5 GND. The two microstrips are the same structure (1 oz outer copper on one 3313 prepreg, H = 0.0994 mm, to a
solid GND plane), so the same W / S and the calculator results above apply to both. Measured on the routed board
(2026-12-17, pair track length per layer): USB SS, SFP TD/RD and the lane-3 test pairs 124 mm on L1 and 158 mm
on L6 - more than half on L6 (e.g. USB_SS_B_RX 15.5 mm L1 / 40.7 mm L6, SFP_TD 5.0 / 21.6 mm). Exceptions, not
covered by the microstrip numbers above: REFCLK1 runs 38.5 mm on L3 (In2.Cu, stripline between L2 GND and the
L4 power/GND layer) and 6.0 mm on L4; USB 2.0 D+/D- (90 ohm, a few MHz edge content) uses L3/L4 and L6. Reproduce
the impedance with `python3 -I scripts/jlc_impedance.py 0.14 0.15` (prints W, S, Z).
