"""JLC passive picker (MIT).

Every row was looked up on the JLCPCB parts API (the same query the website's parts
search uses; see scripts/jlc_stock.py) on 2026-12-16 and its library type recorded.
Basic parts carry no per-part loading fee. A row that is NOT Basic must carry a
`reason` saying why no Basic part fits.
"""
SRC = "JLCPCB parts API (componentLibraryType), queried 2026-12-16"

FP = {
    ("R", "0402"): "Resistor_SMD:R_0402_1005Metric",
    ("R", "0603"): "Resistor_SMD:R_0603_1608Metric",
    ("C", "0402"): "Capacitor_SMD:C_0402_1005Metric",
    ("C", "0603"): "Capacitor_SMD:C_0603_1608Metric",
    ("FB", "0603"): "Inductor_SMD:L_0603_1608Metric",
    ("FB", "0805"): "Inductor_SMD:L_0805_2012Metric",
}

# (kind, value, size): (lcsc, mpn, basic, rating, reason)
TABLE = {
    ("R", "0", "0402"): ("C17168", "0402WGF0000TCE", True, "1/16 W", ""),
    ("R", "0", "0603"): ("C21189", "0603WAF0000T5E", True, "1/10 W, 0 ohm link (rail isolation)", ""),
    ("R", "22", "0402"): ("C25092", "0402WGF220JTCE", True, "1%", ""),
    ("R", "27", "0402"): ("C25100", "0402WGF270JTCE", False, "1%",
                          "RP2040 datasheet sec 2.9 / HW design guide specify 27 ohm USB series R; no Basic 27R"),
    ("R", "33", "0402"): ("C25105", "0402WGF330JTCE", True, "1%", ""),
    ("R", "1k", "0402"): ("C11702", "0402WGF1001TCE", True, "1%", ""),
    ("R", "4.7k", "0402"): ("C25900", "0402WGF4701TCE", True, "1%", ""),
    ("R", "5.1k", "0402"): ("C25905", "0402WGF5101TCE", True, "1%", ""),
    ("R", "10k", "0402"): ("C25744", "0402WGF1002TCE", True, "1%", ""),
    ("R", "20k", "0402"): ("C25765", "0402WGF2002TCE", True, "1%", ""),
    ("R", "47k", "0402"): ("C25792", "0402WGF4702TCE", True, "1%", ""),
    ("R", "100k", "0402"): ("C25741", "0402WGF1003TCE", True, "1%", ""),
    ("R", "1M", "0402"): ("C26083", "0402WGF1004TCE", True, "1%", ""),
    ("C", "10n", "0402"): ("C15195", "CL05B103KB5NNNC", True, "50V X7R", ""),
    ("C", "22p", "0402"): ("C1555", "0402CG220J500NT", True, "50V C0G", ""),
    ("C", "15p", "0402"): ("C1548", "0402CG150J500NT", True, "50V C0G", ""),
    ("C", "100n", "0402"): ("C1525", "CL05B104KO5NNNC", True, "16V X7R", ""),
    ("C", "1u", "0402"): ("C52923", "CL05A105KA5NQNC", True, "25V X5R", ""),
    ("C", "10u", "0603"): ("C19702", "CL10A106KP8NNNC", True, "10V X5R", ""),
    ("C", "22u", "0603"): ("C59461", "CL10A226MQ8NRNC", True, "6.3V X5R", ""),
    ("FB", "600R@100MHz", "0603"): ("C1002", "GZ1608D601TF", True, "200 mA, 0.45 ohm DCR", ""),
    ("FB", "600R@100MHz", "0805"): ("C1017", "GZ2012D601TF", True, "500 mA, 0.3 ohm DCR", ""),
}

_VOLTS = {"C10u": 10, "C22u": 6.3, "C100n": 16, "C1u": 25, "C10n": 50, "C22p": 50, "C15p": 50}


def pick(kind, value, size, voltage=None):
    key = (kind, value, size)
    if key not in TABLE:
        raise KeyError(f"no JLC passive row for {key}; add one with its LCSC lookup")
    lcsc, mpn, basic, rating, reason = TABLE[key]
    if voltage is not None and kind == "C":
        need = float(str(voltage).rstrip("Vv"))
        have = _VOLTS[f"C{value}"]
        if have < need:
            raise ValueError(f"{key} rated {have} V < required {need} V")
    return dict(lcsc=lcsc, mpn=mpn, footprint=FP[(kind, size)], basic=basic, rating=rating,
                reason=reason, source=SRC)


def fields(kind, value, size, voltage=None):
    """Symbol fields for a passive instance."""
    p = pick(kind, value, size, voltage)
    return {"Footprint": p["footprint"], "LCSC": p["lcsc"], "MPN": p["mpn"]}
