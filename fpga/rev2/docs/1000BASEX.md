# 1000BASE-X on GTR12 lane 2 (plan Task 8)

Decision: **(a) separate bitstream variant** (`ncm_bridge.py --set eth_1g=True`, `opensfp_rev2.py --eth 1g`),
chosen by the RP2040 from the module's SFF-8472 codes and loaded via C5. It costs nothing in the 10G
image; (b) runtime rate switching would need both PCS/MAC paths in one image and DRP access to the
CPLL/dividers, which the 10G image has no room for.

- Quad: `fpga/gowin_serdes/rev2_quad_1g.csr` (`gen.sh`, profile 1g): lanes 0/1 unchanged (USB Gen 1),
  lane 2 raw 10-bit at 1.25 Gb/s with PCS comma alignment (K28.5), CPLL from the 125 MHz REFCLK0
  (LiteEth GW5 1000BASE-X lane settings).
- PHY: LiteEth `GW5_1000BASEX` (8b/10b PCS, Clause 37 autonegotiation, GTR12 raw 10-bit; an upstream
  GW5 wrapper exists since the plan was written), its lane merged into the USB quad instance.
- MAC: own byte-serial MAC in the PHY clock domains (`ip/mac1g.py`, 125 MHz, 8-bit): `MAC1GTX`
  (preamble/SFD, datagram, zero padding to 60 bytes, FCS, 12-cycle IFG; the PCS's /S/ replaces the
  first preamble byte, /T/ ends the frame when valid drops) and `MAC1GRX` (preamble/SFD, frame +
  FCS written to the 64-bit ring, FCS residue / length / PCS error checked, a descriptor for good
  frames only, bad ones rewound). It replaces LiteEth's `LiteEthMACCore` (32-bit sys datapath, CDC
  FIFOs and width converters: 1,534 logic and the 99.5 MHz sys path of the first build).
- NCM side identical to 10G (NCMControl, NTB OUT banks, ring + descriptors, IN builder, same clock
  domain structure as 10G: ring written from eth_rx, gray release pointer, async descriptor FIFO);
  TX datagrams streamed by `NTBTXFramer(mode="stream32")` (8 bytes per 3 sys cycles, no FCS/block
  logic in this mode) through an 8-deep async FIFO to `MAC1GTX`.
- `eth_status.speed` = 1, CONNECTION_SPEED_CHANGE 1 Gb/s.
- Tests: `test/test_mac1g.py` (IEEE 802.3 framing against zlib's CRC-32: TX bytes = preamble, SFD,
  padded datagram, FCS, >= 12 idle cycles, lengths 14..1518; RX: good frames in the ring with their
  FCS, bad FCS / PCS error / runt / oversize / garbage dropped and counted, no room -> whole frame
  dropped), `test/test_datapath1g.py` (byte-stream loopback PHY: bad NTB dropped, Linux NTB, chained
  NDPs, short datagrams padded, all frames back in IN NTBs); PCS/autonegotiation: LiteEth's own
  `test_pcs_1000basex.py`.

## Build (`make product-1g`, Gowin 1.9.12.04, place_option 3 / route_option 2)

| Build | Logic | BSRAM | sys | eth_tx / eth_rx (125 MHz) |
|---|---|---|---|---|
| g1a: LiteEthMACCore 32-bit sys | 14,070 | 33 | 99.5 MHz (fails) | 142.5 / 180.0 |
| g1b: own byte-serial MAC (`ip/mac1g.py`) | **11,495** | 31 | 125.01 MHz (+0.001 ns) | 136.7 / 143.7 |

The 1G image fits with 2,000 logic to spare; its eth domains have 9-15 % headroom. Its sys margin
is as thin as the 10G image's: the same upstream USB core paths (docs/TIMING.md).
