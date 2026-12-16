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

if __name__ == "__main__":
    unittest.main()
