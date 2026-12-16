#!/usr/bin/env python3
"""Write opensfp_rev2.kicad_pro (MIT). Net classes and board rules are data here;
diff-pair geometry comes from impedance.GEOMETRY (Task 2) when available."""
import json
import sys
from pathlib import Path

HW = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HW / "scripts"))

# net class -> (net name glob patterns)
PATTERNS = {
    "USB_SS": ["USB_SS_*"],
    "USB2": ["USB_DP", "USB_DM", "USB_C_DP", "USB_C_DM", "USB_DP_*", "USB_DM_*"],
    "SFP_HS": ["SFP_TD_*", "SFP_RD_*", "SFP_TDC_*", "SFP_RDC_*", "TEST_LANE3_*"],
    "REFCLK": ["REFCLK*"],
    # high-current rails (Task 15): VBUS path, main 3V3 (feeds the SFP load switch), switched SFP 3V3
    # (>= 0.8 A, owner rule) and the core supply; routed 0.8 mm (IPC-2152 check in tests/test_route_complete)
    "PWR_HI": ["VBUS*", "3V3", "3V3_REG", "3V3_SFP*", "0V9_CORE*"],
    "PWR": ["3V3_*", "1V8*", "1V2*", "0V9_*", "VSYS*", "GND"],
}


def netclass(name, width, clearance, dp_width=None, dp_gap=None, via=(0.25, 0.15)):
    return {
        "bus_width": 12, "clearance": clearance,
        "diff_pair_gap": dp_gap or 0.15, "diff_pair_via_gap": 0.25,
        "diff_pair_width": dp_width or width, "line_style": 0,
        "microvia_diameter": 0.3, "microvia_drill": 0.1, "name": name,
        "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": 0 if name != "Default" else 2147483647,
        "schematic_color": "rgba(0, 0, 0, 0.000)", "track_width": width,
        "via_diameter": via[0], "via_drill": via[1], "wire_width": 6,
    }


def classes():
    try:
        import impedance
        geo = impedance.GEOMETRY
    except Exception:
        geo = {}
    out = [netclass("Default", 0.1, 0.1)]
    for n in ("USB_SS", "USB2", "SFP_HS", "REFCLK"):
        g = geo.get(n)
        if g:
            out.append(netclass(n, g["width_mm"], max(0.1, g["gap_mm"]), g["width_mm"], g["gap_mm"]))
        else:   # placeholder until Task 2
            out.append(netclass(n, 0.1, 0.1, 0.1, 0.15))
    out.append(netclass("PWR_HI", 0.8, 0.15, via=(0.45, 0.25)))   # ~1.5 A per via
    out.append(netclass("PWR", 0.3, 0.1))
    for i, c in enumerate(out[1:], 1):
        c["priority"] = i
    return out


def _unused_stackup():
    try:
        import impedance
        return impedance.KICAD_STACKUP
    except Exception:
        return None


def build():
    tmpl = json.loads(Path("/usr/share/kicad/template/kicad.kicad_pro").read_text())
    pro = tmpl
    pro["meta"] = {"filename": "opensfp_rev2.kicad_pro", "version": 3}
    pro["net_settings"] = {
        "classes": classes(), "meta": {"version": 4}, "net_colors": None,
        "netclass_assignments": None,
        "netclass_patterns": [{"netclass": c, "pattern": p} for c, ps in PATTERNS.items() for p in ps],
    }
    ds = pro["board"].setdefault("design_settings", {})
    ds["rules"] = {
        "max_error": 0.005, "min_clearance": 0.075, "min_connection": 0.0,
        "min_copper_edge_clearance": 0.3, "min_groove_width": 0.0, "min_hole_clearance": 0.1,
        "min_hole_to_hole": 0.25, "min_microvia_diameter": 0.2, "min_microvia_drill": 0.1,
        "min_resolved_spokes": 2, "min_silk_clearance": 0.0, "min_text_height": 0.6,
        "min_text_thickness": 0.08, "min_through_hole_diameter": 0.15, "min_track_width": 0.075,
        "min_via_annular_width": 0.05, "min_via_diameter": 0.25, "solder_mask_min_width": 0.05,
        "solder_mask_to_copper_clearance": 0.0, "use_height_for_length_calcs": True,
    }
    ds["rule_severities"] = {"lib_footprint_mismatch": "ignore", "lib_footprint_issues": "ignore",
                             "silk_overlap": "error", "silk_over_copper": "error",
                             "text_height": "warning", "text_thickness": "warning"}
    pro["schematic"] = {"meta": {"version": 1}, "legacy_lib_dir": "", "legacy_lib_list": []}
    pro["erc"] = {"meta": {"version": 0}, "pin_map": [], "rule_severities": {}}
    pro.setdefault("sheets", [])
    return pro


def main():
    (HW / "opensfp_rev2.kicad_pro").write_text(json.dumps(build(), indent=2) + "\n")


if __name__ == "__main__":
    main()
