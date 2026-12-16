#!/usr/bin/env python3
# OpenSFP-USB rev2 config flash images (C5, W25Q128JV 16 MB, GW5AT-15 MSPI).
#
# Layout (docs/MULTIBOOT.md, Gowin UG720 6.1 Arora V multi boot): the FPGA loads the bitstream at
# 0x000000 at power-up/RECONFIG_N (update slot) and falls back to the golden bitstream at
# 0x800000 on a configuration error. Header sector at 0xFFF000 (written by the RP2040 updater
# after the update slot) is byte-identical to firmware/rp2040/src/image_header.h (image_header_t, 28
# bytes, little-endian): magic "OSFP", u16 hdr_version 1, u16 slot (1 update, 0 golden), u32 image_addr,
# u32 image_len, u32 image_crc32 (IEEE, zlib), u32 image_version, u32 hdr_crc32 (zlib, over the first
# 24 bytes). The header describes the update image; the RP2040 never writes a golden header in this layout.
#
# Image container (img.bin): 4096-byte header sector, then the bitstream bytes (to write at the
# slot offset). Usage:
#   mkimage.py build --bitstream X.fs|X.bin --slot golden|update --version N -o img.bin
#   mkimage.py header img.bin
# MIT License.
import argparse, struct, sys, zlib

MAGIC        = b"OSFP"
HEADER_FMT   = "<4sHHIIIII"   # == firmware image_header_t
HDR_VERSION  = 1
SLOT_ID      = {"update": 1, "golden": 0}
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

def pack_header(slot, length, crc, version):
    """firmware image_header_t (28 bytes) for an image of `length` bytes with CRC-32 `crc`."""
    h = struct.pack(HEADER_FMT[:-1], MAGIC, HDR_VERSION, SLOT_ID[slot], SLOTS[slot], length, crc, version)
    return h + struct.pack("<I", zlib.crc32(h))

def header(version, image, slot="update"):
    h = pack_header(slot, len(image), zlib.crc32(image), version)
    return h + b"\xff"*(SECTOR - len(h))

def build(bitstream, slot, version):
    if slot not in SLOTS:
        raise ValueError(f"slot: {list(SLOTS)}")
    if len(bitstream) > SLOT_SIZE[slot]:
        raise ValueError(f"bitstream ({len(bitstream)} B) larger than the {slot} slot ({SLOT_SIZE[slot]} B)")
    return header(version, bitstream, slot) + bitstream

def parse(img):
    size = struct.calcsize(HEADER_FMT)
    magic, hv, slot, addr, length, crc, version, hcrc = struct.unpack_from(HEADER_FMT, img, 0)
    if magic != MAGIC or hv != HDR_VERSION:
        raise ValueError("bad magic")
    if zlib.crc32(img[:size - 4]) != hcrc:
        raise ValueError("header crc mismatch")
    body = img[SECTOR:SECTOR + length]
    if len(body) != length or zlib.crc32(body) != crc:
        raise ValueError("length/crc mismatch")
    return {"version": version, "length": length, "crc32": crc, "slot": slot, "addr": addr}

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
