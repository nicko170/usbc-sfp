#
# OpenSFP-USB rev2: cocotb tests of the endpoint-level simulation top (sim/ncm_endpoints_top.py).
# References: USB 3.2 descriptor values (bcdUSB 0x0320), C6 identity, NTB16 from the usb3_pipe test
# helpers (test/test_core_cdc_ncm.py), zlib FCS on the XGMII frame.
# MIT License.

import os
import sys
import struct
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "third_party", "usb3_pipe"))
from test.test_core_cdc_ncm import ntb16

async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 16, unit="ns").start())
    for s in ["setup_valid", "ctrl_out_valid", "bulk_out_valid"]:
        getattr(dut, s).value = 0
    dut.ctrl_in_ready.value = 1
    dut.bulk_in_ready.value = 1
    dut.intr_in_ready.value = 1
    dut.xgmii_rxd.value = 0x0707070707070707
    dut.xgmii_rxc.value = 0xff
    dut.rst.value = 1
    for _ in range(5):
        await RisingEdge(dut.clk)
    dut.rst.value = 0
    for _ in range(5):
        await RisingEdge(dut.clk)

async def control(dut, setup, data=None):
    """Returns (status, IN data bytes)."""
    dut.setup_data.value = int.from_bytes(bytes(setup), "little")
    dut.setup_valid.value = 1
    await RisingEdge(dut.clk)
    dut.setup_valid.value = 0
    rx = []
    words = [] if data is None else [data[i:i+4] for i in range(0, len(data), 4)]
    for _ in range(2000):
        if words:
            w = words[0]
            dut.ctrl_out_valid.value = 1
            dut.ctrl_out_data.value = int.from_bytes(bytes(w) + bytes(4 - len(w)), "little")
            dut.ctrl_out_be.value = (1 << len(w)) - 1
            dut.ctrl_out_last.value = int(len(words) == 1)
        await ReadOnly()
        sent = words and int(dut.ctrl_out_ready.value)
        if int(dut.ctrl_in_valid.value):
            be = int(dut.ctrl_in_be.value)
            rx += list(int(dut.ctrl_in_data.value).to_bytes(4, "little")[:bin(be).count("1")])
        done = int(dut.ctrl_done.value)
        status = int(dut.ctrl_status.value)
        await RisingEdge(dut.clk)
        if sent:
            words.pop(0)
            if not words:
                dut.ctrl_out_valid.value = 0
        if done:
            return status, rx
    raise TimeoutError

def setup(bm, br, wv, wi, wl):
    return list(struct.pack("<BBHHH", bm, br, wv, wi, wl))

@cocotb.test()
async def test_get_device_descriptor(dut):
    await reset(dut)
    st, d = await control(dut, setup(0x80, 0x06, 0x0100, 0, 0x12))
    assert st == 0 and len(d) == 18
    bcd, = struct.unpack_from("<H", bytes(d), 2)
    vid, pid = struct.unpack_from("<HH", bytes(d), 8)
    assert (bcd, vid, pid) == (0x0320, 0x1209, 0xf1be), (hex(bcd), hex(vid), hex(pid))

@cocotb.test()
async def test_set_configuration_and_ncm_alt1(dut):
    await reset(dut)
    assert (await control(dut, setup(0x00, 0x09, 1, 0, 0)))[0] == 0
    assert (await control(dut, setup(0x01, 0x0b, 1, 1, 0)))[0] == 0
    st, alt = await control(dut, setup(0x81, 0x0a, 0, 1, 1))
    assert st == 0 and alt == [1]
    # Unsupported request: STALL.
    assert (await control(dut, setup(0xc0, 0x55, 0, 0, 4)))[0] == 1

@cocotb.test()
async def test_ntb_input_size_set_then_get(dut):
    # NCM 1.0 6.2.7/6.2.8: GET_NTB_INPUT_SIZE returns the value the host SET (default 16384).
    await reset(dut)
    await control(dut, setup(0x00, 0x09, 1, 0, 0))
    st, d = await control(dut, setup(0xa1, 0x85, 0, 0, 4))
    assert st == 0 and struct.unpack("<I", bytes(d))[0] == 16384, d
    st, _ = await control(dut, setup(0x21, 0x86, 0, 0, 4), list(struct.pack("<I", 8192)))
    assert st == 0
    for _ in range(4):
        await RisingEdge(dut.clk)
    st, d = await control(dut, setup(0xa1, 0x85, 0, 0, 4))
    assert st == 0 and struct.unpack("<I", bytes(d))[0] == 8192, d

@cocotb.test()
async def test_bulk_out_ntb_appears_on_xgmii(dut):
    await reset(dut)
    await control(dut, setup(0x00, 0x09, 1, 0, 0))
    await control(dut, setup(0x01, 0x0b, 1, 1, 0))
    for _ in range(4000):
        await RisingEdge(dut.clk)
        if int(dut.link_up.value):
            break
    assert int(dut.link_up.value) == 1
    frame = bytes(range(64))
    ntb = ntb16([list(frame)])
    words = [ntb[i:i+4] for i in range(0, len(ntb), 4)]
    seen = []
    async def monitor():
        cur = None
        while True:
            await RisingEdge(dut.clk)
            d, c = int(dut.xgmii_txd.value), int(dut.xgmii_txc.value)
            for lane in range(8):
                b, k = (d >> (8*lane)) & 0xff, (c >> lane) & 1
                if cur is None:
                    if k and b == 0xfb:
                        cur = []
                elif k:
                    seen.append(bytes(cur)); cur = None
                else:
                    cur.append(b)
    cocotb.start_soon(monitor())
    for j, w in enumerate(words):
        dut.bulk_out_valid.value = 1
        dut.bulk_out_data.value = int.from_bytes(bytes(w) + bytes(4 - len(w)), "little")
        dut.bulk_out_be.value = (1 << len(w)) - 1
        dut.bulk_out_last.value = int(j == len(words) - 1)
        await RisingEdge(dut.clk)
        while not int(dut.bulk_out_ready.value):
            await RisingEdge(dut.clk)
    dut.bulk_out_valid.value = 0
    for _ in range(400):
        await RisingEdge(dut.clk)
    assert len(seen) == 1, seen
    body = seen[0][7:] # After 55x6 D5.
    assert seen[0][:7] == bytes([0x55]*6 + [0xd5])
    assert body[:-4] == frame
    assert zlib.crc32(body[:-4]) == int.from_bytes(body[-4:], "little")
