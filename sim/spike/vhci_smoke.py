#!/usr/bin/env python3
"""Spike step 1: can this host attach a software SuperSpeed device to vhci_hcd?

Run as root (or with CAP_SYS_ADMIN) after `modprobe vhci-hcd`. Prints KERNEL_PATH=vhci on success.
Uses the USB/IP server in sim/usbip. No lsusb needed: the result is read from sysfs.
"""
import asyncio
import glob
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from usbip.attach import attach_local, detach  # noqa: E402
from usbip.server import UsbipServer  # noqa: E402
from usbip.simple_device import PID, VID, SimpleBackend  # noqa: E402


def find_dev():
    for d in glob.glob("/sys/bus/usb/devices/*"):
        try:
            if (int(open(d + "/idVendor").read(), 16), int(open(d + "/idProduct").read(), 16)) == (VID, PID):
                return d
        except OSError:
            pass
    return None


def main() -> int:
    if not os.path.isdir("/sys/devices/platform/vhci_hcd.0"):
        print("KERNEL_PATH=model  (vhci_hcd not loaded: modprobe vhci-hcd)")
        return 2
    srv = UsbipServer(SimpleBackend())
    ready = threading.Event()
    holder = {}

    def run():
        loop = asyncio.new_event_loop()
        holder["loop"] = loop
        holder["port"] = loop.run_until_complete(srv.start())
        ready.set()
        loop.run_forever()

    threading.Thread(target=run, daemon=True).start()
    ready.wait()
    t0 = time.time()
    vport = attach_local(holder["port"])
    path = None
    for _ in range(100):
        path = find_dev()
        if path:
            break
        time.sleep(0.1)
    if not path:
        print("KERNEL_PATH=model  (device never enumerated)")
        detach(vport)
        return 1
    rd = lambda n: open(f"{path}/{n}").read().strip()
    print(f"enumerated in {time.time() - t0:.2f}s at {path}: speed={rd('speed')} Mb/s version={rd('version')} "
          f"product={rd('product')} serial={rd('serial')} vhci_port={vport}")
    ok = rd("speed") in ("5000", "10000") and rd("version") == "3.20"
    detach(vport)
    print("KERNEL_PATH=vhci" if ok else "KERNEL_PATH=model  (wrong speed/version)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
