#!/usr/bin/env python3
"""Build every rev2 schematic sheet from the sheet modules (MIT).

  python3 sch/build_sch.py   -> opensfp_rev2.kicad_sch + <sheet>.kicad_sch
"""
import importlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HW = HERE.parent
sys.path[:0] = [str(HERE), str(HERE / "sheets"), str(HW / "scripts")]

import emitter  # noqa: E402

SHEETS = ["power", "fpga_core", "fpga_serdes_clk", "usbc", "sfp", "mgmt", "bringup"]


def load_sheets(names=SHEETS):
    out = []
    for n in names:
        try:
            mod = importlib.import_module(n)
        except ModuleNotFoundError as e:
            if e.name == n:
                continue          # sheet not written yet
            raise
        out.append(mod.sheet())
    return out


def main():
    sheets = load_sheets()
    emitter.write_root(sheets, HW / "opensfp_rev2.kicad_sch")
    # drop stale sheet files of sheets that no longer exist
    names = {s.name for s in sheets}
    for f in HW.glob("*.kicad_sch"):
        if f.stem not in names and f.stem != "opensfp_rev2":
            f.unlink()
    return sheets


if __name__ == "__main__":
    main()
