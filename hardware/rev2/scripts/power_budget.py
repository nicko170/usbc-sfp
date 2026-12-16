#!/usr/bin/env python3
"""Rev2 power budget (MIT). Every number cites its source; "estimate" marks the
ones no datasheet gives (FPGA dynamic current until a Gowin power-analyser run
on the final P&R exists). docs/power.md is the human-readable version.

Rail(regulator, vout, imax_a, loads=[(name, ma_typ, ma_max, source)], feeds=parent rail)
"""
from dataclasses import dataclass, field

DS981 = "Gowin DS981-1.1.3E Table 3-24 (GW5AT-15 static)"
EST = "estimate (spec sec 5: FPGA 0.6-1.0 W; SerDes +0.4 W per plan; refine with Gowin Power Analyzer)"


@dataclass
class Rail:
    regulator: str
    vout: float
    imax_a: float
    loads: list = field(default_factory=list)
    vin_rail: str = "VBUS"
    kind: str = "buck"            # buck | ldo | switch
    eff: float = 1.0              # buck efficiency used for the VBUS budget
    eff_src: str = ""

    def ma(self, case):
        i = 1 if case == "typ" else 2
        return sum(l[i] for l in self.loads)


TLV62569_EFF = "TLV62569 SLVSDG1C Fig. 'Efficiency vs Output Current' (VIN 5 V): ~85-90 % at 3.3/1.8 V, " \
               "~80 % at 1.0 V, 0.1-1 A"

RAILS = {
    "3V3_AON": Rail("XC6206P332MR-G (C5446)", 3.3, 0.200, [
        ("RP2040 IOVDD+DVDD (internal 1.1 V reg)", 25, 50, "RP2040 datasheet sec 5.4 (typ ~20-25 mA active); max estimate"),
        ("W25Q128JVSIQ boot flash", 8, 25, "W25Q128JV rev J sec 9.4 ICC3 15-20 mA, ICC4-7 25 mA max"),
        ("pull-ups, PG, LEDs (2x 2 mA)", 3, 5, "this design: LED resistors sized for <= 2 mA"),
    ], vin_rail="VBUS", kind="ldo"),
    "3V3": Rail("TLV62569PDDCR #1 (C398365)", 3.318, 2.0, [
        ("VCCX", 10, 50, "DS981 Table 3-24 4.8 mA @1.8 V static; " + EST),
        ("VCCIO1-4", 20, 40, "DS981 Table 3-24 5 mA static; " + EST),
        ("FPGA config flash W25Q128JV", 8, 25, "W25Q128JV rev J sec 9.4"),
        ("CO53D6-125 LVDS osc (REFCLK0)", 60, 100, "HCI CO53D6 datasheet: supply current 100 mA max"),
        ("SX3M25 25 MHz osc", 5, 10, "SCTF SX3M datasheet p.1 Icc <= 10 mA (< 40 MHz)"),
        ("1V8_SDS LDO input (VDDHAQ0)", 60, 70, "= 1V8_SDS rail load (LDO: Iin ~ Iout)"),
        ("SFP+ module VccT+VccR", 303, 478, "SFF-8431 Table 8: 1.0 W (typ SR) / 1.5 W (Level II) at 3.3/3.14 V"),
        ("FPGA LEDs (2x)", 2, 4, "this design: <= 2 mA each"),
    ], eff=0.85, eff_src=TLV62569_EFF),
    "1V8": Rail("TLV62569PDDCR #2 (C398365)", 1.8, 2.0, [
        ("VCCLDO", 30, 50, EST),
        ("VDDXM (MIPI aux, unused)", 2, 5, EST),
        ("0V9_AQ LDO input (VDDAQ0)", 180, 200, "= 0V9_AQ load"),
        ("0V9_TQ LDO input (VDDTQ0)", 80, 100, "= 0V9_TQ load"),
        ("1V2 LDO input (VDD12M)", 5, 10, "= 1V2 load"),
    ], eff=0.85, eff_src=TLV62569_EFF),
    "0V9_CORE": Rail("TLV62569PDDCR #3 (C398365)", 0.96, 2.0, [
        ("VCC core", 300, 600, DS981 + " 40 mA static; dynamic " + EST),
        ("VDDAM (MIPI analog, unused)", 2, 10, EST),
    ], eff=0.80, eff_src=TLV62569_EFF),
    "1V8_SDS": Rail("TPS7A2018PDBVR (C963430)", 1.8, 0.300, [
        ("VDDHAQ0", 60, 70, "SerDes 0.4 W split, " + EST),
    ], vin_rail="3V3", kind="ldo"),
    "0V9_AQ": Rail("TLV75801PDBVR #1 (C2877852)", 0.9362, 0.500, [
        ("VDDAQ0", 180, 200, "SerDes 0.4 W split, " + EST),
    ], vin_rail="1V8", kind="ldo"),
    "0V9_TQ": Rail("TLV75801PDBVR #3 (C2877852)", 0.9362, 0.500, [
        ("VDDTQ0", 80, 100, "SerDes 0.4 W split, " + EST),
    ], vin_rail="1V8", kind="ldo"),
    "1V2": Rail("TLV75801PDBVR #2 (C2877852)", 1.21, 0.500, [
        ("VDD12M (MIPI LP, unused)", 5, 10, EST),
    ], vin_rail="1V8", kind="ldo"),
    "3V3_SFP": Rail("TPS22918DBVR #2 (C131941)", 3.3, 2.0, [
        ("SFP+ VccT+VccR", 303, 478, "SFF-8431 Table 8"),
    ], vin_rail="3V3", kind="switch"),
}

# Rails whose input is VBUS (or VBUS_SW, the soft-started VBUS behind TPS22918 #1).
VBUS_RAILS = ("3V3", "1V8", "0V9_CORE")

# Feedback references (datasheet, section) and dividers: (vfb, R1 top, R2 bottom)
FEEDBACK = {
    "3V3": (0.6, 45.3e3, 10e3, "TLV62569 SLVSDG1C Electrical Characteristics VFB 0.588/0.6/0.612 V"),
    "1V8": (0.6, 20e3, 10e3, "TLV62569 VFB 0.6 V"),
    "0V9_CORE": (0.6, 12e3, 20e3, "TLV62569 VFB 0.6 V; 0.96 V (review 2026-12-16: dev kit runs 0.95 V)"),
    "0V9_AQ": (0.55, 33e3, 47e3, "TLV758P SBVS3xx Electrical Characteristics VFB 0.55 V"),
    "0V9_TQ": (0.55, 33e3, 47e3, "TLV758P VFB 0.55 V (U108 swapped from TPS7A2009, review 2026-12-16)"),
    "1V2": (0.55, 12e3, 10e3, "TLV758P VFB 0.55 V"),
}

# Allowed ranges at the FPGA ball (Gowin UG1224E 1.2.1E 'Power' sheet)
UG1224_RANGE = {
    "0V9_CORE": (0.87, 1.03, "VCC LV"), "0V9_AQ": (0.87, 1.03, "VDDAQ*"), "0V9_TQ": (0.87, 1.03, "VDDTQ*"),
    "1V8_SDS": (1.71, 1.89, "VDDHAQ*"), "1V8": (1.14, 2.75, "VCCLDO"), "1V2": (1.14, 1.32, "VDD12M"),
    "3V3": (3.0, 3.465, "VCCX >= 3 V for internal diff termination (note 1), VCCIO max 3.465"),
}

# Soft-start / start-up times (us): datasheet, and the min value usable for the ramp check
STARTUP_US = {
    "3V3": (900, "TLV62569 tSS 900 us (PDDC)"), "1V8": (900, "TLV62569 tSS 900 us"),
    "0V9_CORE": (900, "TLV62569 tSS 900 us"), "1V8_SDS": (750, "TPS7A20 SBVS338H tSTR 750 us typ"),
    "0V9_TQ": (500, "TLV758P tSTR 500 us typ"), "0V9_AQ": (500, "TLV758P tSTR 500 us typ"),
    "1V2": (500, "TLV758P tSTR 500 us typ"),
}

# SOT-23-5 thermal: TPS7A20 DBV RthJA 187.1 C/W (SBVS338H 5.4); TLV758P DBV 176.9 C/W (5.4); Tj 125 C
RTHJA = {"TPS7A20": 187.1, "TLV758P": 176.9}
TJ_MAX, T_AMB = 125.0, 50.0

# Dropout, max over temperature at the relevant current (datasheet tables)
LDO_DROPOUT_V = {
    "1V8_SDS": (0.205, 0.300, "TPS7A20 VDO 1.5<=VOUT<2.5 V DBV, 300 mA: 205 mV"),
    "0V9_TQ": (0.570, 0.500, "TLV758P VDO 1.0<=VOUT<1.2 V, 500 mA: 570 mV max (lowest row printed)"),
    "0V9_AQ": (0.570, 0.500, "TLV758P VDO 1.0<=VOUT<1.2 V, 500 mA: 570 mV max (lowest row printed)"),
    "1V2": (0.400, 0.500, "TLV758P VDO 1.2<=VOUT<1.5 V, 500 mA: 400 mV max"),
}

# Always-on path: VBUS -> B5819W -> XC6206
AON = dict(
    vbus_min=4.4, cable_drop=0.2,                        # plan Task 4 test case
    diode_vf=0.33, diode_src="JCET B5819W VF curve: ~0.3 V at 50 mA, 25 C (Fig. forward characteristics)",
    vdif_v=0.68, vdif_a=0.100, vdif_src="Torex XC6206 Vdif2 max 680 mV at 100 mA, VOUT(T) 3.3 V",
    pd_w=0.250, pd_src="Torex XC6206 Pd 250 mW SOT-23 (Ta 25 C), derated linearly to 125 C",
)

# Bulk capacitance (uF, nominal) on VBUS before / after the inrush-limiting switch
VBUS_CAPS_UF = {"usbc: connector 1u": 1.0, "usbc: connector 100n": 0.1, "power: TPS22918#1 CIN": 1.0,
                "power: AON hold-up / XC6206 CIN (behind B5819W)": 4.7}
VBUS_SW_CAPS_UF = {"3V3 buck CIN": 10.0, "1V8 buck CIN": 10.0, "0V9 buck CIN": 10.0,
                   "VBUS_SW bulk 1": 10.0, "VBUS_SW bulk 2": 10.0}

# SFP+ switch (TPS22918 #2) soft start and the SFF-8431 host filter on each of VccT/VccR
SFP = dict(
    t_rise_us=1680, t_rise_src="TPS22918 6.6 Switching Characteristics, VIN 3.3 V, CT 1000 pF: tR 1680 us (10-90 %)",
    c_filter_uf=22.0 + 0.1 + 0.1, filter_src="SFF-8431 rev 4.1 Fig. 56: 0.1 uF + 4.7 uH + 22 uF (+0.5 ohm) + 0.1 uF",
    i_inst_ma=400, i_sust_ma=330, limit_src="SFF-8431 rev 4.1 Table 8: instantaneous 400 mA, sustained 330 mA "
                                             "per VccT/VccR at hot plug (sustained limit applies > 50 us)",
)


def vout(rail):
    vfb, r1, r2, _ = FEEDBACK[rail]
    return vfb * (1 + r1 / r2)


def rail_input_ma(name, case):
    """Current drawn by `name` from its own input rail."""
    r = RAILS[name]
    i = r.ma(case)
    if r.kind == "buck":
        return i * r.vout / (r.eff * 4.75)        # referred to VBUS at 4.75 V
    return i


def vbus_ma(case, vbus=4.75):
    """VBUS current. case 'typ': FPGA typical + 1.0 W optic; 'worst': FPGA max + 1.5 W optic."""
    p = 0.0
    for name in VBUS_RAILS:
        r = RAILS[name]
        p += r.ma(case) / 1000 * r.vout / r.eff
    i_aon = RAILS["3V3_AON"].ma(case)
    return p / vbus * 1000 + i_aon


def report():
    lines = []
    for n, r in RAILS.items():
        lines.append(f"{n:10s} {r.regulator:32s} typ {r.ma('typ'):5.0f} mA  max {r.ma('max'):5.0f} mA  "
                     f"rating {r.imax_a * 1000:5.0f} mA")
    lines.append(f"VBUS typ {vbus_ma('typ'):.0f} mA, worst {vbus_ma('worst'):.0f} mA (at 4.75 V)")
    return "\n".join(lines)


if __name__ == "__main__":
    print(report())
