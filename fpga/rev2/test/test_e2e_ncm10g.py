#
# OpenSFP-USB rev2: end to end USB host model <-> USB3DeviceCore (64-bit) <-> NCM10GDatapath <->
# 10GBASE-R loopback (PCS TX -> PCS RX). References: usb3_pipe host model (test/model/host.py) and
# NTB16 helpers (ntb16, ntb16_linux, parse_ntb16 of test/test_core_cdc_ncm.py), CDC NCM 1.0 values.
# MIT License.

import os
import sys
import random
import struct
import unittest

from migen import *

from litex.gen import *

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "third_party", "usb3_pipe"))

from usb3_core.host_model  import *
from usb3_core.device      import USB3DeviceCore
from usb3_core.bulk        import USB3BulkIN, USB3BulkOUT
from usb3_core.cdc_ncm     import NCM_GET_NTB_PARAMETERS, NCM_SET_NTB_INPUT_SIZE, NCM_GET_NTB_INPUT_SIZE
from usb3_core.descriptors import le32

from test.model.host   import *
from test.model.device import PairsPHY
from test.test_core_cdc_ncm import ntb16, ntb16_linux, parse_ntb16

from ncm_bridge import ncm_descriptors, NCMBridgeConfig
from ip import usb3_overlay
usb3_overlay.install() # Product overlays/patches (ip/usb3_overlay.py).
from ip.datapath10g import NCM10GDatapath
from ip.csr_regs import add_runtime_serial, add_runtime_mac, mac_from_serial
from ip.ncm import add_ntb_input_size_readback

class LoopbackPMA(LiteXModule):
    """PMA model: TX blocks looped to RX (one cycle), clock enable gap every 33 cycles."""
    def __init__(self):
        self.cd_eth_tx = ClockDomain("eth_tx")
        self.cd_eth_rx = ClockDomain("eth_rx")
        self.tx_data   = Signal(64)
        self.tx_header = Signal(2)
        self.tx_ce     = Signal()
        self.rx_data   = Signal(64)
        self.rx_header = Signal(2)
        self.rx_ce     = Signal()
        self.rx_slip   = Signal()
        self.link      = Signal(reset=1) # Line connected.
        count = Signal(6)
        self.sync.eth_tx += If(count == 32, count.eq(0)).Else(count.eq(count + 1))
        self.comb += self.tx_ce.eq(count != 32)
        self.sync.eth_rx += [
            self.rx_data.eq(Mux(self.link, self.tx_data, 0)),
            self.rx_header.eq(Mux(self.link, self.tx_header, 0)),
            self.rx_ce.eq(self.tx_ce),
        ]

class DUT(LiteXModule):
    def __init__(self, cfg, link_words=1):
        self.phy = phy = PHYStandIn()
        dw = 32*link_words
        descriptors = ncm_descriptors(cfg)
        self.core = core = USB3DeviceCore(phy if link_words == 1 else PairsPHY(phy, self, 2),
            125e6/link_words, descriptors,
            endpoints=[
                USB3BulkIN(ept=1,  max_burst=cfg.max_burst, data_width=dw),
                USB3BulkOUT(ept=2, max_burst=cfg.max_burst, data_width=dw, with_zlp=True),
                USB3BulkIN(ept=3,  max_burst=2),
            ])
        eps = core.endpoints
        self.pma = pma = LoopbackPMA()
        self.ncm = NCM10GDatapath(core.ep0, eps[0], eps[1], eps[2], pma,
            bank_words=cfg.bank_words, ring_words=cfg.ring_words, ntb_in_default=cfg.ntb_in_max,
            max_datagrams=cfg.max_datagrams, count_125us=32)
        self.serial0 = Signal(32)
        self.serial1 = Signal(32)
        chars = add_runtime_serial(self, core.ep0, descriptors, self.serial0, self.serial1)
        add_runtime_mac(self, core.ep0, descriptors, chars)
        add_ntb_input_size_readback(self, core.ep0, descriptors, self.ncm.control.ntb_in_size)

def pad60(d):
    return list(d) + [0]*max(0, 60 - len(d))

def send_transfer(host, transfer, seq, zlp=True):
    for i in range(0, len(transfer), 1024):
        chunk = transfer[i:i+1024]
        host.send_hp(dph, length=len(chunk), ept=2, dp_seq=seq)
        host.send(data_packet_payload(chunk))
        seq = (seq + 1) % 32
    if zlp and (len(transfer) % 1024 == 0):
        host.send_hp(dph, length=0, ept=2, dp_seq=seq)
        host.send(data_packet_payload([]))
        seq = (seq + 1) % 32
    return seq

def read_ntbs(host, nframes, seq, res, max_packets=64):
    """Bulk IN packets until nframes datagrams parsed (transfers end with a short packet)."""
    cur = []
    while sum(len(parse_ntb16(n)) for n in res["ntbs"]) < nframes:
        assert max_packets > 0
        max_packets -= 1
        packets, seq = yield from pyhost_bulk_in(host, ept=1, count=1, seq=seq)
        cur += packets[0]
        if len(packets[0]) < 1024:
            res["ntbs"].append(cur)
            cur = []
    return seq

class TestE2ENCM10G(unittest.TestCase):
    link_words = 1
    def run_e2e(self, scenario_fn, cfg=None):
        cfg = cfg or NCMBridgeConfig(bank_words=1024, ring_words=1024, max_burst=4)
        dut  = DUT(cfg, self.link_words)
        host = PyHost(dut.phy)
        res  = {"ntbs": []}
        def scenario():
            yield from pyhost_link_init(host)
            self.assertTrue((yield from pyhost_control_out(host, setup_packet(0x00, 0x09, 1, 0, 0))))
            res["params"] = yield from pyhost_control_in(host,
                setup_packet(0xa1, NCM_GET_NTB_PARAMETERS, 0, 0, 28))
            self.assertTrue((yield from pyhost_control_out(host, setup_packet(0x01, 0x0b, 1, 1, 0))))
            yield from scenario_fn(dut, host, res)
        run_simulation(dut, [host.driver(), host.monitor(), scenario()],
            clocks={"sys": 16, "eth_tx": 16, "eth_rx": 16})
        return res

    def test_round_trip(self):
        rng = random.Random(10)
        frames = [[rng.randrange(256) for _ in range(n)] for n in [1514, 42, 61, 300, 1000, 64]]
        def scenario(dut, host, res):
            self.assertTrue((yield from pyhost_control_out(host,
                setup_packet(0x21, NCM_SET_NTB_INPUT_SIZE, 0, 0, 4), list(le32(16384)))))
            for _ in range(20000):
                if (yield dut.ncm.link_up):
                    break
                yield
            # Notifications (configuration: disconnected; alternate setting 1 with the link up:
            # connected), until the connected pair.
            nseq = 0
            for _ in range(3):
                res["notif"], nseq = yield from pyhost_bulk_in(host, ept=3, count=2, seq=nseq)
                if res["notif"][0][2] == 1:
                    break
            # Bad NTB, Linux style NTB (NDP16 first, padded to dwNtbOutMaxSize, no ZLP), NTB with
            # chained NDP16s at the end.
            bad = ntb16(frames[1:2]); bad[0] ^= 0xff
            seq = send_transfer(host, bad, 0)
            seq = send_transfer(host, ntb16_linux(frames[:4], pad_to=8192), seq, zlp=False)
            seq = send_transfer(host, ntb16(frames[4:], split=1), seq)
            yield from read_ntbs(host, len(frames), 0, res)
            for _ in range(200):
                yield
            res["bad_ntb"] = (yield dut.ncm.ev_tx.ps_bad_ntb.o)
        res = self.run_e2e(scenario)
        p = struct.unpack("<HHIHHHHIHHHH", bytes(res["params"]))
        self.assertEqual(p, (28, 1, 16384, 4, 2, 4, 0, 8192, 4, 2, 4, 0))
        # NETWORK_CONNECTION (connected) then CONNECTION_SPEED_CHANGE (4 Gb/s both ways).
        self.assertEqual(res["notif"][0], [0xa1, 0x00, 1, 0, 0, 0, 0, 0])
        self.assertEqual(struct.unpack("<II", bytes(res["notif"][1][8:16])), (4_000_000_000,)*2)
        got = [d for n in res["ntbs"] for d in parse_ntb16(n)]
        self.assertEqual(got, [pad60(f) for f in frames])
        # wSequence increments per NTB, lengths within the input size, never a 1024 multiple.
        seqs = [struct.unpack_from("<H", bytes(n), 6)[0] for n in res["ntbs"]]
        self.assertEqual(seqs, list(range(len(res["ntbs"]))))
        for n in res["ntbs"]:
            self.assertTrue(len(n) <= 16384 and len(n) % 1024 != 0)

    def test_set_ntb_input_size_respected(self):
        rng = random.Random(13)
        frames = [[rng.randrange(256) for _ in range(n)] for n in [700, 700, 700, 1514, 100, 100]]
        def scenario(dut, host, res):
            # Linux cdc_ncm order: alternate setting 0, SET_NTB_INPUT_SIZE, alternate setting 1.
            self.assertTrue((yield from pyhost_control_out(host, setup_packet(0x01, 0x0b, 0, 1, 0))))
            self.assertTrue((yield from pyhost_control_out(host,
                setup_packet(0x21, NCM_SET_NTB_INPUT_SIZE, 0, 0, 4), list(le32(2048)))))
            self.assertTrue((yield from pyhost_control_out(host, setup_packet(0x01, 0x0b, 1, 1, 0))))
            for _ in range(20000):
                if (yield dut.ncm.link_up):
                    break
                yield
            seq = send_transfer(host, ntb16_linux(frames), 0)
            # Let the frames queue in the ring before reading (multi-datagram NTBs possible).
            for _ in range(3000):
                yield
            yield from read_ntbs(host, len(frames), 0, res)
        res = self.run_e2e(scenario)
        got = [d for n in res["ntbs"] for d in parse_ntb16(n)]
        self.assertEqual(got, [pad60(f) for f in frames])
        self.assertTrue(all(len(n) <= 2048 for n in res["ntbs"]))
        self.assertTrue(any(len(parse_ntb16(n)) > 1 for n in res["ntbs"]))

    def test_get_ntb_input_size_reads_back(self):
        # NCM 1.0 6.2.8: GET_NTB_INPUT_SIZE returns the current dwNtbInMaxSize (after a host SET),
        # the default again after alternate setting 0 (7.2).
        def get(host):
            r = yield from pyhost_control_in(host, setup_packet(0xa1, NCM_GET_NTB_INPUT_SIZE, 0, 0, 4))
            return struct.unpack("<I", bytes(r))[0]
        def scenario(dut, host, res):
            res["default"] = yield from get(host)
            self.assertTrue((yield from pyhost_control_out(host,
                setup_packet(0x21, NCM_SET_NTB_INPUT_SIZE, 0, 0, 4), list(le32(4096)))))
            res["set"] = yield from get(host)
            self.assertTrue((yield from pyhost_control_out(host,
                setup_packet(0x21, NCM_SET_NTB_INPUT_SIZE, 0, 0, 4), list(le32(100000)))))
            res["clamped"] = yield from get(host)
            self.assertTrue((yield from pyhost_control_out(host, setup_packet(0x01, 0x0b, 0, 1, 0))))
            res["alt0"] = yield from get(host)
        res = self.run_e2e(scenario)
        self.assertEqual((res["default"], res["set"], res["clamped"], res["alt0"]),
            (16384, 4096, 16384, 16384))

class TestE2ENCM10GWide(TestE2ENCM10G):
    link_words = 2

class TestSerial(unittest.TestCase):
    def test_serial_descriptor_runtime_and_fallback(self):
        cfg = NCMBridgeConfig(bank_words=256, ring_words=512)
        dut  = DUT(cfg, 1)
        host = PyHost(dut.phy)
        res  = {}
        def utf16(s):
            return [34, 3] + [b for c in s for b in (ord(c), 0)]
        def scenario():
            yield from pyhost_link_init(host)
            res["fallback"] = yield from pyhost_control_in(host, setup_packet(0x80, 0x06, 0x0303, 0x0409, 255))
            yield dut.serial0.eq(0x01234567)
            yield dut.serial1.eq(0x89abcdef)
            res["runtime"] = yield from pyhost_control_in(host, setup_packet(0x80, 0x06, 0x0303, 0x0409, 255))
            res["product"] = yield from pyhost_control_in(host, setup_packet(0x80, 0x06, 0x0302, 0x0409, 255))
            res["device"]  = yield from pyhost_control_in(host, setup_packet(0x80, 0x06, 0x0100, 0, 18))
        run_simulation(dut, [host.driver(), host.monitor(), scenario()],
            clocks={"sys": 16, "eth_tx": 16, "eth_rx": 16})
        self.assertEqual(res["fallback"], utf16("0000000000000000"))
        self.assertEqual(res["runtime"], utf16("0123456789ABCDEF"))
        self.assertEqual(bytes(res["product"][2::2]).decode(), "OpenSFP-USB NCM")
        d = bytes(res["device"])
        self.assertEqual(struct.unpack_from("<HHH", d, 2)[0], 0x0320)   # bcdUSB.
        self.assertEqual(struct.unpack_from("<HH", d, 8), (0x1209, 0xf1be)) # C6.

    def test_mac_address_from_serial(self):
        # Regression (kernel harness, sim/ncm_dut): every board reported iMACAddress 02ECCC000001,
        # two adapters on one LAN collided. Now derived from the serial the RP2040 writes.
        cfg = NCMBridgeConfig(bank_words=256, ring_words=512)
        dut  = DUT(cfg, 1)
        host = PyHost(dut.phy)
        res  = {}
        def string(r):
            return bytes(r[2::2]).decode()
        def scenario():
            yield from pyhost_link_init(host)
            res["fallback"] = yield from pyhost_control_in(host, setup_packet(0x80, 0x06, 0x0304, 0x0409, 255))
            yield dut.serial0.eq(0xe6614103)
            yield dut.serial1.eq(0xe7452d2f)
            res["runtime"] = yield from pyhost_control_in(host, setup_packet(0x80, 0x06, 0x0304, 0x0409, 255))
            # Short read (as Linux usb_string's first 2/255-byte reads may be): truncated, same data.
            res["short"]   = yield from pyhost_control_in(host, setup_packet(0x80, 0x06, 0x0304, 0x0409, 10))
            res["serial"]  = yield from pyhost_control_in(host, setup_packet(0x80, 0x06, 0x0303, 0x0409, 255))
            res["status"]  = yield from pyhost_control_in(host, setup_packet(0x80, 0x00, 0, 0, 2))
            res["config"]  = yield from pyhost_control_in(host, setup_packet(0x80, 0x06, 0x0200, 0, 9))
        run_simulation(dut, [host.driver(), host.monitor(), scenario()],
            clocks={"sys": 16, "eth_tx": 16, "eth_rx": 16})
        self.assertEqual(res["fallback"][:2], [26, 3])
        self.assertEqual(string(res["fallback"]), "020000000000")
        mac = mac_from_serial(0xe6614103e7452d2f)
        self.assertEqual(mac, 0x0203e7452d2f)
        self.assertEqual(string(res["runtime"]), "0203E7452D2F")
        self.assertEqual(res["short"], res["runtime"][:10])
        self.assertEqual(string(res["serial"]), "E6614103E7452D2F")
        # Locally administered unicast.
        self.assertEqual((mac >> 40) & 3, 2)
        # Regression: bmAttributes said self-powered (0xc0) while GET_STATUS(Device) said
        # bus-powered: bus-powered both (the adapter runs from VBUS only).
        self.assertEqual(res["config"][7], 0x80)
        self.assertEqual(res["status"][0] & 1, 0)

if __name__ == "__main__":
    unittest.main()
