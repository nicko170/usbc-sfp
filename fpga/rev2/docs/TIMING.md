# Timing robustness — GW5AT-LV15MG132C1/I0, Gowin 1.9.12.04

Clocks: `sys` 125 MHz (USB 3.2 Gen 1 PIPE/link/protocol/NCM, 32-bit, `link_words=1`), `eth_tx` /
`eth_rx` 161.13 MHz (10GBASE-R 64-bit), `tx`/`rx` 125 MHz (GTR12 USB lane clocks).

## Method

- **Robust margin** (`tools/gowin_budget.py check_margin`, `--margin`): every clock needs setup slack
  ≥ 0.3 ns **or** fmax ≥ 1.03 × constraint (sys ≥ 128.75 MHz, eth ≥ 165.97 MHz).
- **Sweep** (`tools/gowin_sweep.py`, `make sweep`): Gowin P&R has no seed and is deterministic for a
  given netlist and option set (identical reports on reruns), so the run-to-run variation comes
  from the placer/router algorithms: `place_option` 0–4, `route_option` 0–2. The sweep runs the
  product netlist under `SWEEP_SETS` (default `p3r2,p3r1,p3r0,p2r2,p4r2,p2r1`: the build's
  `p3r2` and its neighbours), at most 3 concurrent `gw_sh`, and fails if any run misses the
  budget or the robust margin. `make check` runs it.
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
| U0 / link reset registered in the link layer | `ip/usb3_srcpatch.py` (link) | LTSSM state decodes (fan-out ~65, 3.5 ns of routing) off the timer/ready/TX paths |
| Registered Wishbone → CSR bridge | `ip/csr_regs.RegisteredCSRBridge` | CSR decode fan-out behind the UARTBone address |
| TX framer: two-stage block output (kind + data registered), FSM decisions on registered flags (signature, block length, NDP end, entry end/zero, P1 last word, FCS window load) | `ip/eth10g.py NTBTXFramer` | eth_tx: FSM-state decode fan-out (98) and compare chains off the state/next-state paths |
| RX framer: T-block shift mux registered with the input stage | `ip/eth10g.py RXFramer` | one LUT level off the CRC-64 residue path |
| Events registered before their pulse synchronizers | `ip/datapath10g.Events` | eth_rx ok/FCS decode → toggle |
| One shared control-endpoint ROM intercept (serial + GET_NTB_INPUT_SIZE) | `ip/csr_regs.patch_ep0_rom` | one address register / Case |

## Results

(filled from `make sweep`, see below)
