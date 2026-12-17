#!/usr/bin/env python3
"""JLC BOM (and, from Task 18, CPL) generated from the KiCad project (MIT).

BOM columns: Comment,Designator,Footprint,LCSC Part # (JLC "BOM file" upload template: JLC matches parts on the
column header "LCSC Part #"; a bare "LCSC" column is not recognised). DNP parts, test points,
the Tag-Connect footprint and mechanical parts (no LCSC) are excluded.
"""
import csv
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

HW = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HW / "scripts"))
from kinetlist import read_components  # noqa: E402

FAB = HW / "fab"                      # ledger ruling: fab outputs in hardware/rev2/fab/
PCB = HW / "opensfp_rev2.kicad_pcb"
ROT_CSV = HW / "scripts" / "jlc_rotations.csv"
BOM_LCSC = "LCSC Part #"              # JLC BOM template header for the LCSC part number
BOARD_H = 42.0
# leadless / hidden-joint packages JLC X-rays (assembly price page: "BGA, QFN, and other leadless packages")
XRAY_FOOTPRINT_KEYS = ("MBGA", "QFN", "USON", "Oscillator_SMD", "Crystal_SMD")


def _netlist():
    out = HW / "generated" / "opensfp_rev2.net"
    subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out),
                    str(HW / "opensfp_rev2.kicad_sch")], check=True, capture_output=True)
    return out


@lru_cache(None)
def components():
    return read_components(_netlist())


def placed(comps=None):
    comps = comps or components()
    return {r: c for r, c in comps.items() if not c["dnp"] and not r.startswith("#")
            and c["fields"].get("LCSC")}


def bom_rows(comps=None):
    groups = {}
    for ref, c in placed(comps).items():
        key = (c["fields"]["LCSC"], c["footprint"])
        g = groups.setdefault(key, {"Comment": c["value"], "Designator": [], "Footprint": c["footprint"].split(":")[-1],
                                    BOM_LCSC: c["fields"]["LCSC"]})
        g["Designator"].append(ref)
    out = []
    for g in sorted(groups.values(), key=lambda g: g["Designator"][0]):
        g["Designator"] = ",".join(sorted(g["Designator"], key=lambda r: (r.rstrip("0123456789"),
                                                                           int(r[len(r.rstrip("0123456789")):] or 0))))
        out.append(g)
    return out


def write_bom(path=FAB / "bom_jlc.csv"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["Comment", "Designator", "Footprint", BOM_LCSC])
        w.writeheader()
        w.writerows(bom_rows())
    return path


def _pads(fpid, tht=False):
    import pcbnew
    lib, name = fpid.split(":")
    base = HW / "lib" / f"{lib}.pretty" if lib == "usbc_sfp" else Path(f"/usr/share/kicad/footprints/{lib}.pretty")
    fp = pcbnew.FootprintLoad(str(base), name)
    if tht:
        return sum(1 for p in fp.Pads() if p.GetNumber() and p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH)
    return sum(1 for p in fp.Pads() if p.GetNumber())


def board_stats():
    joints, tht, xray = 0, 0, []
    for ref, c in placed().items():
        joints += _pads(c["footprint"])
        tht += _pads(c["footprint"], tht=True)
        if any(k in c["footprint"] for k in XRAY_FOOTPRINT_KEYS):
            xray.append(ref)
    return dict(joints=joints, tht_joints=tht, xray_parts=len(xray), xray_refs=sorted(xray))


def rotations(path=ROT_CSV):
    with open(path, newline="") as fh:
        return {(r["footprint"], r["lcsc"]): r for r in csv.DictReader(fh)}


def cpl_rows(pcb=PCB):
    """JLC CPL: Designator, Mid X, Mid Y, Layer, Rotation. Mid = JLC (EasyEDA) footprint origin, in mm from
    the board's bottom-left corner (KiCad aux origin), y up; Rotation = KiCad orientation + the per-footprint
    correction derived from JLC's own footprint (scripts/jlc_rotations.py)."""
    import math
    import pcbnew
    sys.path.insert(0, str(HW / "pcb"))
    from pcbgeom import to_board
    rot = rotations()
    board = pcbnew.LoadBoard(str(pcb))
    out = []
    for ref, c in sorted(placed().items()):
        fp = board.FindFootprintByReference(ref)
        key = (c["footprint"].split(":")[-1], c["fields"]["LCSC"])
        r = rot[key]
        a = fp.GetOrientationDegrees()
        dx, dy = float(r["dx_mm"]), float(r["dy_mm"])
        t = math.radians(a)
        if fp.IsFlipped():
            dx = -dx
        ox, oy = dx * math.cos(t) + dy * math.sin(t), -dx * math.sin(t) + dy * math.cos(t)
        x, y = to_board(fp.GetPosition())
        side = "Bottom" if fp.IsFlipped() else "Top"
        out.append(dict(Designator=ref, **{"Mid X": f"{x + ox:.3f}mm", "Mid Y": f"{BOARD_H - (y + oy):.3f}mm"},
                        Layer=side, Rotation=f"{(a + float(r['rotation'])) % 360:g}"))
    return out


def write_cpl(path=FAB / "cpl_jlc.csv", pcb=PCB):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        w.writeheader()
        w.writerows(cpl_rows(pcb))
    return path


if __name__ == "__main__":
    print(write_bom())
    if "--cpl" in sys.argv:
        print(write_cpl())
