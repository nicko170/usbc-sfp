#
# OpenSFP-USB rev2: usb3_pipe source patches (ip/usb3_srcpatch.py) apply to the pinned upstream and
# are what the device core instantiates. Behaviour: make upstream (link-layer suites, recovery /
# sequence-error tests) and the e2e host-model tests run with the patches installed.
# MIT License.

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

class TestSrcPatch(unittest.TestCase):
    def test_link_patch_applied_and_rebound(self):
        import usb3_core.device as device
        import usb3_core.link as link
        from ip import usb3_overlay
        usb3_overlay.install()
        self.assertTrue(link._opensfp_srcpatch)
        self.assertIs(device.USB3LinkLayer, link.USB3LinkLayer)
        self.assertIn("hp_seq_ok", link.USB3LinkLayer.__init__.__code__.co_varnames)

    def test_protocol_patch_applied(self):
        import usb3_core.device as device
        import usb3_core.protocol as protocol
        from ip import usb3_overlay
        usb3_overlay.install()
        self.assertTrue(protocol._opensfp_srcpatch)
        self.assertIs(device.USB3ProtocolLayer, protocol.USB3ProtocolLayer)

    def test_rx_crc_residues_match_zlib(self):
        # Residues of data + CRC + zeros(4 - r), r = length % 4: independent of the data (asserted
        # in rx_crc_residues on two payloads, CRC vs zlib); r = 0 is the standard CRC-32 residue.
        from ip.usb3_srcpatch import rx_crc_residues
        res = rx_crc_residues()
        self.assertEqual(res[0], 0x2144df1c)
        self.assertEqual(len(set(res)), 4)

    def test_link_rx_dpp_crc_residue_check(self):
        # Link Layer (link_words=1, patched): DPPs of every length % 4 accepted with a good CRC,
        # rejected with one bit flipped in the data, in the CRC, or in the last CRC byte (the DPP
        # end word, its DPPEND bytes masked); the parser stays in sync (next DPPs received).
        import random
        from migen import run_simulation, passive
        from ip import usb3_overlay
        usb3_overlay.install()
        from usb3_core.common import TT_BULK
        from usb3_core.host_model import (PHYStandIn, dph, data_packet_payload, link_command,
            LGOOD, LCRD, LCRD2)
        from usb3_core.link import USB3LinkLayer
        from litex.gen import LiteXModule
        from migen import Signal

        class DUT(LiteXModule):
            def __init__(self):
                self.phy = phy = PHYStandIn()
                phy.ssp_capable = True
                phy.gen2_active = Signal(reset=1)
                self.link = USB3LinkLayer(phy, sys_clk_freq=125e6, ssp_tt={2: TT_BULK})

        rng  = random.Random(7)
        dut  = DUT()
        link, phy = dut.link, dut.phy
        words = link_command(LGOOD(15))
        for x in range(4):
            words += link_command(LCRD(x)) + link_command(LCRD2(x))
        expected, seq = [], 0
        for n in [0, 1, 2, 3, 4, 5, 6, 7, 8, 13, 14, 63]:
            payload = [rng.randrange(256) for _ in range(n)]
            dpp = data_packet_payload(payload)
            # Corruptions: data bit (n > 0), CRC bit (first CRC byte), last CRC byte.
            crc_pos  = n            # Byte offset of the CRC in the DPP data words.
            variants = [None, crc_pos, crc_pos + 3] + ([0] if n else [])
            for corrupt in variants:
                w = list(dpp)
                if corrupt is not None:
                    i = 1 + corrupt//4 # Word 0: SDP framing.
                    d, c = w[i]
                    w[i] = (d ^ (1 << (8*(3 - corrupt % 4) + 2)), c) # Symbol 0 on data[24:32].
                words += dph(seq % 16, n, ept=2, tt=TT_BULK) + w
                expected.append(corrupt is None)
                seq += 1
        status = []

        def host():
            yield phy.polling_idle.eq(1)
            yield
            yield phy.polling_idle.eq(0)
            yield phy.u0.eq(1)
            yield phy.sink.ready.eq(1)
            for d, c in words:
                yield phy.source.valid.eq(1)
                yield phy.source.data.eq(d)
                yield phy.source.ctrl.eq(c)
                yield
                while not (yield phy.source.ready):
                    yield
            yield phy.source.valid.eq(0)
            for _ in range(512):
                yield

        @passive
        def monitor():
            yield link.rx_hp.ready.eq(1)
            while True:
                if (yield link.rx_dpp_done):
                    status.append(bool((yield link.rx_dpp_ok)))
                yield

        run_simulation(dut, [host(), monitor()])
        self.assertEqual(status, expected)

    def test_ltssm_state_decodes(self):
        # The registered LTSSM status (ip/usb3_srcpatch.py "usb3_pipe.phy") equals the comb decode
        # iff each output is assigned 1 unconditionally in exactly its listed states and assigned
        # nowhere else (other states, conditions, LTSSM comb): checked on the FSM actions.
        from migen.fhdl.structure import _Assign, If, Case
        from ip import usb3_overlay
        usb3_overlay.install()
        from ip.usb3_srcpatch import LTSSM_STATE_DECODES, LTSSM_PIPE_STATE_DECODES
        from usb3_pipe.ltssm import USB3LTSSM
        ltssm = USB3LTSSM(sys_clk_freq=125e6)

        def walk(stmts, top, out):
            for st in (stmts if isinstance(stmts, (list, tuple)) else [stmts]):
                if isinstance(st, (list, tuple)):
                    walk(st, top, out)
                elif isinstance(st, _Assign):
                    out.append((st.l, st.r, top))
                elif isinstance(st, If):
                    walk(st.t, False, out)
                    walk(st.f, False, out)
                elif isinstance(st, Case):
                    for v in st.cases.values():
                        walk(v, False, out)
        for name, states in {**LTSSM_STATE_DECODES, **LTSSM_PIPE_STATE_DECODES}.items():
            sig = getattr(ltssm, name)
            found = {}
            for state, stmts in ltssm.fsm.actions.items():
                out = []
                walk(stmts, True, out)
                for l, r, top in out:
                    if l is sig:
                        found.setdefault(state, []).append((getattr(r, "value", None), top))
            self.assertEqual(sorted(found), sorted(states), name)
            for state in states:
                self.assertEqual(found[state], [(1, True)], (name, state))
            out = []
            walk(ltssm._fragment.comb, True, out)
            self.assertFalse([1 for l, r, top in out if l is sig], name)

if __name__ == "__main__":
    unittest.main()
