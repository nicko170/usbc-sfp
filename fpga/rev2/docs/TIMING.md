# Timing robustness — GW5AT-LV15MG132C1/I0, Gowin 1.9.12.04

Clocks: `sys` 125 MHz (USB 3.2 Gen 1 PIPE/link/protocol/NCM, 32-bit, `link_words=1`), `eth_tx` /
`eth_rx` 161.13 MHz (10GBASE-R 64-bit; 125 MHz in the 1G image), `tx`/`rx` 125 MHz (GTR12 USB lane
clocks).

## Method

- **Robust margin** (`tools/gowin_budget.py check_margin`, `--margin`): every clock needs setup slack
  ≥ 0.3 ns **or** fmax ≥ 1.03 × constraint (sys ≥ 128.75 MHz, eth ≥ 165.97 MHz), judged against the
  **nominal** clocks.
- **P&R target** (`tools/gowin_sweep.py PNR_OVERCONSTRAIN = 1.04`, written by `ncm_bridge.py` and
  `bringup.py`, `--overconstrain 1` to disable): the SDC given to Gowin P&R has the `sys`, `eth_tx`
  and `eth_rx` periods divided by 1.04 (sys 130 MHz, eth 167.6 MHz); `timing_nominal.json` next to
  it makes `gowin_budget` (and so `make product`, `make sweep`) report fmax/slack against the
  nominal clocks. Why: Gowin's timing-driven placer/router stops improving once the constraints
  are met. Every run of the product landed at +0.00 to +0.10 ns on its critical clocks, whatever
  the options (p3r2 with `max_fanout=64`: sys +0.017 / eth_tx +0.015 / eth_rx +0.003 ns;
  `replicate_resources=1`: +0.006 / +0.014 / +0.001 ns). The bring-up and 1G images did the same
  (+0.018, +0.001 ns). So margin at the nominal clock only shows up when P&R aims above it, and that
  only pays off once the RTL can reach the higher target. On the b5a netlist a 1.04 target made
  every placer worse (p3r2 121.9 MHz); on the round-2 netlist it gives 130 MHz on every option set.
  This is not a false path or a multicycle path: every path is still timed, just at 1.04 × the
  clock. The reported fmax is STA of the routed design.
- **Sweep** (`tools/gowin_sweep.py`, `make sweep`): Gowin P&R has no seed and gives the same result
  for the same netlist and option set, so run-to-run variation comes from the placer/router
  algorithms. `make sweep` builds the 10G product, the 1G image and the three bring-up images
  (`SWEEP_DESIGNS`) and runs each under `SWEEP_SETS` (default `p3r2,p3r1,p3r0,p2r2,p4r2`), in one
  pool of at most 3 concurrent `gw_sh`. It fails if any run misses its budget (13,500 logic; bring-up
  15,120) or the robust margin. `make check` runs it.
- **Path analysis** (`tools/timing_paths.py GATEWARE_DIR --group [--nodes]`): the sweep requests the
  worst 300 distinct-endpoint setup paths per clock. Slacks in `.tr` files are relative to the
  over-constrained P&R target.
- **No timing exceptions**: no false paths or multicycle paths were added. The candidates looked at
  (LTSSM status, link reset, Rx header buffer room, TX framer clock enable) are single-cycle by
  design. They were fixed by registering them exactly (computed from next-state values) instead.

## Changes (round 2, rev2/fpga 38d8c28..HEAD)

usb3_pipe changes are text patches applied at elaboration (`ip/usb3_srcpatch.py`), checked by
`make upstream` (12 link/protocol/bulk/control/recovery/LPM suites + 3 RX datapath suites, 99
tests) and `test/test_usb3_srcpatch.py`.

| Change | Where | Path removed / effect |
|---|---|---|
| Link TX words: PipeReady before the PipeValid (registered ready) | link | LTSSM `tx_ready` decode → PHY ready → link TX FSM → Protocol `tx_dpp` → endpoint DPP prefetch FIFOs |
| TX DPP CRC-32 retimed: computed on the words entering a link PipeValid (registered from the Protocol Layer), state loop on the 4-byte equations only, the 1-4-byte sets to the value register | link (`TXDPPCRC32`) | CRC-32 equations between the DPP words and the TX words / tail registers |
| RX DPP CRC-32 residue check: one 4-byte equation set through data + CRC, the DPPEND bytes masked, constant per length % 4 (`rx_crc_residues`, vs zlib), checked a cycle after the DPP end | link | RX CRC 585 → ~220 logic; byte-count mux off the RX CRC path |
| Selected Header Packet loaded on every TX IDLE cycle | link | credits/sequence/Link Command priority chain → enables of ~110 registers |
| Rx Header Buffers room registered, exactly (next FIFO level) | link | rx_buffer level → `hp_accept` → DPP expectation/rem compares |
| LTSSM U0/tx_ready/rx_ready/polling_idle/hot_reset registered from the LTSSM next state (cycle-exact; test checks against the FSM actions) | phy | state decode + fan-out off the link/U0/link reset paths |
| LTSSM Training Sequences requests (ts_tx_enable/tseq/ts1/ts2) to the PIPE registered from the next state (cycle-exact, same check) | phy | state decode at the head of the LTSSM loop (request → TS generator → SerDes ready → burst done → next state) |
| Endpoints Sequence Numbers reset registered (one cycle later; the next request to the endpoint follows the control transfer's Status response) | device | control request decode → every endpoint's sequence state |
| Header dispatch registered: endpoints get header/strobe/DPP status one cycle later, TP response from the registered header, dispatch when the responses FIFO level ≤ 2 | protocol | header decode → strobe → endpoint state (Bulk IN ACK, Bulk OUT decision, ep0) |
| TX Header Packet arbitration on a registered grant | protocol | priority chain of every source's valid → other endpoints' ready/ERDY state |
| Bulk IN send candidate in two registered stages (DPHs ≥ 3 cycles apart) | bulk | `ack_seq + snd_ptr − ack_ptr` adders → window compare → candidate |
| Bulk OUT ERDY condition/NumP registered (not in the cycle after a decision) | bulk | pointer differences → protocol TX arbitration / jobs FIFO |
| Bulk OUT reader: slot words/tail registered at the read start | bulk | `lengths[rd_slot]` → word count compare → rd_ptr |
| Bulk IN DPP jobs FIFO room registered (exact, from the next level) | bulk | jobs level → send → Bulk IN pointer/flow-control state (1G worst) |
| IN packet writer full flag registered (freed slots seen a cycle late) | slots | writer ready → NCM IN builder advance (fan-out ~110) |
| RX word aligner input registered | datapath | CDC FIFO read data → comma/alignment decode → 64-way rotation |
| NCM IN builder output: PipeReady (registered ready, +41 logic) | `ip/ncm.py` | Bulk IN ready through the 64/32 converter to the builder pipeline |
| NCM OUT writer input registered (flushed with the writer) | `ip/ncm.py` | Bulk OUT FIFO read data → bank write decisions |
| eth_rx ring room from a registered gray decode of the released address | `ip/datapath10g.py`, `datapath1g.py` | 6-LUT gray decode ripple → free-space subtract |
| TX framer: FCS byte mask registered with the read word, pass-1/CRC init flags registered, NDP16 bound precomputed (end − 4), bank length registered | `ip/eth10g.py` | eth_tx: CRC-64 contribution, FSM state → CRC state, entry bound adder |
| 1G stream32 framer: remaining length ≤ 4/8/12 flags registered | `ip/eth10g.py` | 1G sys: rem → n → compare → FSM state |
| P&R target 1.04 × sys/eth, `make sweep` over all images | `tools/gowin_sweep.py`, `Makefile` | margin (see Method) |

Spec budget for the added latency (USB 3.2 rev 1.1): the link-level changes add at most 2-3 cycles
(16-24 ns at 125 MHz). The tightest link timers are the partner's PENDING_HP_TIMER (10 µs,
Table 7-7: LGOOD_n back for a Header Packet) and CREDIT_HP_TIMER (5 ms). Protocol responses (ACK TP
/ DP) are bounded by the host's transaction timeouts, which are microseconds or more (8.13). The
LTSSM changes add no latency: the decodes are cycle-exact. Throughput sim (`OPENSFP_SLOW=1
test/test_throughput.py`) is unchanged: host→wire 3.441, wire→host 3.427 Gb/s.

Tried and dropped this round: a PipeReady on the link TX DPP input (+550 logic; Gowin pushed the
skid mux into the CRC equations); GowinSynthesis `syn_encoding="onehot"` on the TX framer FSM
(ignored: Migen FSMs are not extracted as FSMs); `opt_goal=timing` (15,059 logic, over budget).

## Results

Before (product netlist e053141, 13,366 logic / 31 BSRAM, nominal P&R target):

| Options | sys (125) | eth_tx (161.13) | eth_rx (161.13) | Gate | Robust margin |
|---|---|---|---|---|---|
| p3r2 | 125.1 (+0.009) | 162.7 (+0.061) | 163.7 (+0.097) | pass | fail |
| p3r1 | 125.1 (+0.004) | 162.6 (+0.057) | 163.2 (+0.078) | pass | fail |
| p3r0 | 125.0 (+0.000) | 162.9 (+0.069) | 161.4 (+0.009) | pass | fail |
| p2r2 | 126.0 (+0.065) | 161.5 (+0.012) | 162.2 (+0.040) | pass | fail |
| p4r2 | 113.2 (-0.83) | 148.1 (-0.55) | 142.6 (-0.81) | fail | fail |

After: see the `make sweep` table below (MHz, setup slack in ns against the nominal clocks).

Product (10G, `make sweep`, rev2/fpga f7b4a32+, 13,116-13,121 logic / 31 BSRAM):

| Options | sys (125) | eth_tx (161.13) | eth_rx (161.13) | tx / rx (125) | Robust margin |
|---|---|---|---|---|---|
| p3r2 | 130.6 (+0.342) | 169.2 (+0.296) | 172.2 (+0.400) | 173.9 / 174.9 | pass |
| p3r1 | 130.9 (+0.359) | 171.5 (+0.375) | 173.0 (+0.427) | 178.3 / 166.7 | pass |
| p3r0 | 130.2 (+0.318) | 168.5 (+0.272) | 168.3 (+0.265) | 161.3 / 161.5 | pass |
| p2r2 | 130.1 (+0.315) | 171.8 (+0.384) | 168.7 (+0.280) | 159.6 / 174.4 | pass |
| p4r2 | 130.0 (+0.310) | 170.3 (+0.333) | 167.6 (+0.240) | 163.8 / 160.2 | pass |

1G image (10,848-10,850 logic / 31 BSRAM; eth clocks 125 MHz): sys 130.0-130.9 (+0.308 to +0.363),
eth_tx 138.4-160.8, eth_rx 142.1-159.7 MHz on the five option sets: pass (before: p3r2 sys
125.01, +0.001 ns).

Bring-up images (budget 15,120): heartbeat (686 logic) sys 175.7-214.5 MHz; PRBS31 (5,019) sys
149.1-174.4, eth2/eth3 tx 195.0-258.4, rx 167.7-186.5 MHz (P&R target on the eth2/eth3 clocks too:
without it p3r0 eth3_rx was 162.2 MHz, +0.7 %); USB loopback (7,678 logic / 14 BSRAM) sys
130.0-130.5 MHz (+0.310 to +0.335; before 125.3, +0.018 ns): all pass.

The eth_tx/eth_rx margins of the product are 4.0-6.8 %; sys sits at the 130 MHz P&R target
(+4.0-4.7 %) on every run.

### Round 3: fixes from the cdc_ncm kernel harness (rev2/ncm-kernel)

Changes: Bulk OUT state reset on a link reset (srcpatch), RX ring release/descriptor read pointers
kept across builder aborts and reset with the eth_rx domain, per-board iMACAddress (ROM patch,
bit-level patching of the ep0 ROM: −140 logic), bus-powered bmAttributes; see `sim/README.md`.
Gowin swung on the ring reset formulation (1G: link CRC-32 synthesis +206 logic and sys 121.4 MHz
on p3r0 with the builder held in reset; 10G: sys 123.6 MHz on p3r0 with the explicit-priority
form): `NCMInBuilder(ring_reset_style=...)` picks the closing form per image ("hold" 10G,
"priority" 1G), equivalent in behaviour. `make check` green, sweep 25/25:

| Image | Logic | sys (125) | eth_tx | eth_rx |
|---|---|---|---|---|
| 10G product | 13,142-13,148 | 128.8-130.1 (+0.237..+0.315) | 170.5-172.8 (161.13) | 166.2-172.6 (161.13) |
| 1G | 10,985-10,993 | 130.1-137.6 (+0.314..+0.731) | 145.6-175.6 (125) | 143.2-159.1 (125) |
| USB loopback | 7,680-7,683 | 129.4-134.2 | | |
| heartbeat / PRBS | 686 / 5,019-5,020 | 175.7-214.5 / 151.8-174.4 | | |

The 10G p3r0 run is the thinnest: sys 128.8 MHz (+3.04 %) and eth_rx 166.2 MHz (+3.1 %), just above
the 3 % criterion.

## Remaining risk

- The margin comes from the 1.04 P&R target. Gowin stops at whatever target it is given, so sys
  lands at ~130 MHz: +4 % with about 1 % to spare over the 3 % criterion. A design change that
  makes 130 MHz unreachable shows up in `make sweep` as a run below 128.75 MHz. Typical causes are
  logic growth (the area numbers move ±150 logic between rebuilds of the same RTL) or a new deep
  path. The remaining sys families near the target are upstream LTSSM next-state logic (TS burst
  done → state), Bulk IN ACK arithmetic, control-endpoint request decode → endpoint state, and the
  NCM IN builder.
- Five option sets per image are a sample of Gowin's placer behaviour, not a proof; netlist changes
  re-roll it. `make check` re-runs the full sweep.
- The usb3_pipe patches are text patches on the pinned upstream: a pin bump fails loudly
  (anchors). Behaviour is covered by the upstream suites with the patches. The LTSSM decodes are
  checked statically against the FSM actions. Hardware has not been tested yet: the boards are being
  fabbed.
