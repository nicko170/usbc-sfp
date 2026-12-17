"""Helpers shared by the sheet modules (MIT).

A Builder hands out reference designators per sheet (each sheet owns a block of
numbers, e.g. power = 100..199) so refs are stable when other sheets change.
Library parts are looked up by name in lib/parts.py, so LCSC/MPN/footprint come
from the datasheet-verified table only.
"""
import csv
import sys
from functools import lru_cache
from pathlib import Path

HW = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(HW / "sch"), str(HW / "lib")]

import parts as LIBPARTS  # noqa: E402
import passives  # noqa: E402
from netlist_model import NC, Part, Sheet  # noqa: E402

FPGA_LIB_ID = "gw5at:GW5AT-LV15MG132C1_I0"
FPGA_REF = "U1"
FP_TP = "TestPoint:TestPoint_Pad_D1.0mm"
FP_TC2050 = "Connector:Tag-Connect_TC2050-IDC-NL_2x05_P1.27mm_Vertical"


def lib_part(name):
    for p in LIBPARTS.PARTS:
        if p["name"] == name:
            return p
    raise KeyError(f"{name} is not in hardware/rev2/lib/parts.py")


class Builder:
    def __init__(self, name, base):
        self.sheet = Sheet(name, [])
        self.n = {}
        self.base = base

    def ref(self, prefix):
        self.n[prefix] = self.n.get(prefix, 0) + 1
        return f"{prefix}{self.base + self.n[prefix]}"

    def reserve(self, **counts):
        """skip reference numbers (a removed option keeps its numbers free, so no other part is renamed)"""
        for prefix, k in counts.items():
            self.n[prefix] = self.n.get(prefix, 0) + k

    def add(self, part):
        self.sheet.parts.append(part)
        return part

    # ---- library parts ----------------------------------------------------
    def ic(self, name, pins, prefix="U", note="", dnp=False, ref=None):
        lp = lib_part(name)
        return self.add(Part(ref or self.ref(prefix), f"{LIBPARTS.LIB}:{name}", lp["mpn"],
                             {"Footprint": lp["footprint"], "LCSC": lp["lcsc"], "MPN": lp["mpn"]},
                             dict(pins), dnp=dnp, note=note))

    # ---- passives ---------------------------------------------------------
    def R(self, value, a, b, size="0402", note="", dnp=False):
        return self.add(Part(self.ref("R"), "Device:R", value, passives.fields("R", value, size),
                             {"1": a, "2": b}, dnp=dnp, note=note))

    def C(self, value, a, b="GND", size=None, note="", dnp=False):
        size = size or ("0603" if value.endswith("u") and value not in ("1u",) else "0402")
        return self.add(Part(self.ref("C"), "Device:C", value, passives.fields("C", value, size),
                             {"1": a, "2": b}, dnp=dnp, note=note))

    def FB(self, a, b, value="600R@100MHz", size="0603", note=""):
        return self.add(Part(self.ref("FB"), "Device:FerriteBead", value, passives.fields("FB", value, size),
                             {"1": a, "2": b}, note=note))

    def L(self, name, a, b, note=""):
        return self.ic(name, {"1": a, "2": b}, prefix="L", note=note)

    def TP(self, net, note=""):
        return self.add(Part(self.ref("TP"), "Connector:TestPoint", net,
                             {"Footprint": FP_TP, "LCSC": ""}, {"1": net}, note=note))

    def note(self, text):
        self.sheet.notes.append(text)

    def flag(self, *nets):
        self.sheet.power_flags.extend(n for n in nets if n not in self.sheet.power_flags)


# ---- FPGA ball map (from the generated, datasheet-checked pinout CSV) --------
@lru_cache(None)
def fpga_rows():
    return list(csv.DictReader(open(HW / "lib" / "gw5at15_mg132_pinout.csv")))


def balls_named(name):
    return [r["ball"] for r in fpga_rows() if r["name"] == name]


@lru_cache(None)
def fpga_unit_index():
    """symbol_unit name (CSV) -> KiCad unit number, from the symbol's pins."""
    import emitter
    pins = emitter.symbol_pins(FPGA_LIB_ID)
    by_ball = {p[0]: p[6] for p in pins}
    out = {}
    for r in fpga_rows():
        out.setdefault(r["symbol_unit"], by_ball[r["ball"]])
    return out


def fpga_part(unit_name, pins):
    """The FPGA (U1), placing only `unit_name`; `pins` must cover every ball of that unit."""
    u = fpga_unit_index()[unit_name]
    return Part(FPGA_REF, FPGA_LIB_ID, "GW5AT-LV15MG132C1/I0",
                {"Footprint": "usbc_sfp:Gowin_MBGA-132_8.0x8.0mm_Layout14x14_P0.5mm_Ball0.3mm_Pad0.25mm_NSMD",
                 "LCSC": "C54067362", "MPN": "GW5AT-LV15MG132C1/I0"}, dict(pins), units=[u])
