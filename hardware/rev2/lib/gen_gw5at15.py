#!/usr/bin/env python3
"""Generate the KiCad symbol + footprint for Gowin GW5AT-LV15MG132 (MBGA132).

Every ball assignment comes from the official Gowin pinout UG1224E
("GW5AT-15 Pinout", tables "Pin List MG132"), parsed directly from the PDF
with `pdftotext -layout`.  Nothing is typed in by hand.  The footprint grid
comes from UG983E Figure 4-7 / 4-8 (8x8 mm body, 14x14 grid, 0.5 mm pitch,
0.25 mm recommended pad, outer 3 rings populated = 132 balls).

Cross-checks (all optional inputs, but run all of them before committing):
  --ug983   UG983E.pdf      Table 3-1 "Other Pins in GW5AT-15 MG132"
  --dk-sch  dk_usb15_sch.pdf Gowin DK_USB_GW5ART-LV15MG132P schematic
  --easyeda lib.kicad_sym   easyeda2kicad export of LCSC C54067362 (untrusted)
  --easyeda-fp *.kicad_mod  easyeda2kicad footprint of C54067362 (untrusted)

Outputs (into --lib-dir):
  gw5at.kicad_sym
  usbc_sfp.pretty/Gowin_MBGA-132_8.0x8.0mm_Layout14x14_P0.5mm_Ball0.3mm_Pad0.25mm_NSMD.kicad_mod
  gw5at15_mg132_pinout.csv   (ball, name, function, bank, diff pair, unit) for gateware constraints

Usage:
  python3 gen_gw5at15.py --ug1224 vendor/gowin/UG1224E.pdf --ug983 vendor/gowin/UG983E.pdf \
      --dk-sch /path/dk_usb15_sch.pdf --easyeda /path/lib.kicad_sym --lib-dir hardware/rev2/lib
Exit status is non-zero if any check fails (known, documented vendor typos are
reported as WARN, see KNOWN_DOC_ERRATA).
"""
import argparse
import csv
import os
import re
import subprocess
import sys
import uuid

SYM_NAME = "GW5AT-LV15MG132C1_I0"
SYM_VALUE = "GW5AT-LV15MG132C1/I0"
FP_NAME = "Gowin_MBGA-132_8.0x8.0mm_Layout14x14_P0.5mm_Ball0.3mm_Pad0.25mm_NSMD"
FP_LIB = "usbc_sfp"
DATASHEET = "https://www.gowinsemi.com/en/support/database/14/"

ROWS = "ABCDEFGHJKLMNP"          # UG983E Fig 4-7: A..P without I, O (14 rows)
COLS = list(range(1, 15))       # 1..14
PITCH = 0.5                     # e, UG983E Fig 4-7
BODY = 8.0                      # D/E nominal
PAD_D = 0.25                    # Fig 4-8 recommended PCB land "b 0.25"
BALL_RE = re.compile(r"^[A-HJ-NP](?:1[0-4]|[1-9])$")

# Documented discrepancies between Gowin documents (checked by hand against
# the newest pinout UG1224E 1.2.1E and the Gowin dev-kit schematic).
KNOWN_DOC_ERRATA = {
    ("UG983", "VCCIO2"): "UG983E 1.2.8E Table 3-1 lists VCCIO2=M9 (M9 is VCCIO1); "
                         "UG1224E and DK schematic both give VCCIO2=K12",
}


# --------------------------------------------------------------------------- #
# Parsing UG1224E
# --------------------------------------------------------------------------- #
def pdftotext(pdf, page, bbox=False):
    args = ["pdftotext", "-f", str(page), "-l", str(page)]
    args += ["-bbox"] if bbox else ["-layout"]
    return subprocess.run(args + [pdf, "-"], check=True, capture_output=True,
                          text=True).stdout


def pdf_pages(pdf):
    out = subprocess.run(["pdfinfo", pdf], check=True, capture_output=True, text=True).stdout
    return int(re.search(r"^Pages:\s+(\d+)", out, re.M).group(1))


HEADER_RE = re.compile(r"^(GW5AT series|GW5AT-15 Pinout|Pin List|Note!|\[1\]|Pin Name|©)")
FUNC_TOKENS = ("I/O", "DIO", "Power", "Ground")
NAME_START = re.compile(r"(?=IO[LRBT]\d+[AB](?:/|$|(?=IO|M[01]_|Q0_|V)))"
                        r"|(?=M[01]_(?:CK|D\d))|(?=Q0_(?:LN|REFCLK|REFRES))"
                        r"|(?=VCC|VDD|VSS|VEFUSE)")


def parse_ug1224(pdf):
    """Return list of pin dicts from the 'Pin List MG132' pages."""
    pages = [p for p in range(1, pdf_pages(pdf) + 1)
             if re.search(r"^Pin List MG132\s*$", pdftotext(pdf, p), re.M)]
    if not pages:
        sys.exit("UG1224: no 'Pin List MG132' pages found")
    rows, fragments = [], []
    for p in pages:
        for line in pdftotext(pdf, p).splitlines():
            if not line.strip() or HEADER_RE.match(line.strip()):
                continue
            if line.strip() in ("Termination", "Configuration", "LV version"):
                continue
            toks = line.split()
            # name-column fragment: line starts in column 0
            if not line[0].isspace():
                fragments.append(toks[0])
            # data row: has a function token and a ball token
            func = next((t for t in toks if t in FUNC_TOKENS), None)
            balls = [t for t in toks if BALL_RE.match(t)]
            if func and balls:
                rest = toks[toks.index(func) + 1:]
                diff = next((t for t in rest if t.startswith(("True_of_", "Comp_of_"))), "")
                term = ""
                m = re.search(r"(pull down|pull-up|pull up|none)\s*$", line)
                if m and not line.rstrip().endswith(balls[-1]):
                    term = m.group(1)
                rows.append(dict(ball=balls[-1], func=func, bank=rest[0] if rest else "",
                                 diff=diff, term=term, page=p))
    stream = "".join(fragments)
    names = [n for n in NAME_START.split(stream) if n]
    if len(names) != len(rows):
        sys.exit(f"UG1224 parse error: {len(names)} names vs {len(rows)} data rows")
    for r, n in zip(rows, names):
        r["name"] = n
    return rows


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #
class Report:
    def __init__(self):
        self.fail = 0
        self.warn = 0

    def ok(self, msg):
        print(f"  OK   {msg}")

    def bad(self, msg):
        self.fail += 1
        print(f"  FAIL {msg}")

    def note(self, msg):
        self.warn += 1
        print(f"  WARN {msg}")


def expected_balls():
    """UG983E Fig 4-7/4-8: rows A-C and M-P full, rows D-L only columns 1-3, 12-14."""
    s = set()
    for r in ROWS:
        for c in COLS:
            if r in "ABCMNP" or c <= 3 or c >= 12:
                s.add(f"{r}{c}")
    return s


def check_internal(pins, rep):
    print("[UG1224 internal consistency]")
    balls = [p["ball"] for p in pins]
    (rep.ok if len(balls) == 132 else rep.bad)(f"{len(balls)} rows parsed (expect 132)")
    (rep.ok if len(set(balls)) == len(balls) else rep.bad)("no duplicate balls")
    exp = expected_balls()
    (rep.ok if len(exp) == 132 else rep.bad)(f"package drawing pattern has {len(exp)} balls")
    if set(balls) == exp:
        rep.ok("ball set == UG983E Fig 4-7/4-8 populated positions")
    else:
        rep.bad(f"ball set mismatch: extra {sorted(set(balls)-exp)} missing {sorted(exp-set(balls))}")
    byname = {}
    for p in pins:
        base = p["name"].split("/")[0]
        if p["func"] == "I/O":
            if not re.match(r"^IO[LRBT]\d+[AB]$", base):
                rep.bad(f"{p['ball']}: bad IO name {p['name']}")
            byname[base] = p
            if p["bank"] not in "1234":
                rep.bad(f"{p['ball']}: IO bank {p['bank']!r}")
        elif p["func"] == "DIO":
            if not re.match(r"^(Q0_(LN[0-3]_(RX|TX)[MP]_[IO]|REFCLK[MP]_[01])|M0_(CK|D[0-3])[NP]|M1_D[0-2][ABC])$", p["name"]):
                rep.bad(f"{p['ball']}: unexpected DIO name {p['name']}")
        elif p["func"] in ("Power", "Ground"):
            if not re.match(r"^(VCC|VCCIO[1-4]|VCCX|VCCLDO|VEFUSE|VDD12M|VDDAM|VDDXM|VDDAQ0|VDDHAQ0|VDDTQ0|VSS)$", p["name"]):
                rep.bad(f"{p['ball']}: unexpected power name {p['name']}")
    # differential pair partners
    bad = 0
    for base, p in byname.items():
        if p["diff"]:
            kind, partner = p["diff"].split("_of_")
            want = base[:-1] + ("B" if base.endswith("A") else "A")
            if partner != want or (kind == "True") != base.endswith("A") or partner not in byname:
                bad += 1
                rep.bad(f"{base}: diff pair {p['diff']}")
    if not bad:
        rep.ok(f"{sum(1 for p in byname.values() if p['diff'])} IO diff-pair annotations consistent (A=True, B=Comp)")
    nio = sum(1 for p in pins if p["func"] == "I/O")
    (rep.ok if nio == 53 else rep.bad)(f"{nio} user IO (UG983E Table 2-x says MG132 = 53 user IO)")
    # IO name prefix must agree with bank / side
    for p in pins:
        if p["func"] == "I/O":
            side = p["name"][2]
            if side == "B" and p["bank"] not in "12" or side == "L" and p["bank"] not in "34":
                rep.bad(f"{p['ball']} {p['name']} bank {p['bank']} inconsistent with side")


def check_ug983(pdf, pins, rep):
    print("[UG983E Table 3-1 'Other Pins in GW5AT-15 MG132']")
    text = "".join(pdftotext(pdf, p) for p in range(1, pdf_pages(pdf) + 1))
    # first hit is the table of contents; take the occurrence that has content
    title = "Table 3-1 Other Pins in GW5AT-15 MG132"
    segs = []
    for mm in re.finditer(re.escape(title), text):
        end = text.find("3.1.2", mm.end())
        segs.append(text[mm.end():end if end > 0 else None])
    segs = [s for s in segs if re.search(r"^\s*VSS\s+[A-P]\d", s, re.M)]
    seg = min(segs, key=len) if segs else None  # TOC hit spans much more text
    if seg is None:
        rep.bad("table not found")
        return
    ug = {}
    for line in seg.splitlines():
        mm = re.match(r"^\s*(V[A-Z0-9]+)\s+([A-P0-9 ,]+)$", line)
        if mm:
            ug[mm.group(1)] = {b.strip() for b in mm.group(2).split(",") if b.strip()}
    ours = {}
    for p in pins:
        if p["func"] in ("Power", "Ground"):
            ours.setdefault(p["name"], set()).add(p["ball"])
    for net in sorted(set(ug) | set(ours)):
        a, b = ours.get(net, set()), ug.get(net, set())
        if a == b:
            rep.ok(f"{net}: {','.join(sorted(a))}")
        elif ("UG983", net) in KNOWN_DOC_ERRATA:
            rep.note(f"{net}: UG1224={sorted(a)} UG983={sorted(b)} -- {KNOWN_DOC_ERRATA[('UG983', net)]}")
        else:
            rep.bad(f"{net}: UG1224={sorted(a)} UG983={sorted(b)}")


DK_NAME_RE = re.compile(r"^(IO[LRBT]\d+[AB]\S*|Q0_\S+|M[01]_\S+|VCC\S*|VDD\S*|VSS|V_EFUSE)$")
DK_ALIASES = {  # dev-kit symbol names -> UG1224 names (GW5ART dev kit, same die/ballout)
    "VDDA_Q0": "VDDAQ0", "VDDT_Q0": "VDDTQ0", "VDDHA_Q0": "VDDHAQ0", "VDD12_MIPI": "VDD12M",
    "VDDA_MIPI": "VDDAM", "VDDX_MIPI": "VDDXM", "VCC_LDO": "VCCLDO", "V_EFUSE": "VEFUSE",
    "VDD_PSRAM/VDDQ_PSRAM/VCCIO1": "VCCIO1",
}


def dk_norm(name):
    name = DK_ALIASES.get(name, name)
    if name.startswith("IO"):
        return name.split("/")[0]
    if name.startswith(("M0_", "M1_")):
        # DK uses M0_DPHY_CKP / M1_CPHY_D0A as net labels; symbol pin names are M0_CKP etc.
        return name
    return name


def check_dk(pdf, pins, rep):
    """Pair each ball label on the dev-kit FPGA symbol with the pin name drawn beside it."""
    print("[Gowin DK_USB_GW5ART-LV15MG132P schematic]")
    word_re = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>')
    found = {}
    for page in range(1, pdf_pages(pdf) + 1):
        words = [(float(a), float(b), float(c), float(d), w) for a, b, c, d, w in word_re.findall(pdftotext(pdf, page, bbox=True))]
        balls = [w for w in words if BALL_RE.match(w[4])]
        names = [w for w in words if DK_NAME_RE.match(w[4]) and not w[4].startswith(("VCC0P9", "VCC1P", "VCC3P3", "VCC2P5", "VCC5"))]
        for bx in balls:
            best = None
            for nw in names:
                dy = nw[1] - bx[1]
                if not (1.5 <= dy <= 4.6):
                    continue
                dx = nw[0] - bx[2] if nw[0] >= bx[2] else bx[0] - nw[2]
                if dx < -1 or dx > 30:
                    continue
                if best is None or dx < best[0]:
                    best = (dx, nw[4])
            if best:
                found.setdefault(bx[4], set()).add(best[1])
    ours = {p["ball"]: p for p in pins}
    agree, conflict, unseen = 0, [], []
    for ball, p in sorted(ours.items()):
        dk = {dk_norm(n) for n in found.get(ball, set())}
        want = p["name"].split("/")[0] if p["func"] == "I/O" else p["name"]
        if not dk:
            unseen.append(ball)
        elif want in dk:
            agree += 1
        else:
            conflict.append(f"{ball}: UG1224 {p['name']} vs DK {sorted(found[ball])}")
    rep.ok(f"{agree} balls agree with dev-kit schematic")
    for c in conflict:
        rep.bad(c)
    if unseen:
        rep.note(f"{len(unseen)} balls not machine-paired on DK schematic (MIPI net-label pages): {' '.join(unseen)}")


def _sx_pins(path):
    t = open(path, encoding="utf-8", errors="replace").read()
    return re.findall(r'\(name\s+"([^"]*)".*?\(number\s+"([^"]*)"', t, re.S)


def check_easyeda(sym_path, fp_path, pins, rep):
    print("[LCSC/EasyEDA C54067362 (untrusted, cross-check only)]")
    if sym_path:
        t = open(sym_path, encoding="utf-8", errors="replace").read()
        i = t.find(f'(symbol "{SYM_NAME}"')
        j = t.find('\n  (symbol "', i + 10)
        block = t[i:j if j > 0 else None]
        ee = {num: name for name, num in re.findall(r'\(name\s+"([^"]*)"[^()]*\([^()]*\([^()]*\)[^()]*\)\s*\)\s*\(number\s+"([^"]*)"', block)}
        if not ee:
            ee = {num: name for name, num in re.findall(r'\(name\s+"([^"]*)".*?\(number\s+"([^"]*)"', block, re.S)}
        ours = {p["ball"]: p["name"] for p in pins}
        (rep.ok if len(ee) == 132 else rep.bad)(f"EasyEDA symbol has {len(ee)} pins")
        diff = []
        for b, n in ours.items():
            e = ee.get(b)
            if e is None:
                diff.append(f"{b}: missing in EasyEDA")
            elif e.split("/")[0] != n.split("/")[0]:
                diff.append(f"{b}: UG1224 {n} vs EasyEDA {e}")
        for d in diff:
            rep.bad(d)
        if not diff:
            rep.ok("all 132 ball->name (base) assignments agree with EasyEDA symbol")
    if fp_path:
        t = open(fp_path, encoding="utf-8", errors="replace").read()
        pads = {m[0]: (float(m[1]), float(m[2])) for m in re.findall(r'\(pad\s+"?([A-P]\d+)"?\s+smd\s+\w+\s+\(at\s+([-\d.]+)\s+([-\d.]+)', t)}
        mism = [b for b, (x, y) in pads.items() if abs(x - ball_xy(b)[0]) > 1e-3 or abs(y - ball_xy(b)[1]) > 1e-3]
        (rep.ok if set(pads) == expected_balls() else rep.bad)(f"EasyEDA footprint pad set ({len(pads)}) == drawing pattern")
        (rep.ok if not mism else rep.bad)(f"EasyEDA pad positions match ours ({len(mism)} differ)")
        sizes = set(re.findall(r'\(size\s+([\d.]+)\s+[\d.]+\)', t))
        rep.note(f"EasyEDA pad diameter(s) {sorted(sizes)} mm; we use Gowin-recommended {PAD_D} mm")


# --------------------------------------------------------------------------- #
# Units
# --------------------------------------------------------------------------- #
CONFIG_RE = re.compile(r"/(TCK|TMS|TDI|TDO|DONE|RECONFIG_N|MODE[0-2]|READY)(/|$)")


def assign_unit(p):
    n = p["name"]
    if p["func"] == "I/O":
        if p["bank"] == "2" or CONFIG_RE.search(n):
            return 3
        if p["bank"] == "1":
            return 1
        return 2
    if n.startswith("Q0_"):
        return 4
    if n.startswith(("M0_", "M1_")):
        return 5
    return 6


UNIT_NAMES = {1: "BANK1", 2: "BANK3_4", 3: "CONFIG_JTAG_BANK2", 4: "SERDES_Q0",
              5: "MIPI", 6: "POWER"}


def io_key(name):
    m = re.match(r"IO([LRBT])(\d+)([AB])", name)
    return (m.group(1), int(m.group(2)), m.group(3)) if m else (name,)


def natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def unit_layout(unit, ps):
    """Return (left, right) lists; None entries are spacer rows."""
    if unit in (1, 2, 3):
        ps = sorted(ps, key=lambda p: io_key(p["name"]))
        half = (len(ps) + 1) // 2
        # keep A/B pairs together
        if half % 2 and len(ps) > 2:
            half += 1
        return ps[:half], ps[half:]
    if unit == 4:
        rx = sorted([p for p in ps if "_RX" in p["name"]], key=lambda p: natural(p["name"])[::-1] if False else natural(p["name"]))
        tx = sorted([p for p in ps if "_TX" in p["name"]], key=lambda p: natural(p["name"]))
        ck = sorted([p for p in ps if "REFCLK" in p["name"]], key=lambda p: (p["name"][-1], p["name"][8]))
        # order P before M within each pair
        def pm(lst):
            return sorted(lst, key=lambda p: (re.sub(r"(RX|TX|REFCLK)[MP]", r"\1", p["name"]),
                                              0 if re.search(r"(RX|TX|REFCLK)P", p["name"]) else 1))
        left = pm(rx) + [None] + pm(ck)
        return left, pm(tx)
    if unit == 5:
        m0 = sorted([p for p in ps if p["name"].startswith("M0")],
                    key=lambda p: (p["name"][:-1], 0 if p["name"].endswith("P") else 1))
        m1 = sorted([p for p in ps if p["name"].startswith("M1")], key=lambda p: p["name"])
        return m0, m1
    # power
    order = ["VCC", "VCCX", "VCCLDO", "VCCIO1", "VCCIO2", "VCCIO3", "VCCIO4", "VEFUSE",
             "VDDAQ0", "VDDTQ0", "VDDHAQ0", "VDDAM", "VDDXM", "VDD12M"]
    left = []
    for net in order:
        grp = sorted([p for p in ps if p["name"] == net], key=lambda p: natural(p["ball"]))
        if grp:
            if left:
                left.append(None)
            left += grp
    extra = [p for p in ps if p["name"] not in order and p["name"] != "VSS"]
    if extra:
        sys.exit(f"unplaced power pins: {extra}")
    right = sorted([p for p in ps if p["name"] == "VSS"], key=lambda p: natural(p["ball"]))
    return left, right


def etype(p):
    n = p["name"]
    if p["func"] in ("Power", "Ground"):
        return "power_in"
    if "_RX" in n or "REFCLK" in n:
        return "input"
    if "_TX" in n:
        return "output"
    return "bidirectional"


# --------------------------------------------------------------------------- #
# Emit symbol
# --------------------------------------------------------------------------- #
def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def fmt(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def prop(name, value, x, y, hide=True, idx=None):
    h = " (hide yes)" if hide else ""
    return (f'\t\t(property {q(name)} {q(value)}\n\t\t\t(at {fmt(x)} {fmt(y)} 0)\n'
            f'\t\t\t(effects (font (size 1.27 1.27)){h})\n\t\t)\n')


def emit_symbol(pins, path):
    G = 2.54
    units = {}
    for p in pins:
        units.setdefault(p["unit"], []).append(p)
    body = []
    for u in sorted(units):
        left, right = unit_layout(u, units[u])
        nrows = max(len(left), len(right))
        maxl = max((len(p["name"]) for p in left if p), default=0)
        maxr = max((len(p["name"]) for p in right if p), default=0)
        # ~0.75 mm per character at 1.27 mm font, plus margin, snap to grid
        w = max(15.24, (maxl + maxr) * 1.2 + 5.08)
        w = G * round(w / G + 0.5)
        half_w = G * round(w / 2 / G + 0.49)
        # every unit hangs from the same top edge so Reference/Value sit just above it
        top = 0.0
        bot = top - G * (nrows + 2)
        sub = [f'\t\t(symbol "{SYM_NAME}_{u}_1"\n',
               f'\t\t\t(unit_name {q(UNIT_NAMES[u])})\n',
               f'\t\t\t(rectangle (start {fmt(-half_w)} {fmt(top)}) (end {fmt(half_w)} {fmt(bot)})\n'
               f'\t\t\t\t(stroke (width 0.254) (type default)) (fill (type background)))\n',
               f'\t\t\t(text {q(UNIT_NAMES[u])} (at 0 {fmt(top - G)} 0) (effects (font (size 1.27 1.27))))\n']
        for side, lst in (("L", left), ("R", right)):
            for i, p in enumerate(lst):
                if p is None:
                    continue
                y = top - G * (i + 2)
                x, rot = (-half_w - 5.08, 0) if side == "L" else (half_w + 5.08, 180)
                sub.append(f'\t\t\t(pin {etype(p)} line (at {fmt(x)} {fmt(y)} {rot}) (length 5.08)\n'
                           f'\t\t\t\t(name {q(p["name"])} (effects (font (size 1.27 1.27))))\n'
                           f'\t\t\t\t(number {q(p["ball"])} (effects (font (size 1.27 1.27))))\n'
                           f'\t\t\t)\n')
        sub.append("\t\t)\n")
        body.append("".join(sub))
    props = [
        ("Reference", "U", False), ("Value", SYM_VALUE, False),
        ("Footprint", f"{FP_LIB}:{FP_NAME}", True), ("Datasheet", DATASHEET, True),
        ("Description", "Gowin Arora V GW5AT-15 FPGA, 15K LUT, 4x SerDes (Q0), MIPI D/C-PHY, MBGA-132 8x8mm 0.5mm. "
                        "Pinout generated from Gowin UG1224E (GW5AT-15 Pinout) by gen_gw5at15.py", True),
        ("LCSC", "C54067362", True), ("MPN", SYM_VALUE, True), ("Manufacturer", "GOWIN Semiconductor", True),
        ("JLC_Rotation", "0", True),
        ("Verification", "UG1224E 1.2.1E pin list (parsed), UG983E Fig 4-7/4-8, Gowin DK_USB_GW5ART-LV15MG132P schematic, LCSC EasyEDA symbol", True),
        ("ki_keywords", "FPGA Gowin Arora GW5AT SerDes MG132", True),
        ("ki_fp_filters", "*MBGA*132*", True),
    ]
    out = ["(kicad_symbol_lib\n\t(version 20241209)\n\t(generator \"gen_gw5at15\")\n\t(generator_version \"9.0\")\n",
           f'\t(symbol {q(SYM_NAME)}\n\t\t(pin_names (offset 1.016))\n\t\t(exclude_from_sim no)\n'
           f'\t\t(in_bom yes)\n\t\t(on_board yes)\n']
    for i, (k, v, h) in enumerate(props):
        out.append(prop(k, v, 0, {"Reference": 5.08, "Value": 2.54}.get(k, 0), hide=h))
    out.append(prop("ki_locked", "", 0, 0, hide=True).replace(' (hide yes)', ''))
    out += body
    out.append("\t\t(embedded_fonts no)\n\t)\n)\n")
    # place Reference/Value at sensible spots (unit-independent)
    text = "".join(out)
    with open(path, "w") as f:
        f.write(text)


# --------------------------------------------------------------------------- #
# Emit footprint
# --------------------------------------------------------------------------- #
def ball_xy(ball):
    r = ROWS.index(ball[0])
    c = int(ball[1:]) - 1
    off = (len(COLS) - 1) / 2 * PITCH
    return (round(c * PITCH - off, 4), round(r * PITCH - off, 4))


def uid(seed):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"gw5at15/{seed}"))


def emit_footprint(path, model_rel):
    hb = BODY / 2
    s = []
    s.append(f'(footprint {q(FP_NAME)}\n\t(version 20241229)\n\t(generator "gen_gw5at15")\n'
             f'\t(generator_version "9.0")\n\t(layer "F.Cu")\n'
             f'\t(descr "Gowin MBGA-132 (MG132) 8x8mm, 14x14 grid, 0.5mm pitch, 132 balls (outer 3 rings). '
             f'Ball 0.30mm nom, land 0.25mm per Gowin UG983E Figure 4-7/4-8 (GW5AT-15)")\n'
             f'\t(tags "Gowin MBGA MG132 BGA-132 GW5AT-15")\n')
    s.append(f'\t(property "Reference" "REF**" (at 0 {fmt(-hb - 1.2)} 0) (layer "F.SilkS") (uuid "{uid("ref")}")\n'
             f'\t\t(effects (font (size 1 1) (thickness 0.15))))\n')
    s.append(f'\t(property "Value" {q(FP_NAME)} (at 0 {fmt(hb + 1.2)} 0) (layer "F.Fab") (uuid "{uid("val")}")\n'
             f'\t\t(effects (font (size 0.6 0.6) (thickness 0.1))))\n')
    s.append(f'\t(property "Datasheet" {q(DATASHEET)} (at 0 0 0) (layer "F.Fab") (hide yes) (uuid "{uid("ds")}")\n'
             f'\t\t(effects (font (size 1.27 1.27) (thickness 0.15))))\n')
    s.append(f'\t(property "Description" "Gowin MBGA-132 8x8mm P0.5mm" (at 0 0 0) (layer "F.Fab") (hide yes) (uuid "{uid("desc")}")\n'
             f'\t\t(effects (font (size 1.27 1.27) (thickness 0.15))))\n')
    s.append("\t(attr smd)\n")
    # silkscreen: corner marks 0.15 outside body, pin-1 chamfer marker
    so = hb + 0.11
    L = 1.5
    for sx in (-1, 1):
        for sy in (-1, 1):
            cx, cy = sx * so, sy * so
            s.append(f'\t(fp_line (start {fmt(cx)} {fmt(cy)}) (end {fmt(cx - sx * L)} {fmt(cy)}) (stroke (width 0.12) (type solid)) (layer "F.SilkS") (uuid "{uid(f"sx{sx}{sy}")}"))\n')
            s.append(f'\t(fp_line (start {fmt(cx)} {fmt(cy)}) (end {fmt(cx)} {fmt(cy - sy * L)}) (stroke (width 0.12) (type solid)) (layer "F.SilkS") (uuid "{uid(f"sy{sx}{sy}")}"))\n')
    s.append(f'\t(fp_poly (pts (xy {fmt(-so)} {fmt(-so)}) (xy {fmt(-so - 0.5)} {fmt(-so)}) (xy {fmt(-so)} {fmt(-so - 0.5)}))'
             f' (stroke (width 0.12) (type solid)) (fill yes) (layer "F.SilkS") (uuid "{uid("pin1")}"))\n')
    # fab outline with pin-1 chamfer
    c = 1.0
    pts = [(-hb + c, -hb), (hb, -hb), (hb, hb), (-hb, hb), (-hb, -hb + c), (-hb + c, -hb)]
    for i in range(len(pts) - 1):
        (x1, y1), (x2, y2) = pts[i], pts[i + 1]
        s.append(f'\t(fp_line (start {fmt(x1)} {fmt(y1)}) (end {fmt(x2)} {fmt(y2)}) (stroke (width 0.1) (type solid)) (layer "F.Fab") (uuid "{uid(f"fab{i}")}"))\n')
    # courtyard: body + 1.0 mm (IPC-7351 BGA), 0.01 grid
    cy = hb + 1.0
    s.append(f'\t(fp_rect (start {fmt(-cy)} {fmt(-cy)}) (end {fmt(cy)} {fmt(cy)}) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd") (uuid "{uid("crt")}"))\n')
    s.append(f'\t(fp_text user "${{REFERENCE}}" (at 0 0 0) (layer "F.Fab") (uuid "{uid("reftxt")}")\n'
             f'\t\t(effects (font (size 1 1) (thickness 0.15))))\n')
    for ball in sorted(expected_balls(), key=lambda b: (ROWS.index(b[0]), int(b[1:]))):
        x, y = ball_xy(ball)
        s.append(f'\t(pad {q(ball)} smd circle (at {fmt(x)} {fmt(y)}) (size {PAD_D} {PAD_D}) (property pad_prop_bga)\n'
                 f'\t\t(layers "F.Cu" "F.Mask" "F.Paste") (uuid "{uid("pad" + ball)}"))\n')
    if model_rel:
        s.append(f'\t(model {q(model_rel)}\n\t\t(offset (xyz 0 0 0))\n\t\t(scale (xyz 1 1 1))\n\t\t(rotate (xyz 0 0 0))\n\t)\n')
    s.append("\t(embedded_fonts no)\n)\n")
    with open(path, "w") as f:
        f.write("".join(s))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ug1224", required=True)
    ap.add_argument("--ug983")
    ap.add_argument("--dk-sch")
    ap.add_argument("--easyeda", help="easyeda2kicad .kicad_sym containing C54067362")
    ap.add_argument("--easyeda-fp", help="easyeda2kicad .kicad_mod of C54067362")
    ap.add_argument("--lib-dir", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--model", default="${KIPRJMOD}/lib/usbc_sfp.3dshapes/Gowin_MBGA-132_8x8mm.step",
                    help="3D model path to embed in the footprint ('' for none)")
    a = ap.parse_args()

    pins = parse_ug1224(a.ug1224)
    for p in pins:
        p["unit"] = assign_unit(p)
    rep = Report()
    check_internal(pins, rep)
    if a.ug983:
        check_ug983(a.ug983, pins, rep)
    if a.dk_sch:
        check_dk(a.dk_sch, pins, rep)
    if a.easyeda or a.easyeda_fp:
        check_easyeda(a.easyeda, a.easyeda_fp, pins, rep)
    print("[units]")
    for u, n in UNIT_NAMES.items():
        print(f"  unit {u} {n}: {sum(1 for p in pins if p['unit'] == u)} pins")
    if rep.fail:
        sys.exit(f"{rep.fail} check(s) FAILED - not writing outputs")

    os.makedirs(os.path.join(a.lib_dir, f"{FP_LIB}.pretty"), exist_ok=True)
    emit_symbol(pins, os.path.join(a.lib_dir, "gw5at.kicad_sym"))
    emit_footprint(os.path.join(a.lib_dir, f"{FP_LIB}.pretty", FP_NAME + ".kicad_mod"), a.model)
    with open(os.path.join(a.lib_dir, "gw5at15_mg132_pinout.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ball", "name", "function", "bank", "diff_pair", "termination_during_config", "symbol_unit", "x_mm", "y_mm"])
        for p in sorted(pins, key=lambda p: (ROWS.index(p["ball"][0]), int(p["ball"][1:]))):
            x, y = ball_xy(p["ball"])
            w.writerow([p["ball"], p["name"], p["func"], p["bank"], p["diff"], p["term"], UNIT_NAMES[p["unit"]], x, y])
    print(f"wrote symbol/footprint/csv to {a.lib_dir} ({rep.warn} warning(s))")


if __name__ == "__main__":
    main()
