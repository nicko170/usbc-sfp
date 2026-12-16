#
# OpenSFP-USB rev2: bring-up images (bringup.py) elaborate with the C4 ctrl block and their CSRs,
# and every bitstream named in docs/BRINGUP.md is produced by a make target (BRINGUP_IMAGES.md).
# MIT License.

import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REV2 = os.path.join(HERE, "..")
ROOT = os.path.join(REV2, "..", "..")
sys.path.insert(0, REV2)

# Bitstream file name -> (make target, output path relative to fpga/rev2).
OUTPUTS = {
    "heartbeat.fs"   : ("bringup-heartbeat", "build/bringup/heartbeat.fs"),
    "prbs.fs"        : ("bringup-prbs",      "build/bringup/prbs.fs"),
    "usbloop.fs"     : ("bringup-usbloop",   "build/bringup/usbloop.fs"),
    "opensfp_rev2.fs": ("product",           "build/product/opensfp_rev2.fs"),
}

class TestBringupDocs(unittest.TestCase):
    def test_bringup_md_bitstreams_have_targets(self):
        doc = open(os.path.join(ROOT, "docs", "BRINGUP.md")).read()
        names = set(re.findall(r"([A-Za-z0-9_]+\.fs)\b", doc))
        self.assertTrue(names)
        mk  = open(os.path.join(REV2, "Makefile")).read()
        img = open(os.path.join(REV2, "docs", "BRINGUP_IMAGES.md")).read()
        for n in names:
            self.assertIn(n, OUTPUTS, f"docs/BRINGUP.md names {n}: no make target produces it")
            target, out = OUTPUTS[n]
            self.assertIn(f"`make -C fpga/rev2 {target}`", img)
            self.assertIn(out, img)
        self.assertIn("$(BRINGUP_TARGETS): bringup-%:", mk)
        self.assertIn("cp $(BUILD)/bringup/$*/gateware/impl/pnr/project.fs $(BUILD)/bringup/$*.fs", mk)

class TestBringupElaborate(unittest.TestCase):
    def test_images_elaborate_with_ids_and_csrs(self):
        from bringup import BringupSoC, IMAGE_IDS
        from rev2_platform import Platform
        for image, regs in [("heartbeat", ["ctrl_id", "ctrl_scratch", "ctrl_cycles", "leds_override"]),
                            ("prbs", ["eth2_control", "eth2_rx_prbs_errors", "prbs2_blocks",
                                      "eth3_control", "eth3_rx_prbs_errors", "prbs3_status"]),
                            ("usbloop", ["usb_status", "usb_ctrl"])]:
            soc = BringupSoC(Platform(), image)
            soc.finalize()
            csrs = []
            for name, region in soc.csr_regions.items():
                for c in region.obj:
                    csrs.append(f"{name}_{c.name}")
            for r in regs:
                self.assertIn(r, csrs, f"{image}: {r}")
            self.assertEqual(soc.ctrl._id.status.reset.value, IMAGE_IDS[image])

if __name__ == "__main__":
    unittest.main()
