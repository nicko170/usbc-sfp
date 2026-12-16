#!/usr/bin/env python3
# OpenSFP-USB rev2 config flash images (C5, W25Q128JV 16 MB, GW5AT-15 MSPI).
#
# Layout (docs/MULTIBOOT.md, Gowin UG720 6.1 Arora V multi boot): the FPGA loads the bitstream at
# 0x000000 at power-up/RECONFIG_N (update slot) and falls back to the golden bitstream at
# 0x800000 on a configuration error. Header sector at 0xFFF000 (written by the RP2040 updater
# after the update slot): magic b"OSFP", u32 version, u32 length, u32 crc32 (IEEE, zlib) of the
# update bitstream, little-endian.
#
# Image container (img.bin): 4096-byte header sector, then the bitstream bytes (to write at the
# slot offset). Usage:
#   mkimage.py build --bitstream X.fs|X.bin --slot golden|update --version N -o img.bin
#   mkimage.py header img.bin
# MIT License.
import argparse, struct, sys, zlib

MAGIC        = b"OSFP"
HEADER_FMT   = "<4sIII"
HEADER_ADDR  = 0xFFF000
SECTOR       = 4096
SLOTS        = {"update": 0x000000, "golden": 0x800000}
SLOT_SIZE    = {"update": 0x800000, "golden": HEADER_ADDR - 0x800000}

def read_bitstream(path):
    data = open(path, "rb").read()
    if path.endswith(".fs"):
        # Gowin .fs: ASCII lines of '0'/'1' (comment lines start with '/'), MSB first.
        bits = "".join(l.strip() for l in data.decode().splitlines() if l.strip() and l.strip()[0] in "01")
        bits += "0"*((-len(bits)) % 8)
        data = bytes(int(bits[i:i+8], 2) for i in range(0, len(bits), 8))
    return data

def header(version, image):
    h = struct.pack(HEADER_FMT, MAGIC, version, len(image), zlib.crc32(image))
    return h + b"\xff"*(SECTOR - len(h))

def build(bitstream, slot, version):
    if slot not in SLOTS:
        raise ValueError(f"slot: {list(SLOTS)}")
    if len(bitstream) > SLOT_SIZE[slot]:
        raise ValueError(f"bitstream ({len(bitstream)} B) larger than the {slot} slot ({SLOT_SIZE[slot]} B)")
    return header(version, bitstream) + bitstream

def parse(img):
    magic, version, length, crc = struct.unpack_from(HEADER_FMT, img, 0)
    if magic != MAGIC:
        raise ValueError("bad magic")
    body = img[SECTOR:SECTOR + length]
    if len(body) != length or zlib.crc32(body) != crc:
        raise ValueError("length/crc mismatch")
    return {"version": version, "length": length, "crc32": crc}

def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--bitstream", required=True)
    b.add_argument("--slot", required=True, choices=list(SLOTS))
    b.add_argument("--version", required=True, type=int)
    b.add_argument("-o", "--output", required=True)
    h = sub.add_parser("header")
    h.add_argument("image")
    a = p.parse_args()
    if a.cmd == "build":
        img = build(read_bitstream(a.bitstream), a.slot, a.version)
        open(a.output, "wb").write(img)
        print(f"{a.output}: slot {a.slot} @0x{SLOTS[a.slot]:06x}, {len(img) - SECTOR} B, header @0x{HEADER_ADDR:06x}")
    else:
        try:
            print(parse(open(a.image, "rb").read()))
        except ValueError as e:
            print("invalid:", e); sys.exit(1)

if __name__ == "__main__":
    main()
