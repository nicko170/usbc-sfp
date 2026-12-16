#!/usr/bin/env python3
"""JLC BOM (and, from Task 18, CPL) generated from the KiCad project (MIT).

BOM columns: Comment,Designator,Footprint,LCSC (JLC "BOM file" template). DNP parts, test points,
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

FAB = HW / "generated" / "fab"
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
        g = groups.setdefault(key, dict(Comment=c["value"], Designator=[], Footprint=c["footprint"].split(":")[-1],
                                        LCSC=c["fields"]["LCSC"]))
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
        w = csv.DictWriter(fh, ["Comment", "Designator", "Footprint", "LCSC"])
        w.writeheader()
        w.writerows(bom_rows())
    return path


def _pads(fpid):
    import pcbnew
    lib, name = fpid.split(":")
    base = HW / "lib" / f"{lib}.pretty" if lib == "usbc_sfp" else Path(f"/usr/share/kicad/footprints/{lib}.pretty")
    fp = pcbnew.FootprintLoad(str(base), name)
    return sum(1 for p in fp.Pads() if p.GetNumber())


def board_stats():
    joints, xray = 0, []
    for ref, c in placed().items():
        joints += _pads(c["footprint"])
        if any(k in c["footprint"] for k in XRAY_FOOTPRINT_KEYS):
            xray.append(ref)
    return dict(joints=joints, xray_parts=len(xray), xray_refs=sorted(xray))


if __name__ == "__main__":
    print(write_bom())
