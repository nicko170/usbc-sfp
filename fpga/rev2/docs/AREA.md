# Area and timing — GW5AT-LV15MG132C1/I0 (15,120 logic, 35 BSRAM)

Budget: ≤ 13,500 logic, ≤ 35 BSRAM after Gowin P&R, every clock meeting its constraint.
Measurement: Gowin 1.9.12.04 synthesis + P&R of `ncm_bridge.py` (product top), `tools/gowin_budget.py`
(totals, fmax/slack per clock), `tools/vg_attrib.py` (per-block attribution on the synthesized
netlist: cells named after the Migen signals they drive, anonymous cells follow their fanout).

## History (full product datapath)

| Step | Logic | BSRAM | Notes |
|---|---|---|---|
| Gate-2 spike: upstream cdc_ncm (32-bit) + LiteEth MAC/XGMII/PCS, USB core 64-bit @62.5 MHz | 15,634 (pre-map, RP0006) | ~27 est. | does not map; 32-bit NCM caps at 2 Gb/s |
| Own CDC-NCM + 10GBASE-R frame engines (64-bit), forked 8b/10b checker | 14,921 syn | 30 | 64-bit end to end (−400 from the checker fork) |
| USB core `link_words=1` @125 MHz (no PIPE CDC/word pairs; 32-bit CRCs/endpoints), CDC depth 16 | 11,556 syn / 11,540 P&R | 22 / 23 | −3.4k |
| + UARTBone + C4 CSRs + counters + lane select + LEDs + runtime serial | 13,030 syn / 12,978 P&R | 23 | |
| + timing work (pipelining, registered control/event paths, crc32 non-cascade), DPP prefetch / descriptor FIFOs in BSRAM | 13,202 P&R | 31 | sys 120.25 MHz (b4) |
| + TX framer compares split, events registered; P&R place_option 3 / route_option 2 (gate) | 13,414 P&R | 31 | all clocks met (b5a) |
| + GET_NTB_INPUT_SIZE readback, TX framer two-stage block output + registered FSM flags, RX CRC input mux registered, registered CSR bridge, link HP sequence match registered (t4) | 13,366 P&R | 31 | all clocks met on p2r2 and p3r2, thin margins (docs/TIMING.md) |
| (tried, reverted) 32-bit skid buffer before Bulk IN / link reset registered | +700 each | | sys 112-113 MHz |
| Timing round 2 (docs/TIMING.md): link RX DPP CRC-32 residue check (one equation set, RX CRC 585 → ~220), TX DPP CRC-32 retimed (4-byte loop), registered dispatch/arbitration/ready paths in the usb3_pipe link/protocol/endpoints (srcpatches), NCM/eth pipeline registers; P&R target 1.04 x | **13,116 P&R** (12,850-13,120 across rebuilds) | **31** | every clock ≥ 3 % (130 MHz sys, ≥ 167.6 MHz eth) on all 5 sweep option sets |
| cdc_ncm kernel harness fixes (Bulk OUT link reset, RX ring pointers, per-board iMACAddress with bit-level ep0 ROM patching, bus-powered) | **13,148 P&R** (10G), 10,993 (1G) | **31** | sweep 25/25 (docs/TIMING.md round 3) |

Current timing and the P&R sweep: docs/TIMING.md. 1000BASE-X image: docs/1000BASEX.md (11,495 logic).

## Gate result (b5a, `ncm_bridge.py` defaults, Gowin 1.9.12.04)

`tools/gowin_budget.py`: exit 0. Logic 13,414 / 15,120 (11,864 LUT, 1,238 ALU, 52 SSRAM), 6,574
registers, BSRAM 31 / 35.

| Clock | Constraint | Fmax | Setup slack | Hold slack |
|---|---|---|---|---|
| sys (USB core, NCM, CSRs) | 125.000 MHz | 125.283 MHz | +0.018 ns | +0.165 ns |
| eth_tx (GTR12 lane 2 TX) | 161.134 MHz | 161.454 MHz | +0.012 ns | +1.219 ns |
| eth_rx (lane 2 recovered) | 161.134 MHz | 163.579 MHz | +0.093 ns | +0.199 ns |
| tx (USB GTR12 TX) | 125.000 MHz | 172.490 MHz | +2.203 ns | +0.179 ns |
| rx (USB recovered) | 125.000 MHz | 170.628 MHz | +2.139 ns | +0.173 ns |
| clk_fabric | 25 MHz | 437.9 MHz | | |

Margins are thin (P&R option sensitive: place_option 4 gives sys 120.4 MHz on the same netlist);
headroom 86 logic / 4 BSRAM.

## Per block (b4 P&R netlist, vg_attrib, logic)

| Block | Logic |
|---|---|
| NTB TX framer (parser, 2-pass FCS 64-bit, block former) | 1,357 |
| USB3 PHY (PIPE, LTSSM, framing) | 1,163 |
| LiteEth GTR12 PMA (66/64 gearboxes) | 1,086 |
| USB link layer CRC-32 (RX + TX, 32-bit) | 1,025 |
| GW5 SerDes RX datapath (SKP removal, word align, 8b/10b check) | 746 |
| RX framer (block decode, FCS residue check, ring writer) | 645 |
| NCM IN builder | 425 |
| link TX/DPP/LC/HP/CRC16 | ~935 |
| UARTBone + CSR banks + counters | ~700 |
| lane selector | 91 |

Remaining notable items (if more room is needed): EP3 notification Bulk IN (generic endpoint),
counters (one adder per counter), gearboxes (near-minimal for 35/66 positions).

## Knobs (`NCMBridgeConfig`, rev A values)

`link_words=1` (sys 125 MHz), `max_burst=4`, `bank_words=1024` (2 × 8 KB NTB OUT banks,
dwNtbOutMaxSize 8192), `ring_words=2048` (16 KB RX ring), `ntb_in_max=16384`, `max_datagrams=15`,
`crc32_cascade=False`, `lane_select=True`; Gowin `place_option=3`, `route_option=2`.
Fallback knobs kept: `link_words=2` (64-bit @62.5 MHz: +3.4k logic), `sys_mhz` (link_words=1 with
pipe_cd below 125 MHz: measured worse, 97.8 MHz at 100 MHz target).

## Overlays/forks of upstream (third_party untouched)

`ip/usb3_overlay.py`: RX 8b/10b checker fork (`ip/usb3_coding.py`), LinkWordsCDC TX FIFO depth 16,
DPPReader prefetch FIFO in block RAM (`ip/usb3_dpp.py`). LiteEth: GW5 PMA device check bypass and
lane merged into the USB quad instance (`ncm_bridge.gw5at15_liteeth`, `merge_liteeth_lane_into_quad`).
Upstream suites re-run with the overlays: `make upstream`.
