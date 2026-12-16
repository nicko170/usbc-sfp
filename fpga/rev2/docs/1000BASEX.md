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
- MAC: LiteEth `LiteEthMACCore` (32-bit, sys datapath: preamble, padding, FCS check/insert).
- NCM side identical to 10G (NCMControl, NTB OUT banks, ring + descriptors, IN builder); TX datagrams
  streamed by `NTBTXFramer(mode="stream32")`, RX frames written by `RingWriter1G`.
- `eth_status.speed` = 1, CONNECTION_SPEED_CHANGE 1 Gb/s.
- Tests: `test/test_datapath1g.py` (MAC + GMII loopback PHY model: bad NTB dropped, Linux NTB,
  chained NDPs, short datagrams padded, all frames back in IN NTBs); PCS/autonegotiation: LiteEth's
  own `test_pcs_1000basex.py`.
