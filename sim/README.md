# Simulation harness (Plan 04, Tasks 5-8)

Goal: the real Linux `cdc_ncm` driver enumerates the gateware's USB device and passes traffic,
with a TAP peer standing in for the SFP+ link partner.

## Decision record

| Item | Result | Evidence |
|---|---|---|
| `KERNEL_PATH` | **vhci** | `spike/vhci_smoke.py` on this VM (Linux 6.1.0-53, root, `vhci-hcd` loaded): a software vendor-class device exported by `usbip/server.py` attached to an `ss` vhci port, enumerated in ~0.5 s as `speed=5000`, `version=3.20` (bcdUSB 3.20); `dmesg`: `new SuperSpeed USB device number 2 using vhci_hcd`. |
| `ATTACH_LAYER` | **undecided (BLOCKED-ON Plan 01 simulation top)** | `spike/attach_layer_probe.py` needs the SerDes-free datapath; `fpga/rev2/ncm_bridge.py` is not committed on the Plan 01 branch yet. Rule from the plan: lowest layer with control round trip <= 2 s and 1500-byte bulk OUT+IN <= 5 s; expected "link" if a PyHost port fits, else "endpoint". |
| Privileges | root (or `CAP_SYS_ADMIN`) for `/sys/devices/platform/vhci_hcd.0/attach`; `modprobe vhci-hcd`; `CAP_NET_ADMIN` for netns/TAP. | |

`lsusb` is not installed here; the smoke test reads `/sys/bus/usb/devices/*/{speed,version}` instead.

## Layout

- `usbip/server.py`: USB/IP 1.1.1 server (DEVLIST, IMPORT, SUBMIT, UNLINK; iso rejected).
- `usbip/attach.py`: `attach_local()` / `detach()` for vhci_hcd.
- `usbip/backend.py`: `UsbDeviceBackend` protocol the gateware backend implements.
- `usbip/simple_device.py`: trivial SuperSpeed device for the spike and tests.
- `tests/`: `pytest -m "not kernel"` (no root) and `pytest -m kernel` (root).

Run: `make -C sim test` (non-root), `make -C sim kernel-test` (root).
