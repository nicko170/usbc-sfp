# Timing robustness — GW5AT-LV15MG132C1/I0, Gowin 1.9.12.04

Clocks: `sys` 125 MHz (USB 3.2 Gen 1 PIPE/link/protocol/NCM, 32-bit, `link_words=1`), `eth_tx` /
`eth_rx` 161.13 MHz (10GBASE-R 64-bit), `tx`/`rx` 125 MHz (GTR12 USB lane clocks).

## Method

- **Robust margin** (`tools/gowin_budget.py check_margin`, `--margin`): every clock needs setup slack
  ≥ 0.3 ns **or** fmax ≥ 1.03 × constraint (sys ≥ 128.75 MHz, eth ≥ 165.97 MHz).
- **Sweep** (`tools/gowin_sweep.py`, `make sweep`): Gowin P&R has no seed and is deterministic for a
  given netlist and option set (identical reports on reruns), so the run-to-run variation comes
  from the placer/router algorithms: `place_option` 0–4, `route_option` 0–2. The sweep runs the
  product netlist under `SWEEP_SETS` (default `p3r2,p3r1,p3r0,p2r2,p4r2`: the build's `p3r2`,
  its router variants and the two other timing-driven placers), at most 3 concurrent
  `gw_sh`, and fails if any run misses the budget or the robust margin. `make check` runs it.
- **Path analysis** (`tools/timing_paths.py GATEWARE_DIR --clock sys_clk --group`): the sweep
  requests the worst 300 distinct-endpoint setup paths per clock (`report_timing` in the SDC);
  grouped by start/end block.
- Levers tried that do not help on this design: synthesis retiming (already on by default:
  identical results), P&R over-constraint (`--overconstrain 1.04`: every placer got worse, p3r2
  125.3 → 121.9 MHz), `place_option 0/1` (not timing driven enough: sys 80.7 / 114.2 MHz).
- Area is the first-order timing lever: at ~89 % of the device the placement spreads, and route
  delay is 55–65 % of the critical paths. A 32-bit skid buffer between the NCM IN builder and the
  Bulk IN endpoint cost **+700 logic** in Gowin synthesis (it defeats an optimization across the
  endpoint FIFO) and dropped sys to 112–113 MHz on every placer: removed.

## Changes (this round)

| Change | Where | Effect |
|---|---|---|
| HP sequence match registered with the last header word | `ip/usb3_srcpatch.py` (link) | removes the rx_seq compare carry chain at the head of hp_accept → dpp_new → CRC-32/timers (worst sys family) |
| Registered Wishbone → CSR bridge | `ip/csr_regs.RegisteredCSRBridge` | CSR decode fan-out behind the UARTBone address |
| TX framer: two-stage block output (kind + data registered), FSM decisions on registered flags (signature, block length, NDP end, entry end/zero, P1 last word, FCS window load) | `ip/eth10g.py NTBTXFramer` | eth_tx: FSM-state decode fan-out (98) and compare chains off the state/next-state paths |
| RX framer: T-block shift mux registered with the input stage | `ip/eth10g.py RXFramer` | one LUT level off the CRC-64 residue path |
| Events registered before their pulse synchronizers | `ip/datapath10g.Events` | eth_rx ok/FCS decode → toggle |
| (tried, reverted) Link reset registered; U0 registered | `ip/usb3_srcpatch.py` | reset: +700 logic in synthesis, sys 113 MHz; U0: breaks upstream recovery/bulk/LPM suites |
| (tried, reverted) 32-bit skid buffer before the Bulk IN endpoint | `ip/datapath10g.py` | +700 logic, sys 112-113 MHz |
| (tried, reverted) one shared control-endpoint ROM intercept | `ip/csr_regs.patch_ep0_rom` | +31 logic, p2r2 sys 118.3 / p4r2 107.5 MHz (P&R chaos) |

## Results (product netlist e053141, 13,366 logic / 31 BSRAM; MHz and setup slack in ns)

| Options | sys (125) | eth_tx (161.13) | eth_rx (161.13) | tx / rx (125) | Gate (slack >= 0) | Robust margin |
|---|---|---|---|---|---|---|
| p3r2 (build default) | 125.1 (+0.009) | 162.7 (+0.061) | 163.7 (+0.097) | 166.0 / 165.3 | pass | **fail** (sys +0.1 %) |
| p3r1 | 125.1 (+0.004) | 162.6 (+0.057) | 163.2 (+0.078) | 180.8 / 187.9 | pass | fail |
| p3r0 | 125.0 (+0.000) | 162.9 (+0.069) | 161.4 (+0.009) | 174.3 / 189.1 | pass | fail |
| p2r2 | 126.0 (+0.065) | 161.5 (+0.012) | 162.2 (+0.040) | 160.3 / 168.0 | pass | fail |
| p4r2 | 113.2 (-0.83) | 148.1 (-0.55) | 142.6 (-0.81) | 151.8 / 143.0 | **fail** | fail |

Before this round (b5a netlist, 13,414 logic): p3r2 125.3 / 161.5 / 163.6, p3r1 125.1 / 162.1 / 161.6,
p2r2 122.0 / 156.4 / 157.8 (fail), p4r2 120.4 / 153.7 / 155.0 (fail), p1r1 114.2, p0r0 80.7.

**Status: the robust target is not met.** Timing closes on every place_option 2/3 run (4 of 5 sweep
runs, was 2 of 4), but with near-zero sys margin; place_option 4 fails. `make sweep` (part of
`make check`) fails until this is fixed.

Why, and what it takes:
- The sys margin is set by the upstream USB core at 125 MHz (`link_words=1`): the remaining worst
  families are usb3_pipe protocol layer -> link TX/DPP, PHY LTSSM state decodes -> link timers /
  TX push / endpoint control, Bulk IN/OUT endpoint window/ERDY/NRDY logic, link CRC-32 -> link TX.
  The 1000BASE-X image (11,495 logic, 76 % of the device) closes sys at 125.01 MHz too: it is not
  only the fill level, these paths are ~8 ns of logic+routing on this fabric.
- Gowin's results are chaotic at this fill: a one-register change moves the same option set by
  ±5-14 %, so a single good run is luck. Margin needs either (a) pipelining in the usb3_pipe
  link/protocol/endpoint layers (each change must keep the upstream suites green: registering U0
  did not), or (b) ~1k logic less (USB link CRC-32 with one equation set + residue check instead
  of four byte-count equation sets per direction: ~-600; counters on one shared adder: ~-100).
