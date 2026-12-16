#!/usr/bin/env python3
"""C6 identity checks (stdlib only). Run: python3 -I test_identity.py"""
import os, re, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
def rd(p):
    with open(os.path.join(ROOT, p)) as f:
        return f.read()

def define(txt, name):
    m = re.search(r"#\s*define\s+%s\s+(.+)" % name, txt)
    assert m, "missing define " + name
    return m.group(1).split("/*")[0].strip()

def test_vid_pid():
    c = rd("src/fw_config.h")
    assert int(define(c, "MGMT_USB_VID"), 0) == 0x1209
    assert int(define(c, "MGMT_USB_PID"), 0) == 0xF1A5
    m = re.search(r"set\(MGMT_USB_PID\s+(\S+)", rd("CMakeLists.txt"))
    assert m and int(m.group(1), 0) == 0xF1A5

def test_strings():
    c = rd("src/fw_config.h")
    assert define(c, "MGMT_USB_MANUFACTURER") == '"OpenSFP"'
    assert define(c, "MGMT_USB_PRODUCT") == '"OpenSFP-USB Mgmt"'
    d = rd("src/usb_descriptors.c")
    assert re.search(r"\[STR_MANUF\]\s*=\s*MGMT_USB_MANUFACTURER", d)
    assert re.search(r"\[STR_PRODUCT\]\s*=\s*MGMT_USB_PRODUCT", d)

def test_host_tool_matches():
    h = rd("host/opensfp_mgmt.py")
    m = re.search(r"^VID, PID = (0x\w+), (0x\w+)", h, re.M)
    assert m and int(m.group(1), 16) == 0x1209 and int(m.group(2), 16) == 0xF1A5
    m = re.search(r"^PROTO_VERSION\s*=\s*(\d+)", h, re.M)
    assert m and int(m.group(1)) == 2
    assert define(rd("src/mgmt_proto.h"), "MGMT_PROTO_VERSION") == "2u"

def test_udev_rule():
    assert 'ATTRS{idVendor}=="1209", ATTRS{idProduct}=="f1a5"' in rd("host/99-opensfp-mgmt.rules")

def test_no_stale_test_pid():
    # 0x0002 was the pid.codes TEST PID before the owner's real allocation (0xF1A5)
    for d in ("src", "host", "include"):
        for dp, _, fs in os.walk(os.path.join(ROOT, d)):
            for fn in fs:
                p = os.path.join(dp, fn)
                with open(p, errors="replace") as f:
                    for i, line in enumerate(f, 1):
                        assert not re.search(r"--pid 0x0002|1209:0002|MGMT_USB_PID\s+0x0002|idProduct\W+0002|PID = 0x0002|0x1209, 0x0002", line), "%s:%d" % (p, i)

def test_no_old_pid():
    for d in ("src", "host", "include"):
        for dp, _, fs in os.walk(os.path.join(ROOT, d)):
            for fn in fs:
                p = os.path.join(dp, fn)
                with open(p, errors="replace") as f:
                    assert "5347" not in f.read(), p

def test_boot_flash_size():
    m = re.search(r"set\(PICO_FLASH_SIZE_BYTES\s+(\d+)", rd("CMakeLists.txt"))
    assert m and int(m.group(1)) == 16777216

if __name__ == "__main__":
    bad = 0
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            try:
                f(); print("  [PASS]", n)
            except AssertionError as e:
                bad += 1; print("  [FAIL]", n, e)
    sys.exit(1 if bad else 0)
