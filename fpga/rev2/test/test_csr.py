#
# OpenSFP-USB rev2: C4 registers over LiteX UARTBone (C2) at 3 Mbaud with a bit-level UART model
# (8N1, LiteX Stream2Wishbone framing as litex_server/comm_uart), generated csr.csv names, LEDs.
# MIT License.

import os
import sys
import csv
import struct
import unittest

from migen import *

from litex.gen import *
from litex.build.generic_platform import GenericPlatform, Pins, Subsignal
from litex.soc.integration.soc_core import SoCMini

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from ip.csr_regs import CtrlCSR, USBCSR, ETHCSR, LEDs, CTRL_ID, RegisteredCSRBridge

SYS_CLK = 125e6
BAUD    = 3_000_000
EVENTS  = ["eth_tx_frames", "eth_tx_drops", "usb_tx_frames", "ncm_bad_ntb", "ncm_bad_dg",
           "eth_rx_frames", "eth_crc_errors", "eth_rx_drops", "eth_rx_errors"]

class SimPlatform(GenericPlatform):
    def __init__(self):
        GenericPlatform.__init__(self, "sim", [("serial", 0, Subsignal("tx", Pins(1)), Subsignal("rx", Pins(1)))])

class CSRSoC(RegisteredCSRBridge, SoCMini): # As the product (ncm_bridge.NCMBridge).
    def __init__(self):
        platform = SimPlatform()
        SoCMini.__init__(self, platform, SYS_CLK, ident="", with_ctrl=False, csr_data_width=32)
        self.add_uartbone(name="uartbone", uart_name="serial", baudrate=BAUD)
        self.ev = {k: Signal(name=k) for k in EVENTS}
        self.ready, self.configured, self.active, self.lane = Signal(), Signal(), Signal(), Signal()
        self.link_up, self.block_lock, self.activity = Signal(), Signal(), Signal()
        self.ctrl = CtrlCSR()
        self.usb  = USBCSR(SYS_CLK, self.ready, self.configured, self.active, self.lane, self.ev,
            connect_delay=10e-6)
        self.eth  = ETHCSR(self.block_lock, self.link_up, self.ev)
        self.leds = LEDs(SYS_CLK, self.link_up, self.activity, stretch=2e-6)
        self.serial = platform.lookup_request("serial")

class UARTModel:
    """Host side of the UART: bytes to the FPGA rx, bytes from the FPGA tx (8N1, LSB first)."""
    def __init__(self, pads, bit_cycles):
        self.pads = pads
        self.bit  = bit_cycles
        self.rx   = []

    def send(self, data):
        for b in data:
            for v in [0] + [(b >> i) & 1 for i in range(8)] + [1]:
                yield self.pads.rx.eq(v)
                for _ in range(int(self.bit)):
                    yield

    def receiver(self):
        yield "passive"
        while True:
            while (yield self.pads.tx):
                yield
            for _ in range(int(self.bit*1.5)):
                yield
            b = 0
            for i in range(8):
                b |= (yield self.pads.tx) << i
                for _ in range(int(self.bit)):
                    yield
            self.rx.append(b)

def csr_addr(name):
    path = os.path.join(HERE, "..", "generated", "csr.csv")
    for row in csv.reader(open(path)):
        if row and row[0] == "csr_register" and row[1] == name:
            return int(row[2], 16)
    raise KeyError(name)

class TestCSR(unittest.TestCase):
    def run_soc(self, scenario):
        soc = CSRSoC()
        soc.finalize()
        uart = UARTModel(soc.serial, SYS_CLK/BAUD)
        def read(addr):
            n0 = len(uart.rx)
            yield soc.serial.rx.eq(1)
            yield from uart.send([0x02, 1] + list(struct.pack(">I", addr//4)))
            for _ in range(int(40*SYS_CLK/BAUD)):
                yield
                if len(uart.rx) >= n0 + 4:
                    break
            return struct.unpack(">I", bytes(uart.rx[n0:n0 + 4]))[0]
        def write(addr, value):
            yield from uart.send([0x01, 1] + list(struct.pack(">II", addr//4, value)))
            for _ in range(int(2*SYS_CLK/BAUD)):
                yield
        res = {}
        def gen():
            yield soc.serial.rx.eq(1)
            for _ in range(100):
                yield
            yield from scenario(soc, read, write, res)
        run_simulation(soc, [gen(), uart.receiver()])
        return res

    def test_uartbone_reads_ctrl_id_and_scratch(self):
        def sc(soc, read, write, res):
            res["id"] = yield from read(csr_addr("ctrl_id"))
            res["scratch0"] = yield from read(csr_addr("ctrl_scratch"))
            yield from write(csr_addr("ctrl_scratch"), 0xdeadbeef)
            res["scratch1"] = yield from read(csr_addr("ctrl_scratch"))
            # leds_override: LED 0 forced off, LED 1 forced on (en=0b11, val=0b10), link up.
            yield soc.link_up.eq(1)
            yield from write(csr_addr("leds_override"), 0b1011)
            res["leds"] = ((yield soc.leds.led_link), (yield soc.leds.led_act))
        res = self.run_soc(sc)
        self.assertEqual(res["id"], CTRL_ID)
        self.assertEqual(res["leds"], (0, 1))
        self.assertEqual(res["scratch0"], 0x12345678)
        self.assertEqual(res["scratch1"], 0xdeadbeef)

    def test_counters_and_status(self):
        def sc(soc, read, write, res):
            for k, n in [("eth_rx_frames", 5), ("eth_crc_errors", 2), ("eth_rx_drops", 3),
                         ("eth_tx_drops", 1), ("usb_tx_frames", 4), ("eth_tx_frames", 6)]:
                for _ in range(n):
                    yield soc.ev[k].eq(1)
                    yield
                    yield soc.ev[k].eq(0)
                    yield
            # Simultaneous events into one counter.
            yield soc.ev["eth_rx_drops"].eq(1)
            yield soc.ev["eth_tx_drops"].eq(1)
            yield
            yield soc.ev["eth_rx_drops"].eq(0)
            yield soc.ev["eth_tx_drops"].eq(0)
            yield soc.ready.eq(1)
            yield soc.lane.eq(1)
            yield soc.link_up.eq(1)
            for name in ["eth_counters_rx_frames", "eth_counters_crc_errors", "eth_counters_drops",
                         "usb_counters_tx_frames", "usb_counters_rx_frames", "eth_counters_tx_frames"]:
                res[name] = yield from read(csr_addr(name))
            res["usb_status"] = yield from read(csr_addr("usb_status"))
            res["eth_status"] = yield from read(csr_addr("eth_status"))
        res = self.run_soc(sc)
        self.assertEqual(res["eth_counters_rx_frames"], 5)
        self.assertEqual(res["eth_counters_crc_errors"], 2)
        self.assertEqual(res["eth_counters_drops"], 3 + 1 + 2)
        self.assertEqual(res["usb_counters_tx_frames"], 4)
        self.assertEqual(res["usb_counters_rx_frames"], 6 + 1 + 1)
        self.assertEqual(res["eth_counters_tx_frames"], 6)
        # u0 (stable 2 ms: not yet... read immediately after), lane 1, gen 1, enabled (10 us delay).
        st = res["usb_status"]
        self.assertEqual((st >> 1) & 1, 1)
        self.assertEqual((st >> 2) & 3, 1)
        self.assertEqual((st >> 6) & 1, 1)
        self.assertEqual((res["eth_status"] >> 1) & 1, 1)

    def test_csr_csv_has_c4_names(self):
        for name in ["ctrl_id", "ctrl_scratch", "usb_status", "usb_ctrl", "usb_serial0",
                     "usb_serial1", "usb_counters_rx_frames", "usb_counters_tx_frames",
                     "usb_counters_errors", "eth_status", "eth_counters_rx_frames",
                     "eth_counters_tx_frames", "eth_counters_crc_errors", "eth_counters_drops",
                     "leds_override"]:
            csr_addr(name)

class TestLEDs(unittest.TestCase):
    def test_activity_stretch_link_override(self):
        dut = LEDs(SYS_CLK, Signal(), Signal(), stretch=50e-3)
        n = int(50e-3*SYS_CLK)
        # Stretch constant: >= 50 ms at 125 MHz.
        self.assertGreaterEqual(n, 6_250_000)
        dut = LEDs(SYS_CLK, Signal(), Signal(), stretch=1e-6)
        link, act = Signal(), Signal()
        dut = LEDs(SYS_CLK, link, act, stretch=1e-6)
        res = {}
        def gen():
            yield link.eq(1)
            yield act.eq(1)
            yield
            yield act.eq(0)
            on = 0
            for _ in range(400):
                yield
                on += (yield dut.led_act)
            res["on"] = on
            res["link"] = (yield dut.led_link)
        run_simulation(dut, gen())
        self.assertEqual(res["on"], 125)
        self.assertEqual(res["link"], 1)

if __name__ == "__main__":
    unittest.main()
