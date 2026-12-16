#
# OpenSFP-USB rev A: the sized NCM function (ncm_bridge.NCMFunction) on a 64-bit Link Layer (Bulk
# endpoints at 64 bits, 32-bit function through usb3_core's endpoint converters, as on hardware),
# driven by usb3_pipe's reactive Python host (scenario of usb3_pipe test/test_core_cdc_ncm.py with
# the configured NTB sizes). MIT License.
#
# Run: cd third_party/usb3_pipe && ../../.venv/bin/python -m pytest ../../fpga/rev2/test -v
#      (usb3_pipe's test/ package provides the host model.)

import os
import sys
import struct
import unittest

from migen import *
from litex.gen import *
from litex.soc.interconnect import stream

REV2 = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
USB3 = os.path.abspath(os.path.join(REV2, "..", "..", "third_party", "usb3_pipe"))
sys.path[:0] = [REV2, USB3]

from usb3_core.host_model  import *
from usb3_core.common      import endpoint_layout
from usb3_core.device      import USB3DeviceCore
from usb3_core.bulk        import USB3BulkIN, USB3BulkOUT, bulk_endpoint_32
from usb3_core.descriptors import USB3Descriptors, DEVICE_CLASS_IAD
from usb3_core.cdc_ecm     import add_cdc_ecm_strings
from usb3_core.cdc_ncm     import *
from test.model.host       import *
from test.model.device     import PairsPHY
from test.test_core_cdc_ncm import ntb16, ntb16_linux, parse_ntb16

from ncm_bridge import NCMFunction, REVA, BASELINE

class DUT(LiteXModule):
    def __init__(self, cfg, link_words=2):
        self.phy = phy = PHYStandIn()
        core_phy = phy if link_words == 1 else PairsPHY(phy, self, link_words)
        dw = 32*link_words
        descriptors = USB3Descriptors(device_class=DEVICE_CLASS_IAD)
        mac = add_cdc_ecm_strings(descriptors, 0x02eccc000001)
        descriptors.interfaces = cdc_ncm_interfaces(0, notif_ept=3, in_ept=1, out_ept=2,
            mac_string=mac, max_burst=cfg.max_burst)
        add_cdc_ncm_requests(descriptors, ntb_in_max_size=cfg.ntb_in_max_size,
            ntb_out_max_size=cfg.ntb_out_max_size)
        self.core = core = USB3DeviceCore(core_phy, 125e6, descriptors, endpoints=[
            USB3BulkIN(ept=1,  max_burst=cfg.max_burst, data_width=dw),
            USB3BulkOUT(ept=2, max_burst=cfg.max_burst, data_width=dw, with_zlp=True),
            USB3BulkIN(ept=3,  max_burst=2),
        ], with_ep0_handler=cfg.ep0_handler, crc32_cascade=cfg.crc32_cascade)
        eps = core.endpoints
        self.ncm  = ncm  = NCMFunction(core.ep0, bulk_endpoint_32(self, eps[0]),
            bulk_endpoint_32(self, eps[1]), eps[2], cfg)
        self.echo = echo = stream.SyncFIFO(endpoint_layout(32), 512, buffered=True)
        self.comb += [ncm.source.connect(echo.sink), echo.source.connect(ncm.sink)]

class TestNCMFunction(unittest.TestCase):
    cfg        = REVA
    link_words = 2

    def test_ntbs(self):
        cfg  = self.cfg
        dut  = DUT(cfg, self.link_words)
        host = PyHost(dut.phy)
        frames = [
            [(3*i + 1) & 0xff for i in range(1514)],
            [(5*i + 2) & 0xff for i in range(61)],
            [(7*i + 3) & 0xff for i in range(300)],
        ]
        res = {}

        def send(transfer, seq, zlp=True):
            # Bulk OUT with flow control (as an xHCI): one packet, then its ACK TP (NumP: free
            # packet slots); NumP 0 -> wait for the ERDY before the next packet. (usb3_pipe's
            # test_core_cdc_ncm.py sends back to back, valid only while the NTB fits in max_burst.)
            chunks = [transfer[i:i+1024] for i in range(0, len(transfer), 1024)]
            if zlp and (len(transfer) % 1024 == 0):
                chunks.append([])
            for chunk in chunks:
                n0 = len(host.hps)
                host.send_hp(dph, length=len(chunk), ept=2, dp_seq=seq)
                host.send(data_packet_payload(chunk))
                seq = (seq + 1) % 32
                def ack():
                    for hp in host.hps[n0:]:
                        f = tp_fields(hp)
                        if f["type"] == 0x04 and f["ept"] == 2 and f["subtype"] == TP_SUB_ACK and f["seq"] == seq:
                            return f
                yield from host.wait(lambda: ack() is not None)
                if ack()["nump"] == 0:
                    n1 = len(host.hps)
                    yield from host.wait(lambda: any(tp_fields(hp)["type"] == 0x04 and
                        tp_fields(hp)["subtype"] == TP_SUB_ERDY and tp_fields(hp)["ept"] == 2
                        for hp in host.hps[n0:]))
            return seq

        def scenario():
            yield from pyhost_link_init(host)
            self.assertTrue((yield from pyhost_control_out(host, setup_packet(0x00, 0x09, 1, 0, 0))))
            res["params"] = yield from pyhost_control_in(host,
                setup_packet(0xa1, NCM_GET_NTB_PARAMETERS, 0, 0, 28))
            self.assertTrue((yield from pyhost_control_out(host, setup_packet(0x01, 0x0b, 1, 1, 0))))
            self.assertTrue((yield from pyhost_control_out(host,
                setup_packet(0x21, NCM_SET_NTB_INPUT_SIZE, 0, 0, 4), list(le32(cfg.ntb_in_max_size)))))
            yield from pyhost_bulk_in(host, ept=3, count=2, seq=0)
            bad = ntb16(frames[1:2])
            bad[0] ^= 0xff
            seq = yield from send(bad, 0)
            seq = yield from send(ntb16(frames, split=2), seq)
            # Linux cdc_ncm style: padded to dwNtbOutMaxSize, no zero-length packet.
            seq = yield from send(ntb16_linux([frames[1]], pad_to=cfg.ntb_out_max_size), seq, zlp=False)
            packets, _ = yield from pyhost_bulk_in(host, ept=1, count=5, seq=0, nump=cfg.max_burst)
            res["in"] = packets
        run_pyhost(dut, host, scenario())

        p = res["params"]
        self.assertEqual(struct.unpack("<HHIHHHHIHHHH", bytes(p)),
            (28, 1, cfg.ntb_in_max_size, 4, 2, 4, 0, cfg.ntb_out_max_size, 4, 2, 4, 0))
        p = res["in"]
        self.assertEqual([len(x) for x in p], [1024, 1514 + 28 - 1024, 61 + 28, 300 + 28, 61 + 28])
        ntbs = [p[0] + p[1], p[2], p[3], p[4]]
        self.assertEqual([parse_ntb16(n) for n in ntbs], [[f] for f in frames + [frames[1]]])
        self.assertEqual(dut.ncm.parser.errors.reset.value, 0)

class TestNCMFunctionBaseline(TestNCMFunction):
    cfg = BASELINE

class TestNCMFunctionRevA32(TestNCMFunction):
    link_words = 1

if __name__ == "__main__":
    unittest.main()
