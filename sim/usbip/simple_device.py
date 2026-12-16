"""A trivial SuperSpeed vendor-class device (one bulk loopback pair) used by the spike and tests."""
from __future__ import annotations

import asyncio
import struct

from .backend import DIR_IN, SPEED_SUPER, DeviceSummary

VID, PID = 0x1209, 0xF1BE


def _str_desc(s: str) -> bytes:
    b = s.encode("utf-16-le")
    return bytes([2 + len(b), 3]) + b


def build_descriptors() -> dict[str, bytes]:
    dev = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x0320, 0, 0, 0, 9, VID, PID, 0x0100, 1, 2, 3, 1)
    ss_comp = bytes([6, 0x30, 0, 0, 0, 0])
    ep_out = struct.pack("<BBBBHB", 7, 5, 0x01, 2, 1024, 0) + ss_comp
    ep_in = struct.pack("<BBBBHB", 7, 5, 0x81, 2, 1024, 0) + ss_comp
    iface = struct.pack("<BBBBBBBBB", 9, 4, 0, 0, 2, 0xFF, 0, 0, 0)
    body = iface + ep_out + ep_in
    cfg = struct.pack("<BBHBBBBB", 9, 2, 9 + len(body), 1, 1, 0, 0x80, 112) + body  # 112 * 8 mA = 896 mA
    bos = (bytes([5, 0x0F]) + struct.pack("<H", 5 + 7 + 10) + bytes([2])
           + bytes([7, 0x10, 2]) + struct.pack("<I", 0x2)  # USB 2.0 extension, LPM
           + bytes([10, 0x10, 3, 0]) + struct.pack("<HBBH", 0x0E, 1, 1, 10))  # SuperSpeed cap
    return {"dev": dev, "cfg": cfg, "bos": bos}


class SimpleBackend:
    def __init__(self) -> None:
        self.d = build_descriptors()
        self.strings = {0: bytes([4, 3, 9, 4]), 1: _str_desc("OpenSFP"), 2: _str_desc("OpenSFP-USB sim"), 3: _str_desc("SIM0001")}
        self.loop_q: asyncio.Queue[bytes] = asyncio.Queue()
        self.configured = False

    def descriptor_summary(self) -> DeviceSummary:
        return DeviceSummary(vid=VID, pid=PID, bcd_device=0x0100, interfaces=[(0xFF, 0, 0)], speed=SPEED_SUPER)

    async def submit(self, ep, direction, setup, buffer, length):
        if ep == 0:
            return self._control(setup, length)
        if direction == DIR_IN:
            data = await self.loop_q.get()
            return 0, data[:length]
        await self.loop_q.put(bytes(buffer))
        return 0, b""

    def _control(self, setup: bytes, length: int):
        rt, req, wval, widx, wlen = struct.unpack("<BBHHH", setup)
        if rt == 0x80 and req == 0x06:  # GET_DESCRIPTOR
            t, i = wval >> 8, wval & 0xFF
            data = {1: self.d["dev"], 2: self.d["cfg"], 0x0F: self.d["bos"]}.get(t)
            if t == 3:
                data = self.strings.get(i)
            if data is None:
                return -32, b""  # EPIPE: stall
            return 0, data[:length]
        if rt == 0 and req == 9:  # SET_CONFIGURATION
            self.configured = wval != 0
        return 0, b""  # SET_SEL, SET_ISOCH_DELAY, SET_INTERFACE, ... : accept

    async def unlink(self, seqnum: int) -> int:
        return 0
