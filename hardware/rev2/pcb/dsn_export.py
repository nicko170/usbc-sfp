#!/usr/bin/env python3
"""Export the pre-routed board to Specctra DSN for Freerouting (MIT), with temporary keep-outs that exist
only in the DSN (never in the board): no F.Cu tracks under the SFP cage (ledger ruling: chassis GND
only; J501's own pads are reached by via-in-pad) and no new tracks or vias inside the BGA ball field
(every ball is already escaped by pcb/fanout.py).   dsn_export.py IN.kicad_pcb OUT.dsn

The DSN's net classes are rewritten from ROUTE_CLASSES (Freerouting knows nothing of the .kicad_dru):
  * clearance 0.15 mm everywhere: JLC via hole-to-track 0.2 mm (DRU) minus the 0.05 mm annular ring of a
    0.25/0.15 via; Freerouting has a single wire/via clearance per class pair.
  * high-current classes on the 1 oz outer layers only (inner layers are 0.5 oz).
  * the L2 pour voids under the HS AC caps (rule areas that only forbid pours) are not exported: KiCad
    would write them as full keep-outs and block vias there.
"""
import fnmatch
import re
import sys
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb")]
from pcbgeom import pt  # noqa: E402

CLR = 0.15
VIA_S, VIA_L = "Via[0-5]_250:150_um", "Via[0-5]_450:250_um"
OUTER = ("F.Cu", "B.Cu")
_HS = ["USB_SS_*", "SFP_TD_*", "SFP_RD_*", "SFP_TDC_*", "SFP_RDC_*", "TEST_LANE3_*", "REFCLK?_P", "REFCLK?_N",
       "REFCLK?_OSC_P", "REFCLK?_OSC_N"]
# name, patterns (matched against the net name without its /sheet/ prefix), width, clearance, via, layers
ROUTE_CLASSES = [
    ("hs", _HS, 0.125, 0.2, VIA_S, None),
    ("usb2", ["USB_DP", "USB_DM", "USB_C_DP", "USB_C_DM"], 0.14, CLR, VIA_S, None),
    ("pwr_hi", ["VBUS*", "3V3", "3V3_REG", "3V3_SFP*"], 0.35, CLR, VIA_L, OUTER),
    ("pwr_core", ["0V9_CORE*"], 0.6, CLR, VIA_L, OUTER),
    ("pwr", ["3V3_?*", "1V8*", "1V2*", "0V9_*", "VSYS*", "RP_1V1", "CLK25_VDD", "REFCLK?_VDD", "GND"], 0.25, CLR,
     VIA_S, None),
    ("sig", ["*"], 0.1, CLR, VIA_S, None),
]


def route_class(net):
    base = net.rsplit("/", 1)[-1]
    for c in ROUTE_CLASSES:
        if any(fnmatch.fnmatchcase(base, p) for p in c[1]):
            return c
    raise AssertionError(net)


def keepout(board, rect, layers, vias=False):
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(True)
    z.SetDoNotAllowVias(vias)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    z.SetDoNotAllowCopperPour(False)
    ls = pcbnew.LSET()
    for lid in layers:
        ls.AddLayer(lid)
    z.SetLayerSet(ls)
    ol = z.Outline()
    ol.NewOutline()
    x0, y0, x1, y1 = rect
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        ol.Append(pt(x, y))
    board.Add(z)


def _q(name):
    return f'"{name}"' if re.search(r'[\s()"]', name) or name == "" else name


def _tokens(s):
    return re.findall(r'"[^"]*"|[^\s()]+', s)


def rewrite_classes(text):
    """replace the exported (class ...) blocks with ROUTE_CLASSES"""
    i = text.index("(class ")
    j = text.index("(wiring") if "(wiring" in text else len(text)
    j = text.rindex(")", 0, j)                          # the ")" closing (network ...)
    nets = []
    for m in re.finditer(r"\(class\s+(\S+)((?:\s+(?:\"[^\"]*\"|[^\s()]+))*)", text[i:j]):
        nets += [t.strip('"') for t in _tokens(m.group(2))]
    groups = {c[0]: [] for c in ROUTE_CLASSES}
    for n in nets:
        groups[route_class(n)[0]].append(n)
    out = []
    for name, _, w, clr, v, layers in ROUTE_CLASSES:
        if not groups[name]:
            continue
        lay = f"\n        (use_layer {' '.join(layers)})" if layers else ""
        out.append(f"    (class {name} {' '.join(_q(n) for n in groups[name])}\n      (circuit\n"
                   f'        (use_via "{v}"){lay}\n      )\n      (rule\n        (width {w * 1000:g})\n'
                   f"        (clearance {clr * 1000:g})\n      )\n    )\n")
    return text[:i] + "".join(out).lstrip() + "  " + text[j:].lstrip(" ")


def main(src, dst):
    board = pcbnew.LoadBoard(src)
    keepout(board, (0.0, 0.0, 43.1, 17.15), [pcbnew.F_Cu])
    cu = [pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.In3_Cu, pcbnew.In4_Cu, pcbnew.B_Cu]
    keepout(board, (47.55, 5.75, 54.45, 12.65), cu, vias=True)
    voids = [z for z in board.Zones() if z.GetIsRuleArea() and z.GetZoneName().startswith("ACVOID_")]
    for z in voids:
        board.Remove(z)
    if not pcbnew.ExportSpecctraDSN(board, dst):
        raise SystemExit("DSN export failed")
    text = Path(dst).read_text()
    text = re.sub(r"\(rule\s+\(width \d+\)\s+\(clearance \d+\)", f"(rule\n      (width 100)\n      (clearance {CLR * 1000:g})",
                  text, count=1)
    Path(dst).write_text(rewrite_classes(text))
    print(dst)


if __name__ == "__main__":
    main(*sys.argv[1:3])
