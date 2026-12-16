"""Stackup and controlled-impedance geometry for JLC06161H-3313 (MIT).

z_jlc / z_jlc_uncoated are OUTPUTS of the JLCPCB impedance calculator (Polar SI9000
backend), queried 2026-12-16 with scripts/jlc_impedance.py; see docs/stackup.md.
edge_coupled_microstrip()/microstrip() are an independent closed-form check (Wadell).
"""
import math

MIL = 0.0254

# https://jlcpcb.com/impedance, "JLC06161H-3313" 6-layer 1.6 mm, accessed 2026-12-16
STACKUP = {
    "name": "JLC06161H-3313",
    "t_l1_mm": 0.0406,     # calculator T1 = 1.6 mil (outer 1 oz finished, copper-trace-width config)
    "h_l1_mm": 0.0994,     # prepreg 3313 x1, L1-L2
    "er_l1": 4.1,          # 3313 prepreg Dk (JLC table)
    "etch_mil": 0.5,       # W2 = W1 - 0.5 mil (calculator config, outer 1 oz)
    "mask_c1_mil": 1.0, "mask_c2_mil": 0.6, "mask_c3_mil": 1.0, "mask_er": 3.8,
}

# KiCad board stackup (applied to the .kicad_pcb by pcb/outline.py). Thicknesses in mm.
KICAD_STACKUP = [
    ("F.Cu", "copper", 0.035, None, "sig"),
    ("dielectric 1", "prepreg", 0.0994, 4.1, "3313x1"),
    ("In1.Cu", "copper", 0.0152, None, "GND"),
    ("dielectric 2", "core", 0.55, 4.6, "core"),
    ("In2.Cu", "copper", 0.0152, None, "sig"),
    ("dielectric 3", "prepreg", 0.1088, 4.16, "2116x1"),
    ("In3.Cu", "copper", 0.0152, None, "PWR"),
    ("dielectric 4", "core", 0.55, 4.6, "core"),
    ("In4.Cu", "copper", 0.0152, None, "GND"),
    ("dielectric 5", "prepreg", 0.0994, 4.1, "3313x1"),
    ("B.Cu", "copper", 0.035, None, "sig"),
]

GEOMETRY = {
    "USB_SS": {"layer": "F.Cu", "width_mm": 0.14, "gap_mm": 0.15, "ref": "In1.Cu",
               "z_target": 90.0, "z_jlc": 90.38, "z_jlc_uncoated": 97.78},
    "USB2":   {"layer": "F.Cu", "width_mm": 0.14, "gap_mm": 0.15, "ref": "In1.Cu",
               "z_target": 90.0, "z_jlc": 90.38, "z_jlc_uncoated": 97.78},
    "SFP_HS": {"layer": "F.Cu", "width_mm": 0.125, "gap_mm": 0.2, "ref": "In1.Cu",
               "z_target": 100.0, "z_jlc": 99.56, "z_jlc_uncoated": 107.37},
    "REFCLK": {"layer": "F.Cu", "width_mm": 0.125, "gap_mm": 0.2, "ref": "In1.Cu",
               "z_target": 100.0, "z_jlc": 99.56, "z_jlc_uncoated": 107.37},
    "SE50":   {"layer": "F.Cu", "width_mm": 0.155, "gap_mm": None, "ref": "In1.Cu",
               "z_target": 50.0, "z_jlc": 50.27, "z_jlc_uncoated": 53.31},
}


def microstrip(w, h, t, er):
    """Single microstrip Z0 (ohm), Wadell 'Transmission Line Design Handbook' (1991)
    eq. 3.5.1-x (Wheeler 1977 with finite-thickness width correction). Uncoated."""
    if t > 0:
        dw = (t / math.pi) * math.log(4 * math.e / math.sqrt((t / h) ** 2 + (1 / math.pi / (w / t + 1.1)) ** 2))
        w = w + dw * (1 + 1 / er) / 2
    a = (14 + 8 / er) / 11 * 4 * h / w
    return 60 / math.sqrt(2 * (1 + er)) * math.log(
        1 + 4 * h / w * (a + math.sqrt(a * a + math.pi ** 2 * (1 + 1 / er) / 2)))


def edge_coupled_microstrip(w, s, h, t, er):
    """Differential impedance of edge-coupled microstrip (ohm), Wadell / IPC-2141A:
    Zdiff = 2 Z0 (1 - 0.48 exp(-0.96 s/h)). Uncoated."""
    return 2 * microstrip(w, h, t, er) * (1 - 0.48 * math.exp(-0.96 * s / h))
