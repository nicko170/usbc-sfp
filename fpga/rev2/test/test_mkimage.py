#
# OpenSFP-USB rev2: C5 flash image tooling (tools/mkimage.py) vs struct/zlib.
# MIT License.

import os
import struct
import sys
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import mkimage

# image_header_build(&h, 1, 0x000000, 600000, 0xDEADBEEF, 7), firmware/rp2040/tests/test_flash_layout.c
FIRMWARE_VECTOR = "4f5346500100010000000000c0270900efbeadde07000000efa7e6be"

class TestMkimage(unittest.TestCase):
    def test_header_layout(self):
        img = mkimage.build(b"\x11"*1000, "update", 7)
        self.assertEqual(img[0:4], b"OSFP")
        # firmware image_header_t: magic, hdr_version, slot, addr, len, crc, version, hdr_crc
        f = struct.unpack_from("<4sHHIIIII", img, 0)
        self.assertEqual(f[:7], (b"OSFP", 1, 1, 0, 1000, zlib.crc32(b"\x11"*1000), 7))
        self.assertEqual(f[7], zlib.crc32(img[:24]))
        self.assertEqual(len(img), 4096 + 1000)

    def test_header_matches_firmware_vector(self):
        # The same vector is asserted against the C image_header_build() in test_flash_layout.c.
        self.assertEqual(mkimage.pack_header("update", 600000, 0xDEADBEEF, 7).hex(), FIRMWARE_VECTOR)

    def test_crc_matches_zlib(self):
        bs = bytes(range(256))*10
        img = mkimage.build(bs, "golden", 1)
        self.assertEqual(struct.unpack_from("<I", img, 16)[0], zlib.crc32(bs))
        self.assertEqual(mkimage.parse(img)["crc32"], zlib.crc32(bs))

    def test_slot_offsets(self):
        # Gowin Arora V: primary image at 0x0, golden fallback at 0x800000 (UG720 6.1).
        self.assertEqual(mkimage.SLOTS, {"update": 0x000000, "golden": 0x800000})
        self.assertEqual(mkimage.HEADER_ADDR, 0xFFF000)

    def test_rejects_oversize(self):
        with self.assertRaises(ValueError):
            mkimage.build(b"\0"*(0x800000 + 1), "update", 1)
        with self.assertRaises(ValueError):
            mkimage.build(b"\0"*(0xFFF000 - 0x800000 + 1), "golden", 1)

    def test_corrupt_image_detected(self):
        img = bytearray(mkimage.build(b"\x5a"*100, "update", 2))
        img[4096 + 3] ^= 1
        with self.assertRaises(ValueError):
            mkimage.parse(bytes(img))

    def test_fs_conversion(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".fs", delete=False) as f:
            f.write("//comment\n1010010100001111\n11110000\n")
        self.assertEqual(mkimage.read_bitstream(f.name), bytes([0xa5, 0x0f, 0xf0]))
        os.unlink(f.name)

if __name__ == "__main__":
    unittest.main()
