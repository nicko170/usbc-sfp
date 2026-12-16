# Gate 2 area spike — findings (2026-12-16)

Target part GW5AT-LV15MG132C1/I0: 15,120 logic (LUT4+ALU), 35 BSRAM. Budget: ≤ 13,500 logic (90%), ≤ 35 BSRAM after P&R, timing met.

## Result: FAIL as of spike end — 15,634 logic (103%), ~27 BSRAM (estimate; P&R refused)

Per-block (Gowin synthesis on GW5AT-15; SSRAM block counts as 6 logic):

| Block | Baseline logic/BSRAM | After spike |
|---|---|---|
| USB SerDes + PHY | 4,658 / 6 | same |
| USB device core | 6,921 / 12 | ≈6.5k / 8 |
| NCM function | 594 / 11 | ≈480 / 6 |
| LiteEth 10G PHY | 2,782 / 0 | same |
| LiteEth MAC | 2,979 / 12 | 1,271 / 12 |
| Extra FIFOs + 32↔64 converters | 9 BSRAM | removed |
| Full | 24,717 / ~48 | 15,634 / ~27 |

Biggest remaining: USB link layer @64-bit = 5,118 (one 64-bit CRC32 = 982), 10G PCS 1,470, gearboxes 632 + 472. 168 SSRAMs remain (upstream small FIFOs). opt_goal=area and removing the CSR bus: no gain.

Changes made in spike (in `fpga/rev2/ncm_bridge.py`): bulk EP max burst 4, 8 KB NTB buffer, removed redundant frame FIFOs, MAC 32-bit with CRC/padding in sys domain (−1.7k), upstream `crc32_cascade` (−0.4k). LiteEth GW5AST-138-only device check bypassed by monkeypatch; LiteEth lane merged into the single quad/CSR.

Throughput ceiling of upstream `usb3_core/cdc_ncm.py`: 32-bit, parser one word / 2 cycles → ~1 Gb/s host→wire, ~2 Gb/s wire→host; one datagram per IN NTB; ignores alt-setting changes; speed field 32-bit (`cdc_ecm.py:167`).

Orientation: upstream 2-lane = +2,715 logic and 36/35 BSRAM (fails); lane-select prototype = +11 logic, 32/35 BSRAM, timing met. To finish: e-idle register address by select, idle unused TX, PHY reset on select change, lane-1 5G quad CSR.

Gen1 loopback (`make bitstream`): 10,901 logic, 32/35 BSRAM, timing met (125 MHz PIPE clock closes at 125.99 MHz — thin).

LiteEth GW5 10GBASE-R runs the lane CPLL from 125 MHz REFCLK0 → one 125 MHz oscillator serves USB + SFP+.

## Owner decision (2026-12-16)
"Stick to the cheaper board and we trim as much fat as we can and rewrite everything we can to land it. We are too close to give up on it now." → GW5AT-15 stays; rewriting upstream blocks is in scope.
