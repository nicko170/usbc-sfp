#!/usr/bin/env python3
"""Build the rev2 `usbc_sfp` KiCad library (everything except the FPGA symbol,
which gen_gw5at15.py generates into gw5at.kicad_sym).

  * usbc_sfp.kicad_sym  -- symbols for every part in parts.PARTS, each with
                           LCSC / MPN / Manufacturer / Datasheet fields.
                           Stock KiCad symbols are copied (with `extends`
                           flattened) and their pins checked against the
                           datasheet tables in parts.py.
  * usbc_sfp.pretty/    -- footprints that KiCad does not ship (or ships wrong),
                           generated from the drawings cited inline.
  * usbc_sfp.3dshapes/  -- 3D models copied from an easyeda2kicad download
                           (--easyeda-dir, optional, cosmetic only).

Usage:
  python3 build_lib.py [--lib-dir DIR] [--easyeda-dir /tmp/x/lib.3dshapes]
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts as P  # noqa: E402

KICAD_SYM = "/usr/share/kicad/symbols"
KICAD_FP = "/usr/share/kicad/footprints"
MODEL_VAR = "${KIPRJMOD}/lib/usbc_sfp.3dshapes"   # project lives in hardware/rev2/


# --------------------------------------------------------------------------- #
# S-expression parse / serialise (keeps quoted strings distinct from atoms)
# --------------------------------------------------------------------------- #
class Q(str):
    """A quoted string token."""


_TOK = re.compile(r'\s*(\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+)')


def sx_parse(text):
    stack = [[]]
    for m in _TOK.finditer(text):
        t = m.group(1)
        if t == "(":
            stack.append([])
        elif t == ")":
            node = stack.pop()
            stack[-1].append(node)
        elif t.startswith('"'):
            stack[-1].append(Q(re.sub(r"\\(.)", r"\1", t[1:-1])))
        else:
            stack[-1].append(t)
    return stack[0][0]


def sx_dump(node, ind=0):
    if isinstance(node, Q):
        return '"' + node.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(node, str):
        return node
    if all(not isinstance(c, list) for c in node):
        return "(" + " ".join(sx_dump(c) for c in node) + ")"
    pad = "\t" * (ind + 1)
    out = "(" + sx_dump(node[0])
    for c in node[1:]:
        out += "\n" + pad + sx_dump(c, ind + 1) if isinstance(c, list) else " " + sx_dump(c)
    return out + "\n" + "\t" * ind + ")"


def kids(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def walk(node, key):
    if isinstance(node, list):
        if node and node[0] == key:
            yield node
        for c in node:
            yield from walk(c, key)


def set_prop(sym, name, value, hide=True):
    for p in kids(sym, "property"):
        if p[1] == name:
            p[2] = Q(value)
            return
    eff = ["effects", ["font", ["size", "1.27", "1.27"]]]
    if hide:
        eff.append(["hide", "yes"])
    # insert after the last existing property
    idx = max(i for i, c in enumerate(sym) if isinstance(c, list) and c and c[0] == "property") + 1
    sym.insert(idx, ["property", Q(name), Q(value), ["at", "0", "0", "0"], eff])


# --------------------------------------------------------------------------- #
# Symbols
# --------------------------------------------------------------------------- #
_stock_cache = {}


def stock_symbol(lib, name):
    """Return a deep copy of a stock symbol with `extends` flattened."""
    if lib not in _stock_cache:
        _stock_cache[lib] = sx_parse(open(os.path.join(KICAD_SYM, lib + ".kicad_sym"), encoding="utf-8").read())
    syms = {s[1]: s for s in kids(_stock_cache[lib], "symbol")}
    import copy
    s = copy.deepcopy(syms[name])
    ext = kids(s, "extends")
    if ext:
        base = copy.deepcopy(syms[ext[0][1]])
        derived_props = {p[1]: p for p in kids(s, "property")}
        for i, c in enumerate(base):
            if isinstance(c, list) and c and c[0] == "property" and c[1] in derived_props:
                base[i] = derived_props.pop(c[1])
        for p in derived_props.values():
            base.insert(1, p)
        for sub in kids(base, "symbol"):
            sub[1] = Q(sub[1].replace(base[1], name, 1))
        base[1] = Q(name)
        s = base
    return s


def rename_symbol(s, new):
    old = s[1]
    for sub in kids(s, "symbol"):
        sub[1] = Q(new + sub[1][len(old):])
    s[1] = Q(new)


def custom_symbol(name, spec):
    """Simple box symbol; spec = [(num, name, etype, 'L'|'R'), ...]."""
    G = 2.54
    left = [p for p in spec if p[3] == "L"]
    right = [p for p in spec if p[3] == "R"]
    rows = max(len(left), len(right))
    lw = max([len(p[1]) for p in left] + [0])
    rw = max([len(p[1]) for p in right] + [0])
    half = G * max(2, round(((lw + rw) * 1.0 + 3) / 2 / G + 0.49))
    top = G * ((rows + 2) // 2)
    bot = top - G * (rows + 1)
    unit = ["symbol", Q(f"{name}_1_1"),
            ["rectangle", ["start", f"{-half:g}", f"{top:g}"], ["end", f"{half:g}", f"{bot:g}"],
             ["stroke", ["width", "0.254"], ["type", "default"]], ["fill", ["type", "background"]]]]
    for side, lst in (("L", left), ("R", right)):
        for i, (num, pname, et, _) in enumerate(lst):
            y = top - G * (i + 1)  # pins on the 2.54 mm grid
            x, rot = (-half - G, "0") if side == "L" else (half + G, "180")
            unit.append(["pin", et, "line", ["at", f"{x:g}", f"{y:g}", rot], ["length", "2.54"],
                         ["name", Q(pname), ["effects", ["font", ["size", "1.27", "1.27"]]]],
                         ["number", Q(num), ["effects", ["font", ["size", "1.27", "1.27"]]]]])
    font = ["effects", ["font", ["size", "1.27", "1.27"]]]
    return ["symbol", Q(name), ["pin_names", ["offset", "1.016"]], ["exclude_from_sim", "no"],
            ["in_bom", "yes"], ["on_board", "yes"],
            ["property", Q("Reference"), Q("U"), ["at", "0", f"{top + 2.54:g}", "0"], font],
            ["property", Q("Value"), Q(name), ["at", "0", f"{bot - 2.54:g}", "0"], font],
            ["property", Q("Footprint"), Q(""), ["at", "0", "0", "0"], font + [["hide", "yes"]]],
            ["property", Q("Datasheet"), Q(""), ["at", "0", "0", "0"], font + [["hide", "yes"]]],
            ["property", Q("Description"), Q(""), ["at", "0", "0", "0"], font + [["hide", "yes"]]],
            unit, ["embedded_fonts", "no"]]


def sym_pins(s):
    out = {}
    for p in walk(s, "pin"):
        num = kids(p, "number")[0][1]
        nm = kids(p, "name")[0][1]
        out.setdefault(num, nm)
    return out


def build_symbol(part):
    src = part["source"]
    if src[0] in ("stock", "stock-drop"):
        s = stock_symbol(src[1], src[2])
        if src[0] == "stock-drop":
            drop = set(src[3])
            for sub in kids(s, "symbol"):
                sub[:] = [c for c in sub if not (isinstance(c, list) and c and c[0] == "pin"
                                                 and kids(c, "number")[0][1] in drop)]
        rename_symbol(s, part["name"])
    else:
        s = custom_symbol(part["name"], src[1])
        ref = part.get("ref") or ("Y" if part["name"].startswith("CO53") else ("J" if "Cage" in part["name"] else "U"))
        set_prop(s, "Reference", ref, hide=False)
    # pin check against the datasheet table
    got = {k: P.norm(v) for k, v in sym_pins(s).items()}
    want = {k: P.norm(v) for k, v in part["ds_pins"].items()}
    if got != want:
        diff = sorted(set(got.items()) ^ set(want.items()))
        sys.exit(f"{part['name']}: symbol pins disagree with datasheet table: {diff}")
    # remove stale stock-only fields and set ours
    s[:] = [c for c in s if not (isinstance(c, list) and c and c[0] == "property"
                                 and c[1] in ("ki_locked_dummy",))]
    set_prop(s, "Value", part["mpn"], hide=False)
    set_prop(s, "Footprint", part["footprint"])
    set_prop(s, "Datasheet", part["datasheet"])
    set_prop(s, "Description", part["desc"])
    set_prop(s, "LCSC", part["lcsc"])
    set_prop(s, "MPN", part["mpn"])
    set_prop(s, "Manufacturer", part["mfr"])
    set_prop(s, "Verification", part["verify"])
    return s


# --------------------------------------------------------------------------- #
# Footprints
# --------------------------------------------------------------------------- #
def f(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class FP:
    def __init__(self, name, descr, tags, attr="smd"):
        self.name, self.items = name, []
        self.descr, self.tags, self.attr = descr, tags, attr

    def u(self, *seed):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{self.name}/{'/'.join(map(str, seed))}/{len(self.items)}"))

    def line(self, x1, y1, x2, y2, layer, w):
        self.items.append(f'\t(fp_line (start {f(x1)} {f(y1)}) (end {f(x2)} {f(y2)}) '
                          f'(stroke (width {w}) (type solid)) (layer "{layer}") (uuid "{self.u()}"))')

    def rect(self, x1, y1, x2, y2, layer, w):
        self.items.append(f'\t(fp_rect (start {f(x1)} {f(y1)}) (end {f(x2)} {f(y2)}) '
                          f'(stroke (width {w}) (type solid)) (fill no) (layer "{layer}") (uuid "{self.u()}"))')

    def poly(self, pts, layer):
        p = " ".join(f"(xy {f(x)} {f(y)})" for x, y in pts)
        self.items.append(f'\t(fp_poly (pts {p}) (stroke (width 0.12) (type solid)) (fill yes) '
                          f'(layer "{layer}") (uuid "{self.u()}"))')

    def text(self, s, x, y, layer, size=1.0, rot=0):
        self.items.append(f'\t(fp_text user "{s}" (at {f(x)} {f(y)} {rot}) (layer "{layer}") (uuid "{self.u()}")\n'
                          f'\t\t(effects (font (size {size} {size}) (thickness {size * 0.15:.3f}))))')

    def smd(self, num, x, y, w, h, shape="roundrect"):
        rr = " (roundrect_rratio 0.25)" if shape == "roundrect" else ""
        self.items.append(f'\t(pad "{num}" smd {shape} (at {f(x)} {f(y)}) (size {f(w)} {f(h)}) '
                          f'(layers "F.Cu" "F.Mask" "F.Paste"){rr} (uuid "{self.u(num)}"))')

    def tht(self, num, x, y, pad, drill, shape="circle"):
        self.items.append(f'\t(pad "{num}" thru_hole {shape} (at {f(x)} {f(y)}) (size {f(pad)} {f(pad)}) '
                          f'(drill {f(drill)}) (layers "*.Cu" "*.Mask") (uuid "{self.u(num, x, y)}"))')

    def npth(self, x, y, d):
        self.items.append(f'\t(pad "" np_thru_hole circle (at {f(x)} {f(y)}) (size {f(d)} {f(d)}) '
                          f'(drill {f(d)}) (layers "*.Cu" "*.Mask") (uuid "{self.u("np", x, y)}"))')

    def write(self, path, ref_xy, val_xy, model=None):
        hdr = (f'(footprint "{self.name}"\n\t(version 20241229)\n\t(generator "build_lib")\n'
               f'\t(generator_version "9.0")\n\t(layer "F.Cu")\n\t(descr "{self.descr}")\n\t(tags "{self.tags}")\n'
               f'\t(property "Reference" "REF**" (at {f(ref_xy[0])} {f(ref_xy[1])} 0) (layer "F.SilkS") '
               f'(uuid "{self.u("ref")}")\n\t\t(effects (font (size 1 1) (thickness 0.15))))\n'
               f'\t(property "Value" "{self.name}" (at {f(val_xy[0])} {f(val_xy[1])} 0) (layer "F.Fab") '
               f'(uuid "{self.u("val")}")\n\t\t(effects (font (size 0.5 0.5) (thickness 0.08))))\n'
               f'\t(attr {self.attr})\n')
        body = "\n".join(self.items) + "\n"
        mdl = ""
        if model:
            path3d, off, rot = model
            mdl = (f'\t(model "{path3d}"\n\t\t(offset (xyz {f(off[0])} {f(off[1])} {f(off[2])}))\n'
                   f'\t\t(scale (xyz 1 1 1))\n\t\t(rotate (xyz {f(rot[0])} {f(rot[1])} {f(rot[2])}))\n\t)\n')
        with open(path, "w") as fh:
            fh.write(hdr + body + mdl + "\t(embedded_fonts no)\n)\n")


def fp_oscillator(d):
    """HCI CO53D6 'LAND PATTERN SUGGESTION' (drawing CSO5032p6D rev1), top view:
    pads 0.9 (x) x 1.2 (y), x pitch 1.27, rows 2.0 apart (centre-centre).
    Pin 1 bottom-left, 1-2-3 left->right along bottom, 4-5-6 right->left on top."""
    fp = FP(P.FP_OSC, "HCI CO53D6 5.0x3.2mm 6-pad LVDS oscillator, land per HCI datasheet "
                      "(0.9x1.2 pads, 1.27 pitch, 2.0 row pitch)", "oscillator LVDS 5032 6pin HCI")
    W, H, py, pw, ph, e = 5.0, 3.2, 1.0, 0.9, 1.2, 1.27
    for i, x in enumerate((-e, 0, e)):
        fp.smd(str(i + 1), x, py, pw, ph)          # 1,2,3 bottom
        fp.smd(str(6 - i), x, -py, pw, ph)         # 6,5,4 top
    fp.rect(-W / 2, -H / 2, W / 2, H / 2, "F.Fab", 0.1)
    fp.line(-W / 2, H / 2 - 0.6, -W / 2 + 0.6, H / 2, "F.Fab", 0.1)
    s = 0.12 / 2 + 0.1
    xo, yo = W / 2 + s, H / 2 + s
    x_in = e + pw / 2 + 0.2
    for sx in (-1, 1):
        fp.line(sx * x_in, -yo, sx * xo, -yo, "F.SilkS", 0.12)
        fp.line(sx * x_in, yo, sx * xo, yo, "F.SilkS", 0.12)
        fp.line(sx * xo, -yo, sx * xo, yo, "F.SilkS", 0.12)
    fp.poly([(-e - 0.3, yo + 0.25), (-e + 0.3, yo + 0.25), (-e, yo + 0.05)], "F.SilkS")  # pin-1 marker
    c = 0.25
    fp.rect(-max(W / 2, e + pw / 2) - c, -max(H / 2, py + ph / 2) - c,
            max(W / 2, e + pw / 2) + c, max(H / 2, py + ph / 2) + c, "F.CrtYd", 0.05)
    fp.text("${REFERENCE}", 0, 0, "F.Fab", 0.8)
    return fp


def fp_dqa(d):
    """TI DQA0010A EXAMPLE BOARD LAYOUT (SLVSBO7O p.29): 10X 0.565 long, 8X 0.2 wide,
    pins 3/8 0.4 wide, pitch 0.5, columns 0.835 centre-centre. Pin 1 top-left."""
    fp = FP(P.FP_DQA, "TI USON-10 DQA0010A 2.5x1.0mm P0.5mm, land per TI SLVSBO7O example board layout "
                      "(TPD4E05U06DQA); also compatible with DQA0010B", "USON-10 DQA TPD4E05U06")
    cx, pl = 0.835 / 2, 0.565
    for i in range(5):
        y = -1.0 + 0.5 * i
        w = 0.4 if i == 2 else 0.2
        fp.smd(str(i + 1), -cx, y, pl, w)
        fp.smd(str(10 - i), cx, y, pl, w)
    fp.rect(-0.5, -1.25, 0.5, 1.25, "F.Fab", 0.1)
    fp.line(-0.5, -1.0, -0.25, -1.25, "F.Fab", 0.1)
    fp.line(-0.2, -1.41, 0.2, -1.41, "F.SilkS", 0.12)
    fp.line(-0.2, 1.41, 0.2, 1.41, "F.SilkS", 0.12)
    fp.poly([(-0.85, -1.45), (-0.55, -1.45), (-0.7, -1.3)], "F.SilkS")
    fp.rect(-0.95, -1.55, 0.95, 1.55, "F.CrtYd", 0.05)
    fp.text("${REFERENCE}", 0, 0, "F.Fab", 0.3, rot=90)
    return fp


def fp_sx3m(d):
    """SCTF SX3M (3CM series 3.2x2.5) 'Solder pad layout' p.4: pads 1.2 (x) x 0.95 (y), centre pitch
    2.2 (x) / 1.75 (y). Top view: pin 1 bottom-left, 2 bottom-right, 3 top-right, 4 top-left."""
    fp = FP(P.FP_SX3M, "SCTF SX3M 3.2x2.5mm 4-pad oscillator, land per SCTF datasheet (1.2x0.95, 2.2/1.75 pitch)",
            "oscillator 3225 SCTF SX3M")
    W, H, px, py, pw, ph = 3.2, 2.5, 1.1, 0.875, 1.2, 0.95
    for num, x, y in (("1", -px, py), ("2", px, py), ("3", px, -py), ("4", -px, -py)):
        fp.smd(num, x, y, pw, ph)
    fp.rect(-W / 2, -H / 2, W / 2, H / 2, "F.Fab", 0.1)
    fp.line(-W / 2, H / 2 - 0.5, -W / 2 + 0.5, H / 2, "F.Fab", 0.1)
    yo = H / 2 + 0.16
    fp.line(-0.35, -yo, 0.35, -yo, "F.SilkS", 0.12)
    fp.line(-0.35, yo, 0.35, yo, "F.SilkS", 0.12)
    fp.poly([(-px - 0.85, py + 0.2), (-px - 0.85, py + 0.7), (-px - 0.55, py + 0.45)], "F.SilkS")  # pin-1
    fp.rect(-px - pw / 2 - 0.25, -H / 2 - 0.25, px + pw / 2 + 0.25, H / 2 + 0.25, "F.CrtYd", 0.05)
    fp.text("${REFERENCE}", 0, 0, "F.Fab", 0.6)
    return fp


def _fp_ti_sot23_6(name, row, src):
    """TI SOT-23-6 EXAMPLE BOARD LAYOUT: 6X (1.1 x 0.6) pads, 0.95 pitch, `row` centre-centre.
    Pin 1 top-left, 1-2-3 down the left, 4-5-6 up the right (TI top view)."""
    fp = FP(name, f"TI SOT-23-6 {src} example board layout (1.1x0.6 pads, 0.95 pitch, {row} row pitch)",
            f"SOT-23-6 {src}")
    for i in range(3):
        y = -0.95 + 0.95 * i
        fp.smd(str(i + 1), -row / 2, y, 1.1, 0.6)
        fp.smd(str(6 - i), row / 2, y, 1.1, 0.6)
    fp.rect(-0.8, -1.45, 0.8, 1.45, "F.Fab", 0.1)
    fp.line(-0.8, -1.05, -0.4, -1.45, "F.Fab", 0.1)
    fp.line(-0.2, -1.56, 0.2, -1.56, "F.SilkS", 0.12)
    fp.line(-0.2, 1.56, 0.2, 1.56, "F.SilkS", 0.12)
    fp.poly([(-row / 2 - 0.3, -1.85), (-row / 2 + 0.3, -1.85), (-row / 2, -1.6)], "F.SilkS")  # pin-1 (0.35 clear of pad 1)
    fp.rect(-row / 2 - 0.8, -1.75, row / 2 + 0.8, 1.75, "F.CrtYd", 0.05)
    fp.text("${REFERENCE}", 0, 0, "F.Fab", 0.5, rot=90)
    return fp


def fp_ddc6(d):
    return _fp_ti_sot23_6(P.FP_DDC6, 2.7, "DDC0006A")


def fp_dbv6(d):
    return _fp_ti_sot23_6(P.FP_DBV6, 2.6, "DBV0006A")


def fp_smf(d):
    """MDD SMF series 'Suggested Pad Layout': 1.2x1.2 pads, 3.2 centre-centre (2.0 gap, 4.4 span).
    Pad 1 = cathode (band)."""
    fp = FP(P.FP_SMF, "SOD-123FL, land per MDD SMF-series datasheet (1.2x1.2 pads, 3.2 c-c)", "SOD-123FL TVS SMF")
    fp.smd("1", -1.6, 0, 1.2, 1.2)
    fp.smd("2", 1.6, 0, 1.2, 1.2)
    fp.rect(-1.4, -0.9, 1.4, 0.9, "F.Fab", 0.1)
    fp.line(-0.9, -0.9, -0.9, 0.9, "F.Fab", 0.1)
    fp.line(-2.45, -0.95, 1.0, -0.95, "F.SilkS", 0.12)
    fp.line(-2.45, 0.95, 1.0, 0.95, "F.SilkS", 0.12)
    fp.line(-2.45, -0.95, -2.45, 0.95, "F.SilkS", 0.12)      # pin-1 (cathode) bracket
    fp.rect(-2.55, -1.1, 2.55, 1.1, "F.CrtYd", 0.05)
    fp.text("${REFERENCE}", 0, 0, "F.Fab", 0.5)
    return fp


def fp_led0603(d):
    """KENTO KT-0603 'Soldering PAD Suggested': 0.70x0.70 pads, 0.70 gap (centres +-0.70).
    Pad 1 = cathode."""
    fp = FP(P.FP_LED0603, "LED 0603, land per KENTO KT-0603 datasheet (0.7x0.7 pads, 0.7 gap)", "LED 0603 KENTO")
    fp.smd("1", -0.7, 0, 0.7, 0.7)
    fp.smd("2", 0.7, 0, 0.7, 0.7)
    fp.rect(-0.8, -0.4, 0.8, 0.4, "F.Fab", 0.1)
    fp.line(-0.5, -0.4, -0.5, 0.4, "F.Fab", 0.1)
    fp.line(-1.35, -0.6, 0.8, -0.6, "F.SilkS", 0.12)
    fp.line(-1.35, 0.6, 0.8, 0.6, "F.SilkS", 0.12)
    fp.line(-1.35, -0.6, -1.35, 0.6, "F.SilkS", 0.12)       # pin-1 (cathode) bracket
    fp.rect(-1.45, -0.7, 1.3, 0.7, "F.CrtYd", 0.05)
    fp.text("${REFERENCE}", 0, 0, "F.Fab", 0.3)
    return fp


# SFP host layout.  Origin = KiCad stock Connector:Connector_SFP_and_Cage origin
# (rear row of d0.95 cage holes, middle hole).  Datum A (cage d0.85 hole) is at
# (-7.1, -7.125); +x is towards the rear, -x towards the bezel; KiCad y down.
DATUM_A = (-7.1, -7.125)


def fp_sfp_connector(d):
    """Molex SD-74441-001 rev AC2 sheet 3 '20 CIRCUIT MOTHER BOARD RECOMMENDED PCB LAYOUT'.
    Drawing frame: origin datum A, u along the rows, v across the rows:
      pins 1..10  : v = -3.20, u = 3.73 + 0.8*(n-1)
      pins 20..11 : v = +5.00, u = 3.33 + 0.8*(20-n)
      pegs d1.55  : v = +0.90, u = 2.33 and 11.93
      pads 0.50 (along u) x 2.00 (along v)
    TE 2227302/2007194 detail J/D give the same pattern to 3 decimals (11.925, 9.6 peg pitch),
    so u uses 2.325 / 3.325 / 3.725 (Molex rounds these to 2 decimals).  TE puts pins 1-10 on the
    bezel side, i.e. KiCad x = A.x + v, y = A.y + u."""
    ax, ay = DATUM_A
    fp = FP(P.FP_SFP, "Molex 74441-0010 SFP/SFP+ host connector, land per Molex SD-74441-001 rev AC2 sheet 3. "
                      "Origin shared with " + P.FP_CAGE + " (place both at the same XY)", "SFP SFP+ Molex 74441")
    for n in range(1, 21):
        if n <= 10:
            v, u = -3.20, 3.725 + 0.8 * (n - 1)
        else:
            v, u = 5.00, 3.325 + 0.8 * (20 - n)
        fp.smd(str(n), ax + v, ay + u, 2.0, 0.5, shape="rect")
    for u in (2.325, 11.925):
        fp.npth(ax + 0.90, ay + u, 1.55)
    # body (sheet 2: B = 11.00 long, 7.95 deep incl. 0.28 lip) centred on the pegs
    cy = ay + (2.325 + 11.925) / 2
    fp.rect(ax + 0.9 - 4.1, cy - 5.5, ax + 0.9 + 4.1, cy + 5.5, "F.Fab", 0.1)
    fp.poly([(ax - 3.2 - 1.6, ay + 3.725), (ax - 3.2 - 1.2, ay + 3.725 - 0.3), (ax - 3.2 - 1.2, ay + 3.725 + 0.3)], "F.SilkS")
    fp.rect(ax + 0.9 - 4.1 - 0.25, cy - 5.5 - 0.25, ax + 0.9 + 4.1 + 0.25, cy + 5.5 + 0.25, "F.CrtYd", 0.05)
    fp.text("${REFERENCE}", ax + 0.9, cy, "F.Fab", 0.8, rot=90)
    return fp


def fp_cage(d):
    """TE 2227302 rev A2 sheet 2 / 2007194 rev D2 sheet 2 recommended PCB layout (identical hole
    pattern).  TE frame: X datum = front, x to the rear; datum A (d0.85) at X+34.5; rows 14.25 apart.
      d1.05 plated (2x2 square pads 'PADS AND VIAS CHASSIS GROUND'):
        top row    : X+4.5 (datum B), X+14.5, X+24.5
        bottom row : X+9.5, X+19.5, A-5, A+5
        middle     : (X+24.5, top+5.675), (X+4.5, top+8.575), (X+24.5, top+11.075)
      d0.85 plated : datum A (top row)
      d0.95 (plating optional; plated here, 1.5 pad): A-7.2, A-2.5, A+2.5 on both rows;
                     A+7.1 at top+2.325 / +7.125 / +11.925 (rear column)."""
    ax, ay = DATUM_A
    X = ax - 34.5
    fp = FP(P.FP_CAGE, "SFP/SFP+ 1x1 cage host layout per TE 2227302 (rev A2) and 2007194 (rev D2) customer "
                       "drawings sheet 2 (MSA layout). Origin shared with " + P.FP_SFP, "SFP SFP+ cage TE",
            attr="through_hole")
    top, bot = ay, ay + 14.25
    holes105 = [(X + 4.5, top), (X + 14.5, top), (X + 24.5, top),
                (X + 9.5, bot), (X + 19.5, bot), (ax - 5, bot), (ax + 5, bot),
                (X + 24.5, top + 5.675), (X + 4.5, top + 8.575), (X + 24.5, top + 11.075)]
    for x, y in holes105:
        fp.tht("SH", x, y, 2.0, 1.05, shape="rect")
    fp.tht("SH", ax, ay, 2.0, 0.85, shape="rect")
    for dx in (-7.2, -2.5, 2.5):
        for y in (top, bot):
            fp.tht("SH", ax + dx, y, 1.5, 0.95)
    for dy in (2.325, 7.125, 11.925):
        fp.tht("SH", ax + 7.1, top + dy, 1.5, 0.95)
    # cage body 48.7 x 14.5 (sheet 1), rear at x=0 as in KiCad stock footprint; PCB edge = X datum
    fp.rect(-48.7, -7.25, 0, 7.25, "F.Fab", 0.1)
    fp.line(X, -9, X, 9, "Dwgs.User", 0.12)
    fp.text("PCB edge (datum X)", X - 0.8, 0, "Dwgs.User", 0.8, rot=90)
    fp.text("keep-out: no components/traces in cage footprint except chassis GND", -24, -9.5, "Cmts.User", 0.6)
    fp.line(X, -8.2, 1.2, -8.2, "F.SilkS", 0.12)
    fp.line(X, 8.2, 1.2, 8.2, "F.SilkS", 0.12)
    fp.line(1.2, -8.2, 1.2, 8.2, "F.SilkS", 0.12)
    fp.rect(-49.2, -8.63, 1.45, 8.63, "F.CrtYd", 0.05)
    fp.text("${REFERENCE}", -24, 0, "F.Fab", 1.0)
    return fp


# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lib-dir", default=HERE)
    ap.add_argument("--easyeda-dir", help="easyeda2kicad *.3dshapes dir (untrusted; only STEP/WRL copied)")
    a = ap.parse_args()

    # symbols
    lib = ["kicad_symbol_lib", ["version", "20241209"], ["generator", Q("build_lib")],
           ["generator_version", Q("9.0")]]
    for part in P.PARTS:
        lib.append(build_symbol(part))
    sym_path = os.path.join(a.lib_dir, P.LIB + ".kicad_sym")
    with open(sym_path, "w") as fh:
        fh.write(sx_dump(lib) + "\n")
    subprocess.run(["kicad-cli", "sym", "upgrade", "--force", sym_path], check=True, capture_output=True)

    # footprints
    pretty = os.path.join(a.lib_dir, P.LIB + ".pretty")
    shapes = os.path.join(a.lib_dir, P.LIB + ".3dshapes")
    os.makedirs(pretty, exist_ok=True)
    os.makedirs(shapes, exist_ok=True)
    models = {}
    # 3D models (cosmetic only).  EasyEDA STEP files are positioned for EasyEDA's own footprint
    # origin; offset/rotation below map them onto ours.  They come from a rigid fit of the
    # EasyEDA pads onto our pads (max residual: USB-C 0.025 mm, SFP conn 0.05 mm).
    # KiCad 3D frame has y up: offset_y = -footprint_dy, rot_z = -footprint_rotation.
    ee_models = {  # footprint: (easyeda step, local name, offset, rotation)
        # z offsets lift the EasyEDA geometry onto the board top: the oscillator STEP spans z -1.0..0 (it
        # rendered inside the board) and the BGA STEP has its balls at z -0.2..0
        # (tests/test_connector_mech.py::test_no_3d_model_below_the_board_surface)
        P.FP_OSC: ("OSC-SMD_6P-L5.0-W3.2-P1.27.step", "HCI_CO53D6_5.0x3.2mm.step", (0, 0, 1.0), (0, 0, 0)),
        P.FP_BGA: ("CSBGA-132_L8.0-W8.0-P0.50-TL_GW1N-2K-MG132X1.step", "Gowin_MBGA-132_8x8mm.step",
                   (0, 0, 0.2), (0, 0, 0)),
        # USB-C / SFP connector / cage: generated from the drawings (gen_models.py), not EasyEDA
    }
    for fpn, (src, dst, off, rot) in ee_models.items():
        if a.easyeda_dir:
            sp = os.path.join(a.easyeda_dir, src)
            if os.path.isfile(sp) and not os.path.islink(sp):
                shutil.copyfile(sp, os.path.join(shapes, dst))
        if os.path.isfile(os.path.join(shapes, dst)):
            models[fpn] = (f"{MODEL_VAR}/{dst}", off, rot)
    models[P.FP_DQA] = ("${KICAD9_3DMODEL_DIR}/Package_SON.3dshapes/USON-10_2.5x1.0mm_P0.5mm.step",
                        (0, 0, 0), (0, 0, 0))
    # edge parts: STEP models generated from the manufacturer drawings in footprint coordinates
    # (gen_models.py; offset 0, rotation 0) -- one file for kicad-cli render, the STEP / GLB export and the
    # web viewer.  tests/test_connector_mech.py checks them against the footprints and the board edge.
    import gen_models
    gen_models.OUT = shapes
    gen_models.main()
    for fpn, key in ((P.FP_USBC, "usbc"), (P.FP_SFP, "sfp"), (P.FP_CAGE, "cage")):
        models[fpn] = (f"{MODEL_VAR}/{gen_models.MODELS[key]().name}.step", (0, 0, 0), (0, 0, 0))
    # USB-C: KiCad's stock footprint is correct (checked against Molex SD-105450-001) but KiCad
    # ships no 3D model for it, so copy it verbatim and attach the generated model.
    usbc = open(os.path.join(KICAD_FP, "Connector_USB.pretty", P.FP_USBC + ".kicad_mod")).read()
    usbc = re.sub(r'\n\t\(model ".*?\n\t\)', "", usbc, flags=re.S)
    if P.FP_USBC in models:
        m, off, rot = models[P.FP_USBC]
        mdl = (f'\t(model "{m}"\n\t\t(offset (xyz {f(off[0])} {f(off[1])} {f(off[2])}))\n'
               f'\t\t(scale (xyz 1 1 1))\n\t\t(rotate (xyz {f(rot[0])} {f(rot[1])} {f(rot[2])}))\n\t)\n')
        usbc = usbc.replace("\t(embedded_fonts no)\n)", mdl + "\t(embedded_fonts no)\n)")
    with open(os.path.join(pretty, P.FP_USBC + ".kicad_mod"), "w") as fh:
        fh.write(usbc)
    # FPGA footprint is written by gen_gw5at15.py: point its model at the copied STEP
    bga = os.path.join(pretty, P.FP_BGA + ".kicad_mod")
    if os.path.isfile(bga) and P.FP_BGA in models:
        t = open(bga).read()
        t = re.sub(r'\(model "[^"]*"', f'(model "{models[P.FP_BGA][0]}"', t)
        o = models[P.FP_BGA][1]
        t = re.sub(r'(\(model "[^"]*"\s*\(offset\s*\(xyz) [^)]*\)', rf'\1 {f(o[0])} {f(o[1])} {f(o[2])})', t)
        open(bga, "w").write(t)
    for gen, ref, val in ((fp_oscillator, (0, -2.6), (0, 2.6)), (fp_dqa, (0, -2.1), (0, 2.1)),
                          (fp_sfp_connector, (-6.2, -7.3), (-6.2, 7.3)), (fp_cage, (-24, -10.5), (-24, 10.5)),
                          (fp_sx3m, (0, -2.1), (0, 2.1)), (fp_ddc6, (0, -2.4), (0, 2.4)),
                          (fp_dbv6, (0, -2.4), (0, 2.4)), (fp_smf, (0, -1.8), (0, 1.8)),
                          (fp_led0603, (0, -1.3), (0, 1.3))):
        fp = gen(a)
        fp.write(os.path.join(pretty, fp.name + ".kicad_mod"), ref, val, models.get(fp.name))
    print(f"wrote {sym_path} ({len(P.PARTS)} symbols) and {pretty}")


if __name__ == "__main__":
    main()
