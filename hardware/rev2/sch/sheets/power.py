"""Sheet `power`: power tree, sequencing enables, FPGA power balls + decoupling (MIT).

Topology and every value: docs/power.md and scripts/power_budget.py.
"""
from common import NC, Builder, balls_named, fpga_part, fpga_rows

# FPGA power-pin name -> load-side net. Read against UG1224E 'Power' table and UG984 Table 2-3.
FPGA_POWER_NET = {
    "VSS": "GND", "VCC": "0V9_CORE", "VDDAQ0": "0V9_AQ", "VDDTQ0": "0V9_TQ", "VDDHAQ0": "1V8_SDS",
    "VCCX": "3V3_VCCX", "VCCIO1": "3V3_VCCIO", "VCCIO2": "3V3_VCCIO", "VCCIO3": "3V3_VCCIO",
    "VCCIO4": "3V3_VCCIO",
    "VCCLDO": "1V8", "VDD12M": "1V2_VDD12M", "VDDAM": "0V9_VDDAM", "VDDXM": "1V8_VDDXM", "VEFUSE": "VEFUSE",
}

# Rails with a fitted 0R 0603 isolation link: regulator side "<rail>_REG", load side "<rail>"
ISOLATED = ["3V3_AON", "3V3", "1V8", "0V9_CORE", "1V8_SDS", "0V9_AQ", "0V9_TQ", "1V2"]

# >1 A rails get 0805 links (review 2026-12-16): 0805W8F0000T5E is rated 2 A
LINK_0805 = {"3V3", "0V9_CORE"}
# rails whose feedback is taken after the 0R link; a 1k bridge keeps the loop closed if the link is lifted
SENSED = ["0V9_CORE", "0V9_AQ", "0V9_TQ"]

# Decoupling at the BGA, per ball group: (net, n x 100 nF, bulk list). Counts recorded in docs/power.md.
BGA_DECOUPLING = [
    ("0V9_CORE", "VCC", ["10u", "10u"]),
    ("0V9_AQ", "VDDAQ0", ["10u"]),
    ("0V9_TQ", "VDDTQ0", ["10u"]),
    ("1V8_SDS", "VDDHAQ0", ["10u"]),
    ("3V3_VCCX", "VCCX", ["10u"]),
    ("3V3_VCCIO", "VCCIO", ["10u"]),
    ("1V8", "VCCLDO", ["1u"]),
    ("1V2_VDD12M", "VDD12M", ["1u"]),
    ("0V9_VDDAM", "VDDAM", ["1u"]),
    ("1V8_VDDXM", "VDDXM", ["1u"]),
    ("VEFUSE", "VEFUSE", []),
]


def sheet():
    b = Builder("power", 100)
    b.note("Power tree: docs/power.md. Sequencing (C3, UG984 sec 2.3 VCCX before VCC): RP2040 drives "
           "PWR_EN_AUX (3V3 + 1V8 bucks; 1V8_SDS follows 3V3), then PWR_EN_CORE (0V9 buck, 0V9_AQ/0V9_TQ/1V2 "
           "LDOs), then reads wired-AND PWR_PG (TLV62569P PG pins, open drain, 10k to 3V3_AON).")
    b.note("TPS7A20 (VIN min 1.6 V) and TLV758P (VIN min 1.5 V) cannot run from 1.2 V: 0V9_AQ, 0V9_TQ and 1V2 "
           "LDOs are fed from the 1V8 buck (datasheet pass, see docs/power.md).")
    b.note("VBUS inrush (USB 2.0 sec 7.2.4.1, <= 10 uF on VBUS): bucks sit behind TPS22918 #1 (ON tied to VBUS, "
           "CT 1 nF soft start) on VBUS_SW.")

    # ---- VBUS inrush limiter -> VBUS_SW -------------------------------------------------------------
    b.ic("TPS22918DBVR", {"1": "VBUS", "2": "GND", "3": "VBUS", "4": "CT_VBUS", "5": NC, "6": "VBUS_SW"},
         note="VBUS soft-start: tR 2.54 ms at 5 V with CT 1 nF (TPS22918 6.6)")
    b.C("1u", "VBUS", note="TPS22918 CIN 1 uF (Recommended Operating Conditions)")
    b.C("1n", "CT_VBUS")
    for _ in range(2):
        b.C("10u", "VBUS_SW", note="VBUS_SW bulk (hold-up for SFP hot plug, power_budget.VBUS_SW_CAPS_UF)")

    # ---- always-on 3V3 for the RP2040 ---------------------------------------------------------------
    b.ic("B5819W", {"1": "VBUS_AON", "2": "VBUS"}, prefix="D", note="isolates the AON hold-up cap from VBUS dips")
    b.C("4.7u", "VBUS_AON", note="XC6206 CIN + hold-up")
    b.ic("XC6206P332MR-G", {"3": "VBUS_AON", "1": "GND", "2": "3V3_AON_REG"})
    b.C("1u", "3V3_AON_REG", note="XC6206 CL 1 uF")

    # ---- bucks (TLV62569P, VFB 0.6 V, L 2.2 uH, CIN >= 4.7 uF, COUT 10-47 uF) --------------------------
    def buck(rail, en, r1, r2, sense=None):
        sw, fb = f"SW_{rail}", f"FB_{rail}"
        b.ic("TLV62569PDDCR", {"1": en, "2": "GND", "3": sw, "4": "VBUS_SW", "5": "PWR_PG", "6": fb},
             note=f"{rail}: VOUT = 0.6 * (1 + {r1}/{r2})")
        b.C("10u", "VBUS_SW", note="CIN (TLV62569 8.2.2.x: 4.7 uF min)")
        b.L("FNR4030S2R2MT", sw, f"{rail}_REG", note="2.2 uH per TLV62569 Table 'L-C combinations'")
        b.C("22u", f"{rail}_REG", note="COUT (TLV62569: 10-47 uF)")
        b.C("100n", f"{rail}_REG")
        b.R(r1, sense or f"{rail}_REG", fb,
            note="R1 (top)" + (" sensed after the 0R link (review 2026-12-16)" if sense else ""))
        b.R(r2, fb, "GND", note="R2 (bottom, <= 200k per TLV62569 8.2.2.2)")

    buck("3V3", "PWR_EN_AUX", "45.3k", "10k")   # 0.6 * (1 + 45.3/10) = 3.318 V (review: 3.30 V nominal)
    buck("1V8", "PWR_EN_AUX", "20k", "10k")
    buck("0V9_CORE", "PWR_EN_CORE", "12k", "20k", sense="0V9_CORE")   # 0.96 V (UG1224 0.87-1.03, DK 0.95)
    b.R("10k", "PWR_PG", "3V3_AON", note="PWR_PG wired-AND pull-up (C3); TLV62569 PG sinks 1 mA max")
    b.R("100k", "PWR_EN_AUX", "GND", note="keep regulators off while the RP2040 boots")
    b.R("100k", "PWR_EN_CORE", "GND", note="keep regulators off while the RP2040 boots")

    # ---- LDOs ---------------------------------------------------------------------------------------
    b.ic("TPS7A2018PDBVR", {"1": "3V3", "2": "GND", "3": "3V3", "4": NC, "5": "1V8_SDS_REG"},
         note="VDDHAQ0 low-noise (UG984 Table 2-3); EN follows its input")
    b.C("1u", "3V3", note="TPS7A20 CIN")
    b.C("1u", "1V8_SDS_REG", note="TPS7A20 COUT >= 0.47 uF")
    b.ic("TLV75801PDBVR", {"1": "1V8", "2": "GND", "3": "PWR_EN_CORE", "4": "FB_0V9_AQ", "5": "0V9_AQ_REG"},
         note="VDDAQ0: VOUT = 0.55 * (1 + 33k/47k) = 0.936 V, sensed after the 0R link")
    b.R("33k", "0V9_AQ", "FB_0V9_AQ")
    b.R("47k", "FB_0V9_AQ", "GND")
    b.C("1u", "1V8", note="TLV758P CIN")
    b.C("1u", "0V9_AQ_REG", note="TLV758P COUT >= 0.47 uF")
    b.ic("TLV75801PDBVR", {"1": "1V8", "2": "GND", "3": "PWR_EN_CORE", "4": "FB_0V9_TQ", "5": "0V9_TQ_REG"},
         note="VDDTQ0 kept separate (UG984 Table 2-3); VOUT = 0.55 * (1 + 33k/47k) = 0.936 V (review 2026-12-16)")
    b.C("1u", "1V8", note="TLV758P CIN")
    b.C("1u", "0V9_TQ_REG")
    b.ic("TLV75801PDBVR", {"1": "1V8", "2": "GND", "3": "PWR_EN_CORE", "4": "FB_1V2", "5": "1V2_REG"},
         note="VDD12M: VOUT = 0.55 * (1 + 12k/10k) = 1.21 V")
    b.R("12k", "1V2_REG", "FB_1V2")
    b.R("10k", "FB_1V2", "GND")
    b.C("1u", "1V8")
    b.C("1u", "1V2_REG")

    # ---- per-rail 0R isolation links (spec sec 9 design for bring-up) -------------------------------
    for rail in ISOLATED:
        size = "0805" if rail in LINK_0805 else "0603"
        b.R("0", f"{rail}_REG", rail, size=size, note=f"{rail} isolation link (fitted, {size})")

    # ---- MIPI rails via ferrite (UG984 Fig 2-1 / Table 2-3; powered: no doc allows grounding them) -----
    b.FB("1V2", "1V2_VDD12M")
    b.FB("0V9_CORE", "0V9_VDDAM")
    b.FB("1V8", "1V8_VDDXM")

    # ---- VEFUSE: DNP 0R from 1V8 + 10k to GND (UG1224 Power note 2/3) --------------------------------
    b.R("0", "1V8", "VEFUSE", dnp=True, note="VEFUSE: fit only to program eFuse (UG1224 note 3: 1.8 V)")
    b.R("10k", "VEFUSE", "GND", note="UG1224 note 2: may be GND or floating when not programming")

    # ---- FPGA power unit and BGA decoupling ---------------------------------------------------------
    pins = {}
    for r in fpga_rows():
        if r["symbol_unit"] == "POWER":
            pins[r["ball"]] = FPGA_POWER_NET[r["name"]]
    b.add(fpga_part("POWER", pins))
    for net, group, bulk in BGA_DECOUPLING:
        names = [n for n in FPGA_POWER_NET if n == group or (group == "VCCIO" and n.startswith("VCCIO"))]
        nballs = sum(len(balls_named(n)) for n in names)
        for _ in range(nballs):
            b.C("100n", net, note=f"{group} per-ball 100 nF")
        for v in bulk:
            b.C(v, net, note=f"{group} bulk")

    # ---- review 2026-12-16 additions (appended so earlier refs stay stable) ------------------------
    b.R("33k", "0V9_TQ", "FB_0V9_TQ", note="0V9_TQ R1, sensed after the 0R link")
    b.R("47k", "FB_0V9_TQ", "GND", note="0V9_TQ R2")
    b.C("22u", "0V9_CORE_REG", note="second COUT: TLV62569 SLVSDG1C Table 4, VOUT < 1.2 V -> 2 x 22 uF")
    for rail in SENSED:
        b.R("1k", f"{rail}_REG", rail,
            note="feedback fallback: if the 0R link is lifted the loop closes through 1k (VOUT +3 %)")
    b.FB("3V3", "3V3_VCCX", note="UG984 2.4 Fig 2-1: VCCX isolated by its own bead + caps")
    b.FB("3V3", "3V3_VCCIO", note="UG984 2.4 Fig 2-2: VCCIO1-4 combined, bead-isolated from 3V3")

    b.flag("GND", "VBUS", "VBUS_SW", "VBUS_AON", "3V3_AON_REG", "3V3_REG", "1V8_REG", "0V9_CORE_REG",
           "1V8_SDS_REG", "0V9_AQ_REG", "0V9_TQ_REG", "1V2_REG", "1V2_VDD12M", "0V9_VDDAM", "1V8_VDDXM",
           "VEFUSE", "3V3_VCCX", "3V3_VCCIO", *ISOLATED)
    return b.sheet
