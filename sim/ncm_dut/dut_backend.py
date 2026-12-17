"""GatewareBackend: USB/IP backend forwarding URBs to the Verilated gateware (sim/ncm_dut/harness.cpp,
host controller model + fpga/rev2/sim/ncm_usb_top.py) over a Unix socket.

Messages (little-endian): u32 length (of what follows), u8 type, payload.
  -> 1 SUBMIT  u32 id, u8 ep, u8 dir, u32 flags, u8[8] setup, u32 length, OUT data
  -> 2 UNLINK  u32 id
  -> 3 CMD     u8 cmd, u32 arg (1 connect, 2 disconnect, 3 line up/down, 4 stats, 5/6 serial0/1,
               7 quit, 8 verbose, 9 maxima/histograms reset, 10 arm: link reset right after
               the next Bulk OUT DPP end, before its DPH is dispatched)
  <- 0x81 COMPLETE u32 id, i32 status, u32 actual, IN data
  <- 0x83 STATS    JSON
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from usbip.backend import DeviceSummary, SPEED_SUPER  # noqa: E402

CMD_CONNECT, CMD_DISCONNECT, CMD_LINE, CMD_STATS, CMD_SERIAL0, CMD_SERIAL1, CMD_QUIT, CMD_VERBOSE, CMD_RESET_STATS, \
    CMD_ARM_OUT_RESET = range(1, 11)


class GatewareBackend:
    urb_info = True

    def __init__(self, sock_path: str):
        self.sock_path = sock_path
        self.r: asyncio.StreamReader | None = None
        self.w: asyncio.StreamWriter | None = None
        self.pending: dict[int, asyncio.Future] = {}
        self.stats_waiters: list[asyncio.Future] = []
        self.summary: DeviceSummary | None = None
        self.descriptors: dict[str, bytes] = {}
        self._internal_id = 0x40000000
        self.connected = False

    # Connection to the harness --------------------------------------------------------------------
    async def open(self, timeout: float = 30.0) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            try:
                self.r, self.w = await asyncio.open_unix_connection(self.sock_path)
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if loop.time() > deadline:
                    raise
                await asyncio.sleep(0.05)
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        assert self.r is not None
        try:
            while True:
                n = struct.unpack("<I", await self.r.readexactly(4))[0]
                msg = await self.r.readexactly(n)
                t, p = msg[0], msg[1:]
                if t == 0x81:
                    i, status, actual = struct.unpack_from("<IiI", p)
                    fut = self.pending.pop(i, None)
                    if fut is not None and not fut.done():
                        fut.set_result((status, p[12:12 + actual]))
                elif t == 0x83:
                    for f in self.stats_waiters:
                        if not f.done():
                            f.set_result(json.loads(p.decode()))
                    self.stats_waiters.clear()
        except (asyncio.IncompleteReadError, ConnectionError):
            for f in self.pending.values():
                if not f.done():
                    f.set_exception(ConnectionError("harness gone"))

    def _send(self, t: int, payload: bytes) -> None:
        assert self.w is not None
        self.w.write(struct.pack("<IB", len(payload) + 1, t) + payload)

    async def command(self, cmd: int, arg: int = 0) -> None:
        self._send(3, struct.pack("<BI", cmd, arg))
        assert self.w is not None
        await self.w.drain()

    async def stats(self) -> dict:
        f = asyncio.get_running_loop().create_future()
        self.stats_waiters.append(f)
        await self.command(CMD_STATS)
        return await asyncio.wait_for(f, 10)

    # USB/IP backend -----------------------------------------------------------------------------
    def descriptor_summary(self) -> DeviceSummary:
        assert self.summary is not None, "call probe() first"
        return self.summary

    async def submit(self, ep, direction, setup, buffer, length, *, seqnum=None, flags=0):
        if seqnum is None:
            self._internal_id += 1
            seqnum = self._internal_id
        f = asyncio.get_running_loop().create_future()
        self.pending[seqnum] = f
        self._send(1, struct.pack("<IBBI8sI", seqnum, ep, direction, flags, bytes(setup), length) + bytes(buffer))
        assert self.w is not None
        await self.w.drain()
        try:
            return await f
        except asyncio.CancelledError:
            self.pending.pop(seqnum, None)
            raise

    async def unlink(self, seqnum: int) -> int:
        self.pending.pop(seqnum, None)
        self._send(2, struct.pack("<I", seqnum))
        assert self.w is not None
        await self.w.drain()
        return 0

    async def on_import(self) -> None:
        await self.command(CMD_CONNECT)
        self.connected = True

    async def on_disconnect(self) -> None:
        self.connected = False
        for f in self.pending.values():
            if not f.done():
                f.cancel()
        self.pending.clear()
        await self.command(CMD_DISCONNECT)

    # Probe: the device's own descriptors (for OP_REP_DEVLIST/IMPORT) --------------------------------
    async def control_in(self, bm, req, value, index, length) -> tuple[int, bytes]:
        return await self.submit(0, 1, struct.pack("<BBHHH", bm, req, value, index, length), b"", length)

    async def probe(self) -> DeviceSummary:
        """Connect (link reset), read the device and configuration descriptors from the gateware,
        then disconnect: the kernel enumerates a freshly reset device at import."""
        await self.command(CMD_CONNECT)
        st, dev = await self.control_in(0x80, 6, 0x0100, 0, 18)
        assert st == 0 and len(dev) == 18, (st, dev)
        st, cfg9 = await self.control_in(0x80, 6, 0x0200, 0, 9)
        total = struct.unpack_from("<H", cfg9, 2)[0]
        st, cfg = await self.control_in(0x80, 6, 0x0200, 0, total)
        assert st == 0 and len(cfg) == total, (st, len(cfg), total)
        await self.command(CMD_DISCONNECT)
        self.descriptors = {"device": dev, "config": cfg}
        bcd_usb, cls, sub, proto, _mp, vid, pid, bcd_dev = struct.unpack_from("<HBBBBHHH", dev, 2)
        interfaces = []
        i = 0
        while i + 2 <= len(cfg) and cfg[i] >= 2:
            if cfg[i + 1] == 4 and cfg[i + 3] == 0:  # alternate setting 0 of each interface
                interfaces.append((cfg[i + 5], cfg[i + 6], cfg[i + 7]))
            i += cfg[i]
        self.summary = DeviceSummary(vid=vid, pid=pid, bcd_device=bcd_dev, dev_class=cls, dev_subclass=sub,
                                     dev_protocol=proto, configuration_value=cfg[5], num_configurations=dev[17],
                                     interfaces=interfaces, speed=SPEED_SUPER)
        return self.summary


class Harness:
    """The Verilated DUT process (build_dut.build())."""

    def __init__(self, sock_path: str, tap: str | None = None, loopback: bool = False, log: str | None = None,
                 verbose: bool = False):
        from build_dut import build, datadir  # noqa: WPS433
        self.binary = build()
        args = [self.binary, "--sock", sock_path, "--datadir", datadir()]
        if tap:
            args += ["--tap", tap]
        if loopback:
            args += ["--loopback"]
        if log:
            args += ["--log", log]
        if verbose:
            args += ["-v"]
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, text=True)
        line = self.proc.stdout.readline()
        if "READY" not in line:
            raise RuntimeError(f"harness did not start: {line!r}")

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
