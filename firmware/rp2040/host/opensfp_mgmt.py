#!/usr/bin/env python3
"""OpenSFP-USB rev2 — host tool for the RP2040 management interface ("OpenSFP Mgmt").

Mirrors firmware/rp2040/src/frame.h + mgmt_proto.h. Needs pyusb (`pip install pyusb`) for device
access; `selftest` runs without it (checks framing against the firmware's golden vector).

  opensfp_mgmt.py info
  opensfp_mgmt.py fpga [status|reconfig|on|off]
  opensfp_mgmt.py sfp [status|a0|a2|tx-on|tx-off]
  opensfp_mgmt.py flash-write design.fs|design.bin [--golden] [--addr A] [--no-reconfig]
  opensfp_mgmt.py power | image-info
  opensfp_mgmt.py flash-read out.bin --addr 0 --len 1048576
  opensfp_mgmt.py reg-read 0x4 [count] | reg-write 0x4 0x12345678
  opensfp_mgmt.py reboot [--bootsel]

JTAG instead goes through openFPGALoader:  openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5 ...
MIT License
"""
import argparse
import binascii
import struct
import sys
import time

VID, PID = 0x1209, 0xF1A5
PROTO_VERSION = 2
MAGIC = b"SF"
HDR = struct.Struct("<2sBBBBH")
MAX_PAYLOAD = 1024
RESP = 0x80

CMD = dict(INFO=0x01, REBOOT=0x02, FLASH_ACQUIRE=0x10, FLASH_RELEASE=0x11, FLASH_ERASE=0x12,
           FLASH_WRITE=0x13, FLASH_READ=0x14, FLASH_CRC32=0x15, IMAGE_COMMIT=0x16, IMAGE_INFO=0x17, FPGA_STATUS=0x20,
           FPGA_RECONFIG=0x21, FPGA_POWER=0x22, SFP_STATUS=0x30, SFP_READ=0x31, SFP_CTRL=0x32, POWER_STATUS=0x33,
           FPGA_REG_READ=0x40, FPGA_REG_WRITE=0x41)
STATUS = ["OK", "BAD_CMD", "BAD_LEN", "BAD_ARG", "NOT_OWNER", "IO", "TIMEOUT", "BUSY",
          "UNSUPPORTED", "NO_DEVICE", "PROTECTED"]
FPGA_STATES = ["off", "powering", "configuring", "running", "unconfigured", "config-failed",
               "hold", "power-fault"]
SFP_STATES = ["absent", "debounce", "powering", "identify", "ready", "error", "denied"]
INFO_FMT = struct.Struct("<IHHHBB24s")
FLASH_INFO_FMT = struct.Struct("<3sBI")
POWER_STATUS_FMT = struct.Struct("<HHBBBBHHHH")
IMAGE_HDR_FMT = struct.Struct("<IHHIIIII")     # image_header_t, 28 bytes (hdr_crc32 last)
FLASH_F_GOLDEN = 0x01
INFO_F_SAFE_MODE = 0x01        # mgmt_info_t.reserved bit 0
INFO_F_MULTIBOOT = 0x02        # mgmt_info_t.reserved bit 1: update slot at 0, golden at 0x800000 (C5)
HEADER_ADDR = 0xFFF000
GOLDEN_ADDR_MULTIBOOT = 0x800000
ADVERT = ["none/default", "default", "1.5A", "3.0A"]
DENY = ["none", "module-power", "host-power", "module-unreadable", "rails-down"]
FPGA_STATUS_FMT = struct.Struct("<BBBBIIII")
SFP_STATUS_FMT = struct.Struct("<BBBBiIIIIHHHH16s16s16s4sII")
GOLDEN = "5346130700000a00000102030405060708098c3efefb"   # == tests/test_flash_update.c


def encode(cmd, seq, payload=b"", status=0):
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too large")
    head = HDR.pack(MAGIC, cmd, seq, status, 0, len(payload)) + payload
    return head + struct.pack("<I", binascii.crc32(head) & 0xFFFFFFFF)


class Deframer:
    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            i = self.buf.find(MAGIC)
            if i < 0:
                del self.buf[:max(0, len(self.buf) - 1)]
                return out
            del self.buf[:i]
            if len(self.buf) < HDR.size:
                return out
            _, cmd, seq, st, _, n = HDR.unpack_from(self.buf)
            if n > MAX_PAYLOAD:
                del self.buf[:1]
                continue
            total = HDR.size + n + 4
            if len(self.buf) < total:
                return out
            body = bytes(self.buf[:HDR.size + n])
            (crc,) = struct.unpack_from("<I", self.buf, HDR.size + n)
            if binascii.crc32(body) & 0xFFFFFFFF != crc:
                del self.buf[:1]
                continue
            out.append((cmd, seq, st, body[HDR.size:]))
            del self.buf[:total]


def fs_to_bin(text):
    """Gowin .fs (ASCII bits, MSB first) -> bytes, as openFPGALoader's FsParser does for flash."""
    out = bytearray()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            break
        if line.startswith("/"):
            continue
        if len(line) % 8:
            raise ValueError("truncated .fs line")
        out += int(line, 2).to_bytes(len(line) // 8, "big")
    return bytes(out)


class MgmtError(RuntimeError):
    pass


class Device:
    def __init__(self, vid=VID, pid=PID, serial=None):
        import usb.core
        import usb.util
        kw = dict(idVendor=vid, idProduct=pid)
        if serial:
            kw["serial_number"] = serial
        self.dev = usb.core.find(**kw)
        if self.dev is None:
            raise MgmtError("device %04x:%04x not found" % (vid, pid))
        cfg = self.dev.get_active_configuration()
        intf = usb.util.find_descriptor(cfg, bInterfaceClass=0xFF, bInterfaceSubClass=0x53,
                                        bInterfaceProtocol=0x01)
        if intf is None:
            raise MgmtError("management interface not found")
        self.ep_out = usb.util.find_descriptor(intf, custom_match=lambda e: not (e.bEndpointAddress & 0x80))
        self.ep_in = usb.util.find_descriptor(intf, custom_match=lambda e: e.bEndpointAddress & 0x80)
        self.seq = 0
        self.rx = Deframer()

    def call(self, name, payload=b"", timeout_ms=5000):
        cmd = CMD[name]
        self.seq = (self.seq + 1) & 0xFF
        self.ep_out.write(encode(cmd, self.seq, payload), timeout=timeout_ms)
        deadline = time.monotonic() + timeout_ms / 1000.0
        while time.monotonic() < deadline:
            try:
                data = bytes(self.ep_in.read(2048, timeout=timeout_ms))
            except Exception as e:  # usb.core.USBTimeoutError
                raise MgmtError("%s: no response (%s)" % (name, e))
            for rcmd, rseq, st, body in self.rx.feed(data):
                if rcmd == cmd | RESP and rseq == self.seq:
                    if st:
                        raise MgmtError("%s failed: %s" % (name, STATUS[st] if st < len(STATUS) else st))
                    return body
        raise MgmtError("%s: timeout" % name)


def cmd_info(d, a):
    magic, fw, proto, maxp, djv, _, build = INFO_FMT.unpack(d.call("INFO"))
    print("fw %d.%d build %s, protocol %d, max payload %d, DirtyJTAG v%d" % (
        fw >> 8, fw & 0xFF, build.rstrip(b"\0").decode(errors="replace"), proto, maxp, djv))


def cmd_fpga(d, a):
    if a.action == "reconfig":
        d.call("FPGA_RECONFIG")
    elif a.action in ("on", "off"):
        d.call("FPGA_POWER", bytes([a.action == "on"]))
    st, done, ready, owned, ok, fail, pf, ms = FPGA_STATUS_FMT.unpack(d.call("FPGA_STATUS"))
    print("fpga %s done=%d ready=%d flash=%s configs=%d failures=%d power-faults=%d last=%d ms" % (
        FPGA_STATES[st] if st < len(FPGA_STATES) else st, done, ready, "rp2040" if owned else "fpga",
        ok, fail, pf, ms))


def cmd_sfp(d, a):
    if a.action in ("a0", "a2"):
        addr = 0x50 if a.action == "a0" else 0x51
        data = d.call("SFP_READ", bytes([addr, 0, 128])) + d.call("SFP_READ", bytes([addr, 128, 128]))
        for i in range(0, 256, 16):
            print("%02x: %s" % (i, data[i:i + 16].hex(" ")))
        return
    if a.action in ("tx-on", "tx-off"):
        d.call("SFP_CTRL", bytes([a.action == "tx-off", 0xFF, 0, 0]))
    f = SFP_STATUS_FMT.unpack(d.call("SFP_STATUS"))
    (st, flags, plevel, conn, temp, vcc, bias, txp, rxp, alarm, warn, wl, br,
     vendor, part, serial, rev, ins, errs) = f
    s = lambda b: b.rstrip(b"\0 ").decode(errors="replace")
    print("sfp %s flags=0x%02x insertions=%d i2c-errors=%d" % (
        SFP_STATES[st] if st < len(SFP_STATES) else st, flags, ins, errs))
    if flags & 1:
        print("  %s %s rev %s sn %s, %d nm, %d MBd, power level %d" % (
            s(vendor), s(part), s(rev), s(serial), wl, br, plevel))
    if flags & 2:
        import math
        dbm = lambda nw: 10 * math.log10(nw / 1e6) if nw else -40.0
        print("  temp %.1f C  vcc %.3f V  bias %.2f mA  tx %.2f dBm  rx %.2f dBm  alarm %04x warn %04x" % (
            temp / 1000, vcc / 1000, bias / 1000, dbm(txp), dbm(rxp), alarm, warn))
    print("  tx %s%s%s" % ("disabled" if flags & 4 else "enabled", " POWER-DENIED" if flags & 8 else "",
                           " RX-LOS" if flags & 16 else ""))


def flash_target(multiboot, golden, addr=None):
    """(address, acquire flags) for a flash-write. Multiboot: update slot @0 by default, --golden -> 0x800000.
    Single image: always 0, and the image IS the golden image."""
    if addr is None:
        addr = GOLDEN_ADDR_MULTIBOOT if (golden and multiboot) else 0
    # Single-image layout: the one image IS the golden image, so GOLDEN is always required.
    # Multiboot: GOLDEN for anything that reaches the golden region [0x800000, 0xFFF000).
    needs_golden = golden or not multiboot or addr >= GOLDEN_ADDR_MULTIBOOT
    return addr, (FLASH_F_GOLDEN if needs_golden else 0)


def slot_limit(multiboot, addr):
    """End (exclusive) of the slot an image written at addr must fit in."""
    return GOLDEN_ADDR_MULTIBOOT if (multiboot and addr < GOLDEN_ADDR_MULTIBOOT) else HEADER_ADDR


def cmd_flash_write(d, a):
    raw = open(a.file, "rb").read()
    img = fs_to_bin(raw.decode("ascii")) if a.file.endswith(".fs") else raw
    multiboot = bool(INFO_FMT.unpack(d.call("INFO"))[5] & INFO_F_MULTIBOOT)
    addr, flags = flash_target(multiboot, a.golden, a.addr)
    if not multiboot:
        print("WARNING: single-image flash layout: this overwrites the only bitstream. If the update fails or the\n"
              "USB cable is pulled the FPGA will not boot; recover with JTAG (openFPGALoader -c dirtyJtag) or BOOTSEL,\n"
              "see MGMT_PROTOCOL.md section 7.", file=sys.stderr)
    jedec, sr1, size = FLASH_INFO_FMT.unpack(d.call("FLASH_ACQUIRE", bytes([flags])))
    print("flash %s, %d KiB; image %d bytes @ 0x%06x%s" % (jedec.hex(), size // 1024, len(img), addr,
                                                          " (GOLDEN)" if flags else ""))
    reconfig = not a.no_reconfig
    try:
        if addr % 4096 or addr + len(img) > slot_limit(multiboot, addr):
            raise MgmtError("bad address/size")
        elen = (len(img) + 4095) & ~4095
        t0 = time.monotonic()
        d.call("FLASH_ERASE", struct.pack("<II", addr, elen), timeout_ms=60000)
        chunk = MAX_PAYLOAD - 4
        for off in range(0, len(img), chunk):
            d.call("FLASH_WRITE", struct.pack("<I", addr + off) + img[off:off + chunk])
            if off % (64 * chunk) == 0:
                print("\r  %3d%%" % (100 * off // len(img)), end="", flush=True)
        (crc,) = struct.unpack("<I", d.call("FLASH_CRC32", struct.pack("<II", addr, len(img)),
                                            timeout_ms=60000))
        want = binascii.crc32(img) & 0xFFFFFFFF
        if crc != want:
            raise MgmtError("verify failed: crc %08x != %08x" % (crc, want))
        d.call("IMAGE_COMMIT", struct.pack("<IIII", addr, len(img), want, a.version))
        print("\r  done in %.1f s, crc32 %08x verified, header committed" % (time.monotonic() - t0, crc))
    except BaseException:
        reconfig = True        # never leave the FPGA held; with multiboot it falls back to the golden image
        raise
    finally:
        d.call("FLASH_RELEASE", bytes([1 if reconfig else 0]))


def cmd_power(d, a):
    cc1, cc2, adv, ori, deny, _, host, sfp, mod, _ = POWER_STATUS_FMT.unpack(d.call("POWER_STATUS"))
    print("usb-c: CC1 %d mV, CC2 %d mV, advert %s, orientation %s" % (
        cc1, cc2, ADVERT[adv], ["unknown", "CC1", "CC2", "debug-accessory"][ori]))
    print("budget: host %d mW, sfp %d mW, module declares %d mW; sfp deny: %s" % (
        host, sfp, mod, DENY[deny] if deny < len(DENY) else deny))


def cmd_image_info(d, a):
    d.call("FLASH_ACQUIRE")
    try:
        raw = d.call("IMAGE_INFO")
    finally:
        d.call("FLASH_RELEASE", b"\x01")
    magic, ver, slot, addr, length, crc, iver, _ = IMAGE_HDR_FMT.unpack(raw[:28])
    if not raw[28]:
        print("no valid image header")
        return
    print("image header: slot %d, addr 0x%06x, len %d, crc32 %08x, version %d" % (slot, addr, length, crc, iver))


def cmd_flash_read(d, a):
    d.call("FLASH_ACQUIRE")
    out = bytearray()
    try:
        while len(out) < a.len:
            n = min(MAX_PAYLOAD, a.len - len(out))
            out += d.call("FLASH_READ", struct.pack("<IH", a.addr + len(out), n))
    finally:
        d.call("FLASH_RELEASE", b"\x01")
    open(a.file, "wb").write(out)


def cmd_reg_read(d, a):
    data = d.call("FPGA_REG_READ", struct.pack("<IB", a.addr, a.count))
    for i, (w,) in enumerate(struct.iter_unpack("<I", data)):
        print("0x%08x: 0x%08x" % (a.addr + 4 * i, w))


def cmd_reg_write(d, a):
    d.call("FPGA_REG_WRITE", struct.pack("<II", a.addr, a.value))


def cmd_reboot(d, a):
    d.call("REBOOT", bytes([1 if a.bootsel else 0]))


def selftest():
    frame = encode(0x13, 7, bytes(range(10)))
    assert frame.hex() == GOLDEN, frame.hex()
    df = Deframer()
    junk = b"\x00SS\x99F"
    got = []
    stream = junk + encode(0x94, 1, b"abc", 0) + encode(0x81, 2, b"", 3)
    bad = bytearray(encode(0x81, 3, b"zz"))
    bad[9] ^= 1
    stream += bytes(bad) + encode(0x82, 4, bytes(1024))
    for i in range(0, len(stream), 7):
        got += df.feed(stream[i:i + 7])
    assert [(c, s, st, len(b)) for c, s, st, b in got] == [(0x94, 1, 0, 3), (0x81, 2, 3, 0), (0x82, 4, 0, 1024)], got
    assert fs_to_bin("//comment\n0000000110000000\n11111111\n\n") == b"\x01\x80\xff"
    assert FPGA_STATUS_FMT.size == 20 and SFP_STATUS_FMT.size == 92 and INFO_FMT.size == 36
    assert POWER_STATUS_FMT.size == 16 and IMAGE_HDR_FMT.size == 28
    assert flash_target(False, False) == (0, FLASH_F_GOLDEN)
    assert flash_target(True, False) == (0, 0)
    assert flash_target(True, True) == (0x800000, FLASH_F_GOLDEN)
    assert flash_target(True, False, 0x1000) == (0x1000, 0)
    assert flash_target(True, False, 0x900000) == (0x900000, FLASH_F_GOLDEN)
    assert slot_limit(True, 0) == 0x800000 and slot_limit(True, 0x800000) == 0xFFF000 and slot_limit(False, 0) == 0xFFF000
    print("host tool selftest OK")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--vid", type=lambda x: int(x, 0), default=VID)
    p.add_argument("--pid", type=lambda x: int(x, 0), default=PID)
    p.add_argument("--serial")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    sub.add_parser("info").set_defaults(fn=cmd_info)
    s = sub.add_parser("fpga"); s.add_argument("action", nargs="?", default="status",
                                                choices=["status", "reconfig", "on", "off"]); s.set_defaults(fn=cmd_fpga)
    s = sub.add_parser("sfp"); s.add_argument("action", nargs="?", default="status",
                                               choices=["status", "a0", "a2", "tx-on", "tx-off"]); s.set_defaults(fn=cmd_sfp)
    s = sub.add_parser("flash-write"); s.add_argument("file"); s.add_argument("--addr", type=lambda x: int(x, 0), default=None)
    s.add_argument("--golden", action="store_true", help="write the golden image (0x800000 with multiboot, protected otherwise)")
    s.add_argument("--version", type=lambda x: int(x, 0), default=0)
    s.add_argument("--no-reconfig", action="store_true"); s.set_defaults(fn=cmd_flash_write)
    sub.add_parser("power").set_defaults(fn=cmd_power)
    sub.add_parser("image-info").set_defaults(fn=cmd_image_info)
    s = sub.add_parser("flash-read"); s.add_argument("file"); s.add_argument("--addr", type=lambda x: int(x, 0), default=0)
    s.add_argument("--len", type=lambda x: int(x, 0), required=True); s.set_defaults(fn=cmd_flash_read)
    s = sub.add_parser("reg-read"); s.add_argument("addr", type=lambda x: int(x, 0))
    s.add_argument("count", type=int, nargs="?", default=1); s.set_defaults(fn=cmd_reg_read)
    s = sub.add_parser("reg-write"); s.add_argument("addr", type=lambda x: int(x, 0))
    s.add_argument("value", type=lambda x: int(x, 0)); s.set_defaults(fn=cmd_reg_write)
    s = sub.add_parser("reboot"); s.add_argument("--bootsel", action="store_true"); s.set_defaults(fn=cmd_reboot)
    a = p.parse_args(argv)
    if a.cmd == "selftest":
        return selftest()
    try:
        a.fn(Device(a.vid, a.pid, a.serial), a)
    except MgmtError as e:
        print("error:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
