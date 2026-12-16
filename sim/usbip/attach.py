"""Attach an exported device to the kernel's vhci_hcd (needs root and `modprobe vhci-hcd`)."""
from __future__ import annotations

import glob
import socket
import struct

from .backend import SPEED_SUPER
from .server import OP_HDR, OP_REP_IMPORT, OP_REQ_IMPORT, DEVICE_LEN, USBIP_VERSION

VHCI = "/sys/devices/platform/vhci_hcd.0"


def free_port(kind: str = "ss", status_text: str | None = None) -> int:
    """First unused port of hub type `kind` ('hs' or 'ss') listed in vhci status files."""
    if status_text is None:
        status_text = ""
        for p in sorted(glob.glob(VHCI + "/status*")):
            status_text += open(p).read()
    for line in status_text.splitlines()[0:]:
        f = line.split()
        if len(f) >= 3 and f[0] == kind and f[1].isdigit() and f[2] == "004":  # VDEV_ST_NULL
            return int(f[1])
    raise RuntimeError(f"no free {kind} vhci port")


def attach_local(port: int = 3240, busid: str = "1-1", host: str = "127.0.0.1") -> int:
    s = socket.create_connection((host, port))
    s.sendall(OP_HDR.pack(USBIP_VERSION, OP_REQ_IMPORT, 0) + busid.encode().ljust(32, b"\0"))
    hdr = b""
    while len(hdr) < OP_HDR.size:
        hdr += s.recv(OP_HDR.size - len(hdr))
    _v, code, status = OP_HDR.unpack(hdr)
    if code != OP_REP_IMPORT or status != 0:
        raise RuntimeError(f"import refused: code={code:#x} status={status}")
    dev = b""
    while len(dev) < DEVICE_LEN:
        dev += s.recv(DEVICE_LEN - len(dev))
    busnum, devnum, speed = struct.unpack(">III", dev[288:300])
    devid = (busnum << 16) | devnum
    kind = "ss" if speed >= SPEED_SUPER else "hs"
    vport = free_port(kind)
    with open(VHCI + "/attach", "w") as f:
        f.write(f"{vport} {s.fileno()} {devid} {speed}")
    s.detach()  # the kernel now owns the descriptor
    return vport


def detach(vhci_port: int) -> None:
    with open(VHCI + "/detach", "w") as f:
        f.write(str(vhci_port))
