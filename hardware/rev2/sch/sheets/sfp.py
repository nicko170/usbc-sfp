"""Sheet `sfp`: SFP+ host per SFF-8431 rev 4.1, TE 2007194-1 cage, sideband, VccT/VccR switch + filters (MIT)."""
from common import Builder

# Molex 74441-0010 contact -> net. Contact names: SFF-8431 rev 4.1 Table 3 (lib/parts.py SFP_PINS).
CONTACTS = {
    "1": "GND", "17": "GND", "20": "GND",                # VeeT
    "10": "GND", "11": "GND", "14": "GND",               # VeeR
    "2": "SFP_TX_FAULT", "3": "SFP_TX_DISABLE", "4": "SFP_SDA", "5": "SFP_SCL", "6": "SFP_MOD_ABS",
    "7": "SFP_RS0_C", "8": "SFP_RX_LOS", "9": "SFP_RS1_C",
    "12": "SFP_RDC_N", "13": "SFP_RDC_P", "15": "3V3_SFP_R", "16": "3V3_SFP_T",
    "18": "SFP_TDC_P", "19": "SFP_TDC_N",
}

# host pull-ups (SFF-8431 2.4.1/2.4.4/2.4.6/2.4.x: 4.7k-10k). Table 3 note 4: no contact may exceed
# VccT/R + 0.5 V, so the open-drain outputs and the 2-wire bus are pulled to the *switched* module rail;
# MOD_ABS is a Vee contact in the module (2.4.4), so it can use the always-on rail for insertion detect.
PULLUPS = {"SFP_TX_FAULT": "3V3_SFP", "SFP_RX_LOS": "3V3_SFP", "SFP_SDA": "3V3_SFP", "SFP_SCL": "3V3_SFP",
           "SFP_MOD_ABS": "3V3_AON"}


def sheet():
    b = Builder("sfp", 500)
    b.note("SFF-8431 rev 4.1 Table 3 contact map; Table 3 note 5: TX_DISABLE has a 4.7-10k pull-up to VccT in the "
           "module, so the host only drives it. 2.4.3: RS0/RS1 have > 30k pull-downs in the module and RS1 is "
           "often tied to Vee in classic SFP modules -> 1k series from the RP2040.")
    b.note("Table 3 note 4: no contact above VccT/R + 0.5 V: firmware keeps TX_DISABLE/RS0/RS1 low or Hi-Z "
           "until PWR_EN_SFP is on (Plan 03).")
    b.note("Host supply filter per VccT and VccR: SFF-8431 rev 4.1 Fig 56 (0.1 uF, 4.7 uH, 22 uF + damping so "
           "the loop ESR is ~0.5 ohm, 0.1 uF at the connector). Supply switch TPS22918 (tR 1.68 ms at 3.3 V, "
           "CT 1 nF) keeps hot-plug current inside Table 8 (see docs/power.md).")
    b.ic("SFP+_Host_Molex_74441-0010", CONTACTS, prefix="J")
    b.ic("SFP+_Cage_TE_2007194-1", {"SH": "GND"}, prefix="J",
         note="TE 2007194-1 (C5334085) SFP+ cage, solder tails; shares the connector origin")

    # ---- module supply switch + SFF-8431 filters ------------------------------------------------------
    b.ic("TPS22918DBVR", {"1": "3V3", "2": "GND", "3": "PWR_EN_SFP", "4": "CT_SFP", "5": "3V3_SFP",
                          "6": "3V3_SFP"}, note="QOD tied to VOUT: module rail discharged when disabled")
    b.C("1u", "3V3", note="TPS22918 CIN")
    b.C("1n", "CT_SFP", note="CT 1 nF -> tR 1680 us at 3.3 V")
    b.R("100k", "PWR_EN_SFP", "GND", note="module power off until the RP2040 allows it (C3)")
    for rail, tag in (("3V3_SFP_T", "T"), ("3V3_SFP_R", "R")):
        b.C("100n", "3V3_SFP", note=f"Vcc{tag} filter input 0.1 uF (Fig 56)")
        b.L("FNR4030S4R7MT", "3V3_SFP", rail, note=f"Vcc{tag} filter 4.7 uH (Fig 56)")
        b.C("22u", rail, f"SFP_DAMP_{tag}", note=f"Vcc{tag} 22 uF")
        b.R("0.47", f"SFP_DAMP_{tag}", "GND", size="0603", note="damping: L DCR 78m + 0.47 ~ 0.5 ohm (Fig 56)")
        b.C("100n", rail, note=f"Vcc{tag} 0.1 uF at the connector (Fig 56)")

    # ---- sideband ----------------------------------------------------------------------------------------
    for n, rail in PULLUPS.items():
        b.R("4.7k", n, rail, note=f"SFF-8431 host pull-up 4.7k-10k to {rail}")
    b.R("1k", "SFP_RS0", "SFP_RS0_C", note="series: RS0 may be grounded in the module")
    b.R("1k", "SFP_RS1", "SFP_RS1_C", note="series: RS1 often tied to Vee (SFF-8431 2.4.3)")
    b.R("4.7k", "SFP_TX_DISABLE", "3V3_SFP", note="laser off by default (review 2026-12-16)")
    b.flag("3V3_SFP_T", "3V3_SFP_R")
    return b.sheet
