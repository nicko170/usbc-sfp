#!/usr/bin/env python3
"""Doc/code consistency for docs/MGMT_PROTOCOL.md (stdlib only; run with python3 -I).

Checks that every command / status / flag / struct in src/mgmt_proto.h (plus the layout, image
header, deny/advert enums, identity and the golden frame) appears in the doc with the same value.
"""
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
def rd(p):
    with open(os.path.join(ROOT, p)) as f:
        return f.read()

doc = rd("docs/MGMT_PROTOCOL.md")
proto = rd("src/mgmt_proto.h")
errors = []
def err(msg):
    errors.append(msg)

def num(tok):
    tok = tok.strip().rstrip("uUlL")
    m = re.fullmatch(r"\(1u? << (\d+)\)", tok.replace("U", "u"))
    if m:
        return 1 << int(m.group(1))
    return int(tok, 0)

def doc_has_value(name, value):
    """a line of the doc mentions `name` and the value (hex or decimal)"""
    forms = {str(value), "0x%x" % value, "0x%02x" % value, "0x%04x" % value, "0x%X" % value, "0x%02X" % value, "0x%08x" % value}
    for line in doc.splitlines():
        if re.search(r"\b%s\b" % re.escape(name), line):
            toks = set(re.findall(r"0x[0-9a-fA-F]+|\b\d+\b", line))
            if any(t.lower() in {f.lower() for f in forms} for t in toks):
                return True
    return False

# ---- #defines in mgmt_proto.h
defs = {}
for m in re.finditer(r"^#define\s+(MGMT_(?:CMD|ST|SFP_F|FLASH_F)_\w+)\s+(\(1u? << \d+\)|0x[0-9a-fA-F]+u?|\d+u?)", proto, re.M):
    defs[m.group(1)] = num(m.group(2))
for name, val in defs.items():
    if not doc_has_value(name, val):
        err("%s = 0x%x missing/mismatched in doc" % (name, val))
m = re.search(r"#define MGMT_PROTO_VERSION\s+(\d+)u", proto)
if not (m and re.search(r"MGMT_PROTO_VERSION\D+%s\b" % m.group(1), doc)):
    err("MGMT_PROTO_VERSION not documented with value")

# ---- struct layouts (packed): offsets and sizes
TYPES = {"uint8_t": 1, "uint16_t": 2, "uint32_t": 4, "int32_t": 4, "char": 1}
def parse_structs(text, names=None):
    out = {}
    for m in re.finditer(r"typedef struct(?:\s+__attribute__\(\(packed\)\))?\s*\{(.*?)\}\s*(\w+);", text, re.S):
        body, name = m.group(1), m.group(2)
        off, fields = 0, []
        body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
        for decl in body.split(";"):
            decl = decl.strip()
            if not decl:
                continue
            t, rest = decl.split(None, 1)
            if t not in TYPES:
                err("unparsed field type %r in %s" % (t, name))
                continue
            for var in rest.split(","):
                var = var.strip()
                am = re.fullmatch(r"(\w+)\[(\d+)\]", var)
                cnt = int(am.group(2)) if am else 1
                vn = am.group(1) if am else var
                fields.append((off, TYPES[t] * cnt, vn))
                off += TYPES[t] * cnt
        out[name] = (off, fields)
    return out

structs = parse_structs(proto)
structs.update(parse_structs(rd("src/image_header.h")))
for sname, (size, fields) in structs.items():
    sm = re.search(r"^#{3,5}\s+%s\b[^\n]*\n(.*?)(?=^#{1,5}\s|\Z)" % sname, doc, re.M | re.S)
    if not sm:
        err("struct %s has no section" % sname)
        continue
    sec = sm.group(1)
    if not re.search(r"^#{3,5}\s+%s\b[^\n]*\b%d\b" % (sname, size), doc, re.M):
        err("struct %s: heading lacks size %d" % (sname, size))
    rows = {(int(a), int(b), c) for a, b, c in re.findall(r"^\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*`?(\w+)`?\s*\|", sec, re.M)}
    want = set(fields)
    if rows != want:
        err("struct %s layout mismatch: doc-only %s, code-only %s" % (sname, sorted(rows - want), sorted(want - rows)))
# every _Static_assert size must equal the parsed size
for sname, sz in re.findall(r"_Static_assert\(sizeof\((\w+)\) == (\d+)", proto + rd("src/image_header.h")):
    if sname in structs and structs[sname][0] != int(sz):
        err("_Static_assert for %s says %s but fields sum to %d" % (sname, sz, structs[sname][0]))

# ---- enums the host must decode
def enum_vals(text, enum_re):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    m = re.search(enum_re, text, re.S)
    out, i = {}, 0
    if not m:
        err("enum not found: " + enum_re)
        return out
    for item in m.group(1).split(","):
        item = re.sub(r"/\*.*?\*/", "", item, flags=re.S).strip()
        if not item:
            continue
        if "=" in item:
            n, v = [x.strip() for x in item.split("=")]
            i = int(v, 0)
        else:
            n = item
        out[n] = i
        i += 1
    return out
for header, rx in (("src/sfp_mgmt.h", r"typedef enum \{([^{}]*)\} sfp_deny_t;"),
                   ("src/usbc_power.h", r"typedef enum \{([^{}]*)\} usbc_advert_t;"),
                   ("src/usbc_power.h", r"typedef enum \{([^{}]*)\} usbc_orient_t;"),
                   ("src/fpga_ctrl.h", r"typedef enum \{([^{}]*)\} fpga_state_t;"),
                   ("src/sfp_mgmt.h", r"typedef enum \{([^{}]*)\} sfp_state_t;")):
    for n, v in enum_vals(rd(header), rx).items():
        if not doc_has_value(n, v):
            err("enum %s = %d missing in doc" % (n, v))

# ---- identity, layout, image header, timeouts
cfg = rd("src/fw_config.h")
for name, val in (("MGMT_USB_VID", 0x1209), ("MGMT_USB_PID", 0xF1A5)):
    if not re.search(r"#define %s\s+0x%04x" % (name, val), cfg, re.I) or not doc_has_value(name, val):
        err("%s identity mismatch" % name)
if "OpenSFP-USB Mgmt" not in doc or "1209:f1a5" not in doc:
    err("doc lacks product string / 1209:f1a5")
if 'ATTRS{idVendor}=="1209", ATTRS{idProduct}=="f1a5"' not in doc:
    err("udev rule missing in doc")
fu = rd("src/flash_update.c")
tok = r"(\w+), (\w+), (\w+), (\w+), (\w+)"
m = re.search(r"#if FLASH_MULTIBOOT\nconst flash_layout_t FLASH_LAYOUT = \{ " + tok + r", true \};\n#else\nconst flash_layout_t FLASH_LAYOUT = \{ " + tok + r", true \};", fu)
if not m:
    err("FLASH_LAYOUT initialisers not parseable")
else:
    for t_ in m.groups():
        v = int(t_.rstrip("u"), 0)
        if "0x%06x" % v not in doc.lower() and "0x%06X" % v not in doc:
            err("layout constant %s missing in doc" % t_)
    fl = rd("src/flash_layout.h")
    if not re.search(r"#define FLASH_MULTIBOOT 1\b", fl):
        err("FLASH_MULTIBOOT default is not 1 (doc says multiboot is the default)")
ih = rd("src/image_header.h")
mm = re.search(r"#define IMAGE_MAGIC\s+(0x[0-9A-Fa-f]+)u", ih)
if not (mm and mm.group(1).lower() in doc.lower()):
    err("IMAGE_MAGIC missing in doc")
fh = re.search(r"#define FLASH_HOLD_IDLE_TIMEOUT_MS\s+(\d+)u", rd("src/flash_update.h"))
if not (fh and re.search(r"FLASH_HOLD_IDLE_TIMEOUT_MS\D+%s\b" % fh.group(1), doc)):
    err("FLASH_HOLD_IDLE_TIMEOUT_MS missing in doc")
rec = rd("src/recovery.h")
for n in ("WATCHDOG_TIMEOUT_MS", "SAFE_MODE_WD_RESETS", "SAFE_MODE_WINDOW_S"):
    v = re.search(r"#define %s\s+(\d+)u" % n, rec)
    if not (v and re.search(r"%s\D+%s\b" % (n, v.group(1)), doc)):
        err("%s missing in doc" % n)

# ---- golden frame
t = rd("tests/test_flash_update.c")
g = re.search(r'GOLDEN = "([0-9a-f]+)"', t)
h = re.search(r'^GOLDEN = "([0-9a-f]+)"', rd("host/opensfp_mgmt.py"), re.M)
if not g or not h or g.group(1) != h.group(1):
    err("golden vectors in tests/test_flash_update.c and host tool differ")
elif g.group(1) not in doc:
    err("golden frame %s missing in doc" % g.group(1))

# ---- interface layout vs descriptors
ud = rd("src/usb_descriptors.h")
if not re.search(r"ITF_NUM_MGMT", ud) or "interface 5" not in doc.lower():
    err("mgmt interface number not documented")
for needle in ("litex_server --uart", "openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5",
               "REBOOT", "GOTOBOOTLOADER", "1200", "picotool", "BOOTSEL", "safe mode"):
    if needle not in doc:
        err("doc lacks %r" % needle)

if errors:
    for e in errors:
        print("FAIL:", e)
    sys.exit(1)
print("proto doc consistent with code (%d defines, %d structs)" % (len(defs), len(structs)))
