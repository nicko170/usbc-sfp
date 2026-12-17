"""USB/IP server (protocol 1.1.1), big-endian, per Linux Documentation/usb/usbip_protocol.rst.

Implements OP_REQ_DEVLIST / OP_REQ_IMPORT and USBIP_CMD_SUBMIT / CMD_UNLINK. Isochronous URBs
are not supported and are rejected with -EINVAL.
"""
from __future__ import annotations

import asyncio
import errno
import logging
import struct

from .backend import DIR_IN, DeviceSummary, UsbDeviceBackend

log = logging.getLogger("usbip")

USBIP_VERSION = 0x0111
OP_REQ_DEVLIST, OP_REP_DEVLIST = 0x8005, 0x0005
OP_REQ_IMPORT, OP_REP_IMPORT = 0x8003, 0x0003
CMD_SUBMIT, CMD_UNLINK, RET_SUBMIT, RET_UNLINK = 1, 2, 3, 4

OP_HDR = struct.Struct(">HHI")  # version, code, status
BASIC = struct.Struct(">IIIII")  # command, seqnum, devid, direction, ep
SUBMIT_BODY = struct.Struct(">IIiII8s")  # flags, length, start_frame, n_packets, interval, setup
RET_SUBMIT_BODY = struct.Struct(">iIiII8x")  # status, actual_length, start_frame, n_packets, error_count
UNLINK_BODY = struct.Struct(">I24x")
RET_UNLINK_BODY = struct.Struct(">i24x")
HEADER_LEN = 48
DEVICE_LEN = 312


def pack_device(d: DeviceSummary, busid: str, path: str = "/sys/devices/pci0000:00/usbip-sim/1-1",
                busnum: int = 1, devnum: int = 2) -> bytes:
    """struct usbip_usb_device: path[256], busid[32], busnum, devnum, speed, idVendor, idProduct,
    bcdDevice, bDeviceClass, bDeviceSubClass, bDeviceProtocol, bConfigurationValue,
    bNumConfigurations, bNumInterfaces."""
    return (
        path.encode().ljust(256, b"\0")
        + busid.encode().ljust(32, b"\0")
        + struct.pack(">III", busnum, devnum, d.speed)
        + struct.pack(">HHH", d.vid, d.pid, d.bcd_device)
        + bytes([d.dev_class, d.dev_subclass, d.dev_protocol, d.configuration_value,
                 d.num_configurations, len(d.interfaces)])
    )


def pack_devlist(d: DeviceSummary, busid: str) -> bytes:
    out = OP_HDR.pack(USBIP_VERSION, OP_REP_DEVLIST, 0) + struct.pack(">I", 1)
    out += pack_device(d, busid)
    for c, s, p in d.interfaces:
        out += bytes([c, s, p, 0])  # bInterfaceClass/SubClass/Protocol + padding
    return out


class UsbipServer:
    def __init__(self, backend: UsbDeviceBackend, busid: str = "1-1"):
        self.backend = backend
        self.busid = busid
        self.devid = (1 << 16) | 2
        self._server: asyncio.base_events.Server | None = None
        self.port: int | None = None

    async def serve(self, host: str = "127.0.0.1", port: int = 3240) -> None:
        self._server = await asyncio.start_server(self._client, host, port)
        self.port = self._server.sockets[0].getsockname()[1]
        async with self._server:
            await self._server.serve_forever()

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> int:
        """Start listening and return the bound port (for tests and the harness)."""
        self._server = await asyncio.start_server(self._client, host, port)
        self.port = self._server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _client(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            while True:  # management phase: devlist may repeat; import switches to URB phase
                hdr = await r.readexactly(OP_HDR.size)
                _ver, code, _st = OP_HDR.unpack(hdr)
                if code == OP_REQ_DEVLIST:
                    w.write(pack_devlist(self.backend.descriptor_summary(), self.busid))
                    await w.drain()
                elif code == OP_REQ_IMPORT:
                    busid = (await r.readexactly(32)).rstrip(b"\0").decode()
                    if busid != self.busid:
                        w.write(OP_HDR.pack(USBIP_VERSION, OP_REP_IMPORT, 1))
                        await w.drain()
                        continue
                    w.write(OP_HDR.pack(USBIP_VERSION, OP_REP_IMPORT, 0)
                            + pack_device(self.backend.descriptor_summary(), self.busid))
                    await w.drain()
                    # Optional backend hooks: device plugged (import) / unplugged (connection gone).
                    if hasattr(self.backend, "on_import"):
                        await self.backend.on_import()
                    try:
                        await self._urb_loop(r, w)
                    finally:
                        if hasattr(self.backend, "on_disconnect"):
                            await self.backend.on_disconnect()
                    return
                else:
                    return
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            w.close()

    async def _urb_loop(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        pending: dict[int, asyncio.Task] = {}
        lock = asyncio.Lock()

        async def send(b: bytes) -> None:
            async with lock:
                w.write(b)
                await w.drain()

        # Backends with urb_info = True also get the URB's seqnum and transfer_flags (keywords).
        urb_info = getattr(self.backend, "urb_info", False)

        async def run_submit(seq: int, direction: int, ep: int, body: bytes, setup: bytes, length: int,
                             flags: int) -> None:
            try:
                if urb_info:
                    status, data = await self.backend.submit(ep, direction, setup, body, length,
                                                             seqnum=seq, flags=flags)
                else:
                    status, data = await self.backend.submit(ep, direction, setup, body, length)
            except asyncio.CancelledError:
                raise
            except Exception:  # backend bug: report an I/O error rather than killing the connection
                log.exception("backend submit failed")
                status, data = -errno.EIO, b""
            actual = len(data) if direction == DIR_IN else (length if status == 0 else 0)
            pending.pop(seq, None)
            await send(BASIC.pack(RET_SUBMIT, seq, 0, 0, 0)
                       + RET_SUBMIT_BODY.pack(status, actual, 0, 0, 0)
                       + (data if direction == DIR_IN else b""))

        try:
            while True:
                cmd, seq, _devid, direction, ep = BASIC.unpack(await r.readexactly(BASIC.size))
                rest = await r.readexactly(HEADER_LEN - BASIC.size)
                if cmd == CMD_SUBMIT:
                    flags, length, _sf, npkt, _iv, setup = SUBMIT_BODY.unpack(rest)
                    body = b""
                    if direction != DIR_IN and length:
                        body = await r.readexactly(length)
                    if npkt not in (0, 0xFFFFFFFF):  # iso: number_of_packets > 0
                        await send(BASIC.pack(RET_SUBMIT, seq, 0, 0, 0)
                                   + RET_SUBMIT_BODY.pack(-errno.EINVAL, 0, 0, 0, 0))
                        continue
                    pending[seq] = asyncio.create_task(run_submit(seq, direction, ep, body, setup, length, flags))
                elif cmd == CMD_UNLINK:
                    (target,) = UNLINK_BODY.unpack(rest)
                    t = pending.pop(target, None)
                    if t is not None and not t.done():
                        t.cancel()
                        await self.backend.unlink(target)
                        status = -errno.ECONNRESET
                    else:
                        status = -errno.ENOENT  # already completed
                    await send(BASIC.pack(RET_UNLINK, seq, 0, 0, 0) + RET_UNLINK_BODY.pack(status))
                else:
                    log.error("unknown URB command %d", cmd)
                    return
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            for t in pending.values():
                t.cancel()
