# Endpoint-level simulation top (Plan 04 USB/IP harness hook)

`python3 sim/ncm_endpoints_top.py` writes `build/sim/ncm_endpoints_top.v` (+ `ncm_endpoints_top_mem.init`,
keep it next to the .v / in the simulator's working directory). `make -C fpga/rev2/sim test` runs the
cocotb tests (Icarus by default; `SIM=verilator` with a cocotb-supported Verilator).

What it contains: the product CDC-NCM function and 10GBASE-R datapath (`ip/datapath10g.py`: NTB OUT
banks, eth_tx framer with FCS, RX framer/ring, IN NTB builder, notifications, NCM control state) and
the product descriptor/request tables (`ncm_bridge.ncm_descriptors`). The USB3 PHY/Link/Protocol
layers are replaced by endpoint streams; the control endpoint is a simulation responder built from the
same request table as the core's `USB3EndpointControl` ROM (that endpoint is covered at DPP/TP level by
`test/test_e2e_ncm10g.py` with the usb3_pipe host model). The GTR12 is replaced by XGMII words
(LiteEth 64b/66b encoder/decoder + scrambler around the datapath's own PCS interfaces).

All ports are in `clk` (single clock: sys, eth_tx and eth_rx tied), `rst` active high. Streams are
valid/ready, data[31:0] first byte on [7:0], be[3:0] valid bytes (contiguous from bit 0), last.

| Port | Dir | Meaning |
|---|---|---|
| `setup_valid`, `setup_data[63:0]` | in | 8-byte SETUP packet (byte 0 = bmRequestType on [7:0]), one-cycle pulse; one request at a time |
| `ctrl_out_*` | in | OUT data stage (when wLength != 0 and the request is host-to-device) |
| `ctrl_in_*` | out | IN data stage, truncated to wLength; zero-length: one word with be=0, last=1 |
| `ctrl_done`, `ctrl_status[1:0]` | out | status stage completed (pulse): 0 ACK, 1 STALL (unsupported request) |
| `bulk_out_*` | in | Bulk OUT EP2 packets: max 1024 bytes each, `last` on the last word of each packet; a transfer ends with a short packet, a zero-length packet (one word, be=0, last=1) or 8192 bytes (dwNtbOutMaxSize) |
| `bulk_in_*` | out | Bulk IN EP1: NTB16 transfers (one per `last`), lengths never a multiple of 1024 below the NTB input size |
| `intr_in_*` | out | Interrupt IN EP3: NETWORK_CONNECTION (8 B) and CONNECTION_SPEED_CHANGE (16 B, 4 Gb/s) notifications |
| `xgmii_txd[63:0]`, `xgmii_txc[7:0]` | out | frames to the line (XGMII SDR, lane 0 on [7:0], ctrl bit = control character), start in lane 0 or 4 |
| `xgmii_rxd[63:0]`, `xgmii_rxc[7:0]` | in | frames from the line (idle 0x07 with ctrl=0xff when unused); FCS checked, bad frames dropped |
| `link_up` | out | 10GBASE-R PCS status (block lock + watchdog), loopback/TAP connected |

Bring-up order for a host model: SET_CONFIGURATION(1), (GET_NTB_PARAMETERS), SET_INTERFACE(1, alt 1),
wait `link_up`, then NTBs on `bulk_out`; read `bulk_in`/`intr_in` continuously (backpressure is
honoured; frames beyond the 16 KB ring are dropped whole).

## Transaction-level top for the kernel harness (`ncm_usb_top.py`)

`python3 sim/ncm_usb_top.py --output <dir>/ncm_usb_top.v` (built by `sim/ncm_dut/build_dut.py` at the
repository root): unlike `ncm_endpoints_top.py`, the control endpoint is the product's
`USB3EndpointControl` (ROM, runtime serial/MAC/NTB input size patches) inside the product
`USB3DeviceCore` (Protocol Layer, Bulk/Interrupt endpoints, overlays and source patches); only the
Link Layer is replaced by `LinkStandIn` (Header Packets in through 4 Rx Header Buffers, DPPs,
transmitted Header Packets/DPPs as ports). Two clocks (sys, eth), `line_up`/`eth_rx_rst` line
controls, datapath event pulses as outputs. Driven by the C++ host controller model of
`sim/ncm_dut/harness.cpp` behind the USB/IP server: see `sim/README.md`.
