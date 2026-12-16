"""Task 2: stackup + impedance. External references: JLCPCB impedance calculator (Polar SI9000
backend) outputs recorded in impedance.GEOMETRY/docs/stackup.md; Wadell closed forms
(Transmission Line Design Handbook, 1991, sec. 3.5.1 microstrip / IPC-2141A edge-coupled)."""
import json

import impedance
from conftest import HW

CLASSES = ("USB_SS", "USB2", "SFP_HS", "REFCLK", "SE50")


def test_geometry_matches_jlc_calc():
    for c in CLASSES:
        g = impedance.GEOMETRY[c]
        assert abs(g["z_jlc"] - g["z_target"]) / g["z_target"] <= 0.05, (c, g)


def test_independent_solver_agrees():
    s = impedance.STACKUP
    for c in CLASSES:
        g = impedance.GEOMETRY[c]
        if g["gap_mm"]:
            z = impedance.edge_coupled_microstrip(g["width_mm"], g["gap_mm"], s["h_l1_mm"], s["t_l1_mm"], s["er_l1"])
        else:
            z = impedance.microstrip(g["width_mm"], s["h_l1_mm"], s["t_l1_mm"], s["er_l1"])
        # Wadell has no solder-mask term, so it is compared with the calculator's uncoated
        # result for the same geometry; the mask's effect is checked separately below.
        assert abs(z - g["z_jlc_uncoated"]) / g["z_jlc_uncoated"] <= 0.07, (c, z, g["z_jlc_uncoated"])
        # LPI mask (1 mil, Er 3.8) lowers Z: the coated/uncoated ratio must be a plausible 0.85..1.0
        assert 0.85 <= g["z_jlc"] / g["z_jlc_uncoated"] < 1.0, c


def test_wadell_against_textbook_point():
    # Sanity of our implementation vs a published case: w=h, er=4.4 (FR4), thin copper:
    # Hammerstad/Wadell gives ~ 51 ohm for w/h = 1.9 and ~ 75 ohm for w/h ~ 0.9 (Pozar Ex. 3.7 basis
    # er=4.4 -> w/h 1.9 for 50 ohm). Allow 5 %.
    z = impedance.microstrip(1.9, 1.0, 0.0001, 4.4)
    assert abs(z - 50.0) / 50.0 < 0.05, z


def test_widths_manufacturable():
    for c in CLASSES:
        g = impedance.GEOMETRY[c]
        assert g["width_mm"] >= 0.09
        assert g["gap_mm"] is None or g["gap_mm"] >= 0.09
        assert g["layer"] == "F.Cu" and g["ref"] == "In1.Cu"


def test_kicad_pro_netclasses_match_geometry():
    pro = json.loads((HW / "opensfp_rev2.kicad_pro").read_text())
    nc = {c["name"]: c for c in pro["net_settings"]["classes"]}
    for c in ("USB_SS", "USB2", "SFP_HS", "REFCLK"):
        g = impedance.GEOMETRY[c]
        assert abs(nc[c]["diff_pair_width"] - g["width_mm"]) < 1e-6
        assert abs(nc[c]["diff_pair_gap"] - g["gap_mm"]) < 1e-6
        assert abs(nc[c]["track_width"] - g["width_mm"]) < 1e-6


def test_stackup_in_doc_matches_model():
    doc = (HW / "docs" / "stackup.md").read_text()
    s = impedance.STACKUP
    assert "JLC06161H-3313" in doc and "accessed 2026-12-16" in doc
    for k in ("h_l1_mm", "er_l1"):
        assert str(s[k]) in doc, k
