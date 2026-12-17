# Simulation harness (Plan 04, Tasks 5-8)

Goal: the real Linux `cdc_ncm` driver enumerates the gateware's USB device and passes traffic,
with a TAP peer standing in for the SFP+ link partner.

## Decision record

| Item | Result | Evidence |
|---|---|---|
| `KERNEL_PATH` | **vhci** | `spike/vhci_smoke.py` on this VM (Linux 6.1.0-53, root, `vhci-hcd` loaded): a software vendor-class device exported by `usbip/server.py` attached to an `ss` vhci port, enumerated in ~0.5 s as `speed=5000`, `version=3.20` (bcdUSB 3.20); `dmesg`: `new SuperSpeed USB device number 2 using vhci_hcd`. |
| `ATTACH_LAYER` | **protocol** (Link Layer <-> Protocol Layer interface) | `fpga/rev2/sim/ncm_usb_top.py`: the product `USB3DeviceCore` with only its Link Layer replaced (Protocol Layer, `USB3EndpointControl` + its ROM and the product ROM patches, Bulk/Interrupt endpoints, all product overlays/source patches), so the descriptors, class requests, endpoint flow control and NTB handling are the gateware's. Control round trip < 1 ms, 1500-byte OUT+IN ~5 ms wall time (234k sys cycles/s). The Link Layer/LTSSM/PIPE stay covered by `make upstream` and `test/test_e2e_ncm10g.py`. |
| Simulator | **Verilator 5.006 + C++ host model** (not cocotb) | cocotb 2.x does not support this Verilator and a Python per-cycle loop would be far too slow for iperf3: `ncm_dut/harness.cpp` drives the model and speaks to the Python USB/IP server over a Unix socket. |
| Privileges | root (or `CAP_SYS_ADMIN`) for `/sys/devices/platform/vhci_hcd.0/attach`; `modprobe vhci-hcd`; `CAP_NET_ADMIN` for netns/TAP. | |

`lsusb` is not installed here; the smoke test reads `/sys/bus/usb/devices/*/{speed,version}` instead.

## Gateware in the loop: real Linux `cdc_ncm` (Plan 04 Task 7)

```
netns osfp-host: enx<MAC> 10.77.0.1/24   (Linux cdc_ncm -> usbnet -> vhci_hcd, SuperSpeed port)
      |  USB/IP over TCP 127.0.0.1 (usbip/server.py, asyncio thread)
      |  ncm_dut/dut_backend.py  --Unix socket-->  ncm_dut/harness.cpp (Verilator):
      |     host controller model (USB 3.2 ch. 8 transactions) -> fpga/rev2/sim/ncm_usb_top.py
      |     (USB3DeviceCore minus Link Layer + CDC-NCM + 10GBASE-R frame engines + PCS, XGMII)
      |  XGMII frames <-> TAP osfp-tap0 (FCS of every transmitted frame checked)
netns osfp-peer: osfp-tap0 10.77.0.2/24  (iperf3 server: the SFP+ link partner)
```

Run (root, `modprobe vhci-hcd`, `/dev/net/tun`, `verilator`, `iperf3`, ~2.5 min + ~25 s DUT build):

- `make -C sim kernel-test`: vhci smoke + the cdc_ncm suite (`tests/test_ncm_kernel.py`);
  `make -C sim ncm-kernel-test`: the cdc_ncm suite only. Without the prerequisites it prints
  `[sim-kernel] SKIP (<reason>)` and exits 0. Evidence (dmesg, ip link, ethtool, iperf3 JSON,
  harness statistics, `RESULTS.md`) in `/tmp/osfp-ncm-sim/evidence/` (`OSFP_NCM_WORKDIR`); the
  committed copy is `sim/RESULTS.md`.
- CI: opt-in, `CI_KERNEL=1 tools/ci.sh` adds the `[sim-kernel]` tag (not in every run: root and
  minutes of simulation).
- Interactive: `python3 -c 'import sys; sys.path.insert(0, "sim/ncm_dut"); from stack import NcmStack;
  s = NcmStack(); s.start(); print(s.attach())'` then `ip netns exec osfp-host ...`; `s.stop()` tears
  down (detach, namespaces, TAP).

The host model checks the device on every packet (Sequence Numbers, NumP windows, ERDY/NRDY, EOB,
DPH vs DPP length, wMaxPacketSize, transfer overruns, device address, every IN NTB16 parsed,
notification formats, XGMII framing and FCS): any check failing is a "violation" and fails the
test. Harness controls: link reset/re-enumeration (vhci detach/attach), line pulled (CDR lock lost:
eth_rx domain reset) or line errors (sync headers, CDR locked), link reset right after a Bulk OUT
DPP (`arm_out_reset`).

Gateware bugs found and fixed (regression tests in `fpga/rev2/test`): Bulk OUT state not reset by
a link reset (packets one late for good), RX ring release pointer reset by function resets (RX
dead after a re-enumeration), descriptor FIFO read pointer not reset with an eth_rx reset, constant
iMACAddress on every board, self-powered bmAttributes. See `RESULTS.md`.

## Layout

- `usbip/server.py`: USB/IP 1.1.1 server (DEVLIST, IMPORT, SUBMIT, UNLINK; iso rejected).
- `usbip/attach.py`: `attach_local()` / `detach()` for vhci_hcd.
- `usbip/backend.py`: `UsbDeviceBackend` protocol the gateware backend implements.
- `usbip/simple_device.py`: trivial SuperSpeed device for the spike and tests.
- `ncm_dut/`: `build_dut.py` (Verilog + Verilator build, rebuilt when `fpga/rev2/**.py` change),
  `harness.cpp`, `dut_backend.py` (`GatewareBackend`), `stack.py` (`NcmStack`), `kernel_check.sh`.
- `tests/`: `pytest -m "not kernel"` (no root) and `pytest -m kernel` (root).

Run: `make -C sim test` (non-root), `make -C sim kernel-test` (root).
