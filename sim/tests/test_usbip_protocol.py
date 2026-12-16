"""USB/IP wire-format tests. Offsets come from Linux Documentation/usb/usbip_protocol.rst
(struct usbip_usb_device = 312 bytes; usbip_header = 48 bytes; all fields big-endian)."""
import asyncio
import errno
import struct

import pytest

from usbip.backend import DIR_IN, DIR_OUT, DeviceSummary
from usbip.server import (BASIC, CMD_SUBMIT, CMD_UNLINK, HEADER_LEN, OP_HDR, OP_REQ_DEVLIST, OP_REQ_IMPORT,
                          RET_SUBMIT, RET_UNLINK, UsbipServer, pack_devlist)

SUMMARY = DeviceSummary(vid=0x1209, pid=0x0001, bcd_device=0x0102, dev_class=0, num_configurations=1,
                        interfaces=[(0x02, 0x0D, 0x00), (0x0A, 0x00, 0x01)], speed=5)


class FakeBackend:
    def __init__(self):
        self.hang = False

    def descriptor_summary(self):
        return SUMMARY

    async def submit(self, ep, direction, setup, buffer, length):
        if self.hang:
            await asyncio.Event().wait()
        if direction == DIR_IN:
            return 0, bytes(range(18))[:length]
        return 0, b""

    async def unlink(self, seqnum):
        return 0


def test_devlist_reply_layout():
    b = pack_devlist(SUMMARY, "1-1")
    ver, code, status = struct.unpack(">HHI", b[:8])
    assert (ver, code, status) == (0x0111, 0x0005, 0)
    assert struct.unpack(">I", b[8:12])[0] == 1  # one exported device
    dev = b[12:12 + 312]
    assert dev[256:256 + 3] == b"1-1" and dev[259:288] == b"\0" * 29  # busid[32] at offset 256
    busnum, devnum, speed = struct.unpack(">III", dev[288:300])
    assert speed == 5
    vid, pid, bcd = struct.unpack(">HHH", dev[300:306])
    assert (vid, pid, bcd) == (0x1209, 0x0001, 0x0102)
    cls, sub, proto, cfgval, ncfg, nif = dev[306:312]
    assert (ncfg, nif) == (1, 2)
    ifs = b[12 + 312:]
    assert ifs == bytes([0x02, 0x0D, 0x00, 0, 0x0A, 0x00, 0x01, 0])  # 4 bytes per interface


async def _connect(srv):
    port = await srv.start()
    r, w = await asyncio.open_connection("127.0.0.1", port)
    return r, w


async def _import(r, w):
    w.write(OP_HDR.pack(0x0111, OP_REQ_IMPORT, 0) + b"1-1".ljust(32, b"\0"))
    await w.drain()
    hdr = await r.readexactly(8)
    assert OP_HDR.unpack(hdr)[1:] == (0x0003, 0)
    await r.readexactly(312)


def submit(seq, direction, ep, setup=b"\0" * 8, length=0, npkt=0xFFFFFFFF, payload=b""):
    return (BASIC.pack(CMD_SUBMIT, seq, 0x10002, direction, ep)
            + struct.pack(">IIiII8s", 0, length, 0, npkt, 0, setup) + payload)


def test_devlist_over_socket():
    async def go():
        srv = UsbipServer(FakeBackend())
        r, w = await _connect(srv)
        w.write(OP_HDR.pack(0x0111, OP_REQ_DEVLIST, 0))
        await w.drain()
        got = await r.readexactly(len(pack_devlist(SUMMARY, "1-1")))
        assert got == pack_devlist(SUMMARY, "1-1")
        w.close()
        await srv.stop()
    asyncio.run(go())


def test_import_then_submit_control_in():
    async def go():
        srv = UsbipServer(FakeBackend())
        r, w = await _connect(srv)
        await _import(r, w)
        setup = struct.pack("<BBHHH", 0x80, 6, 0x0100, 0, 18)  # GET_DESCRIPTOR(DEVICE)
        w.write(submit(7, DIR_IN, 0, setup, 18))
        await w.drain()
        hdr = await r.readexactly(HEADER_LEN)
        cmd, seq, devid, direction, ep = BASIC.unpack(hdr[:20])
        status, actual, _sf, _np, _err = struct.unpack(">iIiII", hdr[20:40])
        assert (cmd, seq, status, actual) == (RET_SUBMIT, 7, 0, 18)
        assert await r.readexactly(18) == bytes(range(18))
        w.close()
        await srv.stop()
    asyncio.run(go())


def test_bulk_out_payload_is_consumed():
    async def go():
        srv = UsbipServer(FakeBackend())
        r, w = await _connect(srv)
        await _import(r, w)
        w.write(submit(1, DIR_OUT, 1, length=5, payload=b"hello") + submit(2, DIR_IN, 0, length=18))
        await w.drain()
        h1 = await r.readexactly(HEADER_LEN)
        assert BASIC.unpack(h1[:20])[:2] == (RET_SUBMIT, 1)
        assert struct.unpack(">iI", h1[20:28]) == (0, 5)
        h2 = await r.readexactly(HEADER_LEN + 18)
        assert BASIC.unpack(h2[:20])[:2] == (RET_SUBMIT, 2)
        w.close()
        await srv.stop()
    asyncio.run(go())


def test_unlink_pending_urb():
    async def go():
        be = FakeBackend()
        be.hang = True
        srv = UsbipServer(be)
        r, w = await _connect(srv)
        await _import(r, w)
        w.write(submit(10, DIR_IN, 1, length=64))
        w.write(BASIC.pack(CMD_UNLINK, 11, 0x10002, 0, 0) + struct.pack(">I24x", 10))
        await w.drain()
        hdr = await asyncio.wait_for(r.readexactly(HEADER_LEN), 2)
        cmd, seq = BASIC.unpack(hdr[:20])[:2]
        (status,) = struct.unpack(">i", hdr[20:24])
        assert (cmd, seq, status) == (RET_UNLINK, 11, -errno.ECONNRESET) and status == -104
        w.close()
        await srv.stop()
    asyncio.run(go())


def test_iso_rejected():
    async def go():
        srv = UsbipServer(FakeBackend())
        r, w = await _connect(srv)
        await _import(r, w)
        w.write(submit(3, DIR_IN, 2, length=0, npkt=4))
        await w.drain()
        hdr = await r.readexactly(HEADER_LEN)
        assert struct.unpack(">i", hdr[20:24])[0] == -errno.EINVAL
        w.close()
        await srv.stop()
    asyncio.run(go())
